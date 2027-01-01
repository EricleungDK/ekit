"""R3 mutation on the diff. One tool per stack: cargo-mutants (rust, pinned) runs `--in-diff` and reads its output files;
mutmut (python, pinned) runs on the changed files and reads its results from mutmut's own files, else
through `mutmut results` and `mutmut show`.
Both run in the crate dir (project-dir). The shared parts (budget runner, verdict shape, partial entry, timing) live here.

cargo-mutants contract (27.1.0, read from its source and checked on real runs; see docs/mech-review-ci.md):
  exit: 0 nothing missed (or no mutants in the diff: no output dir), 2 MISSED, 3 TIMEOUT (wins over 2),
        4 unmutated baseline fails, 1/5/6/70 usage, diff or internal error.
  <out>/mutants.out/mutants.json   every mutant of this run (written before the baseline runs).
  <out>/mutants.out/outcomes.json  {outcomes: [{scenario: "Baseline" | {"Mutant": {...}}, summary}], total_mutants, ...},
                                   rewritten after each scenario, so a run killed by a budget keeps what it finished.
Summary per mutant: MissedMutant, CaughtMutant, Timeout, Unviable, Success (baseline).

Verdict (per shard):
  MISSED in a production file -> fail entry per mutant (class agent-fixable). TIMEOUT and UNVIABLE are ignored.
  budget hit: partial `tested/total` when no MISSED so far; fail when a MISSED was found. A budget hit before the
  baseline finished: partial 0 tested, the note says the baseline did not finish.
  baseline Timeout (exit 4, outcomes Baseline summary Timeout): n/a, never a fail. Only an explicit --timeout limits the
  baseline (cargo-mutants 27.1.0), so the note names mutant-timeout. baseline Failure: fail (agent-fixable).
  tool not runnable or an unexpected exit -> n/a (env), never pass.
  no mutants in the diff -> pass.
"""
import ast
import fnmatch
import hashlib
import itertools
import json
import math
import os
import posixpath
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import mutant_copies, mutated_files, mutmut_apply, mutmut_results, mutmut_version, red, stryker_version
from .gitio import Die, added_lines, git
from .report import entry, finalize
from .scan import PYTHON, lf_line, source_lines
from .stack import PY_TEST_FILE, ts_runner

DEFAULT_CMD = "cargo mutants"
PROBE_TIMEOUT = 120  # seconds for `cargo mutants --version`
KILL_GRACE = 15  # seconds between SIGTERM and SIGKILL when a run is over its budget
REAP = 5  # seconds to wait for a killed run before giving up on it

TIMEOUT_MULTIPLIER = 5.0  # cargo-mutants' test timeout multiplier when the config has none (timeouts.rs test_timeout)
MIN_TEST_TIMEOUT = 20.0  # cargo-mutants' minimum_test_timeout when the config has none (options.rs)

RE_POS = re.compile(r"^[^\s:]+:\d+:\d+: ")  # "src/lib.rs:2:11: replace + with - in add" -> "replace + with - in add"

DEFAULT_MAX_MUTANTS = 40  # the most mutants R3 tests per PR (#26); the rest are untested: partial

# risk classes, riskiest first (#26): branch conditions, returns and boolean literals, arithmetic, the rest, then string
# and argument mutants. The tie order inside a class is fixed (file, position, name), so every run picks the same set.
RISK_BRANCH, RISK_RETURN, RISK_ARITH, RISK_REST, RISK_LAST = range(5)
BRANCH_OPS = {"==", "!=", "<", ">", "<=", ">=", "&&", "||", "!", "and", "or", "not", "is", "in"}
ARITH_OPS = {"+", "-", "*", "/", "//", "%", "**", "&", "|", "^", "<<", ">>", "@"}
ARITH_OPS |= {op + "=" for op in ARITH_OPS}


def rust_risk(m):
    """risk class of a cargo-mutants mutant (an entry of `--list --json`), from its genre and the operator its name
    replaces or deletes: `replace > with >= in f` is a branch condition, `replace + with - in f` arithmetic."""
    genre = m.get("genre")
    if genre == "MatchArmGuard":
        return RISK_BRANCH
    if genre == "FnValue":
        return RISK_RETURN
    if genre in ("BinaryOperator", "UnaryOperator"):
        op = re.match(r"(?:replace|delete) (\S+)", _desc(m.get("name")))
        op = op.group(1) if op else ""
        if op in BRANCH_OPS:
            return RISK_BRANCH
        if op in ARITH_OPS:
            return RISK_ARITH
    return RISK_REST


def _span_start(m):
    start = (m.get("span") or {}).get("start") or {}
    line, col = start.get("line"), start.get("column")
    return (line if isinstance(line, int) else 0, col if isinstance(col, int) else 0)


def rust_order(listed):
    """the listed mutants, riskiest first; ties by file, line, column, name."""
    return sorted(listed, key=lambda m: (rust_risk(m), str(m.get("file", "")), _span_start(m), str(m.get("name", ""))))


PY_TOKEN = re.compile(r"[rbuf]*'[^']*'|[rbuf]*\"[^\"]*\"|\d+(?:\.\d+)?|\w+|\*\*=?|//=?|<<=?|>>=?|[=!<>]=|[-+*/%&|^@]=?|\S")
PY_HEADERS = ("if ", "elif ", "while ", "assert ", "match ", "case ")


def py_risk(removed, added, condition=False):
    """risk class of a mutmut mutant from its edit (the changed lines, before and after). condition: the edit lies in
    the test of an if/elif/while/assert, a match or a comprehension filter (in_condition, from the function's syntax).
    Such an edit, one on an if/elif/while/assert/match/case line, or one of a comparison or logical operator, is a
    branch condition. A string literal, or an argument dropped or set to None, comes last. True/False, or a returned
    value replaced by None, is a return. Any other value replaced by None (an assignment's) is the rest, not
    arithmetic. An arithmetic operator or a number is arithmetic; any other edit of a return line is a return."""
    a, b = PY_TOKEN.findall(removed or ""), PY_TOKEN.findall(added or "")
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[len(a) - 1 - j] == b[len(b) - 1 - j]:
        j += 1
    da, db = a[i:len(a) - j], b[i:len(b) - j]
    return _edit_risk(a, b, i, da, db, removed, condition)


def _edit_risk(a, b, i, da, db, removed, condition):
    """py_risk of an edit that replaces the tokens da, at a[i:], by db; removed, condition: as py_risk gets them."""
    diff = da + db
    head = (removed or "").lstrip()
    returning = head.startswith("return")
    if condition or head.startswith(PY_HEADERS) or any(t in BRANCH_OPS for t in diff):
        return RISK_BRANCH
    if any(t[-1:] in "'\"" for t in diff):
        return RISK_LAST
    if any(t in ("True", "False") for t in diff) or (returning and b == ["return", "None"]):
        return RISK_RETURN  # a boolean literal, or the whole returned value replaced
    return _value_risk(a, b, i, da, db, returning)


def _value_risk(a, b, i, da, db, returning):
    """_edit_risk of an edit that changes no condition, string or returned whole: a call's argument or a value."""
    diff = da + db
    in_call = a[:i].count("(") > a[:i].count(")")  # the edit sits inside a call's parentheses
    if (in_call and (("," in da and len(b) < len(a)) or db == ["None"])) or (returning and "None" in db):
        return RISK_LAST  # an argument dropped, or set to None
    if db == ["None"]:
        return RISK_REST  # a whole assigned value replaced by None: no operator swap, whatever the old value held
    if any(t in ARITH_OPS or t[:1].isdigit() for t in diff):
        return RISK_ARITH
    if returning:
        return RISK_RETURN
    if "None" in diff or len(b) < len(a):
        return RISK_LAST  # an argument replaced by None, or dropped
    return RISK_REST


def _condition_spans(node):
    """[(first line, last line or None)] of the branch conditions a syntax node holds itself (in_condition)"""
    if isinstance(node, (ast.If, ast.While, ast.Assert)):
        return [(node.lineno, node.test.end_lineno)]
    parts = []
    if isinstance(node, ast.IfExp):
        parts = [node.test]
    elif isinstance(node, ast.comprehension):
        parts = node.ifs
    elif hasattr(ast, "Match") and isinstance(node, ast.Match):
        parts = [node.subject] + [c.pattern for c in node.cases] + [c.guard for c in node.cases if c.guard]
    return [(t.lineno, t.end_lineno) for t in parts]


def in_condition(lines, offset):
    """True when line `offset` (0-based from the def line) of a function's source lies in a branch condition: from an
    if/elif/while/assert line to the end of its test, a conditional expression's test, a comprehension's `if`, or a
    match subject, pattern or guard. False when the source does not parse (e.g. `match` before python 3.10)."""
    try:
        # strip the def line's own indent from the lines that have it: a string's line at column 0 stays as it is
        # (textwrap.dedent would strip nothing then, and the copy would not parse)
        pad = lines[0][:len(lines[0]) - len(lines[0].lstrip())] if lines else ""
        tree = ast.parse("\n".join(ln[len(pad):] if ln.startswith(pad) else ln for ln in lines))
    except (SyntaxError, ValueError):
        return False
    target = offset + 1
    for node in ast.walk(tree):
        if any(lo <= target <= (hi or lo) for lo, hi in _condition_spans(node)):
            return True
    return False


def py_order(names, files):
    """mutmut names riskiest first; ties by the function and the mutant's number. files: MutantFiles (the edits)."""
    def key(name):
        fn, _, num = name.rpartition("__mutmut_")
        return (py_class(name, files), fn, int(num) if num.isdigit() else 0, name)
    return sorted(names, key=key)


def py_class(name, files):
    """risk class of a mutmut mutant from its edit; one whose edit cannot be read is the rest."""
    got = files.change(name)
    return py_risk(got[2], got[3], files.condition(name, got[1])) if got else RISK_REST


def shard_index(shard):
    """(k, n) of `K/N`, (0, 1) for no shard."""
    if not shard:
        return 0, 1
    k, n = (int(x) for x in shard.split("/"))
    return k, n


def cap_share(ordered, max_mutants, shard):
    """(this shard's mutants, untested past the cap that this shard reports). The capped list is dealt round-robin over
    the shards; shard 0 reports the ones past the cap, so the merged tested/total counts each mutant once."""
    picked = ordered[:max_mutants]
    k, n = shard_index(shard)
    return picked[k::n], (len(ordered) - len(picked) if k == 0 else 0)


RUST_META = set("\\.+*?()|[]{}^$#&-~")


def rust_regex_escape(text):
    """text as a literal for the regex crate (cargo-mutants' --re): a backslash before each meta character only."""
    return "".join("\\" + c if c in RUST_META else c for c in text)


CAP_MARK, BUDGET_MARK = "past the cap", "budget hit"  # what a note says when the cap or the budget left mutants untested


def cap_note(extra, max_mutants):
    return f"; {extra} {CAP_MARK} (max-mutants {max_mutants}): untested" if extra else ""


# the risk classes as a capped run's check names them (#122): checks.R3.by_risk {key: {tested, total}}, riskiest first
RISK_KEYS = ("branch", "return", "arithmetic", "rest", "string")
RISK_LABELS = {"branch": "branch conditions", "return": "returns", "arithmetic": "arithmetic", "rest": "rest",
               "string": "strings and arguments"}


def by_risk(counted, tested):
    """{key: {tested, total}} per risk class (RISK_*), a class with no mutant left out. counted: the class of each
    mutant the check counts in its total (its share of the cap, and those past it it reports); tested: the class of
    each it tested."""
    return {key: {"tested": tested.count(r), "total": counted.count(r)}
            for r, key in enumerate(RISK_KEYS) if counted.count(r)}


def _whole(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def risk_counts(x):
    """by_risk as read from a result (a shard's, a cached one, an older engine's): the dict when it is
    {known key: {tested, total}} of whole numbers with tested <= total, else None."""
    if not isinstance(x, dict) or not all(
            k in RISK_KEYS and isinstance(v, dict) and _whole(v.get("tested")) and _whole(v.get("total"))
            and v["tested"] <= v["total"] for k, v in x.items()):
        return None
    return x


def risk_of(check):
    """A check's per-class counts (by_risk) when they are well formed (risk_counts) and are its own count split by
    class: their tested counts add up to its tested count, their totals to its total. Else None: counts that do not
    add up say nothing about that count, wherever they are read (a shard in the merge, the comment, the summary)."""
    if not isinstance(check, dict):
        return None
    counts = risk_counts(check.get("by_risk"))
    if counts is None or not (_whole(check.get("tested")) and _whole(check.get("total"))):
        return None
    if (sum(v["tested"] for v in counts.values()), sum(v["total"] for v in counts.values())) != (
            check["tested"], check["total"]):
        return None
    return counts


def risk_text(counts):
    """`branch conditions 12/12, returns 20/31, ...` in risk order; "" for none."""
    counts = risk_counts(counts) or {}
    return ", ".join(f"{RISK_LABELS[k]} {counts[k]['tested']}/{counts[k]['total']}" for k in RISK_KEYS if k in counts)


def risk_note(counts, prefix=""):
    text = risk_text(counts)
    return f"; {prefix}by risk class, tested/total: {text}" if text else ""


def cap_counted(ordered, own, extra, max_mutants):
    """The mutants a capped shard counts in its total: its own share, and those past the cap when it reports them
    (cap_share). None when the cap took every mutant: a run within the cap has no per-class counts (#122)."""
    if len(ordered) <= max_mutants:
        return None
    return list(own) + (list(ordered[max_mutants:]) if extra else [])


def with_risk(check, counted, ran, class_of):
    """check with its per-class counts (#122) when the cap cut the run (counted is not None): by_risk from the class
    (class_of) of each mutant counted and each one tested (ran), and the same in its note. A check that is no count
    (n/a, a failed baseline, a shard whose total is unknown: no total) is left as it is. The counts add up to the
    check's tested/total (test_r3_risk_sums); readers check that again (risk_of)."""
    if counted is None or check.get("total") is None:
        return check
    counts = by_risk([class_of(m) for m in counted], [class_of(m) for m in ran])
    check["by_risk"] = counts
    check["note"] += risk_note(counts)
    return check


def empty_share(check, counted):
    """A capped shard with no share of the pick (#122): empty per-class counts, so the merge still sums the other
    shards'. A shard of a run within the cap (counted None) has none."""
    if counted is not None:
        check["by_risk"] = {}
    return check


def off_note(off):
    """python: the mutants left out before the cap, on unchanged lines of a touched function."""
    return f"; {off} on unchanged lines of touched functions: not run" if off else ""


SHOWN = re.compile(r"^\d+/(?:\d+|\?) tested")  # the `tested/total` a note starts with


def apply_cap(check, own, extra, max_mutants):
    """A capped run's check: the total is this shard's share plus the mutants past the cap it reports, and a run that
    tested fewer than that is partial, never a pass. The note's `tested/total` is the check's. More tested than that
    total (the tool ran mutants outside the pick) is not a result: n/a."""
    if check.get("status") not in ("pass", "partial", "fail") or check.get("tested") is None:
        return check
    total = len(own) + extra
    if check["tested"] > total:
        return _check("n/a", f"{check['tested']} tested, more than the {total} this shard holds under max-mutants "
                             f"{max_mutants} (env): the tool did not keep to the pick; see the job log")
    check["total"] = total
    if check["status"] == "pass" and check["tested"] < total:
        check["status"] = "partial"
    check["note"] = SHOWN.sub(f"{check['tested']}/{total} tested", check["note"], count=1) + cap_note(extra, max_mutants)
    return check


def _load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def crate_check(rv, wt):
    """(crate dir, None) when the worktree wt has the project dir and a manifest of the stack; else (crate dir, (check,
    entries)) to return as the tool's result: a missing dir is a fail (the agent sets project-dir), a missing manifest n/a."""
    crate = os.path.join(wt, rv.project_dir)
    if not os.path.isdir(crate):
        note = f"project dir {rv.project_dir} not found at head: mutants not run"
        return crate, (_check("fail", note), finalize([entry("R3", "", 0, "project-dir", "agent-fixable", "fail", note,
                                                             "set project-dir to the crate dir under the repo root, present at head",
                                                             "a mutation check that did not run")]))
    if not any(os.path.isfile(os.path.join(crate, m)) for m in rv.adapter.manifests):
        return crate, (_check("n/a", f"no {red.manifest_label(rv.adapter)} in {rv.project_dir}: set project-dir"), [])
    return crate, None


def _first_line(text):
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


def _check(status, note, tested=None, total=None):
    c = {"status": status, "note": note}
    if tested is not None:
        c["tested"] = tested
        c["total"] = total
    return c


def _mutant_outcomes(doc):
    """[(summary, mutant dict, phase_results)] for each mutant scenario in outcomes.json (the baseline is not a mutant)."""
    out = []
    for oc in (doc or {}).get("outcomes", []):
        if not isinstance(oc, dict):
            continue
        sc = oc.get("scenario")
        if isinstance(sc, dict) and "Mutant" in sc:
            out.append((oc.get("summary"), sc["Mutant"], oc.get("phase_results")))
    return out


def _baseline(doc):
    """the Baseline scenario's outcome dict in outcomes.json, or None (not written yet: the run was killed before it ended)."""
    return next((oc for oc in (doc or {}).get("outcomes", [])
                 if isinstance(oc, dict) and oc.get("scenario") == "Baseline"), None)


def _desc(name):
    """mutant description without its file:line:col prefix: stable across line moves."""
    return RE_POS.sub("", name or "", count=1)


def _secs(x):
    """seconds as a float, or None when the value is not a usable duration."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or x != x or x < 0:
        return None
    return float(x)


def _phase(phases, name, absent=0.0):
    """Seconds spent in one phase. A phase that is not there is `absent` (cargo-mutants stops after a failed build,
    so an unviable mutant has no Test); a phase that is there with an unusable duration is None (field left out)."""
    if not isinstance(phases, list):
        return None
    found = [p for p in phases if isinstance(p, dict) and p.get("phase") == name]
    if not found:
        return absent
    vals = [_secs(p.get("duration")) for p in found]
    if any(v is None for v in vals):
        return None
    return sum(vals)


def _run_timing(doc, wall_s):
    """{"wall_s", "baseline_build_s", "baseline_test_s"}: _timing's fields that no mutant adds to, each where it can
    be read"""
    t = {}
    if wall_s is not None:
        t["wall_s"] = round(float(wall_s), 2)
    base = _baseline(doc)
    if base:
        for key, phase in (("baseline_build_s", "Build"), ("baseline_test_s", "Test")):
            v = _phase(base.get("phase_results"), phase, absent=None)
            if v is not None:
                t[key] = round(v, 2)
    return t


def _timing(doc, rows, wall_s):
    """Per-shard timing from the run's own phase durations: wall (the runner's clock), baseline build and test, summed
    mutant build and test, average per tested mutant, the five slowest mutants. Any field that cannot be read is left out."""
    t = _run_timing(doc, wall_s)
    mb = mt = 0.0
    b_ok = t_ok = True
    per = []
    for _, m, phases in rows:
        b, tt = _phase(phases, "Build"), _phase(phases, "Test")
        if b is None:
            b_ok = False
        else:
            mb += b
        if tt is None:
            t_ok = False
        else:
            mt += tt
        if b is not None and tt is not None:
            per.append({"name": str(m.get("name", "")), "s": round(b + tt, 2)})
    if rows and b_ok:
        t["mutant_build_s"] = round(mb, 2)
    if rows and t_ok:
        t["mutant_test_s"] = round(mt, 2)
    if rows and b_ok and t_ok:
        t["avg_s_per_mutant"] = round((mb + mt) / len(rows), 2)
    if per:
        t["slowest"] = sorted(per, key=lambda x: -x["s"])[:5]
    return t


PARTIAL_KEY = "partial"
UNCONFIRMED = "R3 unconfirmed survivor"  # the problem of every unconfirmed-survivor entry starts so (#79)
UNCONFIRMED_FIELD = "unconfirmed"  # the entry field (true) that marks one (#79; docs/testing-standard.md § Contract)


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def is_unconfirmed(e):
    """the entry is an unconfirmed survivor (#79): a missed mutant until a test kills it."""
    return e.get("check") == "R3" and e.get(UNCONFIRMED_FIELD) is True


def missed_key(file, desc):
    """the id key of a missed mutant: a MISSED one and an unconfirmed survivor of the same mutation share it, so the
    id (and a waiver of it) is the same whether this machine's budget reached the whole-suite retry or not."""
    return f"missed:{file}|{desc}"


def unconfirmed_entry(file, line, desc, why=None, targeted=False):
    """One mutant mutmut reports surviving that no retry confirmed (#79): a confirm (a slow runner must not turn the
    gate red), named as a MISSED one is, with the id a MISSED one of the same mutation has (missed_key), and the field
    UNCONFIRMED_FIELD. why: the hint's words for the reason (#131; default: the budget ended before the whole suite
    could try it); targeted: its targeted tests ran on it and passed."""
    e = entry("R3", file, line, missed_key(file, desc), "agent-fixable", "confirm",
              f"{UNCONFIRMED} {file}:{line}: {desc}",
              "no test mutmut ran kills this mutant" + (", nor do its targeted tests" if targeted else "") +
              f", and {why or 'the budget ended before the whole suite could try it'}: treat "
              f"it as MISSED. Add an assert that fails for this mutant: {desc}." + HOW,
              "treating an unconfirmed survivor as tested")
    e[UNCONFIRMED_FIELD] = True
    return e


# why a partial R3 left mutants untested (#79), in this order, each with the step it calls for
CAUSE_HINTS = {
    "cap": "the cap ran the riskiest max-mutants mutants on changed lines and left the rest: shrink the diff, or "
           "raise max-mutants for a deliberate deep run.",
    "budget": "read checks.R3.timing (wall, phase seconds, slowest mutants): shrink the diff first, then narrow the "
              "tests the mutation tool runs, then raise mutation-budget.",
    "unconfirmed": "each unconfirmed survivor is an R3 entry of its own: add the test that kills it, as for a MISSED "
                   "mutant.",
    "unrun": "read checks.R3.note: the mutation tool left mutants unrun; see the job log.",
}


def partial_causes(check, entries=()):
    """[(cause, its words)] for a partial R3: past the cap and budget hit as the check's note says them, the unconfirmed
    survivors among entries; a partial with none of these was left unrun by the tool."""
    note = check.get("note") or ""
    got = [("cap", CAP_MARK)] if CAP_MARK in note else []
    if BUDGET_MARK in note:
        got.append(("budget", BUDGET_MARK))
    n = sum(1 for e in entries if is_unconfirmed(e))
    if n:
        got.append(("unconfirmed", _plural(n, "unconfirmed survivor")))
    return got or [("unrun", "left unrun by the mutation tool")]


def partial_entry(check, entries=()):
    """The one confirm entry for a partial R3 (agent-fixable): its id is stable across heads, counts and causes, the
    text names the untested mutants (or says the total is unknown) and the causes; the hint to raise the budget comes
    only with a budget hit. entries: the run's other entries (its unconfirmed survivors)."""
    tested, total = check.get("tested"), check.get("total")
    causes = partial_causes(check, entries)
    why = "; ".join(words for _, words in causes)
    if total is None:
        problem = f"R3 partial: total unknown ({tested if tested is not None else '?'} tested): {why}"
    elif tested is None:
        problem = f"R3 partial: {total} mutants, tested count unknown: {why}"
    else:
        problem = f"R3 partial: {total - tested}/{total} mutants untested: {why}"
    e = entry("R3", "", 0, PARTIAL_KEY, "agent-fixable", "confirm", problem,
              " ".join(CAUSE_HINTS[c] for c, _ in causes), "treating a partial R3 as tested")
    return finalize([e])[0]


def _repo_path(project_dir, path):
    """cargo-mutants names files relative to the crate dir; the result names them relative to the repo root."""
    return path if project_dir == "." else posixpath.join(project_dir, path)


def _repo_name(project_dir, m):
    """a cargo-mutants mutant's name with its file named from the repo root, as verdict() writes it into a problem."""
    raw, name = str(m.get("file", "")), str(m.get("name", ""))
    return _repo_path(project_dir, raw) + name[len(raw):] if name.startswith(raw + ":") else name


def _baseline_timeout_note(timeout_s):
    """n/a note for a baseline that timed out: names the seconds and the budget. The baseline runs once, before the shards,
    and no per-mutant setting caps it (#46), so the budget is the input to raise."""
    after = f" after {timeout_s:g}s" if timeout_s is not None else ""
    return (f"baseline tests timed out{after}: mutants not run; raise mutation-budget (the baseline runs once, before "
            "the shards, and is bounded by the budget)")


def verdict(mo, rc, text, adapter, test_globs, wall_s=None, project_dir=".", timeout_s=None, skipped_baseline=False):
    """R3 verdict of one run. mo: the mutants.out directory (cargo-mutants -o DIR writes DIR/mutants.out).
    rc: the exit code, "timeout" (budget killed the run), or None (tool not runnable). text: its output.
    wall_s: the runner's clock for this run, if measured. project_dir: the crate dir under the repo root.
    timeout_s: the --timeout (seconds) the run was given, or None (auto): named in a baseline timeout's note.
    skipped_baseline: the run was `--baseline skip` (shards, #46): no Baseline outcome is expected then.
    Returns (check, entries): check is {status, note[, tested, total, timing]}, entries are finalized contract entries."""
    if rc is None:
        return _check("n/a", f"cargo-mutants not runnable (env): {_first_line(text)}; check the cargo-mutants install step"), []
    mutants = _load(os.path.join(mo, "mutants.json"))
    total = len(mutants) if isinstance(mutants, list) else None
    doc = _load(os.path.join(mo, "outcomes.json"))
    rows = _mutant_outcomes(doc)
    tested = len(rows)
    counts = {k: sum(1 for s, _, _ in rows if s == k) for k in ("MissedMutant", "CaughtMutant", "Timeout", "Unviable")}
    entries = []
    for summary, m, _ in rows:
        raw = m.get("file", "")
        file = _repo_path(project_dir, raw)
        if summary != "MissedMutant" or adapter.classify(file, test_globs) != "prod":
            continue
        name = m.get("name", "")
        if name.startswith(raw + ":"):
            name = file + name[len(raw):]
        desc = _desc(name)
        entries.append(entry("R3", file, m.get("span", {}).get("start", {}).get("line", 0), f"missed:{file}|{desc}",
                             "agent-fixable", "fail", f"MISSED mutant {name}",
                             f"add an assert that fails for this mutant: {desc}." + HOW,
                             f"MISSED mutant `{desc}` in `{file}`"))
    entries = finalize(entries)
    missed = counts["MissedMutant"]
    timing = _timing(doc, rows, wall_s)

    def done(check, ents):
        if timing:
            check["timing"] = timing
        return check, ents

    return (_cut_short(rc, done, _baseline(doc), tested, total, missed, entries, timeout_s, skipped_baseline)
            or _ended(rc, done, doc, tested, total, counts, missed, entries, text))


def _cut_short(rc, done, base, tested, total, missed, entries, timeout_s, skipped_baseline):
    """verdict's answer when the budget killed the run or its baseline did not pass; None for any other exit code."""
    if rc == "timeout":
        shown = f"{tested}/{total if total is not None else '?'}"
        if base is None and not skipped_baseline:  # killed before the baseline ended: no mutant ran
            return done(_check("partial", f"{shown} tested: budget hit, baseline did not finish: no mutant run", 0, total),
                        [])
        if missed:
            return done(_check("fail", f"{shown} tested: budget hit, {missed} missed", tested, total), entries)
        return done(_check("partial", f"{shown} tested: budget hit, no MISSED so far", tested, total), [])
    if rc == 4 and base is not None and base.get("summary") == "Timeout":
        return done(_check("n/a", _baseline_timeout_note(timeout_s)), [])
    if rc == 4:
        return done(_check("fail", "baseline tests fail at head: mutants not run"), [
            finalize([entry("R3", "", 0, "baseline", "agent-fixable", "fail", "baseline tests fail at head: mutants not run",
                            "fix the failing tests first: mutation needs an unmutated tree that passes",
                            "a mutation check that did not run")])[0]])


def _ended(rc, done, doc, tested, total, counts, missed, entries, text):
    """verdict's answer when the run came to its end: its outcomes, none written, or an exit code it does not know."""
    if rc in (0, 2, 3):
        if doc is None:
            if rc == 0 and not total:
                return done(_check("pass", "0 mutants in the diff", 0, 0), [])
            return _check("n/a", f"cargo-mutants wrote no outcomes (env), exit {rc}; see the job log"), []
        status = "fail" if entries else "pass"
        note = (f"{tested}/{total if total is not None else tested} tested: {missed} missed, "
                f"{counts['CaughtMutant']} caught, {counts['Timeout']} timeout, {counts['Unviable']} unviable")
        return done(_check(status, note, tested, total), entries)
    return _check("n/a", f"cargo-mutants exit {rc} (env): {_first_line(text) or 'no output'}; see the job log"), []


def _signal_run(proc, sig):
    """Signal the run's process group (cargo-mutants and what did not leave it), then the process itself. An OS
    without process groups (Windows) gets the signal to the process alone."""
    killpg = getattr(os, "killpg", None)
    if killpg:
        try:
            killpg(proc.pid, sig)
        except OSError:
            pass
    try:
        proc.send_signal(sig)
    except OSError:
        pass


def _stop(proc):
    """Over budget: SIGTERM first so cargo-mutants can stop its children (it puts cargo test in its own group, which
    a group signal does not reach); SIGKILL after KILL_GRACE; the wait for the killed process is bounded too."""
    _signal_run(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=KILL_GRACE)
    except subprocess.TimeoutExpired:
        _signal_run(proc, getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows: SIGTERM is TerminateProcess
        try:
            proc.wait(timeout=REAP)
        except subprocess.TimeoutExpired:
            pass  # a child that escaped the group may outlive it; the runner still returns


def default_runner():
    """Real runner: (argv, cwd, budget seconds or None) -> (rc, output); rc None when the executable is missing,
    "timeout" when the budget stopped the run. Output goes to a file, not a pipe, so no child holding it can block
    the runner. MECH_TEST_STUB, when set, replaces argv[0] (the stub, like the R1/R4 runner)."""
    stub = os.environ.get("MECH_TEST_STUB")

    def run(argv, cwd, budget):
        argv = red.stubbed(argv, stub)
        with tempfile.TemporaryFile() as out:
            try:
                proc = subprocess.Popen(argv, cwd=cwd, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            except (OSError, ValueError) as e:  # red's split: the program's own errors env, the run's CannotStart
                return red.start_failed(argv, cwd, e)
            try:
                proc.wait(timeout=budget)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                _stop(proc)
                rc = "timeout"
            out.seek(0)
            return rc, out.read().decode("utf-8", "replace")

    run.real = not stub  # it starts the program argv names (#291)
    return run


DIAG_LINES = 40  # lines of cargo-mutants' own log printed to stderr on a non-pass R3


def diag_output(tool, status, text):
    """A run that produced no result (python: the tests fail before any mutant runs): the last DIAG_LINES of the tool's
    output to stderr, so the job log names the failing test. Progress spinner frames are dropped. stdout stays the JSON."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and not "\u2800" <= ln[0] <= "\u28ff"]
    tail = lines[-DIAG_LINES:]
    print(f"mech-review: R3 {status}: last {len(tail)} lines of {tool} output", file=sys.stderr)
    for line in tail:
        print(line, file=sys.stderr)


def _diagnose(mo, text, status):
    """A non-pass R3: the last DIAG_LINES of cargo-mutants' log/baseline.log (its output when no log was written) to
    stderr, so the job log shows why. stdout stays the JSON contract."""
    try:
        with open(os.path.join(mo, "log", "baseline.log"), encoding="utf-8", errors="replace") as f:
            lines, src = f.read().splitlines(), "log/baseline.log"
    except OSError:
        lines, src = (text or "").splitlines(), "output"
    tail = lines[-DIAG_LINES:]
    print(f"mech-review: R3 {status}: last {len(tail)} lines of cargo-mutants {src}", file=sys.stderr)
    for line in tail:
        print(line, file=sys.stderr)


class CargoMutants:
    """R3 for rust: cargo-mutants --in-diff in the crate dir of a worktree at head; verdict from its output files.
    mutant_timeout None (auto) sends no --timeout: cargo-mutants sets the per-mutant limit from the baseline, and the
    baseline runs unlimited. A number sends --timeout N, which also caps the baseline (cargo-mutants 27.1.0)."""
    default_cmd = DEFAULT_CMD

    def check(self, rv, cmd, budget_min, shard, mutant_timeout, runner, max_mutants=DEFAULT_MAX_MUTANTS):
        """max_mutants: the cap (#26). The diff's mutants are listed first; within the cap cargo-mutants runs them all
        (its own round-robin shards). Past it, the riskiest max_mutants are dealt round-robin over the shards and each
        shard names its own with one `--re` per mutant; the rest are untested (partial)."""
        repo, mb, head, adapter, test_globs, project_dir = rv
        cmd = cmd or self.default_cmd
        rc, text = runner(shlex.split(cmd) + ["--version"], repo, PROBE_TIMEOUT)
        if rc != 0 or not text.startswith("cargo-mutants"):
            return _check("n/a", f"cargo-mutants not installed (env): `{cmd}` not runnable; check the cargo-mutants install step"), []
        budget = None if budget_min is None else budget_min * 60
        tmp = tempfile.mkdtemp(prefix="mech-mutants-")
        try:
            diff_path = os.path.join(tmp, "in.diff")
            relative = [] if project_dir == "." else [f"--relative={project_dir}"]
            with open(diff_path, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(git(repo, "diff", "--no-ext-diff", "--no-textconv", "-U0", "--src-prefix=a/", "--dst-prefix=b/",
                            *relative, mb, head))
            out_parent = os.path.join(tmp, "out")
            # a per-mutant timeout means the baseline was measured by the baseline step: skip it here (#46)
            limit = [] if mutant_timeout is None else ["--baseline", "skip", "--timeout", str(mutant_timeout)]
            argv = shlex.split(cmd) + ["--in-diff", diff_path] + limit + ["--colors", "never", "--output", out_parent]
            with red.worktree(repo, head) as wt:
                crate, bad = crate_check(rv, wt)
                if bad:
                    return bad
                lrc, ltext = runner(shlex.split(cmd) + ["--list", "--json", "--in-diff", diff_path, "--colors", "never"],
                                    crate, PROBE_TIMEOUT)
                try:
                    listed = listed_mutants(ltext) if lrc == 0 else None
                except ValueError as e:
                    return _check("n/a", f"cargo-mutants --list output is not a mutant list (env): {e}"), []
                if listed is None:
                    return _check("n/a", f"cargo-mutants --list failed (env): {_first_line(ltext) or f'exit {lrc}'}; "
                                         "see the job log"), []
                capped = len(listed) > max_mutants
                if capped:
                    ordered = rust_order(listed)
                    own, extra = cap_share(ordered, max_mutants, shard)
                    counted = cap_counted(ordered, own, extra, max_mutants)
                    if not own:
                        return empty_share(apply_cap(_check("pass", "0 mutants in this shard", 0, 0), own, extra,
                                                     max_mutants), counted), []
                    for m in own:
                        argv += ["--re", "^" + rust_regex_escape(str(m.get("name", ""))) + "$"]
                elif shard:
                    argv += ["--sharding", "round-robin", "--shard", shard]
                t0 = time.monotonic()
                rc, text = runner(argv, crate, budget)
                wall = time.monotonic() - t0
            mo = os.path.join(out_parent, "mutants.out")
            check, ents = verdict(mo, rc, text, adapter, test_globs, wall_s=wall, project_dir=project_dir,
                                  timeout_s=mutant_timeout, skipped_baseline=mutant_timeout is not None)
            if capped:
                ran = _load(os.path.join(mo, "mutants.json"))
                ran = {m.get("name") for m in ran if isinstance(m, dict)} if isinstance(ran, list) else set()
                stray = ran - {m.get("name") for m in own}
                if stray:  # cargo-mutants ORs --re with the crate config's examine_re: the pick was not kept
                    check = _check("n/a", f"cargo-mutants ran {len(stray)} mutant(s) outside this shard's pick "
                                          f"(env): the cap was not kept; an `examine_re` in .cargo/mutants.toml "
                                          "is ORed with --re: remove it, or raise max-mutants")
                    # a MISSED mutant of the shard's own pick is still a finding: its entry stays
                    mine = {f"MISSED mutant {_repo_name(project_dir, m)}" for m in own}
                    ents = [e for e in ents if e["problem"] in mine]
                else:
                    check = apply_cap(check, own, extra, max_mutants)
                    if check["status"] == "n/a":
                        ents = []
                    else:  # the mutants outcomes.json says ran: the ones the check counts as tested
                        outcomes = _mutant_outcomes(_load(os.path.join(mo, "outcomes.json")))
                        tested = {m.get("name") for _, m, _ in outcomes if isinstance(m, dict)}
                        check = with_risk(check, counted, [m for m in own if m.get("name") in tested], rust_risk)
            if check["status"] != "pass":
                _diagnose(mo, text, check["status"])
            return check, ents
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def baseline(self, rv, cmd, budget_min, shards, runner=None, max_mutants=DEFAULT_MAX_MUTANTS):
        """The baseline step (rust, once per PR, #46): cargo-mutants' own unmutated run, which the shards then skip. The
        mutant list comes from `--list --json`. One mutant is run with `--build-timeout 0`, so its build is killed at once
        and the baseline is the only work (the build limit does not reach the baseline). No --timeout: the baseline is
        bounded by mutation-budget. Shards = min(shards, mutants): round-robin over the list, none empty."""
        repo, mb, head, adapter, test_globs, project_dir = rv
        cmd = cmd or self.default_cmd
        runner = runner or default_runner()
        rc, text = runner(shlex.split(cmd) + ["--version"], repo, PROBE_TIMEOUT)
        if rc != 0 or not text.startswith("cargo-mutants"):
            return _payload(False, 0, None, None, _check("n/a", f"cargo-mutants not installed (env): `{cmd}` not runnable; "
                                                                "check the cargo-mutants install step"), [])
        budget = None if budget_min is None else budget_min * 60
        tmp = tempfile.mkdtemp(prefix="mech-baseline-")
        try:
            diff_path = os.path.join(tmp, "in.diff")
            relative = [] if project_dir == "." else [f"--relative={project_dir}"]
            with open(diff_path, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(git(repo, "diff", "--no-ext-diff", "--no-textconv", "-U0", "--src-prefix=a/", "--dst-prefix=b/",
                            *relative, mb, head))
            out_parent = os.path.join(tmp, "out")
            with red.worktree(repo, head) as wt:
                crate, bad = crate_check(rv, wt)
                if bad:
                    return _payload(False, 0, None, None, *bad)
                lrc, ltext = runner(shlex.split(cmd) + ["--list", "--json", "--in-diff", diff_path, "--colors", "never"],
                                    crate, PROBE_TIMEOUT)
                if lrc != 0:
                    return _payload(False, 0, None, None, _check("n/a", f"cargo-mutants --list failed (env): "
                                                                         f"{_first_line(ltext) or f'exit {lrc}'}; see the job log"), [])
                try:
                    mutants = listed_count(ltext)
                except ValueError as e:
                    return _payload(False, 0, None, None, _check("n/a", f"cargo-mutants --list output is not a mutant list "
                                                                         f"(env): {e}"), [])
                if mutants == 0:
                    return _payload(False, 0, 0, None, _check("pass", "0 mutants in the diff", 0, 0), [])
                argv = shlex.split(cmd) + ["--in-diff", diff_path, "--build-timeout", "0", "--sharding", "round-robin",
                                           "--shard", f"0/{mutants}", "--colors", "never", "--output", out_parent]
                t0 = time.monotonic()
                rc, text = runner(argv, crate, budget)
                wall = time.monotonic() - t0
                cfg = cargo_config(crate)  # read while the worktree exists
            mo = os.path.join(out_parent, "mutants.out")
            result = _baseline_outcome(mo, rc, text, budget_min, mutants, shards, cfg, wall, max_mutants)
            if result["check"]["status"] in ("fail", "n/a"):
                _diagnose(mo, text, result["check"]["status"])
            return result
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def cargo_config(crate):
    """(timeout_multiplier, minimum_test_timeout) from the crate's .cargo/mutants.toml (cargo-mutants' snake_case keys), or
    its defaults. The derived per-mutant timeout uses them, so it is the value cargo-mutants would have set.
    tomllib (python 3.11+) is imported here, where a config file is read, and nowhere else: every other subcommand,
    and a crate without that file, runs on an older python."""
    mult, minimum = TIMEOUT_MULTIPLIER, MIN_TEST_TIMEOUT
    path = os.path.join(crate, ".cargo", "mutants.toml")
    if os.path.isfile(path):
        try:
            import tomllib
        except ImportError:
            raise Die("reading .cargo/mutants.toml needs python 3.11 or newer (tomllib)") from None
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
        mult = float(cfg.get("timeout_multiplier", mult))
        minimum = float(cfg.get("minimum_test_timeout", minimum))
    return mult, minimum


def derive_timeout(base_test_s, multiplier=TIMEOUT_MULTIPLIER, minimum=MIN_TEST_TIMEOUT):
    """The per-mutant test timeout cargo-mutants sets from the baseline test time (timeouts.rs test_timeout):
    max(minimum, ceil(baseline * multiplier)) seconds. Whole seconds come back as an int (the workflow passes them as text)."""
    t = max(float(minimum), float(math.ceil(base_test_s * multiplier)))
    return int(t) if t == int(t) else t


def listed_mutants(text):
    """The mutants (dicts) in `cargo mutants --list --json` output. The runner merges stderr into the output, so log
    lines may come before the array; the array starts on a line of its own (nested arrays are indented). No array at all
    is no mutant (cargo-mutants prints nothing for an empty list). ValueError when the array does not parse."""
    m = re.search(r"^\[", text or "", re.M)
    if m is None:
        return []
    doc, _ = json.JSONDecoder().raw_decode(text[m.start():])
    if not isinstance(doc, list):
        raise ValueError("not a JSON list")
    return [x if isinstance(x, dict) else {} for x in doc]


def listed_count(text):
    """Mutants in `cargo mutants --list --json` output (see listed_mutants)."""
    return len(listed_mutants(text))


def _payload(run, count, mutants, timeout, check, ents):
    """The baseline step's result. run: the shards run. count: shards to run. mutants: in the diff (None when not counted by
    the tool). timeout: per-mutant seconds derived from the measured baseline (None when not derived). check: the R3 check
    (final when run is false, a placeholder when true). ents: its finalized entries."""
    return {"run": run, "count": count, "mutants": mutants, "timeout": timeout, "check": check, "entries": ents}


def shard_count(shards, mutants, est_min, budget_min):
    """#26: min(shards, mutants, ceil(estimated minutes / (budget / 2))), at least 1: each shard aims at half its budget,
    so a small PR gets one shard and no shard is empty. No budget: no time term."""
    n = min(max(1, shards), max(1, mutants))
    if budget_min:
        n = min(n, math.ceil(est_min / (budget_min / 2)))
    return max(1, n)


def _baseline_budget_note(budget_min):
    return (f"baseline timed out: it did not finish within mutation-budget ({budget_min:g} min): mutants and shards not "
            "run; raise mutation-budget")


def _baseline_outcome(mo, rc, text, budget_min, mutants, shards, cfg, wall, max_mutants=DEFAULT_MAX_MUTANTS):
    """The baseline step's payload from cargo-mutants' Baseline outcome. Fail (tests fail at head) and n/a (timed out by the
    budget, or the tool did not write a baseline) end the R3 check here; Success derives the per-mutant timeout and lets the
    shards run."""
    base = _baseline(_load(os.path.join(mo, "outcomes.json")))
    if base is None:
        if rc == "timeout":
            return _payload(False, 0, mutants, None, _check("n/a", _baseline_budget_note(budget_min)), [])
        return _payload(False, 0, mutants, None, _check("n/a", f"cargo-mutants wrote no baseline (env), exit {rc}: "
                                                              f"{_first_line(text) or 'no output'}; see the job log"), [])
    summary = base.get("summary")
    phases = base.get("phase_results")
    if summary == "Failure":
        ents = finalize([entry("R3", "", 0, "baseline", "agent-fixable", "fail", "baseline tests fail at head: mutants not run",
                               "fix the failing tests first: mutation needs an unmutated tree that passes",
                               "a mutation check that did not run")])
        return _payload(False, 0, mutants, None, _check("fail", "baseline tests fail at head: mutants not run"), ents)
    if summary == "Timeout":
        return _payload(False, 0, mutants, None, _check("n/a", _baseline_timeout_note(None)), [])
    if summary != "Success":
        return _payload(False, 0, mutants, None, _check("n/a", f"baseline {summary} (env): see the job log"), [])
    test_s = _phase(phases, "Test", absent=None)
    if test_s is None:
        return _payload(False, 0, mutants, None, _check("n/a", "baseline test time unreadable in outcomes.json (env): "
                                                               "see the job log"), [])
    mult, minimum = cfg
    timeout = derive_timeout(test_s, mult, minimum)
    timing = {"wall_s": round(wall, 2), "baseline_test_s": round(test_s, 2)}
    build_s = _phase(phases, "Build", absent=None)
    if build_s is not None:
        timing["baseline_build_s"] = round(build_s, 2)
    tested = min(mutants, max_mutants)
    est_min = tested * (test_s + (build_s or 0.0)) / 60
    count = shard_count(shards, tested, est_min, budget_min)
    chk = _check("skipped", f"baseline ok: {mutants} mutants, {tested} under max-mutants {max_mutants}, in {count} "
                            f"shard(s) (estimated {est_min:.1f} min: "
                            f"build and test of the baseline per mutant), per-mutant timeout {timeout:g}s "
                            f"({mult:g}x the baseline test time, at least {minimum:g}s)")
    chk["timing"] = timing
    return _payload(True, count, mutants, timeout, chk, [])


MUTMUT_RESULT = re.compile(r"^ {4}(\S+): (.+?)\s*$", re.M)  # "    calc.core.x_add__mutmut_1: survived"
MUTMUT_SHOW_HEADER = re.compile(r"^--- (.+)$", re.M)  # "--- src/calc/core.py": the file of the mutated function


def parse_results(text):
    """[(mutant name, status)] from `mutmut results --all True`; noise lines (warnings, progress) are skipped."""
    return MUTMUT_RESULT.findall(text or "")


def parse_show(text):
    """(removed, added) of the first hunk of `mutmut show NAME` (whitespace-stripped), or None without a diff.
    The hunk covers the mutated function, so its line numbers are not the file's: see locate()."""
    removed, added, in_hunk = [], [], False
    for line in (text or "").splitlines():
        if line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("-"):
            removed.append(line[1:].strip())
        elif in_hunk and line.startswith("+"):
            added.append(line[1:].strip())
    if not removed and not added:
        return None
    return (" ".join(removed), " ".join(added))


def show_file(text):
    """the file a `mutmut show` diff is for (its `--- ` header), or None."""
    m = MUTMUT_SHOW_HEADER.search(text or "")
    return m.group(1).strip() if m else None


def mutant_scope(name):
    """(class chain, function) a mutmut name points at: `calc.core.x_add__mutmut_1` -> ([], "add");
    `calc.core.xǁCalcǁadd__mutmut_1` -> (["Calc"], "add") (mutmut joins the scope with U+01C1); None for any other form."""
    seg = name.rsplit(".", 1)[-1].split("__mutmut_")[0]
    if seg.startswith("x_"):
        return [], seg[2:]
    if seg.startswith("x") and "\u01c1" in seg:
        parts = seg[2:].split("\u01c1")  # "x" + separator + Class + separator + method
        return parts[:-1], parts[-1]
    return None


def _block_end(lines, start):
    """index after the block whose header is lines[start]: the first non-blank line at or left of its indent."""
    indent = len(lines[start]) - len(lines[start].lstrip())
    return next((j for j in range(start + 1, len(lines))
                 if lines[j].strip() and len(lines[j]) - len(lines[j].lstrip()) <= indent), len(lines))


def _find(lines, lo, hi, pattern):
    """first line index in [lo, hi) that the pattern matches at its start, or None."""
    rx = re.compile(pattern)
    return next((i for i in range(lo, hi) if rx.match(lines[i])), None)


def scope_span(src, name):
    """(first, last) 1-based lines of the function a mutmut name points at, or None when the name cannot be mapped
    (no such class or function in the file, or a name form this does not read). A method is searched for inside its
    class, so the same method name in two classes resolves to the right one. git's lines (LF counted, #107 review
    N1): what the diff's changed lines are compared with."""
    span = _py_span(src, name)
    return None if span is None else (lf_line(src, span[0], PYTHON), lf_line(src, span[1], PYTHON))


def _py_span(src, name):
    """scope_span in python's lines (LF, CRLF or a lone CR ends one, as ast and mutmut number them): the lines its
    callers cut and count offsets in."""
    scope = mutant_scope(name)
    if scope is None:
        return None
    chain, fn = scope
    lines = source_lines(src, PYTHON)  # mutmut's names and offsets are python's lines (ast, libcst)
    lo, hi = 0, len(lines)
    for cls in chain:
        start = _find(lines, lo, hi, rf"\s*class\s+{re.escape(cls)}\b")
        if start is None:
            return None
        lo, hi = start + 1, _block_end(lines, start)
    if chain:
        start = _find(lines, lo, hi, rf"\s*(async\s+)?def\s+{re.escape(fn)}\s*\(")
    else:
        start = _find(lines, 0, len(lines), rf"(async\s+)?def\s+{re.escape(fn)}\s*\(")  # column 0: a module function
    if start is None:
        return None
    end = _block_end(lines, start)
    while not lines[end - 1].strip():
        end -= 1  # the blank lines between this function and the next are not its own (the def line ends the walk)
    return start + 1, end


def locate(src, name, removed):
    """1-based line of the removed text in the function a mutmut name points at (scope_span), or None when the name
    cannot be mapped or the text is not in that function. git's line (#107 review N1)."""
    span = _py_span(src, name)
    if span is None:
        return None
    lines = source_lines(src, PYTHON)
    for j in range(span[0] - 1, span[1]):
        if lines[j].strip() == removed:
            return lf_line(src, j + 1, PYTHON)
    return None


# what every MISSED hint ends with: the way out of a mutant is a behaviour test, a simpler line, or the owner
HOW = (" Assert what a caller or user can observe. If the change alters nothing observable (an equivalent mutant), "
       "simplify the code until the variant is gone, or hand the entry to the owner (Needs-you). Never assert an "
       "internal call, and never move or rewrite the line only to get past this check.")

# the project's whole test suite, as a person runs it: -B and no cache so a file rewritten within one second is read
# again; mutmut's working copy under mutants/ holds a second copy of the tests and is left out
SUITE = ["python3", "-B", "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--ignore=mutants"]
SUITE_FACTOR, SUITE_FLOOR = 5, 30  # one suite run on a mutant may take 5x the clean run, and at least 30 s


def suite_state():
    """the retry's state before any run: {caught, targeted, hung, passed, unreached, why}: caught by the whole suite,
    caught by the targeted tests (#131), hung the whole suite, ran the whole suite and passed (names), not confirmed
    (items), and for each of those {name: (reason, its words for the hint, whether a targeted retry ran on it)}"""
    return {"caught": 0, "targeted": 0, "hung": 0, "passed": set(), "unreached": [], "why": {}}


# why a survivor is unconfirmed (#131): what the note says after BUDGET_MARK, and the hint's words
BEFORE_SUITE, BEFORE_TARGETED, BOUND, SKIPPED = "suite", "targeted", "bound", "skipped"
WHY_NOTE = {BEFORE_SUITE: " before the whole-suite retry", BEFORE_TARGETED: " before the targeted retry",
            BOUND: ": less than one whole-suite retry left"}
WHY_HINT = {BEFORE_SUITE: "the budget ended before the whole suite could try it",
            BEFORE_TARGETED: "the budget ended before its targeted retry"}

# an import statement (#131): a `from x import (...)` over several lines, or one line (CRLF line ends, `#` comments
# and backslash continuations are dealt with first); a docstring line that reads like one counts too
IMPORT_STMT = re.compile(r"^[ \t]*(?:from[ \t]+[\w.]+[ \t]+import[ \t]*\([^)]*\)|(?:from|import)[ \t][^\n]*)", re.M)


def names_module(text, stem):
    """an import statement in text names the module by its stem as a whole word: `import calc`, `from pkg import
    calc`, `from pkg.calc import x`, `from . import calc` (`calc_util` and `calculator` do not name `calc`). No stem
    (a root __init__.py) names nothing."""
    if not stem:
        return False
    word = re.compile(r"\b" + re.escape(stem) + r"\b")
    text = re.sub(r"#[^\n]*", "", text.replace("\r\n", "\n")).replace("\\\n", " ")  # comments, continuations
    return any(word.search(m.group(0)) for m in IMPORT_STMT.finditer(text))


def module_stem(path):
    """the name a test imports the module by: the file's stem, a package's dir name for its __init__.py ("" at the
    root)"""
    stem = posixpath.basename(path)[:-len(".py")]
    return posixpath.basename(posixpath.dirname(path)) if stem == "__init__" else stem


def _collected(path, adapter, test_globs, project_dir):
    """true for a test file under the project dir: one the test paths hold and pytest collects by name"""
    return (path and _under(path, project_dir) and adapter.classify(path, test_globs) == "test"
            and PY_TEST_FILE.fullmatch(posixpath.basename(path)))


def targeted_tests(rv, wt, files):
    """{changed production file: its targeted test sets, each a sorted tuple of paths relative to the crate dir} (#131).
    The test files are the files at head under the project dir that the test paths hold and pytest collects by name
    (test_*.py, *_test.py, tests.py). A module's sets, in this order: its own tests, the files whose name holds its
    stem as a word between underscores (test_calc.py, test_calc_cli.py for calc.py) or with an import statement that
    names it (names_module); then the test files the PR adds or changes that are not among them. A set that holds more
    than half the test files is left out: its run costs about what the whole suite's does. wt: the worktree at head,
    where the files are read."""
    repo, mb, head, adapter, test_globs, project_dir = rv
    tests = [p for p in git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", head).split("\0")
             if _collected(p, adapter, test_globs, project_dir)]
    changed = {ch.new for ch in red.changes(repo, mb, head)} & set(tests)
    texts = {}

    def text(p):
        if p not in texts:
            texts[p] = _read(os.path.join(wt, p)) or ""
        return texts[p]
    out = {}
    for f in files:
        stem = module_stem(f)
        own = {p for p in tests if stem and (f"_{stem}_" in "_" + posixpath.basename(p)[:-len(".py")] + "_"
                                             or names_module(text(p), stem))}
        sets = (own, changed - own)
        out[f] = [tuple(sorted(_crate_path(project_dir, p) for p in g)) for g in sets if g and 2 * len(g) <= len(tests)]
    return out


def suite_seconds(crate):
    """the whole suite's expected seconds: the sum of the test durations in mutmut's stats in the crate (its listing
    step loads or writes them), or None when there are none or they do not read."""
    try:
        with open(os.path.join(crate, "mutants", STATS_FILE), encoding="utf-8") as f:
            durations = json.load(f).get("duration_by_test")
        got = [_secs(v) for v in durations.values()]
    except (OSError, ValueError, AttributeError, OverflowError):
        return None
    if not got or None in got:
        return None
    total = sum(got)  # floats: finite durations can still sum past the largest one (#131 review R1)
    return total if math.isfinite(total) else None


def _clean_run(runner, cmd, crate, spare, n, hang=None):
    """the run on the unmutated tree a retry is judged against, given spare seconds of budget (None: no limit) and at
    most hang seconds: (status, its seconds). status: "ok", "cut" (the budget ended it: no retry is reached) or "red"
    (not runnable here, failing without any mutant, or past hang: it can say nothing about one)."""
    cut = hang is None or (spare is not None and spare <= hang)
    t0 = time.monotonic()
    rc, _ = runner(cmd, crate, spare if cut else hang)
    took = time.monotonic() - t0
    if rc == 0:
        return "ok", took
    print(f"mech-review: R3: {'whole suite' if cmd == SUITE else 'targeted tests'} not used for {n} missed mutant(s): "
          f"`{' '.join(cmd)}` ends with {rc} on the unmutated tree", file=sys.stderr)
    return ("cut" if rc == "timeout" and cut else "red"), took


def _retry_one(runner, base, crate, project_dir, item, cmd, limit, spare, turn):
    """`mutmut apply` writes the mutant into the worktree, cmd runs once (at most limit seconds, or what is left of the
    budget), and the file is put back. Returns "unapplied", "caught", "passed", "hung" or "cut" (the budget cut it)."""
    path = os.path.join(crate, _crate_path(project_dir, item[1]))
    with open(path, "rb") as f:
        original = f.read()
    stamp = os.stat(path)
    try:
        arc, _ = runner(base + ["apply", item[0]], crate, PROBE_TIMEOUT)
        with open(path, "rb") as f:
            applied = arc == 0 and f.read() != original
        if not applied:
            return "unapplied"
        # python trusts cached bytecode whose source time (whole seconds) and size match, and a test's child
        # process writes that cache: each mutant's file gets a time of its own, so no run reads another's code
        os.utime(path, (stamp.st_atime, int(stamp.st_mtime) + turn))
        cut = spare is not None and spare < limit
        rc = runner(cmd, crate, spare if cut else limit)[0]
    finally:
        with open(path, "wb") as f:
            f.write(original)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    if rc == "timeout":
        return "cut" if cut else "hung"
    return "caught" if isinstance(rc, int) and rc != 0 else "passed"


def _spent(spare):
    return spare is not None and spare <= 0


def retry_survivors(runner, base, crate, project_dir, found, left, targets=None, order=None, suite_s=None):
    """mutmut credits a test with a mutant only when the test calls the function inside mutmut's own process, under
    the module name mutmut derives from the file path. A test that reaches the code another way (it starts the program,
    or imports the file under another name) is a real test all the same, and cargo-mutants and Stryker's command
    runner count it. So each mutant still missed on a changed line gets more tries, each on the mutant written into the
    worktree by `mutmut apply` (the file is put back after each), the survivors taken in risk order (order: the names
    in risk order; a name not in it goes last, by its place in found), so no verdict depends on the order mutmut
    lists them in (#131):
    1. its targeted tests (targets: {repo file: test sets, crate-relative}): per set, one clean run (shared by the
       mutants that have that set; stopped at the suite's expected seconds, suite_s, when known), then one run per
       mutant; a failing run has caught it. A run that passes or takes over 5x its clean run proves nothing: the next
       set, then the whole suite, tries the mutant.
    2. the whole suite, for every mutant step 1 did not catch, after one clean run, which is not started when
       suite_s is known and twice it does not fit the budget left (the clean run and one retry); a failing suite has
       caught it. A retry starts only while the budget left holds one clean run's seconds (a passing retry costs
       about that); a run over 5x the clean run (at least 30 s) is a hang, neither caught nor missed.
    found: [(name, repo file, line, desc, status)]; left(): seconds of budget left, or None.
    Returns (still missed, state): state["passed"] holds the names the whole suite ran against and passed;
    state["unreached"] the items no retry confirmed, untested (#26), each an unconfirmed survivor (#79), with
    state["why"] saying why. Both lists keep found's order."""
    state = suite_state()
    turns = itertools.count(1)
    place = {item[0]: i for i, item in enumerate(found)}
    rank = {n: i for i, n in enumerate(order or ())}
    ranked = sorted(found, key=lambda it: (rank.get(it[0], len(rank)), place[it[0]]))
    hang = None if suite_s is None else max(SUITE_FLOOR, suite_s)
    tried = set()

    def unreached(item, why, words):
        state["unreached"].append(item)
        state["why"][item[0]] = (why, words, item[0] in tried)

    clean, rest, missed = {}, [], []
    for item in ranked:
        got = None
        for tests in (targets or {}).get(item[1], ()):
            spare = left()
            if _spent(spare):
                got = "cut"
                break
            if tests not in clean:
                n = sum(1 for it in ranked if tests in (targets or {}).get(it[1], ()))
                status, took = _clean_run(runner, SUITE + list(tests), crate, spare, n, hang)
                clean[tests] = (status, max(SUITE_FLOOR, SUITE_FACTOR * took))
                spare = left()
            status, limit = clean[tests]
            if status == "cut" or (status == "ok" and _spent(spare)):
                got = "cut"
                break
            if status != "ok":
                continue
            got = _retry_one(runner, base, crate, project_dir, item, SUITE + list(tests), limit, spare, next(turns))
            if got == "passed":
                tried.add(item[0])  # a targeted run on it finished and passed: the hint may say so
            if got in ("caught", "cut", "unapplied"):
                break
        if got == "caught":
            state["targeted"] += 1
        elif got == "cut":
            unreached(item, BEFORE_TARGETED, WHY_HINT[BEFORE_TARGETED])
        elif got == "unapplied":
            missed.append(item)  # no run can try a mutant mutmut cannot write
        else:
            rest.append(item)
    if rest:
        spare = left()
        if _spent(spare):
            for item in rest:
                unreached(item, BEFORE_SUITE, WHY_HINT[BEFORE_SUITE])
            rest = []
        elif suite_s is not None and spare is not None and 2 * suite_s > spare:
            words = (f"whole suite's clean run skipped: expected {round(suite_s)} s, twice that does not fit the "
                     f"{round(spare)} s left")
            for item in rest:
                unreached(item, SKIPPED + ": " + words, f"the {words.replace('clean run skipped', 'clean run was skipped')}")
            rest = []
        else:
            status, took = _clean_run(runner, SUITE, crate, spare, len(rest))
            if status == "cut":  # the budget ended the clean run: no retry was reached
                for item in rest:
                    unreached(item, BEFORE_SUITE, WHY_HINT[BEFORE_SUITE])
                rest = []
            elif status == "red":
                missed += rest
                rest = []
        limit = max(SUITE_FLOOR, SUITE_FACTOR * took) if rest else 0
        for item in rest:
            spare = left()
            if _spent(spare):
                unreached(item, BEFORE_SUITE, WHY_HINT[BEFORE_SUITE])
                continue
            if spare is not None and spare < took:  # a passing retry costs about the clean run: it would not finish
                unreached(item, BOUND, f"the budget left less than one whole-suite retry ({round(took)} s) for it")
                continue
            got = _retry_one(runner, base, crate, project_dir, item, SUITE, limit, spare, next(turns))
            if got == "caught":
                state["caught"] += 1
            elif got == "hung":
                state["hung"] += 1
            elif got == "cut":
                unreached(item, BEFORE_SUITE, WHY_HINT[BEFORE_SUITE])
            else:
                missed.append(item)
                if got == "passed":
                    state["passed"].add(item[0])
    state["unreached"].sort(key=lambda it: place[it[0]])
    return sorted(missed, key=lambda it: place[it[0]]), state


def why_note(state):
    """the note's words for the unconfirmed survivors (#79, #131): their count per reason, as many groups as reasons"""
    counts = {}
    for item in state["unreached"]:
        why = state["why"].get(item[0], (BEFORE_SUITE,))[0]
        counts[why] = counts.get(why, 0) + 1
    rank = [BEFORE_SUITE, BEFORE_TARGETED, BOUND]  # a fixed order (#131 review N4); a skip's reason comes last
    counts = dict(sorted(counts.items(), key=lambda kv: (rank.index(kv[0]) if kv[0] in rank else len(rank), kv[0])))
    return "".join(f"; {_plural(n, 'unconfirmed survivor')} ({BUDGET_MARK}"
                   f"{WHY_NOTE.get(why, ': ' + why.split(': ', 1)[-1])}): untested" for why, n in counts.items())


MUTANT_DEF = re.compile(r"\s*(?:async\s+)?def\s+(x[^\s(]*__mutmut_(?:orig|\d+))\s*\(")


def mutant_blocks(text):
    """{copy name: its lines} for the function copies mutmut writes into a mutated file: `x_add__mutmut_orig` (the
    function as it is) and one `x_add__mutmut_N` per mutant, each a whole function. Trailing blank lines are dropped."""
    lines = source_lines(text, PYTHON)
    out = {}
    for i, line in enumerate(lines):
        m = MUTANT_DEF.match(line)
        if m:
            end = _block_end(lines, i)
            while not lines[end - 1].strip():
                end -= 1
            out[m.group(1)] = lines[i:end]
    return out


def mutant_change(blocks, name):
    """(offset, removed, added) of a mutant, read from its copy against the original's: the first changed line as a
    0-based offset from the function's def line, and the changed lines' text (stripped, joined: what `mutmut show`
    prints as - and +). A mutant is one edit, so what differs is what lies between the lines the two copies share at
    the top and at the bottom. None when either copy is not in `blocks` or nothing differs."""
    short = name.split(".")[-1]
    fn = short.rpartition("__mutmut_")[0]
    orig, mut = blocks.get(f"{fn}__mutmut_orig"), blocks.get(short)
    if orig is None or mut is None:
        return None
    # the def lines differ by the copy's own name: compare them under the function's real name, as the source has it
    scope = mutant_scope(name)
    real = scope[1] if scope else fn
    a = [orig[0].replace(f"{fn}__mutmut_orig", real)] + orig[1:]
    b = [mut[0].replace(short, real)] + mut[1:]
    if a == b:
        return None
    top = next(i for i in itertools.count() if a[i:i + 1] != b[i:i + 1])
    tail = next(i for i in itertools.count() if a[top:][::-1][i:i + 1] != b[top:][::-1][i:i + 1])
    return top, " ".join(ln.strip() for ln in a[top:len(a) - tail]), " ".join(ln.strip() for ln in b[top:len(b) - tail])


class MutantFiles:
    """mutmut's own files under `<crate>/mutants`, read once per changed file: which file a mutant belongs to (the
    keys of `<file>.meta`) and its function copies. This replaces one `mutmut show` per missed mutant, which re-parses
    the whole mutated file each time. A mutant these files do not explain reads as None: the caller asks mutmut."""

    def __init__(self, crate, paths):
        self.crate, self.paths, self._file_of, self._blocks = crate, list(paths), None, {}

    def _owner(self, name):
        if self._file_of is None:
            self._file_of = {}
            for path in self.paths:
                try:
                    with open(os.path.join(self.crate, "mutants", path + ".meta")) as f:
                        self._file_of.update(dict.fromkeys(json.load(f)["exit_code_by_key"], path))
                except (OSError, ValueError, KeyError, TypeError):
                    continue  # no such file, not JSON, or not mutmut's shape: this file explains no mutant
        return self._file_of.get(name)

    def change(self, name):
        """(crate path of the file, offset, removed, added), or None."""
        path = self._owner(name)
        if path is None:
            return None
        if path not in self._blocks:
            self._blocks[path] = mutant_blocks(_read(os.path.join(self.crate, "mutants", path)))
        got = mutant_change(self._blocks[path], name)
        return got and (path,) + got

    def condition(self, name, offset):
        """the mutant's edit (offset lines below the def line) lies in a branch condition of its function."""
        path = self._owner(name)
        fn = name.split(".")[-1].rpartition("__mutmut_")[0]
        orig = self._blocks.get(path, {}).get(f"{fn}__mutmut_orig")
        return bool(orig) and in_condition(orig, offset)


RESULTS = ["results", "--all", "True"]  # every mutant with its status, the caught ones included


def results(runner, base, crate, paths, version):
    """(exit code, output) of `mutmut results` (RESULTS) in crate, for the files it mutates (paths, crate-relative): read
    from mutmut's own files when they say it (#244), else mutmut is started. version: what its --version printed."""
    text = mutmut_results.printed(crate, paths, version)
    return runner(base + RESULTS, crate, PROBE_TIMEOUT) if text is None else (0, text)


LIST_ONLY = "ekit-list-only-*"  # a mutant filter that matches nothing: `mutmut run` then writes its mutants and stops
NO_MATCH = "Filtered for specific mutants, but nothing matches"  # mutmut's words when a filter matches no mutant


def function_glob(name):
    """the mutmut filter for every mutant of the function a mutant name belongs to:
    `calc.core.x_add__mutmut_3` -> `calc.core.x_add__mutmut_*`."""
    return _glob_escape(name.rpartition("__mutmut_")[0]) + "__mutmut_*"


EARLY = "Stopping early"  # mutmut's words when no test reaches any mutant: every one is then `no tests`


def _clean_failed(rc, text):
    """a `mutmut run` that ended on its clean run: the tests failed before any mutant ran (its stats run or its clean
    test run)."""
    return rc == 1 and ("failed to collect stats" in text or "Failed to run clean test" in text)


def _listed(rc, text):
    """a LIST_ONLY run that shows mutmut starts (#291): it ended as such a run ends, or on its clean run."""
    return _clean_failed(rc, text) or (rc == 1 and (EARLY in text or NO_MATCH in text))


# pytest's record of the tests that failed (its cacheprovider's `lastfailed`, the data of `--lf`), where mutmut's pytest
# keeps it: mutmut 3.8.1 runs pytest in-process in mutants/ with `--rootdir=.`, and the cache dir is the rootdir's
LASTFAILED = ("mutants", ".pytest_cache", "v", "cache", "lastfailed")


def _mutmut_run(runner, argv, crate, timeout):
    """`mutmut run` with pytest's record of failed tests removed first, so what it holds after the run is that run's
    own: pytest keeps the entries of tests a session did not run, and adds the tests of a file whose collection failed
    before and passes now. One test of a mutant has a time limit of its own in it (#307)."""
    try:
        os.remove(os.path.join(crate, *LASTFAILED))
    except OSError:  # none yet (FileNotFoundError), or not a file: then nothing reads as a record
        pass
    return runner(mutmut_version.limited(argv, runner), crate, timeout)


def failed_tests(crate, text):
    """the tests that failed in the `mutmut run` just ended in crate (#155), as pytest recorded them (LASTFAILED: each
    node id whose report failed, a failure or an error in a fixture, and each file whose collection failed): exact
    names, whatever the output shows (a message of several lines under CI=true, an inner run's output, a captured log).
    In the order mutmut's output (text) first shows them (a node id alone between blanks, never inside a longer one),
    those it does not show after, in the record's order (the order they failed in from pytest 7; sorted before). None
    when pytest wrote no record (its cache off or moved: `-p no:cacheprovider`, `cache_dir`) or it is not one pytest
    writes (not JSON, not an object); a node whose value is not `true` is no failure pytest recorded."""
    try:
        with open(os.path.join(crate, *LASTFAILED), encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError, RecursionError):  # RecursionError: nested deeper than json reads
        return []
    if not isinstance(record, dict):
        return []
    return sorted((node for node, failed in record.items() if failed is True), key=lambda node: _shown_at(node, text))


def _shown_at(node, text):
    """where the output first shows node: (False, its offset), or (True,) when it does not"""
    at = re.search(r"(?<!\S)" + re.escape(node) + r"(?!\S)", text)
    return (False, at.start()) if at else (True,)


NO_RECORD = "pytest recorded no failing test"  # the tests' place in a note or an entry when failed_tests found none


def _named(tests):
    return ", ".join(tests) if tests else NO_RECORD


MUTATING = "Running mutation testing"  # mutmut 3.8.1 prints it once its clean run (and forced-fail check) passed


def _rerun_clean(runner, argv, crate, timeout, ends, budget, t0, start, shard, run, step):
    """`mutmut run` (argv) as _run_stopped reads it, its clean run given one retry (#155): a run whose tests fail
    before any mutant (_clean_failed) runs once more, the same command, while the budget left (budget: seconds or None,
    counted from t0) holds another run of what the failed one took (from start: when it began; None with no budget).
    A retry seen to pass its clean run (a result _run_stopped reads; one the budget cut only after MUTATING) goes on as
    normal. A retry that fails, is cut by the budget before that, ends another way or cannot start, and one the budget
    cannot hold, is the baseline fail, its entry naming the shard and the failing tests. The note (run["retry"]) gets
    one clause per failed clean run, but for one whose retry failed it too: `; <step> clean run failed (<tests>), <how
    its retry ended, or why there was none>`; step names the run (the listing's, the mutants run's).
    Returns (rc, text, stop)."""
    rc, text = _mutmut_run(runner, argv, crate, timeout)
    if not _clean_failed(rc, text):
        return rc, text, _run_stopped(rc, text, ends)
    left = took = None
    if budget is not None:
        end = time.monotonic()
        took, left = end - start, budget - (end - t0)
    first = failed_tests(crate, text)
    said = f"; {step} clean run failed ({_named(first)}), "
    if left is not None and left < took:
        # whole seconds that keep the comparison: the budget left down (never below 0), the failed run's seconds up
        run["retry"] = run.get("retry", "") + said + (f"no retry: the budget left ({max(0, math.floor(left))} s) does "
                                                      f"not hold another run of it ({math.ceil(took)} s)")
        return rc, text, _run_stopped(rc, text, ends, shard, first)
    again, atext = _mutmut_run(runner, argv, crate, None if left is None else max(1.0, left))
    if _clean_failed(again, atext):
        tests = first + [t for t in failed_tests(crate, atext) if t not in first]
        return again, atext, _run_stopped(again, atext, ends, shard, tests)
    if _run_stopped(again, atext, ends) is not None or (again == "timeout" and MUTATING not in atext):
        # not seen to pass its clean run: the budget cut it first, or it ended another way; the first run's fail stands
        how = ("was cut by the budget" if again == "timeout" else
               f"could not start: {_first_line(atext)}" if again is None else f"ended with exit {again}")
        run["retry"] = run.get("retry", "") + said + f"its retry {how}"
        return rc, text, _run_stopped(rc, text, ends, shard, first)
    diag_output("mutmut", "clean run failed once, retry passed", text)
    run["retry"] = run.get("retry", "") + said + "its retry passed"
    return again, atext, _run_stopped(again, atext, ends)


def _or_gone(ask, gone, run, rc, text, stop):
    """stop, of a shard's own `mutmut run` that ended with rc and text, or gone when mutmut is not installed: that is asked
    when no listing showed that mutmut starts (run, _answered) and this end does not either."""
    if run.get("unproved") and ask.missing(sure=not (_listed(rc, text) or MUTATING in text)):
        run.clear()  # as when it was asked first
        return gone
    return stop


def _run_stopped(rc, text, normal_ends, shard=None, tests=None):
    """(check, entries) when a `mutmut run` ended with nothing to read, else None. normal_ends: the messages an exit 1
    may carry and still be a result (the LIST_ONLY step ends on mutmut's no-match error). tests (a list: the R3 check's
    own runs, #155): the baseline fail's entry names them, and the shard (`K/N`) when there is one, after the problem's
    usual words; a shard's hint adds how to re-run it."""
    if _clean_failed(rc, text):
        diag_output("mutmut", "fail", text)
        problem = "baseline tests fail at head: mutants not run"
        hint = "fix the failing tests first: mutation needs an unmutated tree that passes"
        if tests is not None:
            where = [f"shard {shard}"] if shard else []
            said = f"failing test{'s' if len(tests) > 1 else ''}: {', '.join(tests)}" if tests else NO_RECORD
            problem += f" ({'; '.join(where + [said])})"
        if shard:
            # the report job merges the saved result as it is; ekit's workflow fails such a shard's job (#155), so
            # "Re-run failed jobs" retests it there. A CI that lets the job pass needs all jobs re-run
            hint += (". This shard's result is saved and the report job merges it as saved: re-run this shard's job "
                     "(ekit's workflow fails it, so \"Re-run failed jobs\" re-runs it), or re-run all jobs, or push a "
                     "commit")
        return _check("fail", "baseline tests fail at head: mutants not run"), finalize([
            entry("R3", "", 0, "baseline", "agent-fixable", "fail", problem, hint,
                  "a mutation check that did not run")])
    if rc in ("timeout", 0) or (rc == 1 and any(end in text for end in normal_ends)):
        return None
    return _check("n/a", f"mutmut exit {rc} (env): {_first_line(text)}; check the test deps "
                         "(requirements, setup-command)"), []


def line_at(src, name, offset, removed):
    """1-based line of a mutant's change: `offset` lines below the def line of the function its name points at. None
    when the name maps to no function, the offset leaves the function, or the line there is not the removed text (the
    file and mutmut's copy disagree: the caller falls back to the text search). The offset is in python's lines
    (mutmut's copy), the line returned git's (#107 review N1)."""
    span = _py_span(src, name)
    if span is None or span[0] + offset > span[1]:
        return None
    line = span[0] + offset
    at = source_lines(src, PYTHON)[line - 1].strip()
    if removed and not (at and removed.startswith(at)):
        return None
    return lf_line(src, line, PYTHON)


def outside_diff(name, sources, changed):
    """True when the mutant cannot be on a changed line: its function is in the changed files (sources: path -> text)
    and no copy of it holds a changed line (changed: path -> [(line, text)]). Known from the name alone, so mutmut is
    not asked for the mutant's diff: it mutates whole files, and a large file a PR touches in one place has thousands
    of mutants outside the diff. A name this cannot read, or a function found in no changed file, is not settled
    here (False): the caller looks at the diff."""
    seen = False
    for path, src in sources.items():
        span = scope_span(src, name)
        if span is None:
            continue
        seen = True
        if any(span[0] <= n <= span[1] for n, _ in changed.get(path, [])):
            return False
    return seen


def _glob_escape(path):
    """a literal path as an fnmatch pattern (mutmut matches only_mutate with fnmatch)."""
    return re.sub(r"([*?\[])", lambda m: f"[{m.group(1)}]", path)


# what mutmut 3.8.1 copies into mutants/ on its own (configuration.py), besides source_paths and also_copy
MUTMUT_COPIES = {"tests", "test", "setup.cfg", "pyproject.toml", "uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock"}
LINK_MODE = "120000"  # git's mode of a symlink
FILE_MODES = ("100644", "100755")  # git's modes of a regular file


def _tracked(repo, tree):
    """{path relative to the tree: (mode, object)} of every tracked path in it"""
    entries = {}
    for rec in git(repo, "ls-tree", "-r", "-z", "--full-tree", tree).split("\0"):
        if rec:
            meta, path = rec.split("\t", 1)
            entries[path] = (meta[:6], meta.rpartition(" ")[2])  # "<mode> <type> <object>": modes are 6 digits
    return entries


def also_copy(repo, head, project_dir, sources):
    """the also_copy list for mutmut: the git-tracked top-level entries of the project dir at head, relative to it,
    sorted. Left out: the sources (mutmut copies also_copy with copytree over its mutated copy, on each `mutmut run`),
    mutants/ (it would copy into itself) and what mutmut copies anyway. From git, so nothing untracked (.venv, caches).
    A name that is not UTF-8 is left out too: the TOML file cannot hold it. So is an entry holding a link that does not
    reach a tracked file (see _link_ok): mutmut's copytree follows links, and stops on a dangling one or loops on one
    to an ancestor dir, before any test runs."""
    tree = head if project_dir == "." else f"{head}:{project_dir}"
    entries = _tracked(repo, tree)
    skip = set(sources) | MUTMUT_COPIES | {"mutants"}
    names = {p.partition("/")[0] for p in entries}
    names = {n for n in names if n not in skip and not fnmatch.fnmatchcase(n, "test*.py") and _utf8(n)}
    dirs = {p.rsplit("/", i)[0] for p in entries for i in range(1, p.count("/") + 1)}
    files = {p for p, (mode, _) in entries.items() if mode in FILE_MODES}
    for path, (mode, obj) in entries.items():
        top = path.partition("/")[0]
        if mode == LINK_MODE and top in names and not _link_ok(path, git(repo, "cat-file", "blob", obj), files, dirs):
            names.discard(top)
    return sorted(names)


def _link_ok(path, target, files, dirs):
    """the link at path (relative to the project dir) reaches a tracked regular file inside it, walking only through
    tracked dirs: no absolute target, no step above the project dir, no other link on the way (a dir link included,
    which is never in dirs). A `.` or empty step stays a step: what comes before it must be a dir, so `README.md/.`
    and a trailing slash fail (ENOTDIR on disk)."""
    if target.startswith("/"):
        return False
    parts = path.split("/")[:-1]
    steps = target.split("/")
    for i, step in enumerate(steps):
        if step in ("", "."):
            continue
        if step == "..":
            if not parts:
                return False
            parts.pop()
        else:
            parts.append(step)
            if i < len(steps) - 1 and "/".join(parts) not in dirs:
                return False
    return "/".join(parts) in files


def _utf8(name):
    try:
        name.encode()  # str.encode is UTF-8 by default, whatever the locale
        return True
    except UnicodeEncodeError:  # git's bytes came back as surrogates (surrogateescape)
        return False


# a TOML array of strings is JSON's, except that a \u escape must be one code point (no surrogate pairs: raw text
# instead) and DEL must be escaped
_TOML_ENCODER = json.JSONEncoder(ensure_ascii=False)
_TOML_DEL = "\\u007f"


def _toml_list(items):
    """a TOML array of strings."""
    return _TOML_ENCODER.encode(list(items)).replace("\x7f", _TOML_DEL)


def add_mutmut_table(text, sources, only, also_copy=()):
    """pyproject text with a [tool.mutmut] table (source_paths, only_mutate, also_copy when any) appended; None when the
    repo already configures mutmut (it is not overridden: only_mutate could not be set)."""
    text = text or ""
    if re.search(r"^\s*\[tool\.mutmut[\].]", text, re.M):
        return None
    block = "[tool.mutmut]\nsource_paths = %s\nonly_mutate = %s\n" % (
        _toml_list(sources), _toml_list(_glob_escape(p) for p in only))
    if also_copy:
        block += "also_copy = %s\n" % _toml_list(also_copy)
    return text + ("\n" if text.endswith("\n") else "\n\n" if text else "") + block


def shard_files(files, shard):
    """the changed production files of shard K/N (0-based, round robin over the sorted list); all when no shard."""
    if not shard:
        return list(files)
    k, n = (int(x) for x in shard.split("/"))
    return files[k::n]


def _kind(status, early):
    """what a mutmut status means for R3. Stopped early (no test covers any mutant): not checked is no tests."""
    if status == "not checked" and early:
        status = "no tests"
    if status in ("killed", "caught by type check"):
        return "caught"
    if status in ("survived", "no tests"):
        return "missed"
    if status == "not checked":
        return "untested"
    return "other"  # timeout, suspicious, skipped, segfault, interrupted: neither caught nor missed


def _write_config(wt, files, extra):
    """the [tool.mutmut] table in the worktree's pyproject.toml (the caller's checkout is never written); extra is a
    function of the source_paths that gives also_copy. False when the repo already configures mutmut."""
    path = os.path.join(wt, "pyproject.toml")
    text = None
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    sources = sorted({p.split("/", 1)[0] for p in files})
    new = add_mutmut_table(text, sources, files, extra(sources))
    if new is None:
        return False
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(new)
    return True


def _under(path, project_dir):
    """the repo-root path is inside the crate dir (project-dir; `.` is the whole repo)."""
    return project_dir == "." or path == project_dir or path.startswith(project_dir + "/")


def _crate_path(project_dir, path):
    """repo-root path -> path under the crate dir (what mutmut names files by)."""
    return path if project_dir == "." else path[len(project_dir) + 1:]


def changed_line_mutants(cands, ranks, sources, changed, project_dir):
    """(the candidates whose edit is on a changed line, or whose line mutmut's copies do not give, count of the rest):
    only a mutant on a changed line can become a finding, so only those take a cap slot. A mutant that cannot be
    located stays a candidate (the post-run check names it unlocated). ranks: MutantFiles."""
    kept, left_out = [], 0
    for n in cands:
        got = ranks.change(n)
        if got:
            f = _repo_path(project_dir, got[0])
            ln = line_at(sources.get(f), n, got[1], got[2])
            if ln is not None and ln not in {x for x, _ in changed.get(f, [])}:
                left_out += 1
                continue
        kept.append(n)
    return kept, left_out


def junit_seconds(path):
    """the session seconds in pytest's JUnit XML (`--junit-xml`): the summed `time` of its testsuite elements, or None
    (no file, not XML, no testsuite, a time that is not a duration). Read from the file, not the terminal summary, which
    the repo's own options (`-q` in addopts, colour) can drop or change."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    try:
        times = [_secs(float(t.get("time"))) for t in suites]
    except (TypeError, ValueError):
        return None
    if not times or None in times or not math.isfinite(sum(times)):  # `inf` and `1e400` are no duration
        return None
    return sum(times)


def _suite_seconds(runner, crate, budget):
    """(the whole suite's session seconds, None) at head in crate, or (None, why not)."""
    shown = f"`{' '.join(SUITE)}`"
    fd, xml = tempfile.mkstemp(prefix="mech-junit-", suffix=".xml")
    os.close(fd)
    os.remove(xml)  # pytest writes it; one left over from nothing is never read
    try:
        rc, _ = runner(SUITE + [f"--junit-xml={xml}"], crate, budget)
        if rc == "timeout":
            return None, f"{shown} did not finish within mutation-budget ({budget / 60:g} min)"
        if rc != 0:
            return None, f"{shown} ended with {rc}"
        got = junit_seconds(xml)
        return (got, None) if got is not None else (None, f"{shown} wrote no session time in its JUnit XML")
    finally:
        if os.path.exists(xml):
            os.remove(xml)


def _files_baseline(rv, shards):
    """The baseline step by files (Stryker, #46; mutmut when it measured nothing, #64): one shard per changed
    production file, at most `shards`, so no shard is empty. Git only: no toolchain runs here."""
    prod = sorted({ch.new for ch in red.prod_changes(rv) if ch.new and _under(ch.new, rv.project_dir)})
    if not prod:
        return _payload(False, 0, None, None, _check("pass", "0 mutants in the diff (no changed production file)", 0, 0), [])
    count = min(max(1, shards), len(prod))
    return _payload(True, count, None, None, _check("skipped", f"{len(prod)} changed production file(s) in {count} shard(s)"), [])


def _unmeasured(rv, shards, why):
    """the file rule's baseline (one shard per changed production file, at most shards), its note saying why."""
    p = _files_baseline(rv, shards)
    if p["run"]:
        p["check"]["note"] += f"; test time not measured ({why}): one shard per changed file"
    return p


def _touched_first(runner, rv, files, cmd, version):
    """runner for the baseline's listing of the mutants in a crate, and what comes after it (#258). Before the first command
    there it has mutmut generate the mutants of files (the changed production files under project-dir, repo-root paths),
    and leaves in the mutated copies those of the functions the diff touches alone. mutmut generates nothing again for a
    mutated file newer than its source, and lists every mutant from `.meta`, which stays. None of this when no file is
    large, for another mutmut (version: what the command's `--version` printed), or when the repo has a `mutants` of its
    own. When a copy is not all right `mutants` goes, and mutmut starts afresh. The first command gets what this leaves of
    its limit, at least a second."""
    paths = {f: _crate_path(rv.project_dir, f) for f in files}

    def run(argv, crate, limit):
        top = f"{crate}/mutants"
        if version.strip() == mutmut_results.VERSION and not os.path.lexists(top) and \
                any(mutant_copies.large(f"{crate}/{path}") for path in paths.values()):
            t0 = time.monotonic()
            rc, _ = runner(env_probe(cmd)[:-1] + [mutant_copies.GENERATE], crate, limit)
            changed = added_lines(*rv[:3])  # repo, merge base, head
            sources = {f: _read(f"{crate}/{path}") for f, path in paths.items()}
            if rc != 0 or not all(mutant_copies.shrink(f"{top}/{path}", lambda n: outside_diff(n, sources, changed))
                                  for path in paths.values()):
                shutil.rmtree(top, ignore_errors=True)
            limit = limit and max(1.0, limit - (time.monotonic() - t0))
        return runner(argv, crate, limit)
    return run


def _list_mutants(runner, argv, crate, budget):
    """(rc, text, a clause for the note, or "") of the baseline's listing (argv). One whose tests fail (_clean_failed) runs
    once more (#374), so that one flaky test does not leave every shard without its stats: when the budget left (seconds,
    or None) holds another run of what the failed one took, and the tests pytest recorded as failed pass alone (a red suite
    costs that short run, no second listing). Without a second listing that ends as one, the first one's end stands."""
    t0 = time.monotonic()
    rc, text = _mutmut_run(runner, argv, crate, budget)
    took = time.monotonic() - t0
    spare = _left(budget, t0) - took  # what the failed tests may take, so that a listing still fits after them
    failed = failed_tests(crate, text) if spare > 0 and _clean_failed(rc, text) else []
    if failed and _passes(runner, SUITE + failed, crate, min(spare, took + SUITE_FLOOR)):
        again, retried = _mutmut_run(runner, argv, crate, budget and _left(budget, t0))
        if again != "timeout" and not _run_stopped(again, retried, (EARLY, NO_MATCH)):
            diag_output("mutmut", "clean run failed once, retry passed", text)
            return again, retried, f"; the listing's clean run failed ({_named(failed)}), its retry passed"
    return rc, text, ""


def _passes(runner, cmd, crate, limit):
    """True when the tests cmd runs pass in crate; not when they cannot start (a test's name past the OS's limit)"""
    try:
        return runner(cmd, crate, limit)[0] == 0
    except red.CannotStart:
        return False


def _left(budget, t0):
    """the seconds left of budget, counted from t0; no end to them without one (None)"""
    return math.inf if budget is None else budget - (time.monotonic() - t0)


def _py_measure(rv, files, cmd, runner, wt, budget, stats_out=None):
    """(the suite's test seconds, mutants on changed lines, the note's clause on a listing that ran twice, or "") in the
    worktree wt at head, or why not (a str). files: the changed production files under project-dir (repo-root paths).
    stats_out (#130): where the listing's stats go, with their key, for the shards."""
    repo, mb, head, adapter, test_globs, project_dir = rv
    crate, bad = crate_check(rv, wt)
    if bad:
        return bad[0]["note"]
    base = shlex.split(cmd)
    paths = [_crate_path(project_dir, f) for f in files]
    # first the config: mutmut 3.8.1 reads it before any command, --version included
    if not _write_config(crate, paths, lambda sources: also_copy(repo, head, project_dir, sources)):
        return "the repo already configures mutmut ([tool.mutmut])"
    ask = mutmut_version.Version(cmd, runner, crate, PROBE_TIMEOUT)
    if ask.missing():
        return f"mutmut not runnable: `{cmd}`"
    version = ask.text
    runner = _touched_first(runner, rv, files, cmd, version)
    untouched = mutated_files.watch(wt, crate)
    rc, text, flaky = _list_mutants(runner, base + ["run", LIST_ONLY], crate, budget)
    if ask.missing(sure=not _listed(rc, text)):
        return f"mutmut not runnable: `{cmd}`"
    if rc == "timeout":
        return f"mutmut's listing did not finish within mutation-budget ({budget / 60:g} min)"
    if _run_stopped(rc, text, (EARLY, NO_MATCH)):  # the ends the check's step 1 reads as a listing
        return f"mutmut's listing ended with {rc}: {_first_line(text)}"
    if stats_out is not None:
        save_stats(crate, stats_key(rv, crate, version, runner, cmd), stats_out, paths, untouched)
    test_s = suite_seconds(crate)  # the listing ran the whole suite: its times are not measured again
    if test_s is None:  # mutmut kept none (it stops early when no test reaches a mutated function)
        test_s, why = _suite_seconds(runner, crate, budget)
        if why:
            return why
    rrc, rtext = results(runner, base, crate, paths, version)
    if rrc != 0:
        return f"mutmut results ended with {rrc}"
    changed = added_lines(repo, mb, head)
    sources = {f: _read(os.path.join(crate, _crate_path(project_dir, f))) for f in files}
    inside = [n for n, _ in parse_results(rtext) if not outside_diff(n, sources, changed)]
    kept, _ = changed_line_mutants(inside, MutantFiles(crate, paths), sources, changed, project_dir)
    return test_s, len(kept), flaky


# #130: mutmut 3.8.1 keeps its stats (which tests reach which function, each test's time) in mutants/mutmut-stats.json
# and loads them there before its run (stats.py load_stats; __main__.py collect_or_load_stats): with the file there it
# runs no stats run, only the tests the file does not know. The baseline step keeps its listing's file for the shards,
# with a key of what it is valid for; a shard uses it only when the key is its own.
STATS_FILE = "mutmut-stats.json"
STATS_KEY = "ekit-r3-stats-key.json"
STATS_FORMAT = 1
STATS_STALE = (("head", "for another head"), ("project_dir", "for another project dir"),
               ("mutmut", "for another mutmut version"), ("config", "for another mutmut config"),
               ("python", "for another python environment"), ("environ", "for other test environment variables"))
# what the python mutmut runs the tests in (in its own process: pytest.main) says about itself: its version and every
# installed distribution, the test plugins included. The folder it runs in is dropped from its path first: an
# egg-info the suite left there is the repo's, not the environment's
PROBE_SCRIPT = ("import sys\nif sys.path and sys.path[0] in ('', '.'):\n    sys.path.pop(0)\n"
                "from importlib import metadata\nprint(sys.version)\n"
                "print('\\n'.join(sorted(f\"{d.metadata.get('Name')}=={d.version}\" for d in metadata.distributions())))")
# the environment variables that change which tests run, or how, in that python
ENV_VARS = ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTHONHASHSEED", "PYTHONPATH")


def env_probe(cmd):
    """the probe's argv: the interpreter of the mutmut command when it is a script whose `#!` line names a python
    (pip's entry-point scripts are), read as the kernel reads it (the first word, then the rest as at most one
    argument; `env` with a bare python name too), else python3 on PATH: a command that does not split, is not found,
    cannot be read, or whose `#!` names no python (a /bin/sh wrapper, `python -m mutmut`, uvx, pipx). Never raises."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        words = []
    exe = shutil.which(words[0]) if words else None
    line = ""
    if exe:
        try:
            with open(exe, "rb") as f:
                line = f.readline(512).decode("utf-8")
        except (OSError, UnicodeDecodeError):
            line = ""
    parts = line[2:].strip().split(None, 1) if line.startswith("#!") else []
    return (parts if _python_shebang(parts) else ["python3"]) + ["-c", PROBE_SCRIPT]


def _python_shebang(parts):
    """the `#!` words name a python: the interpreter itself, or `env` given one bare python name."""
    if not parts:
        return False
    name = os.path.basename(parts[0])
    if name == "env":
        return len(parts) == 2 and os.path.basename(parts[1]).startswith("python") and len(parts[1].split()) == 1
    return name.startswith("python")


def stats_key(rv, crate, version, runner, cmd):
    """what mutmut's stats in crate are valid for: the head commit, the project dir, mutmut's `--version` line, the
    pyproject.toml the run reads (the [tool.mutmut] table R3 wrote, the repo's pytest options), mutmut's python
    (env_probe's output, hashed; None when the probe fails, which no key matches) and ENV_VARS. Called once the table is
    written, so the file is there."""
    with open(os.path.join(crate, "pyproject.toml"), "rb") as f:
        config = hashlib.sha256(f.read()).hexdigest()
    rc, env = runner(env_probe(cmd), crate, PROBE_TIMEOUT)
    python = hashlib.sha256(env.encode("utf-8", "surrogateescape")).hexdigest() if rc == 0 else None
    return {"format": STATS_FORMAT, "head": rv.head, "project_dir": rv.project_dir, "mutmut": _first_line(version),
            "merge_base": rv.mb,  # for the mutated files alone (#258): the diff says which functions keep their mutants
            "config": config, "python": python, "environ": {v: os.environ.get(v) for v in ENV_VARS}}


def clear_stats(out):
    """an earlier run's stats in out are never handed on: the baseline removes them before it lists."""
    for name in (STATS_FILE, STATS_KEY):
        try:
            os.remove(os.path.join(out, name))
        except FileNotFoundError:
            pass


def save_stats(crate, key, out, paths, untouched):
    """the stats mutmut kept in crate, with their key, into out; nothing when it kept none (a listing that stopped
    early) or when the suite's python could not be probed. The key's file also holds mutmut's mutated files of paths
    (#246): what the key says of the stats holds for them. untouched (mutated_files.watch): the listing changed nothing
    beside them; what a suite writes there, mutmut's next run copies or mutates (#341)."""
    src = os.path.join(crate, "mutants", STATS_FILE)
    if not os.path.isfile(src) or key["python"] is None:
        return
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(src, os.path.join(out, STATS_FILE))
    mutated = mutated_files.pack(crate, paths)
    key["untouched"] = untouched()
    if not mutated:
        del key["merge_base"], key["untouched"]
    with open(os.path.join(out, STATS_KEY), "w", encoding="utf-8") as f:
        json.dump(dict(key, mutated=mutated) if mutated else key, f)


def load_stats(src, crate, key, paths=()):
    """None when the stats in src are for this run (key) and now sit where mutmut loads them in crate, with the mutated
    files of paths that came with the key (#246) when they are for this merge base too; else why not: missing, unreadable,
    or for another head, project dir, mutmut version or config. Nothing is written then."""
    try:
        with open(os.path.join(src, STATS_KEY), encoding="utf-8") as f:
            theirs = json.load(f)
        with open(os.path.join(src, STATS_FILE), "rb") as f:
            data = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except (OSError, ValueError):
        return "unreadable"
    try:  # as mutmut reads it: UTF-8 text (no BOM, which its json.load refuses), and every number one it can use
        doc = json.loads(data.decode("utf-8"), parse_constant=_no_constant, parse_float=_finite)
    except ValueError:
        return "unreadable"
    if not isinstance(theirs, dict) or theirs.get("format") != STATS_FORMAT or not mutmut_loads(doc):
        return "unreadable"
    for field, why in STATS_STALE:
        if key[field] is None or theirs.get(field) != key[field]:
            return why
    os.makedirs(os.path.join(crate, "mutants"), exist_ok=True)
    with open(os.path.join(crate, "mutants", STATS_FILE), "wb") as f:
        f.write(data)
    if theirs.get("merge_base") != key["merge_base"]:
        return None
    mutated_files.unpack(crate, paths, theirs.get("mutated"))
    return None


def _answered(runner, run, src, crate, paths, version):
    """runner; one that answers the listing (LIST_ONLY) itself, as mutmut ends it, when load_stats put the stats of src in
    crate (run's note says so) with the mutated files of all paths, and the listing they are from left all else as it was
    (save_stats). run then says that nothing has shown yet that mutmut starts."""
    if run["note"] != stats_note(None) or not json.loads(Path(src, STATS_KEY).read_bytes()).get("untouched") or \
            not mutmut_results.printed(crate, paths, version):
        return runner
    run["unproved"] = True

    def answer(argv, cwd, limit):
        return (1, NO_MATCH) if argv[-1] == LIST_ONLY else runner(argv, cwd, limit)
    answer.real = getattr(runner, "real", None)
    return answer


def _no_constant(name):
    raise ValueError(f"{name} in mutmut's stats")


def _finite(text):
    x = float(text)
    if not math.isfinite(x):  # 1e400 reads as Infinity
        raise ValueError(f"{text} in mutmut's stats")
    return x


def _table(x, of):
    return isinstance(x, dict) and all(isinstance(k, str) and of(v) for k, v in x.items())


def _strs(x):
    return isinstance(x, list) and all(isinstance(v, str) for v in x)


def _seconds(x):
    """a duration mutmut can compute with: a JSON integer is a python int, which may be too large for a float."""
    try:
        return _secs(x) is not None
    except OverflowError:
        return False


# the keys mutmut 3.8.1's stats.load_stats pops, each with the shape it then uses: the first three it requires; any
# key it does not pop fails its `assert not data`
STATS_SHAPE = {"tests_by_mangled_function_name": lambda x: _table(x, _strs),
               "duration_by_test": lambda x: _table(x, _seconds),
               "stats_time": lambda x: x is None or _seconds(x),
               "function_hashes": lambda x: _table(x, lambda v: isinstance(v, str)),
               "function_dependencies": lambda x: _table(x, _strs),
               "config_fingerprint": lambda x: _table(x, lambda v: isinstance(v, str)),
               "watched_file_hashes": lambda x: _table(x, lambda v: isinstance(v, str)),
               "git_commit": lambda x: x is None or isinstance(x, str)}
STATS_REQUIRED = ("tests_by_mangled_function_name", "duration_by_test", "stats_time")


# mutmut 3.8.1's defaults for its per-mutant CPU limit, ceil((the tests' seconds + constant) * multiplier * 2): R3's
# [tool.mutmut] table sets neither, and a repo that configures mutmut gets no R3
MUTMUT_TIMEOUT_CONSTANT, MUTMUT_TIMEOUT_MULTIPLIER = 1.0, 15.0


def mutmut_loads(doc):
    """True when mutmut 3.8.1's load_stats takes doc as it is: a table with its required keys, no key it does not
    know, each of the shape it uses, and durations whose CPU limit it can compute (the sum of all of them, the most
    one function's tests can add up to, stays finite in its formula). A file it would crash on is never handed over."""
    return isinstance(doc, dict) and all(k in doc for k in STATS_REQUIRED) and \
        all(k in STATS_SHAPE and STATS_SHAPE[k](v) for k, v in doc.items()) and \
        math.isfinite((sum(float(v) for v in doc["duration_by_test"].values()) + MUTMUT_TIMEOUT_CONSTANT) * MUTMUT_TIMEOUT_MULTIPLIER * 2)


def stats_note(why):
    """the shard note's word on mutmut's stats (#130): handed over by the baseline, or its own run and why."""
    return "; stats from the baseline (no stats run here)" if why is None else \
        f"; own stats run: the baseline's stats are {why}"


class Mutmut:
    """R3 for python: mutmut 3.8.1 on the changed production files, in the crate dir of a worktree at head. mutmut has no
    line filter and writes mutants for whole files, so it runs in two steps: list the mutants (LIST_ONLY), then run only
    those of the functions that hold a changed line. The MISSED list is narrowed to the changed lines afterwards (the
    same `--in-diff` promise as cargo-mutants). A step whose clean run fails gets one retry (_rerun_clean, #155). Paths
    in the result are repo-root paths. Timing: wall time only (mutmut keeps no per-phase durations in its output); the
    per-mutant timeout is mutmut's own (timeout_multiplier), so --mutant-timeout is not applied."""
    default_cmd = "mutmut"

    def baseline(self, rv, cmd, budget_min, shards, runner=None, max_mutants=DEFAULT_MAX_MUTANTS, stats_out=None):
        """The baseline step (python, #64): step 1 lists the mutants on changed lines, and its stats run times each test
        of the suite at head (their sum is the measured test time; a listing that kept no times has the suite run once
        for its session time in pytest's JUnit XML); the shard count follows from their cost, as for rust, and no mutant
        on a changed line runs no shard. A baseline that measures nothing (no mutmut, a red suite, no time from either, a
        listing that does not end) keeps the file rule, and the note says why."""
        repo, mb, head, adapter, test_globs, project_dir = rv
        files = sorted({ch.new for ch in red.prod_changes(rv) if ch.new and _under(ch.new, project_dir)})
        if not files:
            return _files_baseline(rv, shards)  # no production file under project-dir: no mutant
        cmd = cmd or self.default_cmd
        runner = runner or default_runner()
        budget = None if budget_min is None else budget_min * 60
        t0 = time.monotonic()
        with red.worktree(repo, head) as wt:
            got = _py_measure(rv, files, cmd, runner, wt, budget, stats_out)
        if isinstance(got, str):
            return _unmeasured(rv, shards, got)
        test_s, mutants, flaky = got
        if not mutants:  # as rust: no mutant, no shard
            return _payload(False, 0, 0, None, _check("pass", "0 mutants on changed lines", 0, 0), [])
        tested = min(mutants, max_mutants)
        est_min = tested * test_s / 60
        count = shard_count(shards, tested, est_min, budget_min)
        chk = _check("skipped", f"baseline ok: {mutants} mutants on changed lines, {tested} under max-mutants "
                                f"{max_mutants}, in {count} shard(s) (estimated {est_min:.1f} min: the suite's test "
                                f"time per mutant)")
        chk["note"] += flaky
        chk["timing"] = {"wall_s": round(time.monotonic() - t0, 2), "baseline_test_s": round(test_s, 2)}
        return _payload(True, count, mutants, None, chk, [])

    def check(self, rv, cmd, budget_min, shard, mutant_timeout, runner, max_mutants=DEFAULT_MAX_MUTANTS, stats_in=None):
        """stats_in (#130): the baseline's stats dir; used when its key is this run's, else mutmut runs its own stats
        run, and either way every note after the handoff says which (stats_note). A shard (`shard` set) reports the
        seconds of its listing step (step 1, which holds mutmut's stats run when it has no stats handed over, and the
        retry of a clean run that failed, #155) as timing.listing_s, on every result after that step ran; about 0 when the
        baseline's files say what it would (#341). Step 2's own start (the clean run of the shard's mutants' tests,
        mutmut's forced-fail check) is not in it."""
        run = {}  # what step 1 said: the handoff's note, the listing's seconds; a clean run's retry (#155)
        check, ents = self._check(rv, cmd, budget_min, shard, runner, max_mutants, stats_in, run)
        if "note" in run:
            check = dict(check, note=check["note"] + run["note"])
        if "retry" in run:  # #155: a clean run that failed once stays visible, so does a retry the budget ruled out
            check = dict(check, note=check["note"] + run["retry"])
        if "listing_s" in run:
            check = dict(check, timing=dict(check.get("timing") or {}, listing_s=run["listing_s"]))
        return check, ents

    def _check(self, rv, cmd, budget_min, shard, runner, max_mutants, stats_in, run):
        repo, mb, head, adapter, test_globs, project_dir = rv
        cmd = cmd or self.default_cmd
        # every shard lists the mutants of all changed files and runs its own share of the capped, risk-ordered list
        files = sorted({ch.new for ch in red.prod_changes(rv)
                        if ch.new and _under(ch.new, project_dir)})
        changed = added_lines(repo, mb, head)
        budget = None if budget_min is None else budget_min * 60
        with red.worktree(repo, head) as wt:
            crate, bad = crate_check(rv, wt)
            if bad:
                return bad
            if not files:
                return _check("pass", "0 mutants in the diff (no changed production file under project-dir)", 0, 0), []
            if not _write_config(crate, [_crate_path(project_dir, f) for f in files],
                                 lambda sources: also_copy(repo, head, project_dir, sources)):
                return _check("n/a", f"the repo already configures mutmut ([tool.mutmut]) in {project_dir} (env): "
                                     "R3 cannot set only_mutate; not overridden"), []
            ask = mutmut_version.Version(cmd, runner, crate, PROBE_TIMEOUT)
            gone = _check("n/a", f"mutmut not installed (env): `{cmd}` not runnable; install mutmut 3.8.1 "
                                 "(python toolchain step) or set setup-command"), []
            if ask.missing():
                return gone
            version = ask.text
            t0 = time.monotonic()
            base = shlex.split(cmd)
            paths = [_crate_path(project_dir, f) for f in files]
            if stats_in is not None:
                run["note"] = stats_note(load_stats(stats_in, crate, stats_key(rv, crate, version, runner, cmd), paths))
                runner = _answered(runner, run, stats_in, crate, paths, version)  # step 1 may be done (#341)
            sources = {f: _read(os.path.join(crate, _crate_path(project_dir, f))) for f in files}
            # step 1: mutmut writes its mutants and records which tests reach which function; LIST_ONLY names no mutant,
            # so none runs. mutmut mutates whole files: the names tell which mutants sit in a function the diff touches
            rc, text, stop = _rerun_clean(runner, base + ["run", LIST_ONLY], crate, budget, (EARLY, NO_MATCH), budget,
                                          t0, t0, shard, run, "the listing's")
            if shard:  # a shard's fixed cost: its listing, with the stats run in it when none was handed over (#130)
                run["listing_s"] = round(time.monotonic() - t0, 2)
            if ask.missing(sure=not _listed(rc, text)):
                run.clear()  # as when it was asked first
                return gone
            if stop:
                return stop
            ranks = MutantFiles(crate, paths)  # each mutant's edit: its risk
            keep = None  # the pick; set by step 1, or from what mutmut listed when the budget ended step 1

            def on_changed_lines(cands):
                return changed_line_mutants(cands, ranks, sources, changed, project_dir)
            if rc != "timeout":
                rrc, rtext = results(runner, base, crate, paths, version)
                if rrc != 0:
                    return _check("n/a", f"mutmut results failed (env): {_first_line(rtext)}"), []
                names = [name for name, _ in parse_results(rtext)]
                if not names:
                    return _check("pass", "0 mutants in the diff", 0, 0), []
                inside = [n for n in names if not outside_diff(n, sources, changed)]
                touched = sorted({function_glob(n) for n in inside})
                if not touched:
                    return _check("pass", f"0 mutants in the diff ({len(names)} in functions the diff does not touch: "
                                          "not run)", 0, 0), []
                eligible, off = on_changed_lines(inside)
                if not eligible:
                    return _check("pass", f"0 mutants on changed lines ({off} on unchanged lines of touched functions: "
                                          "not run)", 0, 0), []
                # the cap (#26): the riskiest max_mutants of those on changed lines, dealt round-robin over the shards
                ordered = py_order(eligible, ranks)
                own, extra = cap_share(ordered, max_mutants, shard)
                counted = cap_counted(ordered, own, extra, max_mutants)
                keep = set(own)
                if not own:
                    check = apply_cap(_check("pass", "0 mutants in this shard" + off_note(off), 0, 0), own, extra,
                                      max_mutants)
                    return empty_share(check, counted), []
                # step 2: only the mutants of the touched functions run (this shard's share, when that is not all)
                filters = touched if len(own) == len(inside) else [_glob_escape(n) for n in own]
                now = None if budget is None else time.monotonic()
                left = None if budget is None else max(1.0, budget - (now - t0))
                rc, text, stop = _rerun_clean(runner, base + ["run"] + filters, crate, left, (EARLY,), budget, t0, now,
                                              shard, run, "the mutants run's")
                stop = _or_gone(ask, gone, run, rc, text, stop)
                if stop:
                    return stop
            wall = time.monotonic() - t0
            early = EARLY in text
            rrc, rtext = results(runner, base, crate, paths, version)
            if rrc != 0:
                return _check("n/a", f"mutmut results failed (env): {_first_line(rtext)}"), []
            listed = parse_results(rtext)
            inside = [(name, status) for name, status in listed if not outside_diff(name, sources, changed)]
            dealt_from_cut = keep is None and shard_index(shard)[1] > 1
            if keep is None:  # the budget ended step 1: deal what mutmut listed, so no two shards report one mutant
                eligible, off = on_changed_lines([n for n, _ in inside])
                ordered = py_order(eligible, ranks)
                own, extra = cap_share(ordered, max_mutants, shard)
                counted = cap_counted(ordered, own, extra, max_mutants)
                keep = set(own)
            rows = [(name, _kind(status, early), status) for name, status in inside if name in keep]
            unrun = len(listed) - len(inside)
            tested = sum(1 for _, k, _ in rows if k != "untested")
            # a shard dealt from a listing the budget cut may hold a list the others do not: its total is unknown
            total = None if rc == "timeout" and (not rows or dealt_from_cut) else len(rows) + extra
            caught = sum(1 for _, k, _ in rows if k == "caught")
            found, outside, unlocated = [], 0, 0
            copies = MutantFiles(crate, paths)
            for name, k, status in rows:
                if k != "missed":
                    continue
                line, known = None, copies.change(name)
                if known:  # mutmut's own copy of the function: the changed line is an offset from its def line
                    file, removed, after = _repo_path(project_dir, known[0]), known[2], known[3]
                    line = line_at(sources.get(file), name, known[1], removed)
                if line is None:  # not readable that way: ask mutmut for the diff and find its text in the function
                    rc_s, show = runner(base + ["show", name], crate, PROBE_TIMEOUT)
                    parsed = parse_show(show) if rc_s == 0 else None
                    if parsed is None:
                        unlocated += 1  # no diff to read: not a fail, not outside either; named by the confirm below
                        continue
                    removed, after = parsed
                    shown = show_file(show)
                    if shown:
                        file = _repo_path(project_dir, shown)
                        line = locate(_read(os.path.join(crate, shown)), name, removed)
                if line is None:
                    unlocated += 1  # the name maps to no line in the file: a confirm, never a silent fail
                    continue
                if line not in {n for n, _ in changed.get(file, [])}:
                    outside += 1
                    continue
                found.append((name, file, line, f"{removed} -> {after}", status))
            suite = suite_state()
            if found and rc == "timeout":  # the budget ended mutmut's run: no whole-suite retry is reached
                suite["unreached"], found = found, []
            elif found:
                runner = mutmut_apply.writing(runner, base, crate, paths, version)
                found, suite = retry_survivors(runner, base, crate, project_dir, found,
                                               lambda: None if budget is None else budget - (time.monotonic() - t0),
                                               targeted_tests(rv, wt, files), py_order([f[0] for f in found], ranks),
                                               suite_seconds(crate))
                wall = time.monotonic() - t0
            unconfirmed = suite["unreached"]  # #79: named one by one, out of the tested count as before (#26)
            tested -= len(unconfirmed)
            waiting = why_note(suite)
            ents = finalize([
                entry("R3", file, line, missed_key(file, desc), "agent-fixable", "fail", f"MISSED mutant {file}:{line}: {desc}",
                      (f"add an assert that fails for this mutant: {desc}." if status == "survived" else
                       "no test fails with this change, the whole suite included: add a test that calls it and asserts "
                       "the result." if name in suite["passed"] else
                       "no test reaches this line: add a test that calls it and asserts the result.") + HOW,
                      f"MISSED mutant `{desc}` in `{file}`")
                for name, file, line, desc, status in found]
                + [unconfirmed_entry(file, line, desc, *suite["why"].get(name, (None, None, False))[1:])
                   for name, file, line, desc, _ in unconfirmed])
            if unlocated:
                ents += finalize([entry("R3", "", 0, "unlocated", "agent-fixable", "confirm",
                                        f"R3 unlocated: {unlocated} missed mutant(s) could not be mapped to a line: not blocking",
                                        "read checks.R3.note: the mutant's function is not in the file under the name mutmut uses; "
                                        "check its location by hand",
                                        "counting an unlocated mutant as outside the diff, or as a fail without a look")])
            shown = f"{tested}/{total if total is not None else '?'}"
            timing = {"wall_s": round(wall, 2)}
            fails = [e for e in ents if e["severity"] == "fail"]
            if rc == "timeout":
                if fails:
                    check = _check("fail", f"{shown} tested: budget hit, {len(fails)} missed", tested, total)
                else:
                    check = _check("partial", f"{shown} tested: budget hit, no MISSED so far", tested, total)
                check["note"] += off_note(off) + waiting + cap_note(extra, max_mutants)
            else:
                note = (f"{shown} tested: {len(fails)} missed in the diff, {outside} missed outside the diff, "
                        f"{unlocated} unlocated, {caught} caught")
                if suite["targeted"]:
                    note += f"; {suite['targeted']} more caught by the targeted tests"
                if suite["caught"]:
                    note += f"; {suite['caught']} more caught only by the whole suite"
                if suite["hung"]:
                    note += f"; {suite['hung']} hung the whole suite"
                note += off_note(off)
                if unrun:
                    note += f"; {unrun} in functions the diff does not touch: not run"
                note += waiting + cap_note(extra, max_mutants)
                # a mutant of a touched function that mutmut left unrun, or one past the cap, is not a pass: partial
                status = "fail" if fails else "partial" if tested < total else "pass"
                check = _check(status, note, tested, total)
            check["timing"] = timing
            held = {n for n, *_ in unconfirmed}
            ran = [n for n, k, _ in rows if k != "untested" and n not in held]
            check = with_risk(check, counted, ran, lambda n: py_class(n, ranks))  # no total: no counts
            return check, ents


def _read(path):
    """the file's text as it is: no newline translation, so a lone CR stays one and git's lines are countable (#107)."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read()
    except OSError:
        return ""


STRYKER_TIMEOUT = 120  # seconds: Stryker's per-mutant timeoutMS when --mutant-timeout is auto (as it was before auto)
STRYKER_REPORT = os.path.join("reports", "mutation", "mutation.json")  # Stryker's default JSON reporter file
STRYKER_INSTRUMENTED = re.compile(r"Instrumented \d+ source file\(s\) with (\d+) mutant")
STRYKER_BASELINE = "There were failed tests in the initial test run"
STRYKER_CONFIG_NAMES = tuple(f"{p}stryker{s}.{e}" for p in ("", ".") for s in (".conf", ".config")
                             for e in ("json", "js", "mjs", "cjs"))  # Stryker's own discovery order
# vitest without a repo config: Stryker's command runner runs the suite per mutant (no per-test coverage). The vitest
# plugin of @stryker-mutator 10.0.0 completes no test for a test nested in describe on vitest 5 (verified), so it is not used.
# npx loads npm to find the same vitest again, so it starts once (#346): for Stryker's first run, the one with no mutant.
# What it sets there (node_modules/.bin on PATH, npm_*, INIT_CWD: the tests can read it) is kept beside the sandbox folder
# all runs share, and vitest starts with it, in that run too: a wrong one shows as a red suite, never as caught mutants.
# Nothing kept, or Windows: npx each time. The text goes through sh and cmd.exe: no double quote, $, % or ` in it.
# A mutant's run ends at its first failing test (--bail=1): that has caught it. Stryker's first run is whole, so a red
# suite is told as it is. Only vitest 4 and later get it: 0.30 refuses the option, which would read as caught, and 3.2
# with pool threads then takes 10 seconds to close, which can use up the mutation budget.
VITEST_RUN = "".join((
    "const { spawnSync } = require('child_process'), fs = require('fs'), { env, platform } = process;",
    " const kept = '../ekit-npx-env.json', stdio = 'inherit';",
    " if (platform !== 'win32' && !env.__STRYKER_ACTIVE_MUTANT__) try {",
    " const ask = 'node -p ' + JSON.stringify('JSON.stringify(process.env)');",
    " const npx = JSON.parse(spawnSync('npx', ['--no-install', '-c', ask], { encoding: 'utf8' }).stdout);",
    " delete npx.npm_config_call; npx.npm_lifecycle_script = 'vitest';",  # as `npx vitest run` has them
    " fs.writeFileSync(kept, JSON.stringify(npx), { mode: 0o600 }) } catch {}",
    " const bail = [];",
    " if (env.__STRYKER_ACTIVE_MUTANT__) try {",
    " const { name, version } = require('vitest/package.json');",
    " if (name === 'vitest' && parseInt(version) > 3) bail.push('--bail=1') } catch {}",
    " let run = { error: 1 };",
    " if (fs.existsSync(kept))",
    " run = spawnSync('vitest', ['run', ...bail], { stdio, env: { ...env, ...JSON.parse(fs.readFileSync(kept)) } });",
    " if (run.error) run = spawnSync(['npx --no-install vitest run', ...bail].join(' '), { stdio, shell: true });",
    " process.exit(run.status ?? 1)"))
CJS = "--input-type=commonjs"  # NODE_OPTIONS can make node take -e for an ES module, which has no require
VITEST_STRYKER_CONFIG = {"testRunner": "command", "commandRunner": {"command": f'node {CJS} -e "{VITEST_RUN}"'},
                         "coverageAnalysis": "off", "checkers": [], "reporters": ["json"],
                         "thresholds": {"break": None}}


def _write_stryker_config(crate, config):
    """the temp config in the worktree's crate dir (the caller's checkout is never written; the repo has no config)."""
    with open(os.path.join(crate, "stryker.conf.json"), "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)


def stryker_kind(status):
    """what a Stryker status means for R3. NoCoverage (no test reaches the mutant) is missed, as mutmut's no tests is."""
    if status == "Killed":
        return "caught"
    if status in ("Survived", "NoCoverage"):
        return "missed"
    return "other"  # Timeout, CompileError, RuntimeError, Ignored, Pending: neither caught nor missed


def stryker_total(log):
    """mutant count from Stryker's log line `Instrumented N source file(s) with M mutant(s)`, or None."""
    m = STRYKER_INSTRUMENTED.search(log or "")
    return int(m.group(1)) if m else None


def stryker_rows(doc):
    """[(crate-relative file, mutant dict, file source)] for every mutant of a Stryker JSON report. ValueError when the
    report's shape is not Stryker's (a file or a mutant that is not an object): a partial read would hide mutants."""
    files = (doc or {}).get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("files is not an object")
    out = []
    for f, res in files.items():
        if not isinstance(res, dict) or not isinstance(res.get("mutants") or [], list):
            raise ValueError(f"{f} has no mutant list")
        for m in res.get("mutants") or []:
            if not isinstance(m, dict):
                raise ValueError(f"a mutant in {f} is not an object")
            out.append((f, m, res.get("source") or ""))
    return out


def _span_text(src, loc):
    """source text of a Stryker location (1-based lines and columns, end exclusive)."""
    lines = (src or "").split("\n")
    try:
        s, e = loc["start"], loc["end"]
        if s["line"] == e["line"]:
            return lines[s["line"] - 1][s["column"] - 1:e["column"] - 1]
        mid = lines[s["line"]:e["line"] - 1]
        return "\n".join([lines[s["line"] - 1][s["column"] - 1:]] + mid + [lines[e["line"] - 1][:e["column"] - 1]])
    except (KeyError, IndexError, TypeError):
        return ""


def stryker_desc(m, src):
    """`Mutator `original` -> `replacement``: stable across line moves (no line or column in it)."""
    orig = " ".join(_span_text(src, m.get("location") or {}).split())
    if len(orig) > 60:
        orig = orig[:57] + "..."
    return f"{m.get('mutatorName', '')} `{orig}` -> `{m.get('replacement', '')}`"


def stryker_config(crate):
    """name of the repo's own Stryker config in the crate dir (Stryker reads it), or None."""
    for name in STRYKER_CONFIG_NAMES:
        if os.path.isfile(os.path.join(crate, name)):
            return name
    return None


STRYKER_IGNORING = ("ignorers", "ignoreStatic")  # options that make a run ignore mutants only the run can name


def stryker_exclusions(crate, config):
    """(the mutator.excludedMutations of the repo's Stryker config, None): what the default listing leaves out so it
    counts the mutants the run makes (#63). The config is read as data, never run: [] with no config or none excluded;
    (None, why not) for a config that is code (js, mjs, cjs), one that is not the JSON Stryker reads (JSON.parse, an
    object, the names a list of strings), and one that sets ignorers or ignoreStatic (the run then ignores mutants
    no listing can name)."""
    if config is None:
        return [], None
    if not config.endswith(".json"):
        return None, f"the repo's Stryker config {config} is code: what it excludes cannot be read without running it"
    try:
        doc = json.loads(_read(os.path.join(crate, config)))
    except (ValueError, RecursionError):  # nesting deeper than Python reads: V8 may read it, so the run goes on
        doc = None
    if not isinstance(doc, dict):
        return None, f"the repo's Stryker config {config} is not a JSON object: what it excludes cannot be read"
    mutator = doc.get("mutator", {})
    excluded = mutator.get("excludedMutations", []) if isinstance(mutator, dict) else None
    if not isinstance(excluded, list) or not all(isinstance(name, str) for name in excluded):
        return None, (f"mutator.excludedMutations in the repo's Stryker config {config} is not a list of mutator "
                      "names: what it excludes cannot be read")
    for key in STRYKER_IGNORING:
        if doc.get(key):
            return None, (f"the repo's Stryker config {config} sets {key}: the run ignores mutants the listing "
                          "cannot name")
    return excluded, None


def line_ranges(lines):
    """sorted line numbers as `a-b` runs of consecutive lines (the form Stryker's --mutate takes)."""
    runs = []
    for n in sorted(set(lines)):
        if runs and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return [f"{a}-{b}" for a, b in runs]


# the mutants Stryker makes, listed before its run (#63): Stryker's own instrumenter, loaded from the Stryker install
# the command names, parses each file at Stryker's default parser options and prints [file, mutator, replacement,
# first line, last line] per mutant, twice. `ekit-stryker-listing`: at Stryker's defaults but for the repo config's
# excludedMutations (read from ekit-stryker-options.json in node's own dir), the mutants neither they nor a comment
# turn off: what the run makes. `ekit-stryker-upper`: every mutator counted as excluded, so none
# is dropped for another: Stryker 10.0.0 keeps a call statement's CallExpression mutant only while no other mutant
# there is left, so a repo's excludedMutations (or an ignorer) makes the real run hold it. That list is an upper bound
# of any run's mutants. argv: the stryker binary, files.
STRYKER_LIST = r"""
import { createRequire } from "node:module";
import { readFileSync, realpathSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [bin, ...files] = process.argv.slice(1);
const req = createRequire(realpathSync(bin));
const { Instrumenter } = await import(pathToFileURL(req.resolve("@stryker-mutator/instrumenter")).href);
const no = () => {};
const log = { isTraceEnabled: () => false, isDebugEnabled: () => false, isInfoEnabled: () => false,
  isWarnEnabled: () => false, isErrorEnabled: () => false, isFatalEnabled: () => false,
  trace: no, debug: no, info: no, warn: no, error: no, fatal: no };
const list = async (excludedMutations) => (await new Instrumenter(log).instrument(
  files.map((name) => ({ name, content: readFileSync(name, "utf8"), mutate: true })),
  { plugins: null, excludedMutations, ignorers: [], noHeader: false })).mutants;
const rows = (ms) => JSON.stringify(ms.map((m) => [m.fileName, m.mutatorName, m.replacement,
  m.location.start.line + 1, m.location.end.line + 1]));
const { excludedMutations } = JSON.parse(readFileSync("ekit-stryker-options.json", "utf8"));
const plain = (await list(excludedMutations)).filter((m) => m.status !== "Ignored");
const every = await list({ includes: () => true });
process.stdout.write("\nekit-stryker-listing " + rows(plain) + "\nekit-stryker-upper " + rows(every) + "\n");
"""
STRYKER_OPTIONS = "ekit-stryker-options.json"
# the lists' own lines; other output is log
LISTED_LINE = re.compile(r"^(ekit-stryker-listing|ekit-stryker-upper) (.*)$", re.M)


def _listing_row(row, full):
    """(crate path, mutator, replacement, first line, last line) of one listed row, or None when it is not that:
    a file that is not a name asked for, a line that is not a whole number from 1 (JSON's Infinity included), a
    range that ends before it starts."""
    if not (isinstance(row, list) and len(row) == 5):
        return None
    f, mutator, replacement, first, last = row
    if (not isinstance(f, str) or f not in full or not isinstance(mutator, str) or not isinstance(replacement, str)
            or not all(isinstance(n, int) and not isinstance(n, bool) for n in (first, last)) or not 1 <= first <= last):
        return None
    return full[f], mutator, replacement, first, last


def _listing_rows(text, name, full):
    """(rows, None) of the list marked `name` in the listing's output, or (None, why not: the list that is missing
    by its name, with the first line that is not a list's own; a line that is there but is not a JSON list, quoted)."""
    found = [body for marked, body in LISTED_LINE.findall(text) if marked == name]
    if not found:
        log = LISTED_LINE.sub("", text)
        return None, f"no {name} list in its output: {_first_line(log) or 'no other output'}"
    try:
        doc = json.loads(found[-1])
    except (ValueError, RecursionError):
        doc = None
    if not isinstance(doc, list):
        return None, f"the {name} line in its output is not a JSON list: {_first_line(name + ' ' + found[-1])}"
    rows = [_listing_row(row, full) for row in doc]
    if None in rows:
        bad = doc[rows.index(None)]
        return None, f"a row that is not [file, mutator, replacement, first line, last line]: {json.dumps(bad)[:120]}"
    return rows, None


def stryker_listing(runner, cmd, crate, paths, excluded=()):
    """((the mutants a run makes in paths with the mutators in `excluded` off, the upper bound of any run's), None),
    each [(crate path, mutator, replacement, first line, last line)]; or (None, why not): node or the instrumenter
    missing, or output that is not those lists. node runs in a dir of its own (absolute paths in and out; `excluded`
    in a file there), so nothing it does lands in the crate dir Stryker then runs in."""
    exe = shlex.split(cmd)[0]
    exe = os.path.join(crate, exe) if os.sep in exe or "/" in exe else (shutil.which(exe) or exe)
    full = {os.path.join(crate, p): p for p in paths}
    tmp = tempfile.mkdtemp(prefix="mech-list-")
    try:
        with open(os.path.join(tmp, STRYKER_OPTIONS), "w", encoding="utf-8") as f:
            json.dump({"excludedMutations": list(excluded)}, f)
        rc, text = runner(["node", "--input-type=module", "-e", STRYKER_LIST, exe, *full], tmp, PROBE_TIMEOUT)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if rc != 0:
        return None, f"node exit {rc}: {_first_line(text) or 'no output'}"
    plain, why = _listing_rows(text, "ekit-stryker-listing", full)
    upper, why_upper = (None, None) if why else _listing_rows(text, "ekit-stryker-upper", full)
    if why or why_upper:
        return None, why or why_upper
    return (plain, upper), None


TS_RISK = {"ConditionalExpression": RISK_BRANCH, "EqualityOperator": RISK_BRANCH, "LogicalOperator": RISK_BRANCH,
           "ArrowFunction": RISK_RETURN, "ArithmeticOperator": RISK_ARITH, "AssignmentOperator": RISK_ARITH,
           "UpdateOperator": RISK_ARITH, "UnaryOperator": RISK_ARITH, "StringLiteral": RISK_LAST}


def ts_risk(mutator, replacement):
    """#26's risk class of a Stryker mutant, from its mutator: conditions, equality and logical operators are branch
    conditions; a boolean literal flipped and an arrow function's value are returns (`!x` -> `x`, the negation dropped,
    is a branch condition); arithmetic, assignment, update and unary operators are arithmetic; strings come last;
    blocks, arrays, objects, method calls, optional chaining and regexes are the rest."""
    if mutator == "BooleanLiteral":
        return RISK_RETURN if replacement in ("true", "false") else RISK_BRANCH
    return TS_RISK.get(mutator, RISK_REST)


def _on_changed(listed, changed):
    """the listed mutants whose every line is a changed one"""
    lines = {f: {n for n, _ in rows} for f, rows in changed.items()}
    return [m for m in listed if all(n in lines.get(m[0], ()) for n in range(m[3], m[4] + 1))]


def _spanning(cand):
    """{(file, line): the indexes of the mutants that span it}"""
    waiting = {}
    for k, m in enumerate(cand):
        for n in range(m[3], m[4] + 1):
            waiting.setdefault((m[0], n), []).append(k)
    return waiting


def ts_pick(listed, changed, max_mutants):
    """The cap for ts (#63), by changed lines: (picked {file: lines} or None when every mutant on the changed lines
    fits under max_mutants, the mutants the picked lines make, the mutants left untested). listed: the mutants
    Stryker can make (repo paths), each made only when every line it spans is in --mutate. Mutants go riskiest first
    (ties: file, first line, last line), each bringing every line it spans; a pick counts every listed mutant its
    lines complete and is kept while that stays within max_mutants. The first mutant that would pass it ends the pick."""
    cand = _on_changed(listed, changed)
    if len(cand) <= max_mutants:
        return None, cand, 0
    waiting = _spanning(cand)
    missing = [m[4] - m[3] + 1 for m in cand]  # lines each mutant still needs
    picked, made = {}, []
    for k in sorted(range(len(cand)), key=lambda k: (ts_risk(cand[k][1], cand[k][2]), cand[k][0], cand[k][3],
                                                     cand[k][4], k)):
        f = cand[k][0]
        new = [n for n in range(cand[k][3], cand[k][4] + 1) if n not in picked.get(f, ())]
        if not new:
            continue  # made already, by the lines of a riskier mutant
        need = {}
        for n in new:
            for j in waiting[(f, n)]:
                need[j] = need.get(j, 0) + 1
        done = [j for j, c in need.items() if c == missing[j]]
        if len(made) + len(done) > max_mutants:
            break
        for j, c in need.items():
            missing[j] -= c
        made += [cand[j] for j in sorted(done)]
        picked.setdefault(f, set()).update(new)
    return picked, made, len(cand) - len(made)


def _mutate_ranges(files, changed, pick, project_dir):
    """(Stryker's --mutate ranges of the files' picked lines, or of every changed one with no pick, None); ([], the
    file) for one whose name holds a comma, which --mutate takes for the end of a range."""
    ranges = []
    for f in files:
        crate_f = _crate_path(project_dir, f)
        if "," in crate_f:
            return [], f
        lines = [ln for ln, _ in changed.get(f, [])] if pick is None else pick.get(f, ())
        ranges += [f"{crate_f}:{r}" for r in line_ranges(lines)]
    return ranges, None


class Stryker:
    """R3 for ts: Stryker 10.0.0 on the changed production lines. `--mutate file:start-end` per changed run: Stryker
    mutates the mutants fully inside a range, so the MISSED list is the changed lines and needs no filter. The repo's
    own Stryker config is kept (Stryker reads it): mutate, the reporter and the test runner (when there is no config)
    are set on the command line, which wins over the file. Results come from the JSON reporter's file, read from
    reports/mutation/mutation.json in the crate dir (Stryker's default; a repo that moves it is n/a). A killed run wrote
    no report, so a budget hit is partial with the mutant count from Stryker's log and no tested count."""
    default_cmd = "node_modules/.bin/stryker"

    def baseline(self, rv, cmd, budget_min, shards, runner=None, max_mutants=DEFAULT_MAX_MUTANTS):
        return _files_baseline(rv, shards)

    def check(self, rv, cmd, budget_min, shard, mutant_timeout, runner, max_mutants=DEFAULT_MAX_MUTANTS):
        """max_mutants (#63): Stryker's own instrumenter lists the mutants first (stryker_listing); the cap picks
        changed lines over every changed file (ts_pick); each shard runs the picked lines of its own files, and shard 0
        reports the mutants past the cap as untested. Under the cap every changed line runs, as before. The listing
        leaves out the mutators the repo's Stryker config excludes (stryker_exclusions: read as data, never run).
        With no listing, or a config that cannot be read so, the cap is not applied (the note says why): every
        changed line runs, the budget the only stop."""
        repo, mb, head, adapter, test_globs, project_dir = rv
        cmd = cmd or self.default_cmd
        prod = sorted({ch.new for ch in red.prod_changes(rv)
                       if ch.new and _under(ch.new, project_dir)})
        files = shard_files(prod, shard)
        changed = added_lines(repo, mb, head)
        budget = None if budget_min is None else budget_min * 60
        with red.worktree(repo, head) as wt:
            crate, bad = crate_check(rv, wt)
            if bad:
                return bad
            if not files:
                return _check("pass", "0 mutants in the diff (no changed production file in this shard)", 0, 0), []
            adapter.worktree_setup(repo, wt, project_dir)
            version = stryker_version.Version(
                cmd, lambda: runner(shlex.split(cmd) + ["--version"], crate, PROBE_TIMEOUT))
            gone = _check("n/a", f"stryker not installed (env): `{cmd}` not runnable; install @stryker-mutator/core "
                                 "10.0.0 and its test runner plugin (ts toolchain step) or set mutants-cmd"), []
            runner_name = ts_runner(crate)
            bin_path = os.path.join("node_modules", ".bin", runner_name)
            installed = os.path.isfile(os.path.join(crate, bin_path))
            if version.missing(sure=not installed):
                return gone
            if not installed:
                return _check("n/a", f"{runner_name} not installed (env): `{bin_path}` not runnable; install the repo's "
                                     "dependencies (ts toolchain step) or set setup-command"), []
            config = stryker_config(crate)
            excluded, off = stryker_exclusions(crate, config)
            listed = None
            if excluded is not None:
                listed, why = stryker_listing(runner, cmd, crate, [_crate_path(project_dir, f) for f in prod], excluded)
                off = None if listed else f"Stryker's instrumenter listed no mutant ({why})"
            if listed is None:
                pick, own, extra = None, None, 0
                capped = f"; max-mutants not applied: {off}"
            else:
                plain, upper = ([(_repo_path(project_dir, m[0]),) + m[1:] for m in rows] for rows in listed)
                pick, made, extra = ts_pick(plain, changed, max_mutants)
                own = [m for m in made if m[0] in files]  # the mutants this shard's ranges make
                if shard_index(shard)[0] != 0:
                    extra = 0  # shard 0 reports the mutants past the cap, so the merge counts them once
                # the listing left out what the repo's config excludes: the count past the cap is the run's own
                capped = cap_note(extra, max_mutants)
                # the most any run can make on this shard's picked lines (the n/a guard below)
                most = None if pick is None else sum(1 for m in upper if m[0] in files and all(
                    n in pick.get(m[0], ()) for n in range(m[3], m[4] + 1)))
            ranges, odd = _mutate_ranges(files, changed, pick, project_dir)
            if version.missing(sure=listed is None or not ranges):  # nothing Stryker did, or nothing it will do
                return gone
            if odd is not None:
                return _check("n/a", f"{odd}: a comma in a file name cannot be passed to stryker --mutate (env)"), []
            if not ranges:
                if pick is not None:
                    shown = f"0/{extra} tested: " if extra else ""
                    what = "0 mutants in this shard" if shard else "no changed line fits under the cap"
                    return _check("partial" if extra else "pass", f"{shown}{what}{capped}", 0, extra), []
                return _check("pass", "0 mutants in the diff", 0, 0), []
            report = os.path.join(crate, STRYKER_REPORT)
            if os.path.lexists(report):
                os.remove(report)  # a report the repo itself committed is never read as this run's
            argv = shlex.split(cmd) + ["run", "--mutate", ",".join(ranges), "--reporters", "json",
                                       "--allowConsoleColors", "false", "--timeoutMS",
                                       str((STRYKER_TIMEOUT if mutant_timeout is None else mutant_timeout) * 1000)]
            if config is None:
                if runner_name == "vitest":
                    _write_stryker_config(crate, VITEST_STRYKER_CONFIG)
                else:
                    argv += ["--testRunner", runner_name]
            t0 = time.monotonic()
            rc, text = runner(argv, crate, budget)
            wall = time.monotonic() - t0
            total = stryker_total(text)
            doc = _load(report)
            timing = {"wall_s": round(wall, 2)}
            if not isinstance(doc, dict):
                if version.missing(sure=True):
                    return gone
                if rc == "timeout":
                    total = total if own is None else len(own) + extra
                    note = (f"budget hit before Stryker wrote its report (it writes at the end of a run): "
                            f"{total if total is not None else '?'} mutants, none read" + capped)
                    return {"status": "partial", "note": note, "tested": None, "total": total, "timing": timing}, []
                if STRYKER_BASELINE in (text or ""):
                    return _check("fail", "baseline tests fail at head: mutants not run"), finalize([
                        entry("R3", "", 0, "baseline", "agent-fixable", "fail", "baseline tests fail at head: mutants not run",
                              "fix the failing tests first: mutation needs an unmutated tree that passes",
                              "a mutation check that did not run")])
                return _check("n/a", f"no Stryker report (env): {_first_line(text) or f'exit {rc}'}; check the test runner "
                                     "plugin and the run log"), []
            try:
                rows = stryker_rows(doc)
            except ValueError as e:
                return _check("n/a", f"Stryker report is malformed (env): {e}; check the Stryker version and the run log"), []
            silent = [m for _, m, _ in rows if m.get("status") == "Survived" and m.get("coveredBy")
                      and not m.get("testsCompleted")]
            if silent:
                return _check("n/a", f"stryker completed no test for {len(silent)} covered mutant(s) (env): the test runner "
                                     "did not run them; known: @stryker-mutator/vitest-runner 10.0.0 with vitest 5 and tests "
                                     "in describe. Use jest, vitest 4, or a repo config that runs the suite per mutant"), []
            caught = 0
            outside = unlocated = 0
            found = []
            for f_key, m, src in rows:
                kind = stryker_kind(m.get("status"))
                if kind == "caught":
                    caught += 1
                if kind != "missed":
                    continue
                file = _repo_path(project_dir, f_key)
                line = ((m.get("location") or {}).get("start") or {}).get("line")
                if not isinstance(line, int):
                    unlocated += 1
                    continue
                if line not in {n for n, _ in changed.get(file, [])}:
                    outside += 1
                    continue
                found.append((file, line, m, stryker_desc(m, src)))
            ents = finalize([
                entry("R3", file, line, f"missed:{file}|{desc}", "agent-fixable", "fail", f"MISSED mutant {file}:{line}: {desc}",
                      (f"add an assert that fails for this mutant: {desc}." if m.get("status") == "Survived" else
                       "no test reaches this line: add a test that calls it and asserts the result.") + HOW,
                      f"MISSED mutant `{desc}` in `{file}`")
                for file, line, m, desc in found])
            if unlocated:
                ents += finalize([entry("R3", "", 0, "unlocated", "agent-fixable", "confirm",
                                        f"R3 unlocated: {unlocated} missed mutant(s) have no location in the Stryker report: "
                                        "not blocking",
                                        "read checks.R3.note: the report gives no location for these mutants; check them by hand",
                                        "counting an unlocated mutant as outside the diff, or as a fail without a look")])
            fails = sum(1 for e in ents if e["severity"] == "fail")
            if pick is not None and len(rows) > most:  # more than any run can make there: the pick was not kept
                return _check("n/a", f"Stryker made {len(rows)} mutant(s) on the picked lines, more than the {most} "
                                     "its instrumenter can make there (env): the cap was not kept; the listing parses at "
                                     "Stryker's defaults, so a repo config that changes how files parse "
                                     "(mutator.plugins, a babel config) can do this"), ents
            if not rows and not extra and rc != "timeout":
                return {"status": "pass", "note": "0 mutants in the diff", "tested": 0, "total": 0, "timing": timing}, ents
            # a mutant the budget left Pending was never run: untested, never a pass (#63). One the repo's config or a
            # comment excludes (Ignored) is not R3's: in neither count
            live = [m for _, m, _ in rows if m.get("status") != "Ignored"]
            tested = sum(1 for m in live if m.get("status") != "Pending")
            total = len(live) + extra
            note = (f"{tested}/{total} tested: {fails} missed in the diff, {outside} missed outside the diff, "
                    f"{unlocated} unlocated, {caught} caught")
            if rc == "timeout":
                note += "; budget hit after Stryker wrote its report"
            if config is not None:
                note += f" (repo config {config}: mutate and reporter set on the command line)"
            note += capped
            status = "fail" if fails else "partial" if tested < total or rc == "timeout" else "pass"
            check = _check(status, note, tested, total)
            check["timing"] = timing
            return check, ents


TOOLS = {"rust": CargoMutants(), "python": Mutmut(), "ts": Stryker()}


def _built_in(rv):
    """the built-in tool of rv's stack. An adapter file's R3 is its own (mutation_tool.run), never a built-in of its
    name (#107): a ValueError, never a run."""
    if getattr(rv.adapter, "from_file", False):
        raise ValueError(f"adapter file for stack `{rv.adapter.name}`: R3 runs its mutation tool (mutation_tool), "
                         f"never the built-in {rv.adapter.name} tool")
    return TOOLS[rv.adapter.name]


def cannot_start(err):
    """R3 when the tool could not start for a reason that is not the tool's (red.CannotStart: an argument past the OS's
    limit, a NUL byte in one): a fail naming it, never n/a (#107 review N7)."""
    problem = f"R3 could not start its tool: {err}: mutants not run"
    return _check("fail", problem), finalize([entry(
        "R3", "", 0, "cannot-start", "agent-fixable", "fail", problem,
        "the run's command could not start: split the change (fewer or shorter changed paths) or fix what the error "
        "names; the tool itself is installed", "a mutation check that did not run")])


def baseline(rv, cmd=None, budget_min=None, shards=4, runner=None, max_mutants=DEFAULT_MAX_MUTANTS, stats_out=None):
    """The baseline step for mb..head (#46): run the shards or not, how many, the per-mutant timeout derived from the
    measured baseline, and R3 when it ends the check (fail, n/a, or no mutant). Skipped without a production change.
    stats_out (#130, python): the dir that gets mutmut's stats and their key for the shards (an earlier run's are
    removed first). Returns {run, count, mutants, timeout, check, entries}."""
    tool = _built_in(rv)
    if stats_out is not None:
        os.makedirs(stats_out, exist_ok=True)
        clear_stats(stats_out)
    if not red.prod_changes(rv):
        return _payload(False, 0, 0, None, _check("skipped", "no production file changed"), [])
    try:
        kw = {"stats_out": stats_out} if isinstance(tool, Mutmut) else {}  # the other tools keep no stats
        return tool.baseline(rv, cmd, budget_min, shards, runner, max_mutants=max_mutants, **kw)
    except red.CannotStart as e:
        return _payload(False, 0, 0, None, *cannot_start(e))


def run(rv, cmd=None, budget_min=None, shard=None, mutant_timeout=None, runner=None, max_mutants=DEFAULT_MAX_MUTANTS,
        stats_in=None):
    """R3 for mb..head. Returns (check, entries). Skipped without a production change; n/a without the tool.
    mutant_timeout None is auto (see CargoMutants). max_mutants: the cap per PR (#26). The stack's tool runs in the
    crate dir of a worktree at head (the caller's checkout does not move). stats_in (#130, python): the baseline's
    stats dir (Mutmut.check); the other tools run no stats step and ignore it."""
    runner = runner or default_runner()
    tool = _built_in(rv)
    if not red.prod_changes(rv):
        return _check("skipped", "no production file changed"), []
    try:
        kw = {"stats_in": stats_in} if isinstance(tool, Mutmut) else {}
        check, ents = tool.check(rv, cmd, budget_min, shard, mutant_timeout, runner, max_mutants=max_mutants, **kw)
    except red.CannotStart as e:
        return cannot_start(e)
    if check["status"] == "partial":
        ents = ents + [partial_entry(check, ents)]
    return check, ents
