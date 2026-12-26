"""#252: R0's R3 control runs R3 on its weak and its strong fixture at once for python and ts, and one after the other for
rust and for an adapter file's declared tool, whose runs may write one place. R3 itself is a fake here (mutants.run, mutation_tool.run): the tests see which runs
are under way together and what r3_control makes of what each gives back. The real tools: tests/samples.py."""
import contextlib
import io
import os
import threading
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import gitio, mutants, mutation_tool, r0_runtime
from scripts.mech_review.stack import ADAPTERS

WAIT = 10  # seconds a run waits for the other before the test fails: a limit, not a measurement
BASE = {"src/base.x": b"base\n"}
WEAK, STRONG = {"src/twice.x": b"weak\n"}, {"src/twice.x": b"strong\n"}
MISSED = {"check": "R3", "forbidden": "MISSED mutant `+ -> -` in `src/twice.x`", "file": "src/twice.x", "line": 1,
          "problem": "MISSED mutant src/twice.x:1: + -> -"}


class Adapter:
    """what r3_control asks of a stack's adapter. Which stacks run at once is asked of ekit's own (ADAPTERS)"""

    def __init__(self, name="python", from_file=False, roots=None):
        self.name, self.from_file = name, from_file
        self.linked = []
        if roots is not None:
            self.checkout_roots = roots

    def worktree_setup(self, repo, wt, project_dir):
        self.linked.append((repo, project_dir))


def verdict(weak):
    """R3 as each fixture should read: the weak one leaves a mutant, the strong one none"""
    return ({"status": "fail", "note": "1 missed"}, [MISSED]) if weak else ({"status": "pass", "note": "0 missed"}, [])


def fixture_of(rv):
    with open(os.path.join(rv.repo, "src", "twice.x")) as f:
        return f.read().strip()


class ControlAtOnce(unittest.TestCase):
    def control(self, run, adapter=None, weak=WEAK, strong=STRONG, roots=(), budget=7):
        """r3_control's results with R3 replaced by run(which fixture, rv, command, budget)"""
        adapter = adapter or Adapter()
        rt = r0_runtime.Runtime({}, {}, {}, BASE, weak, strong, "here", ("spec/**",))
        results = []

        def fake(rv, cmd, budget_min):
            return run(fixture_of(rv), rv, cmd, budget_min)
        wrong = mock.Mock(side_effect=AssertionError("the other kind of stack's R3"))
        used, unused = (mutation_tool, mutants) if adapter.from_file else (mutants, mutation_tool)
        with mock.patch.object(used, "run", fake), mock.patch.object(unused, "run", wrong), \
                contextlib.redirect_stderr(io.StringIO()):
            r0_runtime.r3_control(adapter, rt, "/checkout", "tool --x", budget, results, roots)
        return results

    def test_the_two_runs_of_python_and_of_ts_are_under_way_together(self):
        for stack in ("python", "ts"):
            both = threading.Barrier(2, timeout=WAIT)

            def run(which, rv, cmd, budget):
                both.wait()  # passes only when the other run is waiting here too
                return verdict(which == "weak")
            with self.subTest(stack=stack):
                got = self.control(run, ADAPTERS[stack]())
                self.assertEqual([(r["case"], r["status"]) for r in got],
                                 [("r3-weak", "pass"), ("r3-strong", "pass")], got)

    def test_runs_that_may_write_one_place_never_overlap(self):
        # rust: a target dir the user's cargo config shares, where both fixtures build a crate of one name;
        # a file's declared tool, one named like a built-in too: a place ekit does not know (Maven's local repository)
        for adapter in (ADAPTERS["rust"](), Adapter("maven", from_file=True), Adapter("python", from_file=True)):
            seen, never = [], threading.Event()

            def run(which, rv, cmd, budget):
                seen.append("start " + which)
                if which == "weak":
                    never.wait(0.5)  # nothing sets it: time for the other run to start, if anything lets it
                seen.append("end " + which)
                return verdict(which == "weak")
            with self.subTest(stack=adapter.name, from_file=adapter.from_file):
                got = self.control(run, adapter)
                self.assertEqual(seen, ["start weak", "end weak", "start strong", "end strong"])
                self.assertEqual([(r["case"], r["status"]) for r in got],
                                 [("r3-weak", "pass"), ("r3-strong", "pass")], got)

    def test_each_run_gets_its_fixture_the_command_the_budget_and_the_checkout(self):
        seen, adapter = {}, Adapter(roots=("/own",))

        def run(which, rv, cmd, budget):
            seen[which] = (cmd, budget, rv.test_globs, rv.project_dir, rv.adapter.checkout_roots,
                           [c.new for c in gitio.changes(rv.repo, rv.mb, rv.head)], rv.repo)
            return verdict(which == "weak")
        self.control(run, adapter, roots=("/reviewed",))
        want = ("tool --x", 7, ["spec/**", r0_runtime.r0.FIXTURE_DIR + "/**"], ".", ("/own", "/reviewed"),
                ["src/twice.x"])
        self.assertEqual({k: v[:-1] for k, v in seen.items()}, {"weak": want, "strong": want})
        self.assertNotEqual(seen["weak"][-1], seen["strong"][-1])  # a repo each
        self.assertEqual(adapter.checkout_roots, ("/own",))  # the caller's adapter is left alone
        self.assertEqual([p for p in (v[-1] for v in seen.values()) if os.path.exists(p)], [])
        self.assertEqual(adapter.linked, [("/checkout", ".")] * 2)

    def test_what_a_fixture_gives_is_read_for_that_fixture(self):
        got = self.control(lambda which, *_: verdict(which != "weak"))  # the wrong way round
        self.assertEqual([(r["case"], r["status"], r["want"]) for r in got],
                         [("r3-weak", "fail", "a MISSED mutant"), ("r3-strong", "fail", "no MISSED mutant")])

    def test_a_missing_fixture_is_unproven_and_the_other_still_runs(self):
        for gone, trees in (("weak", {"weak": {}}), ("strong", {"strong": {}})):
            with self.subTest(gone=gone):
                got = self.control(lambda which, *_: verdict(which == "weak"), **trees)
                self.assertEqual([r["case"] for r in got], ["r3-weak", "r3-strong"])
                by = {r["case"]: r for r in got}
                want = {"weak": "a MISSED mutant", "strong": "no MISSED mutant"}[gone]
                self.assertEqual(by["r3-" + gone], {"case": "r3-" + gone, "kind": "r3", "status": "unproven",
                                                    "want": want, "got": f"no fixture runtime/r3/{gone}/"})
                self.assertEqual([r["status"] for r in got if r["case"] != "r3-" + gone], ["pass"])

    def test_a_crash_fails_its_own_case_alone(self):
        def run(which, rv, cmd, budget):
            if which == "weak":
                raise KeyError("gone")
            return verdict(False)
        got = self.control(run)
        self.assertEqual(got[0], {"case": "r3-weak", "kind": "r3", "status": "fail", "want": "",
                                  "got": "R3 crashed: KeyError: 'gone'"})
        self.assertEqual((got[1]["case"], got[1]["status"]), ("r3-strong", "pass"))

    def test_the_engines_own_error_ends_the_control(self):
        # one at a time: the strong run is never started, as before #252
        for adapter, ran in ((ADAPTERS["python"](), ["strong", "weak"]), (ADAPTERS["rust"](), ["weak"]),
                             (Adapter("maven", from_file=True), ["weak"])):
            seen = []

            def run(which, rv, cmd, budget):
                seen.append(which)
                if which == "weak":
                    raise gitio.Die("git is gone")
                return verdict(False)
            with self.subTest(stack=adapter.name):
                with self.assertRaisesRegex(gitio.Die, "git is gone"):
                    self.control(run, adapter)
                self.assertEqual(sorted(seen), ran)


if __name__ == "__main__":
    unittest.main()
