"""gitio.merge_base asks git once for base, head and their merge base, and answers as the three calls it made before did:
the same commits, and the same words when there is no answer."""
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 (puts the repo root on sys.path)
from scripts.mech_review import gitio


class MergeBase(unittest.TestCase):
    def setUp(self):
        self.repo = self.new_repo()
        self.root = self.commit("root")
        self.base = self.commit("on main", self.root)
        self.head = self.commit("on the branch", self.root)
        for name, sha in (("main", self.base), ("feat/a-b.c", self.head)):
            self.git("update-ref", f"refs/heads/{name}", sha)

    def new_repo(self, *args):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        gitio.git(tmp.name, "init", "-q", *args)
        gitio.git(tmp.name, "symbolic-ref", "HEAD", "refs/heads/main")
        return tmp.name

    def git(self, *args):
        return gitio.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", *args).strip()

    def commit(self, message, *parents):
        tree = gitio.git(self.repo, "mktree", data=b"").strip()
        return self.git("commit-tree", tree, "-m", message, *(x for p in parents for x in ("-p", p)))

    def starts(self, base, head):
        """(the answer, how many git processes it took)"""
        with mock.patch.object(gitio.subprocess, "run", side_effect=subprocess.run) as run:
            return gitio.merge_base(self.repo, base, head), run.call_count

    def refused(self, base, head):
        with self.assertRaises(gitio.Die) as e:
            gitio.merge_base(self.repo, base, head)
        return str(e.exception)

    def test_one_git_process_answers_for_branches_shas_and_parents(self):
        for base, head in (("main", "feat/a-b.c"), (self.base, self.head), ("HEAD", "refs/heads/feat/a-b.c"),
                           (self.base[:12], "feat/a-b.c~0"), ("main^0", self.head)):
            with self.subTest(base=base, head=head):
                self.assertEqual(self.starts(base, head), ((self.base, self.head, self.root), 1))

    def test_one_git_process_answers_in_a_sha256_repo(self):
        self.repo = self.new_repo("--object-format=sha256")
        root = self.commit("root")
        base, head = self.commit("a", root), self.commit("b", root)
        self.assertEqual(len(root), 64)
        self.assertEqual(self.starts(base, head), ((base, head, root), 1))

    def test_a_head_on_top_of_the_base_and_a_base_that_is_the_head(self):
        self.assertEqual(gitio.merge_base(self.repo, self.root, "main"), (self.root, self.base, self.root))
        self.assertEqual(gitio.merge_base(self.repo, "main", "main"), (self.base, self.base, self.base))

    def test_an_annotated_tag_is_its_commit(self):
        self.git("tag", "-a", "v1", "-m", "t", self.base)
        self.assertNotEqual(self.git("rev-parse", "v1"), self.base)
        self.assertEqual(self.starts("v1", self.head), ((self.base, self.head, self.root), 1))
        self.assertEqual(self.starts(self.head, "v1"), ((self.head, self.base, self.root), 1))

    def test_of_several_merge_bases_it_is_the_one_git_merge_base_names(self):
        one = self.commit("one", self.base, self.head)
        two = self.commit("two", self.head, self.base)
        self.assertEqual(len(self.git("merge-base", "--all", one, two).split()), 2)
        for base, head in ((one, two), (two, one)):
            self.assertEqual(self.starts(base, head), ((base, head, self.git("merge-base", base, head)), 1))

    def test_an_unknown_ref_is_named_the_base_first(self):
        self.assertEqual(self.refused("nope", "gone"), "unknown ref: nope")
        self.assertEqual(self.refused("main", "gone"), "unknown ref: gone")
        self.assertEqual(self.refused("", "main"), "unknown ref: ")
        self.assertEqual(self.refused("main", "main^{tree}"), "unknown ref: main^{tree}")

    def test_histories_with_nothing_in_common_have_no_merge_base(self):
        self.git("update-ref", "refs/heads/lone", self.commit("lone"))
        self.assertEqual(self.refused("main", "lone"), "no merge base for main and lone")

    def test_a_ref_git_reads_another_way_beside_a_second_one_is_asked_for_alone(self):
        """`main...-dash` would be read as two commits, and `x...y` as a range, whose end takes the second ref in: before
        `@{0}` as a date, before `x-1-g<sha>` (a name `git describe` gives) as the front of that name"""
        self.git("update-ref", "refs/heads/-dash", self.head)
        self.git("update-ref", "--create-reflog", "HEAD", self.head, self.base)
        self.git("update-ref", "--create-reflog", "HEAD", self.base, self.head)
        self.assertEqual(self.refused("main", "-dash"), "unknown ref: -dash")
        self.assertEqual(self.refused("main...feat/a-b.c", "@{0}"), "unknown ref: main...feat/a-b.c")
        self.assertEqual(self.refused("main...feat/a-b.c", f"x-1-g{self.head}"), "unknown ref: main...feat/a-b.c")
        self.assertEqual(self.refused("main..feat/a-b.c", "main"), "unknown ref: main..feat/a-b.c")
        self.assertEqual(gitio.merge_base(self.repo, "@{0}", self.head), (self.base, self.head, self.root))


if __name__ == "__main__":
    unittest.main()
