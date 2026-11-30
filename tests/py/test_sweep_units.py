"""#132: the sweep's module functions (scripts/mech_review/sweep.py): the record, the function key, the pick, the open
issues the workflow hands over, the issue actions and the reproduce command."""
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import sweep

SRC = "def f(a):\n    return a + 1\n\n\ndef g(a):\n    return a\n"


class TestRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "record.json")

    def load(self, doc):
        with open(self.path, "w") as f:
            json.dump(doc, f)
        return sweep.load_record(self.path)

    def test_no_path_or_no_file_is_an_empty_record_without_a_word(self):
        empty = {"format": 1, "tested": {}, "reported": []}
        self.assertEqual(sweep.load_record(None), (empty, None))
        self.assertEqual(sweep.load_record(self.path), (empty, None))

    def test_a_record_of_this_format_reads_as_it_is(self):
        doc = {"format": 1, "tested": {"k": "caught"}, "reported": ["k"]}
        self.assertEqual(self.load(doc), (doc, None))
        self.assertEqual(self.load({"format": 1, "tested": {"k": "caught"}}),
                         ({"format": 1, "tested": {"k": "caught"}, "reported": []}, None))

    def test_another_format_or_shape_starts_over_and_says_so(self):
        for doc in ({"format": 2, "tested": {}}, {"format": 1, "tested": []}, {"format": 1, "tested": {}, "reported": {}},
                    ["format", 1]):
            record, why = self.load(doc)
            self.assertEqual(record, sweep.empty_record(), doc)
            self.assertEqual(why, f"record {self.path} is not a format-1 record: starting over", doc)


class TestFunctionKey(unittest.TestCase):
    def test_the_key_names_the_file_and_mutant_and_changes_with_its_function_only(self):
        key = sweep.function_key("src/m.py", "m.x_f__mutmut_1", SRC)
        file, name, digest = key.split("::")
        self.assertEqual((file, name, len(digest)), ("src/m.py", "m.x_f__mutmut_1", 16))
        self.assertEqual(sweep.function_key("src/m.py", "m.x_f__mutmut_1", SRC.replace("return a\n", "return 2\n")), key)
        self.assertNotEqual(sweep.function_key("src/m.py", "m.x_f__mutmut_1", SRC.replace("a + 1", "a + 2")), key)

    def test_a_name_with_no_function_in_the_file_has_no_key(self):
        self.assertIsNone(sweep.function_key("src/m.py", "m.x_h__mutmut_1", SRC))


class TestPick(unittest.TestCase):
    ORDERED = ["a", "b", "c", "d"]
    KEYS = {n: n.upper() for n in ORDERED}

    def test_the_first_untested_in_order_up_to_the_cap(self):
        record = {"tested": {"A": "caught", "C": "missed"}}
        self.assertEqual(sweep.pick(self.ORDERED, self.KEYS, record, 1), ["b"])
        self.assertEqual(sweep.pick(self.ORDERED, self.KEYS, record, 5), ["b", "d"])

    def test_one_named_mutant_runs_whatever_the_record_holds(self):
        record = {"tested": dict.fromkeys("ABCD", "caught")}
        self.assertEqual(sweep.pick(self.ORDERED, self.KEYS, record, 1, only="c"), ["c"])
        self.assertEqual(sweep.pick(self.ORDERED, self.KEYS, record, 1, only="z"), [])


class TestOpenIssues(unittest.TestCase):
    def test_bodies_and_comments_in_each_form_the_workflow_or_github_gives(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump([{"number": 3, "body": "b3", "comments": ["c1", {"body": "c2"}, {"body": None}]},
                       {"number": 4, "body": None, "comments": 2}], f)
        self.addCleanup(os.remove, f.name)
        self.assertEqual(sweep.load_open_issues(f.name), [(3, ["b3", "c1", "c2", ""]), (4, [""])])
        self.assertEqual(sweep.load_open_issues(None), [])

    def test_an_issue_without_a_number_is_refused(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump([{"body": "x"}], f)
        self.addCleanup(os.remove, f.name)
        with self.assertRaises(ValueError):
            sweep.load_open_issues(f.name)


def missed(file, n, line):
    return {"mutant": f"m.x_f__mutmut_{n}", "file": file, "line": line, "desc": "a -> b", "verdict": "missed",
            "key": f"{file}::m.x_f__mutmut_{n}::0"}


class TestIssueActions(unittest.TestCase):
    HEAD = "0123456789abcdef0123"

    def result(self, verdicts, reported=()):
        return {"head": self.HEAD, "verdicts": verdicts, "record": {"tested": {}, "reported": list(reported)}}

    def actions(self, result, issues=()):
        return sweep.issue_actions(result, list(issues), lambda v, head: f"repro {head} {v['mutant']}")

    def test_one_issue_per_file_each_mutant_once_caught_ones_left_out(self):
        caught = dict(missed("a.py", 9, 1), verdict="caught")
        out = self.actions(self.result([missed("b.py", 1, 4), missed("a.py", 2, 5), missed("b.py", 3, 6), caught]))
        self.assertEqual([(a["action"], a["file"]) for a in out["issues"]], [("create", "a.py"), ("create", "b.py")])
        body = out["issues"][1]["body"]
        self.assertTrue(body.startswith("<!-- mech-sweep file: b.py -->\nThe scheduled mutation sweep (#132) found "
                                        "mutants of `b.py` that no test kills, the whole suite included, at "
                                        "0123456789ab.\n\n"), body)
        self.assertIn("- `b.py:4`: `a -> b` (mutant `m.x_f__mutmut_1`)\n  reproduce: `repro 0123456789abcdef0123 "
                      "m.x_f__mutmut_1`\n  <!-- mech-sweep mutant: b.py::m.x_f__mutmut_1::0 -->\n- `b.py:6`", body)
        self.assertNotIn("mutmut_9", "".join(a["body"] for a in out["issues"]))
        self.assertEqual(out["record"]["reported"], ["a.py::m.x_f__mutmut_2::0", "b.py::m.x_f__mutmut_1::0",
                                                     "b.py::m.x_f__mutmut_3::0"])

    def test_a_mutant_the_record_reported_is_not_named_again(self):
        out = self.actions(self.result([missed("a.py", 1, 4)], reported=["a.py::m.x_f__mutmut_1::0"]))
        self.assertEqual(out["issues"], [])

    def test_only_an_issue_body_holding_the_file_marker_takes_the_comment(self):
        issues = [(5, ["about a.py", "<!-- mech-sweep file: a.py -->"]), (6, ["<!-- mech-sweep file: a.py -->"])]
        (act,) = self.actions(self.result([missed("a.py", 1, 4)]), issues)["issues"]
        self.assertEqual((act["action"], act["issue"]), ("comment", 6))
        self.assertTrue(act["body"].startswith("More mutants of `a.py` that no test kills, the whole suite included, "
                                               "at 0123456789ab:\n\n- `a.py:4`"), act["body"])


class TestRepro(unittest.TestCase):
    def test_the_command_reruns_the_one_mutant_at_the_commit_from_the_repo_root(self):
        repro = sweep.repro_command(["tests/**", "it/*.py"], "pkg")
        self.assertEqual(repro({"file": "pkg/src/m.py", "mutant": "src.m.x_f__mutmut_1"}, "abc"),
                         "python3 -I scripts/mech-review.py sweep --repo . --head abc --paths pkg/src/m.py "
                         "--test-paths 'tests/**' --test-paths 'it/*.py' --project-dir pkg --mutant src.m.x_f__mutmut_1")


if __name__ == "__main__":
    unittest.main()
