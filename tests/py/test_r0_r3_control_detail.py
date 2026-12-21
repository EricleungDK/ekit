"""#216: an R0 R3 control that reads wrong names what the tool reported, as the runner controls show their command and
output (#139). A failing `r3-strong` case carries each MISSED mutant (file, line, description) in its `output`; a
failing `r3-weak` case carries what R3 gave instead (its status and note, and its entries); the same detail goes to
stderr for the CI job log. The fixtures are minirun's own (test_r0_runtime), copied with the weak and the strong R3
fixture swapped, so each control reads wrong; `mutants --r0` runs through cli.main in this process."""
import contextlib
import io
import json
import os
import shutil

import _kit
from scripts.mech_review import r0_runtime
from scripts.mech_review.report import entry
from test_r0_runtime import MINIRUN, MINIRUN_FX, Case

_TOOLS = _kit.fixture_tools('stub.py')  # #107: the fixtures' test-only tool `mut`, and the PATH stubs it links to


def setUpModule():
    _TOOLS.start()


def tearDownModule():
    _TOOLS.stop()


class R3ControlDetail(Case):
    def fixtures(self, swap):
        """minirun's fixtures in the temp dir; swap: the weak and the strong R3 fixture trade places."""
        fx = os.path.join(self.tmp, "minirun.r0")
        shutil.copytree(MINIRUN_FX, fx)
        if swap:
            r3 = os.path.join(fx, "runtime", "r3")
            os.rename(os.path.join(r3, "weak"), os.path.join(r3, "was-weak"))
            os.rename(os.path.join(r3, "strong"), os.path.join(r3, "weak"))
            os.rename(os.path.join(r3, "was-weak"), os.path.join(r3, "strong"))
        return fx

    def run_r3(self, fx):
        head = self.commit({"src/calc.mini": "fn add(a, b) { a + b + 0 }\n"})
        r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", self.base, "--head", head, "--stack", "minirun",
                          "--adapter", MINIRUN, "--fixtures", fx, "--test-paths", "tests/**", "--r0", self.cache])
        self.assertIn(r.returncode, (0, 1), r.stderr + r.stdout)
        return r, json.loads(r.stdout)

    def test_a_failing_r3_control_names_what_the_tool_reported(self):
        r, env = self.run_r3(self.fixtures(swap=True))
        cases = {x["case"]: x for x in env["checks"]["R0"]["cases"]}
        noted = ("1/1 tested: 0 missed in the diff, 0 missed outside the diff, 0 unlocated, 1 caught, 0 timeout, "
                 "0 unviable; max-mutants not applied: mut makes its own mutants (no listing before its run): every "
                 "changed line runs, the budget the only stop")
        for case, want, output, log in (
                # the strong fixture now holds the weak assert: its one surviving mutant, by file, line, description
                ("r3-strong", "no MISSED mutant", "src/twice.mini:1: ArithmeticOperator `+` -> `-`",
                 "mech-review: R0 R3 control `r3-strong` gave R3 fail, 1 MISSED (want no MISSED mutant):\n"
                 "src/twice.mini:1: ArithmeticOperator `+` -> `-`\n"),
                # the weak fixture now holds the strong assert: no MISSED, so what R3 gave instead
                ("r3-weak", "a MISSED mutant", f"R3 pass: {noted}",
                 "mech-review: R0 R3 control `r3-weak` gave R3 pass, 0 MISSED (want a MISSED mutant):\n"
                 f"R3 pass: {noted}\n")):
            with self.subTest(case=case):
                c = cases[case]
                self.assertEqual((c["status"], c["want"]), ("fail", want), c)
                self.assertEqual(c.get("output"), output, c)
                self.assertIn(log, r.stderr)

    def test_a_passing_r3_control_prints_and_keeps_nothing_more(self):
        r, env = self.run_r3(self.fixtures(swap=False))
        cases = env["checks"]["R0"]["cases"]
        self.assertEqual({x["case"]: x["status"] for x in cases}, {"r3-weak": "pass", "r3-strong": "pass"}, cases)
        self.assertEqual([x for x in cases if "output" in x], [], cases)
        self.assertNotIn("R0 R3 control", r.stderr)

    def test_the_mutants_named_are_bounded_as_a_runner_controls_output(self):
        ents = [entry("R3", "src/long.mini", n, f"missed:{n}", "agent-fixable", "fail", f"MISSED mutant {n}", "",
                      f"MISSED mutant `replace + with - number {n:03d} {'x' * 100}` in `src/long.mini`")
                for n in range(1, 31)]
        with contextlib.redirect_stderr(io.StringIO()):
            c = r0_runtime._r3_case("r3-strong", {"status": "fail", "note": "30 missed"}, ents, False)
        lines = c["output"].splitlines()
        self.assertEqual(len(c["output"]), r0_runtime.OUTPUT_CHARS, c)  # 20 lines of ~140 characters: cut to 2000
        self.assertEqual(lines[-1], f"src/long.mini:30: replace + with - number 030 {'x' * 100}")  # the last kept
        self.assertLessEqual(len(lines), r0_runtime.OUTPUT_LINES)

    def test_the_case_keeps_its_kind_want_and_a_got_cut_at_400(self):
        note = "n" * 500  # a long note: `got` is `R3 <status>, <n> MISSED: <note>`, cut at 400 characters
        missed = [entry("R3", "src/a.mini", 2, "missed:a", "agent-fixable", "fail", "MISSED mutant src/a.mini:2: x", "",
                        "MISSED mutant `x` in `src/a.mini`")]
        for case, check, ents, weak, status, want, got in (
                ("r3-strong", {"status": "pass", "note": note}, [], False, "pass", "no MISSED mutant",
                 "R3 pass, 0 MISSED: " + note),
                ("r3-weak", {"status": "fail", "note": note}, missed, True, "pass", "a MISSED mutant",
                 "R3 fail, 1 MISSED: " + note),
                ("r3-strong", {"status": "fail", "note": note}, missed, False, "fail", "no MISSED mutant",
                 "R3 fail, 1 MISSED: " + note)):
            with self.subTest(case=case, status=status):
                with contextlib.redirect_stderr(io.StringIO()):
                    c = r0_runtime._r3_case(case, check, ents, weak)
                c.pop("output", None)
                self.assertEqual(c, {"case": case, "kind": "r3", "status": status, "want": want, "got": got[:400]})

    def test_a_mutant_whose_entry_is_not_in_the_usual_shape_is_named_by_its_problem(self):
        for forbidden in ("MISSED mutant `x` in `src/other.mini`",  # the usual start, another file's end
                          "MISSED mutant twice"):  # neither the start's backtick nor the end
            with self.subTest(forbidden=forbidden):
                e = entry("R3", "src/a.mini", 3, "missed:a", "agent-fixable", "fail", "MISSED mutant src/a.mini:3: y",
                          "", forbidden)
                with contextlib.redirect_stderr(io.StringIO()):
                    c = r0_runtime._r3_case("r3-strong", {"status": "fail", "note": "1 missed"}, [e], False)
                self.assertEqual(c["output"], "src/a.mini:3: MISSED mutant src/a.mini:3: y")
