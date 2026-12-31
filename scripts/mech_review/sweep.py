"""The scheduled R3 sweep on main (#132): mutmut over the production files a glob names (ekit: `scripts/**`) at one
commit, a bounded batch per run of the mutants no run has tested yet, riskiest first (mutants.py_order). Python only.

The record (--record-in, --record-out): what earlier runs tested, so the next run picks other mutants. Each mutant is
keyed by its file, its mutmut name and a hash of the text of the function it sits in at that commit (function_key):
an edited function gets new keys and is tested again; an edit elsewhere in the file keeps them. The engine reads the
previous record from a path and writes the new one to a path; the workflow keeps the file between runs.
"""
import argparse
import ast
import hashlib
import json
import os
import shlex
import sys
import time
from urllib.parse import quote

from . import gitio, mutants, mutmut_apply, red
from .globs import any_glob
from .scan import PYTHON, source_lines
from .stack import ADAPTERS

FORMAT = 1  # the record's format
VERDICTS = ("caught", "missed", "other")  # what the record holds for a tested mutant


def empty_record():
    return {"format": FORMAT, "tested": {}, "reported": []}


def _strs(x):
    return isinstance(x, list) and all(isinstance(v, str) for v in x)


def load_record(path):
    """(record, why not read): an empty record when there is no path or no file there (why None), or when the file is
    not a record of this format: tested a {key: verdict} table, reported and retry lists of keys (why says so: the run
    starts over, it does not stop)."""
    if not path:
        return empty_record(), None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return empty_record(), None
    except (OSError, ValueError) as e:
        return empty_record(), f"record {path} unreadable ({type(e).__name__}): starting over"
    if not (isinstance(doc, dict) and doc.get("format") == FORMAT and not isinstance(doc.get("format"), bool)
            and isinstance(doc.get("tested"), dict)
            and all(isinstance(k, str) and v in VERDICTS for k, v in doc["tested"].items())
            and _strs(doc.get("reported", [])) and _strs(doc.get("retry", []))):
        return empty_record(), f"record {path} is not a format-{FORMAT} record: starting over"
    record = {"format": FORMAT, "tested": dict(doc["tested"]), "reported": list(doc.get("reported", []))}
    if doc.get("retry"):  # absent: no survivor waits for a retry
        record["retry"] = list(doc["retry"])
    return record, None


DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _defs(node, name, kinds):
    """the definitions named name of kinds in node's own scope: inside if/try/with/match blocks, never inside another
    function or class."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, DEFS):
            if isinstance(child, kinds) and child.name == name:
                yield child
        else:
            yield from _defs(child, name, kinds)


def function_text(src, name):
    """the text the record keys a mutant of mutmut's name by: every definition of its function (a method inside its
    class chain) in src, each from its first decorator to its last line (ast: a column-0 line inside the body, a string
    or a comment, is the function's too), joined. The whole file when src does not parse here (a syntax this python
    lacks, an expression too deep for its parser), the name is not a form
    mutmut writes: an edit anywhere in the file then tests the mutant again (safe, never a stale key). None when the
    file parses and defines no such function: the mutant gets no key (mutmut named what is not there)."""
    scope = mutants.mutant_scope(name)
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # too deep for the parser: as a file that does not parse
        tree = None
    if scope is None or tree is None:
        return src
    chain, fn = scope
    owners = [tree]
    for cls in chain:
        owners = [c for o in owners for c in _defs(o, cls, ast.ClassDef)]
    found = [f for o in owners for f in _defs(o, fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not found:
        return None
    lines = source_lines(src, PYTHON)
    spans = [(min([f.lineno] + [d.lineno for d in f.decorator_list]), f.end_lineno) for f in found]
    return "\n\n".join("\n".join(lines[a - 1:b]) for a, b in spans)


def function_key(file, name, src):
    """the record's key of a mutant: its repo file, its mutmut name and a hash of its function's text in src (the
    file at the swept commit; function_text). None when the file defines no such function."""
    text = function_text(src, name)
    if text is None:
        return None
    return f"{file}::{name}::{hashlib.sha256(text.encode('utf-8', 'surrogateescape')).hexdigest()[:16]}"


def key_file(key):
    return key.split("::", 1)[0]


def pick(ordered, keys, record, max_mutants, only=None, classes=None):
    """the batch: the first max_mutants of ordered (riskiest first) whose key the record holds no verdict for. A
    survivor an earlier run left unconfirmed (the record's retry) goes after the untested mutants of its own risk class
    (classes: name -> class; none: the order as it is), so survivors whose retry the budget keeps cutting cannot hold
    the batch. With only (a mutant name, the issue's reproduce command), that mutant alone, whatever the record holds."""
    if only is not None:
        return [n for n in ordered if n == only]
    retry = set(record.get("retry", ()))
    left = [n for n in ordered if keys[n] not in record["tested"]]
    if classes is not None:
        left.sort(key=lambda n: (classes[n], keys[n] in retry))  # stable: the risk order within each part
    return left[:max_mutants]


def prod_files(repo, head, adapter, paths, test_globs, project_dir):
    """the production files of the stack at head that a --paths glob names, under the project dir, sorted."""
    out = gitio.git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", head).split("\0")
    return sorted(p for p in out if p and any_glob(p, paths) and mutants._under(p, project_dir)
                  and adapter.classify(p, test_globs) == "prod")


def run(repo, head, paths, test_globs, project_dir, record, max_mutants, budget_min, cmd=None, runner=None,
        only=None):
    """one sweep at head. Returns the result: {status (ok, or n/a or fail: nothing tested, the record as it was), note,
    head, verdicts (each mutant tested: mutant, file, line (a missed one's), desc, verdict, key), unconfirmed (the
    survivors the whole suite did not confirm (_confirm), or every survivor of a run the budget cut: not recorded as
    tested, so a later run tries them again), issues (empty here: issue_actions), by_risk ({class: {tested, total}}
    over every placed mutant of the swept files, tested from the new record), record (the new one: _next_record)}.
    A verdict: caught (by mutmut's tests, or by the whole suite), missed (confirmed: the whole suite ran with it in
    place and passed), other (mutmut's timeout, suspicious, segfault, or a mutant that hangs the whole suite). On a
    run the budget cut, an `other` from mutmut is not recorded either: a worker killed mid-test reads that way."""
    adapter = ADAPTERS["python"]()
    cmd = cmd or mutants.Mutmut.default_cmd
    runner = runner or mutants.default_runner()
    budget = None if budget_min is None else budget_min * 60
    files = prod_files(repo, head, adapter, paths, test_globs, project_dir)
    result = {"status": "ok", "note": "", "head": head, "verdicts": [], "unconfirmed": [], "issues": [],
              "by_risk": {}, "record": record}
    if not files:
        result["note"] = "no production file matches --paths"
        return result
    rv = gitio.Review(repo, head, head, adapter, test_globs, project_dir)
    crate_paths = [mutants._crate_path(project_dir, f) for f in files]
    with red.worktree(repo, head) as wt:
        crate, bad = mutants.crate_check(rv, wt)
        if bad:
            return dict(result, status=bad[0]["status"], note=bad[0]["note"])
        if not mutants._write_config(crate, crate_paths,
                                     lambda sources: mutants.also_copy(repo, head, project_dir, sources)):
            return dict(result, status="n/a", note="the repo already configures mutmut ([tool.mutmut]): not overridden")
        rc, version = runner(shlex.split(cmd) + ["--version"], crate, mutants.PROBE_TIMEOUT)
        if rc != 0 or not version.startswith("mutmut, version"):
            return dict(result, status="n/a", note=f"mutmut not installed: `{cmd}` not runnable")
        t0 = time.monotonic()
        base = shlex.split(cmd)
        sources = {f: mutants._read(os.path.join(crate, mutants._crate_path(project_dir, f))) for f in files}
        rc, text = runner(base + ["run", mutants.LIST_ONLY], crate, budget)
        stop = mutants._run_stopped(rc, text, (mutants.EARLY, mutants.NO_MATCH))
        if stop:
            return dict(result, status=stop[0]["status"], note=stop[0]["note"])
        if rc == "timeout":
            return dict(result, status="n/a", note="budget hit before mutmut listed the mutants: nothing tested")
        rrc, rtext = mutants.results(runner, base, crate, crate_paths, version)
        if rrc != 0:
            return dict(result, status="n/a", note=f"mutmut results failed: {mutants._first_line(rtext)}")
        ranks = mutants.MutantFiles(crate, crate_paths)
        listed = [n for n, _ in mutants.parse_results(rtext)]
        keys = {}
        for n in listed:
            got = ranks.change(n)  # None: mutmut's own files do not place it (no .meta, an unknown name form)
            if got:
                file = mutants._repo_path(project_dir, got[0])
                k = function_key(file, n, sources.get(file) or "")
                if k:
                    keys[n] = k
        if listed and not keys:
            return dict(result, status="n/a", note=f"{len(listed)} mutants listed, none placed in a function (mutmut's "
                                                   "files under mutants/ do not name them): nothing tested")
        classes = {n: mutants.py_class(n, ranks) for n in keys}
        ordered = mutants.py_order(list(keys), ranks)
        batch = pick(ordered, keys, record, max_mutants, only, classes)
        statuses, cut = {}, False
        if batch:
            left = None if budget is None else max(1.0, budget - (time.monotonic() - t0))
            rc, text = runner(base + ["run"] + [mutants._glob_escape(n) for n in batch], crate, left)
            stop = mutants._run_stopped(rc, text, (mutants.EARLY,))
            if stop:
                return dict(result, status=stop[0]["status"], note=stop[0]["note"])
            cut, early = rc == "timeout", mutants.EARLY in text
            rrc, rtext = mutants.results(runner, base, crate, crate_paths, version)
            if rrc != 0:
                return dict(result, status="n/a", note=f"mutmut results failed: {mutants._first_line(rtext)}")
            statuses = {n: mutants._kind(s, early) for n, s in mutants.parse_results(rtext)}
        verdicts, found = [], []
        for n in batch:
            kind = statuses.get(n, "untested")
            if kind == "untested" or (cut and kind == "other"):
                continue  # a run the budget cut: a timeout or an interrupted worker says nothing yet; tried again
            path, offset, removed, added = ranks.change(n)
            v = {"mutant": n, "file": mutants._repo_path(project_dir, path), "line": None,
                 "desc": f"{removed} -> {added}", "verdict": kind, "key": keys[n]}
            verdicts.append(v)
            if kind == "missed":
                src = sources.get(v["file"])
                v["line"] = mutants.line_at(src, n, offset, removed) or mutants.locate(src, n, removed)
                found.append((n, v["file"], v["line"], v["desc"], statuses[n]))
        outcome = {}  # a survivor's verdict after the whole suite; none on a cut run: each one unconfirmed
        if found and not cut:
            # #131's tiers: a module's own test files first (no PR on main: no changed test files), then the whole suite
            runner = mutmut_apply.writing(runner, base, crate, crate_paths, version)
            outcome, why = _confirm(runner, base, crate, project_dir, found,
                                    lambda: None if budget is None else budget - (time.monotonic() - t0),
                                    mutants.targeted_tests(rv, wt, files),
                                    mutants.py_order([f[0] for f in found], ranks), mutants.suite_seconds(crate))
            if why:
                result["note"] = why
        for v in verdicts:
            if v["verdict"] == "missed":
                v["verdict"], why = outcome.get(v["mutant"], ("unconfirmed", CUT_RUN))
                if why:
                    v["why"] = why
        result["verdicts"] = [v for v in verdicts if v["verdict"] != "unconfirmed"]
        result["unconfirmed"] = [v for v in verdicts if v["verdict"] == "unconfirmed"]
        result["record"] = _next_record(record, keys, result["verdicts"], result["unconfirmed"])
        # how much of each risk class is tested so far (#122's classes): every placed mutant of the swept files counts
        tested = result["record"]["tested"]
        result["by_risk"] = mutants.by_risk(list(classes.values()), [c for n, c in classes.items() if keys[n] in tested])
    return result


def _retried(name, rcs, state, red):
    """_confirm's (verdict, why unconfirmed or None) of one survivor. rcs: the exits of the test runs with it in place;
    state: what retry_survivors said; red: the whole suite fails on the unmutated tree"""
    if name in state["passed"]:
        return "missed", None
    if any(isinstance(rc, int) and not isinstance(rc, bool) and rc != 0 for rc in rcs):
        return "caught", None
    if name in state["why"]:
        return "unconfirmed", state["why"][name][1]
    if red:
        return "unconfirmed", RED_SUITE
    if rcs and rcs[-1] == "timeout":
        return "other", None
    return "unconfirmed", NOT_APPLIED


def _confirm(runner, base, crate, project_dir, found, left, targets=None, order=None, suite_s=None):
    """({survivor name: (verdict, why unconfirmed or None)}, the run's note or None) from R3's survivor retry
    (mutants.retry_survivors, #131: the module's targeted tests, then the whole suite), read from what it returns and
    from the runs it makes (each `mutmut apply` and the test run after it): missed only when the whole suite ran with
    the mutant in place and passed (its `passed`); caught when a run with it in place failed; other when the whole
    suite hung on it; unconfirmed for the rest: a retry the budget did not reach, cut short or left no room for (the
    reason retry_survivors gives), an apply that failed or wrote nothing, a whole suite that fails on the unmutated
    tree. An unconfirmed survivor opens no issue and is tried again."""
    after, clean, at = {}, [], [None]  # each applied mutant's test runs' exits; the whole suite's clean run; the applied

    def watch(argv, cwd, timeout):
        rc, text = runner(argv, cwd, timeout)
        if argv[:len(base) + 1] == base + ["apply"]:
            at[0] = argv[len(base) + 1] if rc == 0 else None
        elif argv[:len(mutants.SUITE)] == mutants.SUITE:  # the whole suite, or it on a targeted set of test files
            if at[0] is not None:
                after.setdefault(at[0], []).append(rc)
            elif argv == mutants.SUITE:
                clean.append(rc)
            at[0] = None
        return rc, text
    watch.real = None  # its runs are read one after the other: none at once
    _, state = mutants.retry_survivors(watch, base, crate, project_dir, found, left, targets, order, suite_s)
    red = any(rc not in (0, "timeout") for rc in clean)
    out = {}
    for name, *_ in found:
        out[name] = _retried(name, after.get(name, []), state, red)
    waiting = sum(1 for v, _ in out.values() if v == "unconfirmed")
    why = None
    if red:
        why = f"the whole suite fails on the unmutated tree (exit {clean[0]}): {waiting} survivor(s) unconfirmed"
    elif clean == ["timeout"]:
        why = f"the whole suite's clean run hit the budget: {waiting} survivor(s) unconfirmed"
    elif waiting > len(state["unreached"]):
        why = (f"{waiting - len(state['unreached'])} survivor(s) unconfirmed: the whole suite did not run with them in "
               "place (mutmut apply failed or wrote nothing)")
    return out, why


# why a survivor is unconfirmed, as the summary lists it
CUT_RUN = "the budget ended mutmut's run before the whole suite could try it"
RED_SUITE = "the whole suite fails on the unmutated tree"
NOT_APPLIED = "mutmut apply failed or wrote nothing"


def _next_record(record, keys, verdicts, unconfirmed):
    """the record after a run: its verdicts added; the keys of a file whose mutants this run placed (keys: name -> key)
    kept only when still listed (a changed function, a mutant gone); the keys of a file it placed none of kept as they
    are (a listing that could not place them says nothing about them); retry: the unconfirmed survivors not tested
    since, for pick's order."""
    current, placed = set(keys.values()), {key_file(k) for k in keys.values()}

    def keep(k):
        return k in current or key_file(k) not in placed
    tested = {k: v for k, v in record["tested"].items() if keep(k)}
    tested.update((v["key"], v["verdict"]) for v in verdicts)
    retry = {k for k in record.get("retry", ()) if keep(k) and k not in tested} | {v["key"] for v in unconfirmed}
    out = {"format": FORMAT, "tested": tested, "reported": sorted(k for k in record["reported"] if keep(k))}
    if retry:
        out["retry"] = sorted(retry)
    return out


LABEL = "mech-sweep"  # the label of every issue the sweep opens; the workflow lists the open ones by it


def _plain(text):
    """a path, desc or key as it goes into an issue body: on one line, and with no HTML comment opener or closer, so it
    can never read as a marker or hide the text after it."""
    return " ".join(str(text).splitlines()).replace("<!--", "<!- -").replace("-->", "- ->")


def code(text):
    """text as a markdown code span: a fence one backtick longer than its longest run of backticks, padded when longer
    than one."""
    text = _plain(text)
    longest, cur = 0, 0
    for ch in text:
        cur = cur + 1 if ch == "`" else 0
        longest = max(longest, cur)
    if not longest:
        return f"`{text}`"
    fence = "`" * (longest + 1)
    return f"{fence} {text} {fence}"


def _marker_text(text):
    """text as a marker holds it: percent-encoded (UTF-8) but for letters, digits and `/-_.~:`, so every two texts
    give two markers, and none holds `<!--`, `-->`, a space or a line break."""
    return quote(str(text).encode("utf-8", "surrogateescape"), safe="/-_.~:")


def file_marker(file):
    """the marker line opening the body of the issue of one file: a later run finds that issue by it."""
    return f"<!-- mech-sweep file: {_marker_text(file)} -->"


def mutant_marker(key):
    """the marker line of one reported mutant (its record key), in the issue body or comment that names it."""
    return f"<!-- mech-sweep mutant: {_marker_text(key)} -->"


def _lines(text):
    return {ln.strip() for ln in text.splitlines()}


def load_open_issues(path):
    """[(number, texts)] of the open issues the workflow fetched: a JSON list of {number, body, comments: [body]}
    (comments optional; GitHub's issue objects read as they are). No path: none. A number must be a whole number >= 1."""
    if not path:
        return []
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, list):
        raise ValueError(f"{path}: want a JSON list of issues")
    out = []
    for i in doc:
        number = i.get("number") if isinstance(i, dict) else None
        if not (isinstance(number, int) and not isinstance(number, bool) and number >= 1):
            raise ValueError(f"{path}: an issue without a number >= 1")
        comments = i.get("comments") if isinstance(i.get("comments"), list) else []  # GitHub's own: a count
        texts = [i.get("body")] + [c.get("body") if isinstance(c, dict) else c for c in comments]
        out.append((number, [t if isinstance(t, str) else "" for t in texts]))
    return out


def _item(v, head, repro):
    return (f"- {code(v['file'] + ':' + str(v['line']))}: {code(v['desc'])} (mutant {code(v['mutant'])})\n"
            f"  reproduce: {code(repro(v, head))}\n  {mutant_marker(v['key'])}")


def _said(open_issues):
    """every line of the open issues' bodies and comments."""
    return set().union(*(_lines(t) for _, texts in open_issues for t in texts))


def issue_actions(result, open_issues, repro):
    """the issue actions of a run's confirmed MISSED mutants, one per file: a comment on the open issue whose body has
    the file's marker as a line, else a new issue. A mutant the record has reported, or whose marker an open issue or
    comment has as a line, is never named again. Each action lists the record keys it reports (keys: the workflow takes
    them out of the record when the action cannot be posted); a comment carries the issue to open in its place
    (fallback: title, labels, body). Adds the named ones to the record's reported keys.
    repro(verdict, head) -> the command."""
    seen = _said(open_issues)
    reported = set(result["record"]["reported"])
    new = [v for v in result["verdicts"] if v["verdict"] == "missed" and v["key"] not in reported
           and mutant_marker(v["key"]) not in seen]
    actions = []
    head = result["head"][:12]
    for file in sorted({v["file"] for v in new}):
        mine = [v for v in new if v["file"] == file]
        items = "\n".join(_item(v, result["head"], repro) for v in mine)
        number = next((n for n, texts in open_issues if file_marker(file) in _lines(texts[0])), None)
        keys = [v["key"] for v in mine]
        create = {"title": f"mech-sweep: mutants no test kills in {_plain(file)}", "labels": [LABEL],
                  "body": f"{file_marker(file)}\nThe scheduled mutation sweep (#132) found mutants of {code(file)} that "
                          f"no test kills, the whole suite included, at {head}.\n\n{items}\n\n"
                          f"For each one, add an assert that fails for it.{mutants.HOW}\n"}
        if number is not None:  # fallback: the new issue to open when the comment cannot be posted (a locked issue)
            actions.append({"action": "comment", "issue": number, "file": file, "keys": keys, "fallback": create,
                            "body": f"More mutants of {code(file)} that no test kills, the whole suite included, at "
                                    f"{head}:\n\n{items}\n"})
        else:
            actions.append(dict({"action": "create", "file": file, "keys": keys}, **create))
    result["record"]["reported"] = sorted(reported | {v["key"] for v in new})
    result["issues"] = actions
    return result


def summary(result):
    """the run's summary (markdown, for the job summary): what it tested, the risk classes tested so far as
    tested/total, the issue actions, and each unconfirmed survivor (listed here only: no issue, tried again)."""
    v = [x["verdict"] for x in result["verdicts"]]
    lines = [f"## mech-sweep at {result['head'][:12]}", ""]
    if result["status"] != "ok" or result["note"]:
        lines += [f"{result['status']}: {result['note']}", ""]
    lines.append(f"{len(v)} tested this run: {v.count('caught')} caught, {v.count('missed')} missed, "
                 f"{len(v) - v.count('caught') - v.count('missed')} other (timeout, suspicious, hung the whole suite); "
                 f"{len(result['unconfirmed'])} unconfirmed survivor(s): untested, tried again next run")
    if result["by_risk"]:
        lines.append(f"tested so far by risk class, tested/total: {mutants.risk_text(result['by_risk'])}")
    acts = [a["action"] for a in result["issues"]]
    lines.append(f"issues: {acts.count('create')} to open, {acts.count('comment')} comment(s) on open ones")
    if result["unconfirmed"]:
        lines += ["", "unconfirmed survivors (no issue; tried again next run):"]
        lines += [f"- {code(str(x['file']) + ':' + str(x['line']))}: {code(x['desc'])} (mutant {code(x['mutant'])}): "
                  f"{_plain(x.get('why', ''))}" for x in result["unconfirmed"]]
    return "\n".join(lines) + "\n"


def repro_command(test_paths, project_dir):
    """repro(verdict, head): the sweep of that one mutant at the swept commit, as a person runs it from the repo root."""
    def repro(v, head):
        argv = ["python3", "-I", "scripts/mech-review.py", "sweep", "--repo", ".", "--head", head,
                "--paths", v["file"]]
        for g in test_paths:
            argv += ["--test-paths", g]
        if project_dir != ".":
            argv += ["--project-dir", project_dir]
        return " ".join(shlex.quote(a) for a in argv + ["--mutant", v["mutant"]])
    return repro


def main(argv, project_dir_arg, budget_arg, max_mutants_arg):
    p = argparse.ArgumentParser(prog="mech-review.py sweep",
                                description="the scheduled R3 sweep (#132, python): mutmut over the production files "
                                            "--paths names at --head, a batch of the mutants no run has tested yet, "
                                            "riskiest first. Prints the result JSON")
    p.add_argument("--repo", default=".", help="git repo (default .)")
    p.add_argument("--head", default="HEAD", help="the commit swept (default HEAD)")
    p.add_argument("--paths", action="append", required=True, metavar="GLOB",
                   help="production files to mutate (repo-root glob, repeatable), e.g. 'scripts/**'")
    p.add_argument("--test-paths", action="append", default=[], metavar="GLOB", help="test file glob, repeatable")
    p.add_argument("--project-dir", type=project_dir_arg, default=".", metavar="DIR",
                   help="the python project's dir under the repo root (default .): mutmut runs there")
    p.add_argument("--record-in", metavar="FILE", help="the record an earlier run wrote (none or missing: empty)")
    p.add_argument("--record-out", metavar="FILE", help="where this run writes the record")
    p.add_argument("--max-mutants", type=max_mutants_arg, default=40, metavar="N",
                   help="the most mutants this run tests (default 40)")
    p.add_argument("--mutation-budget", type=budget_arg, default=60.0, metavar="MIN",
                   help="the run's time budget in minutes (default 60)")
    p.add_argument("--mutants-cmd", metavar="CMD", help="mutmut's command (default mutmut)")
    p.add_argument("--open-issues", metavar="FILE",
                   help="the open issues labelled mech-sweep, a JSON list of {number, body, comments: [body]}: a missed "
                        "mutant of a file with one is a comment on it, and a mutant one names is not named again")
    p.add_argument("--mutant", metavar="NAME", help="test this one mutant (mutmut's name), whatever the record holds: "
                                                    "the reproduce command of an issue")
    args = p.parse_args(argv)
    try:
        head = gitio.resolve(args.repo, args.head)
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    try:
        open_issues = load_open_issues(args.open_issues)
    except (OSError, ValueError) as e:
        print(f"mech-review: sweep: --open-issues: {e}", file=sys.stderr)
        return 2
    record, why = load_record(args.record_in)
    if why:
        print(f"mech-review: sweep: {why}", file=sys.stderr)
    result = run(args.repo, head, args.paths, args.test_paths, args.project_dir, record, args.max_mutants,
                 args.mutation_budget, args.mutants_cmd, only=args.mutant)
    if why:
        result["note"] = "; ".join(x for x in (why, result["note"]) if x)
    result = issue_actions(result, open_issues, repro_command(args.test_paths, args.project_dir))
    result["summary"] = summary(result)
    if args.record_out:
        with open(args.record_out, "w", encoding="utf-8") as f:
            json.dump(result["record"], f, indent=1, sort_keys=True)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "ok" else 1
