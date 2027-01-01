"""R3's check and entries for each way a cargo-mutants run can end. In-process, as R3's mutmut sees only that; the CLI's
side is tests/mech-mutants.test.sh."""
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants


class Prod:
    """an adapter for which src/ is production code"""

    def classify(self, file, test_globs):
        return "prod" if "src/" in file and not any(file.startswith(g) for g in test_globs) else "test"


def outcome(summary, name="src/a.rs:3:5: replace f with 0", file="src/a.rs", line=3):
    return {"scenario": {"Mutant": {"name": name, "file": file, "span": {"start": {"line": line}}}}, "summary": summary}


BASE = {"scenario": "Baseline", "summary": "Success"}


class CargoVerdict(unittest.TestCase):
    def verdict(self, rc, outcomes=None, listed=2, text="", **kw):
        """verdict of a run that wrote these outcomes (None: no file) and a list of this many mutants (None: no file)"""
        with tempfile.TemporaryDirectory() as mo:
            for name, doc in (("outcomes.json", outcomes and {"outcomes": outcomes}),
                              ("mutants.json", listed if listed is None else [{}] * listed)):
                if doc is not None:
                    with open(os.path.join(mo, name), "w") as f:
                        json.dump(doc, f)
            return mutants.verdict(mo, rc, text, Prod(), ["src/tests"], **kw)

    def test_a_tool_that_does_not_run_is_na_with_its_first_line(self):
        self.assertEqual(self.verdict(None, text="no such file\nmore"), (
            {"status": "n/a", "note": "cargo-mutants not runnable (env): no such file; check the cargo-mutants install step"},
            []))

    def test_a_run_to_the_end_counts_each_outcome(self):
        rows = [outcome("CaughtMutant")] * 4 + [outcome("Timeout")] * 3 + [outcome("Unviable")] * 2
        self.assertEqual(self.verdict(0, [BASE] + rows, listed=9), (
            {"status": "pass", "note": "9/9 tested: 0 missed, 4 caught, 3 timeout, 2 unviable", "tested": 9, "total": 9}, []))

    def test_no_list_of_mutants_takes_the_tested_ones_as_all(self):
        self.assertEqual(self.verdict(0, [BASE, outcome("CaughtMutant")], listed=None)[0], {
            "status": "pass", "note": "1/1 tested: 0 missed, 1 caught, 0 timeout, 0 unviable", "tested": 1, "total": None})

    def test_a_missed_mutant_in_production_code_is_an_entry_and_fails(self):
        rows = [outcome("MissedMutant"), outcome("MissedMutant", "src/tests/b.rs:1:1: x", "src/tests/b.rs", 1),
                outcome("CaughtMutant", "src/c.rs:1:1: x", "src/c.rs", 1)]
        check, entries = self.verdict(2, [BASE] + rows, listed=3)
        self.assertEqual(check, {"status": "fail", "note": "3/3 tested: 2 missed, 1 caught, 0 timeout, 0 unviable",
                                 "tested": 3, "total": 3})
        self.assertEqual([(e["check"], e["file"], e["line"], e["problem"]) for e in entries],
                         [("R3", "src/a.rs", 3, "MISSED mutant src/a.rs:3:5: replace f with 0")])
        self.assertRegex(entries[0]["id"], r"^R3-[0-9a-f]{8}$")

    def test_a_missed_mutant_in_test_code_alone_passes(self):
        rows = [outcome("MissedMutant", "src/tests/b.rs:1:1: x", "src/tests/b.rs", 1)]
        self.assertEqual(self.verdict(2, [BASE] + rows, listed=1), (
            {"status": "pass", "note": "1/1 tested: 1 missed, 0 caught, 0 timeout, 0 unviable", "tested": 1, "total": 1}, []))

    def test_an_entry_names_its_file_from_the_repo_root(self):
        entries = self.verdict(2, [BASE, outcome("MissedMutant")], project_dir="crates/a")[1]
        self.assertEqual([(e["file"], e["problem"]) for e in entries],
                         [("crates/a/src/a.rs", "MISSED mutant crates/a/src/a.rs:3:5: replace f with 0")])

    def test_the_budget_hit_before_the_baseline_ended_ran_no_mutant(self):
        for listed, shown in ((2, "0/2"), (None, "0/?")):
            self.assertEqual(self.verdict("timeout", listed=listed), (
                {"status": "partial", "note": f"{shown} tested: budget hit, baseline did not finish: no mutant run",
                 "tested": 0, "total": listed}, []))

    def test_a_shard_with_no_baseline_of_its_own_says_what_it_tested(self):
        self.assertEqual(self.verdict("timeout", [outcome("CaughtMutant")], skipped_baseline=True), (
            {"status": "partial", "note": "1/2 tested: budget hit, no MISSED so far", "tested": 1, "total": 2}, []))

    def test_the_budget_hit_after_a_missed_mutant_fails_with_its_entry(self):
        check, entries = self.verdict("timeout", [BASE, outcome("MissedMutant"), outcome("CaughtMutant")], listed=5)
        self.assertEqual(check, {"status": "fail", "note": "2/5 tested: budget hit, 1 missed", "tested": 2, "total": 5})
        self.assertEqual([e["file"] for e in entries], ["src/a.rs"])

    def test_the_budget_hit_with_none_missed_is_partial(self):
        self.assertEqual(self.verdict("timeout", [BASE, outcome("CaughtMutant")], listed=5), (
            {"status": "partial", "note": "1/5 tested: budget hit, no MISSED so far", "tested": 1, "total": 5}, []))

    def test_the_budget_hit_with_a_missed_mutant_in_test_code_alone_fails_with_no_entry(self):
        missed = outcome("MissedMutant", "src/tests/b.rs:1:1: x", "src/tests/b.rs", 1)
        self.assertEqual(self.verdict("timeout", [BASE, missed], listed=5), (
            {"status": "fail", "note": "1/5 tested: budget hit, 1 missed", "tested": 1, "total": 5}, []))

    def test_exit_code_3_is_a_run_to_the_end(self):
        self.assertEqual(self.verdict(3, [BASE, outcome("Timeout")], listed=1), (
            {"status": "pass", "note": "1/1 tested: 0 missed, 0 caught, 1 timeout, 0 unviable", "tested": 1, "total": 1}, []))

    def test_the_runners_clock_is_in_the_timing_of_a_run_that_was_judged(self):
        for rc, outcomes in ((0, [BASE, outcome("CaughtMutant")]), ("timeout", [BASE, outcome("CaughtMutant")]),
                             ("timeout", None), (4, [dict(BASE, summary="Timeout")]), (4, [dict(BASE, summary="Failure")])):
            self.assertEqual(self.verdict(rc, outcomes, wall_s=7.5)[0]["timing"]["wall_s"], 7.5)
        self.assertEqual(self.verdict(0, listed=0, wall_s=7.5)[0]["timing"]["wall_s"], 7.5)
        self.assertNotIn("timing", self.verdict(2, None, wall_s=7.5)[0])

    def test_no_outcomes_and_an_unknown_exit_code_are_na(self):
        self.assertEqual(self.verdict(2), (
            {"status": "n/a", "note": "cargo-mutants wrote no outcomes (env), exit 2; see the job log"}, []))
        self.assertEqual(self.verdict(0), (
            {"status": "n/a", "note": "cargo-mutants wrote no outcomes (env), exit 0; see the job log"}, []))
        self.assertEqual(self.verdict(0, listed=0)[0], {"status": "pass", "note": "0 mutants in the diff", "tested": 0,
                                                       "total": 0})
        self.assertEqual(self.verdict(9, text="boom"), (
            {"status": "n/a", "note": "cargo-mutants exit 9 (env): boom; see the job log"}, []))

    def test_a_baseline_that_ran_out_of_time_is_na_and_one_that_failed_is_an_entry(self):
        late = self.verdict(4, [dict(BASE, summary="Timeout")], timeout_s=20)
        self.assertEqual((late[0]["status"], late[1]), ("n/a", []))
        self.assertIn("20", late[0]["note"])
        check, entries = self.verdict(4, [dict(BASE, summary="Failure")])
        self.assertEqual((check, [e["problem"] for e in entries]), (
            {"status": "fail", "note": "baseline tests fail at head: mutants not run"},
            ["baseline tests fail at head: mutants not run"]))


if __name__ == "__main__":
    unittest.main()
