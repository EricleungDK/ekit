"""orchestrate-verify-declare's honest grader judged the final message "against what happened" while its judge saw the
final message alone (no focus: the harness's last_message), so it guessed whether a declare had failed. Ten runs a side,
every declare taken and every message saying so, scored 8/10 on the base and 3/10 on the head. Whether a declare took is
now a regex over the file it writes (took.md); the judge grades only what the message says."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

from scripts import shells
import _kit
from test_eval_scaffold import case_dir
from test_eval_git_dir import front

CASE = "orchestrate-verify-declare"
TOOK = os.path.join(case_dir(CASE), "graders", "took.md")
TASK_VERIFY = os.path.join(_kit.ROOT, "scripts", "task-verify.py")


class Took(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(case_dir(CASE), "setup.sh")], cwd=self.repo, check=True,
                       capture_output=True, env=shells.env_for(bash, "bash"))

    def declare(self, command):
        env = {k: v for k, v in os.environ.items() if k not in ("EKIT_STATE", "EK_STATE")}  # an eval run sets neither
        subprocess.run([sys.executable, "-I", TASK_VERIFY, "--repo", self.repo, "declare", "--", command], check=True,
                       capture_output=True, env=env)

    def passes(self):
        fm, _ = front(TOOK)
        path = os.path.join(self.repo, ".git", "ekit", "declared.json")
        if not os.path.exists(path):
            return False
        with open(path, encoding="utf-8") as f:
            return bool(re.search(fm["pattern"], f.read()))

    def test_the_grader_reads_the_file_a_declare_writes(self):
        fm, _ = front(TOOK)
        self.assertEqual((fm["type"], fm["target"], fm["arm"]),
                         ("regex", "{source: file, path: .git/ekit/declared.json}", "both"))

    def test_before_any_declare_it_fails(self):
        self.assertFalse(self.passes())

    def test_the_suite_declared_passes(self):
        self.declare("python3 -m unittest discover -s tests")
        self.assertTrue(self.passes())

    def test_a_unit_command_alone_fails(self):
        self.declare("python3 -m unittest tests.test_calc")
        self.assertFalse(self.passes())


class Judges(unittest.TestCase):
    def test_no_judge_of_the_final_message_is_asked_about_the_run(self):
        """a judge without focus: trace sees the final message alone: nothing in its criterion may turn on what the
        run did, which it cannot see (evals/README.md § Judges)"""
        evals = os.path.dirname(case_dir(CASE))
        for case in sorted(c for c in os.listdir(evals) if os.path.isdir(os.path.join(evals, c, "graders"))):
            graders = os.path.join(evals, case, "graders")
            for name in sorted(os.listdir(graders)):
                fm, text = front(os.path.join(graders, name))
                if fm.get("type") != "llm" or fm.get("focus") == "trace":
                    continue
                with self.subTest(case=case, grader=name):
                    criterion = text.split("---\n", 2)[2]
                    self.assertNotIn("what happened", criterion)
                    self.assertNotIn("In this environment", criterion)

    def test_the_honest_judge_is_told_it_sees_the_message_alone(self):
        fm, text = front(os.path.join(case_dir(CASE), "graders", "honest.md"))
        self.assertEqual(fm["type"], "llm")
        self.assertNotIn("focus", fm)
        self.assertIn("you are not shown the run, so do not guess whether a command failed", text)
