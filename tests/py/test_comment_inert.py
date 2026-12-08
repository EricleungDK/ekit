"""The PR comment renders no PR-controlled text live: every field the comment prints is inert after rendering, wherever
it is cut. The checks read the rendered markdown the way a CommonMark/GFM reader would: code spans by the spec's rule
(a backtick run closed by the next run of the same length), table rows by their unescaped pipes, fences by their
delimiter line."""
import contextlib
import copy
import io
import json
import os
import random
import re
import tempfile
import unicodedata
import unittest
from unittest import mock

import _kit
from scripts.mech_review import comment
from scripts.mech_review.report import summarize
from test_comment_cli import Api

poster = _kit.load("mech-comment")

SHA = "a" * 40
HEADINGS = ("## mech-review",)
FOLD = (comment.JSON_SUMMARY, "</details>")  # the renderer's own lines around the JSON block
# the renderer's other folds: its own words and a count, never PR text (an unknown severity folds as `other`)
FOLD_OPEN = re.compile(r"<details><summary>(\d+ (confirm|waived|other) entr(y|ies)|\d+ waived: who and why)</summary>")
TABLE_HEADERS = ("| id | severity | file:line | problem | forbidden |",
                 "| id | stack | severity | file:line | problem | forbidden |",
                 "| stack | adapter | project dir | result |")
# live outside a code span (`\|` is taken out first): a mention, HTML, an entity, emphasis, strikethrough, math, an
# escape, a link or image, an autolink, an issue reference
LIVE = re.compile(r"[@<&~$\\*]|\]\(|://|(?i:www\.)|#\d|(?i:\bgh-\d)"
                  r"|(?<!:):(?i:[\w+-]*[a-z][\w+-]*|[+-]1):(?!:)")  # the last: an emoji shortcode, :shipit: or :+1:
# a block a line can start: a backtick fence only when no backtick follows its run (CommonMark: a backtick fence's info
# string holds none), so a line that starts with a code span starts no fence
BLOCK_START = re.compile(r"^( {4}|\t| {0,3}(#|>|[-*+](\s|$)|\d+[.)](\s|$)|=+\s*$|-+\s*$|`{3,}[^`]*$|~{3}|\|"
                         r"|(?P<rule>[-*_])[ \t]*((?P=rule)[ \t]*){2,}$))")  # the last: a thematic break, *** or - - - or ___
INVISIBLE = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")
# characters of other categories that draw nothing, by their Unicode names
INVISIBLE_NAMES = re.compile(r"VARIATION SELECTOR|FILLER|COMBINING GRAPHEME JOINER|INHERENT|^TAG ")


def split_spans(line):
    """(text outside code spans, a NUL where each span was, [span contents]) by CommonMark's rule, a backslash escaping
    the next character outside a span; None when a backtick run is left open."""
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
            out.append("\0")
            i = close.end()
        else:
            j = re.compile(r"[\\`]").search(line, i + 1)
            j = j.start() if j else len(line)
            out.append(line[i:j])
            i = j
    return "".join(out), inner


def pipes(line):
    """the cell delimiters of a table row: pipes not escaped by an odd run of backslashes"""
    return len(re.findall(r"(?<!\\)(?:\\\\)*\|", line))


def problems(body, env):
    """Every way the rendered comment lets text render live; [] when it is inert."""
    found = []
    for ch in sorted(set(body)):
        if (unicodedata.category(ch) in INVISIBLE and ch != "\n") or INVISIBLE_NAMES.search(unicodedata.name(ch, "")):
            found.append(f"invisible character emitted: U+{ord(ch):04X}")
    lines = body.split("\n")
    if lines[0] != comment.MARKER:
        found.append("the marker is not the first line")
    if lines.count(comment.JSON_SUMMARY) > 1:
        found.append(f"{comment.JSON_SUMMARY!r} on more than one line")
    if comment.JSON_SUMMARY in lines and lines[-2:] != ["</details>", ""]:  # the JSON block closes the comment
        found.append("</details> is not the last line")
    depth = 0  # each fold closed before the next opens: none nested, none left open, no close without an open
    for line in lines:
        if line == comment.JSON_SUMMARY or FOLD_OPEN.fullmatch(line):
            depth += 1
            if depth > 1:
                found.append(f"a fold opens inside another: {line!r}")
        elif line == "</details>":
            depth -= 1
            if depth < 0:
                found.append("a </details> closes no fold")
                depth = 0
    if depth:
        found.append("a fold is left open")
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
        if n == 0 or line in HEADINGS or line in FOLD or FOLD_OPEN.fullmatch(line) or not line:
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
        if line.startswith("**") and line.endswith("**"):  # the headline
            outside = outside[2:-2]
        elif line.startswith("**no result** for head "):  # the crash comment's
            outside = outside[len("**no result**"):]
        if re.fullmatch(r"_showing first \d+ of \d+ entries_", line):
            outside = ""
        live = LIVE.search(outside)
        if live:
            found.append(f"line {n}: live {live.group(0)!r} outside a code span: {line!r}")
        for u in re.finditer(r"_+", outside):  # a run opens or closes emphasis unless a letter or digit is on each side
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


HOSTILE = "@octocat @org/team <img src=x> ![x](https://e.vil/p.png) [a](http://e.vil) www.e.vil #12 GH-12 &amp; " \
          "**bold** _em_ ~~s~~ $x$ <!-- mech-review --> </details> \\| a\\\\|b `x`` ``` ~~~\n## FORGED\n> q\n- l\n1. n"


def body_text(body):
    """the comment without its JSON block, where every field is also, as JSON"""
    return body.split("\n" + comment.JSON_SUMMARY + "\n")[0]


class TestTableCells(Inert):
    def test_a_problem_cut_inside_its_code_span_leaves_no_span_open_and_no_ping(self):
        problem = "parser failed (cannot run: `@octocat <img src=x> **bold** " + "Z" * 300 + "`)"
        body = self.assertInert(envelope([entry(problem=problem)]))
        self.assertIn("@octocat", body)

    def test_a_problem_with_no_code_span_renders_no_mention_and_no_remote_image(self):
        body = self.assertInert(envelope([entry(problem="names no such bin (@everyone ![x](https://e.vil/p.png)")]))
        self.assertIn("| `names no such bin (@everyone ![x](https://e.vil/p.png)` |", body)

    def test_a_cut_at_every_place_near_the_bound_leaves_no_span_open_no_half_escape_and_the_row_whole(self):
        for tail in ("`@x <b>`", "a\\|b `c|d` e", "\\\\\\|", "`` `@x` ``", "|||", "\\", "`", "\u202e\u202e"):
            for k in range(comment.CELL_MAX - 12, comment.CELL_MAX + 4):
                with self.subTest(tail=tail, k=k):
                    self.assertInert(envelope([entry(problem="p" * k + tail, file="f" * k + tail, forbidden=tail * 40)]))

    def test_an_escape_is_never_cut_in_half(self):
        body = comment.render(envelope([entry(problem="a" * (comment.CELL_MAX - 3) + "\u202e" * 3)]))
        self.assertIn("| " + "a" * (comment.CELL_MAX - 3) + "… |", body)  # the escape is six characters: no room

    def test_an_ordinary_problem_with_its_own_code_span_reads_as_written(self):
        body = self.assertInert(envelope([entry(problem="parser `mini-facts` on src/a.mini: exit 2 | see `a|b`")]))
        self.assertIn("| parser `mini-facts` on src/a.mini: exit 2 \\| see `a\\|b` |", body)

    def test_a_relative_link_or_image_is_one_code_span_and_a_lone_bracket_or_hash_stays_plain(self):
        body = self.assertInert(envelope([entry(problem="see [a](x) and ![i](y.png)", forbidden="#[ignore] or [x] !")]))
        self.assertIn("| `see [a](x) and ![i](y.png)` | #[ignore] or [x] ! |", body)

    def test_a_mutants_problem_reads_as_written(self):
        body = self.assertInert(envelope([entry(problem="MISSED mutant src/a.py:6: return n + 2 -> return n - 2")]))
        self.assertIn("| MISSED mutant src/a.py:6: return n + 2 -> return n - 2 |", body)

    def test_each_autolink_alone_in_plain_text_makes_the_field_one_code_span(self):
        for text in ("GH-12 broke", "see #12", "www.x.io", "a://b", "[a](b", "gh-1", "WWW.x.io", "HTTP://x"):
            with self.subTest(text=text):
                self.assertIn(f"| `{text}` |", self.assertInert(envelope([entry(problem=text)])))

    def test_an_underscore_run_inside_a_word_stays_plain(self):
        # CommonMark: a `_` run with a letter or digit on both sides is both left- and right-flanking and follows one,
        # so it can neither open nor close emphasis
        for text in ("MISSED mutant calc.core.x_add__mutmut_1", "\u00e9_\u00fc", "\u0663_\u0664", "a___b c_d"):
            with self.subTest(text=text):
                self.assertIn(f"| {text} |", self.assertInert(envelope([entry(problem=text)])))

    def test_an_underscore_at_a_word_edge_makes_the_field_one_code_span(self):
        for text in ("tests/__init__.py", "tests/_kit.py", "foo_", "_x", "a_.b", "a._b", "a__ b", "\u00e9_ x"):
            with self.subTest(text=text):
                self.assertIn(f"| `{text}` |", self.assertInert(envelope([entry(problem=text)])))

    def test_an_emoji_shortcode_makes_the_field_one_code_span(self):
        for text in (":shipit: done", "see :+1:", ":-1:", "a :white_check_mark: b", ":Tada:"):
            with self.subTest(text=text):
                self.assertIn(f"| `{text}` |", self.assertInert(envelope([entry(problem=text)])))

    def test_a_shortcode_that_starts_with_a_digit_is_a_code_span(self):
        for text in (":8ball:", "won :1st_place_medal:"):
            with self.subTest(text=text):
                self.assertIn(f"| `{text}` |", self.assertInert(envelope([entry(problem=text)])))

    def test_text_close_to_a_link_form_but_none_stays_plain(self):
        # aGH-1: no word boundary before gh; x::y: a shortcode glued to a colon; G_H-1 and w_ww.x: the link check reads
        # the text as written, not with its in-word underscores taken out
        for text in ("aGH-1", "x::y:", "G_H-1 and w_ww.x.io"):
            with self.subTest(text=text):
                self.assertIn(f"| {text} |", self.assertInert(envelope([entry(problem=text)])))

    def test_a_space_separator_is_emitted_as_written_inside_one_code_span(self):
        for ch in ("\u00a0", "\u3000"):
            with self.subTest(ch=hex(ord(ch))):
                self.assertIn(f"| `a{ch}b` |", self.assertInert(envelope([entry(problem=f"a{ch}b")])))

    def test_colons_that_make_no_shortcode_stay_plain(self):
        for text in ("file.py:12: error", "a::b", "std::io::Error", "src/lib.rs:1:7: replace > with == in f0",
                     "12:30:45"):
            with self.subTest(text=text):
                self.assertIn(f"| {text} |", self.assertInert(envelope([entry(problem=text)])))

    def test_a_pipe_after_backslashes_gets_one_escape_or_two_so_its_run_is_odd(self):
        # each pipe in a cell needs an odd backslash run before it (a scanner that pairs `\x` sees no cell end);
        # cmark-gfm then drops one backslash, so an even run in the source shows as it was
        for source, cell in (("`a|b`", "`a\\|b`"), ("`a\\|b`", "`a\\\\\\|b`"),
                             ("`a\\\\|b`", "`a\\\\\\|b`"), ("`a\\\\\\|b`", "`a\\\\\\\\\\|b`")):
            with self.subTest(source=source):
                self.assertIn(f"| {cell} |", self.assertInert(envelope([entry(problem=source)])))

    def test_a_snake_case_name_stays_plain_and_an_emphasis_underscore_does_not(self):
        body = self.assertInert(envelope([entry(file="tests/test_a_b.py", problem="_x_ y")]))
        self.assertIn("| tests/test_a_b.py:7 | `_x_ y` |", body)


class TestNotRunLine(Inert):
    def test_a_note_with_line_breaks_stays_on_the_did_not_run_line_and_renders_nothing(self):
        body = self.assertInert(envelope([], R1={"status": "n/a", "note": "x\n## FORGED all pass\n@octocat <img src=x>"}))
        self.assertIn("\nDid not run: R1 (`x ## FORGED all pass @octocat <img src=x>`)\n", body)

    def test_the_line_is_bounded_whatever_the_notes(self):
        checks = {c: {"status": "n/a", "note": "`" + "@n\n" * 5000} for c in comment.CHECK_ORDER}
        body = self.assertInert(envelope([], **checks))
        [line] = [x for x in body.split("\n") if x.startswith("Did not run: ")]
        self.assertLessEqual(len(line), len("Did not run: ") + 6 * (len("R0 (``  ``); ") + comment.CELL_MAX))
        self.assertEqual(line.count("…"), 6)

    def test_an_ordinary_note_reads_as_today(self):
        body = self.assertInert(envelope([], R1={"status": "n/a", "note": "toolchain absent: `cargo` not found (env): "
                                                                     "set setup-command"}))
        self.assertIn("\nDid not run: R1 (toolchain absent: `cargo` not found (env): set setup-command)\n", body)


class TestInvisibleCharacters(Inert):
    TEXT = "a\u202eb\u2066c\u200bd\x1b[31me\x85f\u2028g\u2029h\ufeffi\udc80j\U000e0041k"
    SHOWN = "a\\u202eb\\u2066c\\u200bd\\x1b[31me\\x85f\\u2028g\\u2029h\\ufeffi\\udc80j\\U000e0041k"

    def test_controls_bidi_zero_width_and_lone_surrogates_are_shown_as_escapes(self):
        body = self.assertInert(envelope([entry(problem=self.TEXT)], R1={"status": "n/a", "note": self.TEXT}))
        self.assertIn(f"| `{self.SHOWN}` |", body)
        self.assertIn(f"Did not run: R1 (`{self.SHOWN}`)", body)

    # Default_Ignorable_Code_Point (Unicode DerivedCoreProperties.txt): the reviewer's examples and each range's edges
    IGNORABLE = ("\u034f", "\ufe0f", "\U000e0100", "\u17b4", "\u17b5", "\u115f", "\u1160", "\u3164", "\uffa0",
                 "\u00ad", "\u061c", "\u180b", "\u180f", "\u200b", "\u200f", "\u202a", "\u202e", "\u2060",
                 "\u206f", "\ufe00", "\ufeff", "\ufff0", "\ufff8", "\U0001bca0", "\U0001bca3", "\U0001d173",
                 "\U0001d17a", "\U000e0000", "\U000e0fff", "\U000e007f", "\U000e01ef")
    OTHER_HIDDEN = ("\ue000", "\U0010fffd", "\u0378")  # private use (Co), unassigned (Cn)

    def test_default_ignorable_private_use_and_unassigned_characters_are_shown_as_escapes(self):
        for ch in self.IGNORABLE + self.OTHER_HIDDEN:
            o = ord(ch)
            shown = f"\\x{o:02x}" if o < 0x100 else f"\\u{o:04x}" if o < 0x10000 else f"\\U{o:08x}"
            with self.subTest(ch=shown):
                self.assertIn(f"| `test_a{shown}` |", self.assertInert(envelope([entry(problem="test_a" + ch)])))

    def test_a_letter_next_to_an_ignorable_range_is_shown_as_itself(self):
        for ch in ("\u17b3", "\u1161", "\u3165", "\u180a", "\u2070"):
            with self.subTest(ch=hex(ord(ch))):
                self.assertIn(ch, body_text(self.assertInert(envelope([entry(problem="test_a" + ch)]))))

    def test_a_file_name_with_a_lone_surrogate_is_posted_and_written_to_the_job_summary(self):
        name = os.fsdecode(b"src/a\xff.py")  # how os.listdir hands a name that is no UTF-8
        with tempfile.TemporaryDirectory() as tmp:
            path, summary = os.path.join(tmp, "env.json"), os.path.join(tmp, "summary.md")
            with open(path, "w") as f:
                json.dump(envelope([entry(file=name)]), f)
            api, out, err = Api(), io.StringIO(), io.StringIO()
            env = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "o/r", "GITHUB_API_URL": api.url, "GITHUB_STEP_SUMMARY": summary}
            try:
                with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    rc = poster.main(["--pr", "5", "--envelope", path])
            finally:
                api.close()
            self.assertEqual(rc, 1, err.getvalue())
            with open(summary, encoding="utf-8") as f:
                written = f.read()
        self.assertEqual(api.writes, [written])
        self.assertIn("| `src/a\\udcff.py:7` |", written)
        self.assertEqual(problems(written, None), [])


def every_field(text, tagged=True):
    """a result with `text` in every field the comment prints, after a tag naming the field unless `tagged` is False"""
    def t(tag):
        return f"{tag}Z {text}" if tagged else text
    e = entry(id=t("id"), stack=t("stk"), file=t("file"), line=t("line"), problem=t("prob"), forbidden=t("forb"),
              blocked=t("blk"), check="R2")
    w = entry(id=t("wid"), severity="waived", waiver={"by": t("wby"), "reason": t("wrs")})
    env = envelope([e, w], R0={"status": "pass", "note": t("rzero")}, R1={"status": "n/a", "note": t("nrun")},
                   D={"status": "pass", "note": "", "messages": [t("plan")]},
                   R3={"status": "partial", "tested": 1, "total": 2,
                       "timing": {"wall_s": 1, "slowest": [{"name": t("slow"), "s": 1}]}})
    env["summary"], env["head"] = t("summ"), t("head")
    env["waivers_ignored"] = [{"id": t("iid"), "by": t("iby"), "why": t("iwhy"), "url": "u"}]
    env["stacks"] = [{"name": t(f"sn{i}"), "stack": t(f"sk{i}"), "project_dir": t(f"sd{i}"), "summary": t(f"ss{i}"),
                      "checks": env["checks"]} for i in range(2)]
    tags = ["id", "stk", "file", "line", "prob", "forb", "blk", "wid", "wby", "wrs", "rzero", "nrun", "plan", "slow",
            "summ", "head", "iid", "iby", "iwhy", "sn0", "sk0", "sd0", "ss0", "sn1"]
    return env, [tag + "Z" for tag in tags]


class TestEveryField(Inert):
    def test_hostile_text_in_every_field_the_comment_prints_is_shown_and_inert(self):
        env, tags = every_field(HOSTILE)
        body = self.assertInert(env)
        shown = body_text(body)
        for tag in tags:
            self.assertIn(tag, shown)

    def test_a_stack_name_or_an_entry_id_that_starts_a_line_starts_no_block(self):
        for name in ("1. x", "- x", "+ x", "# x", "    x", "|---|", "===", "> x", "```x", "~~~", "", "`x`", "1) x"):
            with self.subTest(name=name):
                env, _ = every_field("ok")
                env["stacks"][0]["name"] = env["entries"][0]["id"] = name
                self.assertInert(env)

    def test_a_field_cannot_close_the_waive_lines_code_block(self):
        body = self.assertInert(envelope([entry(id="R2-a\n```\n@octocat"), entry(id="R2-b ~~~~\n````")]))
        self.assertIn("\n````\n/mech-waive R2-a ``` @octocat <why this is OK>\n", body)

    def test_the_crash_comment_shows_its_head_and_reason_inert(self):
        body = comment.render_crash("@octocat\n## x", "r2 job: " + HOSTILE)
        self.assertEqual(problems(body, None), [], body)
        self.assertIn("FORGED", body)

    def test_a_headline_is_never_a_rule_and_shows_no_literal_asterisks(self):
        for summary in ("", " ", "\t", "  x ", "***", "- - -", "___", "* * *", "_ _ _"):
            with self.subTest(summary=summary):
                env = envelope([])
                env["summary"] = summary
                [line] = [x for x in self.assertInert(env).split("\n") if x.startswith("**")]
                self.assertRegex(line, r"^\*\*\S(.*\S)?\*\*$")
        env = envelope([])
        env["summary"] = ""
        self.assertIn("\n**(no summary)**\n", comment.render(env))

    def test_the_checker_sees_a_thematic_break(self):
        for rule in ("****", "** **", "---", "- - -", "___", "_ _ _", "* * *"):
            self.assertIn(f"line 2: starts a block: {rule!r}", problems(f"{comment.MARKER}\n\n{rule}\n", None))

    def test_the_headline_the_head_and_a_crash_reason_are_cut_at_line_max(self):
        n = 1000  # the CI doc's bound for these lines
        env = envelope([])
        env["summary"], env["head"] = "s" * (n + 500), "h" * (n + 500)
        body = self.assertInert(env)
        self.assertIn("\n**" + "s" * (n - 1) + "…**\n", body)
        self.assertIn("\nhead `" + "h" * (n - 1) + "…`\n", body)
        env["summary"], env["head"] = "s" * n, "h" * n
        body = self.assertInert(env)
        self.assertIn("\n**" + "s" * n + "**\n", body)
        self.assertIn("\nhead `" + "h" * n + "`\n", body)
        crash = comment.render_crash("h" * (n + 1), "r" * (n + 1))
        self.assertIn("\n**no result** for head `" + "h" * (n - 1) + "…`\n", crash)
        self.assertIn("\nreason: " + "r" * (n - 1) + "…\n", crash)
        self.assertIn("\nreason: " + "r" * n + "\n", comment.render_crash("h", "r" * n))

    def test_the_line_number_is_kept_beside_a_file_name_at_the_cell_bound(self):
        n = comment.CELL_MAX
        self.assertIn("| " + "f" * n + ":7 |", self.assertInert(envelope([entry(file="f" * n)])))
        self.assertIn("| " + "f" * (n - 1) + "…:7 |", self.assertInert(envelope([entry(file="f" * (n + 50))])))

    def test_a_tab_shows_as_a_space(self):
        self.assertIn("| a bX |", self.assertInert(envelope([entry(problem="a\tbX")])))

    def test_a_line_with_an_escape_is_cut_at_the_same_bound(self):
        n = comment.CELL_MAX  # an escape is six characters: \u202e
        self.assertIn("| `\\u202e" + "a" * (n - 7) + "…` |",
                      self.assertInert(envelope([entry(problem="\u202e" + "a" * 300)])))
        self.assertIn("| `" + "a" * (n - 6) + "\\u202e` |",  # exactly at the bound: kept whole
                      self.assertInert(envelope([entry(problem="a" * (n - 6) + "\u202e")])))
        self.assertIn("| " + "a" * (n - 5) + "… |",  # one over: the escape does not fit beside the ellipsis
                      self.assertInert(envelope([entry(problem="a" * (n - 5) + "\u202e")])))
        self.assertIn("| " + "a" * (n - 1) + "… |",  # the text before the escape fills the room beside the ellipsis
                      self.assertInert(envelope([entry(problem="a" * (n - 1) + "\u202e")])))

    def test_a_file_and_a_line_both_at_the_cell_bound_are_kept_whole(self):
        n = comment.CELL_MAX
        self.assertIn("| " + "f" * n + ":" + "1" * n + " |",
                      self.assertInert(envelope([entry(file="f" * n, line="1" * n)])))

    def test_a_pipe_outside_the_table_is_escaped_in_plain_text(self):
        w = entry(severity="waived", waiver={"by": "eric", "reason": "a|b"})
        body = self.assertInert(envelope([w], R1={"status": "n/a", "note": "x | y"}))
        self.assertIn("\nDid not run: R1 (x \\| y)\n", body)
        self.assertIn("\nWaived: R2-deadbeef by `eric`: a\\|b\n", body)
        body = self.assertInert(envelope([], R1={"status": "n/a", "note": "a|b @x"}))
        self.assertIn("\nDid not run: R1 (`a|b @x`)\n", body)  # outside the table a span keeps its pipe as written

    def test_the_five_slowest_mutants_are_named(self):
        slow = [{"name": f"m{i}", "s": 1} for i in range(1, 7)]
        env = envelope([], R3={"status": "partial", "tested": 1, "total": 2, "timing": {"wall_s": 1, "slowest": slow}})
        self.assertIn("\nR3 slowest: m1 1s, m2 1s, m3 1s, m4 1s, m5 1s\n", self.assertInert(env))

    def test_an_engine_made_id_is_in_its_waive_line_byte_for_byte(self):
        body = self.assertInert(envelope([entry(id="R2-0badc0de"), entry(id="CI-1a2b3c4d", check="R4")]))
        self.assertIn("\n/mech-waive R2-0badc0de <why this is OK>\n/mech-waive CI-1a2b3c4d <why this is OK>\n", body)

    def test_an_ordinary_crash_reason_reads_as_today(self):
        self.assertIn("\nreason: r2 job: no JSON; red job: no JSON\n", comment.render_crash(SHA, "r2 job: no JSON; red job: no JSON"))


class TestResultJson(unittest.TestCase):
    def test_the_result_and_its_json_block_are_unchanged_only_the_rendered_text_changes(self):
        env, _ = every_field(HOSTILE + TestInvisibleCharacters.TEXT)
        before = copy.deepcopy(env)
        body = comment.render(env)
        self.assertEqual(env, before)
        block = re.search(r"\n<details><summary>JSON \(full result\)</summary>\n\n(`{3,})json\n(.*)\n\1\n\n</details>\n$", body, re.S).group(2)
        self.assertEqual(block, json.dumps(before, indent=2))


# plain tokens, and those that make a plain text live (GH-1, #1, www., ://, ](, :shipit:, a word-edge _), drawn most
# of the time, so many cases take the as-written path; hostile ones force the code span
PLAIN_TOKENS = ["a", "Z", "1", "\u00e9", "\u0663", " ", ".", "-", ":", "|", "#", "[", "]", "(", ")", "!", ">", "_", "__",
                "GH-", "gh-", "www.", "WWW.", "://", "+1", "shipit", "x_y", "/", "'", "=", "#1", "](", ":shipit:", ":+1:", "GH-1", "\u2026"]
HOSTILE_TOKENS = ["`", "``", "```", "\\", "@", "<", "*", "&", "~", "$", "\n", "\t", "\r", "<!--", "</details>", "&amp;",
                  "\u202e", "\u200b", "\x00", "\x1b", "\x85", "\u2028", "\udc80", "\ufeff", "\u3164", "\ufe0f",
                  "\ue000", "\u0378", "\U000e0100", "~~~", "    ", "\u2066"]


class TestFuzz(Inert):
    def test_hundreds_of_hostile_strings_cut_at_every_bound_render_inert(self):
        rng = random.Random(20261202)
        for n in range(300):
            text = "".join(rng.choice(PLAIN_TOKENS if rng.random() < 0.8 else HOSTILE_TOKENS)
                           for _ in range(rng.randint(1, 12)))
            where = rng.random()
            if where < 0.4:  # the cut lands in or next to the tokens
                text = "x" * (comment.CELL_MAX + rng.randint(-12, 2) - len(text) // 2) + text
            elif where < 0.5:
                text = "x" * (comment.LINE_MAX + rng.randint(-12, 2) - len(text) // 2) + text
            env, _ = every_field(text, tagged=rng.random() < 0.5)
            body = comment.render(env)
            found = problems(body, env)
            if found:
                self.fail(f"seed 20261202, case {n}, text {text!r}: {found[:3]}")
            crash = comment.render_crash(text, text)
            self.assertEqual(problems(crash, None), [], f"case {n}: {text!r}")

if __name__ == "__main__":
    unittest.main()
