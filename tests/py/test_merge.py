"""The mutants job reports one R3 for all its shards: fail > n/a > partial > skipped > pass. A shard that could not run
must never read as a pass because another shard passed."""
import json
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import merge

BASE, HEAD = "b" * 40, "a" * 40


def shard(status, note="", **counts):
    """A shard's envelope with nothing but its R3 check."""
    return {"base": BASE, "head": HEAD, "summary": "", "entries": [],
            "checks": {"R3": dict({"status": status, "note": note}, **counts)}}


def merged(*shards):
    return merge.combine_shards(BASE, HEAD, len(shards), dict(enumerate(shards)), {})


class TestShardStatus(unittest.TestCase):
    def test_a_shard_that_could_not_run_beside_a_passing_one_is_na(self):
        env = merged(shard("pass"), shard("n/a"))
        self.assertEqual(env["checks"]["R3"]["status"], "n/a")
        self.assertEqual(env["summary"], f"pass {HEAD} (0 fail, 0 confirm; ran: none; skipped: R1 R2 R4; n/a: R3)")

    def test_a_failing_shard_outranks_one_that_could_not_run(self):
        self.assertEqual(merged(shard("n/a"), shard("fail"))["checks"]["R3"]["status"], "fail")

    def test_a_shard_that_could_not_run_outranks_a_partial_one_and_leaves_no_partial_entry(self):
        env = merged(shard("partial", tested=1, total=4), shard("n/a"))
        self.assertEqual(env["checks"]["R3"]["status"], "n/a")
        self.assertEqual(env["entries"], [])

    def test_a_partial_shard_beside_a_passing_one_is_partial_with_one_confirm_entry(self):
        env = merged(shard("pass", tested=2, total=2), shard("partial", tested=1, total=4))
        self.assertEqual(env["checks"]["R3"]["status"], "partial")
        self.assertEqual([(e["severity"], e["problem"]) for e in env["entries"]],
                         [("confirm", "R3 partial: 3/6 mutants untested: left unrun by the mutation tool")])

    def test_every_shard_skipped_is_skipped(self):
        self.assertEqual(merged(shard("skipped"), shard("skipped"))["checks"]["R3"]["status"], "skipped")

    def test_a_skipped_shard_beside_a_passing_one_is_pass(self):
        self.assertEqual(merged(shard("skipped"), shard("pass"))["checks"]["R3"]["status"], "pass")

    def test_the_note_names_each_shard(self):
        env = merged(shard("pass", "2/2 tested"), shard("n/a", "tool exit 1 (env)"))
        self.assertEqual(env["checks"]["R3"]["note"], "shard 0/2: 2/2 tested; shard 1/2: tool exit 1 (env)")


class TestShardCounts(unittest.TestCase):
    def test_tested_and_total_are_summed_over_the_shards(self):
        check = merged(shard("pass", tested=2, total=3), shard("pass", tested=4, total=5))["checks"]["R3"]
        self.assertEqual((check["tested"], check["total"]), (6, 8))

    def test_one_unknown_total_makes_the_sum_unknown(self):
        check = merged(shard("partial", tested=2, total=None), shard("pass", tested=4, total=5))["checks"]["R3"]
        self.assertEqual((check["tested"], check["total"]), (6, None))

    def test_no_shard_with_a_count_gives_no_count(self):
        self.assertEqual(merged(shard("n/a"), shard("n/a"))["checks"]["R3"], {
            "status": "n/a", "note": "shard 0/2: ; shard 1/2: "})


class TestMissingShard(unittest.TestCase):
    def test_a_shard_with_no_result_fails_r3_and_is_named(self):
        env = merge.combine_shards(BASE, HEAD, 2, {0: shard("pass"), 1: None}, {1: "no result file given"})
        self.assertEqual(env["checks"]["R3"]["status"], "fail")
        self.assertEqual([(e["check"], e["class"], e["severity"], e["problem"]) for e in env["entries"]],
                         [("CI", "env", "fail", "mutants shard 1/2 produced no result: no result file given")])


def job_env(checks, entries=()):
    full = {c: {"status": "skipped", "note": "not run"} for c in ("R1", "R2", "R3", "R4")}
    full.update(checks)
    return {"base": BASE, "head": HEAD, "summary": "", "entries": list(entries), "checks": full}


class TestDriftJob(unittest.TestCase):
    """The drift job owns check D (#56): merged in when its envelope holds it, absent when the repo has no plan."""

    R2 = {"R2": {"status": "pass", "note": "0 fail, 0 confirm"}}

    def test_no_plan_leaves_the_merged_result_as_it_was(self):
        alone = merge.merge({"r2": job_env(self.R2)}, {})
        both = merge.merge({"r2": job_env(self.R2), "drift": job_env({})}, {})
        self.assertNotIn("D", both["checks"])
        self.assertEqual((both["checks"], both["entries"], both["summary"]), (alone["checks"], alone["entries"],
                                                                              alone["summary"]))

    def test_the_drift_check_and_its_entry_are_kept(self):
        d = {"status": "fail", "note": "judged by the base branch's plan", "messages": ["planned stack `web` (web): x"]}
        e = {"id": "D-0a1b2c3d", "check": "D", "class": "adapter-fix", "severity": "fail", "file": ".ekit/stack-plan.toml",
             "line": 0, "problem": "p", "hint": "h", "forbidden": "f"}
        env = merge.merge({"r2": job_env(self.R2), "drift": job_env({"D": d}, [e])}, {})
        self.assertEqual(env["checks"]["D"], d)
        self.assertEqual(env["entries"], [e])
        self.assertEqual(env["summary"], f"fail {HEAD} (1 fail, 0 confirm; ran: R2 D; skipped: R1 R3 R4)")

    def test_a_drift_job_with_no_result_fails_d_with_a_ci_entry(self):
        env = merge.merge({"r2": job_env(self.R2), "drift": None}, {"drift": "no JSON from the job"})
        self.assertEqual(env["checks"]["D"]["status"], "fail")
        [ci] = env["entries"]
        self.assertEqual((ci["check"], ci["problem"]), ("CI", "drift job produced no result: no JSON from the job"))


class TestShardEntries(unittest.TestCase):
    """Which of a shard's entries the merged result keeps, and under which id."""

    def entry(self, id, problem="p", check="R3"):
        return {"id": id, "check": check, "class": "agent-fixable", "severity": "fail", "file": "calc.py", "line": 2,
                "problem": problem, "hint": "h", "forbidden": "f"}

    def test_r0_entries_come_only_from_the_shard_that_ran_its_control(self):
        r0 = self.entry("R0-11111111", check="R0")
        other = self.entry("R2-22222222", check="R2")
        ran = dict(shard("pass"), entries=[r0, other])
        ran["checks"]["R0"] = {"status": "fail", "note": "control"}
        self.assertEqual(merged(ran, shard("pass"))["entries"], [r0])
        self.assertEqual(merged(dict(shard("pass"), entries=[r0, other]), shard("pass"))["entries"], [])

    def test_two_entries_that_share_an_id_across_shards_are_both_kept_the_second_under_its_shards_id(self):
        a, b = self.entry("R3-aaaaaaaa", "one"), self.entry("R3-aaaaaaaa", "two")
        env = merged(dict(shard("fail"), entries=[a]), dict(shard("fail"), entries=[a, b]))
        self.assertEqual({e["id"]: e["problem"] for e in env["entries"]}, {"R3-aaaaaaaa": "one", "R3-0272a319": "two"})

    def test_no_shard_at_all_is_a_pass_with_an_empty_note(self):
        self.assertEqual(merge.combine_shards(BASE, HEAD, 0, {}, {})["checks"]["R3"], {"status": "pass", "note": "", "by_risk": {}})


class TestShardTiming(unittest.TestCase):
    A = {"wall_s": 4.0, "mutant_build_s": 1.004, "mutant_test_s": 2.0, "listing_s": 3.0}
    B = {"wall_s": 6.5, "mutant_build_s": 1.5, "mutant_test_s": 2.5, "listing_s": 0.25}

    def timing(self, *shards):
        return merged(*shards)["checks"]["R3"].get("timing")

    def test_seconds_are_summed_and_the_wall_is_the_slowest_shards(self):
        self.assertEqual(self.timing(shard("pass", tested=1, total=1, timing=self.A),
                                     shard("pass", tested=3, total=3, timing=self.B)), {
            "mutant_build_s": 2.5, "mutant_test_s": 4.5, "listing_s": 3.25, "wall_s": 6.5, "avg_s_per_mutant": 1.75,
            "shards": [{"shard": "0/2", "wall_s": 4.0}, {"shard": "1/2", "wall_s": 6.5}]})

    def test_a_shard_that_tested_nothing_counts_as_no_mutant_time_but_its_listing_and_wall_are_not_known(self):
        self.assertEqual(self.timing(shard("pass", tested=2, total=2, timing=self.A), shard("pass", tested=0, total=0)), {
            "mutant_build_s": 1.0, "mutant_test_s": 2.0, "avg_s_per_mutant": 1.5,
            "shards": [{"shard": "0/2", "wall_s": 4.0}]})

    def test_a_shard_that_tested_mutants_and_reports_no_seconds_for_them_drops_only_those_sums(self):
        for tested in (1, 2):
            got = self.timing(shard("pass", tested=2, total=2, timing=self.A),
                              shard("pass", tested=tested, total=tested, timing={"wall_s": 1.0, "listing_s": 1.0}))
            self.assertEqual((got["listing_s"], got["wall_s"]), (4.0, 4.0))
            self.assertEqual({"mutant_build_s", "mutant_test_s", "avg_s_per_mutant"} & set(got), set(), tested)

    def test_seconds_that_are_not_a_number_are_not_summed(self):
        got = self.timing(shard("pass", tested=1, total=1, timing=dict(self.A, listing_s="3", wall_s=True)),
                          shard("pass", tested=1, total=1, timing=self.B))
        self.assertEqual(sorted(got), ["avg_s_per_mutant", "mutant_build_s", "mutant_test_s", "shards"])

    def test_a_shard_with_no_result_drops_every_sum(self):
        env = merge.combine_shards(BASE, HEAD, 2, {0: shard("pass", tested=1, total=1, timing=self.A), 1: None}, {})
        self.assertEqual(env["checks"]["R3"]["timing"], {"shards": [{"shard": "0/2", "wall_s": 4.0}]})

    def test_no_tested_count_gives_no_average(self):
        got = self.timing(shard("pass", timing=self.A), shard("pass", timing=self.B))
        self.assertNotIn("avg_s_per_mutant", got)
        self.assertEqual(got["mutant_test_s"], 4.5)


class TestShardFields(unittest.TestCase):
    """The shard an envelope says it ran as, against the slot it was given in."""

    def problems(self, *fields):
        shards = {k: dict(shard("pass"), shard=f) for k, f in enumerate(fields)}
        return merge.shard_problems(BASE, HEAD, len(fields), shards)

    def test_the_smallest_shard_field_is_one_shard_of_one_mutant(self):
        self.assertEqual(self.problems({"k": 0, "n": 1, "max_mutants": 1}), [])

    def test_a_field_of_no_shard_or_no_mutant_or_short_of_a_number_is_malformed(self):
        for bad in ({"k": 0, "n": 0, "max_mutants": 1}, {"k": 0, "n": 1, "max_mutants": 0}, {"n": 1, "max_mutants": 1},
                    {"k": 0, "max_mutants": 1}, {"k": 0, "n": 1}, {"k": -1, "n": 1, "max_mutants": 1}, None, []):
            self.assertEqual(self.problems(bad), ["--envelope 0: malformed shard " + json.dumps(bad)])


class TestJobEntries(unittest.TestCase):
    """Each job's entries reach the merged result only for the checks it owns, its CI ones, and R0's where it ran it."""

    def ids(self, job, env):
        return [e["id"] for e in merge.merge({"r2": job_env({}), job: env}, {})["entries"]]

    def test_a_job_keeps_its_own_checks_and_ci_entries_and_r0s_only_when_it_ran_r0(self):
        entries = [{"id": f"{c}-1", "check": c, "class": "env", "severity": "fail", "file": "", "line": 0, "problem": "p",
                    "hint": "h", "forbidden": "f"} for c in ("CI", "D", "R0", "R1", "R2", "R3", "R4")]
        with_r0 = job_env({"R0": {"status": "pass", "note": "run"}}, entries)
        self.assertEqual(self.ids("red", job_env({}, entries)), ["CI-1", "R1-1", "R4-1"])
        self.assertEqual(self.ids("red", with_r0), ["CI-1", "R0-1", "R1-1", "R4-1"])
        self.assertEqual(self.ids("mutants", with_r0), ["CI-1", "R0-1", "R3-1"])
        self.assertEqual(self.ids("drift", with_r0), ["CI-1", "D-1"])


class TestNoJob(unittest.TestCase):
    def test_no_job_with_a_result_is_an_error_that_says_so(self):
        with self.assertRaises(ValueError) as e:
            merge.merge({"r2": None}, {})
        self.assertEqual(str(e.exception), "merge needs at least one envelope")


if __name__ == "__main__":
    unittest.main()
