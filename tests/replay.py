#!/usr/bin/env python3
"""replay: does the engine still say the same? Runs --base's engine and this checkout's on the last merged PRs and
compares their output. For a change that must not alter the engine's behaviour. ekit's development only (POSIX).

usage: python3 tests/replay.py [--base REF] [--merges N] [--jobs N]

Each PR gets `mech-review.py all` from both engines, with ekit's own CI inputs. Its tests are not run: a stand-in
runner fails those whose name ends in e, s or t and passes the rest. So this compares R0's static half, R2, and of R1
and R4 which tests they pick and what they report, all on the python stack. NOT_RUN names what no PR here runs: `same`
says nothing about a change there. To see whether your change is in reach, break it on purpose: this must exit 1.
exit: 0 every PR gave the same output; 1 one did not (its first difference is printed); 2 no PR was there to compare, or
--base's engine gave no review of one (its commits are not in a shallow clone), or git failed.
"""
import argparse
import concurrent.futures
import contextlib
import difflib
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUTS = ["--stack", "python", "--test-paths", "tests/**", "--test-paths", ".ekit/scenarios/**", "--protected-paths",
          ".github/**", "--head-branch", "replay", "--agent-prefix", "*"]
NOT_RUN = "Not run, so not compared: other stacks, adapter files, R3, merge, comment, doctor, sweep, hooks."
RUNNER = """#!/bin/sh
for test; do :; done
case $test in *[est]) echo "1 failed in 0.01s"; exit 1 ;; esac
echo "1 passed in 0.01s"
"""


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if r.returncode:
        print(f"replay: git {args[0]}: {r.stderr.strip()}", file=sys.stderr)
        sys.exit(2)
    return r.stdout


@contextlib.contextmanager
def tree_at(root, ref):
    """a dir with ref's files, as long as the block runs"""
    with tempfile.TemporaryDirectory(prefix="ekit-old-") as tmp:
        tree = os.path.join(tmp, "tree")
        git(root, "worktree", "add", "--detach", tree, ref)
        try:
            yield tree
        finally:
            git(root, "worktree", "remove", "--force", tree)


def first_differences(was, now):
    """the first six lines that differ, each indented"""
    diff = [line for line in difflib.unified_diff(was, now, lineterm="", n=0) if line[:2] != "@@"]
    return "".join(f"    {line[:300]}\n" for line in diff[2:8])


def review(engine, repo, merge, runner):
    """(whether the engine in the tree `engine` reviews the PR that merge brought in, what it prints as lines)"""
    r = subprocess.run([sys.executable, "-I", os.path.join(engine, "scripts", "mech-review.py"), "all", "--repo", repo,
                        "--base", merge + "^1", "--head", merge + "^2", *INPUTS],
                       capture_output=True, text=True, env={**os.environ, "MECH_TEST_STUB": runner})
    try:
        out, reviewed = json.dumps(json.loads(r.stdout), indent=1, sort_keys=True, ensure_ascii=False), True
    except ValueError:
        out, reviewed = r.stdout, False
    return reviewed, [f"exit {r.returncode}", *out.splitlines(), *r.stderr.splitlines()]


def main(argv=None, root=ROOT):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--merges", type=int, default=20)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    a = ap.parse_args(argv)
    merges = git(root, "log", "--first-parent", "--merges", f"-{a.merges}", "--format=%H %s", a.base).splitlines()
    different = missing = 0
    with tree_at(root, a.base) as old, tempfile.TemporaryDirectory(prefix="ekit-replay-") as tmp:
        runner = os.path.join(tmp, "runner")
        with open(runner, "w") as f:
            f.write(RUNNER)
        os.chmod(runner, 0o755)
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            both = [[pool.submit(review, tree, root, m.split()[0], runner) for tree in (old, root)] for m in merges]
            for merge, results in zip(merges, both):
                (reviewed, was), (_, now) = (r.result() for r in results)
                name = f"{merge[:7]} {merge.split(' ', 1)[1]}"
                if not reviewed:
                    missing += 1
                    print(f"NOT COMPARED  {name}: {a.base}'s engine: {was[-1]}", flush=True)
                    continue
                different += was != now
                print(f"{'same' if was == now else 'DIFFERENT'}  {name}", flush=True)
                print(first_differences(was, now), end="")
    print(f"{len(merges) - missing} merged PRs compared, {different} different, {missing} not compared\n{NOT_RUN}")
    return 1 if different else 2 if missing or not merges else 0


if __name__ == "__main__":
    sys.exit(main())
