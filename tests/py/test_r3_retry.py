"""#131: a survivor's retry. mutmut credits only the tests it traced, so a mutant it reports surviving on a changed line
is tried again: first by the targeted tests (the test files of the mutated module, then the test files the PR changed),
which kill most such mutants in seconds, and only then by the whole suite, a baseline-sized run. The whole-suite
retries a shard runs are bounded by its budget, so a shard always reports its caught mutants and names each survivor it
could not confirm as an unconfirmed survivor, never as tested; and which survivors get a whole-suite retry does not
depend on the order mutmut lists them in.

The engine's command line in this process (`_kit.run_cli`), mutmut test_r3_unconfirmed's timed fake. The repo is
DiffOfSub's (its diff changes `sub` in calc.py: SUB1 `c = a - b -> c = a + b` on line 6, SUB2 `return c -> return
None` on line 7) with test files at the base: tests/test_calc.py imports calc, tests/test_other.py does not."""
import os
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants
from test_mutmut_run import HEAD, SUB1, SUB2, git
from test_r3_unconfirmed import Cli, mutation

CALC_TESTS = "tests/test_calc.py"  # the mutated module's test file: it imports calc
M1, M2 = "c = a - b -> c = a + b", "return c -> return None"


class Retry(Cli):
    def setUp(self):
        super().setUp()
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")  # back to the base: the test files go in before the diff
        self.write("tests/test_calc.py", "from calc import sub\n\n\ndef test_sub():\n    assert sub(3, 1) == 2\n")
        self.write("tests/test_other.py", "def test_other():\n    assert True\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "tests")
        self.write("calc.py", HEAD)
        git(self.repo, "commit", "-q", "-am", "head")

    def write(self, path, text):
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)


class TestTargetedRetry(Retry):
    def test_a_survivor_the_modules_tests_kill_is_caught_without_a_whole_suite_run(self):
        fake = self.fake({SUB1: "survived", SUB2: "killed"}, targeted_fails_on=[(CALC_TESTS, "c = a + b")],
                         suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.suite_runs), (0, []))
        self.assertEqual([(files, source) for files, _, source in fake.targeted_runs],
                         [([CALC_TESTS], HEAD), ([CALC_TESTS], HEAD.replace("c = a - b", "c = a + b"))])
        r3 = env["checks"]["R3"]
        self.assertEqual((r3["status"], r3["tested"], r3["total"], env["entries"]), ("pass", 2, 2, []))
        self.assertIn("1 more caught by the targeted tests", r3["note"])

    def test_a_test_file_the_pr_changes_is_targeted_too(self):
        self.write("tests/test_other.py", "def test_other():\n    assert 1 + 1 == 2\n")  # names no calc
        git(self.repo, "commit", "-q", "--amend", "-am", "head")
        fake = self.fake({SUB1: "survived", SUB2: "killed"}, targeted_fails_on=[("tests/test_other.py", "c = a + b")])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.suite_runs, env["entries"]), (0, [], []))
        self.assertEqual([files for files, _, _ in fake.targeted_runs], [[CALC_TESTS, "tests/test_other.py"]] * 2)

    def test_a_test_file_named_for_the_module_is_targeted_without_importing_it(self):
        # it starts the program, say: no import names calc, its name does; test_calculator.py names another module
        # at the base, so not targeted as changed tests
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        self.write("tests/test_calc_cli.py", "import subprocess\n\n\ndef test_cli():\n    assert subprocess\n")
        self.write("tests/test_calculator.py", "import calculator\nfrom pkg import calc_util\n# import calc\n")
        self.write("tests/helper_calc.py", "import calc\n")  # pytest collects no such file
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--amend", "-m", "tests")
        self.write("calc.py", HEAD)
        git(self.repo, "commit", "-q", "-am", "head")
        fake = self.fake({SUB1: "survived"}, targeted_fails_on=[("tests/test_calc_cli.py", "c = a + b")])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.suite_runs, env["entries"]), (0, [], []))
        self.assertEqual(fake.targeted_runs[0][0], [CALC_TESTS, "tests/test_calc_cli.py"])

    def test_targeted_tests_that_fail_on_the_unmutated_tree_leave_the_survivor_to_the_whole_suite(self):
        fake = self.fake({SUB1: "survived"}, targeted_clean_rc=1, targeted_fails_on=[(CALC_TESTS, "c = a + b")],
                         suite_fails_on=["c = a + b"])
        with mock.patch.object(_kit, "run_cli", self.keep_stderr(_kit.run_cli)):
            env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.targeted_runs), len(fake.suite_runs), env["entries"]), (0, 1, 2, []))
        self.assertIn("1 more caught only by the whole suite", env["checks"]["R3"]["note"])
        self.assertEqual(self.stderr, "mech-review: R3: targeted tests not used for 1 missed mutant(s): `python3 -B -m "
                                      "pytest -x -q -p no:cacheprovider --ignore=mutants tests/test_calc.py` ends with "
                                      "1 on the unmutated tree\n")

    def keep_stderr(self, run_cli):
        def run(argv):
            r = run_cli(argv)
            self.stderr = r.stderr
            return r
        return run

    def test_no_targeted_retry_starts_when_the_clean_run_leaves_exactly_no_budget(self):
        # 60 s: 40 for mutmut, 20 for the targeted tests' clean run: nothing left for the retry itself
        fake = self.fake({SUB1: "survived"}, list_s=20, run_s=20, targeted_s=20)
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual((rc, len(fake.targeted_runs), fake.applied, fake.suite_runs), (0, 1, [], []))
        self.assertEqual([mutation(e) for e in self.unconfirmed(env)], [("calc.py", 6, M1)])

    def test_a_survivor_the_targeted_tests_pass_goes_to_the_whole_suite(self):
        fake = self.fake({SUB1: "survived"}, suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.targeted_runs), len(fake.suite_runs), env["entries"]), (0, 2, 2, []))
        r3 = env["checks"]["R3"]
        self.assertIn("1 more caught only by the whole suite", r3["note"])
        self.assertNotIn("targeted", r3["note"])


class TestModuleStem(unittest.TestCase):
    def test_a_module_is_imported_by_its_stem_and_a_package_by_its_dir(self):
        self.assertEqual([mutants.module_stem(p) for p in ("calc.py", "pkg/calc.py", "pkg/calc/__init__.py")],
                         ["calc", "calc", "calc"])


class TestBound(Retry):
    """the whole-suite retries a shard starts are bounded by its budget: a passing retry costs about the clean run, so
    only as many start as fit in what is left after it."""

    def test_no_retry_starts_that_the_budget_left_after_the_clean_run_cannot_hold(self):
        # 60 s: 40 for mutmut, 2 for the targeted tests, 15 for the clean suite run: 3 left, a retry takes 15
        fake = self.fake({SUB1: "survived", SUB2: "killed"}, list_s=20, run_s=20, suite_s=15,
                         suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual((rc, len(fake.suite_runs)), (0, 1))
        self.assertEqual(fake.applied, [SUB1])  # its targeted retry only
        r3 = env["checks"]["R3"]
        self.assertEqual((r3["status"], r3["tested"], r3["total"]), ("partial", 1, 2))
        self.assertEqual([mutation(e) for e in self.unconfirmed(env)], [("calc.py", 6, M1)])
        self.assertEqual(fake.clock.now - 1000, 57)  # done with 3 s to spare: no retry ran into the budget

    def test_a_shard_with_several_survivors_reports_its_catches_and_names_the_rest_unconfirmed(self):
        # 60 s: 20 for mutmut, 4 for the targeted tests (they kill none), 15 for the clean suite run: 21 left, room
        # for one retry. Both mutants die in the whole suite; the one past the bound is never started
        fake = self.fake({SUB1: "survived", SUB2: "survived"}, list_s=10, run_s=10, suite_s=15,
                         suite_fails_on=["c = a + b", "return None"])
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual((rc, len(fake.suite_runs)), (0, 2))
        self.assertEqual([source for _, source in fake.suite_runs][1], HEAD.replace("c = a - b", "c = a + b"))
        r3 = env["checks"]["R3"]
        self.assertEqual((r3["status"], r3["tested"], r3["total"]), ("partial", 1, 2))
        self.assertIn("1 more caught only by the whole suite", r3["note"])
        self.assertIn("1 unconfirmed survivor", r3["note"])
        (u,) = self.unconfirmed(env)
        self.assertEqual((u["severity"], mutation(u)), ("confirm", ("calc.py", 7, M2)))
        self.assertTrue(u["hint"].startswith("no test mutmut ran kills this mutant, nor do its targeted tests, and the "
                                             "budget ended before the whole suite could try it: treat it as MISSED."),
                        u["hint"])
        self.assertEqual([e for e in env["entries"] if e["severity"] == "fail"], [])
        self.assertEqual(fake.clock.now - 1000, 53)  # 20 + 3 + 15 + 15: no second retry ran into the budget


class TestOrder(Retry):
    """R3's verdict for a mutant does not depend on the order mutmut lists the survivors in."""

    def verdicts(self, order, **kw):
        fake = self.fake({name: "survived" for name in order}, **kw)
        env, _ = self.mutants_cli(fake, 1)
        r3 = env["checks"]["R3"]
        return (r3["status"], r3["tested"], [(e["severity"], mutation(e)) for e in env["entries"] if e["line"]])

    def test_a_mutant_only_the_whole_suite_kills_is_caught_when_the_bound_allows_its_retry(self):
        # SUB1 dies in its module's tests, SUB2 only in the whole suite; 60 s: 20 for mutmut, 3 targeted, 15 clean,
        # 22 left: one retry fits
        kw = dict(list_s=10, run_s=10, suite_s=15, targeted_fails_on=[(CALC_TESTS, "c = a + b")],
                  suite_fails_on=["c = a + b", "return None"])
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            self.assertEqual(self.verdicts(order, **kw), ("pass", 2, []), order)

    def test_it_is_unconfirmed_when_the_bound_does_not_allow_it(self):
        # 60 s: 30 for mutmut, 3 targeted, 15 clean: 12 left, no retry fits
        kw = dict(list_s=15, run_s=15, suite_s=15, targeted_fails_on=[(CALC_TESTS, "c = a + b")],
                  suite_fails_on=["c = a + b", "return None"])
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            self.assertEqual(self.verdicts(order, **kw), ("partial", 1, [("confirm", ("calc.py", 7, M2))]), order)

    def test_the_one_retry_the_bound_allows_goes_to_the_same_survivor_whatever_the_order(self):
        kw = dict(list_s=10, run_s=10, suite_s=15, suite_fails_on=["c = a + b", "return None"])
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            self.assertEqual(self.verdicts(order, **kw), ("partial", 1, [("confirm", ("calc.py", 7, M2))]), order)


if __name__ == "__main__":
    unittest.main()
