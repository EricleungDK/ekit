"""The PR comment renders no PR-controlled text live: every field the comment prints is inert after rendering, wherever
it is cut. The checks read the rendered markdown the way a CommonMark/GFM reader would: code spans by the spec's rule
(a backtick run closed by the next run of the same length), table rows by their unescaped pipes, fences by their
delimiter line."""
import copy
import json
import re
import unicodedata
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import comment
from scripts.mech_review.report import summarize

SHA = "a" * 40
HEADINGS = ("## mech-review", "### JSON")
TABLE_HEADERS = ("| id | severity | file:line | problem | forbidden |",
                 "| id | stack | severity | file:line | problem | forbidden |",
                 "| stack | adapter | project dir | result |")
# live outside a code span (`\|` is taken out first): a mention, HTML, an entity, emphasis, strikethrough, math, an
# escape, a link or image, an autolink, an issue reference
LIVE = re.compile(r"[@<&~$\\*]|\]\(|://|(?i:www\.)|#\d|(?i:\bgh-\d)")
BLOCK_START = re.compile(r"^( {4}|\t| {0,3}(#|>|[-*+](\s|$)|\d+[.)](\s|$)|=+\s*$|-+\s*$|`{3}|~{3}|\|))")
INVISIBLE = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")


def split_spans(line):
    """(text outside code spans, [span contents]) by CommonMark's rule, a backslash escaping the next character outside
    a span; None when a backtick run is left open."""
    out, inner, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            out.append(line[i:i + 2])
            i += 2
        elif c == "`":
            j = i
            while j < len(line) and line[j] == "`":
                j += 1
            close = re.compile(r"(?<!`)" + line[i:j] + r"(?!`)").search(line, j)
            if not close:
                return None
            inner.append(line[j:close.start()])
            i = close.end()
        else:
            out.append(c)
            i += 1
    return "".join(out), inner


def pipes(line):
    """the cell delimiters of a table row: pipes not escaped by an odd run of backslashes"""
    return len(re.findall(r"(?<!\\)(?:\\\\)*\|", line))


def problems(body, env):
    """Every way the rendered comment lets text render live; [] when it is inert."""
    found = []
    for ch in body:
        if unicodedata.category(ch) in INVISIBLE and ch != "\n":
            found.append(f"invisible character emitted: U+{ord(ch):04X}")
    lines = body.split("\n")
    if lines[0] != comment.MARKER:
        found.append("the marker is not the first line")
    fence, header, table = None, None, None
    for n, line in enumerate(lines):
        if fence is not None:
            if re.fullmatch(r" {0,3}(`{3,}|~{3,})\s*", line) and line.strip()[0] == fence[0] and len(line.strip()) >= len(fence):
                if line != fence:
                    found.append(f"line {n}: a field closes the fence: {line!r}")
                fence = None
            elif fence_kind == "json":
                json_lines.append(line)
            elif not line.startswith("/mech-waive "):
                found.append(f"line {n}: a waive block holds a line that is not a waive line: {line!r}")
            continue
        m = re.fullmatch(r"(`{3,})(json)?", line)
        if m:
            fence, fence_kind, json_lines = m.group(1), m.group(2), []
            continue
        if n == 0 or line in HEADINGS or not line:
            table = None if not line else table
            continue
        if line in TABLE_HEADERS:
            header, table = line, None
            continue
        if header is not None and re.fullmatch(r"\|(-+\|)+", line):
            table, header = pipes(lines[n - 1]), None
            continue
        header = None
        if table is not None:
            if pipes(line) != table:
                found.append(f"line {n}: a table row with {pipes(line)} cell delimiters, not {table}: {line!r}")
        elif BLOCK_START.match(line):
            found.append(f"line {n}: starts a block: {line!r}")
        parts = split_spans(line)
        if parts is None:
            found.append(f"line {n}: a code span left open: {line!r}")
            continue
        outside = parts[0].replace("\\|", "")
        if line.startswith("**") and line.endswith("**"):
            outside = outside[2:-2]
        if re.fullmatch(r"_showing first \d+ of \d+ entries_", line):
            outside = ""
        live = LIVE.search(outside)
        if live:
            found.append(f"line {n}: live {live.group(0)!r} outside a code span: {line!r}")
        for u in re.finditer(r"_", outside):
            a, b = outside[u.start() - 1:u.start()], outside[u.end():u.end() + 1]
            if not (a.isalnum() and b.isalnum()):
                found.append(f"line {n}: an emphasis underscore outside a code span: {line!r}")
    if fence is not None:
        found.append("a fence is left open")
    return found


def entry(**fields):
    e = {"id": "R2-deadbeef", "check": "R2", "class": "agent-fixable", "severity": "fail", "file": "tests/a.rs",
         "line": 7, "problem": "removed test fn b", "hint": "restore it", "forbidden": "deleting tests"}
    e.update(fields)
    return e


def envelope(entries, **checks):
    all_checks = {c: {"status": "skipped", "note": "not run"} for c in ("R1", "R3", "R4")}
    all_checks["R2"] = {"status": "fail" if entries else "pass", "note": ""}
    all_checks.update(checks)
    return {"ekit": "0", "base": "b" * 40, "head": SHA, "checks": all_checks, "entries": list(entries),
            "summary": summarize(SHA, all_checks, entries)}


class Inert(unittest.TestCase):
    def assertInert(self, env):
        body = comment.render(env)
        self.assertEqual(problems(body, env), [], body)
        return body


class TestTableCells(Inert):
    def test_a_problem_cut_inside_its_code_span_leaves_no_span_open_and_no_ping(self):
        problem = "parser failed (cannot run: `@octocat <img src=x> **bold** " + "Z" * 300 + "`)"
        body = self.assertInert(envelope([entry(problem=problem)]))
        self.assertIn("@octocat", body)


if __name__ == "__main__":
    unittest.main()
