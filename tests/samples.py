#!/usr/bin/env python3
"""samples: what a user's pull request waits for, and what it is told, on one small repo per language: --base's engine
against this checkout's. ekit's development only (Linux, the OS the engine expects unless told otherwise).

usage: python3 tests/samples.py [--base REF] [--stack NAME ...]

tests/fixtures/samples/<stack>/ holds each repo (base/) and the files its pull request changes (pr/). Both engines run
the two halves CI runs side by side, one after the other here and with nothing cached, as for a new pull request:
  checks  `mech-review.py all --r0`: the workflow's guard and red-first jobs
  R3      `scripts/r3-local.py`: its plan, baseline, mutants and report jobs. Then `mech-review.py mutants --r0` on no
          change at all: the control of the mutation tool that the first mutants job also runs
A pull request waits for the slower half; user_s adds up those waits. Not in it: the start of a CI job, its checkouts
and its installs, which the workflow file runs, and the comment. Run it alone: whatever else the machine does is in the
seconds. The tools stay in ~/.cache/ekit-samples: the first run installs them (cargo-mutants takes a minute or more).
exit: 0 the findings are the same; 1 they are not: the first differences are printed; 2 a sample gave no number: a check
did not run, a tool is missing, or git or npm failed.
"""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from replay import ROOT, first_differences, tree_at

SAMPLES = os.path.join(ROOT, "tests", "fixtures", "samples")
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "ekit-samples")
FINGERPRINT = re.compile(r'(fingerprint(?:": "| ))[0-9a-f]{12,}')  # R0's holds the engine's source: new with any edit
clock = time.monotonic


class NotMeasured(Exception):
    """why a sample gives no number"""


def refused(name, r):
    said = (r.stderr.strip() or r.stdout.strip() or "no output").splitlines()[-3:]
    return NotMeasured(f"{name}: exit {r.returncode}: {' | '.join(said)[:300]}")


def run(*argv, **kwargs):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, **kwargs)
    except OSError as e:
        raise NotMeasured(f"{argv[0]}: {e.strerror}") from None
    if r.returncode:
        raise refused(argv[0], r)


def build(stack, repo):
    """the sample as a git repo: its base on branch main, its pull request on branch pr, its packages installed"""
    git = ["git", "-C", repo, "-c", "user.name=ekit", "-c", "user.email=ekit@localhost", "-c", "commit.gpgsign=false"]
    os.mkdir(repo)
    run(*git, "init", "-q", "-b", "main")
    for part in ("base", "pr"):
        top = os.path.join(SAMPLES, stack, part)
        for folder, _, files in os.walk(top):
            os.makedirs(os.path.join(repo, os.path.relpath(folder, top)), exist_ok=True)
            for name in files:  # .r0: nothing of ekit's own takes it for a source or a test
                path = os.path.join(folder, name)
                shutil.copyfile(path, os.path.join(repo, os.path.relpath(path, top)[:-len(".r0")]))
        run(*git, "add", "-A")
        run(*git, "commit", "-q", "-m", part)
        if part == "base":
            run(*git, "checkout", "-q", "-b", "pr")
    if os.path.exists(os.path.join(repo, "package.json")):
        run("npm", "install", "--no-audit", "--no-fund", "--no-package-lock", "--legacy-peer-deps", cwd=repo)


def timed(engine, script, *args, **kwargs):
    start = clock()
    r = subprocess.run([sys.executable, "-I", os.path.join(engine, "scripts", script), *args], capture_output=True,
                       text=True, **kwargs)
    return r, clock() - start


def findings(script, r, file=None):
    """the JSON the script printed, or wrote to file, without its version and timings"""
    try:
        if file:
            with open(file, encoding="utf-8") as f:
                d = json.load(f)
        else:
            d = json.loads(r.stdout)
    except (OSError, ValueError):
        raise refused(script, r) from None
    d.pop("ekit", None)
    for name, check in sorted(d["checks"].items()):
        if check["status"] not in ("pass", "fail", "skipped"):
            raise NotMeasured(f"{name} {check['status']}: {check['note']}")
        check.pop("timing", None)
    return d


def review(engine, stack, repo):
    """(seconds of the checks, seconds of R3, what both found as lines) of the engine in the tree `engine`"""
    tools = os.path.join(CACHE, stack)
    stryker = os.path.join(tools, "stryker", "node_modules", ".bin", "stryker")
    bins = [os.path.join(tools, d, "bin") for d in ("venv", "cargo")]
    env = {**os.environ, "PATH": os.pathsep.join([*bins, os.environ["PATH"]])}  # what r3-local.py installed

    def engine_run(which, base, *more):
        with tempfile.TemporaryDirectory(prefix="ekit-samples-r0-") as r0:
            r, s = timed(engine, "mech-review.py", which, *args(base), "--r0", r0, *more, env=env)
        return findings("mech-review.py", r), s

    def args(base):
        return ["--repo", repo, "--base", base, "--head", "pr", "--stack", stack, "--test-paths", "tests/**"]

    for _ in range(2):  # a run that had to install the tools is not the one timed
        shutil.rmtree(os.path.join(tools, "out"), ignore_errors=True)
        r, r3_s = timed(engine, "r3-local.py", *args("main"), "--env-dir", tools, "--wait-limit", "0")
        if "env ready" in r.stdout:
            break
    r3 = findings("r3-local.py", r, os.path.join(tools, "out", "mech-review-mutants-merged.json"))
    if not r3["checks"]["R3"].get("tested"):
        raise NotMeasured(f"R3 tested no mutant: {r3['checks']['R3']['note']}")
    control, control_s = engine_run("mutants", "pr", *(["--mutants-cmd", shlex.quote(stryker)] if stack == "ts" else []))
    checks, checks_s = engine_run("all", "main", "--head-branch", "pr", "--agent-prefix", "*")
    said = json.dumps([checks, r3, control], indent=1, sort_keys=True)
    return checks_s, r3_s + control_s, FINGERPRINT.sub(r"\1*", said).splitlines()


def main(argv=None, root=ROOT):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--stack", action="append", choices=sorted(os.listdir(SAMPLES)))
    a = ap.parse_args(argv)
    total, different, missing = [0, 0], 0, 0
    print(f"seconds, {a.base} -> this checkout\n{'':10}{'wait':16}{'checks':16}{'R3':16}findings")
    with tree_at(root, a.base) as old, tempfile.TemporaryDirectory(prefix="ekit-samples-") as tmp:
        for stack in a.stack or sorted(os.listdir(SAMPLES)):
            repo, whose = os.path.join(tmp, stack), "the sample"
            try:
                build(stack, repo)
                whose = a.base
                *was_s, was = review(old, stack, repo)
                whose = "this checkout"
                *now_s, now = review(root, stack, repo)
            except NotMeasured as e:
                missing += 1
                print(f"{stack:10}NOT MEASURED, {whose}: {e}", flush=True)
                continue
            waits = max(was_s), max(now_s)
            total = [t + w for t, w in zip(total, waits)]
            different += was != now
            cells = "".join(f"{f'{x:.1f} -> {y:.1f}':16}" for x, y in (waits, *zip(was_s, now_s)))
            print(f"{stack:10}{cells}{'same' if was == now else 'DIFFERENT'}", flush=True)
            print(first_differences(was, now), end="")
    if not missing and not a.stack:
        print(f"{'user_s':10}{total[0]:.1f} -> {total[1]:.1f}")
    return 1 if different else 2 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
