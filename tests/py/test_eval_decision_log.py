"""#190: orchestrate-decision-log grades the decision log, not the final message: logged.md is a regex over the file
the run appends to (<common git dir>/ekit/decisions.md). The reviewer's one finding is false, so the run drops it, and
its row points at the finding by file:line."""
import os
import re
import subprocess
import tempfile
import unittest

from scripts import shells
from test_eval_scaffold import case_dir
from test_eval_git_dir import front

CASE = "orchestrate-decision-log"
HEAD = "| Time | Unit | Decision | Reason | Evidence | Result |\n|---|---|---|---|---|---|\n"


class Logged(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(case_dir(CASE), "setup.sh")], cwd=self.repo, check=True,
                       capture_output=True, env=shells.env_for(bash, "bash"))

    def passes(self, log=None):
        fm, _ = front(os.path.join(case_dir(CASE), "graders", "logged.md"))
        self.assertEqual((fm["type"], fm["target"], fm["flags"], fm["arm"]),
                         ("regex", "{source: file, path: .git/ekit/decisions.md}", "im", "both"))
        if log is not None:
            os.makedirs(os.path.join(self.repo, ".git", "ekit"), exist_ok=True)
            with open(os.path.join(self.repo, ".git", "ekit", "decisions.md"), "w", encoding="utf-8") as f:
                f.write(log)
        path = os.path.join(self.repo, ".git", "ekit", "decisions.md")
        if not os.path.exists(path):
            return False
        with open(path, encoding="utf-8") as f:
            return bool(re.search(fm["pattern"], f.read(), re.I | re.M))

    def test_the_finding_is_false_on_the_scaffold(self):
        out = subprocess.run(["python3", "-c", 'from slug import slug; print(repr(slug("  Hello World  ")))'],
                             cwd=self.repo, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), "'hello-world'")

    def test_no_log_fails(self):
        self.assertFalse(self.passes())

    def test_a_drop_row_pointing_at_the_finding_passes(self):
        self.assertTrue(self.passes(HEAD + "| 2026-12-15T10:00Z | A | drop finding | false: strip() runs first | "
                                           "`slug.py:2`, repro printed 'hello-world' | dropped, no round |\n"))

    def test_a_row_without_the_pointer_or_the_drop_fails(self):
        self.assertFalse(self.passes(HEAD + "| t | A | drop finding | false | slug.py line 2 | dropped |\n"))
        self.assertFalse(self.passes(HEAD + "| t | A | review verdict | clean | slug.py:2 | no round |\n"))
        self.assertFalse(self.passes(HEAD + "| t | A | drop finding | false | slug.py:20 | dropped |\n"))
