"""A separator per name level (#140): a [[run.runner]] (or [run.list]) `separator` may be a table
`{ group = "$", test = "#" }`, so a runner that writes a nested test as `Outer$Inner#method` (JUnit through surefire)
gets its exact name. A plain string keeps its meaning; a malformed table is a clean load error, and R0's
malformed-table cases feed one to every adapter file. Pure: adapter_file.loads on text, and R0 through cli.main."""
import json
import os
import subprocess
import tempfile
import unittest

import _kit
from scripts.mech_review import adapter_file

TS_FILE = os.path.join(_kit.ROOT, "scripts", "mech_review", "adapters", "ts.toml")
MINI = os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "mini.toml")
MINI_FIXTURES = os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "mini.r0")

RUN = '''
[commands]
install = ""
build = ""
lint = ""
test = "mvn -B test"

[run]
test = ["-Dtest={name}"]

[[run.runner]]
name = "surefire"
separator = SEPARATOR

[run.outcome]
passed = '(\\d+) passed'
failed = '(\\d+) failed'
'''


def mini(separator):
    with open(MINI, encoding="utf-8") as f:
        text = f.read().replace('separator = " / "', 'separator = "."')
    return text + RUN.replace("SEPARATOR", separator)


def load(separator):
    return adapter_file.loads(mini(separator).encode("utf-8"), "a.toml")


class TwoSeparators(unittest.TestCase):
    def test_a_nested_test_is_named_with_the_group_separator_between_groups_and_the_test_separator_before_it(self):
        a = load('{ group = "$", test = "#" }')
        cmd = a.commands["test"]
        self.assertEqual(a.test_argv(cmd, "T.java", "CalcTest.Signs.negates"), ["mvn", "-B", "test", "-Dtest=CalcTest$Signs#negates"])
        self.assertEqual(a.test_argv(cmd, "T.java", "CalcTest.adds"), ["mvn", "-B", "test", "-Dtest=CalcTest#adds"])
        self.assertEqual(a.test_argv(cmd, "T.java", "A.B.C.m"), ["mvn", "-B", "test", "-Dtest=A$B$C#m"])
        self.assertEqual(a.test_argv(cmd, "T.java", "top"), ["mvn", "-B", "test", "-Dtest=top"])  # no group: the test alone

    def test_a_listing_with_two_separators_is_read_back_into_the_files_own_names(self):
        text = mini('{ group = "$", test = "#" }') + ('\n[run.list]\ncommand = "mvn list"\n'
                                                      "pattern = '^(?P<name>\\S+)$'\n")
        a = adapter_file.loads(text.encode("utf-8"), "a.toml")
        self.assertEqual(a.listed(0, "CalcTest$Signs#negates\nCalcTest#adds\n", "."),
                         [(None, "CalcTest.Signs.negates"), (None, "CalcTest.adds")])
        self.assertEqual(a.listed(0, "top\n", "."), [(None, "top")])  # no test separator: the test alone, no group
        text = text.replace('command = "mvn list"', 'command = "mvn list"\nseparator = { group = "/", test = "::" }')
        a = adapter_file.loads(text.encode("utf-8"), "a.toml")
        self.assertEqual(a.listed(0, "CalcTest/Signs::negates\n", "."), [(None, "CalcTest.Signs.negates")])


class OneSeparator(unittest.TestCase):
    def test_a_one_separator_file_loads_and_names_tests_as_before(self):
        a = load('" "')
        self.assertEqual(a.test_argv(a.commands["test"], "T.java", "CalcTest.Signs.negates"),
                         ["mvn", "-B", "test", "-Dtest=CalcTest Signs negates"])
        ts = adapter_file.load(TS_FILE)
        self.assertEqual(ts.test_argv("node_modules/.bin/vitest run", "t.test.ts", "Calc > adds (1)"),
                         ["node_modules/.bin/vitest", "run", "t.test.ts", "-t", r"^Calc( >)? adds \(1\)$"])


class Malformed(unittest.TestCase):
    def test_a_malformed_separator_table_is_a_load_error_naming_the_field(self):
        f = "run.runner[0].separator"
        for sep, why in [('{ group = "$" }', f"{f}.test: missing"),
                         ('{ test = "#" }', f"{f}.group: missing"),
                         ('{ group = "$", test = "#", method = "." }', f"{f}.method: unknown key"),
                         ('{ group = "", test = "#" }', f"{f}.group: "),
                         ('{ group = "$", test = 1 }', f"{f}.test: "),
                         ('["$", "#"]', f"{f}: want a string or a table {{ group, test }}"),
                         ('{ group = "#", test = "#" }', f"{f}: group and test are the same")]:
            with self.subTest(sep=sep):
                with self.assertRaises(adapter_file.AdapterFileError) as cm:
                    load(sep)
                self.assertIn(why, str(cm.exception))

    def test_r0_feeds_a_malformed_separator_table_to_an_adapter_file_with_and_without_a_run_side(self):
        for name, text in (("no run side", None), ("a run side", mini('{ group = "$", test = "#" }'))):
            with self.subTest(name):
                tmp = tempfile.mkdtemp()
                self.addCleanup(__import__("shutil").rmtree, tmp)
                path = MINI
                if text is not None:
                    path = os.path.join(tmp, "mini.toml")
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(text)
                repo = os.path.join(tmp, "repo")
                os.makedirs(repo)
                git = ["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]
                subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
                with open(os.path.join(repo, "mini.json"), "w") as f:
                    f.write("{}\n")
                subprocess.run(git + ["add", "-A"], check=True)
                subprocess.run(git + ["commit", "-qm", "c"], check=True)
                r = _kit.run_cli(["r0", "--repo", repo, "--base", "main", "--head", "main", "--stack", "mini",
                                  "--adapter", path, "--fixtures", MINI_FIXTURES])
                self.assertIn(r.returncode, (0, 1), r.stderr)
                cases = {c["case"]: c for c in json.loads(r.stdout)["checks"]["R0"]["cases"]}
                c = cases["name-separators"]
                self.assertEqual((c["kind"], c["status"]), ("malformed-table", "pass"), c)
                self.assertIn("(name-separators): run.runner[0].separator.test: missing", c["got"])


if __name__ == "__main__":
    unittest.main()
