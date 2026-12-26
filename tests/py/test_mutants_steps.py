"""Five steps of R3, each asked directly: which lines are a branch condition, a run's timing, the tests that fit a
changed python file, and the capped pick for ts. (also_copy, the fifth, is in test_mutmut_also_copy.py.)"""
import ast
import os
import subprocess
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants
from scripts.mech_review.gitio import Review
from scripts.mech_review.stack import ADAPTERS


def condition_lines(source):
    """the lines of a function's source, counted from 0, that lie in a branch condition"""
    lines = source.splitlines()
    return [k for k in range(len(lines)) if mutants.in_condition(lines, k)]


class Conditions(unittest.TestCase):
    def test_an_if_and_an_elif_hold_their_whole_test_and_not_their_body(self):
        self.assertEqual(condition_lines("def f(a, b):\n    if (a and\n            b):\n        a = 1\n"
                                         "    elif (b or\n          a):\n        b = 2\n    return a\n"), [1, 2, 4, 5])

    def test_a_conditional_expression_holds_its_test_alone(self):
        self.assertEqual(condition_lines("def f(a, b):\n    return (a\n            if a >\n            b\n"
                                         "            else b)\n"), [2, 3])

    def test_a_comprehension_holds_each_of_its_filters_alone(self):
        self.assertEqual(condition_lines("def f(xs):\n    return [x\n            for x in xs\n            if x >\n"
                                         "            1\n            if x < 9]\n"), [3, 4, 5])

    def test_a_match_holds_its_subject_its_patterns_and_its_guards(self):
        self.assertEqual(condition_lines("def f(a, b):\n    match (a,\n           b):\n        case (1,\n"
                                         "              2):\n            return 1\n        case _ if (a >\n"
                                         "                   b):\n            return 2\n    return 3\n"),
                         # before python 3.10 a match does not parse: no line of the function is a condition
                         [1, 2, 3, 4, 6, 7] if hasattr(ast, "Match") else [])


def phases(**seconds):
    return [{"phase": name, "duration": s} for name, s in seconds.items()]


def run_doc(baseline):
    """outcomes.json of a run whose baseline has these phases"""
    return {"outcomes": [{"scenario": "Baseline", "summary": "Success", "phase_results": baseline}]}


class Timing(unittest.TestCase):
    ROWS = [("CaughtMutant", {"name": "a"}, phases(Build=1.0, Test=2.0)),
            ("MissedMutant", {"name": "b"}, phases(Build=3.0, Test=4.5))]

    def test_every_field_of_a_whole_run_in_order(self):
        got = mutants._timing(run_doc(phases(Build=10.126, Test=20.254)), self.ROWS, 60.126)
        self.assertEqual(list(got.items()), [
            ("wall_s", 60.13), ("baseline_build_s", 10.13), ("baseline_test_s", 20.25), ("mutant_build_s", 4.0),
            ("mutant_test_s", 6.5), ("avg_s_per_mutant", 5.25),
            ("slowest", [{"name": "b", "s": 7.5}, {"name": "a", "s": 3.0}])])

    def test_a_run_with_no_baseline_has_no_baseline_fields(self):
        for doc in (None, {}, {"outcomes": []}):
            self.assertEqual(mutants._timing(doc, [], 2), {"wall_s": 2.0}, doc)

    def test_a_baseline_phase_that_is_absent_or_unusable_is_left_out(self):
        for baseline, want in ((phases(Build=0.0), {"baseline_build_s": 0.0}), (phases(Test=3), {"baseline_test_s": 3.0}),
                               (phases(Build="1", Test=2), {"baseline_test_s": 2.0}), (None, {})):
            self.assertEqual(mutants._timing(run_doc(baseline), [], None), want, baseline)


class TargetedTests(unittest.TestCase):
    FILES = {"pkg/src/calc.py": "X = 1\n", "pkg/src/other.py": "Y = 1\n",
             "pkg/tests/test_calc.py": "", "pkg/tests/test_uses.py": "from src import calc\n",
             "pkg/tests/caf\u00e9_calc_test.py": "", "pkg/tests/test_new.py": "", "pkg/tests/test_far.py": "",
             "pkg/tests/test_a.py": "", "pkg/tests/test_b.py": "", "pkg/tests/test_c.py": "",
             "pkg/tests/calc_helper.py": "from src import calc\n",  # not a name pytest collects
             "pkg/src/test_calc.py": "",                            # not under the test paths
             "tests/test_calc.py": "", "tests/test_x.py": ""}       # not under the project dir

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.git("init", "-q")
        self.base = self.commit(self.FILES)
        self.head = self.commit({"pkg/src/calc.py": "X = 2\n", "pkg/tests/test_new.py": "Z = 1\n"})

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, files):
        for path, text in files.items():
            full = os.path.join(self.repo, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def targeted(self, files, repo=None):
        rv = Review(repo or self.repo, self.base, self.head, ADAPTERS["python"](), ["pkg/tests/**", "tests/**"], "pkg")
        return mutants.targeted_tests(rv, self.repo, files)

    OWN = ("tests/caf\u00e9_calc_test.py", "tests/test_calc.py", "tests/test_uses.py")

    def test_a_modules_own_tests_come_first_then_the_other_tests_the_pr_changes(self):
        self.assertEqual(self.targeted(["pkg/src/calc.py", "pkg/src/other.py"]),
                         {"pkg/src/calc.py": [self.OWN, ("tests/test_new.py",)],
                          "pkg/src/other.py": [("tests/test_new.py",)]})

    def test_a_repo_path_inside_the_repo_finds_the_same_tests(self):
        self.assertEqual(self.targeted(["pkg/src/calc.py"], os.path.join(self.repo, "pkg", "src")),
                         {"pkg/src/calc.py": [self.OWN, ("tests/test_new.py",)]})

    def test_a_set_of_more_than_half_the_test_files_is_left_out(self):
        # 8 test files under pkg/: 4 name `far` once this commit is in, then 5
        self.head = self.commit({f"pkg/tests/test_{n}.py": "import far\n" for n in "abc"})
        four = ("tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "tests/test_far.py")
        self.assertEqual(self.targeted(["pkg/src/far.py"]), {"pkg/src/far.py": [four, ("tests/test_new.py",)]})
        self.head = self.commit({"pkg/tests/test_uses.py": "import far\n"})
        self.assertEqual(self.targeted(["pkg/src/far.py"]), {"pkg/src/far.py": [("tests/test_new.py",)]})


def ts(file, first, last, mutator="StringLiteral"):
    """one mutant Stryker lists: strings come last in the pick, an EqualityOperator first"""
    return (file, mutator, "x", first, last)


class TsPick(unittest.TestCase):
    CHANGED = {"a.ts": [(n, "") for n in range(1, 7)], "b.ts": [(2, "")]}

    def test_a_mutant_is_made_only_when_every_line_it_spans_changed(self):
        inside = [ts("a.ts", 1, 1), ts("a.ts", 5, 6), ts("b.ts", 2, 2)]
        outside = [ts("a.ts", 6, 7), ts("b.ts", 1, 2), ts("b.ts", 3, 3), ts("c.ts", 1, 1)]
        self.assertEqual(mutants.ts_pick(outside + inside, self.CHANGED, 3), (None, inside, 0))

    def test_the_riskiest_go_first_and_a_pick_brings_every_mutant_its_lines_complete(self):
        text, wide, risky = ts("a.ts", 1, 1), ts("a.ts", 3, 4), ts("a.ts", 3, 4, "EqualityOperator")
        inner, other = ts("a.ts", 4, 4), ts("b.ts", 2, 2)
        self.assertEqual(mutants.ts_pick([text, wide, risky, inner, other], self.CHANGED, 4),
                         ({"a.ts": {1, 3, 4}}, [wide, risky, inner, text], 1))

    def test_the_first_mutant_that_would_pass_the_cap_ends_the_pick(self):
        first = ts("a.ts", 1, 1, "EqualityOperator")
        pair = [ts("a.ts", 2, 2, "EqualityOperator"), ts("a.ts", 2, 2)]
        self.assertEqual(mutants.ts_pick([ts("a.ts", 3, 3)] + pair + [first], self.CHANGED, 2),
                         ({"a.ts": {1}}, [first], 3))

    def test_a_mutant_whose_last_line_comes_with_a_later_pick_is_made_then(self):
        low, high = ts("a.ts", 1, 1, "EqualityOperator"), ts("a.ts", 2, 2, "EqualityOperator")
        both, rest = ts("a.ts", 1, 2), ts("b.ts", 2, 2)
        self.assertEqual(mutants.ts_pick([both, rest, high, low], self.CHANGED, 3),
                         ({"a.ts": {1, 2}}, [low, both, high], 1))


if __name__ == "__main__":
    unittest.main()
