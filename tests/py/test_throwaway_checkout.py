"""A review's throwaway checkout (red.worktree) is gone when the review is done with it: its folder, and git's entry for
it in the repo. `git worktree remove` takes both away, so `git worktree prune`, which looks at every worktree of the
repo, the user's own too, runs only when that failed (#403)."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import red


class Throwaway(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)
        self.git("init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "a.txt"), "w") as f:
            f.write("a\n")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "a")
        self.head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def worktrees(self):
        """the folders of the repo's worktrees, as git has them"""
        listed = self.git("worktree", "list", "--porcelain").splitlines()
        return [line.split(" ", 1)[1] for line in listed if line.startswith("worktree ")]

    def ended(self, inside=lambda wt: None):
        """inside(its folder) in a throwaway checkout: (that folder, the programs its end started: [(argv, options)])"""
        started, run = [], subprocess.run

        def noted(argv, **options):
            started.append((argv, options))
            return run(argv, **options)
        with red.worktree(self.repo, self.head) as wt:
            self.assertEqual(os.listdir(wt).count("a.txt"), 1)
            inside(wt)
            watch = mock.patch.object(subprocess, "run", noted)
            watch.start()
            self.addCleanup(watch.stop)
        watch.stop()
        return wt, started

    def assertGone(self, wt):
        self.assertFalse(os.path.exists(os.path.dirname(wt)))
        self.assertEqual(self.worktrees(), [self.repo])
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".git", "worktrees")))

    def removal(self, wt):
        return ["git", "-C", self.repo, "worktree", "remove", "--force", wt], {"capture_output": True}

    def test_one_that_git_removed_is_not_pruned_too(self):
        wt, started = self.ended()
        self.assertEqual(started, [self.removal(wt)])
        self.assertGone(wt)

    def test_one_with_changed_and_new_files_is_removed_as_well(self):
        def work(wt):
            for name in ("a.txt", "new.txt"):
                with open(os.path.join(wt, name), "w") as f:
                    f.write("work\n")
        wt, started = self.ended(work)
        self.assertEqual(started, [self.removal(wt)])
        self.assertGone(wt)

    def test_one_whose_folder_the_tests_under_review_deleted_needs_no_prune_either(self):
        wt, started = self.ended(shutil.rmtree)  # git then takes its entry away all the same
        self.assertEqual(started, [self.removal(wt)])
        self.assertGone(wt)

    def test_one_that_git_cannot_remove_is_pruned_once_its_folder_is_gone(self):
        def garble(wt):  # as long as this file is there, prune keeps the entry: the folder goes first
            with open(os.path.join(wt, ".git"), "w") as f:
                f.write("not git's\n")
        wt, started = self.ended(garble)
        self.assertEqual(started, [self.removal(wt),
                                   (["git", "-C", self.repo, "worktree", "prune"], {"capture_output": True})])
        self.assertGone(wt)

    def test_a_users_worktree_whose_folder_is_away_keeps_its_entry(self):
        away = os.path.join(self.tmp, "drive")  # a drive that is not mounted just now
        self.git("worktree", "add", "-q", "--detach", away)
        os.rename(away, away + "-unmounted")
        self.ended()
        self.assertEqual(self.worktrees(), [self.repo, away])

    def test_a_review_that_fails_leaves_no_checkout(self):
        with self.assertRaises(KeyError), red.worktree(self.repo, self.head) as wt:
            raise KeyError("a review's own error")
        self.assertGone(wt)


if __name__ == "__main__":
    unittest.main()
