"""The scheduled R3 sweep on main (#132): mutmut over the production files a glob names (ekit: `scripts/**`) at one
commit, a bounded batch per run of the mutants no run has tested yet, riskiest first (mutants.py_order). Python only.

The record (--record-in, --record-out): what earlier runs tested, so the next run picks other mutants. Each mutant is
keyed by its file, its mutmut name and a hash of the text of the function it sits in at that commit (function_key):
an edited function gets new keys and is tested again; an edit elsewhere in the file keeps them. The engine reads the
previous record from a path and writes the new one to a path; the workflow keeps the file between runs.
"""
import argparse
import hashlib
import json
import os
import shlex
import sys
import time

from . import gitio, mutants, red
from .globs import any_glob
from .stack import ADAPTERS

FORMAT = 1  # the record's format


def empty_record():
    return {"format": FORMAT, "tested": {}, "reported": []}


def load_record(path):
    """(record, why not read): an empty record when there is no path or no file there (why None), or when the file is
    not a record of this format (why says so: the run starts over, it does not stop)."""
    if not path:
        return empty_record(), None
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except FileNotFoundError:
        return empty_record(), None
    except (OSError, ValueError) as e:
        return empty_record(), f"record {path} unreadable ({type(e).__name__}): starting over"
    if not (isinstance(doc, dict) and doc.get("format") == FORMAT and isinstance(doc.get("tested"), dict)
            and isinstance(doc.get("reported", []), list)):
        return empty_record(), f"record {path} is not a format-{FORMAT} record: starting over"
    return {"format": FORMAT, "tested": dict(doc["tested"]), "reported": list(doc.get("reported", []))}, None


def function_key(file, name, src):
    """the record's key of a mutant: its repo file, its mutmut name and a hash of its function's text in src (the
    file at the swept commit). None when the name maps to no function in src."""
    span = mutants.scope_span(src, name)
    if span is None:
        return None
    text = "\n".join(src.split("\n")[span[0] - 1:span[1]])
    return f"{file}::{name}::{hashlib.sha256(text.encode('utf-8', 'surrogateescape')).hexdigest()[:16]}"


def pick(ordered, keys, record, max_mutants, only=None):
    """the batch: the first max_mutants of ordered (riskiest first) whose key the record holds no verdict for; with
    only (a mutant name, the issue's reproduce command), that mutant alone, whatever the record holds."""
    if only is not None:
        return [n for n in ordered if n == only]
    return [n for n in ordered if keys[n] not in record["tested"]][:max_mutants]


def prod_files(repo, head, adapter, paths, test_globs, project_dir):
    """the production files of the stack at head that a --paths glob names, under the project dir, sorted."""
    out = gitio.git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", head).split("\0")
    return sorted(p for p in out if p and any_glob(p, paths) and mutants._under(p, project_dir)
                  and adapter.classify(p, test_globs) == "prod")


def run(repo, head, paths, test_globs, project_dir, record, max_mutants, budget_min, cmd=None, runner=None,
        only=None):
    """one sweep at head. Returns the result: {status (ok, or n/a or fail: nothing tested, the record as it was), note,
    head, verdicts (each mutant tested: mutant, file, line (a missed one's), desc, verdict, key), unconfirmed (the
    survivors whose whole-suite retry the budget did not reach: not recorded, so a later run tries them again),
    issues (empty here: issue_actions), by_risk ({class: {tested, total}} over every mutant of the swept files, tested
    from the new record), record (the new one)}. A verdict: caught (by mutmut's tests, or by the whole suite, which a
    mutant that hangs it also counts as), missed (confirmed: the whole suite passes with it), other (mutmut's timeout,
    suspicious, segfault)."""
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
        rrc, rtext = runner(base + mutants.RESULTS, crate, mutants.PROBE_TIMEOUT)
        if rrc != 0:
            return dict(result, status="n/a", note=f"mutmut results failed: {mutants._first_line(rtext)}")
        ranks = mutants.MutantFiles(crate, crate_paths)
        keys = {}
        for n, _ in mutants.parse_results(rtext):
            got = ranks.change(n)
            if got:
                file = mutants._repo_path(project_dir, got[0])
                k = function_key(file, n, sources.get(file) or "")
                if k:
                    keys[n] = k
        ordered = mutants.py_order(list(keys), ranks)
        batch = pick(ordered, keys, record, max_mutants, only)
        statuses, cut = {}, False
        if batch:
            left = None if budget is None else max(1.0, budget - (time.monotonic() - t0))
            rc, text = runner(base + ["run"] + [mutants._glob_escape(n) for n in batch], crate, left)
            stop = mutants._run_stopped(rc, text, (mutants.EARLY,))
            if stop:
                return dict(result, status=stop[0]["status"], note=stop[0]["note"])
            cut, early = rc == "timeout", mutants.EARLY in text
            rrc, rtext = runner(base + mutants.RESULTS, crate, mutants.PROBE_TIMEOUT)
            if rrc != 0:
                return dict(result, status="n/a", note=f"mutmut results failed: {mutants._first_line(rtext)}")
            statuses = {n: mutants._kind(s, early) for n, s in mutants.parse_results(rtext)}
        verdicts, found = [], []
        for n in batch:
            kind = statuses.get(n, "untested")
            if kind == "untested":
                continue
            path, offset, removed, added = ranks.change(n)
            v = {"mutant": n, "file": mutants._repo_path(project_dir, path), "line": None,
                 "desc": f"{removed} -> {added}", "verdict": kind, "key": keys[n]}
            verdicts.append(v)
            if kind == "missed":
                src = sources.get(v["file"])
                v["line"] = mutants.line_at(src, n, offset, removed) or mutants.locate(src, n, removed)
                found.append((n, v["file"], v["line"], v["desc"], statuses[n]))
        # a survivor gets the whole suite once (mutants.whole_suite): one it fails is caught; one whose retry the
        # budget did not reach is an unconfirmed survivor, tried again by a later run
        if found and cut:
            missed, unreached = set(), {f[0] for f in found}
        elif found:
            missed, state = mutants.whole_suite(runner, base, crate, project_dir, found,
                                                lambda: None if budget is None else budget - (time.monotonic() - t0))
            missed, unreached = {f[0] for f in missed}, {f[0] for f in state["unreached"]}
        else:
            missed, unreached = set(), set()
        for v in verdicts:
            if v["verdict"] == "missed" and v["mutant"] not in missed:
                v["verdict"] = "unconfirmed" if v["mutant"] in unreached else "caught"
        current = set(keys.values())  # a key of a function that changed, or of a mutant gone, is dropped
        tested = {k: v for k, v in record["tested"].items() if k in current}
        tested.update((v["key"], v["verdict"]) for v in verdicts if v["verdict"] != "unconfirmed")
        result["verdicts"] = [v for v in verdicts if v["verdict"] != "unconfirmed"]
        result["unconfirmed"] = [v for v in verdicts if v["verdict"] == "unconfirmed"]
        # how much of each risk class is tested so far (#122's classes): every mutant of the swept files counts
        classes = {n: mutants.py_class(n, ranks) for n in keys}
        result["by_risk"] = mutants.by_risk(list(classes.values()), [c for n, c in classes.items() if keys[n] in tested])
        result["record"] = {"format": FORMAT, "tested": tested,
                            "reported": sorted(k for k in record["reported"] if k in current)}
    return result


LABEL = "mech-sweep"  # the label of every issue the sweep opens; the workflow lists the open ones by it


def file_marker(file):
    """the marker in the body of the issue of one file: a later run finds that issue by it."""
    return f"<!-- mech-sweep file: {file} -->"


def mutant_marker(key):
    """the marker of one reported mutant (its record key), in the issue body or comment that names it."""
    return f"<!-- mech-sweep mutant: {key} -->"


def load_open_issues(path):
    """[(number, texts)] of the open issues the workflow fetched: a JSON list of {number, body, comments: [body]}
    (comments optional; GitHub's issue objects read as they are). No path: none."""
    if not path:
        return []
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if not isinstance(doc, list):
        raise ValueError(f"{path}: want a JSON list of issues")
    out = []
    for i in doc:
        if not (isinstance(i, dict) and isinstance(i.get("number"), int)):
            raise ValueError(f"{path}: an issue without a number")
        comments = i.get("comments") if isinstance(i.get("comments"), list) else []  # GitHub's own: a count
        texts = [i.get("body")] + [c.get("body") if isinstance(c, dict) else c for c in comments]
        out.append((i["number"], [t if isinstance(t, str) else "" for t in texts]))
    return out


def _item(v, head, repro):
    return (f"- `{v['file']}:{v['line']}`: `{v['desc']}` (mutant `{v['mutant']}`)\n"
            f"  reproduce: `{repro(v, head)}`\n  {mutant_marker(v['key'])}")


def issue_actions(result, open_issues, repro):
    """the issue actions of a run's confirmed MISSED mutants, one per file: a comment on the open issue whose body holds
    the file's marker, else a new issue. A mutant the record has reported, or whose marker an open issue or comment
    holds, is never named again. Adds the named ones to the record's reported keys. repro(verdict, head) -> the
    command."""
    seen = {t for _, texts in open_issues for t in texts}
    reported = set(result["record"]["reported"])
    new = [v for v in result["verdicts"] if v["verdict"] == "missed" and v["key"] not in reported
           and not any(mutant_marker(v["key"]) in t for t in seen)]
    actions = []
    head = result["head"][:12]
    for file in sorted({v["file"] for v in new}):
        items = "\n".join(_item(v, result["head"], repro) for v in new if v["file"] == file)
        number = next((n for n, texts in open_issues if file_marker(file) in texts[0]), None)
        if number is not None:
            actions.append({"action": "comment", "issue": number, "file": file,
                            "body": f"More mutants of `{file}` that no test kills, the whole suite included, at "
                                    f"{head}:\n\n{items}\n"})
        else:
            actions.append({"action": "create", "file": file, "labels": [LABEL],
                            "title": f"mech-sweep: mutants no test kills in {file}",
                            "body": f"{file_marker(file)}\nThe scheduled mutation sweep (#132) found mutants of `{file}` "
                                    f"that no test kills, the whole suite included, at {head}.\n\n{items}\n\n"
                                    f"For each one, add an assert that fails for it.{mutants.HOW}\n"})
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
                 f"{len(v) - v.count('caught') - v.count('missed')} other (timeout, suspicious); "
                 f"{len(result['unconfirmed'])} unconfirmed survivor(s): untested, tried again next run")
    if result["by_risk"]:
        lines.append(f"tested so far by risk class, tested/total: {mutants.risk_text(result['by_risk'])}")
    acts = [a["action"] for a in result["issues"]]
    lines.append(f"issues: {acts.count('create')} to open, {acts.count('comment')} comment(s) on open ones")
    if result["unconfirmed"]:
        lines += ["", "unconfirmed survivors (the budget ended before the whole suite tried them):"]
        lines += [f"- `{x['file']}:{x['line']}`: `{x['desc']}` (mutant `{x['mutant']}`)" for x in result["unconfirmed"]]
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
    result = issue_actions(result, open_issues, repro_command(args.test_paths, args.project_dir))
    result["summary"] = summary(result)
    if args.record_out:
        with open(args.record_out, "w", encoding="utf-8") as f:
            json.dump(result["record"], f, indent=1, sort_keys=True)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "ok" else 1
