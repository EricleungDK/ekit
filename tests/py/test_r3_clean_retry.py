"""#155: a python R3 run whose clean run (mutmut's stats run or its clean test run, before any mutant) fails once is
run once more, the same command, before the check gives up. A retry that passes tests the mutants, and the note names
the test that failed the first time; a retry that fails too, or one the budget cannot hold, is the baseline fail, its
entry naming the shard and the failing test, its hint saying to re-run all jobs (the shard's result is saved: GitHub's
"Re-run failed jobs" would merge the same one again).

The engine's command line in this process (`_kit.run_cli`, as test_r3_unconfirmed's Cli); mutmut is its timed fake,
whose failed run leaves pytest's record of failed tests as pytest does (test_mutmut_run.pytest_records); the tests on
real pytest's output hand on the record that run wrote. The repo is DiffOfSub's: its diff changes `sub` (SUB1 and
SUB2)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import _kit
from scripts.mech_review import mutants
from scripts.mech_review.gitio import Review, merge_base
from scripts.mech_review.stack import ADAPTERS
from test_mutmut_run import SUB1, SUB2, FakeMutmut, pytest_records
from test_r3_unconfirmed import Cli, Clock, Timed

PREFIX = "baseline tests fail at head: mutants not run"
CLEAN_PASSED = "Running clean tests\n    done\nRunning mutation testing\n"  # mutmut 3.8.1 once its clean run passed


class Ends(Timed):
    """Timed, with some `mutmut run`s ending as scripted: ends {run number: (rc, output)}, or (rc, output, record) when
    pytest records failed tests in that run (pytest_records); a scripted "timeout" with output keeps FakeMutmut's own
    budget end (the first mutant ran) and prints that output."""

    def __init__(self, statuses, ends, **kw):
        super().__init__(statuses, Clock(), {"list": 1, "run": 1, "suite": 1}, **kw)
        self.ends = ends

    def __call__(self, argv, cwd, timeout):
        end = self.ends.get(len(self.runs) + 1) if argv[1] == "run" else None
        if end is None:
            return super().__call__(argv, cwd, timeout)
        if end[0] == "timeout":
            self.timeout_run = len(self.runs) + 1
            super().__call__(argv, cwd, timeout)
            return end
        self.runs.append(argv[2:])
        self.budgets.append(timeout)
        if len(end) > 2:
            pytest_records(cwd, end[2])
        return end[:2]
FAILED_TEST = "tests/test_calc.py::test_sub"  # FakeMutmut.FAILED's pytest line names it
LISTING_FAILED = f"; the listing's clean run failed ({FAILED_TEST}), "
MUTANTS_FAILED = f"; the mutants run's clean run failed ({FAILED_TEST}), "


class Repo(Cli):
    """DiffOfSub's repo with the test files the fakes' runs fail on, at head, as in a real repo"""
    files = {"tests/test_calc.py": "", "tests/test_io.py": ""}

    def setUp(self):
        super().setUp()
        self.head_files(self.files)


class TestCleanRunRetry(Repo):
    def test_a_shard_whose_listing_clean_run_fails_once_tests_its_mutants_and_names_the_flaky_test(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1, flaky=True)
        env, rc = self.mutants_cli(fake, 10, "--shard", "0/1")
        r3 = env["checks"]["R3"]
        self.assertEqual((rc, r3["status"], r3["tested"], r3["total"], env["entries"]), (0, "pass", 2, 2, []))
        self.assertEqual(r3["note"], "2/2 tested: 0 missed in the diff, 0 missed outside the diff, 0 unlocated, 2 caught"
                                     f"; the listing's clean run failed ({FAILED_TEST}), its retry passed")

    def test_the_listing_time_holds_its_retry(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=6, fail_run=1, flaky=True)
        r3 = self.mutants_cli(fake, 10, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertEqual(r3["timing"]["listing_s"], 12)

    def test_a_shard_whose_mutants_runs_clean_run_fails_once_tests_its_mutants_too(self):
        fake = self.fake({SUB1: "killed", SUB2: "survived"}, fail_run=2, flaky=True)
        env, rc = self.mutants_cli(fake, 10, "--shard", "0/1")
        r3 = env["checks"]["R3"]
        self.assertEqual(fake.runs, [["ekit-list-only-*"], ["calc.x_sub__mutmut_*"], ["calc.x_sub__mutmut_*"]])
        self.assertEqual((rc, r3["status"], r3["tested"], r3["total"]), (1, "fail", 2, 2))
        self.assertEqual([e["problem"] for e in env["entries"]], ["MISSED mutant calc.py:7: return c -> return None"])
        self.assertTrue(r3["note"].endswith(f"; the mutants run's clean run failed ({FAILED_TEST}), its retry passed"),
                        r3["note"])

    def test_a_shard_whose_clean_run_fails_twice_is_the_baseline_fail_naming_the_shard_and_the_test(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1)
        env, rc = self.mutants_cli(fake, 10, "--shard", "1/4")
        r3 = env["checks"]["R3"]
        self.assertEqual(fake.runs, [["ekit-list-only-*"], ["ekit-list-only-*"]])
        self.assertEqual((rc, r3["status"], r3["note"]), (1, "fail", PREFIX))
        (e,) = env["entries"]
        self.assertEqual((e["check"], e["class"], e["severity"]), ("R3", "agent-fixable", "fail"))
        self.assertEqual(e["problem"], PREFIX + f" (shard 1/4; failing test: {FAILED_TEST})")
        self.assertEqual(e["hint"], "fix the failing tests first: mutation needs an unmutated tree that passes. This "
                                    "shard's result is saved, so re-running only the failed jobs retests nothing (the "
                                    "shard job ended as success and the report job merges the same saved result): "
                                    "re-run all jobs, or push a commit")


    def test_no_retry_when_the_budget_left_cannot_hold_another_run_of_the_failed_clean_run(self):
        # 5 min: the failed listing took 151 s, 149 s are left
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=151, fail_run=1)
        env, rc = self.mutants_cli(fake, 5, "--shard", "1/4")
        r3 = env["checks"]["R3"]
        self.assertEqual(fake.runs, [["ekit-list-only-*"]])
        self.assertEqual((rc, r3["status"]), (1, "fail"))
        self.assertEqual(r3["note"], PREFIX + f"; the listing's clean run failed ({FAILED_TEST}), no retry: the budget "
                                              "left (149 s) does not hold another run of it (151 s)")
        self.assertEqual([e["problem"] for e in env["entries"]], [PREFIX + f" (shard 1/4; failing test: {FAILED_TEST})"])

    def test_the_no_retry_note_never_rounds_to_a_budget_that_would_hold_it(self):
        # 149.6 s left, 150.4 s taken: rounded both read 150 s; the note shows the budget left down, the run up
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=150.4, fail_run=1)
        r3 = self.mutants_cli(fake, 5, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertEqual((len(fake.runs), r3["note"]), (1, PREFIX + f"; the listing's clean run failed ({FAILED_TEST}), no "
                                                           "retry: the budget left (149 s) does not hold another run "
                                                           "of it (151 s)"))

    def test_a_budget_already_spent_reads_as_none_left(self):
        # the listing takes the whole 300 s; the mutants run gets its 1 s floor and its clean run fails at 301 s
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=300, run_s=1, fail_run=2)
        r3 = self.mutants_cli(fake, 5, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertEqual((len(fake.runs), r3["note"]), (2, PREFIX + f"; the mutants run's clean run failed ({FAILED_TEST}), "
                                                           "no retry: the budget left (0 s) does not hold another run "
                                                           "of it (1 s)"))

    def test_a_budget_left_that_holds_exactly_one_more_run_retries(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=150, fail_run=1, flaky=True)
        env, rc = self.mutants_cli(fake, 5, "--shard", "0/1")
        self.assertEqual(fake.runs[:2], [["ekit-list-only-*"], ["ekit-list-only-*"]])
        self.assertEqual(fake.budgets[:2], [300, 150])  # the retry gets what is left
        self.assertEqual(env["checks"]["R3"]["status"], "pass")

    def test_a_retry_gets_at_least_one_second(self):
        # 1.5 s of budget: the failed listing took 0.75 s, 0.75 s are left; the retry may run 1 s, as step 2 may
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=0.75, fail_run=1)
        self.mutants_cli(fake, 0.025, "--shard", "0/1")
        self.assertEqual([round(b, 6) for b in fake.budgets], [1.5, 1.0])

    def test_the_mutants_runs_retry_is_measured_by_that_run_alone(self):
        # listing 100 s, then the mutants run's clean run fails after 100 s: 100 s left hold its retry
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=100, run_s=100, fail_run=2)
        env, rc = self.mutants_cli(fake, 5, "--shard", "0/1")
        self.assertEqual(fake.budgets, [300, 200, 100])
        self.assertEqual((env["checks"]["R3"]["note"], [e["problem"] for e in env["entries"]]),
                         (PREFIX, [PREFIX + f" (shard 0/1; failing test: {FAILED_TEST})"]))

    def test_no_budget_always_retries_with_no_limit(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, list_s=1000, fail_run=1, flaky=True)
        base, head, mb = merge_base(self.repo, "HEAD~1", "HEAD")
        rv = Review(self.repo, mb, head, ADAPTERS["python"](), ["tests/**"], ".")
        with mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)), \
                contextlib.redirect_stderr(io.StringIO()):
            check, entries = mutants.run(rv, None, None, "0/1", None, fake)
        self.assertEqual((check["status"], fake.budgets[:2]), ("pass", [None, None]))


    def test_output_that_names_no_test_says_so(self):
        # pytest recorded no failed test: its cache is off (`-p no:cacheprovider`) or moved (`cache_dir`)
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1, flaky=True)
        fake.FAILED, fake.RECORDED = "....E\n", {}
        r3 = self.mutants_cli(fake, 10, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertTrue(r3["note"].endswith("; the listing's clean run failed (pytest recorded no failing test), its retry passed"),
                        r3["note"])
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1)
        fake.FAILED, fake.RECORDED = "....E\n", {}
        env = self.mutants_cli(fake, 10, "--shard", "2/4")[0]
        self.assertEqual([e["problem"] for e in env["entries"]],
                         [PREFIX + " (shard 2/4; pytest recorded no failing test)"])

    def test_each_failing_test_of_both_runs_is_named_once(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1)
        fake.FAILED = (SUMMARY + "FAILED tests/test_calc.py::test_sub - AssertionError\nFAILED tests/test_io.py::test_read[a b] - "
                       "OSError: x - y\nFAILED tests/test_calc.py::test_sub\n")
        fake.RECORDED = {"tests/test_calc.py::test_sub": True, "tests/test_io.py::test_read[a b]": True}
        env = self.mutants_cli(fake, 10, "--shard", "0/2")[0]
        self.assertEqual([e["problem"] for e in env["entries"]],
                         [PREFIX + " (shard 0/2; failing tests: tests/test_calc.py::test_sub, tests/test_io.py::test_read[a b])"])

    def test_a_run_that_is_no_shard_names_the_test_and_keeps_the_hint(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1)
        env = self.mutants_cli(fake, 10)[0]
        (e,) = env["entries"]
        self.assertEqual((e["problem"], e["hint"]), (PREFIX + f" (failing test: {FAILED_TEST})",
                                                     "fix the failing tests first: mutation needs an unmutated tree that passes"))

    def test_the_job_log_shows_the_flaky_clean_runs_output(self):
        fake = self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1, flaky=True)
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--test-paths", "tests/**", "--shard", "0/1"])
        self.assertIn("mech-review: R3 clean run failed once, retry passed: last 4 lines of mutmut output\n....F\n"
                      "= short test summary info =\n"
                      f"FAILED {FAILED_TEST} - AssertionError: 3 != 2\nFailed to run clean test\n", r.stderr)

    def test_both_steps_flakes_are_in_the_note(self):
        # runs 1 and 3 fail: the listing's clean run, then the mutants run's clean run, each retried once and passing
        class Twice(Timed):
            def __call__(self, argv, cwd, timeout):
                if argv[1] == "run" and len(self.runs) + 1 in (1, 3):
                    self.fail_run = len(self.runs) + 1
                return super().__call__(argv, cwd, timeout)

        fake = Twice({SUB1: "killed", SUB2: "killed"}, Clock(), {"list": 1, "run": 1, "suite": 1}, flaky=True)
        r3 = self.mutants_cli(fake, 10, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertEqual(len(fake.runs), 4)
        self.assertTrue(r3["note"].endswith(f"; the listing's clean run failed ({FAILED_TEST}), its retry passed"
                                            f"; the mutants run's clean run failed ({FAILED_TEST}), its retry passed"),
                        r3["note"])
        self.assertEqual(r3["status"], "pass")


class TestRetryThatDidNotPass(Repo):
    """#155 review: only a retry whose clean run is seen to pass goes on; any other end of the retry is the fail"""

    def r3(self, fail_run, ends, shard="1/4"):
        fake = Ends({SUB1: "killed", SUB2: "killed"}, ends, fail_run=fail_run, flaky=True)
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--test-paths", "tests/**", "--shard", shard])
        env = json.loads(r.stdout)
        return env["checks"]["R3"], env["entries"], r.stderr

    def assert_fail(self, got, how):
        r3, entries, err = got
        self.assertEqual((r3["status"], r3["note"]), ("fail", PREFIX + how))
        self.assertEqual([(e["severity"], e["problem"]) for e in entries],
                         [("fail", PREFIX + f" (shard 1/4; failing test: {FAILED_TEST})")])
        self.assertTrue(entries[0]["hint"].endswith("re-run all jobs, or push a commit"), entries[0]["hint"])
        self.assertNotIn("retry passed", err)

    def test_a_listing_retry_the_budget_cut_is_the_fail(self):
        self.assert_fail(self.r3(1, {2: ("timeout", "")}), LISTING_FAILED + "its retry was cut by the budget")

    def test_a_listing_retry_that_ends_another_way_is_the_fail(self):
        self.assert_fail(self.r3(1, {2: (2, "Traceback (most recent call last):\nOSError: x\n")}),
                         LISTING_FAILED + "its retry ended with exit 2")

    def test_a_mutants_run_retry_the_budget_cut_before_its_clean_run_passed_is_the_fail(self):
        self.assert_fail(self.r3(2, {3: ("timeout", "Running clean tests\n")}),
                         MUTANTS_FAILED + "its retry was cut by the budget")

    def test_a_mutants_run_retry_that_ends_another_way_is_the_fail(self):
        self.assert_fail(self.r3(2, {3: (1, "ModuleNotFoundError: No module named 'x'\n")}),
                         MUTANTS_FAILED + "its retry ended with exit 1")

    def test_a_mutants_run_retry_whose_clean_run_passed_and_the_budget_then_ended_is_partial(self):
        r3, entries, err = self.r3(2, {3: ("timeout", CLEAN_PASSED)})
        self.assertEqual(r3["status"], "partial")
        self.assertTrue(r3["note"].endswith(MUTANTS_FAILED + "its retry passed"), r3["note"])
        self.assertEqual([e for e in entries if e["severity"] == "fail"], [])

    def test_a_retry_that_cannot_start_says_so(self):
        self.assert_fail(self.r3(2, {3: (None, "mutmut: [Errno 2] No such file or directory: 'mutmut'\nmore\n")}),
                         MUTANTS_FAILED + "its retry could not start: mutmut: [Errno 2] No such file or directory: "
                                          "'mutmut'")

    def test_each_step_names_its_own_clean_run_and_tests(self):
        # the listing's clean run fails on test_sub and its retry passes; the mutants run's fails on test_io, and its
        # retry ends with exit 2: the note says which retry did what, and names the tests of each
        io_failed = (1, SUMMARY + "FAILED tests/test_io.py::test_read - OSError\nFailed to run clean test\n",
                     {"tests/test_io.py::test_read": True})
        fake = Ends({SUB1: "killed", SUB2: "killed"}, {1: (1, FakeMutmut.FAILED + "Failed to run clean test\n",
                                                         FakeMutmut.RECORDED),
                                                     3: io_failed, 4: (2, "Error: something else\n")})
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--test-paths", "tests/**", "--shard", "0/1"])
        env = json.loads(r.stdout)
        self.assertEqual(env["checks"]["R3"]["note"],
                         PREFIX + f"; the listing's clean run failed ({FAILED_TEST}), its retry passed; the mutants run's "
                                  "clean run failed (tests/test_io.py::test_read), its retry ended with exit 2")
        self.assertEqual([e["problem"] for e in env["entries"]],
                         [PREFIX + " (shard 0/1; failing test: tests/test_io.py::test_read)"])

    def test_a_record_an_earlier_run_left_is_not_named(self):
        # the listing's clean run fails on a collection error in tests/test_io.py; its retry passes, and pytest's
        # record keeps test_io.py's tests that the retry did not run (a file whose collection passes now has its tests
        # recorded in its place). The mutants run's clean run then fails on test_sub alone
        listing = (1, SUMMARY + "ERROR tests/test_io.py\nfailed to collect stats. runner returned 2\n",
                   {"tests/test_io.py": True})
        retry = (1, f"AssertionError: {mutants.NO_MATCH}\n", {"tests/test_io.py": ["tests/test_io.py::test_read"]})
        fake = Ends({SUB1: "killed", SUB2: "killed"}, {1: listing, 2: retry, 3: (1, FakeMutmut.FAILED + "Failed to run "
                                                                                "clean test\n", FakeMutmut.RECORDED)})
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--test-paths", "tests/**", "--shard", "0/1"])
        r3 = json.loads(r.stdout)["checks"]["R3"]
        self.assertEqual((r3["status"], len(fake.runs)), ("pass", 4))
        self.assertTrue(r3["note"].endswith("; the listing's clean run failed (tests/test_io.py), its retry passed"
                                            + MUTANTS_FAILED + "its retry passed"), r3["note"])

    def test_a_retry_never_names_what_the_first_runs_record_left(self):
        # the first clean run fails on a collection error in tests/test_io.py; its retry collects that file and stops
        # (-x) on tests/test_a.py::test_y before test_io.py's tests run: from the first run's record, pytest would
        # record those tests in the file's place, though they never ran
        first = (1, SUMMARY + "ERROR tests/test_io.py\nfailed to collect stats. runner returned 2\n",
                 {"tests/test_io.py": True})
        retry = (1, SUMMARY + "FAILED tests/test_a.py::test_y - assert 0\nfailed to collect stats. runner returned 1\n",
                 {"tests/test_io.py": ["tests/test_io.py::test_f1", "tests/test_io.py::test_f2"],
                  "tests/test_a.py::test_y": True})
        fake = Ends({SUB1: "killed", SUB2: "killed"}, {1: first, 2: retry})
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--test-paths", "tests/**", "--shard", "0/1"])
        self.assertEqual([e["problem"] for e in json.loads(r.stdout)["entries"]],
                         [PREFIX + " (shard 0/1; failing tests: tests/test_io.py, tests/test_a.py::test_y)"])


SUMMARY = "=========================== short test summary info ============================\n"
CASES = """\
import logging
import pytest


def test_logs():
    logging.getLogger("app").error("db down - retrying")
    print("FAILED to connect - oops")
    print("ERROR here - too")
    assert 0


@pytest.mark.parametrize("v", ["x]"])
def test_br(v):
    assert 0


@pytest.mark.parametrize("v", ["a - b"])
def test_dash(v):
    assert 0, "x [1] - y"


def test_ok():
    pass


@pytest.mark.xfail(strict=False)
def test_xp():
    pass


def test_inner():
    # an inner run's output: a summary of its own printed, and a message holding summary-like lines
    print("=========================== short test summary info ============================")
    print("FAILED tests/test_io.py::test_p - assert 0")
    pytest.fail("collected 2 items\\nFAILED tests/inner/test_x.py::test_y - assert 0\\nERROR tests/test_z.py\\n1 failed")


@pytest.fixture
def db():
    raise RuntimeError("no db - sorry\\nsecond line")


def test_fx(db):
    pass
"""
COLLECT = "import nosuchmodule_ekit\n"
# a test that fails with another pytest run's whole output as its message, unindented (#155 round 4): under CI=true
# pytest prints that message inside its own summary, the inner run's summary header and FAILED lines included. The
# inner run's tests sit in inner/, out of the outer run (`tests`); its record is its own (-p no:cacheprovider)
INNER_RUN = """\
import os
import subprocess
import sys
import unittest

import pytest

INNER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inner")


def inner_run():
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=INNER,
                          capture_output=True, text=True)


class T(unittest.TestCase):
    def test_meta(self):
        r = inner_run()
        self.assertEqual(r.returncode, 0, r.stdout)


def test_fails_with_its_output():
    pytest.fail(inner_run().stdout)
"""
INNER_FAILS = "def test_p():\n    assert 0\n"


def pytest_runs(files, *flags):
    """real pytest on these test files, with mutmut 3.8.1's flags (`--rootdir=. --tb=native -q`, run in the dir):
    twice, outside CI and with CI=true (GitHub Actions sets it; pytest then does not cut a summary line's message, so
    a message of several lines continues on the next lines). Each run: (its output, stdout and stderr, as mutmut
    prints it; the failed tests pytest recorded in its cache, {node id: True}, as it wrote them)"""
    runs = []
    for env in (None, "true"):
        with tempfile.TemporaryDirectory() as d:  # a fresh cache each run
            for name, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            base = {k: v for k, v in os.environ.items()
                    if not k.startswith("PYTEST_") and k not in ("CI", "BUILD_NUMBER")}
            r = subprocess.run([sys.executable, "-m", "pytest", "--rootdir=.", "--tb=native", "-q", *flags], cwd=d,
                               env=dict(base, CI=env) if env else base, capture_output=True, text=True)
            try:
                with open(os.path.join(d, ".pytest_cache", "v", "cache", "lastfailed"), encoding="utf-8") as f:
                    record = json.load(f)
            except FileNotFoundError:
                record = {}
            runs.append((r.stdout + r.stderr, record))
    return runs


def pytest_outputs(files, *flags):
    """the outputs of pytest_runs: outside CI, then with CI=true"""
    return [out for out, _ in pytest_runs(files, *flags)]


BRACKETED = ["tests/t.py::test_x[a", "tests/t.py::test_y]a[ - b]", "tests/t.py::test_z]", "tests/t.py::test_w[x]",
             "tests/t.py::test_v", "tests/t.py::test_u[a - b]", "tests/t.py::test_k[a]]"]


class TestFailingTestsNamed(Repo):
    """the tests the entry names: those pytest recorded as failed in the run (a failure, an error in collection or a
    fixture), in the order mutmut's output first shows them; nothing the output alone shows (captured logs and output,
    an inner run's summary, a message's own lines)"""
    files = {"tests/test_calc.py": "", "tests/test_io.py": "", "tests/test_a.py": CASES, "tests/test_b.py": COLLECT,
             "tests/t.py": ""}

    def named(self, output, ends=None, recorded=None):
        """the names the entry gives when the failed clean run printed output and pytest recorded `recorded`"""
        fake = Ends({SUB1: "killed", SUB2: "killed"}, ends or {}, fail_run=1)
        fake.FAILED, fake.RECORDED = output, recorded or {}
        env = self.mutants_cli(fake, 10, "--shard", "0/2")[0]
        (e,) = env["entries"]
        self.assertTrue(e["problem"].startswith(PREFIX + " (shard 0/2; "), e["problem"])
        return e["problem"][len(PREFIX + " (shard 0/2; "):-1]

    def real(self, files, *flags):
        """the names from real pytest's run (its output and its record), the same with CI set and unset"""
        (plain, plain_record), (ci, ci_record) = pytest_runs(files, *flags)
        got = self.named(plain, recorded=plain_record)
        self.assertEqual(self.named(ci, recorded=ci_record), got)
        return got

    def test_real_pytest_output_names_the_summarys_tests_only(self):
        plain, ci = pytest_outputs({"tests/test_a.py": CASES})
        self.assertIn("FAILED tests/test_a.py::test_dash[a - b] - AssertionError: x [1] - y\nassert 0\n", ci)
        self.assertNotIn("\nassert 0\n", plain.rpartition("short test summary info")[2])  # CI's summary only
        self.assertEqual(self.real({"tests/test_a.py": CASES}),
                         "failing tests: tests/test_a.py::test_logs, tests/test_a.py::test_br[x]], "
                         "tests/test_a.py::test_dash[a - b], tests/test_a.py::test_inner, tests/test_a.py::test_fx")

    def test_real_pytest_output_with_every_summary_line_names_the_failures_after_the_passes(self):
        self.assertEqual(self.real({"tests/test_a.py": CASES}, "-rA"),
                         "failing tests: tests/test_a.py::test_fx, tests/test_a.py::test_logs, "
                         "tests/test_a.py::test_br[x]], tests/test_a.py::test_dash[a - b], tests/test_a.py::test_inner")

    def test_real_pytest_output_of_the_clean_run_names_its_first_failure(self):
        self.assertEqual(self.real({"tests/test_a.py": CASES}, "-x", "-k", "dash or fx"),
                         "failing test: tests/test_a.py::test_dash[a - b]")

    def test_a_message_holding_another_runs_output_names_the_test_that_failed(self):
        # the inner run's file is not in this repo: its summary was read as the last one, and no test was named
        self.assertEqual(self.real({"tests/test_meta.py": INNER_RUN, "inner/tests/test_inner.py": INNER_FAILS},
                                   "-x", "tests"),
                         "failing test: tests/test_meta.py::T::test_meta")

    def test_a_message_holding_another_runs_output_never_names_the_inner_runs_test(self):
        # the inner run's test file has a namesake at head (tests/test_io.py): its test was named in place of this one
        self.assertEqual(self.real({"tests/test_meta.py": INNER_RUN, "inner/tests/test_io.py": INNER_FAILS},
                                   "-x", "tests", "-k", "fails_with_its_output"),
                         "failing test: tests/test_meta.py::test_fails_with_its_output")

    def test_real_pytest_output_of_a_collection_error_names_the_file(self):
        self.assertEqual(self.real({"tests/test_a.py": CASES, "tests/test_b.py": COLLECT}),
                         "failing test: tests/test_b.py")

    def test_real_coloured_pytest_output_is_read(self):
        self.assertEqual(self.real({"tests/test_a.py": CASES}, "-x", "--color=yes"),
                         "failing test: tests/test_a.py::test_logs")

    def test_output_with_no_summary_names_no_test(self):
        # -rN: pytest prints no summary; with no record from pytest, the lines a test prints or logs, and its
        # message's, name nothing
        plain, ci = pytest_outputs({"tests/test_a.py": CASES}, "-rN", "-k", "not inner")
        for out in (plain, ci):
            self.assertIn("FAILED to connect - oops", out)
            self.assertEqual(self.named(out + "FAILED tests/t.py::test_x - E\n"), "pytest recorded no failing test")

    def test_with_no_summary_the_tests_pytest_recorded_are_named(self):
        # the output shows none of them: they come in the record's order, which differs between pytest versions (the
        # order they failed in from pytest 7; sorted by node id before)
        named = []
        for out, record in pytest_runs({"tests/test_a.py": CASES}, "-rN", "-k", "not inner"):
            self.assertEqual(sorted(record), ["tests/test_a.py::test_br[x]]", "tests/test_a.py::test_dash[a - b]",
                                              "tests/test_a.py::test_fx", "tests/test_a.py::test_logs"])
            named.append(self.named(out, recorded=record))
            self.assertEqual(named[-1], "failing tests: " + ", ".join(record))
        self.assertEqual(named[0], named[1])  # CI unset and CI=true

    def test_a_failing_test_the_output_does_not_show_is_named_after_those_it_shows(self):
        # -rf: the summary shows the failures, not test_fx's fixture error
        self.assertEqual(self.real({"tests/test_a.py": CASES}, "-rf", "-k", "not inner"),
                         "failing tests: tests/test_a.py::test_logs, tests/test_a.py::test_br[x]], "
                         "tests/test_a.py::test_dash[a - b], tests/test_a.py::test_fx")

    def test_a_message_line_naming_a_file_at_head_after_the_closing_line_is_not_read(self):
        # pytest recorded test_a and test_c; the other lines are a message's or a plugin's
        a, c = {"tests/t.py::test_a": True}, {"tests/t.py::test_c": True}
        self.assertEqual(self.named(SUMMARY + "FAILED tests/t.py::test_a - E\nSKIPPED [1] tests/t.py:3: why\n"
                                              "XFAIL tests/t.py::test_b\nRERUN tests/t.py::test_r\n"
                                              "FAILED tests/t.py::test_c - E\n1 failed, 2 warnings in 0.01s\n"
                                              "FAILED tests/t.py::test_d - E\n", recorded=dict(c, **a)),
                         "failing tests: tests/t.py::test_a, tests/t.py::test_c")
        self.assertEqual(self.named(SUMMARY + "FAILED tests/t.py::test_a - E\n!!! stopping after 1 failures !!!\n"
                                              "ERROR tests/t.py::test_e - E\n", recorded=a),
                         "failing test: tests/t.py::test_a")
        self.assertEqual(self.named(SUMMARY + "FAILED tests/t.py::test_a - E\n"
                                              "=== 1 failed in 65.32s (0:01:05) ===\nFAILED tests/t.py::test_f\n",
                                    recorded=a),
                         "failing test: tests/t.py::test_a")

    def test_unbalanced_brackets_never_name_the_reason(self):
        # pytest's record holds the node ids whole (in another order): they are named whole, in the output's order
        self.assertEqual(self.named(SUMMARY + "FAILED tests/t.py::test_x[a - b - AssertionError\n"
                                              "FAILED tests/t.py::test_y]a[ - b] - E\nFAILED tests/t.py::test_z] - E\n"
                                              "FAILED tests/t.py::test_w[x]  \nERROR tests/t.py::test_v - x [1] - y\n"
                                              "FAILED tests/t.py::test_u[a - b]\nFAILED tests/t.py::test_k[a]] - b] - E\n",
                                    recorded=dict.fromkeys(reversed(BRACKETED), True)),
                         "failing tests: tests/t.py::test_x[a, tests/t.py::test_y]a[ - b], tests/t.py::test_z], "
                         "tests/t.py::test_w[x], tests/t.py::test_v, tests/t.py::test_u[a - b], tests/t.py::test_k[a]]")

    def test_a_node_id_inside_a_longer_one_is_not_where_the_output_shows_it(self):
        # test_a is a prefix of test_a2, and tests/t.py::test_b a suffix of sub/tests/t.py::test_b
        self.assertEqual(self.named(SUMMARY + "FAILED tests/t.py::test_a2 - E\nFAILED sub/tests/t.py::test_b - E\n"
                                              "FAILED tests/t.py::test_a - E\nFAILED tests/t.py::test_b\n",
                                    recorded=dict.fromkeys(["tests/t.py::test_b", "tests/t.py::test_a",
                                                            "sub/tests/t.py::test_b", "tests/t.py::test_a2"], True)),
                         "failing tests: tests/t.py::test_a2, sub/tests/t.py::test_b, tests/t.py::test_a, "
                         "tests/t.py::test_b")

    def test_lines_that_only_hold_the_word_are_no_test(self):
        self.assertEqual(self.named(SUMMARY + "FAILED\nFAILED  \nERROR: file or directory not found: z\n"),
                         "pytest recorded no failing test")

    def test_the_retry_names_its_own_failing_test_too(self):
        retry = (1, SUMMARY + "FAILED tests/test_io.py::test_read - OSError\nFailed to run clean test\n",
                 {"tests/test_io.py::test_read": True})
        self.assertEqual(self.named(FakeMutmut.FAILED, {2: retry}, FakeMutmut.RECORDED),
                         f"failing tests: {FAILED_TEST}, tests/test_io.py::test_read")


class TestPytestRecord(unittest.TestCase):
    """mutants.failed_tests: the record pytest left in the crate dir after a failed run"""

    def test_a_record_pytest_did_not_write_names_no_test(self):
        # cut short (a run stopped while it wrote), not UTF-8, not the object pytest writes, not a file
        with tempfile.TemporaryDirectory() as crate:
            path = os.path.join(crate, "mutants", ".pytest_cache", "v", "cache", "lastfailed")
            os.makedirs(os.path.dirname(path))
            for data in (b'{"tests/t.py::test_a": tr', b'{"tests/t.py::test_\xff": true}', b'["tests/t.py::test_a"]',
                         b'"tests/t.py::test_a"', b"[" * 100000):  # the last: deeper than json can read
                with open(path, "wb") as f:
                    f.write(data)
                self.assertEqual(mutants.failed_tests(crate, "FAILED tests/t.py::test_a - E\n"), [], data)
            os.remove(path)
            os.mkdir(path)
            self.assertEqual(mutants.failed_tests(crate, "FAILED tests/t.py::test_a - E\n"), [])

    def test_only_a_node_pytest_marked_failed_is_named(self):
        # pytest writes `true` for each; any other value is no failure it recorded
        with tempfile.TemporaryDirectory() as crate:
            path = os.path.join(crate, "mutants", ".pytest_cache", "v", "cache", "lastfailed")
            os.makedirs(os.path.dirname(path))
            with open(path, "w") as f:
                json.dump({"t.py::test_f": False, "t.py::test_n": None, "t.py::test_0": 0, "t.py::test_s": "true",
                           "t.py::test_1": 1, "t.py::test_t": True}, f)
            self.assertEqual(mutants.failed_tests(crate, ""), ["t.py::test_t"])


class TestMergedRetry(Repo):
    """the report job's merge (`cli.main(["merge", ...])`) of saved shard results"""

    def merged(self, *fakes):
        side = tempfile.TemporaryDirectory()  # outside the repo
        self.addCleanup(side.cleanup)
        argv = ["merge", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                "--shards", str(len(fakes))]
        for k, fake in enumerate(fakes):
            env = self.mutants_cli(fake, 10, "--shard", f"{k}/{len(fakes)}")[0]
            path = os.path.join(side.name, f"s{k}.json")
            with open(path, "w") as f:
                json.dump(env, f)
            argv += ["--envelope", f"{k}={path}"]
        r = _kit.run_cli(argv)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return json.loads(r.stdout)

    def test_the_merged_entry_names_the_shard_and_the_test_and_says_to_re_run_all_jobs(self):
        env = self.merged(self.fake({SUB1: "killed", SUB2: "killed"}), self.fake({SUB1: "killed", SUB2: "killed"},
                                                                                  fail_run=1))
        self.assertEqual(env["checks"]["R3"]["status"], "fail")
        (e,) = [e for e in env["entries"] if e["check"] == "R3"]
        self.assertEqual(e["problem"], PREFIX + f" (shard 1/2; failing test: {FAILED_TEST})")
        self.assertTrue(e["hint"].startswith("fix the failing tests first"), e["hint"])
        self.assertTrue(e["hint"].endswith("re-run all jobs, or push a commit"), e["hint"])

    def test_two_failing_shards_are_both_named(self):
        env = self.merged(*(self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1) for _ in range(2)))
        self.assertEqual(sorted(e["problem"] for e in env["entries"] if e["check"] == "R3"),
                         [PREFIX + f" (shard {k}/2; failing test: {FAILED_TEST})" for k in range(2)])
        self.assertEqual(len({e["id"] for e in env["entries"]}), 2)

    def test_a_shard_whose_retry_passed_keeps_the_flake_in_the_merged_note(self):
        env = self.merged(self.fake({SUB1: "killed", SUB2: "killed"}),
                          self.fake({SUB1: "killed", SUB2: "killed"}, fail_run=1, flaky=True))
        self.assertIn(f"shard 1/2: 1/1 tested: 0 missed in the diff, 0 missed outside the diff, 0 unlocated, 1 caught; "
                      f"the listing's clean run failed ({FAILED_TEST}), its retry passed", env["checks"]["R3"]["note"])
        self.assertEqual(env["checks"]["R3"]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
