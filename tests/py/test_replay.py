"""tests/replay.py on a small repo: two merged PRs, and an engine that prints what a test puts in it."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

import _kit

sys.path.insert(0, os.path.join(_kit.ROOT, "tests"))
import replay

ENGINE = """import json, subprocess, sys
repo, head = (sys.argv[sys.argv.index(o) + 1] for o in ("--repo", "--head"))
pr = subprocess.check_output(["git", "-C", repo, "log", "-1", "--format=%s", head], text=True).strip()
print(json.dumps({"summary": pr, "entries": NOTE}))
"""


@unittest.skipIf(sys.platform == "win32", "POSIX: the stand-in test runner is a sh script")
class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.git("init", "-q", "-b", "main")
        self.engine("[]")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                              capture_output=True, text=True).stdout

    def engine(self, note):
        os.makedirs(os.path.join(self.repo, "scripts"), exist_ok=True)
        with open(os.path.join(self.repo, "scripts", "mech-review.py"), "w", encoding="utf-8") as f:
            f.write(ENGINE.replace("NOTE", note))

    def merge(self, *prs):
        for pr in prs:
            self.git("checkout", "-q", "-b", pr)
            self.git("commit", "-q", "--allow-empty", "-m", pr)
            self.git("checkout", "-q", "main")
            self.git("merge", "-q", "--no-ff", "-m", f"Merge {pr}", pr)

    def replay(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay.main(["--base", "main", *argv], self.repo)
        *lines, limits = [" ".join(line.split()) for line in out.getvalue().splitlines()]
        self.assertEqual(limits, "Not run, so not compared: other stacks, adapter files, R3, merge, comment, doctor, "
                                 "sweep, hooks.")
        return rc, lines

    def short(self, ref):
        return self.git("rev-parse", ref).strip()[:7]

    def test_an_engine_that_says_the_same_passes_and_leaves_no_worktree(self):
        self.merge("one", "two")
        rc, out = self.replay()
        self.assertEqual(out, [f"same {self.short('main')} Merge two", f"same {self.short('main^1')} Merge one",
                               "2 merged PRs compared, 0 different, 0 not compared"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

    def test_an_engine_that_says_something_else_on_one_pr_fails_naming_it(self):
        self.merge("one", "two")
        self.engine('["new"] if pr == "one" else []')
        rc, out = self.replay()
        self.assertEqual(out, [f"same {self.short('main')} Merge two", f"DIFFERENT {self.short('main^1')} Merge one",
                               '- "entries": [],', '+ "entries": [', '+ "new"', "+ ],",
                               "2 merged PRs compared, 1 different, 0 not compared"])
        self.assertEqual(rc, 1)

    def test_an_engine_that_crashes_is_different(self):
        self.merge("one")
        self.engine("[][0]")
        rc, out = self.replay()
        self.assertIn("+exit 1", out)
        self.assertEqual(rc, 1)

    def test_a_pr_the_old_engine_cannot_review_is_not_a_pass(self):
        self.engine('sys.exit("no such commit") if pr == "one" else []')  # on main too: both fail alike
        self.git("commit", "-q", "-a", "-m", "an engine that stops")
        self.merge("one", "two")
        rc, out = self.replay()
        self.assertEqual(out, [f"same {self.short('main')} Merge two",
                               f"NOT COMPARED {self.short('main^1')} Merge one: main's engine: no such commit",
                               "1 merged PRs compared, 0 different, 1 not compared"])
        self.assertEqual(rc, 2)

    def test_a_difference_in_a_line_that_looks_like_a_diffs_header_counts(self):
        self.engine('sys.stderr.write("-- was")')
        self.git("commit", "-q", "-a", "-m", "an engine with a warning")
        self.merge("one")
        self.engine('sys.stderr.write("++ now")')
        rc, out = self.replay()
        self.assertEqual((rc, out[0]), (1, f"DIFFERENT {self.short('main')} Merge one"))

    def test_a_base_that_is_not_there_is_not_a_difference(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            self.replay("--base", "nope")
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("'nope'", err.getvalue())  # git's own words

    def test_no_merged_pr_is_not_a_pass(self):
        self.assertEqual(self.replay(), (2, ["0 merged PRs compared, 0 different, 0 not compared"]))

    def test_it_compares_the_newest_n(self):
        self.merge("one", "two")
        self.assertEqual(self.replay("--merges", "1")[1][-1], "1 merged PRs compared, 0 different, 0 not compared")


if __name__ == "__main__":
    unittest.main()
