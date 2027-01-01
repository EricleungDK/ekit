"""#130: an R3 shard (python) runs no stats run of its own. The baseline step keeps mutmut's stats (which tests reach which
function, each test's time) with a key of what they are valid for (`baseline --stats-out DIR`); a shard given them
(`mutants --stats-in DIR`) puts them where mutmut 3.8.1 loads them, so mutmut runs no stats run of its own. A shard with
no usable stats runs its own, as before, and its note says why; it never runs a mutant against stale stats.

The engine's command line in this process (`_kit.run_cli`); mutmut is test_r3_unconfirmed's timed fake, which keeps its
stats as mutmut 3.8.1 does (stats.py load_stats, __main__.py collect_or_load_stats): `run` loads
`mutants/mutmut-stats.json` when it is there, failing as mutmut does on a file of another shape (a missing key, a key
of the wrong type, a key left over), and otherwise first runs the whole suite (STATS_S seconds on the clock) and saves
the file in the shape mutmut writes. The repo is DiffOfSub's (its diff changes `sub`: SUB1 and SUB2)."""
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import _kit
import test_r3_local
from scripts.mech_review import comment, mutants
from test_mutmut_run import ADD1, SUB1, SUB2, git
from test_r3_unconfirmed import Cli, Clock, Timed

STATS_S, LIST_S = 400, 6  # mutmut's stats run (the whole suite, traced); the rest of its listing step
ENV = "3.13.0 (main) [GCC]\npytest==9.2.0\nmutmut==3.8.1\n"  # what the engine's probe of the suite's python prints


def mutmut_stats(mark):
    """a stats file as mutmut 3.8.1's save_stats writes it; mark (in git_commit) tells whose run wrote it"""
    return {"tests_by_mangled_function_name": {"calc.x_sub": ["tests/test_calc.py::test_sub"]},
            "duration_by_test": {"tests/test_calc.py::test_sub": 1.0}, "stats_time": 0.5,
            "function_hashes": {"calc.x_sub": "abc"}, "function_dependencies": {},
            "config_fingerprint": {"test_execution": "e"}, "watched_file_hashes": {"pyproject.toml": "f"},
            "git_commit": mark}


def mutmut_loads(data):
    """mutmut 3.8.1's stats.load_stats on this document: it pops the keys it knows (two of them required, one
    iterated as a table of lists), then asserts nothing is left. Raises as mutmut does."""
    for k, v in data.pop("tests_by_mangled_function_name").items():
        set(v)
    durations, stats_time = data.pop("duration_by_test"), data.pop("stats_time")
    for v in durations.values():
        math.ceil(v)  # its per-mutant CPU limit: OverflowError on Infinity, ValueError on NaN
    math.ceil((sum(durations.values()) + 1.0) * 15.0 * 2)  # the limit of a function every test reaches
    for k in ("function_hashes", "config_fingerprint", "watched_file_hashes", "git_commit"):
        data.pop(k, None)
    for k, v in data.pop("function_dependencies", {}).items():
        set(v)
    assert not data, data
    return durations, stats_time


class StatsMutmut(Timed):
    """Timed, keeping mutmut's stats file: a `run` with no readable mutants/mutmut-stats.json first runs the stats
    (stats_runs counts them) and saves the file; the baseline's suite run writes its JUnit time."""

    def __init__(self, statuses, version="mutmut, version 3.8.1", mark="shard", env=ENV, env_rc=0, **kw):
        super().__init__(statuses, Clock(), {"list": LIST_S, "run": 1, "suite": 1, "targeted": 1}, **kw)
        self.version, self.mark, self.env, self.env_rc, self.stats_runs, self.loaded = version, mark, env, env_rc, 0, []
        self.probes = []

    def stats_file(self, cwd):
        return os.path.join(cwd, "mutants", "mutmut-stats.json")

    def load(self, cwd):
        """True: loaded; False: no file, or not JSON (a BOM too: mutmut reads it as UTF-8 text); an exception:
        mutmut's own crash on the file (one that is not UTF-8 among them)"""
        try:
            with open(self.stats_file(cwd), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return False
        mark = data.get("git_commit") if isinstance(data, dict) else None
        mutmut_loads(data)
        self.loaded.append(mark)
        return True

    def __call__(self, argv, cwd, timeout):
        if argv[1:] == ["--version"]:
            return 0, self.version
        if "-c" in argv:  # the engine's probe of the python mutmut runs the tests in
            self.probes.append(argv[:argv.index("-c")])
            return self.env_rc, self.env
        if argv[0] == "python3" and argv[-1].startswith("--junit-xml="):  # the baseline's suite run
            with open(argv[-1].split("=", 1)[1], "w") as f:
                f.write('<testsuites><testsuite time="1.0"/></testsuites>')
            return 0, "3 passed"
        if argv[1] == "run":
            try:
                loaded = self.load(cwd)
            except Exception as e:  # mutmut's traceback: the run ends with 1
                self.runs.append(argv[2:])
                return 1, f"Traceback (most recent call last):\n{type(e).__name__}: {e}\n"
            # no test reaches any mutant: mutmut stops before it saves its stats (run_stats_collection)
            early = self.early_run == len(self.runs) + 1
            if not loaded:
                self.stats_runs += 1
                self.clock.now += STATS_S
                if not early:
                    os.makedirs(os.path.join(cwd, "mutants"), exist_ok=True)
                    with open(self.stats_file(cwd), "w") as f:
                        json.dump(mutmut_stats(self.mark), f)
        return super().__call__(argv, cwd, timeout)


class Handoff(Cli):
    def setUp(self):
        super().setUp()
        side = tempfile.TemporaryDirectory()  # outside the repo
        self.addCleanup(side.cleanup)
        self.stats = os.path.join(side.name, "stats")

    def baseline_cli(self, fake, *extra):
        with mock.patch.object(mutants, "default_runner", lambda: fake), \
                mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=fake.clock.monotonic)):
            r = _kit.run_cli(["baseline", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack",
                              "python", "--test-paths", "tests/**", "--shards", "2", "--stats-out", self.stats, *extra])
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def shard(self, fake, *extra, budget_min=10):
        return self.mutants_cli(fake, budget_min, "--shard", "0/1", *extra)[0]


STATUSES = {SUB1: "killed", SUB2: "survived"}


class TestShardUsesTheBaselinesStats(Handoff):
    def test_a_shard_given_the_baselines_stats_runs_no_stats_run_of_its_own(self):
        base = StatsMutmut(STATUSES)
        self.baseline_cli(base)
        self.assertEqual(base.stats_runs, 1)  # the baseline's own listing
        fake = StatsMutmut(STATUSES)
        env = self.shard(fake, "--stats-in", self.stats)
        r3 = env["checks"]["R3"]
        self.assertEqual(fake.stats_runs, 0)
        self.assertEqual(r3["timing"]["listing_s"], LIST_S)
        self.assertTrue(r3["note"].endswith("; stats from the baseline (no stats run here)"), r3["note"])

    def test_a_shard_whose_clean_run_fails_once_still_uses_the_baselines_stats(self):
        # #155: before each `mutmut run` the engine removes pytest's record of failed tests, beside the stats in mutants/
        self.baseline_cli(StatsMutmut(STATUSES))
        fake = StatsMutmut(STATUSES, fail_run=1, flaky=True)
        r3 = self.shard(fake, "--stats-in", self.stats)["checks"]["R3"]
        self.assertEqual((fake.stats_runs, fake.loaded, r3["status"]), (0, ["shard"] * 3, "fail"))  # SUB2 survives
        self.assertTrue(r3["note"].endswith("; stats from the baseline (no stats run here); the listing's clean run "
                                            "failed (tests/test_calc.py::test_sub), its retry passed"), r3["note"])

    def test_the_key_names_what_the_stats_are_valid_for(self):
        self.baseline_cli(StatsMutmut(STATUSES))
        with open(os.path.join(self.stats, mutants.STATS_KEY)) as f:
            key = json.load(f)
        head = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
        config = key.pop("config")
        self.assertEqual(key, {"format": 1, "head": head.strip(), "project_dir": ".", "mutmut": "mutmut, version 3.8.1",
                               "python": hashlib.sha256(ENV.encode()).hexdigest(),
                               "environ": {v: None for v in mutants.ENV_VARS}})
        self.assertRegex(config, r"^[0-9a-f]{64}$")  # sha256 of the worktree's pyproject.toml, the [tool.mutmut] table in it
        with open(os.path.join(self.stats, mutants.STATS_FILE)) as f:
            self.assertEqual(json.load(f), mutmut_stats("shard"))  # the file the baseline's mutmut wrote, as it wrote it

    def test_only_the_first_line_of_mutmuts_version_is_in_the_key(self):
        # a warning under the version line (a deprecation, a config note) differs between machines; the version does not
        self.baseline_cli(StatsMutmut(STATUSES, version="mutmut, version 3.8.1\nwarning: one"))
        fake = StatsMutmut(STATUSES, version="mutmut, version 3.8.1\nwarning: another")
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.stats_runs, 0)

    def test_the_listing_time_drops_by_more_than_half(self):
        # #130 criterion 1: the stats run is the fixed cost of a shard (418-465 s on CI), the rest of the listing is not
        self.baseline_cli(StatsMutmut(STATUSES))
        own = self.shard(StatsMutmut(STATUSES))["checks"]["R3"]["timing"]["listing_s"]
        handed = self.shard(StatsMutmut(STATUSES), "--stats-in", self.stats)["checks"]["R3"]["timing"]
        self.assertEqual((own, handed["listing_s"]), (STATS_S + LIST_S, LIST_S))
        self.assertLessEqual(handed["listing_s"], own / 2)

    def test_the_same_mutants_get_the_same_verdicts_with_and_without_the_handoff(self):
        # #130 criterion 2: caught stays caught, MISSED stays MISSED (SUB2 survives the whole suite too)
        self.baseline_cli(StatsMutmut(STATUSES))
        own = self.shard(StatsMutmut(STATUSES))
        handed = self.shard(StatsMutmut(STATUSES), "--stats-in", self.stats)

        def verdict(env):
            r3 = env["checks"]["R3"]
            return (r3["status"], r3["tested"], r3["total"],
                    [(e["id"], e["severity"], e["file"], e["line"], e["problem"]) for e in env["entries"]])
        self.assertEqual(verdict(handed), verdict(own))
        self.assertEqual(verdict(own)[:3], ("fail", 2, 2))
        self.assertEqual([p for *_, p in verdict(own)[3]], ["MISSED mutant calc.py:7: return c -> return None"])


class TestFlags(Handoff):
    def test_an_empty_or_unusable_dir_is_a_usage_error(self):
        afile = os.path.join(os.path.dirname(self.stats), "a-file")
        with open(afile, "w") as f:
            f.write("x")
        dangling = os.path.join(os.path.dirname(self.stats), "dangling")
        os.symlink(os.path.join(os.path.dirname(self.stats), "nowhere"), dangling)
        for argv, said in ((["baseline", "--stats-out", ""], "--stats-out: want a directory path"),
                           (["baseline", "--stats-out", dangling], "--stats-out: want a directory path"),
                           (["baseline", "--stats-out", afile], "--stats-out: want a directory path"),
                           (["mutants", "--stats-in", ""], "--stats-in: want a directory path"),
                           (["mutants", "--stats-in", afile], "--stats-in: want a directory path")):
            r = _kit.run_cli(argv + ["--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python"])
            self.assertEqual((r.returncode, r.stdout), (2, ""), argv)
            self.assertIn(said, r.stderr)

    def test_each_flag_belongs_to_its_own_step(self):
        for argv, said in ((["mutants", "--stats-out", "d"], "--stats-out applies to baseline only"),
                           (["baseline", "--stats-in", "d"], "--stats-in applies to mutants only"),
                           (["red", "--stats-in", "d"], "--stats-in applies to mutants only")):
            r = _kit.run_cli(argv + ["--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python"])
            self.assertEqual(r.returncode, 2, argv)
            self.assertIn(said, r.stderr)

    def test_without_the_flag_a_shard_runs_and_reads_as_before(self):
        fake = StatsMutmut(STATUSES)
        r3 = self.shard(fake)["checks"]["R3"]
        self.assertEqual(fake.stats_runs, 1)
        self.assertNotIn("stats", r3["note"])


class TestShardFallsBack(Handoff):
    """#130 criterion 3: a shard with no usable stats runs its own stats run first, names why, and never loads the
    baseline's."""

    def fallback(self, why, fake=None):
        fake = fake or StatsMutmut(STATUSES)
        env = self.shard(fake, "--stats-in", self.stats)
        r3 = env["checks"]["R3"]
        self.assertEqual(fake.stats_runs, 1)
        self.assertNotIn("baseline", fake.loaded)  # what mutmut loaded is its own stats run's, never the baseline's
        self.assertTrue(r3["note"].endswith(f"; own stats run: the baseline's stats are {why}"), r3["note"])
        self.assertEqual(r3["timing"]["listing_s"], STATS_S + LIST_S)
        return env

    def baseline(self):
        self.baseline_cli(StatsMutmut(STATUSES, mark="baseline"))

    def edit_key(self, **fields):
        path = os.path.join(self.stats, mutants.STATS_KEY)
        with open(path) as f:
            key = json.load(f)
        key.update(fields)
        with open(path, "w") as f:
            json.dump(key, f)

    def test_no_stats_dir_is_missing(self):
        self.fallback("missing")

    def test_a_baseline_whose_listing_stopped_early_hands_over_none_and_still_reads(self):
        # no test reaches any mutant: mutmut stops before it saves its stats; the baseline is a result all the same
        env = self.baseline_cli(StatsMutmut(STATUSES, mark="baseline", early_run=1))
        self.assertEqual(sorted(os.listdir(self.stats)), [])
        self.assertTrue(env["run"], env["checks"]["R3"])
        self.fallback("missing")

    def test_stats_mutmut_would_not_load_are_unreadable(self):
        # each would crash mutmut 3.8.1's load_stats (KeyError, AttributeError, its leftover-key assert, TypeError)
        good = mutmut_stats("baseline")
        docs = [{k: v for k, v in good.items() if k != "duration_by_test"},
                {k: v for k, v in good.items() if k != "stats_time"},
                dict(good, tests_by_mangled_function_name=[]),
                dict(good, tests_by_mangled_function_name={"calc.x_sub": 3}),
                dict(good, duration_by_test={"t": "1.0"}),
                dict(good, stats_time="0.5"),
                dict(good, function_dependencies=[]),
                dict(good, by="baseline"),
                ["tests_by_mangled_function_name"],
                "tests_by_mangled_function_name"]
        for doc in docs:
            with self.subTest(doc=doc):
                self.baseline()
                with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
                    json.dump(doc, f)
                self.fallback("unreadable")

    def test_stats_with_only_the_keys_mutmut_needs_are_used(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
            json.dump({"tests_by_mangled_function_name": {}, "duration_by_test": {}, "stats_time": None}, f)
        fake = StatsMutmut(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.stats_runs, 0)

    def test_stats_of_another_python_environment_are_stale(self):
        self.baseline()
        self.fallback("for another python environment", StatsMutmut(STATUSES, env=ENV.replace("9.2.0", "9.1.1")))

    def test_stats_under_other_test_environment_variables_are_stale(self):
        self.baseline()
        for var, value in (("PYTEST_ADDOPTS", "-p no:xdist"), ("PYTEST_PLUGINS", "myplugin"),
                           ("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1"), ("PYTHONHASHSEED", "0"), ("PYTHONPATH", "lib")):
            with self.subTest(var=var), mock.patch.dict(os.environ, {var: value}):
                self.fallback("for other test environment variables")

    def test_stats_in_a_bad_encoding_or_with_non_finite_numbers_are_unreadable(self):
        # mutmut 3.8.1 reads its file as UTF-8 text: UTF-16 crashes it, a BOM makes it run its own stats silently;
        # Infinity or NaN in a duration passes json and crashes its per-mutant CPU limit (math.ceil)
        good = json.dumps(mutmut_stats("baseline"))
        raws = [good.encode("utf-16"), b"\xef\xbb\xbf" + good.encode(),
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={"t": float("inf")})).encode(),
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={"t": float("nan")})).encode(),
                json.dumps(dict(mutmut_stats("baseline"), stats_time=float("-inf"))).encode(),
                good.replace('"stats_time": 0.5', '"stats_time": 1e400').encode(),
                # finite, but mutmut's CPU limit ceil((tests' seconds + 1.0) * 15.0 * 2) overflows
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={"t": 1e308})).encode(),
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={"t": 1e307})).encode(),  # 15x fits, 30x not
                # a JSON integer is a python int: one too large for a float, as a duration or as stats_time
                good.replace('{"tests/test_calc.py::test_sub": 1.0}', '{"tests/test_calc.py::test_sub": 1' + '0' * 400 + '}').encode(),
                good.replace('"stats_time": 0.5', '"stats_time": 1' + '0' * 400).encode(),
                # integers each fit a float, their sum does not
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={f"t{i}": 10 ** 307 for i in range(30)})).encode(),
                json.dumps(dict(mutmut_stats("baseline"), duration_by_test={f"t{i}": 1e307 for i in range(20)})).encode()]
        for raw in raws:
            with self.subTest(raw=raw[:40]):
                self.baseline()
                with open(os.path.join(self.stats, mutants.STATS_FILE), "wb") as f:
                    f.write(raw)
                self.fallback("unreadable")

    def test_a_list_or_a_string_that_names_the_required_keys_is_unreadable(self):
        names = ["tests_by_mangled_function_name", "duration_by_test", "stats_time"]
        for doc in (names, " ".join(names)):
            with self.subTest(doc=doc):
                self.baseline()
                with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
                    json.dump(doc, f)
                self.fallback("unreadable")

    def test_a_duration_too_large_for_a_float_is_unreadable_not_a_crash(self):
        key = {"format": 1, "head": "h"}
        src, crate = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(lambda: [shutil.rmtree(d) for d in (src, crate)])
        with open(os.path.join(src, mutants.STATS_KEY), "w") as f:
            json.dump(key, f)
        with open(os.path.join(src, mutants.STATS_FILE), "w") as f:
            json.dump(dict(mutmut_stats("baseline"), duration_by_test={"t": int("1" + "0" * 400)}), f)
        self.assertEqual(mutants.load_stats(src, crate, key), "unreadable")
        self.assertFalse(os.path.exists(os.path.join(crate, "mutants", mutants.STATS_FILE)))

    def test_long_but_ordinary_durations_are_used(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
            json.dump(dict(mutmut_stats("baseline"), duration_by_test={f"t{i}": 3600.5 for i in range(1000)}), f)
        fake = StatsMutmut(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.stats_runs, 0)

    def test_a_null_git_commit_is_what_mutmut_writes_without_git(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
            json.dump(mutmut_stats(None), f)
        fake = StatsMutmut(STATUSES)
        self.shard(fake, "--stats-in", self.stats)
        self.assertEqual(fake.stats_runs, 0)

    def test_a_baseline_that_cannot_probe_its_python_hands_over_none(self):
        self.baseline_cli(StatsMutmut(STATUSES, mark="baseline", env_rc=1))
        self.assertEqual(sorted(os.listdir(self.stats)), [])

    def test_a_shard_that_cannot_probe_its_python_runs_its_own_stats(self):
        # the same failed probe on both sides: an unknown python matches nothing, not even another unknown one
        self.baseline()
        self.edit_key(python=None)
        self.fallback("for another python environment", StatsMutmut(STATUSES, env_rc=1))

    def test_the_probe_asks_the_python_of_the_mutmut_script(self):
        side = os.path.dirname(self.stats)
        script = os.path.join(side, "mutmut")
        with open(script, "w") as f:
            f.write("#!/opt/venv/bin/python3.12 -I\nimport mutmut\n")
        os.chmod(script, 0o755)
        base = StatsMutmut(STATUSES)
        self.baseline_cli(base, "--mutants-cmd", script)
        fake = StatsMutmut(STATUSES)
        self.shard(fake, "--stats-in", self.stats, "--mutants-cmd", script)
        self.assertEqual((base.probes, fake.probes), ([["/opt/venv/bin/python3.12", "-I"]],) * 2)
        self.assertEqual(fake.stats_runs, 0)

    def test_a_mutmut_that_is_no_python_script_is_probed_through_python3(self):
        side = os.path.dirname(self.stats)
        binary = os.path.join(side, "mutmut-bin")
        with open(binary, "wb") as f:
            f.write(b"\x7fELF\x02\x01")
        for cmd in (binary, os.path.join(side, "not-there")):
            with self.subTest(cmd=cmd):
                base = StatsMutmut(STATUSES)
                self.baseline_cli(base, "--mutants-cmd", cmd)
                self.assertEqual(base.probes, [["python3"]])

    def test_a_mutmut_found_on_path_is_probed_through_its_own_python(self):
        # CI and r3-local name no --mutants-cmd: `mutmut` is found on PATH, in a venv whose python is not python3's
        bindir = os.path.join(os.path.dirname(self.stats), "venv-bin")
        os.mkdir(bindir)
        with open(os.path.join(bindir, "mutmut"), "w") as f:
            f.write("#!/opt/other/bin/python3.11\nimport mutmut\n")
        os.chmod(os.path.join(bindir, "mutmut"), 0o755)
        base = StatsMutmut(STATUSES)
        with mock.patch.dict(os.environ, {"PATH": bindir + os.pathsep + os.environ.get("PATH", "")}):
            self.baseline_cli(base)
        self.assertEqual(base.probes, [["/opt/other/bin/python3.11"]])

    def test_a_baseline_whose_listing_kept_no_stats_hands_over_none(self):
        self.baseline_cli(StatsMutmut(STATUSES, mark="baseline", fail_run=1))  # the listing fails: no stats file
        self.assertEqual(sorted(os.listdir(self.stats)), [])
        self.fallback("missing")

    def test_an_earlier_baselines_stats_are_removed_before_it_lists(self):
        self.baseline()
        self.baseline_cli(StatsMutmut(STATUSES, mark="baseline", fail_run=1))
        self.assertEqual(sorted(os.listdir(self.stats)), [])

    def test_stats_that_are_not_json_are_unreadable(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_FILE), "w") as f:
            f.write("{not json")
        self.fallback("unreadable")

    def test_a_key_that_is_not_json_is_unreadable(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_KEY), "w") as f:
            f.write("[")
        self.fallback("unreadable")

    def test_a_key_of_another_format_is_unreadable(self):
        self.baseline()
        self.edit_key(format=2)
        self.fallback("unreadable")

    def test_a_key_that_is_not_a_table_is_unreadable(self):
        self.baseline()
        with open(os.path.join(self.stats, mutants.STATS_KEY), "w") as f:
            json.dump(["format", 1], f)
        self.fallback("unreadable")

    def test_a_key_that_cannot_be_opened_is_unreadable(self):
        self.baseline()
        os.remove(os.path.join(self.stats, mutants.STATS_KEY))
        os.mkdir(os.path.join(self.stats, mutants.STATS_KEY))
        self.fallback("unreadable")

    def test_a_stats_path_that_is_a_file_is_a_usage_error_not_missing(self):
        # taste T1 (#130): a file there is the caller's mistake, not a missing artifact; the shard does not run
        os.makedirs(os.path.dirname(self.stats), exist_ok=True)
        with open(self.stats, "w") as f:
            f.write("not a dir")
        fake = StatsMutmut(STATUSES)
        with mock.patch.object(mutants, "default_runner", lambda: fake):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                              "--shard", "0/1", "--stats-in", self.stats])
        self.assertEqual((r.returncode, r.stdout, fake.runs), (2, "", []))
        self.assertIn("--stats-in: want a directory path", r.stderr)

    def test_a_stats_dir_that_is_a_dangling_symlink_is_missing(self):
        # download-artifact never makes one; it reads as the artifact that is not there, not as a usage error
        os.makedirs(os.path.dirname(self.stats), exist_ok=True)
        os.symlink(os.path.join(os.path.dirname(self.stats), "nowhere"), self.stats)
        self.fallback("missing")

    def test_a_stats_dir_without_the_stats_file_is_missing(self):
        self.baseline()
        os.remove(os.path.join(self.stats, mutants.STATS_FILE))
        self.fallback("missing")

    def test_stats_of_another_head_are_stale(self):
        self.baseline()
        with open(os.path.join(self.repo, "calc.py"), "a") as f:
            f.write("\n# a later commit\n")
        git(self.repo, "commit", "-q", "--amend", "-am", "head")  # the same diff, at another commit
        self.fallback("for another head")

    def test_stats_of_another_mutmut_version_are_stale(self):
        self.baseline()
        self.fallback("for another mutmut version", StatsMutmut(STATUSES, version="mutmut, version 3.9.0"))

    def test_stats_of_another_config_are_stale(self):
        self.baseline()
        self.edit_key(config="0" * 64)
        self.fallback("for another mutmut config")

    def test_stats_of_another_project_dir_are_stale(self):
        self.baseline()
        self.edit_key(project_dir="app")
        self.fallback("for another project dir")

    def test_the_fallback_gets_the_same_verdicts(self):
        self.baseline()
        own = self.shard(StatsMutmut(STATUSES))
        stale = self.fallback("for another mutmut version", StatsMutmut(STATUSES, version="mutmut, version 3.9.0"))
        self.assertEqual([e["id"] for e in stale["entries"]], [e["id"] for e in own["entries"]])


class TestEnvProbe(unittest.TestCase):
    """the probe itself, run by this python: what it prints names the interpreter and its distributions, never the
    folder it runs in (the baseline probes after its suite run, which may leave an egg-info there)"""

    def probe(self, cwd):
        argv = [sys.executable] + mutants.env_probe("no-such-mutmut-command")[1:]
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def script(self, d, first_line):
        path = os.path.join(d, "mutmut")
        with open(path, "w") as f:
            f.write(first_line + "\nimport mutmut\n")
        os.chmod(path, 0o755)
        return path

    def interpreter(self, first_line):
        with tempfile.TemporaryDirectory() as d:
            argv = mutants.env_probe(self.script(d, first_line))
        self.assertEqual(argv[-2:], ["-c", mutants.PROBE_SCRIPT])
        return argv[:-2]

    def test_the_interpreter_is_read_as_the_kernel_reads_a_shebang(self):
        # the first word is the interpreter, the rest one argument; a quote is a character like any other
        for line, want in (("#!/home/o'brien/venv/bin/python3", ["/home/o'brien/venv/bin/python3"]),
                           ('#!/home/a"b/venv/bin/python', ['/home/a"b/venv/bin/python']),
                           ("#!/opt/venv/bin/python3.12 -I -S", ["/opt/venv/bin/python3.12", "-I -S"]),
                           ("#!/usr/bin/env python3.11", ["/usr/bin/env", "python3.11"]),
                           ("#! /opt/venv/bin/python3", ["/opt/venv/bin/python3"])):
            with self.subTest(line=line):
                self.assertEqual(self.interpreter(line), want)

    def test_a_script_whose_interpreter_is_no_python_is_probed_through_python3(self):
        # distlib writes a /bin/sh wrapper for a venv path with a space; env with -S or no python is not read either
        # env given "python3 -I" looks for a program of that name; "#/..." is a comment, not a `#!` line
        for line in ("#!/bin/sh", "#!/bin/sh python3", "#!/usr/bin/env -S python3 -I", "#!/usr/bin/env perl",
                     "#!/usr/bin/env python3 -I", "#!", "#!/usr/bin/env", "import mutmut", "#/opt/venv/bin/python3"):
            with self.subTest(line=line):
                self.assertEqual(self.interpreter(line), ["python3"])

    def test_a_script_that_cannot_be_read_is_probed_through_python3(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.script(d, "#!/opt/venv/bin/python3")
            with mock.patch.object(mutants, "open", side_effect=PermissionError(13, "denied"), create=True):
                self.assertEqual(mutants.env_probe(path)[:-2], ["python3"])
            with open(path, "wb") as f:
                f.write(b"#!/opt/v\xffenv/bin/python3\n")  # not UTF-8
            self.assertEqual(mutants.env_probe(path)[:-2], ["python3"])

    def test_a_command_that_does_not_split_is_probed_through_python3(self):
        self.assertEqual(mutants.env_probe("mutmut 'unclosed")[:-2], ["python3"])

    def test_an_egg_info_in_the_folder_does_not_change_it(self):
        with tempfile.TemporaryDirectory() as d:
            before = self.probe(d)
            os.mkdir(os.path.join(d, "calc.egg-info"))
            with open(os.path.join(d, "calc.egg-info", "PKG-INFO"), "w") as f:
                f.write("Metadata-Version: 2.1\nName: calc-under-test\nVersion: 9.9.9\n")
            self.assertEqual(self.probe(d), before)
            self.assertNotIn("calc-under-test", before)
        self.assertTrue(before.startswith(sys.version + "\n"), before[:80])


class TestMergedListingTime(Handoff):
    """#130: merge sums the shards' listing seconds (their fixed cost); the comment's R3 timing line shows the sum, so the
    criterion reads off the PR comment."""

    def shards(self, *extra):
        self.baseline_cli(StatsMutmut(STATUSES))
        paths = []
        for k in range(2):
            env = self.mutants_cli(StatsMutmut(STATUSES), 10, "--shard", f"{k}/2", *extra)[0]
            paths.append(os.path.join(self.stats, f"s{k}.json"))
            with open(paths[-1], "w") as f:
                json.dump(env, f)
        return paths

    def merge(self, paths):
        r = _kit.run_cli(["merge", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "python",
                          "--shards", str(len(paths))] + [x for k, p in enumerate(paths) for x in ("--envelope", f"{k}={p}")])
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return json.loads(r.stdout)

    def timing_line(self, env):
        (line,) = [x for x in comment.render(env).splitlines() if x.startswith("R3 timing: ")]
        return line

    def test_the_merge_sums_each_shards_listing_time(self):
        merged = self.merge(self.shards("--stats-in", self.stats))
        self.assertEqual(merged["checks"]["R3"]["timing"]["listing_s"], 2 * LIST_S)
        self.assertIn(", 12s in the shards' listing, summed", self.timing_line(merged))
        self.assertNotIn("stats run", self.timing_line(merged))  # every shard used the baseline's stats

    def test_shards_without_the_handoff_sum_their_stats_runs(self):
        merged = self.merge(self.shards())
        self.assertEqual(merged["checks"]["R3"]["timing"]["listing_s"], 2 * (STATS_S + LIST_S))

    def test_a_shard_whose_diff_holds_no_mutant_reports_its_listing_and_the_merge_sums_it(self):
        self.baseline_cli(StatsMutmut(STATUSES))
        paths = []
        for k in range(2):  # every mutant sits in `add`, which the diff does not touch: "0 mutants in the diff"
            env = self.mutants_cli(StatsMutmut({ADD1: "killed"}), 10, "--shard", f"{k}/2", "--stats-in",
                                   self.stats)[0]
            self.assertTrue(env["checks"]["R3"]["note"].startswith("0 mutants in the diff"), env["checks"]["R3"])
            paths.append(os.path.join(self.stats, f"s{k}.json"))
            with open(paths[-1], "w") as f:
                json.dump(env, f)
        self.assertEqual(self.merge(paths)["checks"]["R3"]["timing"]["listing_s"], 2 * LIST_S)

    def test_a_listing_that_stops_the_check_still_reports_its_time(self):
        fake = StatsMutmut(STATUSES, fail_run=1, fail_text="failed to collect stats. runner returned 1\n")
        r3 = self.mutants_cli(fake, 10, "--shard", "0/1")[0]["checks"]["R3"]
        self.assertEqual((r3["status"], r3["timing"]), ("fail", {"listing_s": STATS_S + LIST_S}))

    def test_an_empty_shard_reports_its_listing_too(self):
        self.baseline_cli(StatsMutmut(STATUSES))
        r3 = self.mutants_cli(StatsMutmut(STATUSES), 10, "--shard", "2/3", "--stats-in", self.stats)[0]["checks"]["R3"]
        self.assertEqual((r3["tested"], r3["total"]), (0, 0))  # 2 mutants over 3 shards
        self.assertEqual(r3["timing"], {"listing_s": LIST_S})
        self.assertEqual(r3["note"], "0 mutants in this shard; stats from the baseline (no stats run here)")

    def test_a_shard_that_does_not_report_it_leaves_the_sum_out(self):
        paths = self.shards("--stats-in", self.stats)
        with open(paths[1]) as f:
            env = json.load(f)
        del env["checks"]["R3"]["timing"]["listing_s"]  # an older engine's shard
        with open(paths[1], "w") as f:
            json.dump(env, f)
        merged = self.merge(paths)
        self.assertNotIn("listing_s", merged["checks"]["R3"]["timing"])
        self.assertNotIn("listing", self.timing_line(merged))


class TestR3LocalHandsTheStatsOn(test_r3_local.Tmp):
    """#130 criterion 4: r3-local.py runs the baseline with --stats-out and every shard with --stats-in, one dir under
    its out dir, as CI hands the baseline job's artifact to each shard job."""

    def test_python_shards_get_the_baselines_stats_dir(self):
        fake = test_r3_local.Fake(count=3)
        self.main(fake)
        stats = os.path.join(self.envdir, "out", "r3-stats")
        (base,) = fake.engine("baseline")
        self.assertEqual(fake.opt(base, "--stats-out"), [stats])
        shards = fake.engine("mutants")
        self.assertEqual([fake.opt(a, "--stats-in") for a in shards], [[stats]] * 3)

    def test_other_stacks_keep_no_stats(self):
        for name in ("rust", "ts"):
            fake = test_r3_local.Fake(count=2)
            self.main(fake, stack_name=name)
            self.assertEqual([fake.opt(a, "--stats-out") for a in fake.engine("baseline")], [[]], name)
            self.assertEqual([fake.opt(a, "--stats-in") for a in fake.engine("mutants")], [[], []], name)


if __name__ == "__main__":
    unittest.main()
