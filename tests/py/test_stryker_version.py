"""R3 for ts starts Stryker for its version only when nothing else says that it runs (#285): the install its command names
says the version, and the listing and the report show that it starts. Whatever is left open is asked as before."""
import json
import os
import tempfile
import unittest
from unittest import mock

import test_r3_cap
from scripts.mech_review import mutants, stryker_version
from scripts.mech_review.stack import ADAPTERS

GONE = ("stryker not installed (env): `{}` not runnable; install @stryker-mutator/core 10.0.0 and its test runner plugin "
        "(ts toolchain step) or set mutants-cmd")
# what a Stryker that is there but does not start does: each of its own starts ends at once, node still runs
BROKEN = """import os, sys
if os.environ.get("STUB_BROKEN") and not sys.argv[1].startswith("--input-type"):
    open(os.environ["STUB_LOG"], "a").write('["%s"]\\n' % sys.argv[1])
    print(os.environ["STUB_BROKEN"])
    sys.exit(int(os.environ.get("STUB_BROKEN_RC", "1")))
"""


def install(top, package='{"name": "@stryker-mutator/core", "version": "10.0.0"}', core="@stryker-mutator/core",
            program="stryker.js"):
    """the command of a Stryker as npm installs it: node_modules/.bin/stryker, a link to the package's program"""
    folder = os.path.join(top, "node_modules", core)
    os.makedirs(os.path.join(folder, "bin"))
    os.makedirs(os.path.join(top, "node_modules", ".bin"))
    open(os.path.join(folder, "bin", program), "w").close()
    if package is not None:
        with open(os.path.join(folder, "package.json"), "w") as f:
            f.write(package)
    link = os.path.join(top, "node_modules", ".bin", "stryker")
    os.symlink(os.path.join("..", core, "bin", program), link)
    return link


class Runs(test_r3_cap.TsCli):
    """`mutants --stack ts` with a Stryker its install names, and with one it does not (a path that is no install)"""

    def setUp(self):
        super().setUp()
        with open(self.stub, "w") as f:
            f.write(BROKEN + test_r3_cap.TS_STUB)
        self.there = install(os.path.join(self.tmp.name, "tool"))
        self.elsewhere = os.path.join(self.tmp.name, "stryker")

    def r3(self, cmd, *args, **env):
        """(R3's check without its seconds, its entries, the verbs Stryker was started with)"""
        got = self.cli("--mutants-cmd", cmd, *args, **env)
        with open(self.log) as f:
            verbs = [argv[0] for argv in map(json.loads, f) if not argv[0].startswith("--input-type")]
        check = got["checks"]["R3"]
        check.pop("timing", None)
        return check, got["entries"], verbs

    def asked(self, verbs, *args, **env):
        """R3 starts Stryker with these verbs when its install is there, and says what it says of any other Stryker;
        then the same of a Stryker that does not start, which both find missing"""
        *said, got = self.r3(self.there, *args, **env)
        self.assertEqual(got, verbs)
        *other, _ = self.r3(self.elsewhere, *args, **env)
        self.assertEqual(said, other)
        self.missing(*args, STUB_BROKEN="SyntaxError: Unexpected token", **env)

    def missing(self, *args, **env):
        for cmd in (self.there, self.elsewhere):
            check, entries, verbs = self.r3(cmd, *args, **env)
            self.assertEqual((check["status"], check["note"], entries), ("n/a", GONE.format(cmd), []))
            self.assertEqual(verbs.count("--version"), 1)

    def test_a_run_with_a_listing_and_a_report_never_asks(self):
        check, entries, verbs = self.r3(self.there)
        self.assertEqual((check["status"], check["tested"], verbs), ("pass", 8, ["run"]))
        self.assertEqual((check, entries), self.r3(self.elsewhere)[:2])
        check, entries, verbs = self.r3(self.there, STUB_MISSED="src/calc.ts:4")
        self.assertEqual((check["status"], len(entries), verbs), ("fail", 1, ["run"]))
        self.assertEqual((check, entries), self.r3(self.elsewhere, STUB_MISSED="src/calc.ts:4")[:2])

    def test_another_stryker_is_asked_first_and_once(self):
        self.assertEqual(self.r3(self.elsewhere)[2], ["--version", "run"])
        self.assertEqual(self.r3(self.elsewhere, STUB_NO_LISTING="1")[2], ["--version", "run"])

    def test_a_run_with_no_report_asks_after_it(self):
        self.asked(["run", "--version"], "--mutation-budget", "0.02", STUB_HANG="before-report")

    def test_a_run_with_no_listing_asks_before_it(self):
        self.asked(["--version", "run"], STUB_NO_LISTING="1")

    def test_a_config_that_is_code_asks_before_the_run(self):
        self.write("stryker.config.mjs", "export default {};\n")
        test_r3_cap.git(self.repo, "add", "stryker.config.mjs")
        test_r3_cap.git(self.repo, "commit", "-q", "--amend", "--no-edit")
        self.asked(["--version", "run"])

    def test_no_line_to_run_asks(self):
        self.asked(["--version"], "--max-mutants", "3")

    def test_a_comma_in_a_file_name_asks(self):
        self.write("src/z,b.ts", test_r3_cap.TS_HEAD)  # after calc.ts, whose lines could run
        test_r3_cap.git(self.repo, "add", "src")
        test_r3_cap.git(self.repo, "commit", "-q", "--amend", "--no-edit")
        self.asked(["--version"])
        check = self.r3(self.there)[0]
        self.assertEqual((check["status"], check["note"]), (
            "n/a", "src/z,b.ts: a comma in a file name cannot be passed to stryker --mutate (env)"))

    def test_no_test_runner_asks(self):
        os.remove(os.path.join(self.repo, "node_modules", ".bin", "vitest"))
        self.asked(["--version"])
        self.assertTrue(self.r3(self.there)[0]["note"].startswith("vitest not installed (env)"))

    def test_an_answer_that_names_no_version_is_a_stryker_that_is_missing(self):
        self.missing(STUB_BROKEN="10.0.0-beta.1", STUB_BROKEN_RC="0")


    def test_the_question_has_its_own_time_limit_and_the_runs_folder(self):
        started, default_runner = {}, mutants.default_runner

        def recording():
            run = default_runner()

            def recorded(argv, cwd, budget):
                started[argv[1]] = cwd, budget
                return run(argv, cwd, budget)
            return recorded

        with mock.patch.object(mutants, "default_runner", recording):
            self.r3(self.elsewhere, "--mutation-budget", "5")
        self.assertEqual(started["--version"], (started["run"][0], mutants.PROBE_TIMEOUT))
        self.assertEqual(started["run"][1], 300)


class Ranges(unittest.TestCase):
    def test_a_file_with_no_added_line_has_no_range(self):
        changed = {"src/a.ts": [(2, "x"), (3, "y"), (7, "z")]}
        self.assertEqual(mutants._mutate_ranges(["src/a.ts", "src/b.ts"], changed, None, "."),
                         (["src/a.ts:2-3", "src/a.ts:7-7"], None))
        self.assertEqual(mutants._mutate_ranges(["src/a.ts", "src/b.ts"], changed, {"src/a.ts": {3}}, "."),
                         (["src/a.ts:3-3"], None))


class Installed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.join(tmp.name, "a tool")  # a space: the command quotes it
        os.mkdir(self.tmp)

    def says(self, **kwargs):
        with tempfile.TemporaryDirectory(dir=self.tmp) as top:
            return stryker_version.installed("'" + install(top, **kwargs) + "'")

    def test_npms_link_to_the_version_the_workflow_installs(self):
        self.assertIs(self.says(), True)
        self.assertIn("@stryker-mutator/core@" + stryker_version.PLAIN, ADAPTERS["ts"].r3_tool.packages)

    def test_a_package_that_does_not_say_that_version(self):
        for package in ('{"version": "10.0.1"}', '{"version": 10}', "{}", "[]", '{"version": "10.0.0"', None):
            with self.subTest(package=package):
                self.assertIs(self.says(package=package), False)

    def test_a_program_that_is_not_strykers(self):
        self.assertIs(self.says(core="@other/core"), False)
        self.assertIs(self.says(core="not@stryker-mutator/core"), False)
        self.assertIs(self.says(program="other.js"), False)

    def test_a_command_that_is_not_one_absolute_path(self):
        there = install(self.tmp)
        relative = os.path.relpath(there)
        self.assertTrue(os.path.exists(relative))
        for cmd in ("", "stryker", f"'{relative}'", f"node '{there}'", f"'{there}' --x"):
            with self.subTest(cmd=cmd):
                self.assertIs(stryker_version.installed(cmd), False)


class Asked(unittest.TestCase):
    def version(self, *answers, cmd="stryker"):
        left = list(answers)
        return stryker_version.Version(cmd, lambda: left.pop(0)), left

    def test_a_version_line_among_others_is_an_answer(self):
        for text, missing in (("10.0.0\n", False), ("a warning\n9.12.3\nmore", False), ("v10.0.0", True),
                              ("10.0", True), ("", True), (None, True)):
            with self.subTest(text=text):
                version, left = self.version((0, text))
                self.assertIs(version.missing(sure=False), missing)
                self.assertEqual(left, [])

    def test_an_exit_code_that_is_not_0_is_missing_whatever_it_prints(self):
        for rc in (1, None, "timeout"):
            with self.subTest(rc=rc):
                self.assertIs(self.version((rc, "10.0.0"))[0].missing(sure=False), True)

    def test_it_is_asked_once(self):
        version, left = self.version((0, "10.0.0"), (1, ""))
        self.assertEqual([version.missing(sure=s) for s in (False, True, True)], [False] * 3)
        self.assertEqual(len(left), 1)

    def test_an_install_that_says_it_is_asked_only_to_be_sure(self):
        with tempfile.TemporaryDirectory() as top:
            version, left = self.version((1, ""), cmd=install(top))
            self.assertEqual((version.missing(sure=False), len(left)), (False, 1))
            self.assertEqual((version.missing(sure=True), len(left)), (True, 0))


if __name__ == "__main__":
    unittest.main()
