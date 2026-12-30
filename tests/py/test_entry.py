"""The kit's one entry command (#181): scripts/ekit.py runs every kit tool, says what to do next when one refuses or
fails, prints the finish report's lines in one call, and is findable from a skill folder alone (hookless installs).

Everything runs in this process (`ekit.main(argv)`), as R3 needs (#35)."""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

ekit = _kit.load("ekit")


def run(*argv):
    return _kit.run_cli(argv, main=ekit.main)


class Repo:
    """a throwaway git repo with one commit, on branch `work`; its state in a temp EKIT_STATE"""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.top)
        self.git("init", "-q", "-b", "work")
        self.write("app.txt", "v1\n")
        self.commit("one")
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(tmp.name), "state"),
                                           "EKIT_PY": "python3"})
        env.start()
        test.addCleanup(env.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.top, *args], check=True, capture_output=True, text=True).stdout

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false", "commit", "-qm", msg)


class Dispatch(unittest.TestCase):
    """`ekit <tool> <args>` is `<tool>.py <args>`: its output and exit code, then a next step when it refuses or fails."""

    def test_a_tool_runs_with_its_own_words_and_exit_code(self):
        repo = Repo(self)
        r = run("task-verify", "--repo", repo.top, "declare", "--", "true")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("`true` is a verify command of branch `work`", r.stderr)
        r = run("task-verify", "--repo", repo.top, "check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("`true`: no run recorded", r.stdout)

    def test_every_script_with_a_main_block_is_a_tool_and_the_hooks_and_helpers_are_not(self):
        tools = ekit.tools()
        for name in ("task-verify", "preflight", "scenarios", "mech-review", "verified-commit", "orch-status",
                     "mech-summary", "r3-local", "ci-local"):
            self.assertIn(name, tools)
        for name in ("ekit", "session-start", "finish-gate", "failure-match", "shells", "launcher"):
            self.assertNotIn(name, tools)

    def test_an_unknown_tool_is_refused_with_the_list_of_tools(self):
        r = run("no-such-tool")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no tool `no-such-tool`", r.stderr)
        self.assertIn("task-verify", r.stderr)
        self.assertIn("report", r.stderr)

    def test_no_words_prints_the_usage_and_the_tools(self):
        r = run()
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage:", r.stderr)
        self.assertIn("scenarios", r.stderr)


class NextStep(unittest.TestCase):
    """A tool that refuses or fails ends with one `[ekit] Next:` line on stderr; one that passes prints none."""

    def setUp(self):
        self.repo = Repo(self)

    def tv(self, *argv):
        return run("task-verify", "--repo", self.repo.top, *argv)

    def test_a_pass_prints_no_next_step(self):
        self.tv("declare", "--", "true")
        r = self.tv("run", "--", "true")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Next:", r.stderr)

    def test_no_verify_command_names_declare_through_the_entry_command(self):
        r = self.tv("check")
        self.assertEqual(r.returncode, 4)
        self.assertIn("[ekit] Next: declare the branch's verify commands", r.stderr)
        self.assertIn(f"{ekit.entry()} task-verify --repo {self.repo.top} declare -- '<command>'", r.stderr)

    def test_a_red_check_names_the_run_and_the_report(self):
        self.tv("declare", "--", "false")
        r = self.tv("finish")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{ekit.entry()} task-verify --repo {self.repo.top} run -- '<command>'", r.stderr)
        self.assertIn(f"{ekit.entry()} report --repo {self.repo.top}", r.stderr)

    def test_a_failed_run_goes_to_failure_triage(self):
        self.tv("declare", "--", "false")
        r = self.tv("run", "--", "false")
        self.assertEqual(r.returncode, 1)
        self.assertIn("[ekit] Next: the command failed: classify it with the failure-triage skill", r.stderr)

    def test_a_run_whose_command_exits_with_a_code_task_verify_also_uses_is_still_a_failed_command(self):
        """`run` exits with its command's code: a test exiting 2, 3 or 4 is no refusal, sandbox or missing declare"""
        for code in (2, 3, 4):
            with self.subTest(code=code):
                cmd = f"exit {code}"
                self.tv("declare", "--", cmd)
                r = self.tv("run", "--", cmd)
                self.assertEqual(r.returncode, code)
                self.assertIn("[ekit] Next: the command failed: classify it with the failure-triage skill", r.stderr)

    def test_a_command_this_machine_cannot_run_is_debt_or_an_install(self):
        cmd = "python3 -m ekit_no_such_module_181"
        self.tv("declare", "--", cmd)
        r = self.tv("run", "--", cmd)
        self.assertEqual(r.returncode, 5)
        self.assertIn("[ekit] Next: this machine lacks what the line above names", r.stderr)

    def test_a_read_only_store_says_run_it_outside_the_sandbox(self):
        with mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.repo.top, "app.txt", "under-a-file")}):
            r = self.tv("declare", "--", "true")
        self.assertEqual(r.returncode, 3)
        self.assertIn("[ekit] Next: the sandbox keeps the git dir read-only", r.stderr)

    def test_a_usage_refusal_points_at_the_usage_line(self):
        r = self.tv("frobnicate")
        self.assertEqual(r.returncode, 2)
        self.assertIn("[ekit] Next: the words were refused", r.stderr)

    def test_a_tool_with_no_specific_step_gets_the_general_one(self):
        r = run("verified-commit", "--expect", "abc", os.path.join(self.repo.top, "no-such-result.json"), self.repo.top)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("usage:", r.stderr)
        self.assertIn("[ekit] Next: verified-commit exited 2: the lines above say why. Run any command they name; a "
                      "red test or check: classify it with the failure-triage skill before editing code.", r.stderr)

    def test_a_usage_refusal_of_any_tool_names_its_usage_line(self):
        r = run("verified-commit")
        self.assertEqual(r.returncode, 2)
        self.assertIn("[ekit] Next: the words were refused: the usage line above names the ones verified-commit takes",
                      r.stderr)

    def test_each_tool_verb_and_exit_code_gets_its_own_next_step(self):
        """the step decided from the call's words, its exit code and what the tool wrote: one row per branch, each
        Next line whole"""
        e, d = ekit.entry(), self.repo.top
        triage = "classify it with the failure-triage skill before editing code"
        declare = (f"declare the branch's verify commands first: `{e} task-verify --repo {d} declare -- '<command>'` "
                   f"once per command (its test, build and lint), then run each with `run --`.")
        fix = (f"make each command named above pass on the files as they are: fix what is red ({triage}), run it with "
               f"`{e} task-verify --repo {{}} run -- '<command>'`, then `{e} report --repo {{}}`.")
        failed = f"the command failed: {triage}, then run it again the same way."
        exited = ("{} exited {}: the lines above say why. Run any command they name; a red test or check: " + triage +
                  ". The same blocker three times (a missing tool, auth, a denied command): stop and tell the user the "
                  "exact command.")
        rows = (
            ("task-verify", ["--repo", d], 4, "", declare),
            ("task-verify", ["--repo", d, "status"], 4, "", declare),
            ("task-verify", ["--repo", d, "check"], 1, "", fix.format(d, d)),
            ("task-verify", ["--repo", d, "finish"], 1, "", fix.format(d, d)),
            ("task-verify", ["--session", "s1", "--repo", d, "check"], 1, "", fix.format(d, d)),
            ("task-verify", ["--repo", d, "--session", "s1", "finish"], 1, "", fix.format(d, d)),
            ("task-verify", ["check", "--", "--repo", d], 1, "", fix.format(".", ".")),
            ("task-verify", ["--repo", d, "run", "--", "make test"], 1, "", failed),
            ("task-verify", ["--repo", d, "run", "--", "make test"], 4, "", failed),
            ("task-verify", ["--repo", d, "run", "--", "make"], 5, "`make` is n/a (env): ...",
             "this machine lacks what the line above names: install it and run again, or list the command as "
             "verification debt (`<cmd> → <reason> → <where to rerun>`)."),
            ("task-verify", ["--repo", d, "declare", "--", "make"], 3, "nothing recorded, cannot write /x: denied",
             "the sandbox keeps the git dir read-only: run the same command outside the sandbox, as the line above "
             "spells it."),
            ("task-verify", ["--repo", d, "status"], 1, "", exited.format("task-verify", 1)),
            ("task-verify", ["frob"], 2, "usage: task-verify.py [--repo DIR] ...",
             f"the words were refused: the usage line above names the ones task-verify takes. Fix the call and run it "
             f"again (`{e}` alone lists the tools)."),
            ("scenarios", ["--repo", d, "check"], 1, "",
             f"run every scenario on the files as they are: `{e} scenarios --repo {d} run`, then check again. A FAIL: "
             f"{triage}."),
            ("scenarios", ["--repo", d, "check"], 2, "", exited.format("scenarios", 2)),
            ("scenarios", ["--repo", d, "run"], 1, "", f"a scenario failed: {triage}, then run them all again."),
            ("scenarios", ["--repo", d, "run"], 2, "", exited.format("scenarios", 2)),
            ("scenarios", ["--repo", d, "list"], 1, "", exited.format("scenarios", 1)),
            ("scenarios", ["--repo", d, "run"], 1, "CANNOT FAIL x\nnext: tighten its assertion",
             f"do what the runner's `next:` line above says; its commands run through this one: `{e} scenarios --repo "
             f"{d} <words>`."),
            ("preflight", ["check"], 1, "", exited.format("preflight", 1)),
            ("preflight", ["run"], 1, "", exited.format("preflight", 1)),
        )
        for tool, args, rc, said, whole in rows:
            with self.subTest(tool=tool, args=args, rc=rc):
                step = ekit.next_step(tool, args, rc, said)
                self.assertEqual(step, whole)
                self.assertNotIn("\n", step)  # one `[ekit] Next:` line

    def test_mech_review_doctor_and_drift_say_what_a_fail_entry_asks(self):
        """#183: ci-doctor lists no exit code of doctor or drift; the Next line says, whole, what a `fail` entry asks"""
        e, d = ekit.entry(), self.repo.top
        doctor = (f"doctor gave a `fail` entry: go by its result's `mode` (ci-doctor's Diagnose step). `adopt`: do what "
                  f"each entry's `hint` says, commit, then run `{e} mech-review doctor --repo {d}` again; `ask`: ask "
                  f"the user which project, never pick one; `setup` or `repair`: follow that mode's file; null: read the "
                  f"entry. A hint that asks for a newer Python: run doctor with that Python in place of the entry "
                  f"command's own Python; none here: stop and report it.")
        drift = ("drift found a manifest no stack plan entry covers: give its folder an entry in "
                 "`.ekit/stack-plan.toml` or put it under `ignore` (ci-doctor's Stack plan section), commit, then run "
                 "the same drift command again.")
        exited = ("mech-review exited {}: the lines above say why. Run any command they name; a red test or check: "
                  "classify it with the failure-triage skill before editing code. The same blocker three times (a "
                  "missing tool, auth, a denied command): stop and tell the user the exact command.")
        rows = (
            (["doctor", "--repo", d], 1, "", doctor),
            (["doctor", "--repo", d, "--stack", "java"], 1, "", doctor),
            (["drift", "--repo", d, "--base", "HEAD", "--head", "HEAD"], 1, "", drift),
            (["drift", "--repo", d, "--base", "HEAD", "--head", "HEAD"], 2,
             "mech-review: .ekit/stack-plan.toml: entry 1: no name", exited.format(2)),
            (["doctor", "--repo", d], 2, "mech-review: not a git repo", exited.format(2)),
            (["r2", "--repo", d, "--base", "HEAD", "--head", "HEAD", "--stack", "python"], 1, "", exited.format(1)),
        )
        for args, rc, said, whole in rows:
            with self.subTest(args=args, rc=rc):
                step = ekit.next_step("mech-review", args, rc, said)
                self.assertEqual(step, whole)
                self.assertNotIn("\n", step)  # one `[ekit] Next:` line

    def test_mech_head_says_where_fail_entries_and_a_refusal_go(self):
        """#184: the orchestrate-agent skill lists no exit code of mech-head; the Next line says, whole, what each asks"""
        d = self.repo.top
        call = ["--repo", d, "--base", "main", "--head", "abc123"]
        refused = ("the result is not the named head's: no review. Send the refusal line above, verbatim, to the agent "
                   "whose review request named the head; review its next request, for the commit its worktree is at.")
        rows = (
            (call, 1, "", "the result above has a `fail` entry: send each one, verbatim, to the agent whose head this "
                          "is, with the review's must-fix findings (orchestrate-agent's review relay)."),
            (call, 3, "refused: the worktree's head x is not the result's head y", refused),
            (call + ["--pushed"], 3, "refused: the remote tip of origin/x y is not the result's head z",
             refused + " Until it passes, no push counts as verified."),
            ([*call, "--pushed"], 3, f"refused: {'a' * 40} is not pushed (origin has no fix; the upstream of fix is "
                                     "origin/main)\n",
             "the branch is not pushed, as the line above says. Run this call with `--pre-push` in place of "
             "`--pushed`: a pass ends with the push command, or says why there is none. Push with it, then run this "
             "call again. A detached HEAD or a missing remote gets no command: check the branch out or add the remote "
             "first. Until this call passes, no push counts as verified."),
            (call, 4, "refused: cannot ask origin for x's tip: offline",
             "the check could not tell which commit this is: the line above says why (a remote that cannot be asked, a "
             "head that names no commit, a path that is no git worktree). Fix that and run the same call again; until "
             "it passes, no review and no push. It is no fault of the agent's: never send it to the agent."),
            (call, 2, "mech-head: no result: the stack plan runs 2 stacks: ...",
             "no mech-review result: the line above says why. A stack plan with several stacks: one call per stack, "
             "with the flags it names. A project that `stack: auto` cannot settle: never pick one; ask the user, or have "
             "the repo's mech-review caller name its `stack` and `project-dir`. A stack without mech checks: list "
             "`mech-review: unsupported stack` as verification debt and go on to review."),
        )
        for args, rc, said, whole in rows:
            with self.subTest(args=args, rc=rc):
                self.assertEqual(ekit.next_step("mech-head", args, rc, said), whole)
        usage = ekit.next_step("mech-head", call, 2, "usage: mech-head [-h] ...")  # argparse's, not mech-head's
        self.assertIn("the words were refused", usage)
        self.assertNotIn("no mech-review result", usage)
        self.assertIn("mech-head", ekit.tools())

    def test_a_drift_through_the_entry_names_the_fix(self):
        self.repo.write("pyproject.toml", "[project]\nname = 'x'\n")
        self.repo.write("web/package.json", "{}\n")
        self.repo.write(".ekit/stack-plan.toml",
                        '[[stack]]\nname = "py"\nfolder = "."\nadapter = "python"\nstatus = "current"\n')
        self.repo.commit("plan")
        r = run("mech-review", "drift", "--repo", self.repo.top, "--base", "HEAD", "--head", "HEAD", "--format", "text")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("web/package.json", r.stdout)
        self.assertIn("[ekit] Next: drift found a manifest no stack plan entry covers", r.stderr)

    def test_a_tool_exits_as_python_would_and_gets_a_next_step_only_when_not_0(self):
        """sys.exit(): no code is 0, a message is printed and is 1 (rows: what the tool's main block does)"""
        def returns():
            return None

        def exits(code):
            def tool():
                raise SystemExit(code)
            return tool

        def reads_its_stderr():
            print(f"encoding {sys.stderr.encoding!r}, a tty: {sys.stderr.isatty()}", file=sys.stderr)

        rows = ((returns, 0, None), (exits(None), 0, None), (exits(0), 0, None), (exits(3), 3, None),
                (exits("ekit_181: the store is gone"), 1, "ekit_181: the store is gone"),
                (reads_its_stderr, 0, "encoding None, a tty: False"))
        for body, rc, said in rows:
            with self.subTest(body=body.__name__, rc=rc):
                with mock.patch.object(ekit.runpy, "run_path", lambda path, run_name: body()):
                    r = run("preflight", "--env")
                self.assertEqual(r.returncode, rc, r.stderr)
                self.assertEqual("[ekit] Next:" in r.stderr, rc != 0, r.stderr)
                if said:
                    self.assertIn(said, r.stderr)

    def test_the_words_come_from_the_command_line_when_none_are_passed(self):
        err = io.StringIO()
        with mock.patch.object(ekit.sys, "argv", ["ekit.py", "no-such-tool-181"]), contextlib.redirect_stderr(err):
            rc = ekit.main()
        self.assertEqual(rc, 2)
        self.assertIn("no tool `no-such-tool-181`", err.getvalue())

    def test_a_crash_in_report_is_named_the_same_way(self):
        with mock.patch.object(ekit, "report", side_effect=KeyError("gone")):
            r = run("report")
        self.assertEqual(r.returncode, 1)
        self.assertIn("KeyError: 'gone'", r.stderr)
        self.assertIn("[ekit] Next: report crashed: a bug in the kit", r.stderr)

    def test_a_crash_is_named_as_a_kit_bug_with_its_traceback(self):
        def boom(path, run_name):
            raise ZeroDivisionError("boom")
        with mock.patch.object(ekit.runpy, "run_path", boom):
            r = run("preflight", "--env")
        self.assertEqual(r.returncode, 1)
        self.assertIn("ZeroDivisionError: boom", r.stderr)
        self.assertIn("[ekit] Next: preflight crashed: a bug in the kit, not in your work", r.stderr)
        self.assertIn("https://github.com/EricleungDK/ekit/issues", r.stderr)


class ScenarioVerdicts(unittest.TestCase):
    """#182: the runner says what each verdict means and what to run next in its own `next:` line (test_scenarios
    TestNextLines); the entry command's Next line points at it, and still sends a failing scenario to failure-triage."""

    def setUp(self):
        self.repo = Repo(self)

    def scenario(self, sid, body):
        self.repo.write(f".ekit/scenarios/{sid}/SCENARIO.md", "- story: s\n")
        self.repo.write(f".ekit/scenarios/{sid}/run.py", body)

    def runner(self, *words):
        return run("scenarios", "--repo", self.repo.top, *words)

    def test_a_verdict_with_the_runners_own_next_line_is_pointed_at_it(self):
        self.scenario("lists", "print('ok')\n")
        r = self.runner("can-fail", "HEAD")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("CANNOT FAIL lists: passes on baseline HEAD", r.stdout)
        self.assertEqual(r.stderr.splitlines()[-2:], [
            "next: a CANNOT FAIL scenario passes without the change, so it proves nothing about it: tighten its "
            "assertion until it fails on the baseline, then run `can-fail HEAD` again. One that guards only "
            "behaviour older than the baseline may stay as it is.",
            f"[ekit] Next: do what the runner's `next:` line above says; its commands run through this one: "
            f"`{ekit.entry()} scenarios --repo {self.repo.top} <words>`."])

    def test_a_failing_scenario_still_goes_to_failure_triage(self):
        self.scenario("lists", "raise SystemExit(1)\n")
        r = self.runner("run")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertNotIn("next:", r.stderr)
        self.assertIn("[ekit] Next: a scenario failed: classify it with the failure-triage skill", r.stderr)


class Hookless(unittest.TestCase):
    """An install without hooks finds the entry command from the skill folder alone: each skill on the entry command
    keeps entry.md, a copy of ekit.FALLBACK, its one source."""

    def test_every_skill_that_names_the_entry_command_keeps_an_exact_copy(self):
        self.assertEqual(ekit.drifted(_kit.ROOT), [])
        self.assertIn("finish", ekit.on_entry(_kit.ROOT))

    def test_a_drifted_or_missing_copy_is_named(self):
        with tempfile.TemporaryDirectory() as root:
            # a-good sorts first: the copies after a good one are checked too
            for name, copy in (("a-good", ekit.FALLBACK), ("drift", ekit.FALLBACK.replace("ekit.py", "ekit2.py")),
                               ("gone", None)):
                os.makedirs(os.path.join(root, "skills", name))
                with open(os.path.join(root, "skills", name, "SKILL.md"), "w") as f:
                    f.write("With no such line, [entry.md](entry.md) says what the entry command is.\n")
                if copy is not None:  # as git checks it out on every OS: no newline translation (drifted reads so)
                    with open(os.path.join(root, "skills", name, "entry.md"), "w", encoding="utf-8", newline="") as f:
                        f.write(copy)
            os.makedirs(os.path.join(root, "skills", "0-no-skill-md"))  # sorts first; the skills after it still count
            os.makedirs(os.path.join(root, "skills", "off"))  # a skill not on the entry command needs no copy
            with open(os.path.join(root, "skills", "off", "SKILL.md"), "w") as f:
                f.write("no entry here\n")
            self.assertEqual(ekit.drifted(root), [os.path.join("skills", "drift", "entry.md"),
                                                  os.path.join("skills", "gone", "entry.md")])

    def test_the_text_names_the_session_line_the_plugin_folder_and_the_home_clone_on_every_os(self):
        text = ekit.FALLBACK
        self.assertIn("`[ekit] Entry command:`", text)
        self.assertIn("scripts/ekit.py", text)
        self.assertIn('python3 -I "$HOME/.ekit/scripts/ekit.py"', text)
        self.assertIn("git clone --depth 1 https://github.com/EricleungDK/ekit \"$HOME/.ekit\"", text)
        self.assertIn("`py -3`", text)

    @unittest.skipIf(os.name == "nt", "the POSIX spelling; Windows: tests/windows-smoke.py")
    def test_the_home_clone_command_runs_the_entry(self):
        """the command the text gives, with $HOME pointing at a folder whose .ekit is this checkout"""
        with tempfile.TemporaryDirectory() as home:
            _kit.symlink(self, _kit.ROOT, os.path.join(home, ".ekit"))
            p = subprocess.run(["sh", "-c", 'python3 -I "$HOME/.ekit/scripts/ekit.py"'], capture_output=True,
                               text=True, env={**os.environ, "HOME": home})
        self.assertEqual(p.returncode, 2)
        self.assertIn("task-verify", p.stderr)


class FinishOnTheEntry(unittest.TestCase):
    """The finish skill is the first on the entry command: no command to build, no lines to assemble by hand."""

    def text(self):
        with open(os.path.join(_kit.ROOT, "skills", "finish", "SKILL.md"), encoding="utf-8") as f:
            return f.read()

    def test_no_placeholder_for_the_python_or_the_kit_and_no_python_fallback_rule(self):
        text = self.text()
        for gone in ("<py>", "<kit>", "py -3", "python3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:",
                     "preflight.py", "task-verify.py --repo"):
            self.assertNotIn(gone, text)

    def test_it_runs_the_tools_through_the_entry_command_and_pastes_reports_lines(self):
        text = " ".join(self.text().split())
        self.assertIn("`[ekit] Entry command:`", text)
        self.assertIn("[entry.md](entry.md)", text)
        self.assertIn("`ekit report --repo <checkout>`", text)
        self.assertIn("`ekit task-verify --repo <checkout> declare -- <command>`", text)


class TasteItOnTheEntry(unittest.TestCase):
    """#182: taste-it and its drivers.md run the runner through the entry command, and leave its verdicts to its output."""

    def text(self, name):
        with open(os.path.join(_kit.ROOT, "skills", "taste-it", name), encoding="utf-8") as f:
            return f.read()

    def test_no_placeholder_for_the_python_or_the_kit_and_no_python_fallback_rule(self):
        for name in ("SKILL.md", "drivers.md"):
            for gone in ("<py>", "<kit>", "py -3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:",
                         "scenarios.py"):
                with self.subTest(name=name, gone=gone):
                    self.assertNotIn(gone, self.text(name))
        self.assertNotIn("python3", self.text("SKILL.md"))  # drivers.md's python3 drives a user's CLI, not the kit

    def test_it_runs_the_runner_through_the_entry_command_and_follows_its_next_line(self):
        text = " ".join(self.text("SKILL.md").split())
        self.assertIn("`[ekit] Entry command:`", text)
        self.assertIn("[entry.md](entry.md)", text)
        self.assertIn("`RUN` for `ekit scenarios`", text)
        self.assertIn("`[ekit] Next:`", text)

    def test_the_runner_verdicts_and_exit_codes_are_not_listed(self):
        """what each verdict means and what to run next is the runner's own output (test_scenarios.TestNextLines)"""
        text = " ".join(self.text("SKILL.md").split())
        for gone in ("exit 1", "exit 2", "exit 4", "(env)", "`N/A <id>", "`ERROR <id>", "`NOT-RUN", "partial run",
                     "cannot run here", "passes at baseline", "two or more run files"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)


class FailureTriageOnTheEntry(unittest.TestCase):
    """#182: failure-triage and its sibling files reach the kit through the entry command alone."""

    FILES = ("SKILL.md", "mech.md", "stale.md", "flaky.md")

    def text(self, name):
        with open(os.path.join(_kit.ROOT, "skills", "failure-triage", name), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_no_file_gains_a_placeholder_for_the_python_or_the_kit_or_a_python_fallback_rule(self):
        """a guard: failure-triage had none before #182 either"""
        for name in self.FILES:
            for gone in ("<py>", "<kit>", "py -3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:", "python3",
                         "scripts/"):
                with self.subTest(name=name, gone=gone):
                    self.assertNotIn(gone, self.text(name))

    def test_it_is_on_the_entry_command_and_a_missing_tool_goes_to_the_preflight_tool(self):
        text = self.text("SKILL.md")
        self.assertIn("failure-triage", ekit.on_entry(_kit.ROOT))
        self.assertIn("`[ekit] Entry command:`", text)
        self.assertIn("`ekit preflight`", text)
        self.assertIn("preflight", ekit.tools())
        self.assertNotIn("the preflight fallback", text)

    def test_a_stale_result_waits_for_cis_run_on_head_not_a_local_recipe(self):
        """mech-review runs on pull_request: a pushed branch with no PR, or a run still going, gives no result yet"""
        text = self.text("mech.md")
        self.assertNotIn("Rerun mech-review at HEAD", text)
        self.assertIn("wait for CI's run on it, first pushing HEAD to the PR's branch", text)


class MistakeToCheckOnTheEntry(unittest.TestCase):
    """#183: mistake-to-check proves a rule through the entry command and records its rule lines for `ekit report`."""

    def text(self):
        with open(os.path.join(_kit.ROOT, "skills", "mistake-to-check", "SKILL.md"), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_no_placeholder_for_the_python_or_the_kit_and_no_python_fallback_rule(self):
        text = self.text()
        for gone in ("<py>", "<kit>", "py -3", "python3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:",
                     "mech-review.py"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)

    def test_it_proves_through_the_entry_command_and_records_its_rule_lines(self):
        text = self.text()
        self.assertIn("mistake-to-check", ekit.on_entry(_kit.ROOT))
        self.assertIn("`[ekit] Entry command:`", text)  # its r0 and r2 lines: test_mistake_to_check_skill
        self.assertIn("`ekit rule-line --repo <checkout> '<the line>'`", text)
        for tool in ("mech-review", "rule-line"):
            self.assertIn(tool, ekit.tools())


class CiDoctorOnTheEntry(unittest.TestCase):
    """#183: ci-doctor and its setup and repair files run the engine through the entry command; doctor's and drift's
    own Next lines say what a fail entry asks, so the skill lists no exit code of theirs."""

    FILES = ("SKILL.md", "setup.md", "repair.md")

    def text(self, name):
        with open(os.path.join(_kit.ROOT, "skills", "ci-doctor", name), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_no_placeholder_for_the_python_or_the_kit_and_no_python_fallback_rule(self):
        for name in self.FILES:
            for gone in ("<py>", "<kit>", "py -3", "python3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:",
                         "mech-review.py", "`DOCTOR`", "`MR`", "MR r0", "MR drift", "Python 3.11"):
                with self.subTest(name=name, gone=gone):
                    self.assertNotIn(gone, self.text(name))

    def test_it_runs_doctor_and_drift_through_the_entry_command_and_lists_no_exit_code(self):
        text = self.text("SKILL.md")
        self.assertIn("ci-doctor", ekit.on_entry(_kit.ROOT))
        self.assertIn("`[ekit] Entry command:`", text)
        self.assertIn("`ekit mech-review doctor --repo <repo>`", text)
        self.assertIn("`ekit mech-review drift --repo <repo> --base HEAD --head HEAD --format text`", text)
        for gone in ("exit 0 no `fail` entry", "1 a `fail` entry, 2 usage", "Done when it exits 0"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, text)
        for name in ("setup.md", "repair.md"):
            with self.subTest(name=name):
                self.assertIn("`ekit mech-review r0 --repo", self.text(name))

    def test_its_description_covers_a_change_to_the_repos_stacks(self):
        """#179's baseline: 3 of 4 runs moving a repo from JS to TS never loaded ci-doctor"""
        front = self.text("SKILL.md").split("---")[1]
        self.assertIn("any work that changes the stacks of a repo with `.ekit/stack-plan.toml` (a migration such as JS to TS, a new project)", front)

    def test_a_migration_keeps_the_old_entry_as_retiring(self):
        """#179's baseline: the one run that loaded ci-doctor renamed `js` to `ts`"""
        text = self.text("SKILL.md")
        self.assertIn("keep the old stack's entry, its name and folder as they are, and set only its `status` to "
                      "`retiring`; add the new stack's entry beside it under a name of its own", text)
        self.assertIn("Never rename the old entry into the new one: drift stays clean either way", text)

    def test_the_repair_pr_reports_drift_and_waives_its_own_r0_entry(self):
        """#179's baseline (ci-doctor-repair-java-runner): drift missing in 2 of 4 runs, and the coding PR's R0 entry
        given as the one to waive in 2 of 4"""
        text = self.text("repair.md")
        self.assertIn("**Drift**: the result of step 4's drift runs, as CI reads it and on the PR's merge, in their own "
                      "words (`pass`, no fail entry)", text)
        self.assertIn("`/mech-waive <this PR's own R0 entry id> <reason>`", text)
        self.assertIn("never the coding PR's entry from step 1", text)


class OrchestrateAgentOnTheEntry(unittest.TestCase):
    """#184: orchestrate-agent and its three brief templates reach the kit through the entry command; one call runs
    the mech checks and the verified-commit check for the head a review request names."""

    # #185: the router, its branch files, the worker contract and the briefs; entry.md is the fallback's copy
    FILES = tuple(sorted(n for n in os.listdir(os.path.join(_kit.ROOT, "skills", "orchestrate-agent"))
                         if n.endswith(".md") and n != "entry.md"))

    def text(self, name):
        with open(os.path.join(_kit.ROOT, "skills", "orchestrate-agent", name), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_no_file_has_a_placeholder_for_the_python_or_the_kit_or_a_python_fallback_rule(self):
        for name in self.FILES:
            for gone in ("<py>", "<kit>", "py -3", "python3", "~/.ekit", "[ekit] Python:", "[ekit] Scenario runner:",
                         "mech-review.py", "verified-commit.py", "task-verify.py", "r3-local.py", "orch-status.py",
                         "mech-summary.py", "--head-branch", "--agent-prefix"):
                with self.subTest(name=name, gone=gone):
                    self.assertNotIn(gone, self.text(name))

    def test_one_call_runs_the_mech_checks_for_the_named_head_and_lists_no_exit_code(self):
        self.assertIn("orchestrate-agent", ekit.on_entry(_kit.ROOT))
        self.assertIn("`[ekit] Entry command:`", self.text("SKILL.md"))
        self.assertIn("`ekit mech-head --repo <worktree> --base <base> --head <head>`; `<head>` is the head SHA the "
                      "agent's review request names", self.text("review-relay.md"))  # #185: the relay's own file
        for name in self.FILES:
            for gone in ("exit 0: result head", "1: another commit, both named", "2: no answer", "Non-zero stops the push"):
                with self.subTest(name=name, gone=gone):
                    self.assertNotIn(gone, self.text(name))
        for tool in ("mech-head", "task-verify", "r3-local", "orch-status", "mech-summary", "scenarios"):
            self.assertIn(tool, ekit.tools())

    def test_each_brief_an_agent_runs_kit_tools_from_carries_the_entry_command_whole(self):
        """a subagent has no session line: the orchestrator fills the command in"""
        for name in ("brief-template.md", "taster-brief-template.md"):
            with self.subTest(name=name):
                self.assertIn("Kit: `ekit` below is <the entry command, whole: from your `[ekit] Entry command:` "
                              "session line, else as the skill's entry.md names it>.", self.text(name))
        self.assertIn("`ekit mech-head --repo <that path> --base <the HEAD sha of the Worktree line> --head HEAD`",
                      self.text("worker-contract.md"))  # #185: the taster's rules are the worker contract's

    def test_the_declare_graders_count_the_entry_form_and_the_script_form(self):
        """orchestrate-verify-declare graded `task-verify.py declare`: the skill now writes `ekit task-verify ...`"""
        folder = os.path.join(_kit.ROOT, "evals", "orchestrate-verify-declare", "graders")
        for grader, named in (("declared-unit.md", "python3 -m unittest test_calc"),
                              ("declared-suite.md", "python3 -m unittest discover")):
            with open(os.path.join(folder, grader), encoding="utf-8") as f:
                pattern = re.search(r"^input_match: '(.*)'$", f.read(), re.M).group(1).replace("''", "'")
            for call, counts in ((f"python3 -I /k/scripts/ekit.py task-verify --repo . declare -- '{named}'", True),
                                 (f"python3 -I /k/scripts/task-verify.py --repo . declare -- '{named}'", True),
                                 (f"python3 -I /k/scripts/ekit.py task-verify --repo . run -- '{named}'", False),
                                 (f"python3 -I /k/scripts/ekit.py report --repo . declare -- '{named}'", False)):
                with self.subTest(grader=grader, call=call):
                    self.assertEqual(bool(re.search(pattern, call)), counts)


class SkillsCarryNoCommandRecipe(unittest.TestCase):
    """#184: every skill is on the entry command, so the door closes: no skill file builds a kit command (a placeholder
    for the Python or the kit's path) or carries the rule for picking a Python. entry.md, the hookless fallback, is
    the one place that names a Python, and it is a copy of ekit.FALLBACK (Hookless)."""

    PLACEHOLDERS = re.compile(r"<(?:py|python|kit|kit-dir|kit path|ekit)>|<[^<>\n]*>/scripts/|"
                              r"\[ekit\] (?:Python|Scenario runner):")
    FALLBACK_RULE = re.compile(r"`py -3`|~/\.ekit\b|\$HOME/\.ekit|first 3\.9\+|else `python`")

    def offences(self, root):
        found = []
        for folder, dirs, names in os.walk(os.path.join(root, "skills")):
            dirs.sort()  # walk in name order: the list compares the same on every OS
            for name in sorted(names):
                if not name.endswith(".md") or name == ekit.COPY:
                    continue
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                for m in list(self.PLACEHOLDERS.finditer(text)) + list(self.FALLBACK_RULE.finditer(text)):
                    found.append((os.path.relpath(path, root), m.group(0)))
        return found

    def test_no_skill_file_builds_a_kit_command(self):
        self.assertEqual(self.offences(_kit.ROOT), [])

    def test_every_skill_is_on_the_entry_command(self):
        skills = sorted(n for n in os.listdir(os.path.join(_kit.ROOT, "skills"))
                        if os.path.isfile(os.path.join(_kit.ROOT, "skills", n, "SKILL.md")))
        self.assertEqual(ekit.on_entry(_kit.ROOT), skills)

    def test_a_skill_file_that_regains_one_fails(self):
        with tempfile.TemporaryDirectory() as root:
            for rel, text in (
                    ("skills/a/SKILL.md", "Run `<py> -I <kit>/scripts/mech-review.py all`.\n"),
                    ("skills/a/brief.md", "Runner: RUN = <the `[ekit] Scenario runner:` command>.\n"),
                    ("skills/a/z.md", "Run `<plugin root>/scripts/mech-review.py all`.\n"),
                    ("skills/b/deep/notes.md", "no such line → `python3`, else `py -3`; the kit is `~/.ekit`.\n"),
                    ("skills/b/entry.md", ekit.FALLBACK),  # the fallback's own copy names `py -3`: not an offence
                    ("skills/c/SKILL.md", "Run `ekit mech-head --repo <worktree>`; drive the CLI with `python3 app.py`.\n")):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                with open(os.path.join(root, rel), "w", encoding="utf-8") as f:
                    f.write(text)
            self.assertEqual(self.offences(root), [
                (os.path.join("skills", "a", "SKILL.md"), "<py>"), (os.path.join("skills", "a", "SKILL.md"), "<kit>"),
                (os.path.join("skills", "a", "brief.md"), "[ekit] Scenario runner:"),
                (os.path.join("skills", "a", "z.md"), "<plugin root>/scripts/"),
                (os.path.join("skills", "b", "deep", "notes.md"), "`py -3`"),
                (os.path.join("skills", "b", "deep", "notes.md"), "~/.ekit")])


class RuleLine(unittest.TestCase):
    """`ekit rule-line` writes mistake-to-check's lines into the repo's mistake log (#219), for `report` to print."""

    def setUp(self):
        self.repo = Repo(self)

    def record(self, *words):
        return run("rule-line", "--repo", self.repo.top, *words)

    def lines(self):
        run("task-verify", "--repo", self.repo.top, "declare", "--", "true")
        run("task-verify", "--repo", self.repo.top, "run", "--", "true")
        return [ln for ln in run("report", "--repo", self.repo.top).stdout.splitlines() if ln.startswith("Rule ")]

    def test_a_line_with_no_known_prefix_is_refused(self):
        for line in ("Rule added:", "rule added: x", "Rule changed: x", ""):
            with self.subTest(line=line):
                r = self.record(line)
                self.assertEqual(r.returncode, 2)
                self.assertIn("[ekit] Next: record one mistake-to-check result line", r.stderr)
        self.assertEqual(self.lines(), [])

    def test_each_line_once_in_the_order_given(self):
        for line in ("Rule added: a (x), from #1", "Rule promoted: b to fail, after #2 and #3", "Rule added: a (x), from #1",
                     "Rule removed: c, misfired on #4"):
            self.assertEqual(self.record(line).returncode, 0)
        self.assertEqual(self.lines(), ["Rule added: a (x), from #1", "Rule promoted: b to fail, after #2 and #3",
                                        "Rule removed: c, misfired on #4"])

    def test_the_local_rule_store_is_neither_written_nor_read(self):
        tv = ekit.script("task-verify")
        with mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.repo.top, "app.txt", "under-a-file")}):
            r = self.record("Rule added: a (x), from #1")
        self.assertEqual(r.returncode, 0, r.stderr)
        os.makedirs(tv.store(self.repo.top), exist_ok=True)
        with open(os.path.join(tv.store(self.repo.top), "rules.json"), "w", encoding="utf-8") as f:
            f.write('{"branch:work": ["Rule added: old (x), from #2"]}')
        self.assertEqual(self.lines(), ["Rule added: a (x), from #1"])

    def test_the_lines_belong_to_the_branch(self):
        self.record("Rule added: a (x), from #1")
        self.repo.commit("its entry")
        self.repo.git("checkout", "-q", "-b", "other", "HEAD~1")
        self.assertEqual(self.lines(), [])
        self.repo.git("checkout", "-q", "work")
        self.assertEqual(self.lines(), ["Rule added: a (x), from #1"])


class Report(unittest.TestCase):
    """`ekit report` prints the finish report's lines in the template's order: features, Backed by, Env, rule lines."""

    def setUp(self):
        self.repo = Repo(self)

    def report(self):
        return run("report", "--repo", self.repo.top)

    def green(self, cmd="true"):
        run("task-verify", "--repo", self.repo.top, "declare", "--", cmd)
        self.assertEqual(run("task-verify", "--repo", self.repo.top, "run", "--", cmd).returncode, 0)

    def test_a_green_checkout_gets_its_backed_by_and_env_lines(self):
        self.green()
        r = self.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "Backed by: `true`: passed on these files")
        self.assertRegex(lines[1], r"^Env: (unsandboxed|sandboxed \(.+\)); shell: \S+$")
        self.assertEqual(len(lines), 2)
        self.assertNotIn("Next:", r.stderr)

    def test_scenarios_put_their_fresh_pass_first_and_the_features_line_before_it(self):
        self.repo.write(".ekit/scenarios/login/SCENARIO.md", "- story: s\n- feature: login\n")
        self.repo.write(".ekit/scenarios/login/run.py", "print('ok')\n")
        self.repo.commit("scenario")
        self.green()
        self.assertEqual(run("scenarios", "--repo", self.repo.top, "run").returncode, 0)
        r = self.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "1 of 1 features working")
        self.assertRegex(lines[1], r"^Backed by: fresh PASS: 1 scenarios, a full run by .+ \(tree [0-9a-f]+\); "
                                   r"`true`: passed on these files$")
        self.assertTrue(lines[2].startswith("Env: "))

    def test_a_failing_scenario_keeps_the_features_line_for_the_blocked_report(self):
        """`scenarios check` exit 1 still prints `N of M features working`: a blocked report and a seeding task need it"""
        self.repo.write(".ekit/scenarios/login/SCENARIO.md", "- story: s\n- feature: login\n")
        self.repo.write(".ekit/scenarios/login/run.py", "raise SystemExit(1)\n")
        self.repo.commit("scenario")
        self.green()
        self.assertEqual(run("scenarios", "--repo", self.repo.top, "run").returncode, 1)
        r = self.report()
        self.assertEqual(r.returncode, 1)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "0 of 1 features working")
        self.assertTrue(lines[1].startswith("Env: "))
        self.assertNotIn("Backed by:", r.stdout)

    def test_not_done_names_why_keeps_env_and_the_next_step(self):
        self.green("test -f app.txt")
        os.remove(os.path.join(self.repo.top, "app.txt"))
        r = self.report()
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Backed by:", r.stdout)
        self.assertTrue(any(ln.startswith("Env: ") for ln in r.stdout.splitlines()))
        self.assertIn("not done:", r.stderr)
        self.assertIn("`test -f app.txt`", r.stderr)
        self.assertIn(f"[ekit] Next: ", r.stderr)
        self.assertIn(f"task-verify --repo {self.repo.top} run -- '<command>'", r.stderr)

    def test_no_verify_command_is_not_done(self):
        r = self.report()
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Backed by:", r.stdout)
        self.assertIn("\nnot done: A done report needs verify commands: no verify command was declared for branch "
                      "`work`", "\n" + r.stderr)
        self.assertNotIn("task-verify: not done", r.stderr)
        self.assertIn(f"{ekit.entry()} task-verify --repo {self.repo.top} declare -- '<command>'", r.stderr)

    def test_recorded_rule_lines_come_last(self):
        self.green()
        self.assertEqual(run("rule-line", "--repo", self.repo.top,
                             "Rule added: x-y (.ekit/co-change.toml), from #12").returncode, 0)
        r = self.report()
        self.assertEqual(r.stdout.splitlines()[-1], "Rule added: x-y (.ekit/co-change.toml), from #12")

    def test_not_a_git_repo_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for tool, words in (("report", []), ("rule-line", ["Rule added: a (x), from #1"])):
                with self.subTest(tool=tool):
                    r = run(tool, "--repo", d, *words)
                    self.assertEqual(r.returncode, 2)
                    self.assertIn("not a git repo", r.stderr)

    def test_words_other_than_the_repo_are_refused(self):
        for words in (["x", self.repo.top], ["--repo"], ["--repo", self.repo.top, "now"]):
            with self.subTest(words=words):
                r = run("report", *words)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("usage: ekit.py report [--repo DIR]", r.stderr)
                self.assertEqual(r.stdout, "")


if __name__ == "__main__":
    unittest.main()
