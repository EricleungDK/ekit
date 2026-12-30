"""#341: a shard given the baseline's stats and all its mutated files does not have mutmut list the mutants again: their
`.meta` files name them, and mutmut's run of the shard's own mutants does the rest of a listing anyway (it copies the
sources and collects the tests). Whatever did not come, or does not read, is listed as before."""
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, mutated_files
from test_mutmut_run import ADD1, SUB1, SUB2
from test_r3_stats import LIST_S, STATS_S, Handoff, StatsMutmut

STATUSES = {ADD1: "killed", SUB1: "killed", SUB2: "survived"}
SUB = "calc.x_sub__mutmut_*"  # the filter of the one function the diff touches
CODES = {"killed": 1, "survived": 0}
KINDS = ("", ".meta", ".spans")


def meta(codes):
    """a .meta as mutmut 3.8.1 writes it"""
    return {"exit_code_by_key": codes, "hash_by_function_name": {}, "type_check_error_by_key": {},
            "durations_by_key": {}, "estimated_durations_by_key": {}}


class Listing(StatsMutmut):
    """StatsMutmut that writes the files mutmut lists its mutants from. metas: {file: what its .meta holds after a
    listing} in place of calc.py's own mutants; a file whose value is None gets none of the three. suite: what the suite
    does in the checkout, called with its folder."""

    def __init__(self, statuses, metas=None, suite=lambda cwd: None, **kw):
        super().__init__(statuses, **kw)
        self.suite = suite
        self.metas = {"calc.py": meta(dict.fromkeys(statuses)), **(metas or {})}

    def __call__(self, argv, cwd, timeout):
        got = super().__call__(argv, cwd, timeout)
        if argv[1:2] == ["run"]:
            self.suite(cwd)
            for name, holds in self.metas.items():
                if holds is not None:
                    self.write(os.path.join(cwd, "mutants", name), holds)
        return got

    def write(self, copy, holds):
        if self.ran and "exit_code_by_key" in holds:
            holds = meta({n: CODES[self.mutants[n]] if n in self.ran else None for n in holds["exit_code_by_key"]})
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        for i, (kind, text) in enumerate(zip(KINDS, ("mutated", json.dumps(holds), "{}"))):
            with open(copy + kind, "w") as f:
                f.write(text)
            os.utime(copy + kind, ns=(10 ** 18 + i, 10 ** 18 + i))


class Shard(Handoff):
    def given(self, shard="0/1", baseline=None, budget_min=10, **kw):
        """(the shard's mutmut, its R3 check, its entries), with what a baseline left in the stats dir"""
        self.baseline_cli(Listing(STATUSES, mark="baseline", **(baseline or {})))
        fake = Listing(STATUSES, **kw)
        env, _ = self.mutants_cli(fake, budget_min, "--shard", shard, "--stats-in", self.stats)
        return fake, env["checks"]["R3"], env["entries"]

    def lists(self, **kw):
        """the shard lists first, and finds what a shard with nothing handed over finds"""
        fake, r3, entries = self.given(**kw)
        self.assertEqual(fake.runs, [[mutants.LIST_ONLY], [SUB]])
        self.assertGreaterEqual(r3["timing"]["listing_s"], LIST_S)
        self.same(r3, entries)

    def same(self, r3, entries):
        want = self.shard(Listing(STATUSES))
        self.assertEqual(entries, want["entries"])
        self.assertEqual([r3[k] for k in ("status", "tested", "total")],
                         [want["checks"]["R3"][k] for k in ("status", "tested", "total")])
        self.assertEqual((r3["status"], r3["tested"], r3["total"]), ("fail", 2, 2))

    def test_mutmut_runs_once_for_the_shards_own_mutants(self):
        fake, r3, entries = self.given()
        self.assertEqual((fake.runs, fake.stats_runs, fake.loaded), ([[SUB]], 0, ["baseline"]))
        self.assertEqual(r3["timing"]["listing_s"], 0)
        self.assertIn("; 1 in functions the diff does not touch: not run; stats from the baseline (no stats run here)",
                      r3["note"])
        self.same(r3, entries)

    def test_each_shard_names_its_own_mutants(self):
        for shard, own in (("0/2", [[SUB1]]), ("1/2", [[SUB2]]), ("2/3", [])):
            with self.subTest(shard=shard):
                fake, r3, _ = self.given(shard=shard)
                self.assertEqual((fake.runs, r3["tested"]), (own, len(own)))
                self.assertEqual(r3["timing"]["listing_s"], 0)

    def test_a_shard_without_the_baselines_stats_lists(self):
        fake = Listing(STATUSES)
        r3 = self.shard(fake)["checks"]["R3"]
        self.assertEqual((fake.runs, r3["timing"]["listing_s"]), ([[mutants.LIST_ONLY], [SUB]], STATS_S + LIST_S))
        self.lists(env="another python\n")

    def test_a_shard_lists_when_the_baselines_files_do_not_say_the_mutants(self):
        good = meta(dict.fromkeys(STATUSES))
        for what, holds in {"no file": None, "another shape": dict(good, more={}), "no mutant": meta({}),
                            "no exit code": meta({SUB1: "killed"})}.items():
            with self.subTest(what):
                self.lists(baseline={"metas": {"calc.py": holds}})

    def test_a_shard_lists_when_one_changed_file_did_not_come(self):
        self.head_files({"other.py": "def other():\n    return 1\n"})
        there = {"metas": {"other.py": meta({"other.x_other__mutmut_1": None})}}
        self.assertEqual(self.given(baseline=there)[0].runs, [[SUB, "other.x_other__mutmut_*"]])
        self.assertEqual(self.given(baseline={"metas": {"other.py": None}})[0].runs[0], [mutants.LIST_ONLY])

    def test_a_shard_lists_with_another_mutmut(self):
        self.lists(baseline={"version": "mutmut, version 3.8.2"}, version="mutmut, version 3.8.2")

    def test_a_shard_lists_for_another_merge_base(self):
        self.given()
        key = os.path.join(self.stats, mutants.STATS_KEY)
        with open(key) as f:
            theirs = json.load(f)
        with open(key, "w") as f:
            json.dump({**theirs, "merge_base": "another"}, f)
        fake = Listing(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual((fake.runs, fake.stats_runs), ([[mutants.LIST_ONLY], [SUB]], 0))

    def test_a_shard_lists_in_a_repo_with_a_mutants_folder_of_its_own(self):
        self.head_files({"mutants/notes.txt": "ours\n"})
        self.lists()

    def test_a_shard_lists_when_the_suite_writes_into_the_checkout(self):
        # a conftest that makes a data file, or the source itself: mutmut's next run copies the one and mutates the other
        self.head_files({"pkg/data.txt": "a", "pkg/mutants/data.txt": "a"})

        def put(name, text="b"):
            def suite(cwd):
                with open(os.path.join(cwd, name), "w") as f:
                    f.write(text)
            return suite
        for what, suite in {"a new file": put("new.txt"), "one in a folder": put("pkg/new.txt"),
                            "another text of one size": put("pkg/data.txt"), "a folder named mutants": put("pkg/mutants/new"),
                            "a new folder": lambda cwd: os.makedirs(os.path.join(cwd, "pkg", "new"), exist_ok=True),
                            "a file gone": lambda cwd: os.path.exists(os.path.join(cwd, "pkg/data.txt")) and
                            os.remove(os.path.join(cwd, "pkg/data.txt"))}.items():
            with self.subTest(what):
                self.lists(baseline={"suite": suite})
        for name in ("mutants/new.txt", "pkg/__pycache__/new.pyc"):  # python's bytecode changes no result
            def suite(cwd, name=name):
                os.makedirs(os.path.dirname(os.path.join(cwd, name)), exist_ok=True)
                put(name)(cwd)
            self.assertEqual(self.given(baseline={"suite": suite})[0].runs, [[SUB]])

    def test_the_checkout_is_the_whole_repo_and_may_hold_a_dead_link(self):
        self.head_files({"app/calc.py": "def sub(a, b):\n    return a - b\n", "app/pyproject.toml": "",
                         "outside.txt": "a"})
        os.symlink("nowhere", os.path.join(self.repo, "app", "dead"))
        self.head_files({})
        in_app = {"metas": {"calc.py": meta({SUB1: None})}}

        def outside(cwd):
            with open(os.path.join(cwd, "..", "outside.txt"), "w") as f:
                f.write("b")
        for suite, runs in ((lambda cwd: None, 1), (outside, 2)):
            self.baseline_cli(Listing(STATUSES, suite=suite, **in_app), "--project-dir", "app")
            fake = Listing(STATUSES, **in_app)
            self.shard(fake, "--stats-in", self.stats, "--project-dir", "app")
            self.assertEqual(len(fake.runs), runs)

    def test_a_shard_lists_when_a_file_goes_away_while_the_baseline_looks(self):
        lstat = os.lstat

        def gone(path, **kw):
            if os.path.basename(path) == "calc.py" and not kw:
                raise FileNotFoundError(path)
            return lstat(path, **kw)
        # as it looks the second time: the first look is over when the suite runs
        self.addCleanup(setattr, mutated_files.os, "lstat", lstat)
        self.baseline_cli(Listing(STATUSES, suite=lambda cwd: setattr(mutated_files.os, "lstat", gone)))
        mutated_files.os.lstat = lstat
        fake = Listing(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.runs, [[mutants.LIST_ONLY], [SUB]])

    def test_a_key_of_an_older_baseline_has_the_shard_list(self):
        self.given()
        path = os.path.join(self.stats, mutants.STATS_KEY)
        with open(path) as f:
            key = json.load(f)
        self.assertIs(key.pop("untouched"), True)
        with open(path, "w") as f:
            json.dump(key, f)
        fake = Listing(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.runs, [[mutants.LIST_ONLY], [SUB]])

    def test_a_clean_run_that_fails_has_its_one_retry(self):
        fake, r3, _ = self.given(fail_run=1, flaky=True)
        self.assertEqual((fake.runs, r3["status"]), ([[SUB], [SUB]], "fail"))
        self.assertTrue(r3["note"].endswith("; the mutants run's clean run failed (tests/test_calc.py::test_sub), its "
                                            "retry passed"), r3["note"])
        fake, r3, entries = self.given(fail_run=1)
        self.assertEqual((fake.runs, r3["note"].split("; ")[0]), ([[SUB], [SUB]], "baseline tests fail at head: mutants "
                                                                                  "not run"))
        self.assertEqual([e["problem"] for e in entries], ["baseline tests fail at head: mutants not run (shard 0/1; "
                                                           "failing test: tests/test_calc.py::test_sub)"])

    def test_a_run_the_budget_cuts_is_partial(self):
        fake = Listing(STATUSES)
        fake.costs["run"] = 100
        self.baseline_cli(Listing(STATUSES))
        r3 = self.mutants_cli(fake, 1, "--shard", "0/1", "--stats-in", self.stats)[0]["checks"]["R3"]
        self.assertEqual((fake.runs, fake.budgets), ([[SUB]], [60]))
        self.assertEqual((r3["status"], r3["tested"], r3["total"]), ("partial", 1, 2))


class Answered(Handoff):
    def test_what_answers_the_listing_starts_mutmut_as_the_runner_does(self):
        # `real`: mutmut then runs with a time limit for each test of a mutant (#307)
        asked = []

        def runner(argv, cwd, limit):
            asked.append((argv, cwd, limit))
            return 0, "ran"
        self.baseline_cli(Listing(STATUSES))
        with tempfile.TemporaryDirectory() as crate:
            with open(os.path.join(self.stats, mutants.STATS_KEY)) as f:
                key = json.load(f)
            with open(os.path.join(crate, "calc.py"), "w"):
                pass
            mutated_files.unpack(crate, ["calc.py"], key["mutated"])
            for real in (True, False, None):
                if real is not None:
                    runner.real = real
                elif hasattr(runner, "real"):
                    del runner.real
                run = {"note": mutants.stats_note(None)}
                got = mutants._answered(runner, run, self.stats, crate, ["calc.py"], "mutmut, version 3.8.1")
                self.assertEqual((got.real, run["unproved"]), (real, True))
                self.assertEqual(got(["m", "run", mutants.LIST_ONLY], "c", 5), (1, mutants.NO_MATCH))
                self.assertEqual((got(["m", "run", SUB], "c", 5), asked.pop()), ((0, "ran"), (["m", "run", SUB], "c", 5)))
            self.assertEqual(asked, [])


class OrGone(unittest.TestCase):
    """_or_gone: what the end of a shard's own `mutmut run` says of whether mutmut starts"""

    def asked(self, rc, text, missing=False, **run):
        """(whether mutmut was asked to be sure, or None when not at all; the answer; run)"""
        sures = []

        class Ask:
            def missing(self, sure):
                sures.append(sure)
                return missing
        got = mutants._or_gone(Ask(), "gone", run, rc, text, "stop")
        return (sures or [None])[0], got, run

    def test_a_run_that_shows_it_is_not_asked_for_sure(self):
        for rc, text in ((0, f"x\n{mutants.MUTATING}\ny"), ("timeout", mutants.MUTATING), (1, mutants.EARLY),
                         (1, "Failed to run clean test"), (1, mutants.NO_MATCH)):
            self.assertEqual(self.asked(rc, text, unproved=True), (False, "stop", {"unproved": True}))
        for rc, text in ((0, "done"), ("timeout", ""), (None, "no such file"), (1, "Traceback")):
            self.assertEqual(self.asked(rc, text, unproved=True), (True, "stop", {"unproved": True}))

    def test_a_mutmut_that_is_missing_leaves_nothing_of_the_run(self):
        self.assertEqual(self.asked(1, "Traceback", missing=True, unproved=True, note="n"), (True, "gone", {}))

    def test_a_mutmut_that_listed_is_not_asked(self):
        self.assertEqual(self.asked(1, "Traceback", missing=True, note="n"), (None, "stop", {"note": "n"}))


if __name__ == "__main__":
    unittest.main()
