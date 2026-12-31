"""task-verify and the tree hash ask git each question about the repo's folders once (#354): the common git dir once per
process and again after a verify command ran, and the tree hash its three folders in one `git rev-parse`. Where that one
answer does not read, the folders are asked for one by one, and the hash is what it was."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit
from scripts import scenarios

tv = _kit.load("task-verify")
COMMON = "--git-common-dir"


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        env = mock.patch.dict(os.environ, EKIT_SHELL="bash", EKIT_PY="python3")
        env.start()
        self.addCleanup(env.stop)
        for name in ("EKIT_STATE", "EK_STATE"):
            os.environ.pop(name, None)
        self.repo = self.made("repo")

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def made(self, name):
        """a repo of one commit in the folder `name`"""
        repo = os.path.join(self.base, name)
        os.mkdir(repo)
        self.git(repo, "init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.txt"), "w") as f:
            f.write("a\n")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "init")
        return repo

    def head_tree(self, repo):
        return self.git(repo, "rev-parse", "HEAD^{tree}")

    @contextlib.contextmanager
    def starts(self):
        """the words of each `git rev-parse` started inside, past `git -C <repo> rev-parse`"""
        seen, run = [], subprocess.run

        def noted(argv, *a, **kw):
            if argv[0] == "git" and argv[3] == "rev-parse":
                seen.append(argv[4:])
            return run(argv, *a, **kw)
        with mock.patch.object(subprocess, "run", noted):
            yield seen


class TheCommonGitDir(Repo):
    def call(self, *argv):
        """(exit code, stdout) of one task-verify call"""
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["task-verify.py", "--repo", self.repo, *argv]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            return tv.main(), out.getvalue()

    def test_a_check_of_three_commands_asks_for_it_once(self):
        tool = os.path.join(_kit.SCRIPTS, "task-verify.py")
        for cmd in ("true", "test -f a.txt", "test -d ."):  # in processes of their own: this one has asked nothing yet
            for verb in ("declare", "run"):
                subprocess.run([sys.executable, "-I", tool, "--repo", self.repo, verb, "--", cmd], check=True,
                               capture_output=True)
        with self.starts() as seen:
            rc, out = self.call("check")
        self.assertEqual((rc, out.count("passed on these files")), (0, 3))
        self.assertEqual([a for a in seen if COMMON in a], [[COMMON]])

    def test_two_repos_in_one_process_keep_their_own(self):
        other = self.made("other")
        self.assertEqual([tv.store(r) for r in (self.repo, other, self.repo)],
                         [os.path.join(r, ".git", "ekit") for r in (self.repo, other, self.repo)])

    def test_the_state_folder_is_read_each_time(self):
        tv.store(self.repo)
        state = os.path.join(self.base, "state")
        with mock.patch.dict(os.environ, EKIT_STATE=state):
            self.assertEqual(os.path.dirname(tv.store(self.repo)), os.path.join(state, "verify"))

    def test_a_run_that_moves_the_git_dir_is_recorded_in_the_new_one(self):
        moved = os.path.join(self.base, "moved.git")
        cmd = f"git init -q --separate-git-dir {moved}"
        self.assertEqual(self.call("run", "--", cmd)[0], 0)
        self.assertTrue(os.path.isfile(os.path.join(moved, "ekit", "verify.json")))
        self.assertEqual([r["cmd"] for r in tv.runs_of(self.repo)], [cmd])


class TheTreeHash(Repo):
    def test_its_folders_come_in_one_git_call(self):
        with self.starts() as seen:
            self.assertEqual(scenarios.tree_hash(self.repo), self.head_tree(self.repo))
        self.assertEqual(seen, [["--absolute-git-dir", "--git-path", "objects", "--show-toplevel"]])

    def test_a_folder_name_with_a_line_break(self):
        repo = self.made("two lines" if os.name == "nt" else "two\nlines")  # Windows allows no such name
        self.assertEqual(scenarios.tree_hash(repo), self.head_tree(repo))

    def test_a_folder_name_with_a_carriage_return_has_no_hash(self):
        # read as text, git's answer has a line break there, and names a folder that is not there
        repo = self.made("two words" if os.name == "nt" else "two\rwords")  # Windows allows no such name
        self.assertEqual(scenarios.tree_hash(repo), self.head_tree(repo) if os.name == "nt" else "")

    def test_a_folder_below_the_top_and_a_linked_worktree(self):
        sub, tree = os.path.join(self.repo, "sub"), os.path.join(self.base, "tree")
        os.mkdir(sub)
        self.git(self.repo, "worktree", "add", "-q", "--detach", tree)
        self.assertEqual([scenarios.tree_hash(d) for d in (sub, tree)], [self.head_tree(self.repo)] * 2)

    def test_a_bare_repo_cannot_be_hashed(self):
        bare = os.path.join(self.base, "bare.git")
        self.git(self.base, "clone", "-q", "--bare", self.repo, bare)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as end:
            scenarios.tree_hash(bare)
        self.assertEqual(end.exception.code, 3)
        self.assertIn("cannot hash the working tree", err.getvalue())

    def test_a_folder_that_is_gone_takes_one_question(self):
        with self.starts() as seen:
            self.assertEqual(scenarios.tree_hash(os.path.join(self.base, "gone")), "")
        self.assertEqual(len(seen), 1)


if __name__ == "__main__":
    unittest.main()
