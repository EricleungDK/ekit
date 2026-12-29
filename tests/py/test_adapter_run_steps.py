"""What a stack's adapter file reads, step by step: a test's modifiers and the markers they give it, the verdict of one
run, the facts a parser command prints, and the record of its install. Pure, but for the record's file and the command."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import parser_cmd
from scripts.mech_review.adapter_file import parse


def a_file(outcome=None, **tests):
    """a valid adapter file with these keys in [tests] and, given outcome, a [run] side that reads a run by it"""
    lexer = {"block_style": "braces", "brackets": ["()", "{}"], "line_comments": ["#"], "member": ".",
             "strings": [{"quote": '"', "escape": "\\"}]}
    run = {"commands": {"install": "", "build": "", "lint": "", "test": "t"},
           "run": {"test": ["{name}"], "outcome": outcome}} if outcome else {}
    return parse({"format": 1, "name": "mini", "extensions": [".mini"], "lexer": lexer,
                  "tests": dict({"style": "calls", "cases": ["test"]}, **tests),
                  "asserts": {"call": [{"names": ["same"], "kind": "other"}]}, **run})


class Markers(unittest.TestCase):
    def marks(self, text, **tests):
        return [(t.name, t.markers) for t in a_file(groups=["suite"], **tests).test_fns(text)]

    def test_a_word_listed_as_skip_or_only_marks_its_test(self):
        words = {"cases": ["test", "xtest", "ftest"], "skip": ["xtest"], "only": ["ftest"]}
        self.assertEqual(self.marks('test("a", {}) xtest("b", {}) ftest("c", {})', **words),
                         [("a", []), ("b", ["ignore"]), ("c", ["only"])])

    def test_a_modifier_anywhere_in_the_chain_marks_its_test(self):
        mods = {"skip_modifiers": ["skip"], "only_modifiers": ["only"]}
        self.assertEqual(self.marks('test.skip("a", {}) test.slow.only("b", {}) test.only.slow.skip("c", {}) '
                                    'test.slow("d", {}) test("e", {})', **mods),
                         [("a", ["ignore"]), ("b", ["only"]), ("c", ["ignore", "only"]), ("d", []), ("e", [])])

    def test_a_file_that_lists_no_word_and_no_modifier_marks_nothing(self):
        self.assertEqual(self.marks('test.skip("a", {}) test.only("b", {})'), [("a", []), ("b", [])])

    def test_a_chain_that_ends_in_no_word_is_no_call(self):
        self.assertEqual(self.marks('test.("a", {}) test.skip.("b", {}) test("c", {})'), [("c", [])])

    def test_a_word_in_the_call_is_no_modifier(self):
        self.assertEqual(self.marks("test(skip, {}) test(only)", skip_modifiers=["skip"], only_modifiers=["only"]),
                         [("skip", []), ("only", [])])

    def test_every_group_around_a_test_gives_it_its_marker(self):
        mods = {"skip_modifiers": ["skip"], "only_modifiers": ["only"]}
        text = 'suite.skip("S", { suite.only("T", { test("a", {}) }) test("b", {}) }) suite("U", { test("c", {}) })'
        self.assertEqual(self.marks(text, **mods),
                         [("S > T > a", ["ignore", "only"]), ("S > b", ["ignore"]), ("U > c", [])])

    def test_fewer_arguments_than_min_args_is_a_skipped_test_and_a_group_needs_none(self):
        text = 'suite("S", { test("a") test("b", {}) }) test()'
        self.assertEqual(self.marks(text, min_args=2), [("S > a", ["ignore"]), ("S > b", []), ("", ["ignore"])])
        self.assertEqual(self.marks(text), [("S > a", []), ("S > b", []), ("", [])])
        self.assertEqual(self.marks('suite({ test("b", {}) })', min_args=2), [('{ test("b", {}) } > b', [])])

    def test_a_table_modifier_takes_the_call_after_its_table(self):
        self.assertEqual(self.marks('test.each("t")("a", {}) test.each("no call after it")',
                                    table_modifiers=["each"]), [("a", [])])


class Outcome(unittest.TestCase):
    COUNTS = {"passed": r"(\d+) passed", "failed": r"(\d+) failed", "skipped": r"(\d+) skipped", "build": "no build",
              "no_test": "no such test", "env": "not installed"}

    def verdicts(self, adapter, runs):
        return [adapter.outcome(rc, out) for rc, out in runs]

    def test_counts_come_before_every_pattern(self):
        a = a_file(self.COUNTS)
        self.assertEqual(self.verdicts(a, [
            (0, "1 passed, 1 failed"), (0, "1 passed, no build"), (1, "1 passed"), (0, "1 passed, not installed"),
            (1, "0 passed, no build"), (1, "1 skipped, no such test"), (1, "1 skipped"), (0, "0 passed"),
            (1, "0 passed")]), ["fail", "pass", "fail", "pass", "build", "none", "none", "none", "error"])

    def test_with_no_count_the_patterns_decide_env_first(self):
        a = a_file(self.COUNTS)
        self.assertEqual(self.verdicts(a, [
            (1, "not installed, no build, no such test"), (1, "no build, no such test"), (0, "no such test"),
            (0, "hello"), (0, None), (None, "1 passed"), ("timeout", "1 passed")]),
                         ["env", "build", "none", "error", "error", "env", "timeout"])

    def test_counts_are_read_in_the_last_summary_line_alone(self):
        a = a_file(dict(self.COUNTS, summary=r"sum: (.*)"))
        self.assertEqual(self.verdicts(a, [
            (0, "sum: 1 failed\nsum: 1 passed\n1 failed"), (1, "1 passed"), (1, "1 passed, not installed"),
            (1, "sum: 0 passed\nno build")]), ["pass", "error", "env", "build"])


TEXT = "\n" * 9  # ten lines


def a_test(**keys):
    return dict({"name": "t", "line": 2, "end_line": 5, "markers": ["only", "ignore"], "body": [3, 4],
                 "calls": ["f", "g", "f"]}, **keys)


def an_assert(**keys):
    return dict({"line": 3, "test": "t", "owner": "f", "kind": "eq", "left": "a", "right": "b\n", "text": "a ==\n b"},
                **keys)


def a_suppression(**keys):
    return dict({"line": 6, "end_line": 7, "kind": "off", "lints": "rule", "reason": True}, **keys)


def a_skip(**keys):
    return dict({"line": 8, "end_line": 9, "marker": "no mutants"}, **keys)


def facts(**lists):
    return dict({"format": 1, "parse_error": None, "tests": [a_test()], "asserts": [an_assert()],
                 "suppressions": [a_suppression()], "mutation_skips": [a_skip()]}, **lists)


class Facts(unittest.TestCase):
    def read(self, **lists):
        return parser_cmd.check(json.dumps(facts(**lists)).encode(), TEXT)

    def test_each_list_is_read_whole_and_in_order(self):
        other = an_assert(line=9, test=None, owner=None, kind="other", left=None, right=None)
        got = self.read(tests=[a_test(), a_test(line=6, end_line=6, markers=[], body=None, calls=[])],
                        asserts=[an_assert(line=6), other], suppressions=[a_suppression(), a_suppression(reason=False)],
                        mutation_skips=[a_skip(), a_skip(line=1, end_line=1)])
        self.assertEqual(got, {
            "parse_error": None,
            "tests": [("t", 2, 5, ["only", "ignore"], (3, 4), {"f", "g"}), ("t", 6, 6, [], None, set())],
            "asserts": [(6, "t", "f", "eq", "a", "b\n", "a ==\n b"), (9, None, None, "other", None, None, "a ==\n b")],
            "suppressions": [(6, 7, "off", "rule", True), (6, 7, "off", "rule", False)],
            "mutation_skips": [(8, 9, "no mutants"), (1, 1, "no mutants")]})

    def test_a_parse_error_is_read_and_the_lists_are_still_checked(self):
        error = {"line": 4, "message": "a\nb"}
        self.assertEqual(self.read(parse_error=error, tests=[], asserts=[], suppressions=[], mutation_skips=[]),
                         {"parse_error": (4, "a\nb"), "tests": [], "asserts": [], "suppressions": [],
                          "mutation_skips": []})
        self.assertEqual(self.refused(parse_error=error, mutation_skips=[a_skip(line=0)]),
                         "mutation_skips[0].line: want a whole number from 1 to 10")

    def refused(self, **lists):
        with self.assertRaises(parser_cmd.ParserError) as e:
            self.read(**lists)
        said = str(e.exception)
        self.assertTrue(said.startswith("printed facts the schema refuses: "), said)
        return said.partition("refuses: ")[2]

    def test_a_bad_entry_is_named_by_its_list_and_place(self):
        for lists, want in (
                ({"tests": [a_test(end_line=11)]}, "tests[0].end_line: want a whole number from 2 to 10"),
                ({"tests": [a_test(), a_test(body=[2, 6])]}, "tests[1].body[1]: want a whole number from 2 to 5"),
                ({"tests": [a_test(markers=["only", "only"])]}, "tests[0].markers[1]: `only` given twice"),
                ({"asserts": [an_assert(test="u")]}, "asserts[0].test: `u` is not a name in tests"),
                ({"asserts": [an_assert(line=6)]}, "asserts[0].line: 6 is outside test `t` (lines 2 to 5)"),
                ({"asserts": [an_assert(line=11)]}, "asserts[0].line: want a whole number from 1 to 10"),
                ({"asserts": [an_assert(kind="other")]},
                 "asserts[0]: kind other has no operands: want left and right null"),
                ({"suppressions": [a_suppression(end_line=11)]},
                 "suppressions[0].end_line: want a whole number from 6 to 10"),
                ({"mutation_skips": [a_skip(end_line=11)]},
                 "mutation_skips[0].end_line: want a whole number from 8 to 10")):
            with self.subTest(want=want):
                self.assertEqual(self.refused(**lists), want)

    def test_of_two_bad_lists_the_first_is_named(self):
        bad = {"tests": [a_test(line=0)], "asserts": [an_assert(line=0)], "suppressions": [a_suppression(line=0)],
               "mutation_skips": [a_skip(line=0)]}
        for name in list(bad):
            self.assertEqual(self.refused(**bad), f"{name}[0].line: want a whole number from 1 to 10")
            del bad[name]


class Command(unittest.TestCase):
    def run_it(self, code, **kwargs):
        return parser_cmd.run([sys.executable, "-c", code], "a.mini", TEXT, 60, **kwargs)

    def test_the_command_gets_the_text_the_path_and_the_added_environment(self):
        code = ("import json, os, sys\n"
                "said = [os.environ['ADDED'], sys.argv[1], repr(sys.stdin.read())]\n"
                f"print(json.dumps(dict({facts()!r}, mutation_skips=[\n"
                "    {'line': 1, 'end_line': 1, 'marker': m} for m in said])))\n")
        got = self.run_it(code, extra_env={"ADDED": "yes"})
        self.assertEqual([m for _, _, m in got["mutation_skips"]], ["yes", parser_cmd.as_path("a.mini"), repr(TEXT)])

    def test_a_command_that_never_ends_is_stopped(self):
        with self.assertRaises(parser_cmd.ParserError) as e:
            parser_cmd.run([sys.executable, "-c", "import time; time.sleep(5)"], "a.mini", TEXT, 0.2)
        self.assertEqual(str(e.exception), "timed out after 0.2s")

    def test_a_word_inside_a_root_is_refused_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as root:
            ran = os.path.join(root, "ran")
            with self.assertRaises(parser_cmd.ParserError) as e:
                parser_cmd.run([sys.executable, "-c", f"open({ran!r}, 'w')", f"--config={root}/x"], "a.mini", TEXT, 60,
                               roots=(root,))
            self.assertIn("is inside the checkout", str(e.exception))
            self.assertFalse(os.path.exists(ran))


PARSER = {"installer": "pip", "package": "mini-facts", "version": "1.0.0"}


class Record(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.steps = parser_cmd.install_steps(PARSER, self.home)
        os.makedirs(os.path.dirname(parser_cmd.record_path(PARSER, self.home)))

    def read(self, raw):
        with open(parser_cmd.record_path(PARSER, self.home), "wb") as f:
            f.write(raw)
        return parser_cmd.record(PARSER, self.home)

    def failure(self, **keys):
        return {"steps": self.steps,
                "failed": dict({"step": 2, "argv": self.steps[1], "status": 1, "output": ""}, **keys)}

    def test_a_record_install_writes_is_given_back(self):
        for rec in ({"steps": self.steps, "failed": None}, self.failure(), self.failure(status="did not finish"),
                    self.failure(step=1, argv=self.steps[0], status="cannot run: no such file", output="out")):
            with self.subTest(rec=rec):
                self.assertEqual(self.read(json.dumps(rec).encode()), (rec, None))

    def test_a_field_install_never_writes_is_named(self):
        for keys, why in (({"step": 3}, "`failed.step` is no step number of its 2 steps"),
                          ({"argv": self.steps[0]}, "`failed.argv` is not that step's argv"),
                          ({"status": 0}, "`failed.status` is no failing exit code or reason"),
                          ({"status": "cannot run: "}, "`failed.status` is no failing exit code or reason"),
                          ({"output": None}, "`failed.output` is not text")):
            with self.subTest(keys=keys):
                self.assertEqual(self.read(json.dumps(self.failure(**keys)).encode()), (None, why))
        self.assertEqual(self.read(json.dumps({"steps": self.steps, "failed": 1}).encode()),
                         (None, "`failed` is neither null nor an object"))

    def test_a_record_at_the_byte_cap_is_read_and_one_past_it_is_not(self):
        rec = {"steps": self.steps, "failed": None}
        raw = json.dumps(rec).encode()
        self.assertEqual(self.read(raw.ljust(parser_cmd.RECORD_MAX)), (rec, None))
        self.assertEqual(self.read(raw.ljust(parser_cmd.RECORD_MAX + 1)), (None, "larger than 16384 bytes"))

    def test_the_records_file_is_closed_when_it_was_read_and_when_the_read_failed(self):
        real, closed = os.close, []

        def close(fd):
            closed.append(fd)
            real(fd)

        with mock.patch.object(os, "close", close):
            self.assertEqual(self.read(b"{}")[0], None)
            self.assertEqual(len(closed), 1)
            with mock.patch.object(os, "read", side_effect=OSError(5, "Input/output error")):
                self.assertEqual(self.read(b"{}"), (None, "Input/output error"))
            self.assertEqual(len(closed), 2)


if __name__ == "__main__":
    unittest.main()
