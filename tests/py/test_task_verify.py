"""task-verify.py in-process: `run -- CMD` records a result for the tree, the TaskCreated/TaskCompleted hook reads it.
The repos are real: the tree hash is the scenario runner's own."""
import contextlib
import errno
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import _kit

tv = _kit.load("task-verify")
launcher = _kit.load("launcher")
TOOL = launcher.shown(os.path.join(_kit.SCRIPTS, "task-verify.py"))


def readonly(path):
    """Refuse every write into the dir `path`, as a sandbox that keeps the git dir read-only does: task-verify's own
    open() for writing there raises the OS's PermissionError (a mode change would not stop root); returns the undo."""
    real = open

    def refusing(file, mode="r", *a, **kw):
        if any(c in mode for c in "wax+") and os.path.normcase(os.path.dirname(os.path.abspath(file))) == \
                os.path.normcase(path):
            raise PermissionError(errno.EACCES, "Permission denied", file)
        return real(file, mode, *a, **kw)
    patch = mock.patch.object(tv, "open", refusing, create=True)
    patch.start()
    return patch.stop


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True)


class VerifyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(base, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("a\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("EKIT_STATE", "EK_STATE", "CLAUDE_CODE_SESSION_ID"):
            os.environ.pop(name, None)  # records go to the repo's git dir; an old session id changes nothing
        # the commands below are POSIX shell lines: they are declared in bash (Git Bash on Windows), and the
        # commands ekit prints start the Python the hook found
        os.environ.update(EKIT_SHELL="bash", EKIT_PY="python3")

    def call(self, argv, payload=None):
        """(exit code, stderr) of one task-verify.py invocation."""
        err = io.StringIO()
        stdin = io.StringIO(json.dumps(payload) if payload is not None else "")
        with mock.patch("sys.argv", ["task-verify.py", *argv]), mock.patch("sys.stdin", stdin), \
                contextlib.redirect_stderr(err):
            try:
                rc = tv.main()
            except SystemExit as e:
                rc = e.code
        return rc or 0, err.getvalue()

    def check(self, repo=None):
        """(exit code, stdout) of `check`: what the pre-push hook and the finish gate read."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.call(["--repo", repo or self.repo, "check"])[0]
        return rc, out.getvalue()

    def run_cmd(self, *cmd, repo=None):
        return self.call(["--repo", repo or self.repo, "run", "--", *cmd])[0]

    def declare(self, *cmd, repo=None):
        return self.call(["--repo", repo or self.repo, "declare", "--", *cmd])

    def gate(self, cmd, repo=None):
        """`cmd` declared on the checkout, then `check`'s (exit code, stdout)."""
        self.declare(cmd, repo=repo)
        return self.check(repo)

    def red(self, why, cmd):
        """`check` with `cmd` its only command, not green for `why`"""
        return 1, f"`{cmd}`: {why}\n"

    def edit(self, text="b\n", repo=None):
        with open(os.path.join(repo or self.repo, "a.txt"), "a") as f:
            f.write(text)


class Completion(VerifyCase):
    def test_no_recorded_run_is_not_green_and_names_the_command(self):
        self.assertEqual(self.gate("true"), self.red("no run recorded", "true"))

    def test_passing_run_is_green(self):
        self.assertEqual(self.run_cmd("true"), 0)
        self.assertEqual(self.gate("true"), (0, "`true`: passed on these files\n"))

    def test_failing_run_blocks_with_its_exit_code(self):
        self.assertEqual(self.run_cmd("exit 3"), 3)
        self.assertEqual(self.gate("exit 3"), self.red("the run exited 3", "exit 3"))

    def test_run_reports_the_exit_code_on_stderr(self):
        self.assertEqual(self.call(["--repo", self.repo, "run", "--", "exit 3"]), (3, "task-verify: `exit 3` exited 3 in bash\n"))
        self.assertEqual(self.call(["--repo", self.repo, "run", "--", "true"]), (0, "task-verify: `true` exited 0 in bash\n"))

    def test_a_later_failing_run_replaces_the_pass(self):
        flag = os.path.join(self.repo, ".git", "flag")  # outside the tree: the files stay as they were
        self.assertEqual(self.run_cmd("test ! -f .git/flag"), 0)
        open(flag, "w").close()
        self.assertEqual(self.run_cmd("test ! -f .git/flag"), 1)
        self.assertEqual(self.gate("test ! -f .git/flag")[0], 1)
        os.remove(flag)
        self.assertEqual(self.run_cmd("test ! -f .git/flag"), 0)
        self.assertEqual(self.gate("test ! -f .git/flag")[0], 0)

    def test_each_command_keeps_its_own_result(self):
        self.run_cmd("true")
        self.run_cmd("test -f a.txt")
        self.run_cmd("false")
        self.assertEqual(self.gate("true")[0], 0)
        self.assertEqual(self.gate("test -f a.txt")[0], 0)
        self.assertEqual(self.gate("false"), self.red("the run exited 1", "false"))

    def test_edit_after_the_pass_blocks_until_rerun(self):
        self.run_cmd("true")
        self.edit()
        self.assertEqual(self.gate("true"),
                         self.red("the files changed since the passing run", "true"))
        self.run_cmd("true")
        self.assertEqual(self.gate("true")[0], 0)

    def test_after_an_edit_the_line_gives_the_last_failed_run(self):
        cmd = "exit $(grep -c b a.txt)"  # as many as there were edits
        for n in (1, 2):
            self.edit()
            self.assertEqual(self.run_cmd(cmd), n)
        self.edit()
        self.assertEqual(self.gate(cmd), self.red("the run exited 2", cmd))

    def test_commit_after_the_pass_keeps_it(self):
        self.edit()
        self.run_cmd("true")
        git(self.repo, "commit", "-q", "-am", "work")
        self.assertEqual(self.gate("true")[0], 0)

    def test_a_pass_of_another_command_does_not_count(self):
        self.run_cmd("true")
        self.assertEqual(self.gate("test -f a.txt")[0], 1)

    def test_command_given_as_words_matches_the_declared_line(self):
        self.assertEqual(self.run_cmd("test", "-f", "a.txt"), 0)
        self.assertEqual(self.gate("test  -f a.txt")[0], 0)

    def test_run_executes_in_the_repo_root(self):
        os.mkdir(os.path.join(self.repo, "sub"))
        self.assertEqual(self.run_cmd("test -f a.txt", repo=os.path.join(self.repo, "sub")), 0)

    def test_run_without_repo_uses_the_current_directory(self):
        sub = os.path.join(self.repo, "sub")
        os.mkdir(sub)
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(sub)
        self.assertEqual(self.call(["run", "--", "test -f a.txt"])[0], 0)
        os.chdir(here)
        self.assertEqual(self.gate("test -f a.txt")[0], 0)

    def test_tree_that_cannot_be_hashed_is_no_pass(self):
        self.run_cmd("true")
        with mock.patch.object(tv.scenarios, "tree_hash", side_effect=SystemExit(3)):
            self.assertEqual(self.gate("true"),
                             self.red("the files changed since the passing run", "true"))
            self.assertEqual(self.run_cmd("true"), 0)  # recorded without a tree: never a pass
            self.assertEqual(self.gate("true")[0], 1)
        # hashed again, the files are the ones the first run passed on: one record per tree, that pass stands (#141)
        self.assertEqual(self.gate("true")[0], 0)

    def test_outside_a_git_repo_is_a_usage_error(self):
        self.assertEqual(self.call(["--repo", os.path.realpath(self.tmp.name), "check"]),
                         (2, f"task-verify: not a git repo: {os.path.realpath(self.tmp.name)}\n"))


class Records(VerifyCase):
    def test_record_sits_in_the_repos_git_dir(self):
        self.run_cmd("true")
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".git", "ekit", "verify.json")))

    def test_record_sits_under_ekit_state_when_set(self):
        state = os.path.join(os.path.realpath(self.tmp.name), "st")
        os.environ["EKIT_STATE"] = state
        self.run_cmd("true")
        key = hashlib.sha1(os.path.join(self.repo, ".git").encode()).hexdigest()
        self.assertTrue(os.path.isfile(os.path.join(state, "verify", key, "verify.json")))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "ekit")))
        self.assertEqual(self.gate("true")[0], 0)

    def test_a_run_records_the_tree_of_the_head_it_started_on(self):
        """the push gate counts a pass for a commit only when it ran on that commit's own files (#push-gate)"""
        head = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD^{tree}"], capture_output=True,
                              text=True).stdout.strip()
        self.run_cmd("true")
        with open(os.path.join(self.repo, ".git", "ekit", "verify.json")) as f:
            (run,) = json.load(f)
        self.assertEqual((run["tree"], run["head_tree"]), (head, head))
        with open(os.path.join(self.repo, "b.txt"), "w") as f:
            f.write("b\n")
        self.run_cmd("true")
        with open(os.path.join(self.repo, ".git", "ekit", "verify.json")) as f:
            runs = json.load(f)
        self.assertEqual([r["head_tree"] for r in runs], [head, head])
        self.assertNotEqual(runs[1]["tree"], head)

    def test_file_that_is_not_a_record_list_reads_as_no_runs(self):
        path = os.path.join(self.repo, ".git", "ekit", "verify.json")
        os.makedirs(os.path.dirname(path))
        for junk in ('{"a": 1}', "not json", '"text"'):
            with self.subTest(junk=junk):
                with open(path, "w") as f:
                    f.write(junk)
                self.assertEqual(self.gate("true"), self.red("no run recorded", "true"))
        self.assertEqual(self.run_cmd("true"), 0)
        self.assertEqual(self.gate("true")[0], 0)


class Check(VerifyCase):
    """`check`: every verify command of the checkout, on the files as they are now."""

    def test_a_checkout_without_a_verify_command_is_not_green(self):
        self.assertEqual(self.check(), (4, "no verify command was declared for branch `master`\n"))

    def test_each_command_that_did_not_pass_is_named(self):
        for cmd in ("true", "exit 3", "test -f a.txt"):
            self.declare(cmd)
        self.run_cmd("exit 3")
        self.run_cmd("test -f a.txt")
        self.assertEqual(self.check(), (1, "`exit 3`: the run exited 3\n`true`: no run recorded\n"))

    def test_all_passed_on_the_current_files_is_green(self):
        self.declare("true")
        self.declare("true")
        self.run_cmd("true")
        self.assertEqual(self.check(), (0, "`true`: passed on these files\n"))
        self.edit()
        self.assertEqual(self.check(), (1, "`true`: the files changed since the passing run\n"))

    def test_an_argument_after_check_is_ignored(self):
        """the Stop gate of ekit 0.5 asked `check SESSION`"""
        self.declare("true")
        self.run_cmd("true")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.call(["--repo", self.repo, "check", "s9"]), (0, ""))
        self.assertEqual(out.getvalue(), "`true`: passed on these files\n")


class Branches(VerifyCase):
    """The commands belong to the checkout's branch, whichever agent, shell or session declared them (#agent-neutral):
    a detached HEAD's belong to its worktree."""

    def test_declared_command_is_one_the_branch_must_pass(self):
        self.assertEqual(self.declare("test", "-f", "a.txt"),
                         (0, "task-verify: `test -f a.txt` is a verify command of branch `master`\n"))
        self.assertEqual(self.check(), (1, "`test -f a.txt`: no run recorded\n"))
        self.run_cmd("test  -f a.txt")
        self.assertEqual(self.check(), (0, "`test -f a.txt`: passed on these files\n"))

    def test_declaring_again_and_declaring_more_keeps_them_all(self):
        self.declare("true")
        self.declare("exit 3")
        self.declare("true")
        self.assertEqual(self.check(), (1, "`exit 3`: no run recorded\n`true`: no run recorded\n"))

    def test_another_branch_has_its_own_commands(self):
        self.declare("false")
        git(self.repo, "checkout", "-q", "-b", "feature")
        self.assertEqual(self.check(), (4, "no verify command was declared for branch `feature`\n"))
        self.declare("true")
        self.run_cmd("true")
        self.assertEqual(self.check(), (0, "`true`: passed on these files\n"))
        git(self.repo, "checkout", "-q", "master")
        self.assertEqual(self.check(), (1, "`false`: no run recorded\n"))

    def test_no_session_id_is_needed_and_one_given_changes_nothing(self):
        os.environ["CLAUDE_CODE_SESSION_ID"] = "s1"
        self.declare("true")
        os.environ["CLAUDE_CODE_SESSION_ID"] = "s2"
        self.assertEqual(self.call(["--repo", self.repo, "--session", "s3", "declare", "--", "false"]), (
            0, "task-verify: --session is ignored: verify commands belong to the checkout's branch\n"
               "task-verify: `false` is a verify command of branch `master`\n"))
        del os.environ["CLAUDE_CODE_SESSION_ID"]
        self.assertEqual(self.check(), (1, "`false`: no run recorded\n`true`: no run recorded\n"))

    def test_commands_declared_under_a_session_id_are_not_read(self):
        """the store of ekit 0.5: {session id: {...}}; left as it is, and the branch starts with none"""
        path = os.path.join(self.repo, ".git", "ekit", "declared.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"0b8e-session": {"cmd:false": "false", "task:t1": "exit 3"}}, f)
        self.assertEqual(self.check()[0], 4)
        self.declare("true")
        with open(path) as f:
            self.assertEqual(json.load(f)["0b8e-session"], {"cmd:false": "false", "task:t1": "exit 3"})
        self.assertEqual(self.check(), (1, "`true`: no run recorded\n"))

    def test_a_detached_head_keeps_its_commands_with_its_worktree(self):
        self.declare("false")
        git(self.repo, "checkout", "-q", "--detach")
        self.assertEqual(self.declare("true"), (
            0, f"task-verify: `true` is a verify command of the detached HEAD in {launcher.shown(self.repo)}\n"))
        self.run_cmd("true")
        self.assertEqual(self.check(), (0, "`true`: passed on these files\n"))
        git(self.repo, "checkout", "-q", "-b", "feature")  # a branch made from it starts with none
        self.assertEqual(self.check()[0], 4)
        git(self.repo, "checkout", "-q", "--detach")
        self.assertEqual(self.check(), (0, "`true`: passed on these files\n"))

    def test_a_detached_head_in_another_worktree_is_another_checkout(self):
        wt = os.path.join(os.path.realpath(self.tmp.name), "wt")
        git(self.repo, "worktree", "add", "-q", "--detach", wt)
        git(self.repo, "checkout", "-q", "--detach")
        self.declare("true", repo=wt)
        self.assertEqual(self.check()[0], 4)
        self.assertEqual(self.check(wt), (1, "`true`: no run recorded\n"))

    def test_declared_in_a_linked_worktree_counts_wherever_the_branch_is_checked_out(self):
        wt = os.path.join(os.path.realpath(self.tmp.name), "wt")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "unit")
        self.declare("true", repo=wt)
        self.assertEqual(self.check()[0], 4)  # the main checkout is on master
        git(self.repo, "worktree", "remove", "--force", wt)
        git(self.repo, "checkout", "-q", "unit")
        self.assertEqual(self.check(), (1, "`true`: no run recorded\n"))

    def test_an_unborn_branch_is_a_branch(self):
        fresh = os.path.join(os.path.realpath(self.tmp.name), "fresh")
        os.mkdir(fresh)
        git(fresh, "init", "-q", "-b", "start")
        self.assertEqual(self.declare("true", repo=fresh),
                         (0, "task-verify: `true` is a verify command of branch `start`\n"))

    def test_a_head_on_a_ref_outside_refs_heads_is_keyed_by_the_whole_ref(self):
        git(self.repo, "tag", "t")
        git(self.repo, "symbolic-ref", "HEAD", "refs/tags/t")
        self.assertEqual(self.declare("true"), (0, "task-verify: `true` is a verify command of branch `refs/tags/t`\n"))
        self.assertEqual(self.check(), (1, "`true`: no run recorded\n"))

    def test_a_covers_file_whose_entry_is_not_a_map_reads_as_no_covers(self):
        path = os.path.join(self.repo, ".git", "ekit", "covers.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            json.dump({"branch:master": ["true"]}, f)
        self.declare("true")
        self.assertEqual(self.check(), (1, "`true`: no run recorded\n"))

    def test_commands_sit_beside_the_runs(self):
        self.declare("true")
        self.assertTrue(os.path.isfile(os.path.join(self.repo, ".git", "ekit", "declared.json")))
        state = os.path.join(os.path.realpath(self.tmp.name), "st")
        os.environ["EKIT_STATE"] = state
        self.declare("true")
        key = hashlib.sha1(os.path.join(self.repo, ".git").encode()).hexdigest()
        self.assertTrue(os.path.isfile(os.path.join(state, "verify", key, "declared.json")))

    def test_file_that_is_not_a_map_reads_as_no_commands(self):
        path = os.path.join(self.repo, ".git", "ekit", "declared.json")
        os.makedirs(os.path.dirname(path))
        for junk in ("[1]", "not json", '{"branch:master": [1]}'):
            with self.subTest(junk=junk):
                with open(path, "w") as f:
                    f.write(junk)
                self.assertEqual(self.check()[1], "no verify command was declared for branch `master`\n")
        os.remove(path)
        self.declare("true")
        self.assertEqual(self.check(), (1, "`true`: no run recorded\n"))


class ReadOnlyGitDir(VerifyCase):
    """A sandboxed Bash command cannot write the git dir: the verbs that record say so, with their own exit code."""

    def setUp(self):
        super().setUp()
        self.dir = os.path.join(self.repo, ".git", "ekit")
        os.mkdir(self.dir)
        self.undo = readonly(self.dir)
        self.addCleanup(self.unlock)

    def unlock(self):
        """the same call outside the sandbox"""
        if self.undo:
            self.undo()
            self.undo = None

    def refused(self, name, call):
        return 3, (f"task-verify: nothing recorded, cannot write {os.path.join(self.dir, name)}.{os.getpid()}: "
                   "Permission denied. A sandbox keeps the git dir read-only: run it outside the sandbox, as "
                   f"`{call}`.\n")

    def tool(self, verb):
        return f"python3 {TOOL} --repo {launcher.shown(self.repo)} {verb} --"

    def test_run_that_cannot_record_is_not_a_pass(self):
        self.assertEqual(self.call(["--repo", self.repo, "run", "--", "test", "-f", "a.txt"]),
                         self.refused("verify.json", f"{self.tool('run')} 'test -f a.txt'"))
        self.unlock()
        self.assertEqual(self.gate("test -f a.txt"), self.red("no run recorded", "test -f a.txt"))

    def test_declare_that_cannot_record_gives_the_call_to_run_outside(self):
        self.assertEqual(self.call(["--repo", self.repo, "declare", "--", "true"]), self.refused(
            "declared.json", f"{self.tool('declare')} true"))
        self.unlock()
        self.assertEqual(self.check()[0], 4)


class Shells(VerifyCase):
    """A verify command is re-run in the shell it was declared in, whichever shell runs `run` later."""

    def declare_in(self, cmd, shell):
        with mock.patch.dict(os.environ, {"EKIT_SHELL": shell}):
            return self.call(["--repo", self.repo, "declare", "--", cmd])

    def run_in(self, cmd, shell):
        with mock.patch.dict(os.environ, {"EKIT_SHELL": shell}):
            return self.call(["--repo", self.repo, "run", "--", cmd])

    def runs(self):
        with open(os.path.join(self.repo, ".git", "ekit", "verify.json")) as f:
            return {r["cmd"]: (r["rc"], r.get("shell")) for r in json.load(f)}

    def test_a_bash_line_with_and_and_quotes_declared_in_bash_is_run_by_bash_from_powershell(self):
        line = "test -f a.txt && grep -q 'a' a.txt"
        self.declare_in(line, "bash")
        self.assertEqual(self.run_in(line, "powershell"), (0, f"task-verify: `{line}` exited 0 in bash\n"))
        self.assertEqual(self.runs(), {line: (0, "bash")})
        self.assertEqual(self.check(), (0, f"`{line}`: passed on these files\n"))

    def faked_powershell(self, rc):
        """PowerShell as this machine would start it: its path found, the process faked (its rc); the argv kept.
        A real PowerShell runs these lines in tests/windows-smoke.py."""
        calls, real = [], subprocess.run

        def run(argv, **kw):
            if argv[0] != "/ps/pwsh":
                return real(argv, **kw)  # git, for the tree hash
            calls.append((argv, os.path.normpath(kw.get("cwd"))))  # git names the repo root C:/x on Windows
            return subprocess.CompletedProcess(argv, rc)
        return calls, mock.patch.object(tv.shells, "find", return_value="/ps/pwsh"), \
            mock.patch.object(tv.subprocess, "run", side_effect=run)

    def test_a_powershell_line_declared_in_powershell_is_run_by_powershell_from_bash(self):
        line = "if ((Get-Content 'a.txt') -eq 'a') { exit 0 } else { exit 7 }"
        self.declare_in(line, "powershell")
        calls, find, run = self.faked_powershell(7)
        with find, run:
            self.assertEqual(self.run_in(line, "bash"), (7, f"task-verify: `{line}` exited 7 in powershell\n"))
        self.assertEqual(calls, [(tv.shells.command("/ps/pwsh", "powershell", line), self.repo)])
        self.assertEqual(self.runs(), {line: (7, "powershell")})

    def test_a_line_with_and_and_declared_in_powershell_records_one_result_in_powershell(self):
        line = "git --version && exit 3"
        self.declare_in(line, "pwsh")
        calls, find, run = self.faked_powershell(3)
        with find, run:
            self.assertEqual(self.run_in(line, "bash")[0], 3)
        self.assertEqual(calls[0][0][:4], ["/ps/pwsh", "-NoProfile", "-NonInteractive", "-Command"])
        self.assertTrue(calls[0][0][4].startswith(line + "\n"))
        self.assertEqual(self.runs(), {line: (3, "pwsh")})

    def test_an_undeclared_command_is_run_and_kept_with_the_shell_it_was_first_run_in(self):
        self.run_in("true", "bash")
        self.assertEqual(self.runs(), {"true": (0, "bash")})
        self.assertEqual(self.run_in("true", "powershell"), (0, "task-verify: `true` exited 0 in bash\n"))

    def test_a_command_whose_shell_this_machine_lacks_is_n_a_env_never_a_pass(self):
        self.declare_in("true", "zsh")
        with mock.patch.object(tv.shells, "find", return_value=None):
            self.assertEqual(self.run_in("true", "bash"),
                             (5, "task-verify: `true` is n/a (env): its shell zsh is not on this machine\n"))
        self.assertEqual(self.check(), (1, "`true`: n/a (env): its shell zsh is not on this machine\n"))
        self.assertEqual(self.gate("true")[0], 1)

    def test_a_shell_given_by_path_is_the_one_run(self):
        bash = tv.shells.find("bash")
        self.declare_in("echo $0 > .git/which", bash)
        self.assertEqual(self.run_in("echo $0 > .git/which", "powershell")[0], 0)
        self.assertEqual(self.runs()["echo $0 > .git/which"], (0, "bash"))


class Worktree(VerifyCase):
    def test_pass_in_a_linked_worktree_counts_in_the_main_checkout(self):
        wt = os.path.join(os.path.realpath(self.tmp.name), "wt")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "unit")
        self.edit(repo=wt)
        self.assertEqual(self.run_cmd("true", repo=wt), 0)
        self.assertEqual(self.gate("true")[0], 0)
        self.edit("c\n", repo=wt)
        self.assertEqual(self.gate("true")[0], 1)

    def test_removed_worktree_is_no_pass(self):
        wt = os.path.join(os.path.realpath(self.tmp.name), "wt")
        git(self.repo, "worktree", "add", "-q", wt, "-b", "unit")
        self.edit(repo=wt)  # other files than the main checkout's: the same files would be the same tree (#141)
        self.run_cmd("true", repo=wt)
        git(self.repo, "worktree", "remove", "--force", wt)
        self.assertEqual(self.gate("true")[0], 1)


class Checkouts(VerifyCase):
    """The main checkout and linked worktrees of one repo. `good` holds ok.txt: the command OK passes there and fails in
    every other checkout."""

    OK = "test -f ok.txt"

    def setUp(self):
        super().setUp()
        self.ask(self.repo)
        self.good = self.worktree("good")
        self.put("ok.txt", repo=self.good)

    def ask(self, repo):
        """the command `check` is asked about in `repo`"""
        self.declare(self.OK, repo=repo)

    def put(self, name, repo=None):
        open(os.path.join(repo or self.repo, name), "w").close()

    def worktree(self, name, *flags):
        """a linked worktree on the new branch `name` (or as `flags` say), its files the main checkout's"""
        wt = os.path.join(os.path.dirname(self.repo), name)
        git(self.repo, "worktree", "add", "-q", *(flags or ("-b", name)), wt)
        self.ask(wt)
        return wt

    def break_index(self, repo):
        """git can no longer read the index of `repo`, so its files cannot be hashed"""
        path = subprocess.run(["git", "-C", repo, "rev-parse", "--git-path", "index"], check=True, capture_output=True,
                              text=True).stdout.strip()
        with open(os.path.join(repo, path), "w") as f:
            f.write("no index")

    def green(self, how, cmd=OK):
        """`check` with `cmd` its only command, green for `how`"""
        return 0, f"`{cmd}`: {how}\n"

    def in_worktree(self, wt):
        return f"passed in the worktree {launcher.shown(wt)}, unchanged since"


class OwnFiles(Checkouts):
    """#298: whose runs make a command green. A linked worktree rests on runs on its own files alone. The main checkout
    may rest on a pass in a linked worktree that has not changed since, and its line names that worktree."""

    def test_a_failed_run_in_a_linked_worktree_is_said_whatever_another_one_recorded(self):
        bad = self.worktree("bad")
        self.assertEqual(self.run_cmd(self.OK, repo=bad), 1)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(bad), self.red("the run exited 1", self.OK))

    def test_no_run_in_a_linked_worktree_is_said_whatever_another_one_recorded(self):
        new = self.worktree("new")
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(new), self.red("no run recorded", self.OK))

    def test_a_detached_worktree_is_a_linked_one(self):
        detached = self.worktree("detached", "--detach")
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(detached), self.red("no run recorded", self.OK))

    def test_a_units_pass_backs_the_main_checkout_by_its_worktrees_name_until_that_worktree_changes(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(), self.green(self.in_worktree(self.good)))
        self.edit(repo=self.good)
        self.assertEqual(self.check(), self.red("the files changed since the passing run", self.OK))

    def test_of_two_units_the_one_that_passed_last_is_named_while_it_is_unchanged(self):
        later = self.worktree("later")
        self.put("ok.txt", repo=later)
        self.put("later.txt", repo=later)
        for unit in (self.good, later):
            self.assertEqual(self.run_cmd(self.OK, repo=unit), 0)
        self.assertEqual(self.check(), self.green(self.in_worktree(later)))
        self.edit(repo=later)
        self.assertEqual(self.check(), self.green(self.in_worktree(self.good)))

    def test_a_failed_run_on_the_main_checkouts_files_comes_before_a_units_pass_until_they_change(self):
        self.assertEqual(self.run_cmd(self.OK), 1)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(), self.red("the run exited 1", self.OK))
        self.edit()
        self.assertEqual(self.check(), self.green(self.in_worktree(self.good)))

    def test_a_units_failed_run_is_not_the_main_checkouts(self):
        bad = self.worktree("bad")
        self.put("bad.txt", repo=bad)
        self.assertEqual(self.run_cmd(self.OK, repo=bad), 1)
        self.assertEqual(self.check(), self.red("no run recorded", self.OK))

    def test_a_pass_on_the_same_content_counts_wherever_it_ran(self):
        twin = self.worktree("twin")
        self.put("ok.txt", repo=twin)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(twin), self.green("passed on these files"))
        self.edit(repo=self.good)
        self.assertEqual(self.check(twin), self.green("passed on these files"))

    def test_a_checkout_is_the_same_one_through_a_link_and_from_a_subfolder(self):
        new = self.worktree("new")
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        for repo, said in ((self.repo, self.green(self.in_worktree(self.good))),
                           (new, self.red("no run recorded", self.OK))):
            os.mkdir(os.path.join(repo, "sub"))
            _kit.symlink(self, repo, repo + "-link")
            for path in (repo + "-link", os.path.join(repo, "sub"), os.path.join(repo + "-link", "sub")):
                with self.subTest(path=os.path.relpath(path, os.path.dirname(self.repo))):
                    self.assertEqual(self.check(path), said)

    def test_a_checkout_whose_files_cannot_be_hashed_rests_on_no_pass(self):
        new = self.worktree("new")
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        for repo in (self.repo, new):
            with self.subTest(repo=os.path.basename(repo)):
                self.break_index(repo)
                self.assertEqual(self.check(repo), self.red("no run recorded", self.OK))
                self.assertEqual(self.run_cmd(self.OK, repo=repo), 1)
                self.assertEqual(self.check(repo), self.red("the run exited 1", self.OK))

    def test_a_unit_whose_files_cannot_be_hashed_backs_nothing(self):
        self.break_index(self.good)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)  # recorded without a tree
        self.assertEqual(self.check()[0], 1)
        self.assertEqual(self.check(self.good)[0], 1)


class RunsKept(Checkouts):
    """The store keeps the latest runs of a command: here two (KEEP_TREES) of each checkout, and two of all removed
    worktrees together."""

    def setUp(self):
        super().setUp()
        few = mock.patch.object(tv, "KEEP_TREES", 2)
        few.start()
        self.addCleanup(few.stop)

    def run_on_other_files(self, repo, cmd=Checkouts.OK):
        """`cmd` run in `repo` on two contents it did not have before"""
        for _ in range(2):
            self.edit(repo=repo)
            self.run_cmd(cmd, repo=repo)

    def test_the_runs_of_one_checkout_never_push_out_anothers(self):
        self.assertEqual(self.run_cmd(self.OK), 1)
        self.run_on_other_files(self.good)
        self.assertEqual(self.check(), self.red("the run exited 1", self.OK))

    def test_a_checkouts_own_older_runs_are_dropped(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.run_on_other_files(self.good)
        git(self.good, "checkout", "-q", "a.txt")  # the files of the first run again
        self.assertEqual(self.check(self.good), self.red("the files changed since the passing run", self.OK))
        self.edit(repo=self.good)  # those of the second
        self.assertEqual(self.check(self.good), self.green("passed on these files"))

    def test_the_runs_of_another_command_push_out_none(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.run_on_other_files(self.good, "true")
        git(self.good, "checkout", "-q", "a.txt")
        self.assertEqual(self.check(self.good), self.green("passed on these files"))

    def test_the_runs_of_removed_worktrees_never_push_out_the_checkouts_own(self):
        """the main checkout's failed run is older than theirs: dropped, it would leave the main checkout to `good`"""
        self.assertEqual(self.run_cmd(self.OK), 1)
        for name in ("one", "two"):  # as many as the store keeps
            removed = self.worktree(name)
            self.put("ok.txt", repo=removed)
            self.put(f"{name}.txt", repo=removed)
            self.assertEqual(self.run_cmd(self.OK, repo=removed), 0)
            git(self.repo, "worktree", "remove", "--force", removed)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.edit()
        self.assertEqual(self.run_cmd(self.OK), 1)
        git(self.repo, "checkout", "-q", "a.txt")  # the files of its first run again
        self.assertEqual(self.check(), self.red("the run exited 1", self.OK))

    def test_the_checkouts_own_runs_never_push_out_a_removed_worktrees(self):
        """a merged unit's pass is the only record of the files the main checkout has now"""
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        git(self.repo, "worktree", "remove", "--force", self.good)
        self.run_on_other_files(self.repo)
        git(self.repo, "checkout", "-q", "a.txt")
        self.put("ok.txt")  # the files the removed worktree passed on
        self.assertEqual(self.check(), self.green("passed on these files"))

    def test_a_failure_a_removed_worktree_repeated_on_the_same_files_stays(self):
        """its run took the place of the main checkout's: dropped, it would leave the main checkout to `good`"""
        self.assertEqual(self.run_cmd(self.OK), 1)
        removed = self.worktree("one")  # the main checkout's files
        self.assertEqual(self.run_cmd(self.OK, repo=removed), 1)
        git(self.repo, "worktree", "remove", "--force", removed)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.run_on_other_files(self.repo)
        git(self.repo, "checkout", "-q", "a.txt")
        self.assertEqual(self.check(), self.red("the run exited 1", self.OK))

    def test_of_all_removed_worktrees_the_latest_runs_are_kept(self):
        for name in ("one", "two", "three"):  # one more than the store keeps
            removed = self.worktree(name)
            self.put("ok.txt", repo=removed)
            self.put(f"{name}.txt", repo=removed)
            self.assertEqual(self.run_cmd(self.OK, repo=removed), 0)
            git(self.repo, "worktree", "remove", "--force", removed)
        self.assertEqual(self.run_cmd(self.OK), 1)
        self.put("ok.txt")
        forgotten = self.red("the files changed since the passing run", self.OK)
        for name, said in (("two", self.green("passed on these files")), ("one", forgotten)):
            with self.subTest(name):  # the main checkout with the files of that worktree
                self.put(f"{name}.txt")
                self.assertEqual(self.check(), said)
                os.remove(os.path.join(self.repo, f"{name}.txt"))


class NotRunHere(Checkouts):
    """#298: a run that is n/a (env) neither passed nor failed. TOOL is git-ignored, as node_modules is: a new worktree
    has the files of the main checkout without it. `good` has it, and it passes there."""

    TOOL = "bin/tool298"
    ABSENT = "n/a (env): install bin/tool298 (bash finds no bin/tool298)"

    def ask(self, repo):
        self.declare(self.TOOL, repo=repo)

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as f:
            f.write("bin/\n")
        self.install(self.good, 0)
        self.assertEqual(self.run_cmd(self.TOOL, repo=self.good), 0)

    def install(self, repo, rc):
        """TOOL in `repo`: a script that exits `rc`"""
        path = os.path.join(repo, "bin", "tool298")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="\n") as f:
            f.write(f"#!/bin/sh\nexit {rc}\n")
        os.chmod(path, 0o755)

    def test_a_linked_worktree_says_so_whatever_another_one_recorded(self):
        new = self.worktree("new")
        self.assertEqual(self.run_cmd(self.TOOL, repo=new), 5)
        self.assertEqual(self.check(new), self.red(self.ABSENT, self.TOOL))

    def test_a_run_on_the_same_content_says_so_for_every_checkout_that_has_it(self):
        self.assertEqual(self.run_cmd(self.TOOL), 5)  # in the main checkout
        self.assertEqual(self.check(self.worktree("new")), self.red(self.ABSENT, self.TOOL))

    def test_the_main_checkout_still_rests_on_a_units_pass(self):
        self.assertEqual(self.run_cmd(self.TOOL), 5)
        self.assertEqual(self.check(), self.green(self.in_worktree(self.good), self.TOOL))

    def test_a_failed_run_stays_when_another_worktree_with_the_same_files_cannot_run_it(self):
        self.install(self.repo, 1)
        self.assertEqual(self.run_cmd(self.TOOL), 1)
        self.assertEqual(self.run_cmd(self.TOOL, repo=self.worktree("new")), 5)
        self.assertEqual(self.check(), self.red("the run exited 1", self.TOOL))

    def test_a_failed_run_stays_so_when_it_is_the_oldest_the_store_keeps(self):
        self.install(self.repo, 1)
        with mock.patch.object(tv, "KEEP_TREES", 2):
            self.assertEqual(self.run_cmd(self.TOOL), 1)
            self.edit()
            self.assertEqual(self.run_cmd(self.TOOL), 1)
            git(self.repo, "checkout", "-q", "a.txt")
            os.remove(os.path.join(self.repo, "bin", "tool298"))
            self.assertEqual(self.run_cmd(self.TOOL), 5)
        self.assertEqual(self.check(), self.red("the run exited 1", self.TOOL))

    def test_a_pass_goes_when_a_later_run_on_the_same_files_cannot_run_it(self):
        for rc in (1, 0):  # a failed run that the pass took the place of does not come back
            self.install(self.good, rc)
            self.assertEqual(self.run_cmd(self.TOOL, repo=self.good), rc)
        os.remove(os.path.join(self.good, "bin", "tool298"))
        self.assertEqual(self.run_cmd(self.TOOL, repo=self.good), 5)
        self.assertEqual(self.check(self.good), self.red(self.ABSENT, self.TOOL))


class CoveredCommand(Checkouts):
    """#298: the same rules for a command declared as covered by another. UNIT passes in no checkout, so what makes it
    green is a run of OK, which covers it."""

    UNIT = "test -f unit.txt"

    def ask(self, repo):
        self.declare(self.UNIT, repo=repo)
        self.cover(self.OK, repo)

    def cover(self, cmd, repo):
        """UNIT declared as covered by `cmd` too in `repo`"""
        self.call(["--repo", repo, "covers", self.UNIT, "--", cmd])

    def test_a_covering_run_in_a_linked_worktree_is_said_whatever_another_one_recorded(self):
        new = self.worktree("new")
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(new), self.red("no run recorded", self.UNIT))
        self.assertEqual(self.run_cmd(self.OK, repo=new), 1)
        self.assertEqual(self.check(new), self.red("covered by `test -f ok.txt`, which exited 1", self.UNIT))

    def test_a_covering_pass_in_a_unit_backs_the_main_checkout_by_its_worktrees_name(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(), self.green(
            f"covered by `test -f ok.txt`, which {self.in_worktree(self.good)}", self.UNIT))

    def test_a_failed_run_on_the_main_checkouts_files_comes_before_a_units_covering_pass(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.run_cmd(self.OK), 1)
        self.assertEqual(self.check(), self.red("covered by `test -f ok.txt`, which exited 1", self.UNIT))
        self.assertEqual(self.run_cmd(self.UNIT), 1)
        self.assertEqual(self.check(), self.red("the run exited 1", self.UNIT))

    def test_a_unit_that_is_red_itself_backs_nothing(self):
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.run_cmd(self.UNIT, repo=self.good), 1)
        self.assertEqual(self.check(self.good), self.red("the run exited 1", self.UNIT))
        self.assertEqual(self.check(), self.red("no run recorded", self.UNIT))
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)  # later than its own failed run: green there again
        self.assertEqual(self.check(), self.green(
            f"covered by `test -f ok.txt`, which {self.in_worktree(self.good)}", self.UNIT))

    def test_a_units_covering_pass_still_counts_after_the_command_itself_passed_on_the_same_files(self):
        twin = self.worktree("twin")
        for name, repo in (("unit.txt", self.good), ("unit.txt", twin), ("ok.txt", twin)):
            self.put(name, repo=repo)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.run_cmd(self.UNIT, repo=twin), 0)
        self.edit(repo=twin)  # the later pass goes with its worktree
        self.assertEqual(self.check(), self.green(
            f"covered by `test -f ok.txt`, which {self.in_worktree(self.good)}", self.UNIT))

    def test_a_covering_pass_from_before_the_units_own_failed_run_is_never_the_one_named(self):
        self.cover("true", self.repo)
        for cmd, rc in ((self.OK, 0), (self.UNIT, 1), ("true", 0)):
            self.assertEqual(self.run_cmd(cmd, repo=self.good), rc)
        self.assertEqual(self.check(), self.green(
            f"covered by `true`, which {self.in_worktree(self.good)}", self.UNIT))

    def test_on_one_content_the_later_of_its_own_failed_run_and_a_covering_pass_counts(self):
        self.put("ok.txt")  # the main checkout's files are good's now
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.run_cmd(self.UNIT), 1)
        self.assertEqual(self.check(), self.red("the run exited 1", self.UNIT))
        self.assertEqual(self.run_cmd(self.OK), 0)
        self.assertEqual(self.check(), self.green(
            "covered by `test -f ok.txt`, which passed on these files", self.UNIT))
        self.assertEqual(self.run_cmd(self.UNIT), 1)
        self.assertEqual(self.check(), self.red("the run exited 1", self.UNIT))

    def test_its_own_pass_is_named_before_a_later_covering_one(self):
        self.put("unit.txt", repo=self.good)
        self.assertEqual(self.run_cmd(self.UNIT, repo=self.good), 0)
        self.assertEqual(self.run_cmd(self.OK, repo=self.good), 0)
        self.assertEqual(self.check(self.good), self.green("passed on these files", self.UNIT))
        self.assertEqual(self.check(), self.green(self.in_worktree(self.good), self.UNIT))

    def test_the_red_line_gives_its_own_failed_run_else_the_last_covering_one(self):
        self.cover("exit 2", self.repo)
        self.run_cmd("exit 2")
        self.run_cmd(self.OK)
        self.assertEqual(self.check(), self.red("covered by `test -f ok.txt`, which exited 1", self.UNIT))
        self.run_cmd("exit 2")
        self.assertEqual(self.check(), self.red("covered by `exit 2`, which exited 2", self.UNIT))
        self.run_cmd(self.UNIT)
        self.run_cmd("exit 2")
        self.assertEqual(self.check(), self.red("the run exited 1", self.UNIT))

    def test_a_covering_command_that_failed_after_its_pass_on_the_same_files_backs_nothing(self):
        suite = "test ! -f .git/flag"  # outside the tree: the files stay as they were
        self.cover(suite, self.repo)
        self.assertEqual(self.run_cmd(suite), 0)
        open(os.path.join(self.repo, ".git", "flag"), "w").close()
        self.assertEqual(self.run_cmd(suite), 1)
        self.assertEqual(self.check(), self.red(f"covered by `{suite}`, which exited 1", self.UNIT))


# this Python by its name, its folder first on PATH (setUp): a plain word, which a full path quoted is not
PY = os.path.basename(sys.executable)


class MissingRunner(VerifyCase):
    """A run that fails because its runner is not installed is n/a (env) naming what to install (#117): after a
    failing exit task-verify asks whether the runner is there. A runner that is there and fails is a failed run,
    whatever it printed."""

    def setUp(self):
        super().setUp()
        os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
        self.seen = []  # (argv, kwargs) of each faked process: the run, then the questions about it

    def module(self, name, body, folder=""):
        os.makedirs(os.path.join(self.repo, folder), exist_ok=True)
        with open(os.path.join(self.repo, folder, f"{name}.py"), "w") as f:
            f.write(body)

    def call(self, argv, payload=None):
        """VerifyCase.call, with what the run's own processes write to fd 1 and 2 kept in self.child_output, not
        passed on: a runner's `No module named pytest` would otherwise land in this suite's own output"""
        with tempfile.TemporaryFile() as out:
            sys.stdout.flush()
            sys.stderr.flush()
            saved = os.dup(1), os.dup(2)
            os.dup2(out.fileno(), 1)
            os.dup2(out.fileno(), 2)
            try:
                return super().call(argv, payload)
            finally:
                os.dup2(saved[0], 1)
                os.dup2(saved[1], 2)
                os.close(saved[0])
                os.close(saved[1])
                out.seek(0)
                self.child_output = out.read().decode("utf-8", "replace")

    def na(self, cmd, fix):
        """`cmd` reads n/a (env) with `fix`: in run (exit 5, its line last on stderr) and in check"""
        rc, err = self.call(["--repo", self.repo, "run", "--", cmd])
        self.ran = self.child_output  # what the run itself wrote, before the check below replaces it
        self.assertEqual(rc, 5, err)
        self.assertTrue(err.endswith(f"task-verify: `{cmd}` is n/a (env): {fix}\n"), err)
        rc, out = self.gate(cmd)
        self.assertEqual(rc, 1)
        self.assertIn(f"`{cmd}`: n/a (env): {fix}\n", out)

    def failed(self, cmd, rc):
        """`cmd` ran and failed: its exit code, never n/a"""
        self.assertEqual(self.run_cmd(cmd), rc)
        self.assertIn(f"`{cmd}`: the run exited {rc}\n", self.gate(cmd)[1])

    def script(self, folder, body, name="python3"):
        """a sh script `name` in `folder`: the run's bash starts it (Git Bash too), task-verify never does"""
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w", newline="\n") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
        return path

    def real_python(self, folder):
        """a python3 in `folder` that is this Python"""
        return self.script(folder, f'exec "{sys.executable.replace(os.sep, "/")}" "$@"\n')

    def no_module_python(self, folder):
        """a python3 in `folder` that finds no module (exit 3 for the probe) and fails every run (exit 1)"""
        return self.script(folder, 'case "$1" in -c) exit 3;; esac\nexit 1\n')

    def startup_puts_first(self, folder):
        """BASH_ENV: a file bash reads before each `-c` line, putting `folder` first on PATH, as a profile might"""
        env_file = os.path.join(os.path.realpath(self.tmp.name), "bash_env")
        with open(env_file, "w", newline="\n") as f:
            f.write(f'PATH="{folder.replace(os.sep, "/")}:$PATH"\n')
        os.environ["BASH_ENV"] = env_file

    def test_the_python_asked_is_the_one_the_runs_shell_finds_after_its_startup_file(self):
        """BASH_ENV (zsh: ~/.zshenv) can change PATH before the line runs: the probe asks that python, not the one on
        the PATH task-verify inherited"""
        self.module("ekit_runner", "import sys\nsys.exit(1)\n")
        base = os.path.realpath(self.tmp.name)
        self.real_python(os.path.join(base, "venv"))
        self.no_module_python(os.path.join(base, "sysbin"))
        os.environ["PATH"] = os.path.join(base, "sysbin") + os.pathsep + os.environ["PATH"]
        self.startup_puts_first(os.path.join(base, "venv"))
        self.failed("python3 -m ekit_runner", 1)

    def test_a_startup_file_putting_a_python_without_the_module_first_is_n_a(self):
        """the mirror: the inherited PATH's python would find the module, the one the run uses does not"""
        self.module("ekit_runner", "import sys\nsys.exit(1)\n")
        base = os.path.realpath(self.tmp.name)
        self.no_module_python(os.path.join(base, "nomod"))
        self.real_python(os.path.join(base, "venv"))
        os.environ["PATH"] = os.path.join(base, "venv") + os.pathsep + os.environ["PATH"]
        self.startup_puts_first(os.path.join(base, "nomod"))
        self.na("python3 -m ekit_runner", "install module ekit_runner for python3 (that Python finds no ekit_runner)")

    def test_a_python_its_shell_does_not_find_is_named_as_the_command_to_install(self):
        self.na("python9.99 -m pytest", "install python9.99 (bash finds no python9.99)")

    def fake_runs(self, rc, answer):
        """bash found and its process faked: the run exits `rc`; a python probe (a line that holds the find_spec
        line) gets answer(argv): an exit code, or an exception it raises; git runs for real. Returns the probes'
        (argv, cwd)."""
        real, probes = subprocess.run, []

        def run(argv, **kw):
            if argv[0] == "git":
                return real(argv, **kw)
            self.seen.append((argv, kw))
            if tv.FINDS in (argv if isinstance(argv, str) else " ".join(argv)):
                probes.append((argv, kw.get("cwd")))
                got = answer(argv)
                if isinstance(got, BaseException):
                    raise got
                return subprocess.CompletedProcess(argv, got)
            return subprocess.CompletedProcess(argv, rc)
        patches = (mock.patch.object(tv.shells, "find", return_value="/fake/bash"),
                   mock.patch.object(tv.subprocess, "run", side_effect=run),
                   mock.patch.dict(os.environ, {"EKIT_SHELL": "bash"}))
        return probes, patches

    # the runner is not there

    def test_python_m_of_a_module_not_installed_is_n_a_env_naming_the_module_and_python(self):
        self.na(f"{PY} -m ekit_absent_runner -q",
                f"install module ekit_absent_runner for {PY} (that Python finds no ekit_absent_runner)")

    def test_pytest_missing_points_at_the_readme(self):
        self.na(f"{PY} -I -S -m pytest -q",  # -S: no site-packages, so this Python finds no pytest
                f"install module pytest for {PY} -I -S (that Python finds no pytest; ekit's README § Development "
                "names the version CI installs)")
        self.assertTrue("No module named pytest" in self.ran)  # the runner's own line is shown, not read

    def test_a_submodule_of_a_package_not_installed_names_the_package(self):
        self.na(f"{PY} -m ekit_absent_pkg.cli",
                f"install module ekit_absent_pkg for {PY} (that Python finds no ekit_absent_pkg)")

    def test_a_missing_module_is_found_whatever_else_the_interpreter_printed(self):
        self.na(f"{PY} -X importtime -m ekit_absent_runner",  # importtime prints a line per import first
                f"install module ekit_absent_runner for {PY} -X importtime (that Python finds no ekit_absent_runner)")

    def test_a_stack_folder_is_where_the_module_is_asked_for(self):
        self.module("ekit_runner", "import sys\nsys.exit(1)\n")  # in the repo root, not in sub
        os.mkdir(os.path.join(self.repo, "sub"))
        self.na(f"cd sub && {PY} -m ekit_runner",
                f"install module ekit_runner for {PY} (that Python finds no ekit_runner)")
        self.module("ekit_other", "import sys\nsys.exit(1)\n", folder="sub")
        self.failed(f"cd sub && {PY} -m ekit_other", 1)

    def test_a_python_that_is_only_the_store_stub_is_n_a_env(self):
        """the stub prints `Python was not found` and exits 9009, which only Windows can give: faked here"""
        real = subprocess.run

        def run(argv, **kw):
            return real(argv, **kw) if argv[0] == "git" else subprocess.CompletedProcess(argv, 9009)
        with mock.patch.object(tv.subprocess, "run", side_effect=run):
            self.assertEqual(self.run_cmd("python3 -m pytest"), 5)
        self.gate("python3 -m pytest")
        self.assertEqual(self.check(), (1, "`python3 -m pytest`: n/a (env): install Python: python3 ran no Python "
                                           "(exit 9009, the Microsoft Store stub)\n"))

    def test_a_command_not_on_path_is_n_a_env_naming_it(self):
        self.na("ekit_absent_tool117 --version", "install ekit_absent_tool117 (bash finds no ekit_absent_tool117)")

    def test_a_line_with_a_leading_assignment_is_never_asked_about(self):
        """NAME=value changes what the run finds (PATH=.venv/bin:..., PYTHONPATH=...): no line with one is read"""
        self.failed("EKIT_X=1 ekit_absent_tool117", 127)
        for shell, rc in (("powershell", 1), ("cmd", 9009)):
            with self.subTest(shell=shell):
                find, run, env = self.faked(shell, rc)
                with find, run, env:
                    self.assertEqual(self.run_cmd(f"EKIT_X=1 ekit_absent_tool117 {shell}"), rc)

    def test_a_command_word_that_is_no_plain_name_or_path_is_never_asked_about(self):
        """`. ./x.ps1` (dot-sourcing), `..`, a word led by `-`: PowerShell's 1 and a probe that finds none would
        read `install .`"""
        for i, cmd in enumerate((". ./run-tests.ps1", ".. x", "-ekit_absent_tool117 x", "./ x")):
            with self.subTest(cmd=cmd):
                find, run, env = self.faked("pwsh", 1)
                with find, run, env:
                    self.assertEqual(self.run_cmd(cmd), 1)

    def test_a_module_name_that_is_no_dotted_name_is_never_asked_about(self):
        self.failed(f"{PY} -m ekit-absent-runner", 1)

    def test_a_cd_into_a_folder_that_is_no_plain_word_is_never_asked_about(self):
        """`cd sub$x` is `cd sub` to bash: the folder the run is in is not the word as written"""
        for d in ("sub", "sub$x"):
            os.mkdir(os.path.join(self.repo, d))
        self.failed("cd sub$x && ekit_absent_tool117", 127)

    def test_the_python_asked_is_the_one_the_run_finds_from_its_folder(self):
        """a relative path or PATH entry is the run's folder's, not task-verify's own: task-verify runs from a folder
        with no .venv, the repo's .venv python3 is this Python, and a later PATH entry's python3 finds nothing"""
        self.module("ekit_runner", "import sys\nsys.exit(1)\n")
        base = os.path.realpath(self.tmp.name)
        self.real_python(os.path.join(self.repo, ".venv", "bin"))
        self.no_module_python(os.path.join(base, "sysbin"))
        os.environ["PATH"] = os.path.join(base, "sysbin") + os.pathsep + os.environ["PATH"]
        os.mkdir(os.path.join(base, "elsewhere"))
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(os.path.join(base, "elsewhere"))
        self.failed("./.venv/bin/python3 -m ekit_runner", 1)
        os.environ["PATH"] = ".venv/bin" + os.pathsep + os.environ["PATH"]
        self.failed("python3 -m ekit_runner", 1)
    def test_a_zero_exit_is_never_n_a(self):
        self.assertEqual(self.run_cmd(f"{PY} -m ekit_absent_runner || true"), 0)
        self.assertEqual(self.gate(f"{PY} -m ekit_absent_runner || true"), (0, f"`{PY} -m ekit_absent_runner || true`: passed on these files\n"))

    def test_a_zero_exit_is_never_asked_about(self):
        probes, patches = self.fake_runs(0, lambda argv: 3)  # a probe would say: no such module
        with patches[0], patches[1], patches[2]:
            self.assertEqual(self.run_cmd("python3 -m pytest"), 0)
        self.assertEqual((probes, self.gate("python3 -m pytest")), ([], (0, "`python3 -m pytest`: passed on these files\n")))

    def test_an_installed_runner_whose_test_cannot_import_is_a_failed_run(self):
        self.module("ekit_runner", "import ekit_absent_dep\n")
        self.failed(f"{PY} -m ekit_runner", 1)

    def test_an_installed_runner_whose_only_line_says_no_module_named_it_is_a_failed_run(self):
        self.module("ekit_runner", "import sys\nsys.stderr.write('ImportError while loading conftest: x.y: No module "
                                   "named ekit_runner\\n')\nsys.exit(4)\n")
        self.failed(f"{PY} -m ekit_runner", 4)

    def test_an_installed_runner_exiting_127_over_a_missing_argument_word_is_a_failed_run(self):
        self.module("ekit_runner", "import sys\nsys.stderr.write('sh: 1: ekit_absent_tool117: command not found\\n')\n"
                                   "sys.exit(127)\n")
        self.failed(f"{PY} -m ekit_runner -k ekit_absent_tool117", 127)

    def test_exit_127_from_a_builtin_is_a_failed_run(self):
        self.failed("exit 127", 127)

    def test_only_the_first_command_is_asked_about(self):
        self.failed("true && ekit_absent_tool117", 127)

    def test_a_probe_that_hangs_is_a_failed_run(self):
        probes, patches = self.fake_runs(1, lambda argv: subprocess.TimeoutExpired(argv, tv.PROBE_SECONDS))
        with patches[0], patches[1], patches[2]:
            self.failed("python3 -m pytest", 1)
        self.assertEqual(len(probes), 1)

    def test_the_default_command_with_its_runner_missing_is_n_a(self):
        probes, patches = self.fake_runs(1, lambda argv: 3)  # 3: what the probe exits for no such module
        with patches[0], patches[1], patches[2]:
            self.na("python3 -m pytest", "install module pytest for python3 (that Python finds no pytest; ekit's "
                                         "README § Development names the version CI installs)")
        self.assertTrue(probes[0][0][-1].startswith("python3 -c ") and probes[0][0][-1].endswith(" pytest"))

    def test_a_line_that_is_not_one_plain_command_is_never_asked_about(self):
        """only a plain simple command is parsed: a separator, redirect, subshell, quote or expansion anywhere in it
        (assignments included) and the run is a failed run, as it was before #117"""
        self.module("ekit_runner", "import sys\nsys.exit(1)\n")
        self.module("ekit_pkg", "import sys\nsys.exit(1)\n", folder="src")
        os.mkdir(os.path.join(self.repo, "sub"))
        for i, (cmd, rc) in enumerate((
                (f"{PY} -m ekit_runner&&echo ok", 1),
                (f"{PY} -m ekit_runner;echo $? >/dev/null; exit 1", 1),
                ("true; ekit_absent_tool117", 127),
                ("(cd sub && ekit_absent_tool117)", 127),
                ("2>/dev/null ekit_absent_tool117", 127),
                (f"PYTHONPATH=$PWD/src {PY} -m ekit_pkg", 1),
                (f'PYTHONPATH="$(pwd)/src" {PY} -m ekit_pkg', 1),
                ("ekit_absent_tool117 'a b'", 127))):
            with self.subTest(cmd=cmd):
                self.failed(cmd, rc)

    def test_a_probe_with_an_answer_it_does_not_know_is_a_failed_run(self):
        for shell, rc, probe_rc in (("bash", 127, 2), ("powershell", 1, 7)):
            with self.subTest(shell=shell):
                find, run, env = self.faked(shell, rc, probe_rc)
                with find, run, env:
                    self.assertEqual(self.run_cmd(f"ekit_absent_tool117 {shell}"), rc)

    def test_a_probe_that_errors_is_a_failed_run(self):
        for i, answer in enumerate((lambda argv: 2, lambda argv: OSError("cannot start"))):
            probes, patches = self.fake_runs(1, answer)
            with self.subTest(i=i), patches[0], patches[1], patches[2]:
                self.failed("python3 -m pytest", 1)

    def test_stdout_and_stderr_keep_their_order(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(_kit.SCRIPTS, "task-verify.py"), "--repo", self.repo,
                            "run", "--", "echo o1; echo e1 >&2; echo o2; echo e2 >&2"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        self.assertEqual(r.stdout.splitlines()[:4], ["o1", "e1", "o2", "e2"])

    def test_a_closed_stderr_does_not_hang_the_run(self):
        p = subprocess.Popen([sys.executable, "-I", os.path.join(_kit.SCRIPTS, "task-verify.py"), "--repo", self.repo,
                              "run", "--", "for i in $(seq 1 30000); do echo line$i >&2; done; exit 1"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        p.stderr.readline()
        p.stderr.close()
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            self.fail("the run hung once its stderr closed")

    def test_a_child_left_running_does_not_hold_the_run(self):
        start = time.monotonic()
        self.assertEqual(self.run_cmd("(sleep 6; echo late >&2) & echo bg"), 0)
        self.assertLess(time.monotonic() - start, 4)

    # PowerShell and cmd, their processes faked

    def faked(self, shell, rc, probe_rc=3):
        """`shell` found and its process faked: the run exits `rc`, a probe (Get-Command, command -v) `probe_rc`;
        git runs for real"""
        real = subprocess.run

        def run(argv, **kw):
            if argv[0] == "git":
                return real(argv, **kw)
            self.seen.append((argv, kw))
            line = argv if isinstance(argv, str) else " ".join(argv)
            probing = "Get-Command" in line or "command -v" in line
            return subprocess.CompletedProcess(argv, probe_rc if probing else rc, "", "")
        return mock.patch.object(tv.shells, "find", return_value=f"/fake/{shell}"), \
            mock.patch.object(tv.subprocess, "run", side_effect=run), \
            mock.patch.dict(os.environ, {"EKIT_SHELL": shell})

    def test_powershell_and_cmd_not_finding_the_command_is_n_a_env(self):
        for shell, rc in (("powershell", 1), ("pwsh", 1), ("cmd", 9009)):
            with self.subTest(shell=shell):
                cmd = f"ekit_absent_tool117 -q {shell}"
                find, run, env = self.faked(shell, rc)
                with find, run, env:
                    self.assertEqual(self.run_cmd(cmd), 5)
                self.gate(f"{cmd}")
                self.assertIn(f"`{cmd}`: n/a (env): install ekit_absent_tool117 ({shell} finds no "
                              "ekit_absent_tool117)\n", self.check()[1])

    def test_cmd_finds_a_command_in_the_runs_own_folder_first(self):
        """cmd.exe looks in its folder before PATH: a tool there is found, so its 9009 is its own"""
        tool = os.path.join(self.repo, "ekit_tool_here" + (".exe" if os.name == "nt" else ""))
        open(tool, "w").close()
        os.chmod(tool, 0o755)
        find, run, env = self.faked("cmd", 9009)
        with find, run, env:
            self.assertEqual(self.run_cmd("ekit_tool_here -q"), 9009)

    def test_a_tool_missing_in_a_stack_folder_is_n_a(self):
        os.mkdir(os.path.join(self.repo, "sub"))
        self.na("cd sub && ekit_absent_tool117", "install ekit_absent_tool117 (bash finds no ekit_absent_tool117)")

    def test_a_lone_cd_step_is_never_asked_about(self):
        os.mkdir(os.path.join(self.repo, "sub"))
        find, run, env = self.faked("pwsh", 1)
        with find, run, env:
            self.assertEqual(self.run_cmd("cd sub &&"), 1)

    def test_cmd_finds_a_path_from_the_runs_own_folder(self):
        """a word with a `/` is a path: cmd looks for it from its folder, not on PATH"""
        tool = os.path.join(self.repo, "bin", "ekit_tool_here" + (".exe" if os.name == "nt" else ""))
        os.mkdir(os.path.dirname(tool))
        open(tool, "w").close()
        os.chmod(tool, 0o755)
        find, run, env = self.faked("cmd", 9009)
        with find, run, env:
            self.assertEqual(self.run_cmd("bin/ekit_tool_here -q"), 9009)
            self.assertEqual(self.run_cmd("bin/ekit_absent_tool117 -q"), 5)
        self.gate("bin/ekit_absent_tool117 -q")
        self.assertEqual(self.check(), (1, "`bin/ekit_absent_tool117 -q`: n/a (env): install bin/ekit_absent_tool117 "
                                           "(cmd finds no bin/ekit_absent_tool117)\n"))

    def test_the_module_question_is_one_line_each_shell_runs_the_same(self):
        """`<python> [flags] -c "<find_spec>" <pkg>`, double-quoted: the find_spec line holds no `$`, backtick, `!` or
        quote, so bash, PowerShell and cmd each pass it as one word"""
        finds = ('"import importlib.util as u, sys; sys.exit(0 if u.find_spec(sys.argv[1]) else 3)"')
        for shell, rc in (("bash", 1), ("pwsh", 1), ("cmd", 1)):
            with self.subTest(shell=shell):
                probes, patches = self.fake_runs(rc, lambda argv: 3)
                with patches[0], patches[1], mock.patch.dict(os.environ, {"EKIT_SHELL": shell}):
                    self.assertEqual(self.run_cmd(f"python3 -X utf8 -m pytest.main -q {shell}"), 5)
                line = probes[0][0] if isinstance(probes[0][0], str) else probes[0][0][-1]
                self.assertIn(f"python3 -X utf8 -c {finds} pytest", line)

    def bash_says(self, cmd, rc, module=3, lookup=1):
        """exit code of `run -- cmd` with bash faked: the run exits `rc`, the module question `module`, `command -v`
        `lookup`"""
        probes, patches = self.fake_runs(rc, lambda argv: module)
        real_run = patches[1].kwargs["side_effect"]

        def run(argv, **kw):
            line = argv if isinstance(argv, str) else " ".join(argv)
            if argv[0] != "git" and "command -v" in line:
                self.seen.append((argv, kw))
                return subprocess.CompletedProcess(argv, lookup)
            return real_run(argv, **kw)
        with patches[0], mock.patch.object(tv.subprocess, "run", side_effect=run), patches[2]:
            return self.run_cmd(cmd)

    def test_the_plain_word_rule_letter_by_letter(self):
        """letters, digits and `_ . / : + = -` are plain; any other character in any word is not"""
        self.assertEqual(self.bash_says("ekit_absent_tool117 --o=a:b+c./d_e-f9", 127), 5)
        for i, ch in enumerate("&;()<>|$'\"`*?~{}[]!#%@,^\\"):
            with self.subTest(ch=ch):
                self.assertEqual(self.bash_says(f"ekit_absent_tool117 x{ch}y", 127), 127)

    def test_the_command_word_rule(self):
        for cmd in ("../ekit_absent_tool117", "/opt/ekit_absent_tool117", "./ekit_absent_tool117", "_ekit_absent",
                    "9ekit_absent"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_says(cmd, 127), 5)
        for cmd in (".ekit_absent_tool117", "...", "./", "-x", "=x", "a=b"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_says(cmd, 127), 127)

    def test_which_words_are_a_python(self):
        for i, py in enumerate(("python3.12", "python", "py", "python.exe", "Python3", "/usr/bin/python3")):
            with self.subTest(py=py):
                self.assertEqual(self.bash_says(f"{py} -m pytest", 1), 5)
                self.gate(f"{py} -m pytest")
                self.assertIn(f"`{py} -m pytest`: n/a (env): install module pytest for {py} (", self.check()[1])
        for py in ("pythonic", "cpython3", "py3x"):
            with self.subTest(py=py):
                self.assertEqual(self.bash_says(f"{py} -m pytest", 1), 1)

    def test_which_lines_are_a_module_run(self):
        for cmd, interp, pkg in (("python3 -E -m pytest", "python3 -E", "pytest"),
                                 ("python3 -W ignore -m pytest", "python3 -W ignore", "pytest"),
                                 ("python3 -X utf8 -I -mpytest", "python3 -X utf8 -I", "pytest"),
                                 ("python3 -m ekit_a.b.c", "python3", "ekit_a")):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_says(cmd, 1), 5)
                self.gate(f"{cmd}")
                self.assertIn(f"`{cmd}`: n/a (env): install module {pkg} for {interp} (", self.check()[1])
        for cmd in ("python3 -m", "python3 -I", "python3 script.py -m pytest", "python3 -cpass -m pytest",
                    "python3 -c pass -m pytest", "python3 -m 1abc", "python3 -m ekit-a"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.bash_says(cmd, 1), 1)

    def test_the_module_question_is_asked_as_the_run_is_started(self):
        """in the run's folder, with the run's environment, bounded by PROBE_SECONDS (10 s)"""
        os.makedirs(os.path.join(self.repo, "a", "b"))
        real_env_for = tv.shells.env_for  # the run's environment marked, as Windows marks it with Git Bash's dirs
        with mock.patch.object(tv.shells, "env_for", lambda exe, name: dict(real_env_for(exe, name), EKIT_MARK="1")):
            self.assertEqual(self.bash_says("cd a && cd b && python3 -m pytest", 1), 5)
        (run_argv, run_kw), (q_argv, q_kw) = self.seen
        self.assertEqual(os.path.normpath(q_kw["cwd"]), os.path.join(self.repo, "a", "b"))
        self.assertEqual((q_kw["env"]["EKIT_MARK"], q_kw["env"], q_kw["timeout"], tv.PROBE_SECONDS),
                         ("1", run_kw["env"], 10, 10))

    def test_the_lookup_question_lines(self):
        """bash: `command -v <word>`; its 1 (bash, zsh) and 127 (dash) are none found; PowerShell: Get-Command"""
        for lookup, want in ((1, 5), (127, 5), (0, 127), (2, 127)):
            with self.subTest(lookup=lookup):
                self.seen = []
                self.assertEqual(self.bash_says(f"ekit_absent_tool117 l{lookup}", 127, lookup=lookup), want)
                self.assertEqual(self.seen[-1][0][-1], "command -v ekit_absent_tool117 >/dev/null 2>&1")
        self.seen = []
        find, run, env = self.faked("pwsh", 1)
        with find, run, env:
            self.assertEqual(self.run_cmd("ekit_absent_tool117 ps"), 5)
        self.assertTrue(self.seen[-1][0][-1].startswith(
            "if (Get-Command -ErrorAction SilentlyContinue 'ekit_absent_tool117') { exit 0 } else { exit 3 }"))

    def test_cmd_reads_a_relative_path_entry_from_the_runs_folder(self):
        tool = os.path.join(self.repo, "tools", "ekit_tool_here" + (".exe" if os.name == "nt" else ""))
        os.mkdir(os.path.dirname(tool))
        open(tool, "w").close()
        os.chmod(tool, 0o755)
        os.environ["PATH"] = "tools" + os.pathsep + os.environ["PATH"]
        find, run, env = self.faked("cmd", 9009)
        with find, run, env:
            self.assertEqual(self.run_cmd("ekit_tool_here -q"), 9009)

    def test_an_n_a_run_is_recorded_with_no_exit_code_in_its_shell(self):
        self.assertEqual(self.run_cmd("ekit_absent_tool117 rec"), 5)
        with open(os.path.join(self.repo, ".git", "ekit", "verify.json")) as f:
            run = [r for r in json.load(f) if r["cmd"] == "ekit_absent_tool117 rec"][0]
        with open(os.path.join(self.repo, ".git", "ekit", "shells.json")) as f:
            kept = json.load(f)["ekit_absent_tool117 rec"]["name"]
        self.assertEqual((run["rc"], run["shell"], run["na"], kept),
                         (None, "bash", "install ekit_absent_tool117 (bash finds no ekit_absent_tool117)", "bash"))

    def test_powershell_finding_the_command_and_cmd_with_another_exit_are_failed_runs(self):
        for shell, rc, probe in (("powershell", 1, 0), ("pwsh", 3, 3), ("cmd", 1, 3)):
            with self.subTest(shell=shell):
                find, run, env = self.faked(shell, rc, probe)
                with find, run, env:
                    self.assertEqual(self.run_cmd(f"ekit_absent_tool117 -q {shell}"), rc)


class Usage(VerifyCase):
    def test_run_without_a_command_is_a_usage_error(self):
        usage = (2, "usage: task-verify.py [--repo DIR] declare -- CMD... | covers COVERED -- CMD... | run -- CMD... | "
                    "check | finish [--hook] | install-pre-push\n")
        for argv in ([], ["--repo"], ["--repo", self.repo], ["run"], ["run", "--"], ["run", "--", "", " "],
                     ["--repo", self.repo, "run", "--"], ["--repo", self.repo, "run", "true"], ["bogus", "--", "true"],
                     ["run", "true", "--"], ["--hook", "x"], ["check", "s1", "s2"],
                     ["finish", "x"], ["finish", "--hook", "x"], ["install-pre-push", "x"], ["declare"],
                     ["declare", "--"], ["declare", "true"], ["declare", "--", " "], ["--session"],
                     ["--session", "s1"], ["--repo", self.repo, "--session"], ["--session", "", "declare", "--", "true"],
                     ["covers"], ["covers", " ", "--", "true"], ["covers", "x", "--", " "]):
            with self.subTest(argv=argv):
                self.assertEqual(self.call(argv), usage)

    def test_outside_a_repo_every_verb_is_an_error(self):
        base = os.path.realpath(self.tmp.name)
        for verb in (["declare", "--", "true"], ["check"], ["finish"], ["install-pre-push"]):
            with self.subTest(verb=verb):
                self.assertEqual(self.call(["--repo", base, *verb]), (2, f"task-verify: not a git repo: {base}\n"))
        rc, err = self.call(["--repo", base, "run", "--", "true"])
        self.assertEqual((rc, err), (2, f"task-verify: not a git repo: {os.path.realpath(self.tmp.name)}\n"))


if __name__ == "__main__":
    unittest.main()
