"""scripts/ci-local.py (#375): the suite and R3 are under way together, as the script runs them; what is printed and the
exit code are those of a run one step after the other.

test_ci_local's fake stands for every command. No clock tells what ran together: here the suite's command and R3's each
end only once the other one has started."""
import io
import os
import runpy
import subprocess
import sys
import threading
import unittest
from unittest import mock

import _kit
from test_ci_local import Fake, Tmp, ci

WAIT = 10  # seconds: what never comes fails the test, it does not hang it


class Together(Fake):
    """a Fake that notes when each step's command starts and ends. hold: the suite and r3 wait for each other"""

    def __init__(self, hold=True, **answers):
        super().__init__(**answers)
        self.hold = hold
        self.seen = []  # "suite starts", "suite ends", ...
        self.started = {"suite": threading.Event(), "r3": threading.Event()}
        self.late = []  # the steps whose command waited in vain for the other one

    def __call__(self, argv, cwd=None, env=None):
        kinds = []
        for kind, program in (("mech", "mech-review.py"), ("suite", "tests/run.sh"), ("r3", "r3-local.py"),
                              ("scenarios", "scenarios.py")):
            if any(a.endswith(program) for a in argv):
                kinds.append(kind)
        for kind in kinds:
            self.seen.append(f"{kind} starts")
        for kind in set(kinds) & set(self.started):
            self.started[kind].set()
            other = {"suite": "r3", "r3": "suite"}[kind]
            if self.hold and not self.started[other].wait(WAIT):
                self.late.append(f"{kind} waited for {other}")
        answer = super().__call__(argv, cwd, env)
        for kind in kinds:
            self.seen.append(f"{kind} ends")
        return answer


class AtOnce(Tmp):
    def main(self, fake, *extra, at_once=True):
        argv = ["--repo", self.tmp, "--base", "main", *extra]
        return _kit.run_cli(argv, main=lambda a: ci.main(a, run=fake, at_once=at_once))

    def same_as_in_turn(self, *extra, **answers):
        """runs it both ways and holds them to the same commands, exit code and output, line by line; what both gave"""
        fakes = [Together(hold=False, **answers) for _ in range(2)]
        in_turn, together = [self.main(fake, *extra, at_once=a) for fake, a in zip(fakes, (False, True))]
        self.assertEqual(together, in_turn)
        self.assertEqual(*(sorted(fake.kinds) for fake in fakes))
        return together

    def test_the_suite_and_r3_are_under_way_together_after_mech_and_before_the_scenarios(self):
        fake = Together()
        r = self.main(fake)
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)
        self.assertEqual(fake.seen[:2], ["mech starts", "mech ends"])  # it and r3 both prune the checkout's worktrees
        self.assertEqual(sorted(fake.seen[2:6]), ["r3 ends", "r3 starts", "suite ends", "suite starts"])
        self.assertEqual(fake.seen[6:], ["scenarios starts", "scenarios ends"])  # some take r3-local's machine lock

    def test_the_two_named_alone_are_under_way_together_too(self):
        fake = Together()
        r = self.main(fake, "--step", "suite", "--step", "r3")
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)

    def test_the_script_itself_runs_them_together(self):
        fake = Together()

        def run(argv, cwd=None, env=None, **_):
            return subprocess.CompletedProcess(argv, *fake(argv, cwd, env))

        def script(argv):
            with mock.patch.object(sys, "argv", ["ci-local.py", *argv]), mock.patch.object(subprocess, "run", run):
                runpy.run_path(os.path.join(_kit.ROOT, "scripts", "ci-local.py"), run_name="__main__")
        r = _kit.run_cli(["--repo", self.tmp, "--base", "main"], main=script)
        self.assertEqual((fake.late, r.returncode), ([], 0), r.stdout + r.stderr)

    def test_it_prints_what_a_run_one_step_after_the_other_prints(self):
        red_suite = (1, "mech-modules.test.sh\n  FAIL x\n", "Ran 4 tests in 0.1s\n\nFAILED (failures=1)\n")
        for name, answers, code in (
                ("all pass", {}, 0),
                ("the suite fails", {"suite": red_suite}, 1),
                ("r3 names an entry", {"r3": (1, "fail a\nfail R3-1 a.py:1 MISSED\n", "")}, 1),
                ("r3 cannot run", {"r3": (3, "", "r3-local: waited 90 min\n")}, 1),
                ("no uv", {"probe": (127, "", "uv: not found\n")}, 1),
                ("a scenario fails", {"scenarios": (1, "FAIL a: exit 1\nFAIL: 0/1 scenarios\n", "")}, 1)):
            with self.subTest(name):
                r = self.same_as_in_turn(**answers)
                self.assertEqual((r.returncode, len(self.verdicts(r))), (code, 4))

    def test_only_the_steps_named_run(self):
        for steps in (["r3"], ["suite"], ["mech", "r3"], ["r3", "suite"], ["scenarios", "suite"]):
            with self.subTest(steps):
                r = self.same_as_in_turn(*[x for s in steps for x in ("--step", s)])
                self.assertEqual([v.split(":")[0] for v in self.verdicts(r)],
                                 [s for s in ("mech", "suite", "r3", "scenarios") if s in steps])

    def test_a_steps_name_is_out_before_its_command_starts(self):
        """a run of many minutes, its output in a file: the name says which step it is in"""
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw)  # keeps what is written until it is flushed
        named = []

        class Reads(Fake):
            def __call__(self, argv, cwd=None, env=None):
                before = len(self.kinds)
                answer = super().__call__(argv, cwd, env)
                named.extend((kind, f"== {kind}\n" in raw.getvalue().decode()) for kind in self.kinds[before:])
                return answer
        with mock.patch.object(sys, "stdout", out):
            ci.main(["--repo", self.tmp, "--base", "main"], run=Reads())
        self.assertEqual(named, [("mech", True), ("probe", False), ("suite", True), ("r3", True), ("scenarios", True)])

    def test_an_error_in_the_suite_step_ends_the_run_once_r3_has_ended(self):
        class Broken(Together):
            def __call__(self, argv, cwd=None, env=None):
                if argv[:2] == ["uv", "run"]:
                    raise ZeroDivisionError
                return super().__call__(argv, cwd, env)
        fake = Broken(hold=False)
        with self.assertRaises(ZeroDivisionError):
            self.main(fake)
        self.assertEqual(fake.seen, ["mech starts", "mech ends", "r3 starts", "r3 ends"])


if __name__ == "__main__":
    unittest.main()
