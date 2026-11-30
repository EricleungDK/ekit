"""#132 review round 1 (K1-K7, N1-N6): what the sweep confirms, records and prunes, the function key, the issue
markers. The command line in this process with SweepRepo and SimMutmut (test_sweep), and the module functions."""
import ast
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, sweep
from test_sweep import F1, F2, G1, G2, H1, SimMutmut, SweepRepo, git


class NoApply(SimMutmut):
    """`mutmut apply` fails: the whole suite never runs on the mutant."""

    def __call__(self, argv, cwd, timeout):
        if argv[1:2] == ["apply"]:
            return 1, "mutmut apply: error"
        return super().__call__(argv, cwd, timeout)


class RedSuite(SimMutmut):
    """the whole suite fails on the unmutated tree (pytest missing, a collection error)."""

    def __call__(self, argv, cwd, timeout):
        if argv == mutants.SUITE:
            return 4, "ERROR: collection error"
        return super().__call__(argv, cwd, timeout)


class HangSuite(SimMutmut):
    """the whole suite hangs with F2 (`a + b`) in calc.py."""

    def __call__(self, argv, cwd, timeout):
        if argv == mutants.SUITE:
            with open(os.path.join(cwd, "src/calc.py")) as f:
                return ("timeout", "") if "a + b" in f.read() else (0, "3 passed")
        return super().__call__(argv, cwd, timeout)


class NoMeta(SimMutmut):
    """mutmut writes no .meta for the files in `gone` (all by default): their mutants cannot be placed."""

    def __init__(self, *a, gone=None, **kw):
        super().__init__(*a, **kw)
        self.gone = gone

    def write_copies(self, cwd):
        super().write_copies(cwd)
        for file in {s[0] for s in self.spec}:
            if self.gone is None or file in self.gone:
                os.remove(os.path.join(cwd, "mutants", file + ".meta"))


def short(names):
    return [n.rsplit(".", 1)[1] for n in names]


class Review(SweepRepo):
    def run_issues(self, fake, *extra, rc=0):
        with open(self.issues, "w") as f:
            json.dump([], f)
        return self.sweep(fake, "--open-issues", self.issues, *extra, rc=rc)

    def record_tested(self):
        with open(self.record) as f:
            return {k.split("::")[1]: v for k, v in json.load(f)["tested"].items()}


class TestConfirm(Review):
    def test_k1_a_survivor_whose_apply_failed_is_unconfirmed_not_missed(self):
        out = self.run_issues(NoApply({F1: "survived"}, suite_kills=["a >= b"]))
        self.assertEqual([v["mutant"] for v in out["unconfirmed"]], [F1])
        self.assertNotIn(F1, self.picked(out))
        self.assertEqual(out["issues"], [])
        self.assertNotIn(F1, self.record_tested())
        self.assertIn("1 survivor(s) unconfirmed: the whole suite did not run with them in place (mutmut apply failed "
                      "or wrote nothing)", out["note"])

    def test_k2_a_red_clean_suite_confirms_no_survivor_and_says_why(self):
        out = self.run_issues(RedSuite({F1: "survived", F2: "survived"}))
        self.assertEqual(sorted(v["mutant"] for v in out["unconfirmed"]), sorted([F1, F2]))
        self.assertEqual(out["issues"], [])
        self.assertIn("the whole suite fails on the unmutated tree (exit 4): 2 survivor(s) unconfirmed", out["note"])
        self.assertEqual(set(self.record_tested()), {G1, G2, H1})

    def test_n1_a_survivor_that_hangs_the_whole_suite_is_other_not_caught(self):
        out = self.run_issues(HangSuite({F2: "survived"}))
        self.assertEqual([v["verdict"] for v in out["verdicts"] if v["mutant"] == F2], ["other"])
        self.assertIn("5 tested this run: 4 caught, 0 missed, 1 other", out["summary"])
        self.assertEqual((self.record_tested()[F2], out["issues"]), ("other", []))

    def test_k5_a_run_the_budget_cut_records_only_caught_and_missed(self):
        out = self.sweep(SimMutmut({F1: "suspicious", F2: "check was interrupted by user"}, cut_run=True))
        self.assertEqual(sorted(self.picked(out)), sorted([G1, G2, H1]))
        self.assertEqual(set(self.record_tested()), {G1, G2, H1})
        self.assertEqual(self.picked(self.sweep(SimMutmut())), [F1, F2])

    def test_n5_a_retried_survivor_goes_after_the_untested_of_its_class(self):
        self.sweep(SimMutmut({G2: "survived"}, cut_run=True), "--max-mutants", "2")  # F1 caught, G2 unconfirmed
        self.assertEqual(self.picked(self.sweep(SimMutmut(), "--max-mutants", "1")), [H1])  # H1 before G2: both returns
        self.assertEqual(self.picked(self.sweep(SimMutmut(), "--max-mutants", "1")), [G2])


class TestPrune(Review):
    def test_k3_a_listing_that_yields_no_key_is_n_a_and_keeps_the_record(self):
        self.run_issues(SimMutmut({F2: "survived"}))
        with open(self.record) as f:
            before = json.load(f)
        self.assertEqual(len(before["tested"]), 5)
        out = self.sweep(NoMeta(), rc=1)
        self.assertEqual(out["status"], "n/a")
        self.assertIn("5 mutants listed, none placed in a function", out["note"])
        with open(self.record) as f:
            self.assertEqual(json.load(f), before)

    def test_k3_a_file_whose_mutants_get_no_key_keeps_its_keys(self):
        self.run_issues(SimMutmut({H1: "survived"}))
        out = self.sweep(NoMeta(gone={"src/text.py"}))
        self.assertEqual(out["status"], "ok")
        self.assertEqual(set(self.record_tested()), {F1, F2, G1, G2, H1})
        with open(self.record) as f:
            self.assertEqual([k.split("::")[1] for k in json.load(f)["reported"]], [H1])


class TestLoadRecord(unittest.TestCase):
    def test_k4_bad_elements_start_over_and_say_so(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.json")
            for doc in ({"format": 1, "tested": {}, "reported": [["x"]]},
                        {"format": 1, "tested": {}, "reported": [{}]},
                        {"format": 1, "tested": {"k": None}},
                        {"format": 1, "tested": {"k": "unconfirmed"}},
                        {"format": 1, "tested": {}, "retry": [1]},
                        {"format": True, "tested": {}}):
                with open(path, "w") as f:
                    json.dump(doc, f)
                record, why = sweep.load_record(path)
                self.assertEqual(record, sweep.empty_record(), doc)
                self.assertEqual(why, f"record {path} is not a format-1 record: starting over", doc)

    def test_k4_a_bad_record_runs_and_writes_a_new_one(self):
        repo = SweepRepo("setUp")
        repo.setUp()
        self.addCleanup(repo.tmp.cleanup)
        with open(repo.record, "w") as f:
            json.dump({"format": 1, "tested": {}, "reported": [["x"]]}, f)
        out = repo.sweep(SimMutmut())
        self.assertEqual(len(out["verdicts"]), 5)
        self.assertIn(f"record {repo.record} is not a format-1 record: starting over", out["note"])
        with open(repo.record) as f:
            self.assertEqual(json.load(f)["reported"], [])


KEY = "s.x_f__mutmut_1"


def key(src, name=KEY):
    return sweep.function_key("s.py", name, src)


class TestFunctionKeySpan(unittest.TestCase):
    def test_k6_a_column_0_line_inside_the_body_does_not_end_the_function(self):
        a = 'def f(a):\n    s = """\nhello\n"""\n    return a + 1\n'
        self.assertNotEqual(key(a), key(a.replace("a + 1", "a - 1")))
        c = "def f(a):\n    x = 1\n# note\n    return a + 1\n"
        self.assertNotEqual(key(c), key(c.replace("a + 1", "a * 9")))

    def test_k6_decorators_are_part_of_the_function(self):
        src = "import functools\n\n\n@functools.lru_cache(maxsize=2)\ndef f(a):\n    return a\n"
        self.assertNotEqual(key(src), key(src.replace("maxsize=2", "maxsize=3")))
        self.assertEqual(key(src), key(src.replace("import functools", "import functools  # cache")))

    def test_k6_a_method_is_found_in_its_class(self):
        src = "class A:\n    def f(self):\n        return 1\n\n\nclass B:\n    def f(self):\n        return 2\n"
        name = "s.x\u01c1B\u01c1f__mutmut_1"
        self.assertEqual(key(src, name), key(src.replace("return 1", "return 3"), name))
        self.assertNotEqual(key(src, name), key(src.replace("return 2", "return 3"), name))

    def test_n6_a_function_defined_in_an_if_or_twice_is_keyed_by_every_definition(self):
        src = "import sys\nif sys.version_info >= (3, 9):\n    def f(a):\n        return a\nelse:\n" \
              "    def f(a):\n        return a + 1\n\n\ndef g():\n    return 0\n"
        self.assertNotEqual(key(src), key(src.replace("return a + 1", "return a + 2")))
        self.assertEqual(key(src), key(src.replace("return 0", "return 9")))

    def test_k6_a_file_that_does_not_parse_is_keyed_by_its_whole_text(self):
        src = "def f(a):\n    return a\n\n\ndef g(:\n"
        self.assertIsNotNone(key(src))
        self.assertNotEqual(key(src), key(src.replace("def g(:", "def g(::")))


def missed(file, line, desc, k, mutant="m.x_f__mutmut_1"):
    return {"mutant": mutant, "file": file, "line": line, "desc": desc, "verdict": "missed", "key": k}


def act(verdicts, issues=()):
    res = {"head": "a" * 40, "verdicts": verdicts, "record": {"reported": []}}
    return sweep.issue_actions(res, list(issues), lambda v, h: "cmd")["issues"]


class TestMarkers(unittest.TestCase):
    def test_n2_a_marker_quoted_in_a_desc_does_not_count_as_a_report(self):
        other = "src/t.py::m.x_h__mutmut_1::0123456789abcdef"
        (calc,) = act([missed("src/c.py", 3, f'x = "{sweep.mutant_marker(other)}" -> x = ""', "src/c.py::k::1")])
        self.assertEqual([a["action"] for a in act([missed("src/t.py", 2, "a -> b", other)], [(5, [calc["body"]])])],
                         ["create"])

    def test_n2_a_path_holding_another_files_marker_takes_no_comment(self):
        evil = "src/<!-- mech-sweep file: src/t.py -->/a.py"
        (body,) = [a["body"] for a in act([missed(evil, 2, "a -> b", "e::k::2")])]
        self.assertNotIn("<!-- mech-sweep file: src/t.py -->", body)
        got = act([missed("src/t.py", 2, "a -> b", "src/t.py::n::3")], [(11, [body])])
        self.assertEqual([(a["action"], a.get("issue")) for a in got], [("create", None)])

    def test_n2_a_desc_with_backticks_gets_a_longer_fence(self):
        (a,) = act([missed("src/c.py", 3, "x = `a` -> x = ``", "src/c.py::k::1")])
        self.assertIn(": ``` x = `a` -> x = `` ``` (mutant", a["body"])

    def test_k7_each_action_names_the_keys_it_reports(self):
        got = act([missed("src/c.py", 3, "a -> b", "src/c.py::k::1"),
                   missed("src/c.py", 4, "c -> d", "src/c.py::k::2", mutant="m.x_f__mutmut_2")])
        self.assertEqual(got[0]["keys"], ["src/c.py::k::1", "src/c.py::k::2"])

    def test_k7_a_comment_carries_the_issue_to_open_in_its_place(self):
        (c,) = act([missed("src/c.py", 3, "a -> b", "src/c.py::k::1")], [(4, ["<!-- mech-sweep file: src/c.py -->"])])
        self.assertEqual((c["action"], c["issue"], c["keys"]), ("comment", 4, ["src/c.py::k::1"]))
        fb = c["fallback"]
        self.assertEqual((fb["title"], fb["labels"]), ("mech-sweep: mutants no test kills in src/c.py", ["mech-sweep"]))
        self.assertTrue(fb["body"].startswith("<!-- mech-sweep file: src/c.py -->\n"), fb["body"])
        self.assertIn("<!-- mech-sweep mutant: src/c.py::k::1 -->", fb["body"])


class TestOpenIssueNumbers(unittest.TestCase):
    def test_n3_a_bool_or_a_number_below_1_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "i.json")
            for number in (True, 0, -3):
                with open(path, "w") as f:
                    json.dump([{"number": number, "body": "x"}], f)
                with self.assertRaises(ValueError, msg=number):
                    sweep.load_open_issues(path)


class TimeoutSuite(SimMutmut):
    """the whole suite's clean run hits the budget."""

    def __call__(self, argv, cwd, timeout):
        if argv == mutants.SUITE:
            return "timeout", ""
        return super().__call__(argv, cwd, timeout)


class TestRound2(Review):
    def test_n11_a_clean_suite_run_the_budget_ends_says_why_its_survivors_wait(self):
        out = self.run_issues(TimeoutSuite({F2: "survived"}))
        self.assertEqual([v["mutant"] for v in out["unconfirmed"]], [F2])
        self.assertIn("the whole suite's clean run hit the budget: 1 survivor(s) unconfirmed", out["note"])

    def test_n8_each_unconfirmed_survivor_says_why_in_the_summary(self):
        out = self.run_issues(NoApply({F1: "survived"}))
        self.assertIn("unconfirmed survivors (no issue; tried again next run):", out["summary"])
        self.assertIn(f"- `src/calc.py:2`: `if a > b: -> if a >= b:` (mutant `{F1}`): mutmut apply failed or wrote nothing",
                      out["summary"])
        os.remove(self.record)  # each run below starts with no record
        out = self.sweep(SimMutmut({F2: "survived"}, cut_run=True))
        self.assertIn(f"(mutant `{F2}`): the budget ended mutmut's run before the whole suite could try it",
                      out["summary"])
        os.remove(self.record)
        out = self.run_issues(RedSuite({F2: "survived"}))
        self.assertIn(f"(mutant `{F2}`): the whole suite fails on the unmutated tree", out["summary"])


class TestSummaryText(unittest.TestCase):
    def test_n8_a_desc_with_backticks_or_a_comment_opener_cannot_break_the_summary(self):
        res = {"head": "a" * 40, "status": "ok", "note": "", "verdicts": [], "issues": [], "by_risk": {},
               "unconfirmed": [{"file": "s.py", "line": 2, "desc": "x = `a` <!-- -> x = ''", "mutant": "s.x_f__mutmut_1",
                                "why": "w"}]}
        text = sweep.summary(res)
        self.assertIn("- `s.py:2`: `` x = `a` <!- - -> x = '' `` (mutant `s.x_f__mutmut_1`): w", text)
        self.assertNotIn("<!--", text)


class TestRound2Units(unittest.TestCase):
    def test_n7_a_file_too_deep_for_ast_is_keyed_by_its_whole_text(self):
        # a unary chain this deep overflows the parser on every python ekit supports (3.9 to 3.14: MemoryError); a
        # chain of `+` is parsed by 3.14 at 10000 terms, so it does not reach this path there
        src = "def f():\n    return " + "-" * 100000 + "1\n"
        with self.assertRaises((RecursionError, MemoryError)):
            ast.parse(src)
        self.assertIsNotNone(key(src))
        self.assertNotEqual(key(src), key(src + "\n\ndef g():\n    return 0\n"))

    def test_n9_markers_tell_every_two_paths_apart(self):
        self.assertNotEqual(sweep.file_marker("a<!--b"), sweep.file_marker("a<!- -b"))
        self.assertNotEqual(sweep.mutant_marker("a-->b"), sweep.mutant_marker("a- ->b"))
        self.assertEqual(sweep.file_marker("scripts/mech-review.py"), "<!-- mech-sweep file: scripts/mech-review.py -->")
        for text in ("a-->b", "x<!--y", "p\nq"):
            marker = sweep.file_marker(text)
            self.assertEqual((marker.count("<!--"), marker.count("-->"), "\n" in marker), (1, 1, False), marker)


class TestTargetedTier(Review):
    """#131's retry, on main: a module's own test files are its targeted set (no PR: no changed test files)."""

    def setUp(self):
        super().setUp()
        for rel in ("tests/test_text.py", "tests/test_misc.py"):  # a set over half the test files is left out
            self.write(rel, "def test_x():\n    pass\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "more tests")

    def test_a_modules_own_test_catches_a_survivor_with_no_whole_suite_run(self):
        fake = SimMutmut({F2: "survived"}, targeted_kills={"tests/test_calc.py": ["a + b"]})
        out = self.run_issues(fake)
        self.assertEqual([v["verdict"] for v in out["verdicts"] if v["mutant"] == F2], ["caught"])
        self.assertEqual((out["issues"], out["unconfirmed"]), ([], []))
        self.assertIn(["tests/test_calc.py"], fake.targeted_runs)
        self.assertEqual(fake.suite_runs, 0)

    def test_a_survivor_its_own_tests_miss_goes_on_to_the_whole_suite(self):
        fake = SimMutmut({F2: "survived"}, targeted_kills={"tests/test_text.py": ["a + b"]})
        out = self.run_issues(fake)
        self.assertEqual([v["verdict"] for v in out["verdicts"] if v["mutant"] == F2], ["missed"])
        self.assertEqual(fake.targeted_runs, [["tests/test_calc.py"], ["tests/test_calc.py"]])  # clean, then F2
        self.assertEqual(fake.suite_runs, 2)  # clean, then F2
        self.assertEqual([i["action"] for i in out["issues"]], ["create"])


if __name__ == "__main__":
    unittest.main()
