"""scripts/mech-head.py (#184): one call runs the mech checks for the head a review request names and refuses a result
for any other commit. The stack flags come from the repo's mech-review caller, so the orchestrator spells none out.

main(argv) in this process (R3's mutmut sees only in-process calls). git runs for real on throwaway repos; the engine
runs for real on a one-file python project (R2 and R1 take about a second)."""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import red

mh = _kit.load("mech-head")
ekit = _kit.load("ekit")

CALLER = """name: mech-review
on: pull_request
jobs:
  mech-review:
    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0
    with:
      stack: python
      test-paths: |
        checks/**
      protected-paths: 'locked/**'
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


KEPT = {}  # {(command, files, environment): the answer} of the engine's test runs: once


def setUpModule():
    """KEPT starts empty: mutmut runs the tests on the code as written, then once more in a fork for each mutant, and an
    answer kept from before the fork would stand in for the mutant's own."""
    KEPT.clear()


def files_in(folder):
    """{path: bytes} of the files under folder, less git's and what a pytest run leaves behind"""
    held = {}
    for at, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", ".pytest_cache")]
        for name in names:
            path = os.path.join(at, name)
            if name != ".git":  # a linked worktree's is a file, and names that worktree
                with open(path, "rb") as f:
                    held[os.path.relpath(path, folder)] = f.read()
    return held


def once(runner):
    """runner(argv, cwd) for the engine's runs of these repos' one-line tests: the same command on the same files, in
    whatever folder, in the same environment gets the answer it got first (#310). An answer that names its folder is
    never kept. The engine makes every call it makes with runner: only the program behind it is not started again."""
    def run(argv, cwd):
        env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}  # the name of the test that runs now
        asked = repr((argv, sorted(files_in(cwd).items()), sorted(env.items())))
        if asked in KEPT:
            return KEPT[asked]
        rc, out = runner(argv, cwd)
        if os.path.normpath(cwd) not in out:
            KEPT[asked] = rc, out
        return rc, out
    return run


class Repo(unittest.TestCase):
    """main: m.py and its test under checks/ (not the CLI's own tests/**), a caller naming checks/**; branch claude/x
    changes f and its expected value: R1 runs it red-first, R2 asks to confirm the new value."""

    caller = CALLER
    test_dir = "checks"

    def setUp(self):
        self.runs = mock.patch.object(red, "default_runner", lambda real=red.default_runner: once(real()))
        self.runs.start()
        self.addCleanup(self.runs.stop)
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        self.wt = os.path.join(self.tmp, "wt")
        os.makedirs(self.wt)
        git(self.wt, "init", "-q", "-b", "main")
        git(self.wt, "remote", "add", "origin", self.remote)
        if self.caller is not None:
            write(os.path.join(self.wt, ".github", "workflows", "mech.yml"), self.caller)
        self.base = self.change(1, "base")
        git(self.wt, "push", "-q", "origin", "main")
        git(self.wt, "checkout", "-q", "-b", "claude/x")
        self.head = self.change(2, "work")

    def change(self, value, msg):
        write(os.path.join(self.wt, "m.py"), f"def f():\n    return {value}\n")
        write(os.path.join(self.wt, self.test_dir, "test_m.py"),
              f"import sys, os\nsys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
              f"from m import f\n\n\ndef test_f():\n    assert f() == {value}\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", msg)
        return git(self.wt, "rev-parse", "HEAD")

    def run_it(self, *extra, head=None):
        return _kit.run_cli(["--repo", self.wt, "--base", self.base, "--head", head or self.head, *extra], main=mh.main)


class Once(unittest.TestCase):
    """once: what counts as the same run, over a runner that counts its starts"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        for folder in ("a", "b"):
            write(os.path.join(self.tmp, folder, "sub", "m.py"), "x = 1\n")
        self.starts = []
        self.says = "1 passed"
        patch = mock.patch.dict(KEPT, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, *argv, folder="a"):
        def runner(argv, cwd):
            self.starts.append((argv, cwd))
            return len(self.starts), self.says
        return once(runner)(list(argv), os.path.join(self.tmp, folder, "."))

    def test_the_same_command_on_the_same_files_starts_once(self):
        self.assertEqual([self.ask("t"), self.ask("t"), self.ask("t", folder="b")], [(1, "1 passed")] * 3)
        self.assertEqual(self.starts, [(["t"], os.path.join(self.tmp, "a", "."))])

    def test_what_a_run_leaves_behind_and_gits_own_are_not_its_files(self):
        self.ask("t")
        for left in ("__pycache__/m.pyc", "sub/__pycache__/m.pyc", ".pytest_cache/README.md", ".git"):
            write(os.path.join(self.tmp, "a", left), "left\n")
        write(os.path.join(self.tmp, "b", ".git", "HEAD"), "ref\n")
        self.assertEqual([self.ask("t"), self.ask("t", folder="b")], [(1, "1 passed")] * 2)

    def test_another_command_file_or_environment_starts_it_again(self):
        m = os.path.join(self.tmp, "a", "sub", "m.py")
        changes = (("the command", lambda: ("t", "-x")),
                   ("a file's text", lambda: write(m, "x = 2\n") or ("t",)),
                   ("a new file", lambda: write(os.path.join(self.tmp, "a", "n.py"), "") or ("t",)),
                   ("a file's name", lambda: os.rename(m, m + "i") or ("t",)),
                   ("the environment", lambda: os.environ.update(EKIT_TEST_ONCE="1") or ("t",)))
        self.ask("t")
        with mock.patch.dict(os.environ):
            for n, (what, change) in enumerate(changes, 2):
                with self.subTest(what=what):
                    self.assertEqual(self.ask(*change()), (n, "1 passed"))

    def test_the_name_of_the_running_test_is_not_its_environment(self):
        for name in ("one", "two"):
            with mock.patch.dict(os.environ, PYTEST_CURRENT_TEST=name):
                self.assertEqual(self.ask("t"), (1, "1 passed"))

    def test_an_answer_that_names_its_folder_is_not_kept(self):
        self.says = f"{os.path.join(self.tmp, 'a', 'sub', 'm.py')}:1: AssertionError"
        self.assertEqual([self.ask("t"), self.ask("t")], [(1, self.says), (2, self.says)])


class TheNamedHead(Repo):
    def test_the_worktree_head_gets_its_result_printed_and_verified(self):
        self.runs.stop()  # this test starts pytest for each run the engine asks for (and stack_auto, the other layout)
        r = self.run_it()
        self.assertEqual(r.returncode, 0, r.stderr)
        result = json.loads(r.stdout)
        self.assertEqual(result["head"], self.head)
        # checks/** from the caller: R1 finds the test (pass, or n/a on a python3 without pytest, as in CI)
        self.assertIn(result["checks"]["R1"]["status"], ("pass", "n/a"), result["checks"]["R1"])
        self.assertIn(f"verified: {self.head} is the review request's head and the worktree's head", r.stderr)

    def test_a_second_call_starts_no_test_run_and_says_the_same(self):
        asked, starts = [], []

        def counted(runs, real):
            return lambda argv, cwd: runs.append(argv) or real(argv, cwd)
        self.runs.stop()
        real = red.default_runner
        said = []
        for _ in range(2):
            with mock.patch.object(red, "default_runner", lambda: counted(asked, once(counted(starts, real())))):
                r = self.run_it()
            said.append((r.returncode, json.loads(r.stdout)["checks"]["R1"], json.loads(r.stdout)["entries"],
                         len(asked)))
            asked.clear()
        self.assertEqual(said[0], said[1])
        self.assertGreater(said[0][-1], 0)  # the engine asked as often the second time
        self.assertLessEqual(len(starts), 2)  # the base's files and the head's, less what an earlier test ran

    def test_a_later_worktree_head_is_refused_and_no_result_printed(self):
        later = self.change(3, "a commit after the review request")
        with mock.patch.object(mh.cli, "main", side_effect=AssertionError("the checks ran for a refused head")):
            r = self.run_it()  # refused before the checks run: a stale head costs no R1/R4 run
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn(f"refused: the worktree's head {later} is not the result's head {self.head}", r.stderr)

    def test_a_head_that_names_no_commit_cannot_be_told(self):
        r = self.run_it(head="0" * 40)
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn(f"refused: --head {'0' * 40} names no commit", r.stderr)

    def test_the_stack_flags_used_are_named(self):
        r = self.run_it()
        self.assertIn("mech-head: stack flags: --stack python --project-dir . --test-paths 'checks/**' "
                      "--protected-paths 'locked/**' --agent-prefix agent/", r.stderr)

    def test_a_fail_entry_is_exit_1_with_the_result(self):
        r = self.run_it("--test-paths", "elsewhere/**")  # R1: the changed test is outside test-paths
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([e["check"] for e in json.loads(r.stdout)["entries"] if e["severity"] == "fail"], ["R1"])


class ThePush(Repo):
    def test_a_remote_tip_behind_the_head_passes_before_the_push_and_is_refused_after(self):
        git(self.wt, "push", "-q", "-u", "origin", f"{self.base}:refs/heads/claude/x")
        git(self.wt, "branch", "-q", "--set-upstream-to", "origin/claude/x")
        before = self.run_it()
        self.assertEqual(before.returncode, 0, before.stderr)
        self.assertIn("is behind it (not pushed yet", before.stderr)
        after = self.run_it("--pushed")
        self.assertEqual(after.returncode, 3, after.stderr)
        self.assertEqual(after.stdout, "")
        self.assertIn(f"refused: the remote tip of origin/claude/x {self.base} is not the result's head {self.head}",
                      after.stderr)

    def test_a_remote_that_cannot_be_asked_cannot_be_told(self):
        git(self.wt, "push", "-q", "-u", "origin", "claude/x")
        git(self.wt, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        r = self.run_it()
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("refused: cannot ask origin for claude/x's tip", r.stderr)

    def test_pushed_passes_once_the_tip_is_the_head(self):
        git(self.wt, "push", "-q", "-u", "origin", "claude/x")
        r = self.run_it("--pushed")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("and the remote tip of origin/claude/x", r.stderr)


class AfterThePush(Repo):
    """#328: --pushed is the call after a push, so a branch the remote does not have is refused, with why."""

    def refused(self, why):
        r = self.run_it("--pushed")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr, f"refused: {self.head} is not pushed ({why})\n")

    def test_a_branch_never_pushed_is_refused(self):
        self.refused("origin has no claude/x")

    def test_through_the_entry_the_next_line_says_to_push(self):
        r = _kit.run_cli(["mech-head", "--repo", self.wt, "--base", self.base, "--head", self.head, "--pushed"],
                         main=ekit.main)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("[ekit] Next: the branch is not pushed, as the line above says.", r.stderr)

    def test_an_upstream_of_another_name_is_named(self):
        git(self.wt, "push", "-q", "-u", "origin", "claude/x:review")
        self.refused("origin has no claude/x; the upstream of claude/x is origin/review")

    def test_an_upstream_of_the_same_name_is_not_named_again(self):
        git(self.wt, "push", "-q", "-u", "origin", "claude/x")
        git(self.wt, "push", "-q", "origin", ":claude/x")
        self.refused("origin has no claude/x")

    def test_a_detached_head_is_refused(self):
        git(self.wt, "push", "-q", "origin", "claude/x")
        git(self.wt, "checkout", "-q", "--detach")
        self.refused("detached HEAD")

    def test_a_repo_without_the_remote_is_refused(self):
        git(self.wt, "remote", "remove", "origin")
        self.refused("no remote origin")


class ThePushCommand(Repo):
    """#328: a pass before a push ends with the command that pushes the checked commit; nothing else prints one."""

    NEXT = "[ekit] Next: "

    def setUp(self):
        super().setUp()
        git(self.wt, "fetch", "-q", "origin")
        self.on_branch("fix")

    def on_branch(self, name):
        git(self.wt, "checkout", "-q", "-b", name, "origin/main")  # its upstream is main
        git(self.wt, "merge", "-q", "--ff-only", "claude/x")

    def tip(self, branch):
        return git(self.wt, "ls-remote", "origin", f"refs/heads/{branch}").split("\t")[0]

    def move(self, branch):
        """another clone pushes a commit on top of main to branch"""
        other = os.path.join(self.tmp, "other")
        subprocess.run(["git", "clone", "-q", "-b", "main", self.remote, other], check=True)
        git(other, "commit", "-q", "--allow-empty", "-m", "pushed elsewhere")
        git(other, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return git(other, "rev-parse", "HEAD")

    def command(self, *flags):
        r = self.run_it("--pre-push", *flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["head"], self.head)
        self.assertEqual(r.stderr.count(self.NEXT), 1, r.stderr)
        return r.stderr.splitlines()[-1].removeprefix(self.NEXT)

    def none(self, rc, *flags, head=None):
        r = self.run_it(*flags, head=head)
        self.assertEqual(r.returncode, rc, r.stderr)
        self.assertNotIn(self.NEXT, r.stderr)
        self.assertNotIn("git push", r.stderr)
        return r

    def ends_with_the_flags(self, r):
        self.assertTrue(r.stderr.splitlines()[-1].startswith("mech-head: stack flags: "), r.stderr)

    def test_it_pushes_the_checked_commit_alone_to_its_own_branch(self):
        moved = self.move("main")
        command = self.command()
        self.assertEqual(command, f"git push origin {self.head}:refs/heads/fix")
        self.assertEqual(self.tip("fix"), "")  # mech-head pushed nothing
        self.change(3, "after the check")
        git(self.wt, *shlex.split(command)[1:])
        self.assertEqual((self.tip("fix"), self.tip("main")), (self.head, moved))

    def test_it_names_the_branch_the_push_is_set_to(self):
        git(self.wt, "config", "remote.origin.push", "refs/heads/*:refs/heads/me/*")
        self.assertEqual(self.command(), f"git push origin {self.head}:refs/heads/me/fix")

    def test_a_push_refspec_for_head_names_the_branch(self):
        git(self.wt, "config", "remote.origin.push", "HEAD:refs/heads/review")
        self.assertEqual(self.command(), f"git push origin {self.head}:refs/heads/review")

    def test_a_push_of_another_branch_to_the_default_branch_gets_no_command_and_says_why(self):
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.wt, "config", "push.default", "upstream")
        r = self.none(0, "--pre-push")
        self.assertIn("the remote tip of origin/main", r.stderr)  # still the branch compared
        self.assertEqual(r.stderr.splitlines()[-1], "mech-head: no push command: a push of fix would update main, the "
                                                    "default branch of origin")

    def test_a_remote_that_names_no_default_branch_gets_no_command_for_main_or_master(self):
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/none")
        git(self.remote, "symbolic-ref", "refs/heads/alias", "refs/heads/main")  # not the remote's HEAD
        for there, given in (("main", False), ("master", False), ("review", True)):
            with self.subTest(there=there):
                git(self.wt, "config", "remote.origin.push", f"HEAD:refs/heads/{there}")
                if given:
                    self.assertEqual(self.command(), f"git push origin {self.head}:refs/heads/{there}")
                    continue
                r = self.none(0, "--pre-push")
                self.assertEqual(r.stderr.splitlines()[-1], "mech-head: no push command: a push of fix would update "
                                                            f"{there}, and origin names no default branch")

    def test_main_gets_its_command_where_the_default_branch_is_another(self):
        git(self.wt, "push", "-q", "origin", "main:refs/heads/develop")
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/develop")
        git(self.wt, "config", "push.default", "upstream")
        self.assertEqual(self.command(), f"git push origin {self.head}:refs/heads/main")

    def test_the_default_branch_itself_gets_its_command(self):
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        git(self.wt, "checkout", "-q", "main")
        git(self.wt, "merge", "-q", "--ff-only", "claude/x")
        self.assertEqual(self.command(), f"git push origin {self.head}:refs/heads/main")

    def test_a_default_branch_that_cannot_be_asked_for_gets_no_command(self):
        git(self.wt, "config", "push.default", "upstream")
        real = subprocess.run

        def run(argv, *args, **kw):
            if "--symref" in argv:
                return subprocess.CompletedProcess(argv, 128, "", "gone")
            return real(argv, *args, **kw)
        with mock.patch("subprocess.run", run):
            r = self.none(0, "--pre-push")
        self.assertEqual(r.stderr.splitlines()[-1], "mech-head: no push command: a push of fix would update main, and "
                                                    "origin did not say whether that is its default branch (gone)")

    def test_its_words_are_quoted_for_a_shell(self):
        self.on_branch("fix;$x")
        self.assertEqual(self.command(), f"git push origin '{self.head}:refs/heads/fix;$x'")

    def test_a_refusal_prints_none_and_names_the_branch(self):
        moved = self.move("fix")
        r = self.none(3, "--pre-push")
        self.assertIn(f"refused: the remote tip of origin/fix {moved} is not in this clone", r.stderr)

    def test_a_fail_entry_and_no_result_print_none(self):
        self.on_branch("claude/fix")  # an agent's branch: its R1 finding is a fail entry
        self.none(1, "--pre-push", "--test-paths", "elsewhere/**")
        self.none(2, "--pre-push", "--no-such-flag")

    def test_a_call_without_pre_push_prints_none(self):
        self.ends_with_the_flags(self.none(0))
        git(self.wt, "push", "-q", "origin", "fix")
        self.ends_with_the_flags(self.none(0, "--pushed"))

    def test_a_push_with_no_branch_or_no_remote_to_name_prints_none(self):
        git(self.wt, "checkout", "-q", "--detach")
        self.ends_with_the_flags(self.none(0, "--pre-push"))
        git(self.wt, "checkout", "-q", "fix")
        git(self.wt, "remote", "remove", "origin")
        self.ends_with_the_flags(self.none(0, "--pre-push"))


class TheFirstReview(Repo):
    """#326: the call before a review notes the branch's first verified head; `ekit report` names the commits after"""

    def setUp(self):
        super().setUp()
        state = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.tmp, "state")})
        state.start()
        self.addCleanup(state.stop)

    def extras(self):
        """the subjects `ekit report` names as extra"""
        out = _kit.run_cli(["report", "--repo", self.wt], main=ekit.main).stdout
        return [ln.split(" ", 4)[4] for ln in out.splitlines() if ln.startswith("Extra after review: ")]

    def test_the_first_verified_head_stays_the_mark(self):
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual(self.run_it(head=self.change(3, "extra one")).returncode, 0)
        self.change(4, "extra two")
        self.assertEqual(self.extras(), ["extra one", "extra two"])

    def test_a_head_with_a_fail_entry_is_reviewed_too(self):
        self.assertEqual(self.run_it("--protected-paths", "m.py").returncode, 1)
        self.change(3, "extra")
        self.assertEqual(self.extras(), ["extra"])

    def test_a_call_around_a_push_a_refusal_and_no_result_note_nothing(self):
        self.assertEqual(self.run_it("--pre-push").returncode, 0)
        git(self.wt, "push", "-q", "origin", "claude/x")
        self.assertEqual(self.run_it("--pushed").returncode, 0)
        self.assertEqual(self.run_it(head=self.base).returncode, 3)
        self.assertEqual(self.run_it("--no-such-flag").returncode, 2)
        self.change(3, "more work")
        self.assertEqual(self.extras(), [])

    def test_a_detached_head_notes_nothing(self):
        git(self.wt, "checkout", "-q", "--detach")
        self.assertEqual(self.run_it().returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "state")))

    def test_a_rebased_branch_gets_a_new_mark(self):
        self.run_it()
        git(self.wt, "commit", "-q", "--amend", "-m", "work, reworded")
        self.assertEqual(self.run_it(head=git(self.wt, "rev-parse", "HEAD")).returncode, 0)
        self.change(3, "extra")
        self.assertEqual(self.extras(), ["extra"])

    def test_a_store_that_cannot_be_written_is_said_and_changes_nothing_else(self):
        plain = self.run_it()
        write(os.path.join(self.tmp, "file"), "")
        with mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.tmp, "file")}):
            r = self.run_it()
        self.assertEqual((r.returncode, r.stdout), (0, plain.stdout))
        self.assertRegex(r.stderr.replace(plain.stderr, ""),  # the OS words the reason
                         r"\Amech-head: the first reviewed head is not noted \(.+\): `ekit report` will name no commit "
                         r"after it\n\Z")


class TheFlags(Repo):
    def test_a_flag_given_replaces_the_callers_value_and_other_words_go_to_all(self):
        r = self.run_it("--test-paths", "checks/**", "--linked-issue", "7")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.run_it("--protected-paths", "m.py")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("m.py", [e["file"] for e in json.loads(r.stdout)["entries"] if e["severity"] == "fail"])

    def test_the_callers_protected_paths_count(self):
        write(os.path.join(self.wt, "locked", "x.txt"), "x\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "touch a protected path")
        head = git(self.wt, "rev-parse", "HEAD")
        r = self.run_it(head=head)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("locked/x.txt", [e["file"] for e in json.loads(r.stdout)["entries"]])


    def test_ekits_own_caller_is_read(self):
        os.remove(os.path.join(self.wt, ".github", "workflows", "mech.yml"))
        shutil.copytree(os.path.join(_kit.ROOT, ".github", "workflows"), os.path.join(self.wt, ".github", "workflows"),
                        dirs_exist_ok=True)
        with mock.patch.object(mh, "engine", return_value=(2, "")):  # the flags line is printed before all runs
            r = self.run_it()
        self.assertIn("mech-head: stack flags: --stack python --project-dir . ", r.stderr)
        self.assertIn(" --test-paths 'tests/**' --test-paths '.ekit/scenarios/**' --protected-paths '.github/**' ",
                      r.stderr)  # mech-review-self.yml's, not the workflow's defaults
        self.assertNotIn("checks/**", r.stderr)

    def test_only_a_uses_line_that_calls_mech_review_counts(self):
        callers = ("    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0",
                   "    uses: ./.github/workflows/mech-review.yml",
                   "  - uses: 'EricleungDK/ekit/.github/workflows/mech-review.yml@main'",
                   "    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@0123abc # v0.6.0")
        others = ("    uses: actions/checkout@v4", "    # uses: ./.github/workflows/mech-review.yml",
                  "    uses: ./.github/workflows/mech-review.yml.bak", "    run: echo mech-review.yml")
        for line in callers + others:
            with self.subTest(line=line):
                write(os.path.join(self.wt, ".github", "workflows", "mech.yml"),
                      f"jobs:\n  mech-review:\n{line}\n    with:\n      test-paths: checks/**\n")
                with mock.patch.object(mh, "engine", return_value=(2, "")):
                    r = self.run_it("--stack", "python")
                self.assertEqual("--test-paths 'checks/**'" in r.stderr, line in callers, r.stderr)
                self.assertEqual("--test-paths 'tests/**'" in r.stderr, line in others, r.stderr)  # the defaults


class NoCaller(Repo):
    """no caller: the workflow's defaults, tests/** among them"""

    caller = None
    test_dir = "tests"

    def test_the_workflows_default_test_paths_apply(self):
        r = self.run_it("--stack", "python")
        self.assertEqual(r.returncode, 0, r.stderr)
        r1 = json.loads(r.stdout)["checks"]["R1"]  # tests/test_m.py is in tests/**: pass, or n/a without pytest
        self.assertIn(r1["status"], ("pass", "n/a"), r1)

    def test_stack_auto_is_settled_from_the_tracked_manifests(self):
        self.runs.stop()  # starts pytest for each run the engine asks for: here with tests/ and a manifest
        write(os.path.join(self.wt, "pyproject.toml"), "[project]\nname = 'm'\nversion = '0'\n")
        head = self.change(3, "a manifest")
        git(self.wt, "checkout", "-q", "main")
        write(os.path.join(self.wt, "pyproject.toml"), "[project]\nname = 'm'\nversion = '0'\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "manifest on main")
        base = git(self.wt, "rev-parse", "HEAD")
        git(self.wt, "checkout", "-q", "claude/x")
        r = _kit.run_cli(["--repo", self.wt, "--base", base, "--head", head], main=mh.main)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["head"], head)

    def test_a_plan_of_several_stacks_names_one_call_per_stack(self):
        git(self.wt, "checkout", "-q", "main")
        for folder in ("api", "web"):
            write(os.path.join(self.wt, folder, "pyproject.toml"), f"[project]\nname = '{folder}'\nversion = '0'\n")
        write(os.path.join(self.wt, ".ekit", "stack-plan.toml"),
              "".join(f'[[stack]]\nname = "{n}"\nfolder = "{n}"\nadapter = "python"\nstatus = "current"\n\n'
                      for n in ("api", "web")))
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "two planned stacks")
        base = git(self.wt, "rev-parse", "HEAD")
        git(self.wt, "checkout", "-q", "claude/x")
        git(self.wt, "merge", "-q", "--no-edit", "main")
        head = git(self.wt, "rev-parse", "HEAD")
        r = _kit.run_cli(["--repo", self.wt, "--base", base, "--head", head], main=mh.main)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("mech-head: no result: the stack plan runs 2 stacks: run this once per stack, with "
                      "`--stack python --project-dir api`; `--stack python --project-dir web`", r.stderr)

    def test_a_stack_auto_cannot_settle_is_no_result_naming_why(self):
        r = self.run_it()  # no manifest: auto finds no project
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("mech-head: no result: stack auto", r.stderr)
        self.assertNotIn("--stack S", r.stderr)  # never an invitation to guess a stack

    def test_with_no_caller_the_workflows_defaults_are_the_flags(self):
        with mock.patch.object(mh, "engine", return_value=(2, "")):
            r = self.run_it("--stack", "python")
        self.assertIn("mech-head: stack flags: --stack python --project-dir . --test-paths 'tests/**' --protected-paths "
                      "'.github/**' --agent-prefix agent/ --agent-prefix claude/ --agent-prefix codex/ --agent-prefix "
                      "copilot/ --agent-prefix cursor/\n", r.stderr)

    def test_the_workflow_states_those_defaults(self):
        """the pin's other half: the reusable workflow's own `workflow_call` defaults are the ones mech-head uses"""
        with open(os.path.join(_kit.ROOT, ".github", "workflows", "mech-review.yml"), encoding="utf-8") as f:
            text = f.read()
        rows = (
            ("stack", r"\n      stack:\n(?:        .*\n)*?        default: auto\n"),
            ("project-dir", r"\n      project-dir:\n(?:        .*\n)*?        default: \"\.\"\n"),
            ("test-paths", r"\n      test-paths:\n(?:        .*\n)*?        default: \|\n          tests/\*\*\n      \S"),
            ("protected-paths",
             r"\n      protected-paths:\n(?:        .*\n)*?        default: \|\n          \.github/\*\*\n      \S"),
            ("agent-branch-prefix", r"\n      agent-branch-prefix:\n(?:        .*\n)*?        default: \|\n          agent/\n"
                                    r"          claude/\n          codex/\n          copilot/\n          cursor/\n      \S"),
        )
        for name, default in rows:
            with self.subTest(input=name):
                self.assertRegex(text, default)

    def test_a_caller_after_a_workflow_that_is_not_text_is_read_from_a_yaml_file(self):
        folder = os.path.join(self.wt, ".github", "workflows")
        os.makedirs(folder)
        with open(os.path.join(folder, "a.yml"), "wb") as f:
            f.write(b"\xff\xfe not utf-8\n")
        write(os.path.join(folder, "b.yaml"), CALLER)
        with mock.patch.object(mh, "engine", return_value=(2, "")):  # the flags line is printed before all runs
            r = self.run_it()
        self.assertIn("mech-head: stack flags: --stack python --project-dir . --test-paths 'checks/**' "
                      "--protected-paths 'locked/**'", r.stderr)

    def test_a_word_all_refuses_is_no_result_with_its_exit_code(self):
        r = self.run_it("--stack", "python", "--no-such-flag")  # passed to all, whose argparse exits 2
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("mech-head: no result: mech-review all exited 2", r.stderr)

    def test_the_repo_the_base_and_the_head_are_required(self):
        given = {"--repo": self.wt, "--base": self.base, "--head": self.head}
        for left_out in given:
            with self.subTest(left_out=left_out):
                argv = [w for k, v in given.items() if k != left_out for w in (k, v)]
                r = _kit.run_cli(argv, main=mh.main)
                self.assertEqual(r.returncode, 2)
                self.assertIn(f"the following arguments are required: {left_out}", r.stderr)

    def test_a_base_that_names_no_commit_is_no_result(self):
        r = _kit.run_cli(["--repo", self.wt, "--base", "no-such-ref", "--head", self.head, "--stack", "python"],
                         main=mh.main)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        self.assertIn("mech-head: no result: mech-review all exited 2", r.stderr)


class OpenMistakeAtThePush(Repo):
    """#220: with `--pre-push` (the to-be-pushed head) or `--pushed`, mech-head refuses while the worktree holds a
    `Mistake:` entry new on the branch that no mistake-to-check result cites; the review request's call never does.
    Run as main(argv), which R3 sees; through the entry command, as an orchestrator runs it, where its step is read."""

    def setUp(self):
        super().setUp()
        self.line = f"Mistake: {self.head[:8]}: verified the wrong commit, the relay's rule"
        self.assertEqual(self.ekit("rule-line", "--repo", self.wt, self.line).returncode, 0)
        self.head = self.commit_log()

    def ekit(self, *argv):
        return _kit.run_cli(argv, main=ekit.main)

    def commit_log(self):
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "mistakes: an entry")
        return git(self.wt, "rev-parse", "HEAD")

    def mech_head(self, *extra, entry=False):
        argv = ["--repo", self.wt, "--base", self.base, "--head", self.head, *extra]
        return self.ekit("mech-head", *argv) if entry else _kit.run_cli(argv, main=mh.main)

    def test_the_to_be_pushed_head_is_refused_naming_the_mistake_and_what_to_run(self):
        ran = AssertionError("the checks ran for a refused head")
        with mock.patch("scripts.mech_review.cli.main", side_effect=ran):
            r = self.mech_head("--pre-push", entry=True)
            own = self.mech_head("--pre-push")
        self.assertEqual((own.returncode, own.stdout), (3, ""), own.stderr)
        self.assertIn(f"refused: Open mistake: {self.line.removeprefix('Mistake: ')}\n", own.stderr)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn(f"refused: Open mistake: {self.line.removeprefix('Mistake: ')}", r.stderr)
        self.assertEqual(r.stderr.count("[ekit] Next: "), 1, r.stderr)
        step = r.stderr.split("[ekit] Next: ", 1)[1]
        for words in ("mistake-to-check", f"rule-line --repo {self.wt} --round <sha> '<result>'", "commit",
                      "run this again"):
            with self.subTest(words=words):
                self.assertIn(words, step)

    def test_a_pushed_head_is_refused_too(self):
        git(self.wt, "push", "-q", "-u", "origin", "claude/x")
        r = self.mech_head("--pushed")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("refused: Open mistake: ", r.stderr)

    def test_the_review_requests_call_is_never_refused_for_it(self):
        r = self.mech_head()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["head"], self.head)
        self.assertNotIn("Open mistake", r.stderr)

    def test_a_result_the_pushed_head_does_not_hold_leaves_the_mistake_open(self):
        """never committed, committed and then edited, or git-ignored: the push would leave it behind"""
        fix = git(self.wt, "rev-parse", "HEAD~1")
        line = "No check: verified the wrong commit: a class: an instance"
        self.assertEqual(self.ekit("rule-line", "--repo", self.wt, "--round", fix, line).returncode, 0)
        r = self.mech_head("--pre-push", entry=True)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("refused: Open mistake: ", r.stderr)
        self.assertIn("a result not committed does not count", r.stderr.split("[ekit] Next: ", 1)[1])
        self.assertNotIn("Open mistake", self.ekit("report", "--repo", self.wt).stdout)  # the report reads both
        with open(self.exclude(), "a") as f:
            f.write(".ekit/\n")
        self.assertEqual(self.mech_head("--pre-push").returncode, 3)
        git(self.wt, "add", "-f", ".ekit")
        self.head = self.commit_log()
        self.assertEqual(self.mech_head("--pre-push").returncode, 0)
        [name] = [n for n in os.listdir(os.path.join(self.wt, ekit.LOG)) if "-no-check-" in n]
        with open(os.path.join(self.wt, ekit.LOG, name), "a", encoding="utf-8") as f:
            f.write('resolved_by = "Rule added: x (y), from #1"\n')
        self.assertEqual(self.mech_head("--pre-push").returncode, 0)  # HEAD's version of it still closes the mistake

    def test_a_mistake_the_head_holds_is_open_whatever_the_worktree_did_to_it(self):
        [name] = os.listdir(os.path.join(self.wt, ekit.LOG))
        path = os.path.join(self.wt, ekit.LOG, name)
        os.remove(path)
        r = self.mech_head("--pre-push")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stderr.count("refused: Open mistake: "), 1, r.stderr)
        write(path, f'result = "Not a mistake: {self.head[:8]}: on second thought"\n')
        self.assertEqual(self.mech_head("--pre-push").returncode, 3)

    def test_the_head_is_read_as_utf8_whatever_the_locale_and_the_file_names(self):
        """a Windows code page cannot decode every UTF-8 text: the committed result must count all the same"""
        r = self.ekit("rule-line", "--repo", self.wt, "--round", git(self.wt, "rev-parse", "HEAD~1"),
                      "No check: \u201csmart\u201d quotes: a class: an instance")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.head = self.commit_log()
        self.assertEqual(self.mech_head("--pre-push").returncode, 0)
        # the name goes into the index, not the worktree: APFS (macOS) refuses non-UTF-8 file names, and so the engine's
        # checkout of this head
        blob = subprocess.run(["git", "-C", self.wt, "hash-object", "-w", "--stdin"], check=True, capture_output=True,
                              input=b'result = "No check: \xe9: an instance"\n').stdout.strip()
        git(self.wt, "update-index", "--add", "--cacheinfo", b"100644," + blob + b"," + ekit.LOG.encode() + b"/caf\xe9.toml")
        git(self.wt, "commit", "-q", "-m", "an entry of another encoding")
        real = subprocess.run

        def on_cp1252(*args, text=False, **kw):
            return real(*args, **kw, **({"encoding": "cp1252"} if text else {}))

        top = ekit.checkout_of(ekit.script("task-verify"), self.wt)
        for run in (on_cp1252, real):
            with self.subTest(run=run), mock.patch("subprocess.run", run):
                self.assertEqual(ekit.open_mistakes(ekit.script("task-verify"), top, ekit.entries(top),
                                                    ekit.entries(top, at_head=True)), [])

    def test_a_mistake_entry_edited_by_hand_still_stops_the_push(self):
        """malformed rounds, or a symlink to the entry: skipping it would let the push through"""
        [name] = os.listdir(os.path.join(self.wt, ekit.LOG))
        path = os.path.join(self.wt, ekit.LOG, name)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        write(path, f'result = "{self.line}"\nrounds = [1]\n')
        self.head = self.commit_log()
        self.assertEqual(self.mech_head("--pre-push").returncode, 3)
        write(os.path.join(self.wt, "kept.toml"), text)
        os.remove(path)
        os.symlink(os.path.join(self.wt, "kept.toml"), path)
        self.head = self.commit_log()
        self.assertEqual(self.mech_head("--pre-push").returncode, 3)

    def exclude(self):
        return git(self.wt, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")

    def test_before_and_after_the_push_are_two_calls(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            mh.parse(["--repo", ".", "--base", "a", "--head", "b", "--pre-push", "--pushed"])
        self.assertEqual(e.exception.code, 2)
        shown = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(shown):
            mh.parse(["-h"])
        text = " ".join(shown.getvalue().split())
        self.assertIn(" after the push: the remote tip must be the head itself", text)
        self.assertIn(" before a push: refused while a mistake is open", text)

    def test_a_result_citing_the_mistake_lets_the_push_through(self):
        cited = self.head
        r = self.ekit("rule-line", "--repo", self.wt, "--round", git(self.wt, "rev-parse", "HEAD~1"),
                      "No check: verified the wrong commit: a class: an instance")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.head = self.commit_log()
        self.assertNotEqual(cited, self.head)
        r = self.mech_head("--pre-push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["head"], self.head)


if __name__ == "__main__":
    unittest.main()
