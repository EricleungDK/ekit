"""The agent-neutral verify workflow in-process: `finish` (what any agent runs before it reports done), `finish --hook`
(an agent's stop hook) and `install-pre-push` (git's gate). Real repos; the scenario runner is the gate's seam."""
import contextlib
import io
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

tv = _kit.load("task-verify")
fg = _kit.load("finish-gate")
ekit = _kit.load("ekit")
launcher = _kit.load("launcher")
TOOL = os.path.join(_kit.SCRIPTS, "task-verify.py")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                          capture_output=True, text=True)


def outside(**extra):
    """the environment of a process the kit runs in as an agent or git starts it, not as this test calls it: without
    mutmut's MUTANT_UNDER_TEST, so under R3 that process runs the kit unmutated (its mutants are the in-process
    tests' to kill; mutmut's stats mode cannot record a hit from a process outside its own directory)."""
    env = {k: v for k, v in os.environ.items() if k != "MUTANT_UNDER_TEST"}
    env.update(extra)
    return env


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.base, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("a\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")
        env = mock.patch.dict(os.environ, {"EKIT_SHELL": "bash", "EKIT_PY": "python3"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("EKIT_STATE", "EK_STATE", "CLAUDE_CODE_SESSION_ID"):
            os.environ.pop(name, None)
        load = mock.patch.object(tv, "finish_gate", lambda: fg)  # the gate module the tests patch, one copy
        load.start()
        self.addCleanup(load.stop)

    def call(self, *argv, stdin=""):
        """(exit code, stdout, stderr) of one task-verify.py invocation in this process"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["task-verify.py", *argv]), mock.patch("sys.stdin", io.StringIO(stdin)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tv.main()
        return rc, out.getvalue(), err.getvalue()

    def tv(self, *argv):
        return self.call("--repo", self.repo, *argv)

    def tool(self):
        return f"python3 {launcher.shown(TOOL)} --repo {launcher.shown(self.repo)}"


class Finish(Case):
    """`finish`: the finish gate's done checks, as one command any agent runs."""

    def test_nothing_declared_is_not_done_and_says_how_to_declare(self):
        self.assertEqual(self.tv("finish"), (1, (
            "task-verify: not done: A done report needs verify commands: no verify command was declared for branch "
            f"`main`. Declare the units' commands and the full suite for the whole job, each with `{self.tool()} "
            "declare -- <command>`, run each with `run -- <command>` in place of `declare`, then give the finish "
            "report again.\n"), ""))

    def test_a_declared_command_not_run_is_not_done(self):
        self.tv("declare", "--", "test -f a.txt")
        rc, out, _ = self.tv("finish")
        self.assertEqual(rc, 1)
        self.assertIn("not done: Verify commands not green for the current files: `test -f a.txt`: no run recorded. "
                      f"Run each with `{self.tool()} run -- <command>`", out)

    def test_every_command_passed_on_these_files_is_done(self):
        self.tv("declare", "--", "test -f a.txt")
        self.tv("run", "--", "test -f a.txt")
        self.assertEqual(self.tv("finish"), (0, "`test -f a.txt`: passed on these files\n", ""))
        with open(os.path.join(self.repo, "a.txt"), "a") as f:
            f.write("b\n")
        self.assertIn("the files changed since the passing run", self.tv("finish")[1])

    def test_a_command_this_host_cannot_run_asks_for_a_blocked_report(self):
        self.tv("declare", "--", "ekit_absent_tool_wf -q")
        self.tv("run", "--", "ekit_absent_tool_wf -q")
        rc, out, _ = self.tv("finish")
        self.assertEqual(rc, 1)
        self.assertIn("A verify command cannot run on this host: `ekit_absent_tool_wf -q`: n/a (env): install "
                      "ekit_absent_tool_wf (bash finds no ekit_absent_tool_wf). Give `## Finish: blocked`", out)

    def test_red_scenarios_come_first_as_at_the_stop_gate(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))
        self.tv("declare", "--", "true")
        self.tv("run", "--", "true")
        with mock.patch.object(fg, "runner", lambda repo, cmd: (1, "last run FAIL: login")):
            rc, out, _ = self.tv("finish")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("task-verify: not done: Scenarios not green: last run FAIL: login. Run `"), out)
        with mock.patch.object(fg, "runner", lambda repo, cmd: (0, "PASS")):
            self.assertEqual(self.tv("finish"), (0, "`true`: passed on these files\n", ""))

    def test_the_stop_gate_and_finish_give_the_same_answer(self):
        """finish-gate's own done check, asked through its verifier process, says what `finish` says"""
        self.tv("declare", "--", "test -f a.txt")
        said = fg.done_verdict(self.repo)
        self.assertIsNotNone(said)
        self.assertEqual(self.tv("finish")[1], f"task-verify: not done: {said[0]}\n")
        self.tv("run", "--", "test -f a.txt")
        self.assertIsNone(fg.done_verdict(self.repo))

    def test_the_finish_checks_are_the_finish_gates_beside_task_verify(self):
        real = _kit.load("task-verify").finish_gate()  # the loader itself, not the stand-in setUp puts there
        self.assertEqual(os.path.realpath(real.__file__), os.path.realpath(os.path.join(_kit.SCRIPTS, "finish-gate.py")))
        self.assertTrue(callable(real.done_verdict))


class FinishHook(Case):
    """`finish --hook`: the same check as an agent's stop hook; only field names differ between agents."""

    def stop(self, **payload):
        rc, out, err = self.call("finish", "--hook", stdin=json.dumps(dict({"cwd": self.repo}, **payload)))
        self.assertEqual((rc, err), (0, ""))
        return json.loads(out) if out else None

    def test_a_done_report_with_nothing_verified_is_blocked(self):
        out = self.stop(last_assistant_message="## Finish: done\n| a | ✅ | x |")
        self.assertEqual(out["decision"], "block")
        self.assertTrue(out["reason"].startswith("[ekit] A done report needs verify commands: no verify command was "
                                                 "declared for branch `main`."), out)

    def test_a_done_report_on_verified_files_passes(self):
        self.tv("declare", "--", "true")
        self.tv("run", "--", "true")
        self.assertIsNone(self.stop(last_assistant_message="## Finish: done"))

    def test_a_message_that_is_not_a_done_report_passes(self):
        for msg in ("Which database should I use?", "## Finish: blocked\nBlocker: no token", "I am done."):
            with self.subTest(msg=msg):
                self.assertIsNone(self.stop(last_assistant_message=msg))

    def test_a_payload_without_a_last_message_counts_as_a_done_claim(self):
        """Copilot's agentStop carries none (camelCase or snake_case form); Codex's may be null"""
        for payload in ({"sessionId": "x", "transcriptPath": "/nope", "stopReason": "end_turn"},
                        {"hook_event_name": "Stop", "transcript_path": "/nope"}, {"last_assistant_message": None}):
            with self.subTest(payload=payload):
                self.assertEqual(self.stop(**payload)["decision"], "block")

    def test_the_stop_right_after_a_block_passes(self):
        self.assertIsNone(self.stop(stop_hook_active=True))
        self.assertIsNone(self.stop(stopHookActive=True))

    def test_outside_a_repo_or_without_a_payload_nothing_is_gated(self):
        self.assertIsNone(self.stop(cwd=self.base))
        for stdin in ("not json", "[]"):
            rc, out, _ = self.call("--repo", self.base, "finish", "--hook", stdin=stdin)
            self.assertEqual((rc, out), (0, ""))

    def test_the_repo_is_the_payloads_cwd_else_the_one_given(self):
        sub = os.path.join(self.repo, "sub")
        os.mkdir(sub)
        self.assertEqual(self.stop(cwd=sub)["decision"], "block")
        rc, out, _ = self.call("--repo", self.repo, "finish", "--hook", stdin="{}")
        self.assertEqual(json.loads(out)["decision"], "block")


class WhoseRun(Case):
    """#298: `finish`, `finish --hook` and `ekit report` give `check`'s answer. The command passed in the linked worktree
    `good`, whose ok.txt no other checkout has."""

    OK = "test -f ok.txt"

    def setUp(self):
        super().setUp()
        self.call("--repo", self.repo, "declare", "--", self.OK)
        self.good = self.worktree("good")
        open(os.path.join(self.good, "ok.txt"), "w").close()
        self.call("--repo", self.good, "run", "--", self.OK)

    def worktree(self, name):
        wt = os.path.join(self.base, name)
        git(self.repo, "worktree", "add", "-q", "-b", name, wt)
        self.call("--repo", wt, "declare", "--", self.OK)
        return wt

    def report(self, repo):
        return _kit.run_cli(["report", "--repo", repo], main=ekit.main)

    def hook(self, repo):
        """the stop hook's answer to a done report in `repo`"""
        return self.call("finish", "--hook", stdin=json.dumps({"cwd": repo, "last_assistant_message": "## Finish: done"}))[1]

    def not_done(self, repo, line):
        """none of the three takes a done report in `repo`, and each says `line`"""
        rc, out, _ = self.call("--repo", repo, "finish")
        self.assertEqual(rc, 1)
        self.assertIn(f"not done: Verify commands not green for the current files: {line}. Run each with", out)
        self.assertIn(f"Verify commands not green for the current files: {line}. ", json.loads(self.hook(repo))["reason"])
        r = self.report(repo)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Backed by:", r.stdout)
        self.assertIn(f"not done: Verify commands not green for the current files: {line}. ", r.stderr)

    def test_a_linked_worktree_whose_run_failed_is_not_done(self):
        bad = self.worktree("bad")
        self.assertEqual(self.call("--repo", bad, "run", "--", self.OK)[0], 1)
        self.call("--repo", self.good, "run", "--", self.OK)
        self.not_done(bad, "`test -f ok.txt`: the run exited 1")

    def test_a_linked_worktree_that_never_ran_it_is_not_done(self):
        self.not_done(self.worktree("new"), "`test -f ok.txt`: no run recorded")

    def test_the_main_checkout_whose_run_failed_is_not_done(self):
        self.assertEqual(self.tv("run", "--", self.OK)[0], 1)
        self.not_done(self.repo, "`test -f ok.txt`: the run exited 1")

    def test_the_main_checkout_is_done_by_a_units_pass_and_the_report_names_its_worktree(self):
        line = f"`test -f ok.txt`: passed in the worktree {launcher.shown(self.good)}, unchanged since"
        self.assertEqual(self.tv("finish"), (0, line + "\n", ""))
        self.assertEqual(self.hook(self.repo), "")
        r = self.report(self.repo)
        self.assertEqual((r.returncode, r.stdout.splitlines()[0]), (0, f"Backed by: {line}"))


class CopilotHook(Case):
    """hooks/copilot/ekit.json: Copilot CLI's agentStop hook (docs.github.com/en/copilot/reference/hooks-reference), its
    bash command run as Copilot runs it, with Copilot's own payload; the kit at ~/.ekit, as the README clones it."""

    def config(self):
        with open(os.path.join(_kit.ROOT, "hooks", "copilot", "ekit.json")) as f:
            return json.load(f)

    def test_it_is_one_agent_stop_command_that_runs_finish_hook(self):
        cfg = self.config()
        self.assertEqual((cfg["version"], list(cfg["hooks"])), (1, ["agentStop"]))
        [entry] = cfg["hooks"]["agentStop"]
        self.assertEqual(entry["type"], "command")
        for shell in ("bash", "powershell"):
            self.assertTrue(entry[shell].endswith('/.ekit/scripts/task-verify.py" finish --hook'), entry[shell])

    @unittest.skipIf(os.name == "nt", "the bash entry: Copilot runs the powershell one on Windows")
    def test_its_bash_command_blocks_an_unverified_stop_and_lets_the_next_one_through(self):
        home = os.path.join(self.base, "home")
        os.mkdir(home)
        os.symlink(_kit.ROOT, os.path.join(home, ".ekit"))
        bin_dir = os.path.join(self.base, "bin")  # `python3` is this test's interpreter (under R3: mutmut's, which
        os.mkdir(bin_dir)                          # the mutated scripts import from)
        shim = os.path.join(bin_dir, "python3")
        with open(shim, "w") as f:  # a wrapper, not a symlink: a venv's python needs its own path to find the venv
            f.write(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} \"$@\"\n")
        os.chmod(shim, 0o755)
        cmd = self.config()["hooks"]["agentStop"][0]["bash"]
        env = outside(HOME=home, EKIT_STATE=os.path.join(self.base, "state"),
                      PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""))

        def stop(**payload):  # Copilot's camelCase agentStop payload: no last message
            data = dict({"sessionId": "c1", "timestamp": 1, "cwd": self.repo, "transcriptPath": "/x",
                         "stopReason": "end_turn", "stop_hook_active": False}, **payload)
            r = subprocess.run(["bash", "-c", cmd], input=json.dumps(data), capture_output=True, text=True,
                               cwd=self.repo, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout) if r.stdout.strip() else None
        out = stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("no verify command was declared for branch `main`", out["reason"])
        self.assertIsNone(stop(stop_hook_active=True))


class PrePush(Case):
    """`install-pre-push`: git's own hook runs `check`, for every agent and person pushing from the repo."""

    def hook_path(self):
        return os.path.join(self.repo, ".git", "hooks", "pre-push")

    def test_install_writes_an_executable_hook_that_runs_check(self):
        self.assertEqual(self.tv("install-pre-push"), (
            0, "", f"task-verify: installed {launcher.shown(self.hook_path())}: a push runs `check` first\n"))
        with open(self.hook_path()) as f:
            text = f.read()
        self.assertTrue(text.startswith("#!/bin/sh\n" + tv.HOOK_MARK))
        self.assertIn(f"tv={shlex.quote(TOOL.replace(os.sep, '/'))}\n", text)
        self.assertIn('"$py" "$tv" --repo . check >&2 && exit 0\n', text)
        self.assertTrue(os.stat(self.hook_path()).st_mode & stat.S_IXUSR)

    def test_installing_again_rewrites_its_own_hook(self):
        self.tv("install-pre-push")
        with open(self.hook_path(), "a") as f:
            f.write("# stale\n")
        self.assertEqual(self.tv("install-pre-push")[2],
                         f"task-verify: rewrote {launcher.shown(self.hook_path())}: a push runs `check` first\n")
        with open(self.hook_path()) as f:
            self.assertNotIn("# stale", f.read())

    def test_a_hook_ekit_did_not_write_is_never_replaced(self):
        os.makedirs(os.path.dirname(self.hook_path()), exist_ok=True)
        with open(self.hook_path(), "w") as f:
            f.write("#!/bin/sh\nexec lint-staged\n")
        rc, out, err = self.tv("install-pre-push")
        self.assertEqual((rc, out), (1, ""))
        line = f"{shlex.quote(sys.executable.replace(os.sep, '/'))} {shlex.quote(TOOL.replace(os.sep, '/'))} --repo . check || exit 1"
        self.assertEqual(err, f"task-verify: {launcher.shown(self.hook_path())} is a pre-push hook ekit did not write: "
                              f"nothing changed. To add ekit's check to it, add the line `{line}` before its end.\n")
        with open(self.hook_path()) as f:
            self.assertEqual(f.read(), "#!/bin/sh\nexec lint-staged\n")

    def test_core_hooks_path_is_where_it_goes(self):
        git(self.repo, "config", "core.hooksPath", "githooks")
        self.assertEqual(self.tv("install-pre-push")[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "githooks", "pre-push")))

    @unittest.skipIf(os.name == "nt", "the hook is a sh script: Git for Windows runs it with its own sh")
    def test_a_push_waits_for_the_branchs_verify_commands(self):
        remote = os.path.join(self.base, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        git(self.repo, "remote", "add", "origin", remote)
        self.tv("install-pre-push")

        def push():
            r = subprocess.run(["git", "-C", self.repo, "push", "-q", "origin", "main"], capture_output=True, text=True,
                               env=outside())
            return r.returncode, r.stderr
        rc, err = push()
        self.assertNotEqual(rc, 0)
        self.assertIn("no verify command was declared for branch `main`", err)
        self.assertIn("[ekit] pre-push: not pushed: the check above is not green for these files.", err)
        self.tv("declare", "--", "test -f a.txt")
        self.assertIn("`test -f a.txt`: no run recorded", push()[1])
        self.tv("run", "--", "test -f a.txt")
        self.assertEqual(push()[0], 0)
        self.assertEqual(git(remote, "rev-parse", "main").stdout, git(self.repo, "rev-parse", "main").stdout)

    @unittest.skipIf(os.name == "nt", "the hook is a sh script: Git for Windows runs it with its own sh")
    def test_a_hook_whose_task_verify_is_gone_refuses_the_push_and_says_so(self):
        os.makedirs(os.path.dirname(self.hook_path()), exist_ok=True)
        with open(self.hook_path(), "w", newline="\n") as f:
            f.write(tv.pre_push_script(sys.executable, os.path.join(self.base, "gone", "task-verify.py")))
        os.chmod(self.hook_path(), 0o755)
        r = subprocess.run([self.hook_path(), "origin", "x"], cwd=self.repo, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=outside())
        self.assertEqual(r.returncode, 1)
        self.assertIn("task-verify.py is gone (ekit moved or updated): run install-pre-push again", r.stderr)


if __name__ == "__main__":
    unittest.main()
