"""scripts/ci-local.py (#375): R3 works while the suite and the scenarios run, as the script runs it; what each step
says, the verdict lines and the exit code are those of a run one step after the other.

test_ci_local's fake stands for every command. No clock tells what ran together: here R3's command ends only once the
scenarios' has started, and the suite's only once R3's has."""
import contextlib
import os
import runpy
import subprocess
import sys
import threading
import unittest
from unittest import mock

import _kit
from test_ci_local import AS_CI, HEAD, Fake, Tmp, ci

WAIT = 10  # seconds: what never comes fails the test, it does not hang it


class Together(Fake):
    """a Fake that notes when each step's command starts and ends. hold: r3 ends only when the scenarios have started
    (or, with the scenarios left out, the suite), and the suite only when r3 has started"""

    def __init__(self, hold=True, last="scenarios", **answers):
        super().__init__(**answers)
        self.hold, self.last = hold, last
        self.seen = []  # "suite starts", "suite ends", ...
        self.started = {step: threading.Event() for step in ("suite", "r3", "scenarios")}
        self.late = []  # the steps whose command waited in vain for the other one

    def waits_for(self, kind):
        return {"suite": "r3", "r3": self.last}.get(kind) if self.hold else None

    def __call__(self, argv, cwd=None, env=None):
        before = len(self.kinds)
        answer = super().__call__(argv, cwd, env)
        kind = next(iter(self.kinds[before:]), None)
        if kind in (None, "probe"):
            return answer
        self.seen.append(f"{kind} starts")
        if kind in self.started:
            self.started[kind].set()
        other = self.waits_for(kind)
        if other and not self.started[other].wait(WAIT):
            self.late.append(f"{kind} waited for {other}")
        self.seen.append(f"{kind} ends")
        return answer


class AtOnce(Tmp):
    def main(self, fake, *extra, at_once=True):
        argv = ["--repo", self.tmp, "--base", "main", *extra]
        return _kit.run_cli(argv, main=lambda a: ci.main(a, run=fake, at_once=at_once))

    def same_as_in_turn(self, *extra, **answers):
        """runs it both ways; (the exit code, the verdict lines), which both gave"""
        both = [self.main(Together(hold=False, **answers), *extra, at_once=at_once) for at_once in (False, True)]
        for stream in ("stdout", "stderr"):  # every line of it, whichever step's output came first
            in_turn, together = (sorted(getattr(r, stream).splitlines()) for r in both)
            self.assertEqual(together, in_turn)
        in_turn, together = ((r.returncode, self.verdicts(r)) for r in both)
        self.assertEqual(together, in_turn)
        return together

    def test_r3_is_under_way_while_the_suite_and_the_scenarios_run(self):
        fake = Together()
        r = self.main(fake)
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)
        self.assertLess(fake.seen.index("suite ends"), fake.seen.index("scenarios starts"))  # those two in turn

    def test_r3_starts_only_when_the_mech_step_has_ended(self):
        # both add and prune worktrees of this checkout
        fake = Together()
        self.main(fake)
        self.assertEqual(fake.seen[:2], ["mech starts", "mech ends"])
        self.assertEqual(sorted(fake.kinds), ["mech", "probe", "r3", "scenarios", "suite"])  # each command once

    def test_the_script_itself_runs_them_at_once(self):
        fake = Together()

        def run(argv, cwd=None, env=None, **_):
            return subprocess.CompletedProcess(argv, *fake(argv, cwd, env))

        def script(argv):
            with mock.patch.object(sys, "argv", ["ci-local.py", *argv]), mock.patch.object(subprocess, "run", run):
                runpy.run_path(os.path.join(_kit.ROOT, "scripts", "ci-local.py"), run_name="__main__")
        r = _kit.run_cli(["--repo", self.tmp, "--base", "main"], main=script)
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)

    def test_the_verdict_lines_come_in_cis_order_and_each_steps_output_under_its_own_name(self):
        r = self.main(Together())
        self.assertEqual(self.verdicts(r), [
            f"mech: passed: all pass {HEAD}",
            "suite: passed: Ran 4 tests in 0.1s (Python 3.14)",
            f"r3: passed: all pass {HEAD}",
            "scenarios: passed: 2/2 scenarios" + AS_CI,
        ])
        lines = r.stdout.splitlines()
        self.assertEqual([l for l in lines if l.startswith("==")], ["== mech", "== suite", "== scenarios", "== r3"])
        self.assertEqual(lines[lines.index("== r3") + 1:][:3],
                         [f"all pass {HEAD}", "R3 pass (3/3 tested)", "merged: not kept"])

    def test_a_step_that_fails_or_cannot_run_reads_as_it_does_in_turn(self):
        red_suite = (1, "mech-modules.test.sh\n  FAIL x\n", "Ran 4 tests in 0.1s\n\nFAILED (failures=1)\n")
        for name, answers, code in (
                ("all pass", {}, 0),
                ("the suite fails", {"suite": red_suite}, 1),
                ("r3 names an entry", {"r3": (1, "fail a\nfail R3-1 a.py:1 MISSED\n", "")}, 1),
                ("r3 cannot run", {"r3": (3, "", "r3-local: waited 90 min\n")}, 1),
                ("no uv", {"probe": (127, "", "uv: not found\n")}, 1),
                ("a scenario fails", {"scenarios": (1, "FAIL a: exit 1\nFAIL: 0/1 scenarios\n", "")}, 1)):
            with self.subTest(name):
                got, verdicts = self.same_as_in_turn(**answers)
                self.assertEqual((got, len(verdicts)), (code, 4))

    def test_only_the_steps_named_run(self):
        for steps in (["r3"], ["suite"], ["scenarios"], ["mech", "r3"], ["r3", "suite"], ["scenarios", "suite"]):
            with self.subTest(steps):
                extra = [x for s in steps for x in ("--step", s)]
                _, verdicts = self.same_as_in_turn(*extra)
                self.assertEqual([v.split(":")[0] for v in verdicts],
                                 [s for s in ("mech", "suite", "r3", "scenarios") if s in steps])

    def test_r3_and_the_suite_alone_run_at_once_too(self):
        fake = Together(last="suite")
        r = self.main(fake, "--step", "suite", "--step", "r3")
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)

    def test_an_error_in_another_step_ends_the_run_and_not_before_r3_did(self):
        class Broken(Together):
            def __call__(self, argv, cwd=None, env=None):
                if argv[:2] == ["uv", "run"]:
                    raise ZeroDivisionError
                return super().__call__(argv, cwd, env)
        fake = Broken(hold=False)
        with self.assertRaises(ZeroDivisionError), contextlib.redirect_stdout(None):
            self.main(fake)
        self.assertEqual(fake.seen, ["mech starts", "mech ends", "r3 starts", "r3 ends"])


if __name__ == "__main__":
    unittest.main()
