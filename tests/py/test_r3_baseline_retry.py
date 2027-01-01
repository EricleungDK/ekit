"""#374: a python R3 baseline whose listing fails on its clean run (mutmut's stats run of the whole suite) lists once more
when the tests that failed pass alone, so one flaky test does not leave every shard without the baseline's stats, its
mutated files and its count of mutants. A suite that is red for a real reason gets no second listing, and no end of a
second listing but a good one is read.

The engine's command line in this process, as test_r3_stats's Handoff runs it; mutmut is its fake, here with no stats kept
by a run whose clean run fails, as mutmut 3.8.1 has it (it raises before it saves them)."""
import contextlib
import io
import json
import os
import types
import unittest
from unittest import mock

import _kit
from scripts.mech_review import mutants, red
from test_mutmut_run import SUB1, SUB2, pytest_records
from test_r3_stats import LIST_S, STATS_S, Handoff, StatsMutmut

LISTING, TEST = ["ekit-list-only-*"], "tests/test_calc.py::test_sub"  # FakeMutmut.RECORDED's test
FAILED = (1, StatsMutmut.FAILED + "failed to collect stats. runner returned 1\n", {TEST: True})
OK = ("baseline ok: 2 mutants on changed lines, 2 under max-mutants 40, in 1 shard(s) (estimated 0.0 min: the suite's "
      "test time per mutant)")
RETRIED = f"; the listing's clean run failed ({TEST}), its retry passed"
UNMEASURED = ("1 changed production file(s) in 1 shard(s); test time not measured (mutmut's listing ended with 1: "
              "....F): one shard per changed file")
ONE_LISTING = STATS_S + LIST_S  # the seconds a listing takes, one whose clean run fails too


class Scripted(StatsMutmut):
    """StatsMutmut whose first `mutmut run`s end as scripted: (rc, output[, what pytest records]) each, None for its own
    end. alone: how the run of named tests ends, or the error it raises; it takes alone_s seconds"""

    def __init__(self, *ends, alone=0, alone_s=2, **kw):
        super().__init__({SUB1: "killed", SUB2: "killed"}, mark="baseline", **kw)
        self.ends, self.alone, self.alone_s, self.tried = list(ends), alone, alone_s, []

    def __call__(self, argv, cwd, timeout):
        if argv[0] == "python3" and argv[1:len(mutants.SUITE)] == mutants.SUITE[1:] and "::" in argv[-1]:
            self.tried.append((argv[len(mutants.SUITE):], timeout))
            self.clock.now += min(self.alone_s, timeout)
            if isinstance(self.alone, Exception):
                raise self.alone
            return ("timeout" if self.alone_s > timeout else self.alone), ""
        end = self.ends.pop(0) if argv[1] == "run" and self.ends else None
        if end is None:
            return super().__call__(argv, cwd, timeout)
        self.runs.append(argv[2:])
        self.budgets.append(timeout)
        self.clock.now += ONE_LISTING
        if len(end) > 2:
            pytest_records(cwd, end[2])
        return end[:2]


class Baseline(Handoff):
    def baseline(self, fake, *extra):
        """(the baseline's result, the R3 note, what it put in the job log of mutmut's output)"""
        with mock.patch.object(mutants, "diag_output") as log:
            out = self.baseline_cli(fake, "--mutation-budget", "20", *extra)  # the last one given counts
        return out, out["checks"]["R3"]["note"], [call.args for call in log.call_args_list]


class TestAFlakyTest(Baseline):
    def test_the_baseline_lists_again_and_measures_as_if_nothing_had_failed(self):
        fake = Scripted(FAILED)
        out, note, _ = self.baseline(fake)
        self.assertEqual(fake.runs, [LISTING, LISTING])
        self.assertEqual((out["run"], out["count"], out["mutants"]), (True, 1, 2))
        self.assertEqual(note, OK + RETRIED)

    def test_the_shards_get_its_stats_and_run_none_of_their_own(self):
        self.baseline(Scripted(FAILED))
        fake = StatsMutmut({SUB1: "killed", SUB2: "killed"})
        r3 = self.shard(fake, "--stats-in", self.stats)["checks"]["R3"]
        self.assertEqual((fake.stats_runs, set(fake.loaded), r3["status"]), (0, {"baseline"}, "pass"))
        self.assertTrue(r3["note"].endswith("; stats from the baseline (no stats run here)"), r3["note"])

    def test_the_failed_tests_alone_run_first_as_the_suite_does(self):
        other = "tests/test_io.py::test_read[a b]"
        fake = Scripted((1, FAILED[1], {TEST: True, other: True}))
        _, note, _ = self.baseline(fake)
        self.assertEqual([tests for tests, _ in fake.tried], [[TEST, other]])
        self.assertIn(f"clean run failed ({TEST}, {other}), its retry passed", note)

    def test_the_job_log_shows_what_failed(self):
        _, _, log = self.baseline(Scripted(FAILED))
        self.assertEqual(log, [("mutmut", "clean run failed once, retry passed", FAILED[1])])

    def test_a_diff_with_no_mutant_on_a_changed_line_needs_no_shard(self):
        fake = Scripted(FAILED)
        fake.mutants = {}
        out, note, _ = self.baseline(fake)
        self.assertEqual((out["run"], note), (False, "0 mutants on changed lines"))


class TestNoSecondListing(Baseline):
    def one_listing(self, fake, *extra, note=UNMEASURED):
        out, said, _ = self.baseline(fake, *extra)
        self.assertEqual((fake.runs, said, out["mutants"]), ([LISTING], note, None))
        self.assertFalse(os.path.exists(self.stats) and os.listdir(self.stats))

    def test_a_suite_with_no_failure_runs_as_before(self):
        fake = Scripted()
        out, note, _ = self.baseline(fake)
        self.assertEqual((fake.runs, fake.tried, note, out["mutants"]), ([LISTING], [], OK, 2))

    def test_a_test_that_fails_alone_too(self):
        for end in (1, 4, None, "timeout"):
            with self.subTest(end=end):
                fake = Scripted(FAILED, alone=end)
                self.one_listing(fake)
                self.assertEqual(len(fake.tried), 1)

    def test_a_failed_test_whose_run_cannot_start(self):
        self.one_listing(Scripted(FAILED, alone=red.CannotStart("`python3` could not start: Argument list too long")))

    def test_a_failure_pytest_did_not_record(self):  # with no test to name, the run alone would be the whole suite
        fake = Scripted(FAILED[:2])
        self.one_listing(fake)
        self.assertEqual((fake.tried, fake.suite_runs), ([], []))

    def test_a_listing_that_ends_another_way(self):
        fake = Scripted((2, "Traceback\n", {TEST: True}))
        self.one_listing(fake, note=UNMEASURED.replace("with 1: ....F", "with 2: Traceback"))
        self.assertEqual(fake.tried, [])

    def test_a_budget_left_that_does_not_hold_another_one(self):
        fake = Scripted(FAILED)
        self.one_listing(fake, "--mutation-budget", str(2 * ONE_LISTING / 60))  # nor a second for the test alone
        self.assertEqual(fake.tried, [])

    def test_a_budget_left_that_does_not_hold_it_after_the_failed_tests(self):  # they take 2 s
        fake = Scripted(FAILED)
        self.one_listing(fake, "--mutation-budget", str((2 * ONE_LISTING + 1) / 60))
        self.assertEqual(fake.tried, [([TEST], 1)])

    def test_one_that_just_holds_both_lists_again(self):
        fake = Scripted(FAILED)
        _, note, _ = self.baseline(fake, "--mutation-budget", str((2 * ONE_LISTING + 2) / 60))
        self.assertEqual((fake.runs, note), ([LISTING, LISTING], OK + RETRIED))


class TestLimits(Baseline):
    def test_the_second_listing_gets_what_is_left_of_the_budget(self):
        fake = Scripted(FAILED)
        self.baseline(fake)
        self.assertEqual(fake.budgets, [1200, 1200 - ONE_LISTING - 2])

    def test_the_failed_tests_alone_get_half_a_minute_more_than_the_listing_took(self):
        fake = Scripted(FAILED)
        self.baseline(fake, "--mutation-budget", "30")
        self.assertEqual(fake.tried, [([TEST], ONE_LISTING + 30)])

    def test_they_leave_the_time_of_another_listing(self):
        fake = Scripted(FAILED)
        self.baseline(fake)
        self.assertEqual(fake.tried, [([TEST], 1200 - 2 * ONE_LISTING)])


class TestASecondListingWithNoAnswer(Baseline):
    """the first listing's end stands"""

    def test_each_end(self):
        for end in (FAILED, ("timeout", ""), (2, "Traceback\n"), (None, "mutmut: not found")):
            with self.subTest(end=end):
                fake = Scripted(FAILED, end)
                out, note, log = self.baseline(fake)
                self.assertEqual((fake.runs, note, out["mutants"]), ([LISTING, LISTING], UNMEASURED, None))
                self.assertEqual(log[-1], ("mutmut", "fail", FAILED[1]))
                self.assertNotIn("clean run failed once, retry passed", [what for _, what, _ in log])

    def test_one_that_stops_early_is_an_answer(self):  # no test reaches a mutated function: the suite is timed alone
        out, note, _ = self.baseline(Scripted(FAILED, (1, mutants.EARLY)))
        self.assertEqual((out["mutants"], note), (2, OK + RETRIED))


class TestNoBudget(Baseline):
    """the engine's function with no budget, which the command line always gives"""

    def test_it_lists_again_with_no_limit(self):
        fake = Scripted(FAILED, (1, mutants.NO_MATCH))
        os.makedirs(self.stats)  # a folder that stands for the crate
        with mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)), \
                contextlib.redirect_stderr(io.StringIO()):
            got = mutants._list_mutants(fake, ["mutmut", "run", *LISTING], self.stats, None)
        self.assertEqual(got, (1, mutants.NO_MATCH, RETRIED))
        self.assertEqual((fake.budgets, fake.tried), ([None, None], [([TEST], ONE_LISTING + 30)]))


if __name__ == "__main__":
    unittest.main()
