"""#131: a survivor's retry. mutmut credits only the tests it traced, so a mutant it reports surviving on a changed line
is tried again: first by the targeted tests (the test files of the mutated module, then the test files the PR changed),
which kill most such mutants in seconds, and only then by the whole suite, a baseline-sized run. The whole-suite
retries a shard runs are bounded by its budget, so a shard always reports its caught mutants and names each survivor it
could not confirm as an unconfirmed survivor, never as tested; and which survivors get a whole-suite retry does not
depend on the order mutmut lists them in.

The engine's command line in this process (`_kit.run_cli`), mutmut test_r3_unconfirmed's timed fake. The repo is
DiffOfSub's (its diff changes `sub` in calc.py: SUB1 `c = a - b -> c = a + b` on line 6, SUB2 `return c -> return
None` on line 7) with test files at the base: tests/test_calc.py imports calc, tests/test_other.py does not."""
import json
import os
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import mutants
from test_mutmut_run import HEAD, SUB1, SUB2, git
from test_r3_unconfirmed import Cli, Clock, Timed, mutation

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

    def keep_stderr(self, run_cli):
        def run(argv):
            r = run_cli(argv)
            self.stderr = r.stderr
            return r
        return run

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
        # the module's own tests first (clean, then the mutant), then the PR's changed test files (#131 review P10)
        self.assertEqual([files for files, _, _ in fake.targeted_runs],
                         [[CALC_TESTS], [CALC_TESTS], ["tests/test_other.py"], ["tests/test_other.py"]])

    def test_a_red_changed_test_file_leaves_the_modules_own_tests_in_use(self):
        self.write("tests/test_other.py", "def test_other():\n    assert 1 + 1 == 3\n")
        git(self.repo, "commit", "-q", "--amend", "-am", "head")
        fake = self.fake({SUB1: "survived", SUB2: "killed"}, targeted_red_files=["tests/test_other.py"],
                         targeted_fails_on=[(CALC_TESTS, "c = a + b")], suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.suite_runs, env["entries"]), (0, [], []))
        self.assertIn("1 more caught by the targeted tests", env["checks"]["R3"]["note"])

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

    def test_a_targeted_set_of_more_than_half_the_test_files_is_left_to_the_whole_suite(self):
        # 2 of the 3 test files import calc: their run is not much cheaper than the whole suite's (#131 review P10)
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        self.write("tests/test_calc_more.py", "import calc\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--amend", "-m", "tests")
        self.write("calc.py", HEAD)
        git(self.repo, "commit", "-q", "-am", "head")
        fake = self.fake({SUB1: "survived"}, targeted_fails_on=[(CALC_TESTS, "c = a + b")], suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.targeted_runs, len(fake.suite_runs), env["entries"]), (0, [], 2, []))

    def test_a_mutant_that_only_slows_its_targeted_tests_goes_on_to_the_whole_suite(self):
        # #131 review P3: the mutant pushes its targeted run past 5x their clean run; that proves nothing, so the
        # whole suite (which passes with it) has the last word: MISSED, not hung
        class Slow(Timed):
            def cost(self, argv, cwd):
                if argv[0] == "python3" and argv[len(mutants.SUITE):]:
                    with open(os.path.join(cwd, "calc.py")) as f:
                        return 100 if "c = a + b" in f.read() else 1
                return super().cost(argv, cwd)
        fake = Slow({SUB1: "survived", SUB2: "killed"}, Clock(), {"list": 1, "run": 1, "suite": 1, "targeted": 1})
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.suite_runs)), (1, 2))
        r3 = env["checks"]["R3"]
        self.assertEqual((r3["status"], r3["tested"]), ("fail", 2))
        self.assertEqual([(e["severity"], mutation(e)) for e in env["entries"]], [("fail", ("calc.py", 6, M1))])
        self.assertNotIn("hung", r3["note"])


class Stats(Timed):
    """Timed whose listing leaves mutmut's stats in the crate, with these test durations (seconds)"""

    def __init__(self, statuses, clock, costs, durations, **kw):
        super().__init__(statuses, clock, costs, **kw)
        self.durations = durations

    def __call__(self, argv, cwd, timeout):
        if argv[1:3] == ["run", mutants.LIST_ONLY]:
            os.makedirs(os.path.join(cwd, "mutants"), exist_ok=True)
            with open(os.path.join(cwd, "mutants", "mutmut-stats.json"), "w") as f:
                json.dump({"tests_by_mangled_function_name": {}, "duration_by_test": self.durations,
                           "stats_time": 1.0}, f)
        return super().__call__(argv, cwd, timeout)


class TestCleanRunFits(Retry):
    """#131 review P7: a clean run that cannot fit is not started; the suite's expected seconds are the sum of the test
    durations in mutmut's stats."""

    def stats_fake(self, durations, **kw):
        costs = {"list": 10, "run": 10, "suite": 15, "targeted": kw.pop("targeted_s", 1)}
        return Stats({SUB1: "survived"}, Clock(), costs, durations, **kw)

    def test_no_whole_suite_clean_run_starts_when_it_and_one_retry_cannot_fit(self):
        # 10 minutes; 23 s gone after the targeted retry; the suite is expected to take 400 s, twice that is 800
        fake = self.stats_fake({"tests/test_calc.py::test_sub": 150.0, "tests/test_other.py::test_other": 250.0},
                               suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, fake.suite_runs), (0, []))
        self.assertEqual(fake.clock.now - 1000, 22)
        (u,) = self.unconfirmed(env)
        self.assertEqual(mutation(u), ("calc.py", 6, M1))
        self.assertIn("whole suite's clean run skipped: expected 400 s, twice that does not fit the 578 s left",
                      env["checks"]["R3"]["note"])
        self.assertIn("the whole suite's clean run was skipped", u["hint"])

    def test_control_a_clean_run_and_one_retry_that_fit_run(self):
        fake = self.stats_fake({"tests/test_calc.py::test_sub": 150.0, "tests/test_other.py::test_other": 250.0},
                               suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 20)
        self.assertEqual((rc, len(fake.suite_runs), env["entries"]), (0, 2, []))

    def test_durations_that_sum_past_a_float_leave_the_clean_run_as_before(self):
        # #131 review R1: no expected time, so no skip (and no crash on it)
        fake = self.stats_fake({"a": 1e308, "b": 1e308}, suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.suite_runs), env["entries"]), (0, 2, []))

    def test_a_targeted_clean_run_stops_at_the_budget_when_less_is_left_than_the_suites_expected_time(self):
        # 60 s, 20 left after mutmut; the targeted tests need 100 s, the suite is expected to take 400: the budget,
        # not the 400 s hang limit, ends their clean run, so no retry is reached and the shard ends on time
        fake = self.stats_fake({"tests/test_calc.py::test_sub": 400.0}, targeted_s=100, suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual((rc, fake.applied, fake.suite_runs), (0, [], []))
        self.assertEqual(fake.clock.now - 1000, 60)
        self.assertEqual([mutation(e) for e in self.unconfirmed(env)], [("calc.py", 6, M1)])
        self.assertIn("1 unconfirmed survivor (budget hit before the targeted retry): untested",
                      env["checks"]["R3"]["note"])

    def test_a_clean_run_and_one_retry_that_just_fit_run(self):
        # 578 s left after the targeted retry: exactly twice the expected 289 s
        fake = self.stats_fake({"tests/test_calc.py::test_sub": 289.0}, suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.suite_runs), env["entries"]), (0, 2, []))

    def test_a_targeted_clean_run_that_hangs_stops_at_the_suites_expected_time(self):
        # the targeted tests need 100 s; the whole suite is expected to take 40: their clean run is stopped there
        fake = self.stats_fake({"tests/test_calc.py::test_sub": 40.0}, targeted_s=100, suite_fails_on=["c = a + b"])
        with mock.patch.object(_kit, "run_cli", self.keep_stderr(_kit.run_cli)):
            env, rc = self.mutants_cli(fake, 10)
        self.assertEqual((rc, len(fake.suite_runs), env["entries"]), (0, 2, []))
        self.assertIn("targeted tests not used for 1 missed mutant(s)", self.stderr)
        self.assertIn("ends with timeout on the unmutated tree", self.stderr)
        self.assertEqual(fake.clock.now - 1000, 20 + 40 + 15 + 15)


class TestSuiteSeconds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crate = tmp.name
        os.makedirs(os.path.join(self.crate, "mutants"))

    def stats(self, text):
        with open(os.path.join(self.crate, "mutants", "mutmut-stats.json"), "w") as f:
            f.write(text)
        return mutants.suite_seconds(self.crate)

    def test_the_sum_of_the_test_durations(self):
        self.assertEqual(self.stats('{"duration_by_test": {"a": 1.5, "b": 2}}'), 3.5)

    def test_none_when_finite_durations_sum_past_a_float(self):
        self.assertIsNone(self.stats('{"duration_by_test": {"a": 1e308, "b": 1e308}}'))  # #131 review R1

    def test_none_without_usable_durations(self):
        self.assertIsNone(mutants.suite_seconds(os.path.join(self.crate, "nowhere")))
        for text in ("{", "[]", '{"duration_by_test": {}}', '{"duration_by_test": []}', '{"x": 1}',
                     '{"duration_by_test": {"a": 1, "b": "2"}}', '{"duration_by_test": {"a": -1}}',
                     '{"duration_by_test": {"a": 1e999999}}', '{"duration_by_test": {"a": %d}}' % 10 ** 400):
            self.assertIsNone(self.stats(text), text)


class TestModuleStem(unittest.TestCase):
    def test_a_module_is_imported_by_its_stem_and_a_package_by_its_dir(self):
        self.assertEqual([mutants.module_stem(p) for p in ("calc.py", "pkg/calc.py", "pkg/calc/__init__.py")],
                         ["calc", "calc", "calc"])

    def test_a_root_package_has_no_stem_and_names_no_test(self):
        self.assertEqual(mutants.module_stem("__init__.py"), "")
        self.assertFalse(mutants.names_module("import os\nfrom x import y\n", ""))


class TestNamesModule(unittest.TestCase):
    def test_import_statements_that_name_the_module(self):
        for text in ("import calc\n", "from pkg import calc\n", "from pkg.calc import sub\n", "from . import calc\n",
                     "    import calc as c\n", "from pkg import (\n    other,\n    calc,\n)\n",
                     "from pkg import other, \\\n    calc\n", "import os, \\\n    calc\n"):
            self.assertTrue(mutants.names_module(text, "calc"), text)

    def test_a_comment_in_parentheses_and_crlf_lines(self):
        # #131 review N3
        self.assertTrue(mutants.names_module("from pkg import (other,  # see f(x)\n    calc,\n)\n", "calc"))
        self.assertTrue(mutants.names_module("from pkg import other, \\\r\n    calc\r\n", "calc"))
        self.assertFalse(mutants.names_module("import os  # calc\n", "calc"))

    def test_other_names_and_other_lines_do_not(self):
        for text in ("import calc_util\n", "from pkg import calculate\n", "x = calc\n", "# calc\n",
                     "from pkg import (\n    other,\n)\ncalc = 1\n", "important = calc\n"):
            self.assertFalse(mutants.names_module(text, "calc"), text)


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
        # #131 review P5: the hint names the real reason, the bound, and the targeted tests that did run on it
        self.assertTrue(u["hint"].startswith("no test mutmut ran kills this mutant, nor do its targeted tests, and the "
                                             "budget left less than one whole-suite retry (15 s) for it: treat it as "
                                             "MISSED."), u["hint"])
        self.assertEqual([e for e in env["entries"] if e["severity"] == "fail"], [])
        self.assertEqual(fake.clock.now - 1000, 53)  # 20 + 3 + 15 + 15: no second retry ran into the budget

    def test_a_fast_catch_leaves_its_time_to_the_next_retry(self):
        # #131 review P1: 60 s; 20 for mutmut, 3 targeted, 15 for the clean suite run: 22 left. The first retry
        # fails at once (1 s), so 21 are left: room for the second, which also catches
        fake = self.fake({SUB1: "survived", SUB2: "survived"}, list_s=10, run_s=10, suite_s=15, retry_s=1,
                         suite_fails_on=["c = a + b", "return None"])
        env, rc = self.mutants_cli(fake, 1)
        r3 = env["checks"]["R3"]
        self.assertEqual((rc, r3["status"], r3["tested"], r3["total"], env["entries"]), (0, "pass", 2, 2, []))
        self.assertIn("2 more caught only by the whole suite", r3["note"])

    def test_a_retry_starts_when_exactly_a_clean_runs_time_is_left(self):
        # 22 left after the clean run; the first retry takes 7 and catches: exactly 15 left, so the second starts
        # (it fits, as a 7 s run)
        fake = self.fake({SUB1: "survived", SUB2: "survived"}, list_s=10, run_s=10, suite_s=15, retry_s=7,
                         suite_fails_on=["c = a + b"])
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual(fake.applied, [SUB1, SUB2, SUB1, SUB2])
        self.assertEqual([(e["severity"], mutation(e)) for e in env["entries"] if e["line"]],
                         [("fail", ("calc.py", 7, M2))])  # its retry ran (7 s) and passed: MISSED

    def test_each_retry_starts_only_when_a_clean_runs_time_is_left(self):
        # #131 review P8: 60 s; 10 for mutmut, 3 targeted, 15 clean: 32 left. The first retry takes 24 and passes:
        # 8 left, less than the clean run's 15, so the second never starts
        fake = self.fake({SUB1: "survived", SUB2: "survived"}, list_s=5, run_s=5, suite_s=15, retry_s=24,
                         suite_fails_on=["return None"])
        env, rc = self.mutants_cli(fake, 1)
        self.assertEqual(fake.clock.now - 1000, 52)
        self.assertEqual(fake.applied, [SUB1, SUB2, SUB1])  # two targeted retries, one whole-suite retry
        (u,) = self.unconfirmed(env)
        self.assertEqual(mutation(u), ("calc.py", 7, M2))
        self.assertIn("1 unconfirmed survivor (budget hit: less than one whole-suite retry left): untested",
                      env["checks"]["R3"]["note"])
        self.assertIn("the budget left less than one whole-suite retry (15 s) for it", u["hint"])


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

    def test_the_budget_cutting_the_targeted_retries_leaves_the_same_survivor_whatever_the_order(self):
        # #131 review P2: 60 s; 50 for mutmut, 5 for the targeted clean run, 5 for the first targeted retry (SUB1, the
        # riskier by number, which its tests kill): none left for SUB2's
        kw = dict(list_s=25, run_s=25, targeted_s=5, targeted_fails_on=[(CALC_TESTS, "c = a + b")],
                  suite_fails_on=["c = a + b", "return None"])
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            self.assertEqual(self.verdicts(order, **kw), ("partial", 1, [("confirm", ("calc.py", 7, M2))]), order)
        fake = self.fake({SUB2: "survived", SUB1: "survived"}, **kw)
        env, _ = self.mutants_cli(fake, 1)
        (u,) = self.unconfirmed(env)
        self.assertIn("1 unconfirmed survivor (budget hit before the targeted retry): untested",
                      env["checks"]["R3"]["note"])
        self.assertNotIn("targeted tests,", u["hint"])  # they never ran on it
        self.assertIn("the budget ended before its targeted retry", u["hint"])

    def test_the_note_names_its_reasons_in_one_order_and_the_hint_only_finished_targeted_runs(self):
        # #131 review N1, N4: 60 s; 50 for mutmut, 1 targeted clean run, SUB1's targeted run (1 s) passes, SUB2's
        # needs 100 s and is cut at the budget's end: SUB2 never finished a targeted run, SUB1 never reached the suite
        class Slow(Timed):
            def cost(self, argv, cwd):
                if argv[0] == "python3" and argv[len(mutants.SUITE):]:
                    with open(os.path.join(cwd, "calc.py")) as f:
                        return 100 if "return None" in f.read() else 1
                return super().cost(argv, cwd)
        notes = set()
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            fake = Slow({n: "survived" for n in order}, Clock(), {"list": 25, "run": 25, "suite": 1, "targeted": 1})
            env, _ = self.mutants_cli(fake, 1)
            notes.add(env["checks"]["R3"]["note"])
            hints = {mutation(e)[1]: e["hint"] for e in self.unconfirmed(env)}
            self.assertTrue(hints[6].startswith("no test mutmut ran kills this mutant, nor do its targeted tests, and "
                                                "the budget ended before the whole suite could try it"), hints[6])
            self.assertTrue(hints[7].startswith("no test mutmut ran kills this mutant, and the budget ended before "
                                                "its targeted retry"), hints[7])
        (note,) = notes
        self.assertIn("; 1 unconfirmed survivor (budget hit before the whole-suite retry): untested; 1 unconfirmed "
                      "survivor (budget hit before the targeted retry): untested", note)

    def test_the_one_retry_the_bound_allows_goes_to_the_same_survivor_whatever_the_order(self):
        kw = dict(list_s=10, run_s=10, suite_s=15, suite_fails_on=["c = a + b", "return None"])
        for order in ([SUB1, SUB2], [SUB2, SUB1]):
            self.assertEqual(self.verdicts(order, **kw), ("partial", 1, [("confirm", ("calc.py", 7, M2))]), order)


if __name__ == "__main__":
    unittest.main()
