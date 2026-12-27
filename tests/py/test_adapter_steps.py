"""adapter_file.parse checks a file step by step: what one step hands to the next, and which of two bad values is named
(the one whose step comes first). Pure: the dicts are what tomllib would read."""
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review.adapter_file import AdapterFileError, parse


def a_file(**top):
    """a valid adapter file that uses every step, with these tables in place of its own"""
    return dict({
        "format": 1, "name": "mini", "extensions": [".mini"],
        "lexer": a_lexer(),
        "tests": {"style": "calls", "cases": ["test"]},
        "asserts": {"chain": [{"start": "expect", "eq": ["toBe"]}], "call": [{"names": ["same"], "kind": "other"}]},
        "commands": {"install": "", "build": "", "lint": "", "test": "run-tests"},
        "run": a_run(),
        "mutation": {"tool": a_tool()},
    }, **top)


def a_lexer(**keys):
    return dict({"block_style": "braces", "brackets": ["()", "{}"], "line_comments": ["#"],
                 "strings": [{"quote": '"', "escape": "\\"}], "regex": {"delimiter": "/", "after": "("}}, **keys)


def a_run(**keys):
    return dict({"test": ["{name}"], "name": {"any": ".*", "placeholders": "%s"}, "runner": [{"name": "fast"}],
                 "outcome": {"passed": r"(\d+) passed", "failed": r"(\d+) failed"}}, **keys)


def a_tool(**keys):
    return dict({"name": "stryker", "command": "stryker", "args": ["{mutate}"], "mutate": "{file}:{first}-{last}",
                 "report": "out/report.json", "format": "mutation-testing-elements", "os": ["linux"],
                 "runners": {"fast": {}}}, **keys)


class Steps(unittest.TestCase):
    def err(self, data):
        with self.assertRaises(AdapterFileError) as e:
            parse(data)
        return str(e.exception)

    def test_the_lexer_reads_a_regex_literal_as_the_file_declares_it(self):
        text = "(/a)/)"
        self.assertEqual(parse(a_file()).parse_error(text), None)
        self.assertNotEqual(parse(a_file(lexer=a_lexer(regex={"delimiter": "/"}))).parse_error(text), None)

    def test_a_run_runner_without_a_name_in_words_is_no_name_to_want(self):
        for bad in ("fast", {}, {"name": 1}):
            with self.subTest(bad=bad):
                data = a_file(run=a_run(runner=[bad, {"name": "slow"}]))
                self.assertEqual(self.err(data), "mutation.tool.runners.fast: not a [[run.runner]] name: want slow")

    def test_a_parsers_skipped_text_has_the_name_alone(self):
        parser = {"command": "mini-facts", "installer": "gem", "package": "mini-facts", "version": "1.2.3"}
        data = {"format": 1, "name": "mini", "extensions": [".mini"], "parser": dict(parser, skipped_text="{x} skipped")}
        self.assertEqual(self.err(data), "parser.skipped_text: unknown placeholder `{x}`: want `{name}`")

    def test_of_two_bad_values_the_first_steps_is_named(self):
        cases = [
            ("extensions", a_file(extensions=[], lexer={})),
            ("lexer.brackets", a_file(lexer=a_lexer(brackets=["()"], member="::"))),
            ("lexer.member", a_file(lexer=a_lexer(member="::", strings=1))),
            ("lexer.strings", a_file(lexer=a_lexer(strings=1, regex={}))),
            ("lexer.regex.delimiter", a_file(lexer=a_lexer(regex={}, member="x"))),
            ("lexer.member", a_file(lexer=a_lexer(member="x", unicode_escapes=1), tests={})),
            ("asserts.chain[0].eq", a_file(asserts={"chain": [{"start": "expect", "eq": []}], "call": [{}]})),
            ("mutation.tool.args[0]", a_file(mutation={"tool": a_tool(args=["{x}"], mutate_join="")})),
            ("run.name.any", a_file(mutation={}, run=a_run(name={"any": 1}, runner=1))),
            ("run.runner", a_file(mutation={}, run=a_run(runner=1, list=1))),
            ("run.list", a_file(run=a_run(list=1, outcome={}))),
        ]
        for field, data in cases:
            with self.subTest(field=field):
                self.assertEqual(self.err(data).split(": ")[0], field)


if __name__ == "__main__":
    unittest.main()
