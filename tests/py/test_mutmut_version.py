"""R3 for python starts mutmut for its version only when nothing else says that it runs (#291): the venv its command runs
in says the version, and the listing shows that it starts. Whatever is left open is asked as before."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from test_mutmut_run import ADD1, SUB1, SUB2, DiffOfSub
from scripts.mech_review import mutants, mutated_files, mutmut_version
from scripts.mech_review.gitio import Review, merge_base
from scripts.mech_review.stack import ADAPTERS

GONE = ("mutmut not installed (env): `{}` not runnable; install mutmut 3.8.1 (python toolchain step) or set "
        "setup-command")
VERSION = "mutmut, version 3.8.1\n"
METADATA = "Metadata-Version: 2.4\nName: mutmut\nVersion: 3.8.1\nSummary: mutation testing for Python 3\n"
PROGRAM = "import sys\nfrom mutmut.__main__ import cli\nif __name__ == '__main__':\n    sys.exit(cli())\n"
# a mutmut whose mutants are all killed. It logs each of its own starts. STUB_LISTING: how its listing ends; STUB_OWN: how
# its run of a shard's own mutants does;
# STUB_BROKEN: what every start prints before it ends with STUB_BROKEN_RC
MUTMUT = """import json, os, sys


def cli():
    env, verb, args = os.environ, sys.argv[1], sys.argv[2:]
    with open(env["STUB_LOG"], "a") as f:
        f.write(json.dumps([verb, os.getcwd()]) + "\\n")
    if env.get("STUB_BROKEN"):
        print(env["STUB_BROKEN"])
        return int(env.get("STUB_BROKEN_RC", "1"))
    if verb == "--version":
        print("mutmut, version 3.8.1")
        return 0
    listing = args == ["ekit-list-only-*"]
    os.makedirs("mutants", exist_ok=True)
    with open("mutants/calc.py.meta", "w") as f:
        json.dump({"exit_code_by_key": dict.fromkeys(json.loads(env["STUB_MUTANTS"]), None if listing else 1),
                   "hash_by_function_name": {}, "type_check_error_by_key": {}, "durations_by_key": {},
                   "estimated_durations_by_key": {}}, f)
    if listing and env.get("STUB_LISTING"):
        print(env["STUB_LISTING"])
        return 1
    with open("mutants/mutmut-stats.json", "w") as f:
        json.dump(json.loads(env["STUB_STATS"]), f)
    if not listing and env.get("STUB_OWN"):
        print(env["STUB_OWN"])
        return 1
    print("Filtered for specific mutants, but nothing matches" if listing else "done")
    return int(listing)


if __name__ == "__main__":
    sys.exit(cli())
"""
# what a file that mutmut mutated imports: this python runs one of ekit's (mutmut_limit.py), mutated in ekit's own R3
TRAMPOLINE = """MutantDict = dict


def wrap_in_trampoline(mutants):
    return lambda method: lambda *args, **kwargs: mutants["_mutmut_orig"](*args, **kwargs)
"""
STATS = {"tests_by_mangled_function_name": {"calc.x_sub": ["tests/test_calc.py::test_sub"]},
         "duration_by_test": {"tests/test_calc.py::test_sub": 0.5}, "stats_time": 0.5}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode())


def venv(top, metadata=METADATA, program=PROGRAM, python="python3"):
    """the mutmut program of a venv as `python -m venv` and pip make it"""
    real = os.path.realpath(sys.executable)
    packages = os.path.join(top, "lib", "python{}.{}".format(*sys.version_info), "site-packages")
    write(os.path.join(top, "pyvenv.cfg"), f"home = {os.path.dirname(real)}\ninclude-system-site-packages = false\n")
    write(os.path.join(packages, "mutmut", "__init__.py"), "")
    write(os.path.join(packages, "mutmut", "__main__.py"), MUTMUT)
    write(os.path.join(packages, "mutmut", "mutation", "__init__.py"), "")
    write(os.path.join(packages, "mutmut", "mutation", "trampoline.py"), TRAMPOLINE)
    write(os.path.join(packages, "mutmut-3.8.1.dist-info", "METADATA"), metadata)
    cmd = os.path.join(top, "bin", "mutmut")
    write(cmd, f"#!{top}/bin/{python}\n{program}")
    os.chmod(cmd, 0o755)
    os.symlink(real, os.path.join(top, "bin", python))
    os.symlink("lib", os.path.join(top, "lib64"))
    return cmd


class Venv(unittest.TestCase):
    """a venv with mutmut in it, first on PATH"""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "venv")
        self.there = venv(self.top)
        env = mock.patch.dict(os.environ, {"PATH": os.pathsep.join([os.path.dirname(self.there), os.environ["PATH"]])})
        env.start()
        self.addCleanup(env.stop)
        for name in ("PYTHONPATH", "PYTHONHOME", "MECH_TEST_STUB"):
            os.environ.pop(name, None)


class Runs(Venv, DiffOfSub):
    """R3 and its baseline with the venv's program, and with a command that is no program of a venv but starts the same
    mutmut (`python3 -m mutmut`)"""

    def setUp(self):
        super().setUp()
        self.log = os.path.join(os.path.dirname(self.top), "log")
        self.elsewhere = os.path.join(self.top, "bin", "python3") + " -m mutmut"

    def started(self, step, **env):
        """(what step() gives, the verbs mutmut was started with)"""
        write(self.log, "")
        with mock.patch.dict(os.environ, {"STUB_LOG": self.log, "STUB_MUTANTS": json.dumps([ADD1, SUB1, SUB2]),
                                          "STUB_STATS": json.dumps(STATS), **env}):
            got = step()
        with open(self.log) as f:
            verbs, folders = zip(*map(json.loads, f))
        self.assertEqual(len(set(folders)), 1)  # the question is asked where mutmut runs: its config is there
        return got, list(verbs)

    def review(self):
        _, head, mb = merge_base(self.repo, "HEAD~1", "HEAD")
        return Review(self.repo, mb, head, ADAPTERS["python"](), ["tests/**"], ".")

    def r3_with(self, cmd, budget_min=5, shard=None, stats_in=None, **env):
        (check, entries), verbs = self.started(
            lambda: mutants.run(self.review(), cmd, budget_min, shard, stats_in=stats_in), **env)
        timing = sorted(check.pop("timing", {}))
        return (check, entries, timing), verbs

    def baseline_with(self, cmd, budget_min=5, **env):
        made, verbs = self.started(lambda: mutants.baseline(self.review(), cmd, budget_min), **env)
        timing = sorted(made["check"].pop("timing", {}))
        return (made, timing), verbs

    def same(self, run, verbs, asked, **env):
        """what run gives with the venv's program, which it starts with these verbs: what it gives with the other
        command, which it starts with those asked"""
        want, others = run(self.elsewhere, **env)
        self.assertEqual(others, asked)
        got, own = run(None, **env)
        self.assertEqual(own, verbs)
        self.assertEqual(got, want)
        return got

    def test_a_run_that_lists_never_asks(self):
        check, entries, _ = self.same(self.r3_with, ["run", "run"], ["--version", "run", "run"])
        self.assertEqual((check["status"], check["tested"], entries), ("pass", 2, []))
        made, _ = self.same(self.baseline_with, ["run"], ["--version", "run"])
        self.assertEqual((made["run"], made["mutants"]), (True, 2))

    def test_a_listing_no_test_reaches_never_asks(self):
        early = {"STUB_LISTING": mutants.EARLY}
        self.same(self.baseline_with, ["run"], ["--version", "run"], **early)
        self.same(self.r3_with, ["run", "run"], ["--version", "run", "run"], **early)

    def test_a_suite_that_fails_never_asks(self):
        for text in ("failed to collect stats", "Failed to run clean test"):
            with self.subTest(text=text):
                got = self.same(self.r3_with, ["run", "run"], ["--version", "run", "run"], STUB_LISTING=text)
                self.assertEqual(got[0]["status"], "fail")
                self.same(self.baseline_with, ["run"], ["--version", "run"], STUB_LISTING=text)

    def test_a_listing_that_ends_another_way_asks_after_it(self):
        other = {"STUB_LISTING": "ModuleNotFoundError: No module named 'x'"}
        got = self.same(self.r3_with, ["run", "--version"], ["--version", "run"], **other)
        self.assertTrue(got[0]["note"].startswith("mutmut exit 1 (env): ModuleNotFoundError"))
        made, _ = self.same(self.baseline_with, ["run", "--version"], ["--version", "run"], **other)
        self.assertIn("mutmut's listing ended with 1: ModuleNotFoundError", json.dumps(made))

    def test_a_listing_the_budget_cuts_asks_after_it(self):
        def cutting(default_runner=mutants.default_runner):
            run = default_runner()

            def cut(argv, cwd, limit):
                got = run(argv, cwd, limit)
                return ("timeout", "") if argv[-1] == mutants.LIST_ONLY else got
            cut.real = run.real
            return cut
        with mock.patch.object(mutants, "default_runner", cutting):
            got = self.same(self.r3_with, ["run", "--version"], ["--version", "run"])
            made, _ = self.same(self.baseline_with, ["run", "--version"], ["--version", "run"])
        self.assertEqual((got[0]["status"], got[0]["note"]), ("partial", "0/2 tested: budget hit, no MISSED so far"))
        self.assertIn("mutmut's listing did not finish within mutation-budget (5 min)", json.dumps(made))

    def test_a_mutmut_that_does_not_start_is_missing(self):
        out = os.path.join(os.path.dirname(self.top), "no-stats")
        for env in ({"STUB_BROKEN": "ImportError: libcst"}, {"STUB_BROKEN": "3.8.1", "STUB_BROKEN_RC": "0"},
                    {"STUB_BROKEN": "mutmut, version 3.8.1", "STUB_BROKEN_RC": "2"}):
            for cmd, verbs in ((None, ["run", "--version"]), (self.elsewhere, ["--version"])):
                with self.subTest(env=env, cmd=cmd):
                    said = cmd or "mutmut"
                    got = self.r3_with(cmd, shard="1/2", stats_in=out, **env)
                    self.assertEqual(got, (({"status": "n/a", "note": GONE.format(said)}, [], []), verbs))
                    (made, _), own = self.baseline_with(cmd, **env)
                    self.assertIn(f"mutmut not runnable: `{said}`", json.dumps(made))
                    self.assertEqual(own, verbs)

    def test_a_shard_uses_the_stats_of_a_baseline_that_asked(self):
        out = os.path.join(os.path.dirname(self.top), "stats")
        self.started(lambda: mutants.baseline(self.review(), self.elsewhere, 5, stats_out=out))
        (check, _, _), verbs = self.r3_with(None, shard="0/1", stats_in=out)
        self.assertEqual((check["status"], verbs), ("pass", ["run", "run"]))
        self.assertTrue(check["note"].endswith(mutants.stats_note(None)), check["note"])

    def handed(self, **env):
        """R3 of a shard given the baseline's stats and calc.py's three files: it lists nothing (#341), so its own run is
        the first to start mutmut"""
        out = os.path.join(os.path.dirname(self.top), "stats")
        self.started(lambda: mutants.baseline(self.review(), None, 5, stats_out=out))
        crate = os.path.join(os.path.dirname(self.top), "crate")
        holds = {**dict.fromkeys(("hash_by_function_name", "type_check_error_by_key", "durations_by_key",
                                  "estimated_durations_by_key"), {}), "exit_code_by_key": {SUB1: None, SUB2: None}}
        for kind, text in (("", "mutated"), (".meta", json.dumps(holds)), (".spans", "{}")):
            write(os.path.join(crate, "mutants", "calc.py" + kind), text)
        key = os.path.join(out, mutants.STATS_KEY)
        with open(key) as f:
            theirs = json.load(f)
        write(key, json.dumps(dict(theirs, merge_base=self.review().mb, untouched=True,
                                   mutated=mutated_files.pack(crate, ["calc.py"]))))
        return self.r3_with(None, shard="0/1", stats_in=out, **env)

    def test_an_own_run_that_does_not_show_that_mutmut_starts_asks_after_it(self):
        (check, entries, timing), verbs = self.handed()  # the stand-in prints `done`, not mutmut's words
        self.assertEqual((verbs, check["status"], entries), (["run", "--version"], "pass", []))
        self.assertEqual(timing, ["listing_s", "wall_s"])

    def test_an_own_run_that_ends_as_mutmut_ends_one_asks_nothing(self):
        (check, _, _), verbs = self.handed(STUB_OWN=mutants.EARLY)
        self.assertEqual((verbs, check["status"]), (["run"], "pass"))
        (check, _, _), verbs = self.handed(STUB_OWN="Failed to run clean test")
        self.assertEqual((verbs, check["status"]), (["run", "run"], "fail"))

    def test_a_mutmut_that_does_not_start_in_a_shards_own_run_is_missing(self):
        for env in ({"STUB_BROKEN": "ImportError: libcst"}, {"STUB_BROKEN": "3.8.1", "STUB_BROKEN_RC": "0"},
                    {"STUB_BROKEN": "mutmut, version 3.8.1", "STUB_BROKEN_RC": "2"}):
            with self.subTest(env=env):
                self.assertEqual(self.handed(**env), (({"status": "n/a", "note": GONE.format("mutmut")}, [], []),
                                                      ["run", "--version"]))

    def test_the_question_has_its_own_time_limit_and_its_command_is_split(self):
        for step in (mutants.run, mutants.baseline):
            asked = []

            def runner(argv, cwd, limit):
                asked.append((argv, limit))
                return 1, ""
            step(self.review(), "a 'b c'", 5, runner=runner)
            self.assertEqual(asked, [(["a", "b c", "--version"], mutants.PROBE_TIMEOUT)])

    def test_a_listing_shows_that_mutmut_starts_only_by_its_own_exit(self):
        for text in (mutants.EARLY, mutants.NO_MATCH, "failed to collect stats", "Failed to run clean test"):
            self.assertTrue(mutants._listed(1, text))
            for rc in (0, 2, None, "timeout"):
                self.assertFalse(mutants._listed(rc, text))
        self.assertFalse(mutants._listed(1, "Traceback"))

    def test_a_stand_in_for_the_tool_is_asked(self):
        self.assertTrue(mutants.default_runner().real)
        self.assertEqual(mutmut_version.Version("mutmut", mutants.default_runner(), "crate", 1).text, VERSION)
        with mock.patch.dict(os.environ, {"MECH_TEST_STUB": self.there}):
            self.assertFalse(mutants.default_runner().real)
            self.assertIsNone(mutmut_version.Version("mutmut", mutants.default_runner(), "crate", 1).text)


class Question(Venv):
    def version(self, *answers, cmd="mutmut", real=True):
        self.answers = list(answers)

        def runner(argv, cwd, limit):
            return self.answers.pop(0)
        if real is not None:
            runner.real = real
        return mutmut_version.Version(cmd, runner, "crate", 1)

    def test_a_venv_that_says_it_is_asked_only_to_be_sure_and_once(self):
        version = self.version((0, "mutmut, version 3.8.1"))
        self.assertEqual((version.missing(), version.missing(sure=False), len(self.answers)), (False, False, 1))
        self.assertEqual(version.text, VERSION)
        self.assertEqual((version.missing(sure=True), version.missing(sure=True), self.answers), (False, False, []))
        self.assertEqual(version.text, "mutmut, version 3.8.1")

    def test_any_other_command_is_asked_first_and_once(self):
        for given in ({"real": False}, {"real": None}, {"cmd": "python3 -m mutmut"}):
            with self.subTest(given=given):
                version = self.version((0, "mutmut, version 4.0"), **given)
                self.assertEqual((version.missing(), version.missing(sure=True), self.answers), (False, False, []))
                self.assertEqual(version.text, "mutmut, version 4.0")

    def test_an_answer_that_names_no_version_is_a_mutmut_that_is_missing(self):
        for answer in ((1, VERSION), (None, ""), ("timeout", ""), (0, "Traceback"), (0, "3.8.1")):
            with self.subTest(answer=answer):
                self.assertTrue(self.version(answer, real=False).missing())
                self.assertTrue(self.version(answer).missing(sure=True))


class Installed(Venv):
    def asks(self, cmd="mutmut"):
        self.assertIsNone(mutmut_version.installed(cmd))

    def remade(self, **changed):
        shutil.rmtree(self.top)
        venv(self.top, **changed)

    def test_the_program_of_a_venv_says_the_version(self):
        self.assertEqual(mutmut_version.installed("mutmut"), VERSION)
        self.assertEqual(mutmut_version.installed(f"'{self.there}'"), VERSION)
        for python in ("python", "python3.14"):
            self.remade(python=python)
            self.assertEqual(mutmut_version.installed("mutmut"), VERSION)

    def test_a_command_that_is_not_one_program_on_an_absolute_path(self):
        self.asks("mutmut --quiet")
        self.asks("no-such-mutmut")
        self.asks("")
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.top)
        self.asks("bin/mutmut")

    def test_a_program_of_another_name(self):  # `--version` prints the name it was started by
        os.symlink(self.there, os.path.join(self.top, "bin", "mutmut381"))
        self.asks("mutmut381")

    def test_a_venv_whose_python_is_gone(self):  # the next mutmut on PATH is the one that runs
        os.remove(os.path.join(self.top, "bin", "python3"))
        self.asks()

    def test_a_venv_that_sees_the_packages_outside_it(self):
        config = os.path.join(self.top, "pyvenv.cfg")
        for text in ("home = /usr/bin\ninclude-system-site-packages = true\n", "home = /usr/bin\n",
                     "home = /usr/bin\n# include-system-site-packages = false\n"):
            with self.subTest(text=text):
                write(config, text)
                self.asks()
        write(config, "include-system-site-packages = false\nhome = /usr/bin\n")
        self.assertEqual(mutmut_version.installed("mutmut"), VERSION)

    def test_a_python_told_to_look_elsewhere(self):
        for name in ("PYTHONPATH", "PYTHONHOME"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "src"}):
                self.asks()

    def test_a_program_pip_did_not_write(self):
        good = f"#!{self.top}/bin/python3\n{PROGRAM}"
        for text in (good.replace("from mutmut.__main__", "from wrapper"), good.replace("from mutmut", "# from mutmut"),
                     good.replace("import cli", "import cli as c"), good.replace("#!", "# "), "#!/bin/sh\n" + good,
                     good.replace("bin/python3\n", "bin/python3 -E\n"), good.replace("bin/python3", "bin/pypy3"),
                     good.replace(f"#!{self.top}/bin", "#!bin"), "", b"\xff"):
            with self.subTest(text=text):
                write(self.there, text)
                self.asks()
        write(self.there, good)
        self.assertEqual(mutmut_version.installed("mutmut"), VERSION)

    def test_another_version(self):
        for number in ("3.8.2", "3.8.10", "3.8.1.dev1", "13.8.1"):
            with self.subTest(number=number):
                self.remade(metadata=METADATA.replace("3.8.1", number))
                self.asks()
        self.remade(metadata=METADATA.replace("Version: 3.8.1", "Version: 3.9\nSummary: not Version: 3.8.1"))
        self.asks()

    def test_a_folder_that_is_no_whole_venv(self):
        packages = os.path.join(self.top, "lib", "python{}.{}".format(*sys.version_info), "site-packages")
        for gone in (os.path.join(self.top, "pyvenv.cfg"), os.path.join(packages, "mutmut-3.8.1.dist-info", "METADATA")):
            with self.subTest(gone=gone):
                self.remade()
                self.assertEqual(mutmut_version.installed("mutmut"), VERSION)
                os.remove(gone)
                self.asks()
        self.remade()
        shutil.rmtree(os.path.join(packages, "mutmut-3.8.1.dist-info"))
        self.asks()

    def test_two_installs_in_one_venv(self):
        write(os.path.join(self.top, "lib", "python3.0", "site-packages", "mutmut-3.8.1.dist-info", "METADATA"), METADATA)
        self.asks()


if __name__ == "__main__":
    unittest.main()
