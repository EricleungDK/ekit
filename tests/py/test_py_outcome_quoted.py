"""The python stack reads a run's verdict from pytest's own summary, never from text a failing test's traceback quotes
(review of #139's R1 entry: `test_the_hint_names_why_a_test_does_not_run` failed on the base, and R1 read it `none`
because pytest printed the test's source, which holds the string "no tests ran"). Through cli.main in this process."""
import json
import unittest
from unittest import mock

import _kit
from scripts.mech_review import red
from test_stack_plan import Repo

QUOTING = """F                                                                        [100%]
=================================== FAILURES ===================================
___________________________________ test_a ____________________________________

    def test_a():
        runner = lambda argv, cwd: (5, "no tests ran in 0.01s\\n")
>       assert runner(None, None)[0] == 0
E       AssertionError

tests/test_a.py:3: AssertionError
=========================== short test summary info ============================
FAILED tests/test_a.py::test_a - AssertionError
1 failed in 0.02s
"""


class QuotedNoTestsRan(unittest.TestCase):
    def test_a_failure_that_quotes_no_tests_ran_is_a_fail_on_the_base(self):
        repo = Repo(self)
        base = repo.commit({"pyproject.toml": "[project]\nname = 'x'\n", "src/x.py": "X = 1\n",
                            "tests/test_a.py": "def test_a():\n    pass\n"})
        head = repo.commit({"src/x.py": "X = 2\n", "tests/test_a.py": "def test_a():\n    assert 1 == 1\n"})
        runner = lambda argv, cwd: (1, QUOTING)
        with mock.patch.object(red, "default_runner", lambda: runner):
            r = _kit.run_cli(["red", "--repo", repo.path, "--base", base, "--head", head, "--stack", "python",
                              "--test-paths", "tests/**", "--head-branch", "claude/x"])
        env = json.loads(r.stdout)
        self.assertEqual([e["problem"] for e in env["entries"] if e["check"] == "R1"], [])
        self.assertEqual(env["checks"]["R1"]["status"], "pass", env["checks"]["R1"])

    def test_pytests_own_no_tests_ran_line_is_still_none(self):
        repo = Repo(self)
        base = repo.commit({"pyproject.toml": "[project]\nname = 'x'\n", "src/x.py": "X = 1\n",
                            "tests/test_a.py": "def test_a():\n    pass\n"})
        head = repo.commit({"src/x.py": "X = 2\n", "tests/test_a.py": "def test_a():\n    assert 1 == 1\n"})
        runner = lambda argv, cwd: (1, "\n========================= no tests ran in 0.01s ==========================\n")
        with mock.patch.object(red, "default_runner", lambda: runner):
            r = _kit.run_cli(["red", "--repo", repo.path, "--base", base, "--head", head, "--stack", "python",
                              "--test-paths", "tests/**", "--head-branch", "claude/x"])
        [e] = [e for e in json.loads(r.stdout)["entries"] if e["check"] == "R1"]
        self.assertIn("(none:", e["problem"])


if __name__ == "__main__":
    unittest.main()
