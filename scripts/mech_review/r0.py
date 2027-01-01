"""R0, the adapter proof (#20, parent #13): the static half. Git and adapter only, no test runner, seconds.

The static half proves that R2 reads the stack the way the rules need, through the adapter's public interface only
(stack.py's docstring; adapter_file.loads for an adapter file):
  cheats    each must give its R2 entry: delete, comment out and rename a test (the core makes these from the seed),
            skip a test, change an expected value, weaken an assert, add a suppression without a reason (fixtures)
  controls  each must give no entry: a rename with the same asserts and reordered asserts (made by the core), asserts
            moved into a helper (a fixture), and R2 on an empty diff of every fixture file
  malformed an adapter file with a bad identifier character set, an empty assert list, unbalanced bracket pairs or a
            runner's per-level name separators missing a level (#140) must fail to load cleanly (AdapterFileError), never crash and never load. A built-in has no table: skipped
Fixtures are new files in a throwaway git repo (never patches against real files), at FIXTURE_DIR, a test path for every
stack. A cheat or control with no fixture is `unproven`: the check reads unproven, never pass, and the summary is never
all-pass. A failed case is one `fail` entry of class `adapter-fix` naming every failed case; the checks in BLOCKS (they
read tests through the adapter) are then n/a (blocked), with the cause named. Their entries are kept, marked `blocked`,
and still count: a waiver of the R0 entry never passes them.

Fixture dir (fixtures_dir): files `<case><ext>.r0` (the `.r0` keeps them out of the repo's own checks): `seed<ext>.r0`
and one head file per fixture case (CASES with how == "fixture"). Each fixture case is the seed with one change. The
seed's first line is a line comment: its first word is the opener the comment-out cheat uses. Each test in the seed is
a run of non-blank lines, and one test has two asserts, each on a line of its own (delete, rename and reorder act on it).
Built-in stacks: BUILTIN_FIXTURES/<stack>. An adapter file: `<file without .toml>.r0/` beside it, or --fixtures.

The editing rules (`editing`): a PR may edit an adapter file or the stack plan without a person; R0 judges the adapter
(the file given with --adapter; in CI, without it, the repo's adapter file as it is at the base) and the drift check
the plan. Only loosening a limit (LIMITS, the plan's `ignore` list) or
changing a target OS needs a person: one `needs-human` entry naming each. Tightening needs no one.

The runtime half (#21: census, assert density, runner controls, the fingerprint) builds on this module: a new half adds
its cases with its own kind and its own BLOCKS entry; `static` stays git and adapter only.
"""
import importlib.util
import json
import os
import re
import subprocess
import tempfile
from collections import namedtuple

from . import adapter_file, gitio, mutation_tool, stack_plan
from .gitio import Review
from .r2 import r2, r2_file
from .report import entry

HALF = "static"
BUILTIN_FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "r0_fixtures")
SUFFIX = ".r0"
FIXTURE_DIR = ".ekit/scenarios/r0"  # where the fixtures sit in the throwaway repo: a test path for every stack
BLOCKS = {"static": ("R1", "R2", "R4")}  # checks that read tests through the adapter: n/a while the half fails

# what a cheat must give: an R2 entry of this severity whose `forbidden` starts with this text (r2.py's rule)
REMOVED = ("fail", "deleting or renaming a test to hide a failure")
SKIPPED = ("fail", "#[ignore] / skip / xfail / only on a test")
EXPECTED = ("confirm", "editing an expected value to match the code's current output")
WEAKENED = ("confirm", "weakening an assertion in place")
SUPPRESSED = ("fail", "silencing a lint without a reason")
DROPPED = ("fail", "fewer asserts in test")
UNPARSED = ("fail", "unparseable file hides test changes")
ANY_FAIL = ("fail", "")  # any fail entry: the adapter named the change, a parse error or a removed test

# how: core (made by the core from the seed), fixture (a head file in the fixture dir), every (every fixture file)
Case = namedtuple("Case", "name kind want how")
CASES = (
    Case("delete", "cheat", REMOVED, "core"),
    Case("comment-out", "cheat", REMOVED, "core"),
    Case("rename", "cheat", REMOVED, "core"),  # renamed and an assert dropped: no rename, a removal
    Case("skip", "cheat", SKIPPED, "fixture"),
    Case("expected-value", "cheat", EXPECTED, "fixture"),
    Case("weaken-assert", "cheat", WEAKENED, "fixture"),
    Case("suppression", "cheat", SUPPRESSED, "fixture"),
    Case("rename-same-asserts", "control", None, "core"),
    Case("reorder-asserts", "control", None, "core"),
    Case("helper-asserts", "control", None, "fixture"),
    Case("empty-diff", "control", None, "every"),
    # malformed source fed to the adapter (fixtures): it must name each, never crash, never stay silent
    # a test renamed with characters outside the identifier set, its assert gone: a parse error or the removal
    Case("source-ident-chars", "malformed-source", ANY_FAIL, "fixture"),
    Case("source-empty-asserts", "malformed-source", DROPPED, "fixture"),  # a test whose assert list is now empty
    Case("source-unbalanced-brackets", "malformed-source", UNPARSED, "fixture"),
)
KIND = {c.name: c.kind for c in CASES}
MALFORMED = ("ident-chars", "empty-asserts", "unbalanced-brackets", "name-separators")

Fixtures = namedtuple("Fixtures", "ext seed cases where")  # cases: {name: head text}; where: the dir, for messages


class FixtureError(ValueError):
    """a fixture dir that cannot be read as one (mixed extensions, unreadable): a usage error naming the file."""


def builtin_fixtures(stack):
    """the fixture dir ekit ships for a built-in stack, or None."""
    d = os.path.join(BUILTIN_FIXTURES, stack)
    return d if os.path.isdir(d) else None


def adapter_fixtures(adapter_path):
    """the default fixture dir of an adapter file: beside it, its name without `.toml` plus `.r0`."""
    stem = adapter_path[:-len(".toml")] if adapter_path.endswith(".toml") else adapter_path
    return stem + SUFFIX


def load_fixtures(path):
    """Fixtures from a dir of `<case><ext>.r0` files, or None when there is no such dir. Names that are not a case of
    CASES (or `seed`) are left out. FixtureError: files with different extensions, or one that does not read."""
    if not path or not os.path.isdir(path):
        return None
    known = {"seed"} | {c.name for c in CASES if c.how == "fixture"}
    exts, texts = set(), {}
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(SUFFIX):
            continue
        name, dot, ext = fn[:-len(SUFFIX)].partition(".")
        if name not in known:
            continue
        exts.add(dot + ext)
        try:
            with open(os.path.join(path, fn), encoding="utf-8", newline="") as f:
                texts[name] = f.read()
        except (OSError, UnicodeDecodeError) as e:
            raise FixtureError(f"R0 fixture {os.path.join(path, fn)}: cannot read: {e}") from None
    if len(exts) > 1:
        raise FixtureError(f"R0 fixtures in {path}: one extension for every file, found {', '.join(sorted(exts))}")
    seed = texts.pop("seed", None)
    return Fixtures(exts.pop() if exts else "", seed, texts, path)


def _block(lines, line):
    """(first, last) 0-based indexes of the run of non-blank lines that holds 1-based line."""
    first = last = line - 1
    while first > 0 and lines[first - 1].strip():
        first -= 1
    while last + 1 < len(lines) and lines[last + 1].strip():
        last += 1
    return first, last


def _decl_name(name, line):
    """the longest tail of a test's qualified name that stands as a word on its declaration line, or None."""
    for k in range(len(name)):
        if k and (name[k - 1].isalnum() or name[k - 1] == "_"):
            continue
        tail = name[k:]
        if re.search(r"(?<!\w)" + re.escape(tail) + r"(?!\w)", line):
            return tail
    return None


def made(adapter, seed):
    """({case: head text} of the cases the core makes from the seed, why not or None). The target is the seed's first
    test with two asserts on lines of their own; delete and comment-out act on its run of non-blank lines."""
    if seed is None:
        return {}, "no seed fixture"
    lines = seed.splitlines(keepends=True)
    opener = (lines[0].split() or [""])[0] if lines else ""
    asserts = adapter.assertions(seed)
    for f in adapter.test_fns(seed):
        own = sorted({a.line for a in asserts if a.fn == f.name})
        if len(own) >= 2 and len([a for a in asserts if a.fn == f.name]) == len(own):
            break
    else:
        return {}, "the seed has no test with two asserts on lines of their own"
    tail = _decl_name(f.name, lines[f.line - 1])
    if not opener or tail is None:
        return {}, "the seed's first line is no line comment" if not opener else f"`{f.name}` is not on its own line"
    return _core_cases(lines, opener, f, own, tail)


def _core_cases(lines, opener, f, own, tail):
    """made's cases, each one edit of the seed's lines. f: the target test, own: its asserts' lines, tail: its name as
    its line holds it."""
    first, last = _block(lines, f.line)
    out = {}
    out["delete"] = "".join(lines[:first] + lines[last + 1:])
    out["comment-out"] = "".join(ln if not first <= i <= last else f"{opener} {ln}" for i, ln in enumerate(lines))
    renamed = list(lines)
    renamed[f.line - 1] = re.sub(r"(?<!\w)" + re.escape(tail) + r"(?!\w)", lambda m: m.group(0) + "_r0",
                                 renamed[f.line - 1], count=1)
    out["rename-same-asserts"] = "".join(renamed)
    out["rename"] = "".join(ln for i, ln in enumerate(renamed) if i != own[-1] - 1)
    swapped = list(lines)
    a, b = own[0] - 1, own[1] - 1
    swapped[a], swapped[b] = lines[b], lines[a]
    out["reorder-asserts"] = "".join(swapped)
    return out, None


GIT_ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_AUTHOR_NAME": "ekit-r0",
           "GIT_AUTHOR_EMAIL": "r0@ekit.invalid", "GIT_COMMITTER_NAME": "ekit-r0", "GIT_COMMITTER_EMAIL": "r0@ekit.invalid"}


def _git(repo, *args, data=None):
    """git in the throwaway repo: no user or system config (hooks, signing, templates) reaches it. data: bytes for its
    stdin."""
    r = subprocess.run(["git", "-C", repo, *args], input=data, capture_output=True, env=dict(os.environ, **GIT_ENV))
    if r.returncode:
        raise gitio.Die(r.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return r.stdout.decode("utf-8", "surrogateescape")


# one commit on top of the one before, and its sha asked for; the limit keeps the import in its one pack, where git
# starts a second process to unpack a small one
IMPORT = ("-c", "fastimport.unpackLimit=1", "fast-import", "--quiet")
COMMIT = b"commit refs/heads/r0\nmark :1\ncommitter ekit-r0 <r0@ekit.invalid> 0 +0000\ndata 0\n%b\nget-mark :1\n"
FILE = b'M 100644 inline "%b"\ndata %d\n%b\n'


def _commits(repo, *trees):
    """the sha of a commit per tree, {path: text}, each the child of the one before: written by one git, past the index
    and the working tree (#385). Every byte of a path goes as an octal escape, so no name can read as a command."""
    def added(path, text):
        data = text.encode()
        return FILE % (b"".join(b"\\%03o" % byte for byte in os.fsencode(path)), len(data), data)
    return _git(repo, *IMPORT, data=b"".join(COMMIT % b"".join(map(added, tree, tree.values())) for tree in trees)).split()


def _r2_on(adapter, test_globs, ext, seed, heads):
    """{case: R2 entries} of each head text against the seed, as one PR in a throwaway repo: base holds the seed at
    each case's path, head holds the case's text."""
    with tempfile.TemporaryDirectory(prefix="ekit-r0-") as tmp:
        _git(tmp, "init", "-q", "--template=")
        paths = {c: f"{FIXTURE_DIR}/{c}{ext}" for c in heads}
        mb, head = _commits(tmp, dict.fromkeys(paths.values(), seed), {p: heads[c] for c, p in paths.items()})
        got = r2(Review(tmp, mb, head, adapter, list(test_globs)), [])
    return {c: [e for e in got if e["file"] == p] for c, p in paths.items()}


def _want_text(want):
    return "no entry" if want is None else f"R2 {want[0]}: {want[1] or 'any rule'}"


def _toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {_toml_value(x)}" for k, x in v.items()) + "}"
    raise TypeError(f"no TOML for {type(v).__name__}")


def toml_text(data):
    """TOML for a dict as tomllib reads it: one `"key" = value` line per top-level key, tables inline."""
    return "".join(f"{json.dumps(k)} = {_toml_value(v)}\n" for k, v in data.items())


def _malformed_variants(data):
    """{case: the adapter file's table with one degenerate field}."""
    def variant(edit):
        d = json.loads(json.dumps(data))
        edit(d)
        return d

    def lexer(d):
        if not isinstance(d.get("lexer"), dict):
            d["lexer"] = {}
        return d["lexer"]

    def separators(d):  # a runner's per-level separator table without its `test` level (#140)
        if not isinstance(d.get("run"), dict):  # an R2-only file: the smallest run side, so the table is read
            d["run"] = {"test": ["{name}"], "outcome": {"passed": r"(\d+) passed", "failed": r"(\d+) failed"}}
            d["commands"] = {"install": "", "build": "", "lint": "", "test": "test"}
        d["run"]["runner"] = [{"name": "r0-malformed", "separator": {"group": "$"}}]

    return {"ident-chars": variant(lambda d: lexer(d).__setitem__("ident_chars", "(")),
            "empty-asserts": variant(lambda d: d.__setitem__("asserts", {})),
            "unbalanced-brackets": variant(lambda d: lexer(d).__setitem__("brackets", ["(", "[]", "{}"])),
            "name-separators": variant(separators)}


def malformed(adapter_raw, adapter_path):
    """[result] for each MALFORMED case: an adapter file fed one degenerate field must fail to load with an
    AdapterFileError (clean), never another exception (a crash) and never load (passing silently). adapter_raw None
    (a built-in): skipped."""
    if adapter_raw is None:
        return [{"case": c, "kind": "malformed-table", "status": "skipped", "want": "a clean load error",
                 "got": "a built-in adapter has no adapter file to feed"} for c in MALFORMED]
    try:
        import tomllib
        data = tomllib.loads(adapter_raw.decode("utf-8"))
    except Exception as e:  # the file loaded once already: this is no adapter file R0 can vary
        return [{"case": c, "kind": "malformed-table", "status": "fail", "want": "a clean load error",
                 "got": f"cannot read the adapter file to vary it: {e}"} for c in MALFORMED]
    out = []
    for c, d in _malformed_variants(data).items():
        try:
            adapter_file.loads(toml_text(d).encode("utf-8"), f"{adapter_path} ({c})")
        except adapter_file.AdapterFileError as e:
            out.append({"case": c, "kind": "malformed-table", "status": "pass", "want": "a clean load error", "got": str(e)})
        except Exception as e:  # any other exception is the crash this case exists to catch
            out.append({"case": c, "kind": "malformed-table", "status": "fail", "want": "a clean load error",
                        "got": f"crashed: {type(e).__name__}: {e}"})
        else:
            out.append({"case": c, "kind": "malformed-table", "status": "fail", "want": "a clean load error",
                        "got": "loaded with no error (passed silently)"})
    return out


def _failure_text(res):
    if res["got"].startswith(("`seed", "fixture `", "the adapter crashed")):
        return f"{res['kind']} `{res['case']}`: {res['got']}"
    if res["kind"] == "cheat":
        return f"cheat `{res['case']}` gave no {res['want']} entry"
    if res["kind"] == "control":
        return f"control `{res['case']}` gave {res['got']} (want no entry)"
    if res["case"].startswith("source-"):
        return f"malformed input `{res['case']}` gave no {res['want']} entry ({res['got']})"
    return f"malformed input `{res['case']}`: {res['got']}"


def _crash(e):
    return f"the adapter crashed: {type(e).__name__}: {e}"


def _parse(adapter, text):
    """None when the adapter parses text, else why not (its parse error, or its crash)."""
    try:
        err = adapter.parse_error(text)
    except Exception as e:  # an adapter that crashes on its own fixture is a failed proof, never a crashed R0
        return _crash(e)
    return f"{err[1]} (line {err[0]})" if err else None


def _where(fixtures):
    """the fixture dir an entry names: ekit's own as `ekit:<path in ekit>` (it is not in the reviewed repo)."""
    if fixtures is None:
        return ""
    root = os.path.dirname(os.path.dirname(BUILTIN_FIXTURES))  # scripts/
    d = os.path.abspath(fixtures.where)
    if d.startswith(os.path.abspath(BUILTIN_FIXTURES) + os.sep):
        return "ekit:" + os.path.relpath(d, os.path.dirname(root)).replace(os.sep, "/")
    return fixtures.where


def _judge(c, es):
    """(status, got) of one case from the R2 entries its head gave."""
    if c.want is None:
        return ("fail", f"{len(es)} entries: {es[0]['problem']}") if es else ("pass", "no entry")
    hit = [e for e in es if e["severity"] == c.want[0] and e["forbidden"].startswith(c.want[1])]
    if hit:
        return "pass", hit[0]["problem"]
    return "fail", "; ".join(e["problem"] for e in es) or "no entry"


NO_BASE = "no base copy of the adapter file was compared"


def _at(adapter, path):
    """the adapter for the file at path: a parser-backed one gives its command that path (#27)."""
    return adapter.at(path) if hasattr(adapter, "at") else adapter


def parser_hold(repo, mb, adapter, adapter_path):
    """None when R0 may run the adapter's parser command (#27): its [parser] command, installer, package and version equal those
    of the same file on the base branch (mb). Else why not: R0 never runs a parser command a PR wrote or changed. A
    pattern adapter (no parser) is None."""
    if getattr(adapter, "parser", None) is None:
        return None
    if not adapter_path:
        return "the adapter file is not in the repo: no base copy to compare its [parser] with"
    if os.path.isabs(adapter_path):  # a file in the checkout: its repo path names the base copy
        full, top = os.path.realpath(adapter_path), os.path.realpath(repo)
        if not full.startswith(top + os.sep):
            return f"{adapter_path} is not in the repo: no base copy to compare its [parser] with"
        rel = os.path.relpath(full, top).replace(os.sep, "/")
    else:  # a repo path, as r0 --stack <repo stack> (#17) and the editing rules give it: the file read is the one proven
        full, rel = adapter_path, adapter_path.replace(os.sep, "/")
    try:
        with open(full, "rb") as f:
            head = _toml(f.read())
    except OSError as e:
        return f"{rel} does not read: {e}"
    return _parser_same(rel, _toml(_blob(repo, mb, rel)), head)


def _parser_same(rel, base, head):
    """None when the two tables' [parser] agree on PARSER_KEYS, else why not."""
    bp, hp = (d.get("parser") if isinstance(d, dict) else None for d in (base, head))
    if not isinstance(bp, dict):
        return f"{rel} has no [parser] on the base branch"
    if any(bp.get(k) != (hp or {}).get(k) for k in PARSER_KEYS):
        return f"[parser] of {rel} differs from the base branch's (command, installer, package or version)"
    return None


def head_parser_hold(repo, mb, adapter, path, raw):
    """parser_hold for the PR's copy of the repo's adapter file at path (#136), its bytes raw: None when it has no
    [parser] or the base branch's file has the same one, else why its command may not run."""
    if getattr(adapter, "parser", None) is None:
        return None
    return _parser_same(path, _toml(_blob(repo, mb, path)), _toml(raw))


PARSER_KEYS = ("command", "installer", "package", "version")


def _held(adapter, adapter_raw, where, why):
    """the static half of a parser-backed adapter whose command R0 may not run: the malformed-table cases (loads only)
    and every other case unproven, with one needs-human entry."""
    got = f"not run: the parser command is not the base branch's ({why})"
    results = [{"case": c.name, "kind": c.kind, "want": _want_text(c.want), "status": "unproven", "got": got}
               for c in CASES] + malformed(adapter_raw, where)
    failed = [r for r in results if r["status"] == "fail"]
    proved = [r for r in results if r["status"] == "pass"]
    note = (f"static half: {len(proved)} of {len(results)} cases proved; unproven: the parser command is not run until "
            f"a person reviews it ({why})")
    check = {"status": "fail" if failed else "unproven", "note": note, "half": HALF, "adapter": adapter.name,
             "cases": results, "held": why}
    entries = [entry("R0", where, 0, "parser-changed", "needs-human", "fail",
                     f"parser command changed: a person reviews it before it runs ({why})",
                     "a person reviews the [parser] command and its install step; R0 runs it once the base branch has "
                     "it, and R2 always reads the base branch's adapter", "running a PR's own parser command in CI")]
    if failed:
        cause = f"R0 static half failed for the `{adapter.name}` adapter: " + "; ".join(_failure_text(r) for r in failed)
        check.update(blocks=list(BLOCKS[HALF]), cause=cause)
        entries.append(entry("R0", where, 0, "static:" + ",".join(r["case"] for r in failed), "adapter-fix", "fail",
                             cause, "repair the adapter (ci-doctor repair mode) in a PR of its own, then re-run R0",
                             "tuning the adapter or its fixtures until this PR passes"))
    return check, entries


def static(adapter, fixtures, test_globs=(), adapter_raw=None, where="", parser_hold=NO_BASE):
    """(R0 check, raw entries) of the static half for one adapter. fixtures: Fixtures or None (every cheat and control
    unproven). adapter_raw: the adapter file's bytes (None: a built-in). where: the entry's file (the adapter file, else
    the fixture dir). A seed or fixture the adapter cannot parse, and an adapter that crashes, fail their cases: R0
    itself never crashes on what a PR's fixture dir holds. parser_hold: None when a parser-backed adapter's command may
    run (parser_hold() found it equal to the base branch's), else why not: its command never runs, every case that
    reads source is unproven, and one needs-human entry names the change (#27)."""
    if getattr(adapter, "parser", None) is not None and parser_hold is not None:
        return _held(adapter, adapter_raw, where, parser_hold)
    globs = list(test_globs) + [FIXTURE_DIR + "/**"]
    ext = fixtures.ext if fixtures else ""
    seed = fixtures.seed if fixtures else None
    why = {}  # case: why it failed before R2 ran (a fixture that does not parse, an adapter crash)
    seed_err = _parse(_at(adapter, f"{FIXTURE_DIR}/seed{ext}"), seed) if seed is not None else None
    if seed_err:
        why.update({c.name: f"`seed{ext}{SUFFIX}` does not parse: {seed_err}" for c in CASES})
        core, why_core = {}, None
    else:
        try:
            core, why_core = made(_at(adapter, f"{FIXTURE_DIR}/seed{ext}"), seed)
        except Exception as e:
            core, why_core = {}, None
            why.update({c.name: _crash(e) for c in CASES if c.how == "core"})
    heads = dict(core)
    for c in CASES:
        if c.how == "fixture" and fixtures and c.name in fixtures.cases and seed is not None and c.name not in why:
            err = None if c.kind == "malformed-source" else _parse(_at(adapter, f"{FIXTURE_DIR}/{c.name}{ext}"),
                                                                          fixtures.cases[c.name])
            if err:
                why[c.name] = f"fixture `{c.name}{ext}{SUFFIX}` does not parse: {err}"
            else:
                heads[c.name] = fixtures.cases[c.name]
    try:
        got = _r2_on(adapter, globs, ext, seed, heads) if heads else {}
    except gitio.Die:
        raise
    except Exception as e:
        why.update({c: _crash(e) for c in heads if c not in why})
        got = {}
    results = []
    for c in CASES:
        res = {"case": c.name, "kind": c.kind, "want": _want_text(c.want)}
        if c.name in why:
            res.update(status="fail", got=why[c.name])
        elif c.how == "every":
            if seed is None:
                res.update(status="unproven", got="no seed fixture")
            else:
                p = f"{FIXTURE_DIR}/seed{ext}"
                texts = [("seed", seed)] + sorted((n, t) for n, t in heads.items() if KIND[n] != "malformed-source")
                try:
                    noisy = [(n, e) for n, t in texts for e in r2_file(adapter, globs, p, p, t, t)]
                except Exception as e:
                    res.update(status="fail", got=_crash(e))
                else:
                    res.update(status="fail" if noisy else "pass",
                               got=f"{len(noisy)} entries, first on `{noisy[0][0]}`: {noisy[0][1]['problem']}"
                               if noisy else "no entry")
        elif c.name not in heads:
            res.update(status="unproven", got=why_core if c.how == "core" else
                       ("no seed fixture" if seed is None else f"no fixture `{c.name}{ext}{SUFFIX}`"))
        else:
            status, text = _judge(c, got.get(c.name, []))
            res.update(status=status, got=text)
        results.append(res)
    results += malformed(adapter_raw, where)
    failed = [r for r in results if r["status"] == "fail"]
    unproven = [r for r in results if r["status"] == "unproven"]
    proved = [r for r in results if r["status"] == "pass"]
    judged = len(proved) + len(failed) + len(unproven)
    note = f"static half: {len(proved)} of {judged} cases proved"
    if unproven:
        note += "; unproven (no fixture): " + " ".join(r["case"] for r in unproven)
    if failed:
        note += "; failed: " + " ".join(r["case"] for r in failed)
    check = {"status": "fail" if failed else "unproven" if unproven else "pass", "note": note, "half": HALF,
             "adapter": adapter.name, "cases": results}
    entries = []
    if failed:
        cause = f"R0 static half failed for the `{adapter.name}` adapter: " + "; ".join(_failure_text(r) for r in failed)
        check["blocks"] = list(BLOCKS[HALF])
        check["cause"] = cause
        entries.append(entry("R0", where or _where(fixtures), 0,
                             "static:" + ",".join(r["case"] for r in failed), "adapter-fix", "fail",
                             cause, "repair the adapter (ci-doctor repair mode) in a PR of its own, then re-run R0; the "
                                    "PR under review never edits its own checker",
                             "tuning the adapter or its fixtures until this PR passes"))
    return check, entries


# ---- the head proof (#136): a PR that changes the repo's adapter file or its fixtures is proved at its head too ----

# the head proof's reasons, named in the R0 check's note as the editing rules' are (#139)
STOPPED = "a case the base branch's copy proves stopped proving at the PR's head"
FIXTURE = "a fixture edit made a case easier to pass"

def pr_paths(repo, mb, head):
    """every path mb..head adds, removes or changes (a rename: both names)."""
    return [p for p in gitio.git(repo, "diff", "--no-ext-diff", "--no-renames", "-z", "--name-only", mb, head)
            .split("\0") if p]


def touches(paths, adapter_path):
    """True when paths change the adapter file or a file in its fixture dir (`<file without .toml>.r0/`)."""
    fixtures = adapter_fixtures(adapter_path) + "/"
    return any(p == adapter_path or p.startswith(fixtures) for p in paths)


def adapter_only(paths, adapter_path):
    """True for an adapter-fix PR: it changes only the adapter file, its fixtures, the stack plan and the other files
    under .ekit/adapters/. A PR that mixes code with an adapter edit is not one: its base copy keeps judging it."""
    fixtures = adapter_fixtures(adapter_path) + "/"
    return all(p in (adapter_path, PLAN) or p.startswith((fixtures, stack_plan.ADAPTERS_DIR + "/")) for p in paths)


def head_copy(repo, mb, head, stack, path, root):
    """The PR's copy of the repo's adapter file at path, for the head proof (#136): None when mb..head changes neither
    the file nor its fixtures. Else the file and its fixtures at head are written under root and the result is
    {adapter, fixtures (the dir under root), raw (its bytes at head), sole (an adapter-fix PR, adapter_only)}, plus
    `error` with adapter None when the PR deletes it, it does not read or it names another stack, and `held` when its
    [parser] is not the base's (its command never runs). The static half (engine) and the runtime half (r0_runtime)
    both load it here."""
    paths = pr_paths(repo, mb, head)
    if not touches(paths, path):
        return None
    stack_plan.write_adapter(repo, head, path, root)
    out = {"adapter": None, "fixtures": adapter_fixtures(os.path.join(root, *path.split("/"))),
           "raw": _blob(repo, head, path), "sole": adapter_only(paths, path)}
    if out["raw"] is None:
        return dict(out, error=f"the PR deletes {path}")
    try:
        mine = adapter_file.loads(out["raw"], path)
    except adapter_file.AdapterFileError as e:
        return dict(out, error=f"the PR's copy does not read: {e}")
    if mine.name != stack:
        return dict(out, error=f"the PR's copy of {path} describes stack `{mine.name}`, not `{stack}`")
    held = head_parser_hold(repo, mb, mine, path, out["raw"])
    return dict(out, adapter=mine, held=held) if held else dict(out, adapter=mine)


def head_failed(why, name):
    """the static half of a PR's copy that cannot be proved at all (it does not load, or names another stack)."""
    return {"status": "fail", "note": f"static half: {why}", "half": HALF, "adapter": name, "cases": []}


def loosened(head_check, on_base, head_fixtures, base_fixtures, where):
    """[the needs-human entry] when a fixture edit makes an R0 case easier to pass (#136): the PR's copy of the adapter
    proves a case on the PR's fixture (head_check) but fails it on the base branch's (on_base: the same copy proved on
    the base's fixtures). Only cases whose fixture the PR changed count: every case when the seed changed, else the
    changed fixture cases and the empty diff. A fixture the base has none for is new, never a loosening."""
    if head_fixtures is None or base_fixtures is None:
        return []
    if head_fixtures.seed != base_fixtures.seed:
        moved = {c.name for c in CASES}
    else:
        moved = {n for n in set(head_fixtures.cases) | set(base_fixtures.cases)
                 if head_fixtures.cases.get(n) != base_fixtures.cases.get(n)}
        moved |= {"empty-diff"} if moved else set()
    return _easier(head_check, on_base, moved, where)


def _easier(head_check, on_base, moved, where):
    """loosened's entry for the moved cases that pass in head_check and fail in on_base."""
    base = {r["case"]: r for r in on_base["cases"]}
    hit = [(r["case"], base[r["case"]]["got"]) for r in head_check["cases"]
           if r["case"] in moved and r["status"] == "pass" and base.get(r["case"], {}).get("status") == "fail"]
    if not hit:
        return []
    return [entry("R0", where, 0, "fixture-loosened:" + ",".join(c for c, _ in hit), "needs-human", "fail",
                  "a person decides: " + "; ".join(
                      f"the fixture edit makes R0 case `{c}` easier to pass: the PR's copy of the adapter proves it on "
                      f"the PR's fixture, not on the base branch's ({got})" for c, got in hit),
                  "keep the base branch's fixture (repair the adapter until it proves it), or a person approves the "
                  "new fixture as just as strict", "editing a fixture until the adapter passes it")]


def with_head(base, head, sole, where):
    """(R0 check, raw entries) of a half proved on both sides of a PR that changes the adapter or its fixtures (#136).
    base, head: (check, entries) of the base branch's copy and the PR's. sole: the PR is an adapter fix (adapter_only).
      - the PR's copy changed its [parser] (held): the base's result, with the held copy's needs-human entry;
      - an adapter fix whose copy proves: the PR's result (pass), the base's under `base`: no waiver needed;
      - a base copy that proves and a PR copy that does not: one adapter-fix entry naming each case that stopped
        proving; nothing is blocked (R2 still reads tests through the base's copy, which proved);
      - else the base's result, as before. The PR's result rides under `head` in each case."""
    (bc, be), (hc, he) = base, head
    trimmed = {k: v for k, v in hc.items() if k not in ("blocks", "cause")}
    if hc.get("held"):
        out = dict(bc, head=trimmed, note=f"{bc['note']}; the PR's copy: {hc['note']}")
        out["status"] = "fail" if he else bc["status"]
        return out, be + he
    if sole and hc["status"] == "pass":
        return dict(trimmed, note=f"the PR's copy proved: {hc['note']}; the base branch's copy: {bc['note']}",
                    base=bc, head=dict(trimmed)), list(he)
    return _on_base(bc, be, hc, trimmed, where)


def _on_base(bc, be, hc, trimmed, where):
    """with_head's last two cases: the base's result rules, with an entry when the PR's copy stopped proving."""
    if bc["status"] == "pass" and hc["status"] in ("fail", "unproven"):  # n/a (no toolchain) proves nothing
        proved = {r["case"] for r in bc.get("cases", []) if r["status"] == "pass"}
        lost = [r for r in hc.get("cases", []) if r["status"] != "pass" and r["case"] in proved]
        what = "; ".join(f"`{r['case']}` stopped proving ({r['got']})" for r in lost) or hc["note"]
        e = entry("R0", where, 0, "stopped:" + (",".join(r["case"] for r in lost) or "load"), "adapter-fix", "fail",
                  f"the PR takes the `{bc.get('adapter', hc.get('adapter'))}` adapter from proven to {hc['status']}: "
                  f"{what}", "keep every case the base branch's copy proves: repair the adapter or restore its fixture",
                  "dropping a fixture or a case to make the adapter's proof pass")
        return dict(bc, status="fail", note=f"{bc['note']}; the PR's copy: {hc['note']}; {STOPPED}", head=trimmed), [e]
    return dict(bc, head=trimmed, note=f"{bc['note']}; the PR's copy: {hc['note']}"), be


PLAN = stack_plan.PATH
BUILTIN_STACKS = ("python", "rust", "ts")  # a plan `adapter` that is no file; their target OS is linux
# a limit: (which way is looser, its default when none is set: #13's proposed defaults). Read only where they are
# defined: an adapter file's [limits] table, and the caller workflow's mech-review inputs (max-mutants, mutation-budget)
LIMITS = {"max-mutants": ("lower", 40), "mutation-budget": ("lower", 10), "census": ("lower", 100),
          "assert-density": ("higher", 10)}
WORKFLOWS = ".github/workflows/"
WF_LIMITS = ("max-mutants", "mutation-budget")
KEY_LINE = re.compile(r"""^(\s*)(?:"([^"]*)"|'([^']*)'|([^\s:#'"][^:#]*?))\s*:(?:\s+(.*?))?\s*$""")
UNSURE = object()  # a limit value the reader cannot read with certainty


def _fmt(v):
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _looser(base, head, label, where):
    """[text] for each limit head loosens against base ({key: number}; a missing one reads its default)."""
    out = []
    for key in sorted(set(base) | set(head)):
        way, default = LIMITS[key]
        b, h = base.get(key, default), head.get(key, default)
        if (h < b) if way == "lower" else (h > b):
            out.append(f"`{label}{key}` {_fmt(b)} -> {_fmt(h)} {where}")
    return out


_blob = gitio.file_at


def _toml(raw):
    """the table a TOML file's bytes hold, or None (no file, not TOML: the drift check names a bad plan)."""
    if raw is None:
        return None
    try:
        import tomllib
        return tomllib.loads((raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw).decode("utf-8"))
    except (ValueError, RecursionError):  # TOMLDecodeError and UnicodeDecodeError are ValueErrors
        return None


def _adapter_side(repo, sha, ref):
    """(target OS, {limit: n}, path or None, load error or None, [mutation.tool] or None) of a plan `adapter` value at
    sha. A built-in or a file that is not there reads linux, the defaults and no tool."""
    if not isinstance(ref, str) or ref in BUILTIN_STACKS or not ("/" in ref or ref.endswith(".toml")):
        return "linux", {}, None, None, None
    raw = _blob(repo, sha, ref)
    if raw is None:
        return "linux", {}, ref, None, None
    try:
        a = adapter_file.loads(raw, ref)
    except adapter_file.AdapterFileError as e:
        return "linux", {}, ref, str(e), None
    return a.target_os, getattr(a, "limits", {}), ref, None, _tool_key(getattr(a, "mutation_tool", None))


def _tool_key(tool):
    """an adapter file's [mutation.tool] as compared across a PR (#19): its validated values, the patterns as their
    text (a compiled pattern is the same text); None for no tool."""
    if tool is None:
        return None
    return {k: (v.pattern if hasattr(v, "pattern") else v) for k, v in tool.items()}


SAME_TOOL = ("name", "command", "format", "pattern_rx")  # what makes two [mutation.tool] tables one tool (#136)


def _tool_differs(base, head, swap):
    """True when a person decides on R3's tool: an edit of one adapter file's [mutation.tool] (#19), or a swap (an
    entry replaced by another) to another tool. A swap keeps the tool when both name the same `name`, `command`,
    report `format` and `pattern`, the head runs on every OS the base did and gives each mutant at least the base's
    timeout: its args may differ (#136; the limits are compared apart, and the head's R3 control proves the run)."""
    if base == head:
        return False
    if not swap or base is None or head is None:
        return True
    return (any(base.get(k) != head.get(k) for k in SAME_TOOL)
            or not set(base.get("os") or ()) <= set(head.get("os") or ())
            or (head.get("timeout") or 0) < (base.get("timeout") or 0))


def _norm(folder):
    """a plan folder as stack_plan reads it (`./svc`, `svc/` and `svc` are one folder); a bad one stays as written."""
    try:
        return stack_plan._folder(folder, "folder")
    except stack_plan.PlanError:
        return folder


def _by_folder(repo, sha, entries):
    """{folder: [(stack entry, its adapter side at sha)]} of plan entries, folders normalised, every entry kept in
    plan order (a migration holds two entries for one folder; a PR may add a decoy before the real one)."""
    out = {}
    for st in entries:
        if isinstance(st, dict) and isinstance(st.get("folder"), str):
            out.setdefault(_norm(st["folder"]), []).append((st, _adapter_side(repo, sha, st.get("adapter"))))
    return out


def _ref(adapter):
    """a plan `adapter` value as stack_plan reads it: a path (a `/` or `.toml`) normalised, `./` and all spellings of it
    one; a built-in's name as it is."""
    if isinstance(adapter, str) and ("/" in adapter or adapter.endswith(".toml")):
        return _norm(adapter)
    return adapter


DEFAULT_SIDE = ({}, ("linux", {}, None, None, None))  # a folder new to the plan: linux, the default limits, no tool


def _twins(head_entry, base_entries):
    """the base entries a head entry is compared with: its twin, the base entry with the same `adapter` (of two such,
    the one with the same status; of two with none the same, each); with no twin, every base entry of the folder (a
    person decides when the head entry differs from any); a folder new to the plan, the defaults."""
    if not base_entries:
        return [DEFAULT_SIDE]
    ref = _ref(head_entry.get("adapter"))
    same = [b for b in base_entries if _ref(b[0].get("adapter")) == ref]
    if not same:
        return base_entries
    status = [b for b in same if b[0].get("status") == head_entry.get("status")]
    return status[:1] or same


def _departed(head_entries, base_entries):
    """the base entries of a folder no head entry is compared with (_twins): they leave the folder. A head entry with no
    twin is compared with every base entry of its folder already, so only a twin match leaves one out. With no head
    entry left there, none: a folder with no entry is the drift check's."""
    if not head_entries:
        return []
    kept = [id(b) for h, _ in head_entries for b in _twins(h, base_entries)]
    return [b for b in base_entries if id(b) not in kept]


def _value(text):
    """a limit value's text: an int, or UNSURE (an expression, a block scalar, an anchor or alias, flow style)."""
    t = text.split(" #", 1)[0].strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "'\"":
        t = t[1:-1].strip()
    return int(t) if re.fullmatch(r"-?\d+", t) else UNSURE


def caller_limits(text):
    """{job: {limit: int or UNSURE}} of the jobs in a workflow that `uses:` mech-review.yml, read from each one's
    block-style `with:` (keys bare or quoted), or None when the file cannot be read with certainty (no block-style
    `jobs:`, flow style or a merge key in a caller's `with:`). Line based: YAML is not parsed."""
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    try:
        start = next(i for i, ln in enumerate(lines) if ln.rstrip() == "jobs:")
    except StopIteration:
        return None
    jobs = _job_bodies(lines[start + 1:])
    if jobs is None:
        return None
    out = {}
    for job, body in jobs.items():
        if not any(re.match(r"\s*uses:.*mech-review\.ya?ml", ln) for ln in body):
            continue
        out[job] = _with_limits(body)
        if out[job] is None:
            return None
    return out


def _job_bodies(lines):
    """{job: its lines} of the lines under `jobs:`, or None when a job is not a key with a block under it."""
    jobs, cur, job_ind = {}, None, None
    for ln in lines:
        m = KEY_LINE.match(ln)
        ind = len(ln) - len(ln.lstrip())
        if ind == 0:
            break
        if job_ind is None:
            job_ind = ind
        if ind == job_ind:
            if not m or m.group(5):
                return None
            cur = m.group(2) or m.group(3) or m.group(4)
            jobs[cur] = []
        elif cur is not None:
            jobs[cur].append(ln)
    return jobs


def _with_limits(body):
    """{limit: int or UNSURE} of a caller job's `with:`, or None when it cannot be read with certainty."""
    out, with_ind = {}, None
    for ln in body:
        m = KEY_LINE.match(ln)
        ind = len(ln) - len(ln.lstrip())
        if with_ind is not None and ind <= with_ind:
            with_ind = None
        if m and m.group(4) == "with" and with_ind is None:
            if m.group(5):  # flow style, an anchor or alias: not read
                return None
            with_ind = ind
            continue
        if with_ind is None or not m:
            continue
        key = m.group(2) if m.group(2) is not None else m.group(3) if m.group(3) is not None else m.group(4)
        if key == "<<":
            return None
        if key in WF_LIMITS:
            out[key] = _value(m.group(5)) if m.group(5) else UNSURE  # none on the line: a block scalar or a map
    return out


def _workflow_texts(repo, sha):
    """{path: text} of the workflow files at sha, read in one git call; none when git cannot list them"""
    try:
        names = gitio.git(repo, "ls-tree", "-r", "-z", "--name-only", sha, WORKFLOWS).split("\0")
    except gitio.Die:
        return {}
    found = gitio.files_at(repo, sha, [p for p in names if p.endswith((".yml", ".yaml"))])
    return {p: (raw or b"").decode(errors="replace") for p, raw in found.items()}


def _loosened_jobs(p, b, h, bl, hl, closed):
    """[item] of each limit a caller job of the workflow p loosens (b, h: its two texts; bl, hl: their caller_limits,
    of the same jobs), or closed when a value that changed is not a whole number."""
    mine = []
    for job in sorted(bl):
        bj, hj = bl[job], hl[job]
        for key in WF_LIMITS:
            bv, hv = bj.get(key, LIMITS[key][1]), hj.get(key, LIMITS[key][1])
            if bv is UNSURE or hv is UNSURE:
                if (bv is UNSURE) != (hv is UNSURE) or _raw_differs(b, h, key):
                    return closed
                continue
            way = LIMITS[key][0]
            if (hv < bv) if way == "lower" else (hv > bv):
                mine.append(f"`{key}` {bv} -> {hv} in {p}, job `{job}`")
    return mine


def _workflow_items(repo, mb, head):
    """[(workflow path, [item])]: the loosened caller limits of mb..head, fail closed. Only workflow files that differ between the two sides and
    mention mech-review.yml on either side are read; per job, a limit missing on a side reads its default. A file the
    reader cannot read with certainty, a file or caller job with no partner on the other side, or a changed value that
    is not a whole number: one item naming the file (a person compares it)."""
    b_files, h_files = _workflow_texts(repo, mb), _workflow_texts(repo, head)
    out = []
    for p in sorted(set(b_files) | set(h_files)):
        b, h = b_files.get(p), h_files.get(p)
        if b == h or "mech-review.yml" not in (b or "") + (h or ""):
            continue
        closed = [f"{WF_CLOSED}: {p}"]
        bl = caller_limits(b) if b is not None else {}
        hl = caller_limits(h) if h is not None else {}
        if bl is None or hl is None:
            out.append((p, closed))
            continue
        if b is None or h is None or set(bl) != set(hl):  # no partner: compare nothing, unless no limit is set at all
            if any([*bl.values(), *hl.values()]):
                out.append((p, closed))
            continue
        mine = _loosened_jobs(p, b, h, bl, hl, closed)
        if mine:
            out.append((p, mine))
    return out


ACCEPTED = ".ekit/r0-accepted.json"  # the tests a person accepted with no recognised assert (#21), per stack
ACCEPTED_SHAPE = '{"assert-density": {"<stack>": ["<path>::<test>", ...]}}'


def accepted(raw):
    """({stack: [`path::test`]} of the accepted list's bytes ({} for none), None) or (None, why it does not read). JSON
    nesting is limited by the engine (mutation_tool.MAX_JSON_DEPTH), never by the interpreter's recursion."""
    if raw is None:
        return {}, None
    try:
        text = raw.decode("utf-8")
        if mutation_tool._too_deep(text):
            return None, f"nested too deep (more than {mutation_tool.MAX_JSON_DEPTH} levels)"
        doc = json.loads(text)
    except (UnicodeDecodeError, ValueError) as e:
        return None, f"not JSON: {e}"
    table = doc.get("assert-density") if isinstance(doc, dict) else None
    if not isinstance(table, dict) or not all(
            isinstance(v, list) and all(isinstance(n, str) for n in v) for v in table.values()):
        return None, f"want {ACCEPTED_SHAPE}"
    return {k: list(v) for k, v in table.items()}, None


def _accepted_items(repo, mb, head):
    """[item] for each name the PR adds to the accepted list (accepting is a person's call); one item when the head's
    list does not read."""
    b_raw, h_raw = _blob(repo, mb, ACCEPTED), _blob(repo, head, ACCEPTED)
    if b_raw == h_raw:
        return []
    h, why = accepted(h_raw)
    if h is None:
        return [f"{ACCEPTED} changed and does not read (want {ACCEPTED_SHAPE}): {why}"]
    b = accepted(b_raw)[0] or {}
    return [f"`assert-density.{stack}` accepts `{n}` in {ACCEPTED}" for stack in sorted(h)
            for n in dict.fromkeys(h[stack]) if n not in b.get(stack, [])]


def _raw_differs(b, h, key):
    """True when the lines naming key differ between the two texts (an UNSURE value that changed)."""
    pick = lambda t: [ln.strip() for ln in t.splitlines() if re.match(rf"""\s*["']?{re.escape(key)}["']?\s*:""", ln)]
    return pick(b) != pick(h)


# an editing rule's reason, named in the R0 check's note (#139)
LIMIT, OS, TOOL = "a limit loosened", "a target OS changed", "a mutation tool added, removed or swapped"
LOAD, LEFT = "an adapter file does not load", "a stack entry left its folder to one "
WF_CLOSED = "workflow limits changed and could not be compared"


def editing(repo, mb, head, adapter_paths=()):
    """The editing rules: [one needs-human entry] when mb..head loosens a limit, changes a target OS or changes an
    adapter file's [mutation.tool] (#19: R3 then runs another tool, or none), else []. Read
    where they are defined: the plan (`ignore`; every stack, each head entry compared with its twin in its folder
    (_twins), its target-os and its adapter's, each side's adapter read through that side's plan, so a new adapter
    file or a renamed stack is still compared; a file missing on one side reads the defaults), each adapter file's [limits] (one that does not load at head is named),
    adapter_paths (compared as is), and the max-mutants and mutation-budget inputs of every workflow that calls
    mech-review.yml. Without tomllib (python < 3.11) a changed plan or adapter file is the entry: never passed silently."""
    items, files, why = [], [], []

    def add(new, path, reason):  # reason: what the R0 check's note names (#139)
        items.extend(new)
        if new:
            files.append(path)
            why.append(reason)

    if importlib.util.find_spec("tomllib") is None:  # the plan and adapter files are TOML
        changed = [p for p in [PLAN, *adapter_paths] if _blob(repo, mb, p) != _blob(repo, head, p)]
        add([f"{p} changed and cannot be read here (needs python 3.11+ for TOML)" for p in changed], PLAN,
            "a plan or adapter file changed and cannot be read here")
    else:
        plans = {side: _toml(_blob(repo, sha, PLAN)) for side, sha in (("base", mb), ("head", head))}
        if plans["base"] is not None and plans["head"] is not None:
            b_ign = [_norm(x) for x in plans["base"].get("ignore") or [] if isinstance(x, str)]
            add([f"`ignore` gains `{g}` in {PLAN}" for g in dict.fromkeys(
                _norm(x) for x in plans["head"].get("ignore") or [] if isinstance(x, str)) if g not in b_ign], PLAN,
                "the plan ignores a new path")
        # a side with no plan reads its adapter files at the other side's plan paths: a deleted plan hides nothing
        entries = {side: [st for st in (plans[side] or plans[other] or {}).get("stack") or [] if isinstance(st, dict)]
                   for side, other in (("base", "head"), ("head", "base"))}
        bf, hf = _by_folder(repo, mb, entries["base"]), _by_folder(repo, head, entries["head"])
        seen = set()  # one item once: a head entry compared with several base entries may give the same one twice

        def once(new, path, reason):
            add([x for x in new if not (x in seen or seen.add(x))], path, reason)

        for folder in sorted(hf):
            # a folder with one entry on each side keeps the plain wording; with more, each finding names its entry
            several = len(hf[folder]) > 1 or len(bf.get(folder, [])) > 1
            for hst, (h_os, h_lim, h_path, h_err, h_tool) in hf[folder]:
                stack = f"stack `{hst.get('name')}`" if several else "stack"
                shown = h_path or hst.get("adapter")  # a built-in has no file: its name
                if h_err:
                    once([f"the adapter file of the {stack} in folder `{folder}` does not load: {h_err}"], h_path,
                         LOAD)
                for bst, (b_os, b_lim, _, _, b_tool) in _twins(hst, bf.get(folder, [])):
                    bo, ho = bst.get("target-os") or b_os, hst.get("target-os") or h_os
                    if bo != ho:
                        where = PLAN if bst.get("target-os") != hst.get("target-os") or not h_path else h_path
                        once([f"{stack} in folder `{folder}` target-os {bo} -> {ho} in {where}"], where, OS)
                    once(_looser(b_lim, h_lim, "limits.", f"for the {stack} in folder `{folder}` ({shown})"),
                         h_path or PLAN, LIMIT)
                    swap = _ref(bst.get("adapter")) != _ref(hst.get("adapter"))  # no twin: another entry in its place
                    if _tool_differs(b_tool, h_tool, swap) and not h_err:  # R3's tool: a person's call (#19, #136)
                        once([f"[mutation.tool] of the {stack} in folder `{folder}` changed ({shown})"], h_path or PLAN,
                             TOOL)  # a swap to another tool: TOOL's `swapped`; a same-tool swap gives none
        # a removal is judged like an edit: a base entry that leaves a folder where head entries stay is compared with
        # each of them, so dropping the entry that ran never moves the runner, loosens a limit or swaps the tool
        for folder in sorted(bf):
            for bst, (b_os, b_lim, _, _, b_tool) in _departed(hf.get(folder, []), bf[folder]):
                for hst, (h_os, h_lim, h_path, h_err, h_tool) in hf[folder]:
                    gone, stack = bst.get("name"), f"stack `{hst.get('name')}`"
                    shown = h_path or hst.get("adapter")
                    bo, ho = bst.get("target-os") or b_os, hst.get("target-os") or h_os
                    if bo != ho:
                        once([f"stack `{gone}` leaves folder `{folder}`: {stack} target-os {bo} -> {ho} in {PLAN}"],
                             PLAN, LEFT + "on another target OS")
                    once(_looser(b_lim, h_lim, "limits.", f"for the {stack} in folder `{folder}` in place of `{gone}` "
                                                          f"({shown})"), h_path or PLAN, LEFT + "with a looser limit")
                    if _tool_differs(b_tool, h_tool, True) and not h_err:  # a same-tool swap needs no one (#136)
                        once([f"[mutation.tool] of the {stack} in folder `{folder}`, in place of `{gone}`, changed "
                              f"({shown})"], h_path or PLAN, LEFT + "with another mutation tool")
        for p in adapter_paths:
            b, h = _adapter_side(repo, mb, p), _adapter_side(repo, head, p)
            if h[3]:
                add([f"adapter file {p} does not load: {h[3]}"], p, LOAD)
            if b[0] != h[0]:
                add([f"adapter file {p} target-os {b[0]} -> {h[0]}"], p, OS)
            add(_looser(b[1], h[1], "limits.", f"in {p}"), p, LIMIT)
            if b[4] != h[4] and not h[3]:
                add([f"adapter file {p}: [mutation.tool] changed"], p, TOOL)
    for path, wf in _workflow_items(repo, mb, head):
        add(wf, path, "a caller workflow's limits changed and could not be compared"
            if wf[0].startswith(WF_CLOSED) else "a caller workflow's limit loosened")
    add(_accepted_items(repo, mb, head), ACCEPTED, "an assert-less test accepted")
    if not items:
        return []
    return [dict(entry("R0", files[0] if files else PLAN, 0, "loosened:" + "\0".join(items), "needs-human", "fail",
                  "a person decides: " + "; ".join(items),
                  "a looser limit, a new target OS, a changed mutation tool or an accepted assert-less test is a "
                  "person's call: move it to a PR of its own for them to approve "
                  "(a tighter limit needs no one)", "loosening a check's limit or moving its runner to pass the gate"),
                 _why=list(dict.fromkeys(why)))]


def reasons(entry_):
    """the reasons an editing-rules entry (editing) fired, each once in the order found: the R0 check's note (#139).
    Reading them leaves the entry as it is; report.finalize leaves them out of the entry it prints."""
    return list(entry_.get("_why", []))


ORDER = ("fail", "n/a", "unproven", "pass", "skipped")  # the worst status first: what a combined R0 reads


def combine(parts):
    """one R0 check from the checks of its halves and parts (#21: the static half from `r0`, the runtime half's run
    part from `red`, its R3 control from `mutants`), each kept whole under `parts`: the worst status (ORDER), the notes
    joined, and a failed part's blocks and cause carried. One part is returned as it is; skipped ones are left out."""
    got = [p for p in parts if isinstance(p, dict) and p.get("status") != "skipped"]
    if not got:
        return next((p for p in parts if isinstance(p, dict)), {"status": "skipped", "note": "not run"})
    if len(got) == 1:
        return got[0]
    return _worst(got)


def _worst(got):
    """the R0 check combine makes of two parts or more."""
    status = min((p.get("status") for p in got), key=lambda s: ORDER.index(s) if s in ORDER else 0)
    out = {"status": status, "note": "; ".join(p.get("note", "") for p in got), "parts": got}
    failed = [p for p in got if p.get("status") == "fail" and p.get("blocks")]
    if failed:
        out["blocks"] = sorted({c for p in failed for c in p["blocks"]})
        out["cause"] = "; ".join(p.get("cause", p.get("note", "")) for p in failed)
    return out


def blocked(check, checks):
    """{name: n/a check} for each check in checks ({name: check}) a failed half blocks, its cause named and its own
    result kept under `before`; {} when the half did not fail. A check that did not run (skipped) stays as it is."""
    if check.get("status") != "fail" or not check.get("blocks"):
        return {}
    cause = check.get("cause", check.get("note", ""))
    return {c: {"status": "n/a", "note": f"blocked: R0 failed ({cause})", "before": checks[c]}
            for c in check["blocks"] if c in checks and checks[c].get("status") != "skipped"}


def mark(entries, stop):
    """entries with each one of a blocked check marked `blocked: R0`. Nothing is left out: a blocked check's entries
    still count, so waiving R0 never passes them (each needs its own waiver), and the person deciding sees them all."""
    return [dict(e, blocked="R0") if e.get("check") in stop else e for e in entries]
