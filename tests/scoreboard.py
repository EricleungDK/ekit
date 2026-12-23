#!/usr/bin/env python3
"""scoreboard: what ekit's own process and its checks in a user's repo cost now, against the baseline rows of
.ekit/loop/log.tsv, and where the cost is. ekit's development only.

usage: python3 tests/scoreboard.py

  suite_s   seconds of `bash tests/run.sh` in the tests workflow's suite job, on main
  gate_min  minutes of a whole `scripts/ci-local.py`: from the log's own rows (nothing here runs it)
  user_s    seconds a user's pull request waits for ekit's checks on tests/samples.py's repos: from the log's rows too
  wait_min  minutes from a code PR's push to the end of its last job. A code PR changed scripts/, so R3 ran
  job_min   minutes of all that PR's jobs together
  over_15   functions in this checkout's scripts/ with a complexity over 15
`now` is the median of the newest CI values since the baseline (5 at most), listed newest first beside it, or the log's
newest row of that measure; `-` when there is none yet. The target is a fifth of the baseline. CI is read with `gh api`.
exit: 0; 1 when a value could not be read, with the reason under the table.
"""
import ast
import datetime
import glob
import json
import os
import statistics
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "EricleungDK/ekit"
TIMES = 5  # the loop's goal: every baseline divided by this
LIMIT = 15  # a function over this complexity counts in over_15
VALUES = 5  # how many of the newest values `now` is the median of
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.With, ast.AsyncWith, ast.Assert,
            ast.IfExp, ast.comprehension)


def complexity(fn):
    """1, and 1 more for each if, loop, except, with, assert, conditional expression, comprehension, `if` in one, match
    case, and operand of an and/or after its first. A nested function's are in it: moving code there lowers nothing."""
    n = 1
    for x in ast.walk(fn):
        n += isinstance(x, BRANCHES) + len(getattr(x, "ifs", ()))
        n += len(x.values) - 1 if isinstance(x, ast.BoolOp) else 0
        n += len(x.cases) if type(x).__name__ == "Match" else 0  # no ast.Match before Python 3.10
    return n


def relative(file, root):
    return os.path.relpath(file, root).replace(os.sep, "/")


def functions(root):
    """{"<path> <Class.method>": complexity} of every function in root's scripts/"""
    out = {}

    def walk(node, path, prefix):
        for child in ast.iter_child_nodes(node):
            named = isinstance(child, FUNCTIONS + (ast.ClassDef,))
            name = prefix + child.name if named else prefix
            if isinstance(child, FUNCTIONS):  # one name twice in a file (an if and its else): the worse one
                out[f"{path} {name}"] = max(out.get(f"{path} {name}", 0), complexity(child))
            walk(child, path, name + "." if named else prefix)

    for file in sorted(glob.glob(os.path.join(root, "scripts", "**", "*.py"), recursive=True)):
        with open(file, encoding="utf-8") as f:
            walk(ast.parse(f.read()), relative(file, root), "")
    return out


def api(path):
    """GitHub's answer for this repo's path: parsed when it is JSON, else its text (a job's log)"""
    r = subprocess.run(["gh", "api", f"repos/{REPO}/{path}"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=60)
    if r.returncode:
        raise OSError(f"gh api {path}: {(r.stderr.strip() or 'no answer').splitlines()[-1]}")
    return r.stdout if path.endswith("/logs") else json.loads(r.stdout)


def runs(workflow, query, since):
    """its finished runs started after since, newest first"""
    got = api(f"actions/workflows/{workflow}/runs?status=completed&per_page=50&{query}")["workflow_runs"]
    return [r for r in got if r["created_at"] > since]


def jobs(run):
    """the jobs of its first attempt (a later one's wait counts the time between), but for the skipped ones and the
    macOS job that ran no step: GitHub found no machine for half of those in December 2026"""
    return [j for j in api(f"actions/runs/{run['id']}/attempts/1/jobs?per_page=100")["jobs"]
            if j["conclusion"] != "skipped" and (j["steps"] or "macos" not in j["name"])]


def seconds(start, end):
    a, b = (datetime.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ") for t in (start, end))
    return (b - a).total_seconds()


def suites(since):
    """[(suite_s, job)] on main, newest first; the other jobs need not pass"""
    out = []
    for run in runs("tests.yml", "event=push&branch=main", since)[:VALUES]:
        job = next((j for j in jobs(run) if j["name"] == "suite"), {"conclusion": "success", "steps": []})
        if job["conclusion"] == "success":
            step = next((s for s in job["steps"] if s["name"] == "tests/run.sh"), None)
            if not step:  # split or renamed since: a part of it is not its time
                raise LookupError(f"run {run['id']} on main has no suite job with a tests/run.sh step")
            out.append((seconds(step["started_at"], step["completed_at"]), job))
    return out


def code_prs(since):
    """[(wait_min, job_min, jobs, commit)] of the PRs R3 ran on, if all their jobs passed, newest first"""
    out = []
    tests = {r["head_sha"]: r for r in runs("tests.yml", "event=pull_request", since)}
    for run in runs("mech-review-self.yml", "event=pull_request", since):
        if len(out) < VALUES and run["head_sha"] in tests:
            ran = jobs(run)
            if any("baseline (R3" in j["name"] for j in ran):
                ran += jobs(tests[run["head_sha"]])
                if all(j["conclusion"] == "success" for j in ran):
                    out.append((seconds(run["created_at"], max(j["completed_at"] for j in ran)) / 60,
                                sum(minutes(j) for j in ran), ran, run["head_sha"][:7]))
    return out


def minutes(job):
    return seconds(job["started_at"], job["completed_at"]) / 60


def slowest(job):
    """the line tests/py.test.sh prints of its slowest modules, from the job's log"""
    for line in api(f"actions/jobs/{job['id']}/logs").splitlines():
        if "tests/py: slowest" in line:
            return line.split("tests/py: ", 1)[1]
    raise LookupError("the newest suite log on main has no such line")


def log_rows(path):
    with open(path, encoding="utf-8") as f:
        head, *rows = [line.rstrip("\n").split("\t") for line in f if line.strip()]
    return [dict(zip(head, row)) for row in rows]


def table(rows, values):
    """one line per baseline row; values: {metric: its values since, newest first, or None when they were not read}"""
    lines = [f"{'':10}{'baseline':>9}{'now':>6}{'target':>8}  newest first"]
    for r in rows:
        if r["ticket"] == "baseline":
            got, was = values[r["metric"]], float(r["after"])
            now = "?" if got is None else f"{statistics.median(got):.0f}" if got else "-"
            lines.append(f"{r['metric']:10}{was:9.0f}{now:>6}{was / TIMES:8.1f}  "
                         + " ".join(f"{v:.0f}" for v in got or []))
    return lines


def main(root=ROOT):
    unread = []

    def read(get, *args):
        try:
            return get(*args)
        except (OSError, ValueError, LookupError, subprocess.SubprocessError) as e:
            unread.append(f"{get.__name__}: not read: {e}")

    rows, found = log_rows(os.path.join(root, ".ekit", "loop", "log.tsv")), functions(root)
    since = rows[0]["when"]
    suite, prs = read(suites, since), read(code_prs, since)
    print("\n".join(table(rows, {
        "suite_s": suite and [s for s, _ in suite],
        **{m: [float(r["after"]) for r in rows if r["metric"] == m][1:][-1:] for m in ("gate_min", "user_s")},
        "wait_min": prs and [p[0] for p in prs],
        "job_min": prs and [p[1] for p in prs],
        "over_15": [sum(n > LIMIT for n in found.values())]})))
    if prs:
        print(f"\nminutes per job, the newest code PR ({prs[0][3]}):")
        for j in sorted(prs[0][2], key=minutes, reverse=True)[:8]:
            print(f"{minutes(j):7.1f}  {j['name']}")
    elif prs is not None:
        print("\nminutes per job: no code PR has passed CI since the baseline")
    if suite:
        print(f"\n{read(slowest, suite[0][1]) or ''}")
    elif suite is not None:
        print("\nslowest modules: no suite has passed on main since the baseline")
    print("\nmost complex functions:")
    for name, n in sorted(found.items(), key=lambda kv: -kv[1])[:10]:
        print(f"{n:7}  {name}")
    print("\nlargest files, KB:")
    files = glob.glob(os.path.join(root, "scripts", "**", "*.py"), recursive=True)
    files += glob.glob(os.path.join(root, "docs", "*.md"))
    for size, file in sorted(((os.path.getsize(f), f) for f in files), reverse=True)[:8]:
        print(f"{size / 1024:7.0f}  {relative(file, root)}")
    print("\n".join(unread), end="\n" if unread else "")
    return 1 if unread else 0


if __name__ == "__main__":
    sys.exit(main())
