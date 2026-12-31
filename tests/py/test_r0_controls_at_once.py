"""#359: R0 lists the tests of its fixture project, then runs its five runner controls: at once for ts with ekit's own
test command, and one after the other for python, for rust, for an adapter file and for a given test command, whose runs
may write one place (python: a coverage file PYTEST_ADDOPTS asks for). The runner is a fake here that answers as pytest, vitest and cargo do: the tests see which runs
are under way together, where, and what `controls` makes of the answers. The real runners: tests/samples.py."""
import contextlib
import io
import os
import tempfile
import threading
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import gitio, r0, r0_runtime
from scripts.mech_review.stack import ADAPTERS

WAIT = 10  # seconds a run waits for the others before the test fails: a limit, not a measurement
RUNS = ["listing", "pass", "fail", "skipped", "build", "no-such-test"]
WANT = [("census-fixtures", "pass"), *((f"control-{c}", "pass") for c in RUNS[1:]), ("skip-idiom", "pass")]
RUST = "test result: ok. {} passed; 0 failed; {} ignored; 0 measured; 0 filtered out\n"
SAYS = {  # what each runner prints, by stack and run: (exit code, output)
    "python": {"listing": (0, "tests/test_ctl.py::test_passes\ntests/test_ctl.py::test_fails\n"),
               "pass": (0, "1 passed in 0.01s\n"), "fail": (1, "1 failed in 0.01s\n"),
               "skipped": (0, "1 skipped in 0.01s\n"), "build": (2, "ERROR collecting tests/test_build.py\n"),
               "no-such-test": (4, "no tests ran in 0.01s\n")},
    "ts": {"listing": (0, "tests/ctl.test.ts > Controls > passes\ntests/ctl.test.ts > Controls > fails\n"),
           "pass": (0, " Tests  1 passed | 5 skipped (6)\n"), "fail": (1, " Tests  1 failed | 5 skipped (6)\n"),
           "skipped": (0, " Tests  6 skipped (6)\n"),
           "build": (1, "Error: Failed to resolve import \"../src/r0-no-such-module\"\n Tests  no tests\n"),
           "no-such-test": (0, " Tests  6 skipped (6)\n")},
    "rust": {"listing": (0, "passes: test\nfails: test\n"), "pass": (0, RUST.format(1, 0)),
             "fail": (101, "test result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out\n"),
             "skipped": (0, RUST.format(0, 1)), "build": (101, "error: could not compile `ctl` (test \"build\")\n"),
             "no-such-test": (0, RUST.format(0, 0))}}


def file_adapter():
    """ts's adapter as an adapter file that took its name would be"""
    adapter = ADAPTERS["ts"]()
    adapter.from_file = True
    return adapter


class ControlsAtOnce(unittest.TestCase):
    def controls(self, stack, during=lambda run, cwd: None, adapter=None, cmd=None, says=()):
        """(results, the fixture census, [(run, its folder)] in the order they started, stderr) of `controls` on ekit's
        own fixtures. during(run, cwd): what happens while a run is under way; says: answers in place of the runner's"""
        rt = r0_runtime.load_runtime(r0.builtin_fixtures(stack))
        named = {name.split(" > ")[-1]: run for run, (_, name) in rt.controls.items()}
        answers, started, results, err = {**SAYS[stack], **dict(says)}, [], [], io.StringIO()

        def runner(argv, cwd):
            said = argv[-1].strip("^$")
            run = next((r for n, r in named.items() if said.endswith(n)), "listing")
            started.append((run, cwd))
            during(run, cwd)
            return answers[run]
        with tempfile.TemporaryDirectory() as src, contextlib.redirect_stderr(err):
            os.mkdir(os.path.join(src, "node_modules"))  # the reviewed project's installs
            found = r0_runtime.controls(adapter or ADAPTERS[stack](), rt, runner, cmd, src, results)
        return results, found, started, err.getvalue()

    def right(self, results, found):
        self.assertEqual([(r["case"], r["status"]) for r in results], WANT, results)
        self.assertEqual((found.found, found.listed), (2, 2))

    def test_the_controls_of_ts_are_under_way_together_once_the_listing_is_done(self):
        for cmd in (None, ""):  # "": no command given, as on the command line
            every, log = threading.Barrier(len(RUNS) - 1, timeout=WAIT), []

            def during(run, cwd):
                if run != "listing":
                    every.wait()  # passes only when all the other controls are waiting here too
                log.append(run)
            with self.subTest(cmd=cmd):
                results, found, started, _ = self.controls("ts", during, cmd=cmd)
                self.right(results, found)
                self.assertEqual((started[0][0], log[0]), ("listing", "listing"))  # it ended before a control started
                self.assertEqual(sorted(log), sorted(RUNS))

    def test_each_control_at_once_has_a_project_folder_of_its_own(self):
        seen, links, all_up = {}, set(), threading.Barrier(len(RUNS) - 1, timeout=WAIT)

        def during(run, cwd):
            with open(os.path.join(cwd, "written-by"), "x") as f:  # "x": fails when another run wrote it
                f.write(run)
            links.add(os.path.islink(os.path.join(cwd, "node_modules")))
            if run == "listing":
                os.remove(os.path.join(cwd, "written-by"))
                return
            all_up.wait()
            with open(os.path.join(cwd, "written-by")) as f:
                seen[run] = (f.read(), os.listdir(os.path.join(cwd, "tests")))
        results, found, started, _ = self.controls("ts", during)
        self.right(results, found)
        self.assertEqual({run: by for run, (by, _) in seen.items()}, {run: run for run in RUNS[1:]})
        self.assertEqual(len({cwd for _, cwd in started}), len(RUNS))
        self.assertEqual(links, {True})  # the installs are linked into each folder, never copied
        # the file that does not build is laid over the build control's folder alone
        self.assertEqual([run for run in RUNS[1:] if len(seen[run][1]) > 1], ["build"])
        self.assertEqual([cwd for _, cwd in started if os.path.exists(cwd)], [])

    def test_runs_that_may_write_one_place_go_in_turn(self):
        for stack, adapter, cmd in (("python", None, None), ("rust", None, None), ("ts", file_adapter(), None),
                                    ("python", None, "python3 -m pytest"), ("ts", None, "npx vitest run")):
            threads = set()  # all on the thread that called: no two can overlap

            def during(run, cwd):
                threads.add(threading.get_ident())
            with self.subTest(stack=stack, cmd=cmd, from_file=bool(adapter)):
                results, found, started, _ = self.controls(stack, during, adapter, cmd)
                self.right(results, found)
                self.assertEqual([run for run, _ in started], RUNS)
                self.assertEqual(threads, {threading.get_ident()})
                self.assertEqual(len({cwd for _, cwd in started}), 2)  # the project, and its copy that does not build

    def test_each_answer_is_read_for_its_own_control(self):
        for stack in ("python", "ts", "rust"):
            says = {"pass": SAYS[stack]["fail"], "skipped": SAYS[stack]["pass"], "listing": (1, "no listing today\n")}
            with self.subTest(stack=stack):
                results, found, _, err = self.controls(stack, says=says)
                self.assertIsNone(found)
                wrong = ("census-fixtures", "control-pass", "control-skipped")
                self.assertEqual([(r["case"], r["status"]) for r in results],
                                 [(case, "fail" if case in wrong else ok) for case, ok in WANT])
                self.assertEqual(results[0]["got"], "the listing failed (exit 1): no listing today")
                self.assertEqual((results[1]["output"], results[3]["got"].split(":")[0]),
                                 (SAYS[stack]["fail"][1].rstrip(), "pass"))
                self.assertIn("R0 control `pass` read fail (want pass)", err)
                self.assertIn("R0 control `skipped` read pass (want none)", err)

    def test_the_engines_own_error_in_the_listing_starts_no_control(self):
        for stack in ("ts", "python"):
            seen = []

            def during(run, cwd):
                seen.append(run)
                raise gitio.Die(f"the engine's own error in {run}")
            with self.subTest(stack=stack), self.assertRaisesRegex(gitio.Die, "own error in listing"):
                self.controls(stack, during)
            self.assertEqual(seen, ["listing"])


if __name__ == "__main__":
    unittest.main()
