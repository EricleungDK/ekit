"""R0's static half writes the two commits of its throwaway repo with one git (#385): r0._commits. R2 reads in them what
it read in the commits of `git add` and `git commit`, whatever a fixture holds and is called."""
import glob
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import gitio, r0
from scripts.mech_review.stack import PythonAdapter

SEED = "def test_a():\n    assert 1 == 1\n"


class Commits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = os.path.join(self.tmp, "repo")
        os.mkdir(self.repo)

    def file(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def made(self, *trees):
        r0._git(self.repo, "init", "-q", "--template=")
        return r0._commits(self.repo, *trees)

    def files(self, sha):
        names = gitio.git(self.repo, "ls-tree", "-r", "-z", "--name-only", sha).split("\0")[:-1]
        return {n: gitio.git(self.repo, "cat-file", "blob", f"{sha}:{n}") for n in names}

    def test_the_repo_takes_two_git_processes(self):
        """git's own count: every process writes a file of its own, one that git starts itself too"""
        events = os.path.join(self.tmp, "events")
        os.mkdir(events)
        started = []

        def r2(rv, protected):
            """in R2's place: what ran before it"""
            for path in glob.glob(os.path.join(events, "*")):
                with open(path, encoding="utf-8") as f:
                    started.extend(e["argv"] for e in map(json.loads, f) if e["event"] == "start")
            return []
        with mock.patch.object(r0, "r2", r2), mock.patch.dict(os.environ, GIT_TRACE2_EVENT=events):
            r0._r2_on(PythonAdapter(), ["tests/**"], ".py", SEED, {"delete": "", "skip": SEED + "\n"})
        self.assertEqual(len(started), 2, started)

    def test_each_commit_holds_its_tree_on_top_of_the_one_before(self):
        trees = [{"a.py": SEED, "dir/b.py": SEED}, {"a.py": "", "dir/b.py": "x\r\n\r\ny"}, {"a.py": "é\0\u2028", "c": "no end"}]
        shas = self.made(*trees)
        self.assertEqual([self.files(sha) for sha in shas[:2]], trees[:2])
        self.assertEqual(self.files(shas[2]), {**trees[1], **trees[2]})
        self.assertEqual(gitio.git(self.repo, "rev-list", "--parents", shas[2]).splitlines(),
                         [f"{shas[2]} {shas[1]}", f"{shas[1]} {shas[0]}", shas[0]])
        self.assertEqual(os.listdir(self.repo), [".git"])

    def test_two_trees_alike_are_two_commits(self):
        mb, head = self.made({"a.py": SEED}, {"a.py": SEED})
        self.assertNotEqual(mb, head)
        self.assertEqual(gitio.changes(self.repo, mb, head), [])

    def test_a_path_is_no_command(self):
        """a fixture's extension is all of its name past the first dot, a line break and git's own quote too"""
        names = ["a.py\nD a.py", 'q.".py', "b.\\n.py", "é.ü", " s .p y ", "x.\x01\x7f"]
        sha, = self.made(dict.fromkeys(names, SEED))
        self.assertEqual(self.files(sha), dict.fromkeys(names, SEED))

    def test_a_text_that_is_no_unicode_fails_as_a_write_does(self):
        with self.assertRaises(UnicodeEncodeError):
            self.made({"a.py": "\udcff"})

    def test_git_reads_no_config_of_the_user_and_names_its_error(self):
        mine = self.file("gitconfig", "[user]\n\tname = me\n")
        with mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=mine):
            self.assertEqual(subprocess.run(["git", "config", "user.name"], capture_output=True, text=True,
                                            cwd=self.tmp).stdout, "me\n")
            r0._git(self.repo, "init", "-q", "--template=")
            with self.assertRaisesRegex(gitio.Die, "^git config failed$"):
                r0._git(self.repo, "config", "user.name")
            with self.assertRaisesRegex(gitio.Die, "^fatal: Needed a single revision$"):
                r0._git(self.repo, "rev-parse", "--verify", "nope")

    def test_a_file_the_user_has_git_ignore_is_proved_too(self):
        """`git add` left it out: git reads this ignore file with no config too"""
        self.file("git/ignore", ".ekit/\n")
        with mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.tmp):
            got = r0._r2_on(PythonAdapter(), ["tests/**", r0.FIXTURE_DIR + "/**"], ".py", SEED, {"delete": "x = 1\n"})
        self.assertEqual([e["problem"] for e in got["delete"]], ["test fn `test_a` removed"])


if __name__ == "__main__":
    unittest.main()
