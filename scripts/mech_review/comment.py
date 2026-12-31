"""Comment poster: render the mech-review contract JSON into one sticky PR comment, find or edit it.

Pure render + exit code here; find-or-edit transport is injected (call(method, url, payload) -> JSON).
Stdlib only.
"""
import json
import re
import unicodedata

from .mutants import risk_of, risk_text
from .waiver import MARKER, PLACEHOLDER
COMMENT_LIMIT = 60000  # GitHub caps a comment at 65536 chars; keep headroom
OVERSIZE_ROWS = 50
CELL_MAX = 200
WAIVER_LINES_MAX = 20  # per kind: Waived, Waiver ignored
CUT_NOTE = "Comment cut at the size limit. Full result: `mech-review-json` artifact of this run."
JSON_SUMMARY = "<details><summary>JSON (full result)</summary>"  # opens the folded JSON block
FOLDED = ("confirm", "waived")  # the severities whose rows fold under their count; any other but fail folds as `other`


LINE_MAX = 1000  # a line that is no cell: the headline, the head, a crash reason
_HIDDEN = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")  # controls, bidi and zero-width, lone surrogates, line separators
# Default_Ignorable_Code_Point, from Unicode DerivedCoreProperties.txt (15.0; checked against Perl's Unicode::UCD 15.0.0):
# the [first, last] ranges, sorted. Characters that draw nothing whatever their category: variation selectors, the
# combining grapheme joiner, Hangul fillers (letters to isalnum), Khmer inherent vowels, tag characters.
_IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
              (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
              (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
              (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_IGNORABLE_RE = re.compile("[" + "".join(f"\\U{a:08x}-\\U{b:08x}" for a, b in _IGNORABLE) + "]")
_PLAIN = frozenset(" .,:;()/-'\"=?+%…|{}[]!#>")  # with letters and digits: text that renders as itself, outside a code span
# what plain characters still make live: a URL, a www. host, an inline link or image, an issue reference (#1, GH-1),
# an emoji shortcode (:shipit:, :+1:; not file.py:12: or a::b). Accepted as plain, all pointing at GitHub's or the repo
# admin's own targets: a shortcode of digits only (:100:) or glued to another colon, a bare hex string (a commit link
# when one exists) and a repo's own autolink prefix (JIRA-123).
_LINKS = re.compile(r"://|www\.|\]\(|#\d|\bgh-\d|(?<!:):(?:[\w+-]*[a-z][\w+-]*|[+-]1):(?!:)", re.I)
_RUN = re.compile(r"`+")
# an underscore run with a letter or digit on both sides: inside a word, so it opens and closes no emphasis (CommonMark:
# both left- and right-flanking, and it follows a letter or digit)
_IN_WORD = re.compile(r"(?<=[^\W_])_+(?=[^\W_])")
_NOT_PLAIN = re.compile("[^\\w" + re.escape("".join(sorted(_PLAIN))) + "]|_")  # \w: isalnum, and the underscore


def _shown(ch):
    """A character as the comment shows it: line breaks and tabs as a space, an invisible one (a _HIDDEN category or
    _IGNORABLE) as its escape."""
    if ch in "\r\n\t":
        return " "
    if (ch.isprintable() or unicodedata.category(ch) not in _HIDDEN) and not _IGNORABLE_RE.match(ch):
        return ch
    return ascii(ch)[1:-1]  # \x1b, \u202e, \U000e0100: Python's own escape (\t, \n and \r never get here)


def _line(text, limit=CELL_MAX):
    """One line, cut to `limit` (CELL_MAX like a table cell) with an ellipsis. A control, bidi or zero-width character
    or a lone surrogate is shown as its escape (\\u202e), never emitted, and a cut never halves an escape. `limit`
    None (no cut) is for text _line already made: it holds nothing to escape, so it takes the first return."""
    s = str(text)
    if s.isprintable() and not _IGNORABLE_RE.search(s):  # the common case: isprintable is False for every _HIDDEN
        return s if limit is None or len(s) <= limit else s[:limit - 1] + "…"
    out, n = [], 0
    for c in s:
        shown = _shown(c)
        if n + len(shown) > limit:
            if n > limit - 1:  # no room for the ellipsis: the last piece goes, an escape whole (n <= limit: one does)
                out.pop()
            return "".join(out) + "…"
        out.append(shown)
        n += len(shown)
    return "".join(out)


def _pieces(text):
    """[(is a code span, piece)]: the well-formed code spans of a line (CommonMark: a backtick run closed by the next
    run of the same length) and the text between them, in order. A run left open stays in the text between."""
    out, pos, scan = [], 0, 0
    while True:
        m = _RUN.search(text, scan)
        if not m:
            return out + [(False, text[pos:])]
        close = re.compile(f"(?<!`){m.group()}(?!`)").search(text, m.end())
        if close is None:
            scan = m.end()
            continue
        out += [(False, text[pos:m.start()]), (True, text[m.start():close.end()])]
        pos = scan = close.end()


def _plain(piece):
    """True when text between code spans renders as itself: letters, digits and _PLAIN only (underscores only inside a
    word: x_add__mutmut_1, not __init__), and no autolink."""
    return not _NOT_PLAIN.search(_IN_WORD.sub("", piece)) and not _LINKS.search(piece)


def _text(text, lead=False, limit=CELL_MAX, cell=False):
    """PR-controlled text made inert, after the cut: one line (_line), then as written when every part outside its own
    code spans is plain (its pipes escaped), else the whole line as one code span (_span), so no mention, link, image,
    HTML, entity, emphasis or block renders. `lead`: the text starts a line, so it is as written only when it starts
    with a letter. `cell`: in a table cell every pipe is escaped, in a code span too, so the backslash run before each
    pipe is odd: a table scanner that pairs `\\x` sees no cell end, and cmark-gfm, which drops one backslash before a
    pipe, shows an even run in the text as it was (an odd one with one backslash more)."""
    s = _line(text, limit)
    parts = _pieces(s)
    if all(_plain(p) for is_span, p in parts if not is_span) and (s[:1].isalpha() or not lead):
        s = "".join(p if is_span or cell else p.replace("|", "\\|") for is_span, p in parts)
    else:
        s = _span(s)
    return re.sub(r"(\\*)\|", lambda m: m.group(1) + "\\" * (len(m.group(1)) % 2) + "\\|", s) if cell else s


def _cell(text):
    """A table cell: _text with every pipe escaped."""
    return _text(text, cell=True)


def _span(text):
    """A code span for text from the PR outside the table: no markdown, HTML or @-ping. Its delimiter is longer than
    any backtick run inside; text that starts or ends with a backtick is padded with a space, and empty text is one."""
    d = "`" * (max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") or not text else ""
    return f"{d}{pad}{text}{pad}{d}"


def _fence(text):
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _label(e):
    """Human severity: a fail entry of class needs-human reads needs-human. The JSON keeps severity fail."""
    label = "needs-human" if e["severity"] == "fail" and e.get("class") == "needs-human" else e["severity"]
    if e.get("blocked"):  # its check is n/a (a failed R0, #20): the entry still counts
        label += f" ({e.get('check', '')} blocked by {e['blocked']})"
    return label


def headline(env):
    """Summary line, `fail` read as `needs-human` when every fail entry is needs-human. Otherwise unchanged."""
    fails = [e for e in env["entries"] if e["severity"] == "fail"]
    if fails and all(e.get("class") == "needs-human" for e in fails) and env["summary"].startswith("fail "):
        return "needs-human " + env["summary"][len("fail "):]
    return env["summary"]


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _fmt(x):
    """seconds for a human line: up to two decimals, no trailing zeros (53 -> 53, 1.8 -> 1.8, 0.25 -> 0.25)."""
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _timing_lines(env):
    """One human line under the headline when R3 ran (its count and timing); its tested/total per risk class when the
    cap cut the run (checks.R3.by_risk, #122; absent, malformed or not adding up to the count: no line); the slowest mutants when it is partial.
    The JSON block carries every field; a field that is not there is left out here too."""
    c = (env.get("checks") or {}).get("R3") or {}
    if c.get("status") not in ("pass", "fail", "partial"):
        return []
    t = c.get("timing") or {}
    tested, total = c.get("tested"), c.get("total")
    if tested is None and not t:
        return []
    return _timing_line(t, tested, total) + _risk_and_slowest(c, t)


def _timing_line(t, tested, total):
    """the count and the seconds, as one line; none when no field is there"""
    parts = []
    if _num(tested) and tested:  # nothing tested (0/0 or 0/N): no count, the wall time says the rest
        parts.append(f"{tested}/{total if _num(total) else '?'} mutants")
    if _num(t.get("wall_s")):
        parts.append(f"{_fmt(t['wall_s'])}s wall")
    if _num(t.get("listing_s")):  # #130: the shards' fixed cost (mutmut's listing and stats run), summed by merge
        parts.append(f"{_fmt(t['listing_s'])}s in the shards' listing, summed")
    detail = []
    if _num(t.get("mutant_build_s")):
        detail.append(f"build {_fmt(t['mutant_build_s'])}s")
    if _num(t.get("mutant_test_s")):
        detail.append(f"test {_fmt(t['mutant_test_s'])}s")
    if _num(t.get("avg_s_per_mutant")):
        seg = f"avg {_fmt(t['avg_s_per_mutant'])}s per mutant"
        if detail:
            seg += f" ({', '.join(detail)})"
        parts.append(seg)
    elif detail:
        parts.append(f"({', '.join(detail)})")
    base = []  # the baseline step's seconds, once for the whole run (#46)
    if _num(t.get("baseline_build_s")):
        base.append(f"build {_fmt(t['baseline_build_s'])}s")
    if _num(t.get("baseline_test_s")):
        base.append(f"test {_fmt(t['baseline_test_s'])}s")
    if base:
        parts.append(f"baseline ({', '.join(base)})")
    return ["R3 timing: " + ", ".join(parts)] if parts else []


def _risk_and_slowest(c, t):
    """the lines of a run the cap cut and of a partial one"""
    lines = []
    risk = risk_text(risk_of(c))  # what the count stands for, when the cap cut the run (#122)
    if risk:
        lines.append(f"R3 by risk class, tested/total: {risk}")
    slow = [x for x in (t.get("slowest") or []) if isinstance(x, dict) and _num(x.get("s"))]
    if c.get("status") == "partial" and slow:
        names = [f"{_text(str(x.get('name', '')).replace('`', chr(39)))} {_fmt(x['s'])}s" for x in slow[:5]]
        lines.append("R3 slowest: " + ", ".join(names))
    return lines


def _fold(summary, lines):
    """lines folded under `summary` (the renderer's own words and counts, never PR text): a closed details block, a
    blank line on each side of its markdown so GitHub renders the table inside."""
    return [f"<details><summary>{summary}</summary>", "", *lines, "", "</details>"]


def _count(n, word, plural):
    return f"{n} {word if n == 1 else plural}"


def _tables(entries, by_stack):
    """The fail rows as an open table (what blocks the check), then the rows of every other severity folded under its
    count: confirm, waived, then any other as `other`."""
    def kind(e):
        return e["severity"] if e["severity"] in FOLDED else "other"
    fails = [e for e in entries if e["severity"] == "fail"]
    lines = [_table(fails, by_stack), ""] if fails else []
    for k in FOLDED + ("other",):
        rows = [e for e in entries if e["severity"] != "fail" and kind(e) == k]
        if rows:
            lines += _fold(_count(len(rows), f"{k} entry", f"{k} entries"), [_table(rows, by_stack)]) + [""]
    return lines[:-1]


def _table(entries, by_stack=False):
    """The entries table; with several stacks (#17) a stack column names each entry's stack."""
    rows = [
        "| id | stack | severity | file:line | problem | forbidden |" if by_stack else
        "| id | severity | file:line | problem | forbidden |",
        "|---|---|---|---|---|---|" if by_stack else "|---|---|---|---|---|",
    ]
    for e in entries:
        stack = f" {_cell(e.get('stack', ''))} |" if by_stack else ""
        at = _text(f"{_line(e['file'])}:{_line(e['line'])}", limit=None, cell=True)  # one text: no URL across; cut apart
        rows.append(f"| {_cell(e['id'])} |{stack} {_cell(_label(e))} | {at} | "
                    f"{_cell(e['problem'])} | {_cell(e['forbidden'])} |")
    return "\n".join(rows)


def _stack_rows(env):
    """Several stacks (#17): a row per stack, its name, adapter, project dir and its own result. None for one stack."""
    stacks = env.get("stacks") or []
    if not stacks:
        return []
    return (["| stack | adapter | project dir | result |", "|---|---|---|---|"]
            + [f"| {_cell(s['name'])} | {_cell(s['stack'])} | {_cell(s['project_dir'])} | {_cell(s['summary'])} |"
               for s in stacks])


def _each_stack(env, lines_of):
    """lines_of(env), or with several stacks (#17) lines_of each stack's own checks, each line named by its stack."""
    stacks = env.get("stacks") or []
    if not stacks:
        return lines_of(env)
    return [f"{_text(s['name'], lead=True)}: {line}" for s in stacks for line in lines_of({"checks": s["checks"]})]


CHECK_ORDER = ("R0", "R1", "R2", "R3", "R4", "D")


def _not_run_lines(env):
    """One line under the headline when a check is n/a: it did not run, and its note names the input to set.
    The status and the JSON are unchanged."""
    checks = env.get("checks") or {}
    na = [f"{c} ({_text((checks.get(c) or {}).get('note', ''))})" for c in CHECK_ORDER
          if (checks.get(c) or {}).get("status") == "n/a"]
    return ["Did not run: " + "; ".join(na)] if na else []


def _r0_lines(env):
    """One line under the headline when R0 ran (#20): its note (cases proved, unproven, failed), as a code span: an
    adapter file's text from the PR reaches it through the case results."""
    c = (env.get("checks") or {}).get("R0") or {}
    return [f"R0: {_span(_line(c['note']))}"] if c.get("note") else []


def _plan_lines(env):
    """One line per drift message (#56: planned, retiring and vanished stacks), as a code span: the text holds paths and
    names from the PR. None without a plan."""
    d = (env.get("checks") or {}).get("D") or {}
    return _capped([f"Stack plan: {_span(_line(m))}" for m in d.get("messages") or []], "stack plan messages")


def _login(name):
    """A login in code style, so nobody is pinged; a backtick cannot close the span."""
    return _span(_line(name).replace('`', chr(39)))


def _capped(lines, what):
    """The first WAIVER_LINES_MAX lines, then one line counting the rest."""
    more = len(lines) - WAIVER_LINES_MAX
    return lines[:WAIVER_LINES_MAX] + ([f"…and {more} more {what}"] if more > 0 else [])


def _waived_lines(env):
    """One line per waived entry: who let it through, and why; capped, so the comment fits."""
    return _capped([f"Waived: {_text(e['id'])} by {_login((e.get('waiver') or {}).get('by', '?'))}: "
                    f"{_text((e.get('waiver') or {}).get('reason', ''))}"
                    for e in env["entries"] if e["severity"] == "waived"], "waived")


def _ignored_lines(env):
    """One line per ignored waiver (`waivers_ignored`, set by mech-comment.py): who posted it and why it did not
    count; capped, so the comment fits."""
    return _capped([f"Waiver ignored: {_text(r['id'])} by {_login(r['by'])}: {_text(r['why'])}"
                    for r in env.get("waivers_ignored") or []], "ignored")


def _waiver_block(env):
    """The waived lines folded under their count (the entries no longer block), then the ignored ones, open: a
    waiver that did not count keeps its entry red."""
    waived, ignored = _waived_lines(env), _ignored_lines(env)
    n = sum(1 for e in env["entries"] if e["severity"] == "waived")
    folded = _fold(f"{n} waived: who and why", waived) if waived else []
    return folded + ([""] if folded and ignored else []) + ignored


WAIVE_HELP = (f"People with write access can waive a `fail` entry: copy its line below, replace `{PLACEHOLDER}` with the "
              "reason, and post it as a PR comment. The check re-runs on its own where the mech-waive workflow is set up; "
              "otherwise re-run this run's failed job (`report`).")
WAIVE_OMITTED = (f"Waiver lines left out (comment size limit): post `/mech-waive <id> {PLACEHOLDER}` with an id "
                 "from the table.")


def _code(text):
    fence = _fence(text)
    return [fence, text, fence]


def _ready_made(waivable):
    """Per waivable entry a label and a code block holding the line to post; with 2 or more, one block for all."""
    lines = []
    for e in waivable:
        at = _span(_line(e['file']) + ':' + _line(e['line']))
        lines += ["", f"{_text(e['id'], lead=True)} · {_span(_line(e['problem']))} ({at})",
                  *_code(f"/mech-waive {_line(e['id'])} {PLACEHOLDER}")]
    if len(waivable) >= 2:
        lines += ["", "All fail entries at once",
                  *_code("\n".join(f"/mech-waive {_line(e['id'])} {PLACEHOLDER}" for e in waivable))]
    return lines


def _body(env, shown, json_text, omit_lines=False):
    entries = env["entries"]
    head_line = _line(headline(env), LINE_MAX).strip() or "(no summary)"  # `****`, `** **`: a rule; ` x`: literal stars
    lines = [MARKER, "## mech-review", "", f"**{_text(head_line, limit=None)}**", ""]
    for part in (_stack_rows(env), _each_stack(env, _not_run_lines), _each_stack(env, _r0_lines), _waiver_block(env),
                 _plan_lines(env), _each_stack(env, _timing_lines)):
        if part:
            lines += part + [""]
    lines += [f"head {_span(_line(env['head'], LINE_MAX))}", ""]
    if not entries:
        lines.append("No entries.")
    else:
        lines += _tables(shown, by_stack=bool(env.get("stacks")))
        if len(shown) < len(entries):
            lines += ["", f"_showing first {len(shown)} of {len(entries)} entries_"]
        waivable = [e for e in entries if e["severity"] == "fail" and e.get("check") in CHECK_ORDER]  # never CI
        if waivable:
            lines += ["", WAIVE_HELP]
            lines += ["", WAIVE_OMITTED] if omit_lines else _ready_made(waivable)
    lines.append("")
    if json_text is None:
        lines.append("JSON omitted (comment size limit). Full result: `mech-review-json` artifact of this run.")
    else:
        fence = _fence(json_text)  # folded: the full result stays in the comment, one click away
        lines += [JSON_SUMMARY, "", f"{fence}json", json_text, fence, "", "</details>"]
    return "\n".join(lines) + "\n"


def render(env):
    """The comment, shrunk to fit COMMENT_LIMIT step by step: first the ready-made waiver lines give way, then the
    JSON, then all but the first OVERSIZE_ROWS rows. Still too big (rows of wide cells): cut at a line, with a note.
    That body has no code block, so a cut cannot leave one open."""
    json_text = json.dumps(env, indent=2)
    for body in (_body(env, env["entries"], json_text), _body(env, env["entries"], json_text, omit_lines=True),
                 _body(env, env["entries"], None, omit_lines=True),
                 _body(env, env["entries"][:OVERSIZE_ROWS], None, omit_lines=True)):
        if len(body) <= COMMENT_LIMIT:
            return body
    tail = "\n\n" + CUT_NOTE + "\n"
    return body[:body[:COMMENT_LIMIT - len(tail) + 1].rindex("\n")] + tail  # a newline at index n keeps n chars


def render_crash(head, reason):
    return "\n".join([
        MARKER,
        "## mech-review",
        "",
        f"**no result** for head {_span(_line(head, LINE_MAX))}",
        "",
        f"reason: {_text(reason, limit=LINE_MAX)}",
        "",
        "The check fails. See the job log.",
        "",
    ])


def exit_code(env):
    """1 on any fail entry, or any check with status fail (an entry lost on the way must not pass the check)."""
    failed = any(c.get("status") == "fail" for c in (env.get("checks") or {}).values() if isinstance(c, dict))
    return 1 if failed or any(e["severity"] == "fail" for e in env["entries"]) else 0


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"GitHub API {status}: {body}")
        self.status = status
        self.body = body


PER_PAGE = 100
DEFAULT_AUTHOR = "github-actions[bot]"  # login of the GITHUB_TOKEN actor; override with MECH_COMMENT_AUTHOR


def comments(call, api, repo, pr):
    """Every issue comment on the PR, oldest first, paging until a short page."""
    page = 1
    while True:
        items = call("GET", f"{api}/repos/{repo}/issues/{pr}/comments?per_page={PER_PAGE}&page={page}", None)
        yield from items
        if len(items) < PER_PAGE:
            return
        page += 1


def find_marker(call, api, repo, pr, author=DEFAULT_AUTHOR):
    """Id of the first issue comment by `author` whose body starts with MARKER. None if absent."""
    for c in comments(call, api, repo, pr):
        if c.get("body") and c["body"].startswith(MARKER) and (c.get("user") or {}).get("login") == author:
            return c["id"]
    return None


def upsert(call, api, repo, pr, body, author=DEFAULT_AUTHOR):
    """Edit the author's marker comment in place, or create it. Returns (action, comment id)."""
    cid = find_marker(call, api, repo, pr, author)
    if cid is None:
        res = call("POST", f"{api}/repos/{repo}/issues/{pr}/comments", {"body": body})
        return "created", res["id"]
    call("PATCH", f"{api}/repos/{repo}/issues/comments/{cid}", {"body": body})
    return "updated", cid


def publish(call, api, repo, pr, head, body, author=DEFAULT_AUTHOR):
    """upsert, unless the PR head has moved past `head`: then leave the comment alone.
    Returns ("superseded", current head sha) or the upsert result. Check-then-write: a
    newer run landing between the GET and the write can still be overwritten."""
    current = call("GET", f"{api}/repos/{repo}/pulls/{pr}", None)["head"]["sha"]
    if current != head:
        return "superseded", current
    return upsert(call, api, repo, pr, body, author)


def http_call(token):
    """Real transport: urllib with the workflow token. Non-2xx and unreachable hosts raise ApiError."""
    import urllib.error
    import urllib.request

    def call(method, url, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "ekit-mech-review",
        })
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            with e:  # the error is a response too: close it, or its socket leaks (ResourceWarning)
                body = e.read().decode(errors="replace")
            raise ApiError(e.code, body) from None
        except urllib.error.URLError as e:
            raise ApiError(0, f"unreachable: {e.reason}") from None
        return json.loads(raw) if raw else None

    return call
