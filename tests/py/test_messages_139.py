"""Four messages that told the reader too little (#139, from #134), each through cli.main in this process.
- R0's editing-rules note names the reason that fired, one test per rule (it read "a limit loosened or a target OS
  changed" whatever fired).
- doctor in a repo with no project points at ci-doctor's setup mode (a planned stack) and agrees with its `mode`.
- R4's entry for a test that did not run at head names why a test does not run, with no flaky wording.
- a failing R0 runner control carries its command and the tail of its output, capped, in the check and on stderr
  (the CI job log); a passing control adds nothing."""
import contextlib
import importlib.util
import io
import json
import os
import unittest
from unittest import mock

import _kit
from scripts.mech_review import cli, r0 as r0_mod, r0_runtime, red, report
from test_ci_doctor_repair_r0_departed import AD, RUN, entry, fixture
from test_r0 import caller, wf
from test_r0_runtime import Case, adapter_text
from test_stack_plan import PLAN, Repo

_TOOLS = _kit.fixture_tools('stub.py')  # #107: the fixtures' test-only tool `mut`, and the PATH stubs it links to


def setUpModule():
    _TOOLS.start()


def tearDownModule():
    _TOOLS.stop()


WF = ".github/workflows/m.yml"
ACCEPTED = ".ekit/r0-accepted.json"


class EditingRuleNote(unittest.TestCase):
    """`r0 --stack python`: each editing rule's note names its own reason, not a fixed pair."""

    def setUp(self):
        self.repo = Repo(self)

    def note(self, base, head):
        mb, h = self.repo.commit(base), self.repo.commit(head)
        r = _kit.run_cli(["r0", "--repo", self.repo.path, "--base", mb, "--head", h, "--stack", "python"])
        self.assertIn(r.returncode, (0, 1), r.stderr)
        c = json.loads(r.stdout)["checks"]["R0"]
        self.assertEqual(c["status"], "fail", c)
        return c["note"].split("; a person decides: ", 1)[1]

    def test_a_looser_limit(self):
        self.assertEqual(self.note({AD: fixture("mini.toml", "max-mutants = 60\n"), PLAN: entry("m", ".", AD, "current")},
                                   {AD: fixture("mini.toml", "max-mutants = 5\n")}),
                         "a limit loosened")

    def test_a_target_os_changed(self):
        self.assertEqual(self.note({PLAN: entry("a", ".", "python", "current")},
                                   {PLAN: entry("a", ".", "python", "current", "windows")}),
                         "a target OS changed")

    def test_the_mutation_tool_changed(self):
        self.assertEqual(self.note({AD: fixture("mini.toml"), RUN: fixture("minirun.toml"),
                                    PLAN: entry("m", ".", RUN, "current")},
                                   {PLAN: entry("m", ".", AD, "current")}),
                         "a mutation tool added, removed or swapped")

    def test_a_stack_that_left_its_folder(self):
        self.assertEqual(self.note({PLAN: entry("a", ".", "python", "current")
                                    + entry("b", ".", "python", "retiring", "windows")},
                                   {PLAN: entry("b", ".", "python", "retiring", "windows")}),
                         "a stack entry left its folder to one on another target OS")

    def test_a_stack_that_left_its_folder_to_another_mutation_tool(self):
        self.assertEqual(self.note({AD: fixture("mini.toml"), RUN: fixture("minirun.toml"),
                                    PLAN: entry("old", ".", RUN, "retiring") + entry("new", ".", AD, "current")},
                                   {PLAN: entry("new", ".", AD, "current")}),
                         "a stack entry left its folder to one with another mutation tool")

    def test_a_stack_that_left_its_folder_to_a_looser_limit(self):
        self.assertEqual(self.note({AD: fixture("mini.toml", "max-mutants = 10\n"),
                                    PLAN: entry("old", ".", "python", "retiring") + entry("new", ".", AD, "current")},
                                   {PLAN: entry("new", ".", AD, "current")}),
                         "a stack entry left its folder to one with a looser limit")

    def test_a_plan_that_ignores_more(self):
        self.assertEqual(self.note({PLAN: 'ignore = ["a"]\n'}, {PLAN: 'ignore = ["a", "src"]\n'}),
                         "the plan ignores a new path")

    def test_an_adapter_file_that_does_not_load(self):
        self.assertEqual(self.note({AD: fixture("mini.toml"), PLAN: entry("m", ".", AD, "current")},
                                   {AD: "format = 1\n"}),
                         "an adapter file does not load")

    def test_a_caller_workflow_limit(self):
        self.assertEqual(self.note({WF: wf(caller(["max-mutants: 60"]))}, {WF: wf(caller(["max-mutants: 5"]))}),
                         "a caller workflow's limit loosened")

    def test_a_caller_workflow_that_cannot_be_compared(self):
        self.assertEqual(self.note({WF: wf(caller(["max-mutants: 60"]))},
                                   {WF: wf(caller(["max-mutants: ${{ vars.M }}"]))}),
                         "a caller workflow's limits changed and could not be compared")

    def test_an_accepted_assert_less_test(self):
        self.assertEqual(self.note({ACCEPTED: '{"assert-density": {"python": []}}\n'},
                                   {ACCEPTED: '{"assert-density": {"python": ["tests/t.py::t"]}}\n'}),
                         "an assert-less test accepted")

    def test_with_no_toml_reader(self):
        real = importlib.util.find_spec
        with mock.patch("importlib.util.find_spec", lambda name, *a: None if name == "tomllib" else real(name, *a)):
            self.assertEqual(self.note({PLAN: entry("a", ".", "python", "current")},
                                       {PLAN: entry("a", ".", "python", "current", "windows")}),
                             "a plan or adapter file changed and cannot be read here")

    def test_several_reasons_are_each_named_once(self):
        self.assertEqual(self.note({AD: fixture("mini.toml", "max-mutants = 60\nmutation-budget = 10\n"),
                                    PLAN: entry("m", ".", AD, "current")},
                                   {AD: fixture("mini.toml", "max-mutants = 5\nmutation-budget = 5\n"),
                                    PLAN: entry("m", ".", AD, "current", "windows")}),
                         "a target OS changed; a limit loosened")


class EditingRuleReasonsOfAnAdapterPath(unittest.TestCase):
    """the adapter file `r0 --adapter` names, compared as is: each rule's reason, as the note gets it."""

    def reasons(self, base, head):
        repo = Repo(self)
        mb, h = repo.commit({AD: base}), repo.commit({AD: head})
        [e] = r0_mod.editing(repo.path, mb, h, [AD])
        return r0_mod.reasons(e), e

    def test_each_rule_names_its_reason(self):
        mini = fixture("mini.toml")
        windows = mini.replace('name = "mini"\n', 'name = "mini"\ntarget-os = "windows"\n')
        for head, want in ((fixture("mini.toml", "max-mutants = 5\n"), ["a limit loosened"]),
                           (windows, ["a target OS changed"]),
                           (fixture("minirun.toml").replace('name = "minirun"', 'name = "mini"'),
                            ["a mutation tool added, removed or swapped"]),
                           ("format = 1\n", ["an adapter file does not load"])):
            with self.subTest(want[0]):
                got, e = self.reasons(mini, head)
                self.assertEqual(got, want)
                self.assertEqual(r0_mod.reasons(e), want)  # reading them twice gives them twice: no side effect
                self.assertNotIn("_why", report.finalize([e])[0])  # the entry is printed without them


class DoctorNoProject(unittest.TestCase):
    """an empty repo: no project, so `mode` is null and the entry says the next step is ci-doctor's setup mode for a
    stack to come, never that --stack and --project-dir would find one."""

    def test_the_entry_points_at_setup_mode_and_agrees_with_mode(self):
        repo = Repo(self)
        repo.commit({"README.md": "hi\n"})
        r = _kit.run_cli(["doctor", "--repo", repo.path, "--no-trial"])
        env = json.loads(r.stdout)
        self.assertEqual((env["mode"], env["setup"]), (None, None))
        [e] = env["entries"]
        self.assertEqual(e["hint"], "the repo holds no project yet: name the stack to come and follow ci-doctor's "
                                    "setup mode for a planned stack (`mode` is null: there is no `setup` to start "
                                    "from); --stack and --project-dir only pick among projects that exist")


class NotRunAtHead(unittest.TestCase):
    """R4: a changed test that gives no result at head in every run did not run: the hint names why a test does not
    run (not collected, filtered out, renamed), with no flaky wording."""

    def test_the_hint_names_why_a_test_does_not_run(self):
        repo = Repo(self)
        base = repo.commit({"pyproject.toml": "[project]\nname = 'x'\n", "tests/test_a.py": "def test_a():\n    pass\n"})
        head = repo.commit({"tests/test_a.py": "def test_a():\n    assert 1 == 1\n"})
        runner = lambda argv, cwd: (5, "no tests ran in 0.01s\n")  # pytest's "no tests collected"
        with mock.patch.object(red, "default_runner", lambda: runner):
            r = _kit.run_cli(["red", "--repo", repo.path, "--base", base, "--head", head, "--stack", "python",
                              "--test-paths", "tests/**"])
        es = [e for e in json.loads(r.stdout)["entries"] if e["check"] == "R4"]
        self.assertEqual([(e["problem"], e["hint"], e["forbidden"]) for e in es],
                         [("test `test_a` did not run at head",
                           "find why the runner gave it no result: not collected (its file or name outside the "
                           "runner's discovery pattern), filtered out (a marker, a skip or the command's filter) or "
                           "renamed (the name the change gives it is not the one run)",
                           "a check that did not run")])
        self.assertNotIn("flaky", json.dumps(es).replace("flaky:", ""))


class FailingControlOutput(unittest.TestCase):
    """a runner control that reads wrong carries its command and the tail of its output (capped) in its case and on
    stderr, which is what the CI job log shows; a passing control carries neither."""

    def run_controls(self, out):
        results = []
        rt = r0_runtime.Runtime({"pass": ("tests/t.mini", "passes")}, {"tests/t.mini": b"x\n"}, {}, {}, {}, {}, "fx")
        adapter = mock.Mock()
        adapter.test_argv = lambda cmd, path, name: ["mini", "test", path, "--name", name]
        adapter.outcome = lambda rc, o: "pass" if rc == 0 else "fail"
        adapter.why = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            results.append(r0_runtime._control(adapter, rt, lambda argv, cwd: out, "mini test", "pass", "/tmp", "/tmp"))
        return results[0], err.getvalue()

    def test_a_failing_control_carries_its_command_and_output_tail(self):
        lines = [f"line {i}" for i in range(1, 101)] + ["E   AssertionError: the last words"]
        case, err = self.run_controls((1, "\n".join(lines) + "\n"))
        self.assertEqual(case["status"], "fail")
        self.assertEqual(case["cmd"], "mini test tests/t.mini --name passes")
        self.assertTrue(case["output"].endswith("line 100\nE   AssertionError: the last words"), case["output"])
        self.assertNotIn("line 80\n", case["output"])  # capped: the last OUTPUT_LINES lines only
        self.assertLessEqual(len(case["output"]), r0_runtime.OUTPUT_CHARS)
        self.assertIn("R0 control `pass` read fail (want pass): `mini test tests/t.mini --name passes`", err)
        self.assertIn("E   AssertionError: the last words", err)

    def test_a_long_line_is_capped_too(self):
        case, err = self.run_controls((1, "x" * 50000))
        self.assertEqual(len(case["output"]), r0_runtime.OUTPUT_CHARS)
        self.assertLess(len(err), r0_runtime.OUTPUT_CHARS + 400)

    def test_a_passing_control_adds_nothing(self):
        case, err = self.run_controls((0, "1 passed\n"))
        self.assertEqual(case, {"case": "control-pass", "kind": "control", "status": "pass", "want": "pass",
                                "got": "pass"})
        self.assertEqual(err, "")


class FailingControlThroughRed(Case):
    """the same through `red --r0`: minirun's outcome pattern broken, so the pass control reads error."""

    def test_the_failing_control_is_in_the_check_and_on_stderr(self):
        text = adapter_text(lambda t: t.replace("passed = '(\\d+) passed'", "passed = '(\\d+) ok'"))
        r, env = self.red(self.adapter(text))
        cases = {c["case"]: c for c in env["checks"]["R0"]["cases"]}
        self.assertEqual((cases["control-pass"]["cmd"], cases["control-pass"]["output"]),
                         ("mini test tests/ctl.mini --name passes", "1 passed"))
        self.assertEqual([k for k, c in cases.items() if "cmd" in c or "output" in c], ["control-pass"])
        self.assertIn("R0 control `pass` read error (want pass): `mini test tests/ctl.mini --name passes`\n1 passed",
                      r.stderr)

    def test_a_sound_adapter_writes_nothing_to_stderr(self):
        r, env = self.red()
        self.assertEqual(env["checks"]["R0"]["status"], "pass")
        self.assertEqual(r.stderr, "")


if __name__ == "__main__":
    unittest.main()
