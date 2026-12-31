"""What a commit holds never changes, so within one run the engine asks git once about a commit git gave it (#370): that
its sha is one (gitio.resolve), what a range changes (gitio.changes), a file (gitio.file_at, gitio.blob). Whatever can
have another answer the next time is asked again, and a new run asks everything itself."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import gitio
from scripts.mech_review.gitio import Change

NOT_THERE = "1" * 40


class Kept(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "a")
        self.other = os.path.join(tmp.name, "b")
        gitio.git(tmp.name, "init", "-q", self.repo)
        self.base = self.commit({"kept.py": "1\n", "gone.py": "2\n"})
        self.head = self.commit({"kept.py": "3\n", "new.py": "4\n"}, self.base)

    def commit(self, files, *parents):
        """a commit whose tree is files ({path: text}); no branch moves"""
        rows = "".join(f"100644 blob {self.blob(text)}\t{path}\n" for path, text in sorted(files.items()))
        tree = gitio.git(self.repo, "mktree", data=rows.encode()).strip()
        return gitio.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-m", "c",
                         *(x for p in parents for x in ("-p", p))).strip()

    def blob(self, text):
        return gitio.git(self.repo, "hash-object", "-w", "--stdin", data=text.encode()).strip()

    def asked(self, call, *args):
        """(what call gives, or the Die it raises as text; how many git processes it started)"""
        with mock.patch.object(gitio.subprocess, "run", side_effect=subprocess.run) as run:
            try:
                got = call(*args)
            except gitio.Die as e:
                got = f"Die: {e}"
        return got, run.call_count

    def test_the_sha_a_ref_gave_is_not_asked_again(self):
        gitio.git(self.repo, "update-ref", "refs/heads/x", self.head)
        self.assertEqual(self.asked(gitio.resolve, self.repo, "x"), (self.head, 1))
        self.assertEqual(self.asked(gitio.resolve, self.repo, self.head), (self.head, 0))

    def test_the_three_commits_of_a_review_are_not_asked_again(self):
        side = self.commit({"side.py": "5\n"}, self.base)
        self.assertEqual(self.asked(gitio.merge_base, self.repo, side, self.head), ((side, self.head, self.base), 1))
        for sha in (side, self.head, self.base):
            self.assertEqual(self.asked(gitio.resolve, self.repo, sha), (sha, 0))

    def test_a_name_that_moves_is_asked_each_time(self):
        for sha in (self.base, self.head):
            gitio.git(self.repo, "update-ref", "refs/heads/x", sha)
            self.assertEqual(self.asked(gitio.resolve, self.repo, "x"), (sha, 1))

    def test_a_name_a_review_was_given_is_asked_again_after_it(self):
        gitio.git(self.repo, "update-ref", "refs/heads/x", self.base)
        gitio.merge_base(self.repo, "x", "x")
        self.assertEqual(gitio.file_at(self.repo, "x", "kept.py"), b"1\n")
        gitio.git(self.repo, "update-ref", "refs/heads/x", self.head)
        self.assertEqual(gitio.resolve(self.repo, "x"), self.head)
        self.assertEqual(gitio.file_at(self.repo, "x", "kept.py"), b"3\n")

    def test_a_ref_that_is_unknown_is_asked_again_once_it_is_there(self):
        self.assertEqual(self.asked(gitio.resolve, self.repo, "later"), ("Die: unknown ref: later", 1))
        gitio.git(self.repo, "update-ref", "refs/heads/later", self.head)
        self.assertEqual(self.asked(gitio.resolve, self.repo, "later"), (self.head, 1))

    def test_a_sha_that_is_no_commit_is_asked_each_time(self):
        gitio.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "-m", "t", "v", self.head)
        tag = gitio.git(self.repo, "rev-parse", "v").strip()
        for _ in range(2):
            self.assertEqual(self.asked(gitio.resolve, self.repo, tag), (self.head, 1))
            self.assertEqual(self.asked(gitio.resolve, self.repo, NOT_THERE), (f"Die: unknown ref: {NOT_THERE}", 1))

    def test_what_a_range_changes_is_asked_once(self):
        gitio.merge_base(self.repo, self.base, self.head)
        want = [Change("D", "gone.py", None), Change("M", "kept.py", "kept.py"), Change("A", None, "new.py")]
        self.assertEqual(self.asked(gitio.changes, self.repo, self.base, self.head), (want, 1))
        self.assertEqual(self.asked(gitio.changes, self.repo, self.base, self.head), (want, 0))
        back = [Change("A", None, "gone.py"), Change("M", "kept.py", "kept.py"), Change("D", "new.py", None)]
        self.assertEqual(self.asked(gitio.changes, self.repo, self.head, self.base), (back, 1))
        self.assertEqual(self.asked(gitio.changes, self.repo, self.base, self.base), ([], 1))

    def test_a_caller_that_edits_the_changes_edits_its_own(self):
        gitio.merge_base(self.repo, self.base, self.head)
        gitio.changes(self.repo, self.base, self.head).clear()
        self.assertEqual(len(gitio.changes(self.repo, self.base, self.head)), 3)

    def test_a_range_with_an_end_git_has_not_given_is_asked_each_time(self):
        for given in (self.base, self.head):
            repo = os.path.join(self.repo, ".git") + "/" * (given == self.base)  # a spelling of its own for each
            gitio.resolve(repo, given)
            for _ in range(2):
                got, starts = self.asked(gitio.changes, repo, self.base, self.head)
                self.assertEqual((len(got), starts), (3, 1))

    def test_a_file_at_a_commit_is_asked_once(self):
        gitio.merge_base(self.repo, self.base, self.head)
        for rev, path, want in ((self.base, "kept.py", b"1\n"), (self.head, "kept.py", b"3\n"),
                                (self.head, "new.py", b"4\n")):
            self.assertEqual(self.asked(gitio.file_at, self.repo, rev, path), (want, 1))
            self.assertEqual(self.asked(gitio.file_at, self.repo, rev, path), (want, 0))
        self.assertIsNone(gitio.file_at(self.repo, self.base, "new.py"))

    def test_a_text_at_a_commit_is_asked_once(self):
        gitio.merge_base(self.repo, self.base, self.head)
        for rev, want in ((self.base, "1\n"), (self.head, "3\n")):
            self.assertEqual(self.asked(gitio.blob, self.repo, rev, "kept.py"), (want, 1))
            self.assertEqual(self.asked(gitio.blob, self.repo, rev, "kept.py"), (want, 0))
        self.assertEqual(gitio.file_at(self.repo, self.base, "kept.py"), b"1\n")  # bytes: not the text kept above

    def test_a_file_git_could_not_read_is_read_once_it_can_be(self):
        gitio.merge_base(self.repo, self.base, self.head)
        oid = self.blob("3\n")
        there = os.path.join(self.repo, ".git", "objects", oid[:2], oid[2:])
        os.rename(there, there + ".away")
        self.assertIsNone(gitio.file_at(self.repo, self.head, "kept.py"))
        with self.assertRaises(gitio.Die):
            gitio.blob(self.repo, self.head, "kept.py")
        os.rename(there + ".away", there)
        self.assertEqual(gitio.file_at(self.repo, self.head, "kept.py"), b"3\n")
        self.assertEqual(gitio.blob(self.repo, self.head, "kept.py"), "3\n")

    def test_a_new_run_asks_everything_itself(self):
        def starts():
            _, made = self.asked(_kit.run_cli, ["r2", "--repo", self.repo, "--base", self.base, "--head", self.head,
                                                "--stack", "python"])
            return made
        first = starts()
        self.assertGreater(first, 0)
        self.assertEqual(starts(), first)

    def test_a_file_at_a_name_is_asked_each_time(self):
        for sha, want in ((self.base, b"1\n"), (self.head, b"3\n")):
            gitio.git(self.repo, "update-ref", "refs/heads/x", sha)
            self.assertEqual(self.asked(gitio.file_at, self.repo, "x", "kept.py"), (want, 1))

    def test_another_repo_is_asked_itself(self):
        gitio.merge_base(self.repo, self.base, self.head)
        gitio.file_at(self.repo, self.head, "new.py")
        gitio.changes(self.repo, self.base, self.head)
        gitio.git(self.repo, "init", "-q", self.other)
        self.assertEqual(self.asked(gitio.resolve, self.other, self.head), (f"Die: unknown ref: {self.head}", 1))
        self.assertIsNone(gitio.file_at(self.other, self.head, "new.py"))
        with self.assertRaises(gitio.Die):
            gitio.changes(self.other, self.base, self.head)


if __name__ == "__main__":
    unittest.main()
