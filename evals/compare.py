#!/usr/bin/env python3
"""compare: the same eval cases on two commits' skills, hooks and scripts, one Markdown table out (#179). Kit dev only.

usage: python3 evals/compare.py --base REF --case GLOB [--runs N] [-j N] [--max-cost-usd USD] [--out DIR] [--repo DIR]
       python3 evals/compare.py --table DIR

Two copies of the kit, under ~/.cache/ekit-eval/trees/ (XDG_CACHE_HOME), removed at the end:
  base  the tree of the commit REF names (git archive), its evals/ replaced by the head's;
  head  the checkout as it stands (--repo, default this file's): tracked and untracked files git does not ignore, so
        uncommitted changes count, and the table says the head has them.
Both sides run the head's eval cases, so a case a PR adds or edits also runs on the base. Each side runs the head's
evals/run.sh with the same flags: --case GLOB --ablation none (the with-plugin arm alone) --trust-plugin --no-publish
--keep-temp, then --runs, -j and --max-cost-usd as given (--max-cost-usd is per side). Base first, then head.

Out (--out, default evals/results/compare-<stamp>/, git-ignored): compare.json (the commits, the glob), per side
<side>/aggregate-result.json, report.html, harness.log (the harness's output) and traces/<case>/run-<n>.jsonl (each
run's trace, copied out of its scaffold dir, which --keep-temp leaves under ~/.cache/ekit-eval/tmp/), and table.md,
the table printed on stdout: per case and grader, passes out of runs on each side (a run the harness ended in an error
counts as one that did not pass, and the cell says how many), a change mark (▼ fewer passes on the head, ▲ more),
then cost (agent and judges, all runs) and minutes (the harness's own duration) per side. Nothing in it is removed:
keep a comparison until its failures are read (evals/README.md § Keep the traces).

--table DIR prints the table of a comparison already run (its out dir) and runs nothing.
exit: 0 both sides wrote a full result, whatever the cases scored (the harness itself exits 1 when a case scores under
its threshold); 1 a side wrote a partial result (the --max-cost-usd ceiling: the table still prints, the side marked)
or none (named, with its log); 2 usage, a base that is not a commit, or a --table DIR with no comparison in it.
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _passes(case):
    """{grader: (passes, runs, errors)} over the with-plugin arm's runs of one case. Every run counts for every grader
    the case declares: a run the harness ended in an error (no grader result for it) is a run that did not pass."""
    runs = case["arms"].get("with") or []
    errors = sum(1 for r in runs if r.get("error"))
    names = [g["name"] for g in case.get("graders") or []]
    names += [g["name"] for r in runs for g in r.get("graders") or [] if g["name"] not in names]
    return {n: (sum(1 for r in runs for g in r.get("graders") or [] if g["name"] == n and g.get("passed")),
                len(runs), errors) for n in names}


def _cell(count):
    if count is None:
        return "—"
    p, n, errors = count
    return f"{p}/{n}" + (f" ({errors} error{'s' if errors > 1 else ''})" if errors else "")


def _cost(agg):
    return sum((r.get("costUsd") or 0) + (r.get("judgeCostUsd") or 0)
               for c in agg.get("cases") or [] for r in c["arms"].get("with") or [])


def table(out):
    meta = _load(os.path.join(out, "compare.json"))
    sides = {s: _load(os.path.join(out, s, "aggregate-result.json")) for s in ("base", "head")}
    counts = {s: {c["name"]: _passes(c) for c in agg.get("cases") or []} for s, agg in sides.items()}
    dirty = " with uncommitted changes" if meta.get("head_dirty") else ""
    lines = [f"Cases `{meta['case']}`, with-plugin arm only. Base `{meta['base'][:7]}`, head `{meta['head'][:7]}`{dirty}.",
             "", "| Case | Grader | Base | Head | Change |", "|---|---|---|---|---|"]
    for case in sorted(set(counts["base"]) | set(counts["head"])):
        b, h = counts["base"].get(case, {}), counts["head"].get(case, {})
        for grader in sorted(set(b) | set(h)):
            bc, hc = b.get(grader), h.get(grader)
            change = ""
            if bc and hc and hc[0] != bc[0]:
                change = f"▼ {bc[0] - hc[0]}" if hc[0] < bc[0] else f"▲ {hc[0] - bc[0]}"
            lines.append(f"| {case} | {grader} | {_cell(bc)} | {_cell(hc)} | {change} |")
    lines += ["", "| Side | Cost | Minutes |", "|---|---|---|"]
    for s, agg in sides.items():
        lines.append(f"| {s} | ${_cost(agg):.2f} | {agg.get('durationSeconds', 0) / 60:.1f}"
                     + (" (partial run)" if agg.get("partial") else "") + " |")
    return "\n".join(lines) + "\n"


def _git(repo, *args, text=True):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=text)


def _copy_head(repo, dest):
    """the checkout as it stands: tracked and untracked files git does not ignore (so no evals/results/)."""
    listed = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
    for rel in sorted(set(filter(None, listed.split("\0")))):
        src = os.path.join(repo, rel)
        if not os.path.lexists(src):
            continue  # deleted in the working tree
        os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
        shutil.copy2(src, os.path.join(dest, rel), follow_symlinks=False)


def _copy_base(repo, sha, dest, head_tree):
    """the base commit's tree, its evals/ replaced by the head's: both sides run the head's cases."""
    archive = _git(repo, "archive", "--format=tar", sha, text=False)
    if archive.returncode != 0:
        raise RuntimeError(f"git archive {sha} failed: {archive.stderr.decode(errors='replace').strip()}")
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        if hasattr(tarfile, "tar_filter"):
            tar.extractall(dest, filter="tar")
        else:  # Python before 3.12: no extraction filters
            tar.extractall(dest)
    shutil.rmtree(os.path.join(dest, "evals"), ignore_errors=True)
    shutil.copytree(os.path.join(head_tree, "evals"), os.path.join(dest, "evals"), symlinks=True)


def _keep_traces(agg, side_out):
    """each run's trace.jsonl copied to <side>/traces/<case>/run-<n>.jsonl: the harness leaves it in the run's scaffold
    dir, which goes when that dir is removed."""
    for case in agg.get("cases") or []:
        for n, r in enumerate(case["arms"].get("with") or [], 1):
            path = r.get("tracePath")
            dest = os.path.join(side_out, "traces", case["name"], f"run-{n}.jsonl")
            if path and os.path.isfile(path):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(path, dest)
            else:
                print(f"compare: no trace for {case['name']} run {n} ({path or 'none recorded'})", file=sys.stderr)


def compare(args):
    repo = os.path.abspath(args.repo)
    base = _git(repo, "rev-parse", "--verify", "--quiet", args.base + "^{commit}").stdout.strip()
    if not base:
        print(f"compare: {args.base} is not a commit in {repo}", file=sys.stderr)
        return 2
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = os.path.abspath(args.out or os.path.join(repo, "evals", "results", f"compare-{stamp}"))
    os.makedirs(out, exist_ok=True)
    meta = {"base": base, "head": _git(repo, "rev-parse", "HEAD").stdout.strip(),
            "head_dirty": bool(_git(repo, "status", "--porcelain").stdout.strip()), "case": args.case}
    with open(os.path.join(out, "compare.json"), "w") as f:
        json.dump(meta, f, indent=1)
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    trees_root = os.path.join(cache, "ekit-eval", "trees")
    os.makedirs(trees_root, exist_ok=True)
    trees = tempfile.mkdtemp(prefix=stamp + "-", dir=trees_root)
    extra = []
    for flag, value in (("--runs", args.runs), ("-j", args.j), ("--max-cost-usd", args.max_cost_usd)):
        if value is not None:
            extra += [flag, str(value)]
    failed = False
    try:
        head_tree, base_tree = os.path.join(trees, "head"), os.path.join(trees, "base")
        _copy_head(repo, head_tree)
        try:
            _copy_base(repo, base, base_tree, head_tree)
        except RuntimeError as e:
            print(f"compare: {e}", file=sys.stderr)
            return 1
        for side, tree in (("base", base_tree), ("head", head_tree)):
            side_out = os.path.join(out, side)
            shutil.rmtree(side_out, ignore_errors=True)  # a reused --out: no earlier result or trace is read as this run's
            os.makedirs(side_out)
            log = os.path.join(side_out, "harness.log")
            print(f"compare: {side}: evals/run.sh --case {args.case} (log: {log})", file=sys.stderr)
            with open(log, "w") as f:
                rc = subprocess.run(["bash", os.path.join(tree, "evals", "run.sh"), "--case", args.case,
                                     "--ablation", "none", "--trust-plugin", "--no-publish", "--keep-temp",
                                     "--output-dir", side_out, *extra], stdout=f, stderr=subprocess.STDOUT).returncode
            result = os.path.join(side_out, "aggregate-result.json")
            if not os.path.isfile(result):
                print(f"compare: {side}: the harness exited {rc} with no result: see {log}", file=sys.stderr)
                return 1
            agg = _load(result)
            if agg.get("partial"):  # --max-cost-usd hit: exit 2. A case under its threshold (exit 1) is a result.
                print(f"compare: {side}: partial result (the harness exited {rc}): not every run ran", file=sys.stderr)
                failed = True
            _keep_traces(agg, side_out)
    finally:
        shutil.rmtree(trees, ignore_errors=True)
    text = table(out)
    with open(os.path.join(out, "table.md"), "w", encoding="utf-8") as f:
        f.write(text)
    sys.stdout.write(text)
    return 1 if failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="compare.py")
    ap.add_argument("--table", metavar="DIR")
    ap.add_argument("--base", metavar="REF")
    ap.add_argument("--case", metavar="GLOB")
    ap.add_argument("--runs", type=int)
    ap.add_argument("-j", type=int)
    ap.add_argument("--max-cost-usd")
    ap.add_argument("--out", metavar="DIR")
    ap.add_argument("--repo", metavar="DIR", default=ROOT)
    args = ap.parse_args(argv)
    if args.table:
        try:
            sys.stdout.write(table(args.table))
        except (OSError, ValueError, KeyError) as e:
            print(f"compare: {args.table} holds no comparison: {e!r}", file=sys.stderr)
            return 2
        return 0
    if not (args.base and args.case):
        ap.error("--base and --case are required (or --table DIR)")
    return compare(args)


if __name__ == "__main__":
    sys.exit(main())
