"""scripts/ci-local.py (#84): what CI runs on ekit's own PRs, on this machine, as one command.

main(argv, run=...) in this process; the fake `run` stands for every command (git, the engine, uv, r3-local, the
scenario runner), so no step really runs here, except where a test hands the scenario runner a fixture repo of its own
(#115): there the real runner runs it. Each test asserts the exit code and the printed lines, as the r3-local tests do."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

ci = _kit.load("ci-local")
SELF = os.path.join(_kit.ROOT, ".github", "workflows", "mech-review-self.yml")
CALLED = os.path.join(_kit.ROOT, ".github", "workflows", "mech-review.yml")
ENGINE = os.path.join(_kit.ROOT, "scripts", "mech-review.py")
R3_LOCAL = os.path.join(_kit.ROOT, "scripts", "r3-local.py")
RUNNER = os.path.join(_kit.ROOT, "scripts", "scenarios.py")
BASE, HEAD = "b" * 40, "a" * 40
SUITE = ["uv", "run", "--no-project", "--python", "3.14", "bash", "tests/run.sh"]  # CI's suite job, on CI's Python
TESTS_YML = os.path.join(_kit.ROOT, ".github", "workflows", "tests.yml")
AS_CI = " (python3 without pytest, CI=true)"  # #168: how the scenarios step ran, ending its verdict line


def envelope(summary, checks=None, entries=()):
    checks = checks or {c: {"status": "pass", "note": "ok"} for c in ("R1", "R2", "R4")}
    checks.setdefault("R3", {"status": "skipped", "note": "not run by all"})
    return json.dumps({"ekit": "t", "base": BASE, "head": HEAD, "checks": checks, "entries": list(entries),
                       "summary": summary})


class Fake:
    """Answers each command by its kind; records (argv, cwd). Each step's answer is (rc, stdout, stderr)."""

    def __init__(self, mech=None, probe=None, suite=None, r3=None, scenarios=None, dirty="", branch="claude/x",
                 leave=(), diff=(0, "", ""), venv=(0, "", ""), nopytest=(0, "", "")):
        self.calls = []
        self.envs = []  # (argv, env) of each call given an env
        # #168: the scenarios step's python3: `python3 -I -m venv DIR` (on 0 the fake writes DIR/bin/python3, a
        # stand-in whose `import pytest` fails, never a real venv), then that python3's pytest probe
        self.venv, self.nopytest, self.venv_dir = venv, nopytest, None
        self.kinds = []  # the step command each call was, in order: mech, probe, suite, r3, scenarios
        self.r0_dir = self.r0_dir_was = None  # the engine's --r0 dir, and what it was when the engine ran
        self.mech = mech or (0, envelope(f"all pass {HEAD}"), "")
        self.probe = probe or (0, "3.14\n", "")
        self.suite = suite or (0, "", "....\n----\nRan 4 tests in 0.1s\n\nOK\n")
        self.r3 = r3 or (0, f"all pass {HEAD}\nR3 pass (3/3 tested)\nmerged: not kept\n", "")
        # "real": the scenario runner really runs (on a fixture repo the test made)
        self.scenarios = scenarios or (0, "PASS a\nPASS a/b\nPASS: 2/2 scenarios\n", "")
        self.dirty, self.branch, self.leave = dirty, branch, leave
        self.diff = diff  # git diff --name-only of base...head: (rc, one path a line, stderr)

    def __call__(self, argv, cwd=None, env=None):
        self.calls.append((list(argv), cwd))
        if env is not None:
            self.envs.append((list(argv), env))
        if argv[1:4] == ["-I", "-m", "venv"]:
            self.venv_dir = argv[-1]
            if self.venv[0] == 0:
                os.makedirs(os.path.join(self.venv_dir, "bin"))
                stub = os.path.join(self.venv_dir, "bin", "python3")
                with open(stub, "w") as f:
                    f.write("#!/bin/sh\nexit 1\n")
                os.chmod(stub, 0o755)
            return self.venv
        if self.venv_dir and argv[0] == os.path.join(self.venv_dir, "bin", "python3") and argv[1] == "-c":
            return self.nopytest
        if argv[:2] == ["git", "-C"] and argv[3] == "rev-parse":
            if "--abbrev-ref" in argv:
                return 0, self.branch + "\n", ""
            ref = argv[-1].split("^")[0]
            known = {"main": BASE, "HEAD": HEAD}
            return (0, known[ref] + "\n", "") if ref in known else (128, "", f"fatal: bad revision '{ref}'\n")
        if argv[:2] == ["git", "-C"] and argv[3] == "status":
            return 0, self.dirty, ""
        if argv[:3] == ["git", "-c", "core.quotePath=true"] and argv[5] == "diff":
            return self.diff
        if argv[1:3] == ["-I", ENGINE]:
            self.kinds.append("mech")
            if "--r0" in argv:
                self.r0_dir = argv[argv.index("--r0") + 1]
                self.r0_dir_was = "an empty dir" if os.path.isdir(self.r0_dir) and not os.listdir(self.r0_dir) \
                    else "not an empty dir"
            return self.mech
        if argv[:5] == ["uv", "run", "--no-project", "--python", "3.14"] and "-c" in argv:
            self.kinds.append("probe")
            return self.probe
        if argv == SUITE:
            self.kinds.append("suite")
            for name in self.leave:  # what a careless uv run would leave in the repo
                p = os.path.join(cwd, name)
                os.makedirs(p) if name.endswith("venv") else open(p, "w").close()
            return self.suite
        if argv[1:3] == ["-I", R3_LOCAL]:
            self.kinds.append("r3")
            return self.r3
        if argv[1:3] == ["-I", RUNNER]:
            self.kinds.append("scenarios")
            # the stand-in python3 cannot run the runner: the real run uses this process's Python, with the env given
            return ci.run_cmd([sys.executable] + argv[1:], cwd, env) if self.scenarios == "real" else self.scenarios
        raise AssertionError(f"unexpected command {argv}")

    def step(self, which):
        """the calls of one step: mech (the engine), suite (uv), r3 (r3-local), scenarios (the scenario runner)"""
        test = {"mech": lambda a: a[1:3] == ["-I", ENGINE], "suite": lambda a: a[0] == "uv",
                "r3": lambda a: a[1:3] == ["-I", R3_LOCAL], "scenarios": lambda a: a[1:3] == ["-I", RUNNER]}[which]
        return [(a, cwd) for a, cwd in self.calls if test(a)]


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name

    def main(self, fake, *extra):
        argv = ["--repo", self.tmp, "--base", "main", *extra]
        return _kit.run_cli(argv, main=lambda a: ci.main(a, run=fake))

    def verdicts(self, r):
        return [l for l in r.stdout.splitlines() if l.split(":")[0] in ("mech", "suite", "r3", "scenarios")]


class AllPass(Tmp):
    def test_four_steps_pass_in_ci_order_then_the_scenarios_and_the_command_exits_0(self):
        fake = Fake()
        r = self.main(fake)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), [
            f"mech: passed: all pass {HEAD}",
            "suite: passed: Ran 4 tests in 0.1s (Python 3.14)",
            f"r3: passed: all pass {HEAD}",
            "scenarios: passed: 2/2 scenarios" + AS_CI,
        ])
        self.assertEqual(fake.kinds, ["mech", "probe", "suite", "r3", "scenarios"])
        self.assertIn("PASS a/b\n", r.stdout)  # the runner's own lines are shown


class Inputs(Tmp):
    """The steps run what CI runs: this checkout's engine and r3-local, with ekit's caller inputs."""

    def test_the_caller_inputs_are_the_workflows(self):
        with open(SELF, encoding="utf-8") as f:
            wf = f.read()
        self.assertIn("stack: python\n", wf)
        self.assertIn("test-paths: |\n        tests/**\n        .ekit/scenarios/**\n      protected-paths", wf)
        self.assertIn("protected-paths: '.github/**'\n", wf)
        self.assertIn("mutation-budget: '30'\n", wf)
        self.assertIn("max-mutants: '160'\n", wf)

    def test_the_red_first_job_runs_r0s_runtime_half(self):
        with open(CALLED, encoding="utf-8") as f:
            wf = f.read()
        self.assertIn('args+=(--r0 "$HOME/.cache/ekit-r0")  # R0\'s runtime half, run part (#21)\n', wf)

    def test_the_mech_step_runs_the_checkouts_engine_on_the_base_and_head_commits(self):
        fake = Fake(branch="worktree-agent-1")
        self.main(fake)
        (argv, _), = fake.step("mech")
        self.assertEqual(argv, [sys.executable, "-I", ENGINE, "all", "--repo", self.tmp, "--base", BASE, "--head", HEAD,
                                "--stack", "python", "--test-paths", "tests/**", "--test-paths", ".ekit/scenarios/**",
                                "--head-branch", "worktree-agent-1", "--agent-prefix", "*",
                                "--protected-paths", ".github/**", "--r0", fake.r0_dir])

    def test_the_mech_step_proves_r0s_runtime_half_in_a_fresh_dir_as_a_ci_cache_miss_does(self):
        fake = Fake()
        self.main(fake)
        self.assertEqual(fake.r0_dir_was, "an empty dir")
        self.assertEqual(os.path.lexists(fake.r0_dir), False)  # removed after the step

    def test_a_detached_head_is_passed_as_head(self):
        fake = Fake(branch="")
        self.main(fake)
        (argv, _), = fake.step("mech")
        self.assertEqual(argv[argv.index("--head-branch") + 1], "HEAD")

    def test_a_named_head_branch_is_passed_as_is(self):
        fake = Fake()
        self.main(fake, "--head-branch", "claude/pr")
        (argv, _), = fake.step("mech")
        self.assertEqual(argv[argv.index("--head-branch") + 1], "claude/pr")
        self.assertNotIn("--abbrev-ref", [x for a, _ in fake.calls for x in a])

    def test_the_suite_runs_on_ci_python_through_uv_without_a_project_in_the_repo(self):
        fake = Fake()
        self.main(fake)
        probe, run = fake.step("suite")
        self.assertEqual(probe, (["uv", "run", "--no-project", "--python", "3.14", "python", "-I", "-c",
                                  "import sys; print('%d.%d' % sys.version_info[:2])"], self.tmp))
        self.assertEqual(run, (SUITE, self.tmp))

    def test_the_suite_step_runs_the_command_of_the_tests_workflows_suite_job(self):
        # PR #144: the shell suites (tests/*.test.sh) ran only in CI, so a function-level import failed there alone
        with open(TESTS_YML, encoding="utf-8") as f:
            job = f.read().split("\n  suite:\n", 1)[1].split("\n  hooks-macos:", 1)[0]
        runs = [line.split("run:", 1)[1].strip() for line in job.splitlines() if line.strip().startswith("run:")]
        self.assertEqual(runs, ["bash tests/run.sh"])
        fake = Fake()
        self.main(fake)
        _, (argv, cwd) = fake.step("suite")
        self.assertEqual((argv[5:], cwd), (runs[0].split(), self.tmp))

    def test_the_r3_step_is_r3_local_with_the_callers_inputs(self):
        fake = Fake()
        self.main(fake, "--r3-env-dir", "/x/env")
        (argv, _), = fake.step("r3")
        self.assertEqual(argv, [sys.executable, "-I", R3_LOCAL, "--repo", self.tmp, "--base", BASE, "--head", HEAD,
                                "--stack", "python", "--test-paths", "tests/**", "--test-paths", ".ekit/scenarios/**",
                                "--mutation-budget", "30", "--max-mutants", "160", "--env-dir", "/x/env"])

    def test_without_an_env_dir_r3_local_uses_its_own_temp_dir(self):
        fake = Fake()
        self.main(fake)
        (argv, _), = fake.step("r3")
        self.assertNotIn("--env-dir", argv)

    def test_the_scenarios_step_runs_every_scenario_with_the_checkouts_runner(self):
        fake = Fake()
        self.main(fake)
        (argv, _), = fake.step("scenarios")
        # #168: on the python3 of a throwaway venv, not this process's Python
        self.assertEqual(argv, [os.path.join(fake.venv_dir, "bin", "python3"), "-I", RUNNER, "--repo", self.tmp, "run",
                                "--by", "ci-local scenarios step", "--jobs", str(os.cpu_count() or 1)])

    def test_the_scenarios_step_runs_as_many_at_once_as_there_are_cpus_one_when_unknown(self):
        for cpus, jobs in ((6, "6"), (None, "1")):
            with self.subTest(cpus=cpus), mock.patch("os.cpu_count", return_value=cpus):
                fake = Fake()
                self.main(fake)
                (argv, _), = fake.step("scenarios")
                self.assertEqual(argv[-2:], ["--jobs", jobs])

    def test_the_default_repo_and_base_are_this_checkout_and_origin_main(self):
        a = ci.parse([])
        self.assertEqual((a.repo, a.base, a.head_branch, a.r3_env_dir), (_kit.ROOT, "origin/main", None, None))

    def test_help_names_the_exit_codes(self):
        r = _kit.run_cli(["--help"], main=lambda a: ci.main(a, run=Fake()))
        self.assertEqual(r.returncode, 0)
        self.assertIn("exit: 0 every step passed; 1 a step failed or could not run here;", " ".join(r.stdout.split()))

    def test_help_says_what_step_and_unrunnable_ok_do(self):
        r = _kit.run_cli(["--help"], main=lambda a: ci.main(a, run=Fake()))
        self.assertEqual(r.returncode, 0)
        out = " ".join(r.stdout.split())
        self.assertIn("--step {mech,suite,r3,scenarios} run this step only (repeat for more; they run in CI's order). "
                      "Default: every step --unrunnable-ok", out)
        self.assertIn("--unrunnable-ok a scenarios step not run here only for scenarios this machine cannot run (each "
                      "named), with at least one scenario passed, does not fail the exit (the tests workflow's "
                      "scenarios job, #116)", out)


class Failed(Tmp):
    """Any step that did not pass fails the command; the others still run and report."""

    def test_mech_fail_entries_fail_the_step(self):
        entry = {"id": "R2-1", "check": "R2", "severity": "fail", "file": "tests/py/t.py", "line": 3,
                 "problem": "assert removed"}
        fake = Fake(mech=(1, envelope(f"fail {HEAD} (1 fail, 0 confirm; ran: R1 R2 R4)", entries=[entry]), ""))
        r = self.main(fake)
        self.assertEqual(r.returncode, 1)
        self.assertIn("fail R2-1 tests/py/t.py:3 assert removed\n", r.stdout)
        self.assertEqual(self.verdicts(r), [f"mech: failed: fail {HEAD} (1 fail, 0 confirm; ran: R1 R2 R4)",
                                            "suite: passed: Ran 4 tests in 0.1s (Python 3.14)",
                                            f"r3: passed: all pass {HEAD}",
                                            "scenarios: passed: 2/2 scenarios" + AS_CI])

    def test_confirm_entries_are_printed_and_do_not_fail_the_step(self):
        entry = {"id": "R2-2", "check": "R2", "severity": "confirm", "file": "tests/py/t.py", "line": 5,
                 "problem": "test renamed"}
        summary = f"pass {HEAD} (0 fail, 1 confirm; ran: R1 R2 R4)"
        r = self.main(Fake(mech=(0, envelope(summary, entries=[entry]), "")))
        self.assertEqual(r.returncode, 0)
        self.assertIn("confirm R2-2 tests/py/t.py:5 test renamed\n", r.stdout)
        self.assertEqual(self.verdicts(r)[0], f"mech: passed: {summary}")

    def test_a_failing_suite_fails_the_step(self):
        fake = Fake(suite=(1, "", "F...\nRan 4 tests in 0.1s\n\nFAILED (failures=1)\n"))
        r = self.main(fake)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1], "suite: failed: Ran 4 tests in 0.1s, FAILED (failures=1) (Python 3.14)")
        self.assertIn("FAILED (failures=1)", r.stderr)

    def test_a_failing_shell_test_fails_the_suite_step_and_names_its_file(self):
        out = ("mech-modules.test.sh\n  ok   imports first\n  FAIL no function-level imports in mech_review\n"
               "       want: \npy.test.sh\n  ok   tests/py: unittest discover\n  ok   tests/py: Ran 4 tests\n"
               "scenarios.test.sh\n  FAIL a\n  FAIL b\nFAILURES\n")
        r = self.main(Fake(suite=(1, out, "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1],
                         "suite: failed: Ran 4 tests, FAIL in mech-modules.test.sh and scenarios.test.sh (Python 3.14)")

    def test_an_unindented_line_inside_a_test_files_output_is_not_a_test_file(self):
        # run.sh prints each file's name unindented; a file's own unindented output (`error: boom`) stays that file's
        out = "mech-x.test.sh\nerror: boom\n  FAIL y\nFAILURES\n"
        r = self.main(Fake(suite=(1, out, "")))
        self.assertEqual(self.verdicts(r)[1], "suite: failed: no `Ran` line, FAIL in mech-x.test.sh (Python 3.14)")

    def test_an_indented_line_ending_in_test_sh_is_not_a_test_file(self):
        out = "a.test.sh\n  ok   reads b.test.sh\n  FAIL c\nFAILURES\n"
        r = self.main(Fake(suite=(1, out, "")))
        self.assertEqual(self.verdicts(r)[1], "suite: failed: no `Ran` line, FAIL in a.test.sh (Python 3.14)")

    def test_a_failing_suite_with_no_output_names_its_exit_code(self):
        r = self.main(Fake(suite=(2, "", "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1], "suite: failed: no `Ran` line, exit 2 (Python 3.14)")

    def test_a_lock_file_or_env_dir_left_in_the_repo_fails_the_suite_step(self):
        r = self.main(Fake(leave=("uv.lock", ".venv")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1],
                         "suite: failed: left uv.lock and .venv in the repo (want uv run --no-project)")

    def test_a_lock_file_there_before_the_run_is_not_the_runs(self):
        open(os.path.join(self.tmp, "uv.lock"), "w").close()
        r = self.main(Fake())
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_only_what_the_run_left_is_named_beside_a_file_there_before(self):
        open(os.path.join(self.tmp, "uv.lock"), "w").close()
        r = self.main(Fake(leave=("uv.lock", ".venv")))
        self.assertEqual(self.verdicts(r)[1], "suite: failed: left .venv in the repo (want uv run --no-project)")

    def test_an_r3_fail_or_unconfirmed_survivor_fails_the_step_and_is_printed(self):
        out = (f"fail {HEAD} (1 fail, 1 confirm; ran: R3)\nR3 fail (3/9 tested)\n"
               "fail R3-1 scripts/x.py:4 missed `+`\nunconfirmed R3-2 scripts/x.py:9 survived `<`\nmerged: m\n")
        r = self.main(Fake(r3=(1, out, "")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("unconfirmed R3-2 scripts/x.py:9 survived `<`\n", r.stdout)
        self.assertEqual(self.verdicts(r)[2],
                         f"r3: failed: fail {HEAD} (1 fail, 1 confirm; ran: R3) (2 fail or unconfirmed entries)")

    def test_one_unconfirmed_survivor_alone_fails_the_step(self):
        out = f"pass {HEAD} (0 fail, 1 confirm; ran: R3)\nunconfirmed R3-2 scripts/x.py:9 survived `<`\n"
        r = self.main(Fake(r3=(1, out, "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[2],
                         f"r3: failed: pass {HEAD} (0 fail, 1 confirm; ran: R3) (1 fail or unconfirmed entry)")

    def test_r3_with_nothing_to_mutate_passes(self):
        r = self.main(Fake(r3=(0, "", "")))
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.verdicts(r)[2], "r3: passed: no production file changed in scope")


class NotRun(Tmp):
    """A step that could not run on this machine is named with its reason, and is not a pass."""

    def test_no_uv_is_not_run_here_and_the_other_steps_still_run(self):
        r = self.main(Fake(probe=(127, "", "uv: [Errno 2] No such file or directory: 'uv'\n")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r), [
            f"mech: passed: all pass {HEAD}",
            "suite: not run here: uv not found (uv: [Errno 2] No such file or directory: 'uv'): CI's Python 3.14 "
            "comes through uv",
            f"r3: passed: all pass {HEAD}",
            "scenarios: passed: 2/2 scenarios" + AS_CI,
        ])

    def test_no_python_314_for_uv_is_not_run_here(self):
        fake = Fake(probe=(2, "", "error: No interpreter found for Python 3.14 in managed installations\n"))
        r = self.main(fake)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1], "suite: not run here: uv has no Python 3.14 here: error: No interpreter "
                                              "found for Python 3.14 in managed installations")
        self.assertEqual(len(fake.step("suite")), 1)  # the suite itself never ran

    def test_another_python_from_uv_is_not_run_here(self):
        r = self.main(Fake(probe=(0, "3.12\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[1], "suite: not run here: uv ran Python 3.12, not 3.14")

    def test_an_engine_error_is_not_run_here(self):
        r = self.main(Fake(mech=(2, "", "mech-review: bad revision\n")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[0],
                         "mech: not run here: mech-review.py all exit 2: mech-review: bad revision")
        self.assertIn("mech-review: bad revision\n", r.stderr)

    def test_an_engine_error_with_nothing_on_stderr_says_no_result(self):
        r = self.main(Fake(mech=(2, "", "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[0], "mech: not run here: mech-review.py all exit 2: no result")

    def test_an_unreadable_engine_result_is_not_run_here(self):
        r = self.main(Fake(mech=(0, "{", "")))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[0], r"^mech: not run here: mech-review.py all exit 0: no usable result "
                                              r"\(JSONDecodeError: ")

    def test_a_check_with_no_toolchain_here_is_not_a_pass(self):
        checks = {"R1": {"status": "n/a", "note": "pytest not installed (env)"},
                  "R2": {"status": "pass", "note": "ok"}, "R4": {"status": "n/a", "note": "pytest not installed (env)"}}
        r = self.main(Fake(mech=(0, envelope(f"pass {HEAD} (0 fail, 0 confirm; ran: R2; n/a: R1 R4)", checks), "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[0], "mech: not run here: R1 n/a (pytest not installed (env)); "
                                              "R4 n/a (pytest not installed (env))")

    def test_r3_local_setup_failure_is_not_run_here(self):
        r = self.main(Fake(r3=(2, "", "r3-local: setup failed: python3 -m venv\npython3 broke\n")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[2], "r3: not run here: r3-local.py exit 2: python3 broke")

    def test_a_base_that_is_not_a_commit_runs_no_step(self):
        fake = Fake()
        r = _kit.run_cli(["--repo", self.tmp, "--base", "nope"], main=lambda a: ci.main(a, run=fake))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stderr, "ci-local: nope: not a commit (fatal: bad revision 'nope')\n")
        self.assertEqual(self.verdicts(r), [])
        self.assertEqual([s for w in ("mech", "suite", "r3", "scenarios") for s in fake.step(w)], [])


class Scenarios(Tmp):
    """The scenarios step (#115): every .ekit/scenarios scenario through the real runner, on a fixture repo of the
    test's own. A FAIL fails the step, named; a scenario this machine cannot run is `not run here`, naming it and
    what is missing; neither is a pass."""

    def setUp(self):
        super().setUp()
        # every real run keeps its evidence in a store of the test's own, outside the fixture repo: never the
        # caller's EKIT_STATE (an ekit session's live store)
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        self.state = state.name
        patch = mock.patch.dict(os.environ, EKIT_STATE=self.state)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("EK_STATE", None)

    def scenario(self, sid, body, fields=""):
        d = os.path.join(self.tmp, ".ekit", "scenarios", sid)
        os.makedirs(d)
        with open(os.path.join(d, "SCENARIO.md"), "w") as f:
            f.write(f"# {sid}\n- story: s\n- covers: c\n- steps: x\n- expected: y\n{fields}")
        with open(os.path.join(d, "run.sh"), "w") as f:
            f.write("#!/bin/bash\n" + body + "\n")

    def commit(self):
        for argv in (["init", "-q", "-b", "main"], ["add", "-A"],
                     ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "scenarios"]):
            subprocess.run(["git", "-C", self.tmp] + argv, check=True, capture_output=True)

    def run_scenarios(self, *extra):
        self.commit()
        r = self.main(Fake(scenarios="real"), *extra)
        return r, self.verdicts(r)[-1]

    def test_a_failing_scenario_fails_the_step_and_the_command_naming_it(self):
        self.scenario("good", "exit 0")
        self.scenario("bad", 'echo "ASSERT FAILED: plan lines: expected [a] got [b]" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 2 failed: bad (exit 1)" + AS_CI)
        self.assertIn("FAIL bad: exit 1\n", r.stdout)

    def test_scenarios_that_mark_a_feature_pass_though_the_runner_prints_a_features_line_last(self):
        self.scenario("good", "exit 0", "- feature: plan\n")
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1 of 1 features working\n", r.stdout)
        self.assertEqual(line, "scenarios: passed: 1/1 scenarios" + AS_CI)

    # --unrunnable-ok (#116): the tests workflow's scenarios job goes red on a failed scenario, never on a missing tool
    def test_unrunnable_ok_a_scenario_this_machine_cannot_run_is_named_and_exits_0(self):
        self.scenario("good", "exit 0")
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: traced: strace is missing" + AS_CI])

    def test_unrunnable_ok_every_scenario_unrunnable_ran_nothing_and_exits_1(self):
        # nothing passed: a job with every tool installed that ran no scenario is no green job
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        self.scenario("isolated", 'echo "ASSERT FAILED: unrunnable here: unshare -n is not permitted" >&2; exit 1')
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: isolated: unshare -n is not permitted; "
                                            "traced: strace is missing" + AS_CI])

    def test_unrunnable_ok_a_failure_beside_an_unrunnable_scenario_still_exits_1_naming_both(self):
        self.scenario("bad", "exit 3")
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 2 failed: bad (exit 3); "
                               "not run here: traced: strace is missing" + AS_CI)

    def test_unrunnable_ok_all_passing_exits_0(self):
        self.scenario("good", "exit 0")
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: passed: 1/1 scenarios" + AS_CI)

    def test_unrunnable_ok_a_run_with_no_scenarios_is_no_missing_tool_and_exits_1(self):
        os.makedirs(os.path.join(self.tmp, "src"))
        open(os.path.join(self.tmp, "src", "x.py"), "w").close()
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(line, r"^scenarios: not run here: scenarios.py run exit 2: no scenarios found")

    def test_unrunnable_ok_a_runner_with_no_verdict_line_exits_1(self):
        crash = (1, "PASS a\n", "OSError: [Errno 28] No space left on device\n")
        r = self.main(Fake(scenarios=crash), "--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: scenarios.py run exit 1: "
                                            "OSError: [Errno 28] No space left on device" + AS_CI])

    def test_unrunnable_ok_a_short_pass_whose_rows_name_nothing_exits_1(self):
        self.evidence({"scenarios": []})
        r = self.main(Fake(scenarios=(1, "PASS a\nPASS: 1/2 scenarios\n", "")), "--step", "scenarios",
                      "--unrunnable-ok")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: PASS: 1/2 scenarios, but results.json names no "
                                            "failed or unrunnable scenario" + AS_CI])

    def test_unrunnable_ok_a_shell_the_runner_cannot_find_is_a_missing_tool_and_exits_0(self):
        log = os.path.join(self.tmp, "win.log")
        with open(log, "w") as f:
            f.write("command: powershell run.ps1\n--- stdout ---\n\n--- stderr ---\n\n--- exit: None ---\n")
        self.evidence({"verdict": "NOT-RUN", "scenarios": [
            {"id": "good", "exit": 0}, {"id": "win", "exit": None, "transcript": log,
                                        "reason": "PowerShell is not on this machine (env)"}]})
        out = "PASS good\nNOT-RUN win: PowerShell is not on this machine (env)\nNOT-RUN: 1/2 scenarios\n"
        r = self.main(Fake(scenarios=(1, out, "")), "--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: win: PowerShell is not on this machine (env)"
                                            + AS_CI])

    def test_unrunnable_ok_excuses_no_other_steps_not_run_here(self):
        self.scenario("good", "exit 0")
        self.commit()
        r = self.main(Fake(scenarios="real", probe=(127, "", "uv: not found\n")), "--unrunnable-ok")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r)[1], "suite: not run here: uv not found (uv: not found): CI's Python 3.14 "
                                              "comes through uv")

    def test_a_failing_scenario_that_marks_a_feature_fails_the_step(self):
        self.scenario("good", "exit 0", "- feature: plan\n")
        self.scenario("bad", "exit 1", "- feature: plan\n")
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 2 failed: bad (exit 1)" + AS_CI)

    def test_a_real_run_keeps_its_evidence_in_the_tests_own_store_never_the_callers(self):
        # an ekit session sets EKIT_STATE: a real run there must not write into that live store
        self.scenario("good", "exit 0")
        self.run_scenarios()
        stored = [os.path.join(d, f) for d, _, fs in os.walk(self.state) for f in fs if f == "results.json"]
        self.assertEqual(len(stored), 1, stored)

    def test_a_scenario_that_says_it_cannot_run_here_is_not_run_here_naming_it_and_the_tool(self):
        # lib.sh's fail, as stack-plan/session-start uses it: `fail "unrunnable here: <what is missing>"`
        self.scenario("good", "exit 0")
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing (the git-only check needs '
                                'it)" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: not run here: traced: strace is missing (the git-only check needs it)"
                               + AS_CI)

    def test_a_failure_beside_an_unrunnable_scenario_fails_the_step_and_still_names_the_unrunnable_one(self):
        self.scenario("bad", "exit 3")
        self.scenario("isolated", 'echo "ASSERT FAILED: unrunnable here: unshare -n is not permitted" >&2; exit 1')
        self.scenario("good", "exit 0")
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 3 failed: bad (exit 3); "
                               "not run here: isolated: unshare -n is not permitted" + AS_CI)

    def test_a_failure_beside_two_unrunnable_scenarios_names_each_of_them(self):
        self.scenario("bad", "exit 3")
        self.scenario("isolated", 'echo "ASSERT FAILED: unrunnable here: unshare -n is not permitted" >&2; exit 1')
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 3 failed: bad (exit 3); "
                               "not run here: isolated: unshare -n is not permitted; traced: strace is missing" + AS_CI)

    def test_unrunnable_only_counts_as_the_last_line_the_scenario_wrote(self):
        # the tool was there after all: what failed later is a FAIL, not a missing tool
        self.scenario("later", 'echo "unrunnable here: strace is missing" >&2; echo "ASSERT FAILED: trace: '
                               'expected [git] got [npm]" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: later (exit 1)" + AS_CI)

    def test_an_assertion_whose_captured_output_ends_in_an_unrunnable_line_is_a_failure(self):
        # lib.sh: fail "has: expected [PASS] got [$out]", $out two lines: the tail is captured text, not the message
        self.scenario("quoted", 'echo "ASSERT FAILED: has: expected [PASS] got [x" >&2; '
                                'echo "unrunnable here: strace is missing]" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: quoted (exit 1)" + AS_CI)

    def test_an_assertion_that_quotes_an_unrunnable_line_is_a_failure(self):
        self.scenario("inline", 'echo "ASSERT FAILED: has: got [unrunnable here: strace is missing]" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: inline (exit 1)" + AS_CI)

    def test_a_captured_unrunnable_assertion_after_the_scenarios_own_is_a_failure(self):
        # a scenario of the runner quotes a nested scenario's transcript in its own failure
        self.scenario("nested", 'echo "ASSERT FAILED: transcript: got [" >&2; '
                                'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: nested (exit 1)" + AS_CI)

    def test_an_assert_line_on_stdout_does_not_hide_the_fail_message_on_stderr(self):
        # stdout is the scenario's output, not its fail message: only stderr counts its ASSERT FAILED lines
        self.scenario("traced", 'echo "ASSERT FAILED: nested: quoted from an inner run"; '
                                'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: not run here: traced: strace is missing" + AS_CI)

    def test_an_unrunnable_line_on_stdout_is_no_fail_message(self):
        self.scenario("loud", 'echo "ASSERT FAILED: unrunnable here: strace is missing"; exit 1')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: loud (exit 1)" + AS_CI)

    def test_a_timeout_is_the_runners_failure_whatever_the_scenario_said_before(self):
        os.environ["EKIT_SCENARIO_TIMEOUT"] = "1"  # setUp's patch restores it
        self.scenario("slow", 'echo "ASSERT FAILED: unrunnable here: foo" >&2; sleep 5')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI)

    def test_a_bad_feature_line_is_the_runners_failure_whatever_the_scenario_said(self):
        self.scenario("marked", 'echo "ASSERT FAILED: unrunnable here: foo" >&2; exit 1',
                      "- feature: a\n- feature: b\n")
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: marked (SCENARIO.md has more than one feature line "
                               "(a, b): keep one)" + AS_CI)

    def test_a_run_that_modified_the_repo_fails_the_step(self):
        self.scenario("writer", 'touch "$EKIT_REPO/left-behind"; exit 0')
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: scenarios modified the repo: run in the temp cwd" + AS_CI)

    def evidence(self, doc):
        """results.json where the runner keeps it: <git dir>/ekit/ (no EKIT_STATE; setUp's patch restores it)"""
        self.commit()
        os.environ.pop("EKIT_STATE", None)
        if doc is not None:
            os.makedirs(os.path.join(self.tmp, ".git", "ekit"))
            with open(os.path.join(self.tmp, ".git", "ekit", "results.json"), "w") as f:
                json.dump(doc, f)

    def test_a_scenario_whose_shell_is_not_on_this_machine_is_not_run_here(self):
        # what the runner itself reads as not run here (env): run.ps1 with no PowerShell, run.sh with no bash
        log = os.path.join(self.tmp, "win.log")
        with open(log, "w") as f:
            f.write("command: powershell run.ps1\n--- stdout ---\n\n--- stderr ---\n\n--- exit: None ---\n")
        self.evidence({"verdict": "NOT-RUN", "scenarios": [
            {"id": "good", "exit": 0}, {"id": "win", "exit": None, "transcript": log,
                                        "reason": "PowerShell is not on this machine (env)"}]})
        out = "PASS good\nNOT-RUN win: PowerShell is not on this machine (env)\nNOT-RUN: 1/2 scenarios\n"
        r = self.main(Fake(scenarios=(1, out, "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[3], "scenarios: not run here: win: PowerShell is not on this machine (env)"
                                              + AS_CI)

    def test_a_verdict_with_no_readable_results_is_not_run_here(self):
        self.evidence(None)
        r = self.main(Fake(scenarios=(1, "FAIL bad: exit 1\nFAIL: 0/1 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[3], r"^scenarios: not run here: FAIL: 0/1 scenarios, but no readable "
                                              r"results.json \(FileNotFoundError: ")

    def fail_with(self, doc):
        self.evidence(doc)
        r = self.main(Fake(scenarios=(1, "FAIL bad: exit 1\nFAIL: 0/1 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        return self.verdicts(r)[3]

    def test_a_failed_row_with_no_transcript_is_not_run_here(self):
        line = self.fail_with({"scenarios": [{"id": "bad", "exit": 1, "reason": "exit 1"}]})
        self.assertEqual(line, "scenarios: not run here: FAIL: 0/1 scenarios, but no readable results.json "
                               "(KeyError: 'transcript')" + AS_CI)

    def test_a_transcript_that_is_gone_is_not_run_here(self):
        gone = os.path.join(self.tmp, "gone.log")
        line = self.fail_with({"scenarios": [{"id": "bad", "exit": 1, "reason": "exit 1", "transcript": gone}]})
        self.assertRegex(line, r"^scenarios: not run here: FAIL: 0/1 scenarios, but no readable results.json "
                               r"\(FileNotFoundError: ")

    def test_a_transcript_that_is_not_a_path_is_not_run_here_and_no_fd_is_touched(self):
        # an int is a file descriptor to open(): 5 would be closed under the process, 1 would read stdout
        fd = os.open(os.devnull, os.O_RDONLY)
        self.addCleanup(lambda: os.close(fd) if self.fd_open(fd) else None)
        line = self.fail_with({"scenarios": [{"id": "bad", "exit": 1, "reason": "exit 1", "transcript": fd}]})
        self.assertEqual(line, "scenarios: not run here: FAIL: 0/1 scenarios, but no readable results.json "
                               f"(TypeError: transcript {fd!r} is not a path)" + AS_CI)
        self.assertTrue(self.fd_open(fd))

    @staticmethod
    def fd_open(fd):
        try:
            os.fstat(fd)
            return True
        except OSError:
            return False

    def test_scenarios_that_are_not_a_list_of_rows_are_not_run_here(self):
        for doc in ({"scenarios": {"bad": {}}}, {"scenarios": ["bad"]}, ["bad"]):
            with self.subTest(doc=doc):
                self.assertRegex(self.fail_with(doc), r"^scenarios: not run here: FAIL: 0/1 scenarios, but no "
                                                      r"readable results.json \(\w+Error: ")
                os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
                os.rmdir(os.path.join(self.tmp, ".git", "ekit"))

    def test_a_fail_verdict_whose_results_name_no_failure_is_still_a_failure(self):
        # the runner said FAIL: the machine is not to blame for what its rows leave out
        line = self.fail_with({"scenarios": []})
        self.assertEqual(line, "scenarios: failed: FAIL: 0/1 scenarios, but results.json names no failed or "
                               "unrunnable scenario" + AS_CI)

    def test_a_not_run_or_short_pass_verdict_whose_results_name_nothing_is_not_run_here(self):
        for out in ("NOT-RUN win: PowerShell is not on this machine (env)\nNOT-RUN: 0/1 scenarios\n",
                    "PASS a\nPASS: 1/2 scenarios\n"):
            with self.subTest(out=out):
                self.evidence({"scenarios": []})
                r = self.main(Fake(scenarios=(1, out, "")))
                self.assertEqual(r.returncode, 1)
                verdict = out.splitlines()[-1]
                self.assertEqual(self.verdicts(r)[3], f"scenarios: not run here: {verdict}, but results.json names "
                                                      "no failed or unrunnable scenario" + AS_CI)
                os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
                os.rmdir(os.path.join(self.tmp, ".git", "ekit"))

    def test_exit_0_with_a_fail_verdict_is_no_pass(self):
        self.evidence(None)
        r = self.main(Fake(scenarios=(0, "FAIL bad: exit 1\nFAIL: 0/1 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[3], r"^scenarios: not run here: FAIL: 0/1 scenarios, but no readable ")

    def test_exit_0_with_a_fail_verdict_for_every_scenario_is_no_pass(self):
        self.evidence(None)
        r = self.main(Fake(scenarios=(0, "FAIL bad: exit 1\nFAIL: 1/1 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[3], r"^scenarios: not run here: FAIL: 1/1 scenarios, but no readable ")

    def test_a_pass_verdict_short_of_every_scenario_is_no_pass(self):
        self.evidence(None)
        r = self.main(Fake(scenarios=(0, "PASS a\nPASS: 1/2 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[3], r"^scenarios: not run here: PASS: 1/2 scenarios, but no readable ")

    def test_no_scenario_run_is_no_pass(self):
        r = self.main(Fake(scenarios=(0, "PASS: 0/0 scenarios\n", "")))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[3], "scenarios: not run here: no scenario ran (PASS: 0/0 scenarios)" + AS_CI)

    def test_a_repo_with_no_scenarios_is_not_run_here(self):
        os.makedirs(os.path.join(self.tmp, "src"))
        open(os.path.join(self.tmp, "src", "x.py"), "w").close()
        r, line = self.run_scenarios()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: not run here: scenarios.py run exit 2: no scenarios found. expected layout: "
                               ".ekit/scenarios/<slug>/SCENARIO.md + run.sh, run.py or run.ps1 (one of them)" + AS_CI)

    def test_a_runner_that_ends_with_no_verdict_line_is_not_run_here(self):
        crash = (1, "PASS a\n", "Traceback (most recent call last):\nOSError: [Errno 28] No space left on device\n")
        r = self.main(Fake(scenarios=crash))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.verdicts(r)[3], "scenarios: not run here: scenarios.py run exit 1: "
                                              "OSError: [Errno 28] No space left on device" + AS_CI)


    # #167: a failed scenario's transcript tail under its FAIL line, so CI's log names the cause
    def transcripts(self):
        """{id: transcript path} from the results.json the real run wrote"""
        with open(os.path.join(ci._runner().outdir(self.tmp), "results.json"), encoding="utf-8") as f:
            return {r["id"]: r["transcript"] for r in json.load(f)["scenarios"]}

    @staticmethod
    def under(out, line):
        """the indented lines printed right under `line`"""
        lines = out.splitlines()
        i = lines.index(line) + 1
        block = []
        while i < len(lines) and lines[i].startswith("  "):
            block.append(lines[i])
            i += 1
        return block

    def test_a_failed_scenario_prints_its_transcript_tail_under_its_fail_line(self):
        self.scenario("bad", 'echo "doing x"; echo "ASSERT FAILED: plan lines: expected [a] got [b]" >&2; exit 1')
        self.scenario("good", "exit 0")
        r, line = self.run_scenarios("--step", "scenarios")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 2 failed: bad (exit 1)" + AS_CI)  # the verdict as before
        block = self.under(r.stdout, "FAIL bad: exit 1")
        self.assertEqual(block[0], f"  transcript: {self.transcripts()['bad']} (last 10 of 10 lines)")
        self.assertEqual(block[1:3], ["  | command: bash run.sh",
                                      f"  | scenario: {os.path.join(os.path.realpath(self.tmp), '.ekit', 'scenarios', 'bad')}"])
        self.assertRegex(block[3], r"^  \| cwd: \S+")
        self.assertEqual(block[4:], ["  | --- stdout ---", "  | doing x", "  |", "  | --- stderr ---",
                                     "  | ASSERT FAILED: plan lines: expected [a] got [b]", "  |",
                                     "  | --- exit: 1 ---"])
        self.assertIn("FAIL bad: exit 1\n  transcript: ", r.stdout)
        self.assertEqual(self.under(r.stdout, "PASS good"), [])

    def test_a_long_transcript_is_cut_to_its_tail_keeping_its_last_assert_failed_line(self):
        # lib.sh's fail with captured output after it: the message is far above the last 40 lines
        self.scenario("noisy", 'echo "ASSERT FAILED: first" >&2; echo "ASSERT FAILED: base: exit 1" >&2; '
                               'for i in $(seq 1 60); do echo "out $i" >&2; done; '
                               'printf "%01000d\\n" 0 >&2; exit 1')
        r, line = self.run_scenarios("--step", "scenarios")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 1 failed: noisy (exit 1)" + AS_CI)
        block = self.under(r.stdout, "FAIL noisy: exit 1")
        self.assertEqual(block[:3], [f"  transcript: {self.transcripts()['noisy']} (its last ASSERT FAILED line, "
                                     "then the last 40 of 71 lines)", "  | ASSERT FAILED: base: exit 1", "  | ..."])
        self.assertEqual(block[3:], [f"  | out {i}" for i in range(24, 61)]
                         + ["  | " + "0" * 300 + "...", "  |", "  | --- exit: 1 ---"])

    def test_a_passing_or_unrunnable_scenario_prints_nothing_under_its_line(self):
        self.scenario("good", "exit 0")
        self.scenario("traced", 'echo "ASSERT FAILED: unrunnable here: strace is missing" >&2; exit 1')
        r, line = self.run_scenarios("--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: not run here: traced: strace is missing" + AS_CI)
        self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("  ")], [])

    def test_a_scenario_the_runner_could_not_run_prints_nothing_under_its_line(self):
        log = os.path.join(self.tmp, "win.log")
        with open(log, "w") as f:
            f.write("command: powershell run.ps1\n--- stdout ---\n\n--- stderr ---\n\n--- exit: None ---\n")
        self.evidence({"verdict": "NOT-RUN", "scenarios": [
            {"id": "good", "exit": 0}, {"id": "win", "exit": None, "transcript": log,
                                        "reason": "PowerShell is not on this machine (env)"}]})
        out = "PASS good\nNOT-RUN win: PowerShell is not on this machine (env)\nNOT-RUN: 1/2 scenarios\n"
        r = self.main(Fake(scenarios=(1, out, "")), "--step", "scenarios")
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: win: PowerShell is not on this machine (env)"
                                            + AS_CI])
        self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("  ")], [])

    def test_a_transcript_that_is_missing_or_unreadable_is_named_and_the_verdict_is_as_before(self):
        gone, folder = os.path.join(self.tmp, "gone.log"), os.path.join(self.tmp, "a-dir.log")
        os.makedirs(folder)
        timeout = {"id": "slow", "exit": None, "reason": "timeout after 1s"}
        cases = (  # (row, the line under its FAIL line, the verdict line)
            (dict(timeout, transcript=gone), f"  transcript: {gone} is missing",
             "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI),
            (dict(timeout), "  transcript: none named in results.json",
             "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI),
            (dict(timeout, transcript=folder), f"  transcript: {folder} is unreadable (IsADirectoryError: ",
             "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI),
            (dict(timeout, transcript=7), "  transcript: 7 is unreadable (TypeError: transcript 7 is not a path)",
             "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI),
            ({"id": "slow", "exit": 1, "reason": "timeout after 1s", "transcript": gone},
             f"  transcript: {gone} is missing", "scenarios: failed: 1 of 1 failed: slow (timeout after 1s)" + AS_CI),
        )
        for row, under, verdict in cases:
            with self.subTest(row=row):
                self.evidence({"verdict": "FAIL", "scenarios": [row]})
                r = self.main(Fake(scenarios=(1, f"FAIL slow: {row['reason']}\nFAIL: 0/1 scenarios\n", "")),
                              "--step", "scenarios")
                os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
                os.rmdir(os.path.join(self.tmp, ".git", "ekit"))
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("Traceback", r.stdout + r.stderr)
                self.assertEqual(self.verdicts(r), [verdict])
                block = self.under(r.stdout, f"FAIL slow: {row['reason']}")
                self.assertEqual(len(block), 1, block)
                self.assertTrue(block[0].startswith(under), block[0])

    def test_an_exit_failure_whose_transcript_is_gone_is_named_and_stays_not_run_here(self):
        gone = os.path.join(self.tmp, "gone.log")
        self.evidence({"verdict": "FAIL", "scenarios": [{"id": "bad", "exit": 1, "reason": "exit 1",
                                                         "transcript": gone}]})
        r = self.main(Fake(scenarios=(1, "FAIL bad: exit 1\nFAIL: 0/1 scenarios\n", "")), "--step", "scenarios")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(self.verdicts(r)[0], r"^scenarios: not run here: FAIL: 0/1 scenarios, but no readable "
                                              r"results.json \(FileNotFoundError: ")
        self.assertEqual(self.under(r.stdout, "FAIL bad: exit 1"), [f"  transcript: {gone} is missing"])

    def timed_out(self, text, out="FAIL slow: timeout after 1s\nFAIL: 0/1 scenarios\n"):
        """the step's output for one timed-out scenario whose transcript is `text` (str, or bytes as written)"""
        log = os.path.join(self.tmp, "slow.log")
        with open(log, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode())
        self.evidence({"verdict": "FAIL", "scenarios": [{"id": "slow", "exit": None, "reason": "timeout after 1s",
                                                         "transcript": log}]})
        r = self.main(Fake(scenarios=(1, out, "")), "--step", "scenarios")
        os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
        os.rmdir(os.path.join(self.tmp, ".git", "ekit"))
        return log, r

    def test_the_tail_keeps_each_line_once_finds_an_indented_assert_and_cuts_only_past_300_characters(self):
        lines = [f"l{i}" for i in range(41)]
        cases = (  # (transcript lines, what is printed under the FAIL line after its header, the header's parenthesis)
            # the last ASSERT FAILED line is the first of the last 40: printed once, in its place
            (["l0", "ASSERT FAILED: x"] + lines[2:], ["ASSERT FAILED: x"] + lines[2:], "last 40 of 41 lines"),
            # an indented one above the last 40 is still the scenario's ASSERT FAILED line
            (["  ASSERT FAILED: x"] + lines, ["  ASSERT FAILED: x", "..."] + lines[1:],
             "its last ASSERT FAILED line, then the last 40 of 42 lines"),
            # exactly 300 characters is not cut; 301 is
            (["a" * 300, "b" * 301], ["a" * 300, "b" * 300 + "..."], "last 2 of 2 lines"),
        )
        for text, shown, which in cases:
            with self.subTest(which=which, first=text[0][:20]):
                log, r = self.timed_out("\n".join(text) + "\n")
                self.assertEqual(self.under(r.stdout, "FAIL slow: timeout after 1s"),
                                 [f"  transcript: {log} ({which})"] + [("  | " + l).rstrip() for l in shown])

    def test_a_timed_out_scenario_whose_transcript_says_unrunnable_still_gets_its_tail(self):
        # only an `exit N` failure can be a missing tool: a timeout is the runner's FAIL, so its cause is shown
        text = "command: bash run.sh\n--- stdout ---\n\n--- stderr ---\nASSERT FAILED: unrunnable here: foo\n" \
               "\n--- exit: timeout ---\n"
        log, r = self.timed_out(text)
        self.assertEqual(self.under(r.stdout, "FAIL slow: timeout after 1s")[:1],
                         [f"  transcript: {log} (last 7 of 7 lines)"])
        self.assertIn("  | ASSERT FAILED: unrunnable here: foo", r.stdout)

    def test_a_run_with_no_verdict_line_prints_no_tail_from_an_earlier_results_json(self):
        # the runner writes results.json before its verdict line: without that line the file may be an earlier run's
        log, r = self.timed_out("ASSERT FAILED: an earlier run\n", out="FAIL slow: timeout after 1s\n")
        self.assertEqual(self.verdicts(r), ["scenarios: not run here: scenarios.py run exit 1: FAIL slow: timeout "
                                            "after 1s" + AS_CI])
        self.assertEqual(self.under(r.stdout, "FAIL slow: timeout after 1s"), [])

    def test_a_transcript_that_is_not_utf8_is_shown_with_replacement_characters(self):
        log, r = self.timed_out(b"out \xff here\n")
        self.assertEqual(self.under(r.stdout, "FAIL slow: timeout after 1s"), [
            f"  transcript: {log} (last 1 of 1 lines)", "  | out \ufffd here"])

    def test_a_row_that_gets_no_tail_or_only_a_note_does_not_stop_the_rows_after_it(self):
        later = os.path.join(self.tmp, "later.log")
        with open(later, "w") as f:
            f.write("ASSERT FAILED: later\n")
        unrunnable = os.path.join(self.tmp, "unrunnable.log")
        with open(unrunnable, "w") as f:
            f.write("--- stdout ---\n\n--- stderr ---\nASSERT FAILED: unrunnable here: foo\n\n--- exit: 1 ---\n")
        os.makedirs(os.path.join(self.tmp, "a-dir.log"))
        first = (  # (the first row, the runner's line for it or None)
            ({"id": "a", "exit": 0}, "PASS a"),
            ({"exit": 1, "reason": "exit 1"}, None),
            ({"id": "a", "exit": None, "reason": "timeout after 1s"}, "FAIL a: timeout after 1s"),
            ({"id": "a", "exit": None, "reason": "timeout after 1s", "transcript": os.path.join(self.tmp, "gone")},
             "FAIL a: timeout after 1s"),
            ({"id": "a", "exit": None, "reason": "timeout after 1s", "transcript": os.path.join(self.tmp, "a-dir.log")},
             "FAIL a: timeout after 1s"),
            ({"id": "a", "exit": 1, "reason": "exit 1", "transcript": unrunnable}, "FAIL a: exit 1"),
        )
        for row, said in first:
            with self.subTest(row=row):
                self.evidence({"verdict": "FAIL", "scenarios": [row, {"id": "z", "exit": None, "transcript": later,
                                                                      "reason": "timeout after 1s"}]})
                out = (f"{said}\n" if said else "") + "FAIL z: timeout after 1s\nFAIL: 0/2 scenarios\n"
                r = self.main(Fake(scenarios=(1, out, "")), "--step", "scenarios")
                os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
                os.rmdir(os.path.join(self.tmp, ".git", "ekit"))
                self.assertEqual(self.under(r.stdout, "FAIL z: timeout after 1s"), [
                    f"  transcript: {later} (last 1 of 1 lines)", "  | ASSERT FAILED: later"])

    def test_the_runners_own_output_is_shown_as_it_printed_it_its_stderr_on_stderr(self):
        r = self.main(Fake(scenarios=(0, "\n  note\nPASS a\nPASS: 1/1 scenarios\n\n", "  warn\n\n")),
                      "--step", "scenarios")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("== scenarios\n\n  note\nPASS a\nPASS: 1/1 scenarios\nscenarios: passed: 1/1 scenarios", r.stdout)
        self.assertEqual(r.stderr, "  warn\n")

    def test_results_of_another_shape_print_no_tail_and_never_crash(self):
        for doc in ({"scenarios": {"bad": {}}}, {"scenarios": ["bad"]}, ["bad"], {"scenarios": [{"reason": "x"}]}):
            with self.subTest(doc=doc):
                self.evidence(doc)
                r = self.main(Fake(scenarios=(1, "FAIL bad: exit 1\nFAIL: 0/1 scenarios\n", "")),
                              "--step", "scenarios")
                os.remove(os.path.join(self.tmp, ".git", "ekit", "results.json"))
                os.rmdir(os.path.join(self.tmp, ".git", "ekit"))
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("Traceback", r.stdout + r.stderr)
                self.assertEqual(self.under(r.stdout, "FAIL bad: exit 1"), [])


    # #168
    def test_a_scenario_that_needs_pytest_on_python3_fails_as_in_ci(self):
        # the developer's python3 has pytest; CI's has none. The step's python3 (here the fake venv's stand-in, whose
        # `import pytest` fails) is first on PATH, so the scenario fails here as it does in CI
        self.scenario("needs-pytest", 'python3 -c "import pytest" || { echo "ASSERT FAILED: no pytest on python3" >&2; '
                                      'exit 1; }; [ "$CI" = true ] || exit 2')
        self.scenario("ci", '[ "$CI" = true ] || { echo "ASSERT FAILED: CI is [$CI]" >&2; exit 1; }')
        r, line = self.run_scenarios("--step", "scenarios")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(line, "scenarios: failed: 1 of 2 failed: needs-pytest (exit 1) "
                               "(python3 without pytest, CI=true)")
        self.assertIn("  | ASSERT FAILED: no pytest on python3", r.stdout)


class AsCI(Tmp):
    """#168: the scenarios step runs every scenario as the tests workflow's scenarios job does: a python3 with no pytest
    first on PATH (a fresh venv, which sees no site-packages of the python3 that made it) and CI=true."""

    def test_the_runner_runs_on_a_fresh_venvs_python3_first_on_path_with_ci_true(self):
        fake = Fake()
        with mock.patch.dict(os.environ, CI="", PATH="/usr/bin"):
            r = self.main(fake, "--step", "scenarios")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), ["scenarios: passed: 2/2 scenarios (python3 without pytest, CI=true)"])
        venv = fake.venv_dir
        py = os.path.join(venv, "bin", "python3")
        self.assertEqual([a for a, _ in fake.calls if a[0] != "git"],
                         [[sys.executable, "-I", "-m", "venv", "--without-pip", venv], [py, "-c", ci.NO_PYTEST],
                          [py, "-I", RUNNER, "--repo", self.tmp, "run", "--by", "ci-local scenarios step", "--jobs",
                           str(os.cpu_count() or 1)]])
        for argv, env in fake.envs:
            with self.subTest(argv=argv[:2]):
                self.assertEqual(env["PATH"], os.path.join(venv, "bin") + os.pathsep + "/usr/bin")
                self.assertEqual(env["CI"], "true")
        self.assertEqual([a[:2] for a, _ in fake.envs], [[py, "-c"], [py, "-I"]])
        self.assertFalse(os.path.exists(venv))  # a throwaway: gone once the step ends

    def test_the_probe_exits_1_when_python_finds_pytest_and_0_when_not(self):
        for spec, rc in ((object(), True), (None, False)):
            with self.subTest(spec=spec):
                with mock.patch("importlib.util.find_spec", return_value=spec) as find:
                    with self.assertRaises(SystemExit) as e:
                        exec(ci.NO_PYTEST, {})
                self.assertEqual(e.exception.code, rc)
                find.assert_called_once_with("pytest")

    def test_no_python3_without_pytest_is_not_run_here_naming_why_and_runs_no_scenario(self):
        cases = (  # (fake, the verdict line's detail after `scenarios: not run here: `)
            (dict(venv=(1, "", "Error: Command '[...]' returned non-zero exit status 1.\n")),
             "no python3 without pytest here: python3 -m venv exit 1: Error: Command '[...]' returned non-zero "
             "exit status 1."),
            (dict(venv=(127, "", "")), "no python3 without pytest here: python3 -m venv exit 127: no output"),
            (dict(nopytest=(1, "", "")), "no python3 without pytest here: the venv's python3 finds pytest "
                                         "(PYTHONPATH?)"),
            (dict(nopytest=(126, "", "permission denied\n")),
             "no python3 without pytest here: the venv's python3 exit 126: permission denied"),
        )
        for kw, detail in cases:
            for extra in ((), ("--unrunnable-ok",)):
                with self.subTest(kw=kw, extra=extra):
                    fake = Fake(**kw)
                    r = self.main(fake, "--step", "scenarios", *extra)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertEqual(self.verdicts(r), [f"scenarios: not run here: {detail}"])
                    self.assertEqual(fake.step("scenarios"), [])  # never a run on the developer's python3


class Steps(Tmp):
    """--step picks the steps (#116: the tests workflow's scenarios job runs ci-local's scenarios step alone)."""

    def test_one_step_runs_that_step_alone(self):
        fake = Fake()
        r = self.main(fake, "--step", "scenarios")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), ["scenarios: passed: 2/2 scenarios" + AS_CI])
        self.assertEqual(fake.kinds, ["scenarios"])

    def test_steps_named_out_of_order_run_in_ci_order(self):
        fake = Fake()
        r = self.main(fake, "--step", "r3", "--step", "mech")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.verdicts(r), [f"mech: passed: all pass {HEAD}", f"r3: passed: all pass {HEAD}"])
        self.assertEqual(fake.kinds, ["mech", "r3"])

    def test_an_unknown_step_is_a_usage_error_and_runs_nothing(self):
        fake = Fake()
        r = self.main(fake, "--step", "lint")
        self.assertEqual(r.returncode, 2)
        self.assertIn("invalid choice: 'lint'", r.stderr)
        self.assertEqual(fake.kinds, [])


class LeftOut(Tmp):
    """#156: a partial run on a change under scripts/ ends naming the steps --step left out, as verification debt.
    The exit code stays what the steps that ran give."""

    def changed(self, *paths):
        return 0, "".join(p + "\n" for p in paths), ""

    def test_mech_and_suite_on_a_scripts_change_end_naming_r3_and_scenarios_as_not_run_here(self):
        fake = Fake(diff=self.changed("README.md", "scripts/ci-local.py"))
        r = self.main(fake, "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "not run here for this base: r3, scenarios (left out by --step; "
                                                    "a change under scripts/ runs every step: verification debt)")


    def test_a_diff_git_cannot_read_ends_naming_the_left_out_steps_and_why(self):
        fake = Fake(diff=(128, "", "fatal: no merge base\n"))
        r = self.main(fake, "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "not run here for this base: r3, scenarios (left out by --step; "
                                                    "the change could not be read (fatal: no merge base), so it may "
                                                    "be under scripts/: verification debt)")

    def test_a_failed_diff_with_nothing_on_stderr_names_gits_exit_code(self):
        r = self.main(Fake(diff=(128, "", "")), "--step", "scenarios")
        self.assertEqual(r.stdout.splitlines()[-1], "not run here for this base: mech, suite, r3 (left out by --step; "
                                                    "the change could not be read (git exit 128), so it may be under "
                                                    "scripts/: verification debt)")

    def test_a_diff_that_git_exits_1_on_could_not_be_read(self):
        r = self.main(Fake(diff=(1, "", "error: could not access 'x'\n")), "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "not run here for this base: r3, scenarios (left out by --step; "
                                                    "the change could not be read (error: could not access 'x'), so it "
                                                    "may be under scripts/: verification debt)")

    def test_mech_alone_names_suite_r3_and_scenarios_in_ci_order(self):
        r = self.main(Fake(diff=self.changed("scripts/x.py")), "--step", "mech")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-2:], [
            f"mech: passed: all pass {HEAD}",
            "not run here for this base: suite, r3, scenarios (left out by --step; a change under scripts/ runs every "
            "step: verification debt)"])

    def test_the_change_read_is_base_to_head_from_their_merge_base_as_mech_and_r3_see_it(self):
        fake = Fake(diff=self.changed("scripts/x.py"))
        self.main(fake, "--step", "mech")
        diffs = [a for a, _ in fake.calls if "diff" in a]
        self.assertEqual(diffs, [["git", "-c", "core.quotePath=true", "-C", self.tmp, "diff", "--no-ext-diff",
                                  "--no-renames", "--name-only", f"{BASE}...{HEAD}"]])

    def test_every_step_run_has_no_such_line_whatever_changed(self):
        for extra in ((), ("--step", "mech", "--step", "suite", "--step", "r3", "--step", "scenarios")):
            with self.subTest(extra=extra):
                fake = Fake(diff=self.changed("scripts/x.py"))
                r = self.main(fake, *extra)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1], "scenarios: passed: 2/2 scenarios" + AS_CI)
                self.assertNotIn("not run here", r.stdout)

    def test_a_partial_run_on_a_change_outside_scripts_has_no_such_line(self):
        fake = Fake(diff=self.changed("README.md", "tests/scripts/x.py", "docs/scripts/y.md", "skills/a/SKILL.md"))
        r = self.main(fake, "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "suite: passed: Ran 4 tests in 0.1s (Python 3.14)")
        self.assertNotIn("not run here", r.stdout)

    def test_a_name_that_only_starts_with_scripts_is_not_under_scripts(self):
        for name in ("scriptsX/a.py", "scripts", '"scripts\\351/a.py"'):  # the last: git's quoting of scripts\xe9/
            with self.subTest(name=name):
                r = self.main(Fake(diff=self.changed(name)), "--step", "mech", "--step", "suite")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1], "suite: passed: Ran 4 tests in 0.1s (Python 3.14)")

    def test_the_line_leaves_a_failed_partial_runs_exit_1(self):
        fake = Fake(diff=self.changed("scripts/x.py"), suite=(1, "", "boom\n"))
        r = self.main(fake, "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-2:], [
            "suite: failed: no `Ran` line, boom (Python 3.14)",
            "not run here for this base: r3, scenarios (left out by --step; a change under scripts/ runs every step: "
            "verification debt)"])

    def test_the_tests_workflows_scenarios_job_exits_as_before_on_a_scripts_change(self):
        fake = Fake(diff=self.changed("scripts/x.py"))
        r = self.main(fake, "--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-2:], [
            "scenarios: passed: 2/2 scenarios" + AS_CI,
            "not run here for this base: mech, suite, r3 (left out by --step; a change under scripts/ runs every step: "
            "verification debt)"])


class LeftOutRealGit(Tmp):
    """#156 on a real repo: git answers the git calls (run_cmd, as a run with no fake does), the fake every step."""

    def git(self, *argv, stdin=b""):
        """git in the repo; argv may hold bytes (a name that is not UTF-8). Its stdout, as bytes."""
        return subprocess.run(["git", "-C", self.tmp, "-c", "user.name=t", "-c", "user.email=t@t", *argv],
                              check=True, capture_output=True, input=stdin).stdout

    def head_adds(self, *names):
        """main holds one file; HEAD, a branch off it, adds each name (bytes) as an empty file. The names go into
        git's index by plumbing, never onto the disk (macOS refuses a name that is not UTF-8), each marked
        skip-worktree, so no git command looks for it there and `git status --porcelain` stays empty, as for a clean
        checkout of HEAD."""
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.quotePath", "false")  # a user's config that has git print such a name raw
        open(os.path.join(self.tmp, "README.md"), "w").close()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("checkout", "-q", "-b", "claude/x")
        blob = self.git("hash-object", "-w", "--stdin").decode().strip()
        for name in names:  # skip-worktree before the commit: no git command then stats the name (#156, macOS)
            self.git("update-index", "--add", "--cacheinfo", f"100644,{blob},".encode() + name)
            self.git("update-index", "--skip-worktree", b"--", name)
        self.git("commit", "-q", "-m", "head")
        self.assertEqual(self.git("status", "--porcelain"), b"")
        self.assertEqual(self.git("diff", "--name-only", "-z", "main...HEAD"), b"".join(n + b"\0" for n in names))
        fake = Fake()
        return lambda argv, cwd=None, env=None: ci.run_cmd(argv, cwd) if argv[0] == "git" else fake(argv, cwd, env)

    def test_a_name_that_is_not_utf8_outside_scripts_runs_every_step_named_and_prints_no_line(self):
        r = self.main(self.head_adds(b"docs/caf\xe9.md"), "--step", "mech", "--step", "suite")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "suite: passed: Ran 4 tests in 0.1s (Python 3.14)")
        self.assertNotIn("not run here", r.stdout)

    def test_a_name_that_is_not_utf8_under_scripts_ends_naming_the_left_out_steps(self):
        r = self.main(self.head_adds(b"scripts/caf\xe9.py"), "--step", "scenarios", "--unrunnable-ok")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-2:], [
            "scenarios: passed: 2/2 scenarios" + AS_CI,
            "not run here for this base: mech, suite, r3 (left out by --step; a change under scripts/ runs every step: "
            "verification debt)"])

class Dirty(Tmp):
    def test_uncommitted_changes_are_named_as_not_in_mech_and_r3(self):
        r = self.main(Fake(dirty=" M scripts/x.py\n"))
        self.assertEqual(r.returncode, 0)
        self.assertIn(f"ci-local: uncommitted changes are not in mech and r3 (they test {HEAD})\n", r.stderr)

    def test_a_clean_tree_has_no_such_line(self):
        r = self.main(Fake())
        self.assertNotIn("uncommitted", r.stderr)


if __name__ == "__main__":
    unittest.main()
