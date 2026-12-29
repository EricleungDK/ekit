#!/usr/bin/env python3
"""orch-status: is an agent's worktree stuck? One call, for one or more worktrees (#38).

usage: python3 -I scripts/orch-status.py <worktree>...

Per worktree: the branch; commits ahead of the pushed branch (its upstream, else origin/<branch>; never pushed: ahead
of origin/main); the last commit's age and subject; dirty files; live test and mutation processes (pytest, unittest,
mutmut, tests/run.sh, scenarios.py, mech-review.py, r3-local.py, verify-wsl, cargo test/mutants, stryker, vitest, jest)
whose cwd is in the worktree or whose command names its path (native, C:/, Git Bash /c/ or WSL /mnt/c/ form); a
process inside nested worktrees belongs to the deepest one given. CI check counts of the branch's PR from REST
(`gh api`; GraphQL is refused in cloud sessions, #169): the PR head commit's check runs and commit statuses, every page,
in `gh pr checks`' buckets.
Processes come from /proc, else powershell on Windows, else `ps`; with none of them the line says so. git runs with
--no-optional-locks: it never rewrites the agent's index. exit: 0; 2 when a path is not a git worktree (the others are
still reported).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

TEST_PROC = re.compile(r"pytest|unittest|mutmut|tests/run\.sh|scenarios\.py|mech-review\.py|r3-local\.py|verify-wsl"
                       r"|cargo[ -](?:test|mutants)|stryker|vitest|jest")
BUCKETS = ("pass", "fail", "pending", "skipping", "cancel")
# gh pr checks' buckets (pkg/cmd/pr/checks/aggregate.go), by a check run's conclusion once completed, else its status,
# and by a commit status's state; anything else (queued, in_progress, waiting, stale, expected, ...) is pending.
BUCKET_OF = {"success": "pass", "skipped": "skipping", "neutral": "skipping", "error": "fail", "failure": "fail",
             "timed_out": "fail", "action_required": "fail", "cancelled": "cancel"}
PER_PAGE = 100
CMD_MAX = 120
DIRTY_MAX = 5
DRIVE = re.compile(r"([A-Za-z]):[\\/](.*)")


def run_cmd(argv, env=None, cwd=None):
    try:
        p = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True)
    except OSError as e:
        return 127, "", f"{argv[0]}: {e}\n"
    return p.returncode, p.stdout, p.stderr


def age(seconds):
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    return f"{s // 3600}h{s % 3600 // 60}m"


def proc_list(root="/proc", ticks=None, readlink=os.readlink):
    """Processes from a /proc tree: pid, age, cwd (None when unreadable), command line."""
    if ticks is None:
        ticks = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    with open(os.path.join(root, "uptime")) as f:
        uptime = float(f.read().split()[0])
    out = []
    for name in os.listdir(root):
        if not name.isdigit():
            continue
        d = os.path.join(root, name)
        try:
            with open(os.path.join(d, "cmdline"), "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
            with open(os.path.join(d, "stat")) as f:
                start = int(f.read().rsplit(")", 1)[1].split()[19]) / ticks
        except (OSError, ValueError, IndexError):
            continue  # gone, or not ours to read
        try:
            cwd = readlink(os.path.join(d, "cwd"))
        except OSError:
            cwd = None
        if cmd:
            out.append({"pid": int(name), "age": age(uptime - start), "cwd": cwd, "cmd": cmd})
    return out


def ps_list(run):
    rc, text, _ = run(["ps", "-axo", "pid=,etime=,command="])
    if rc != 0:
        return f"unavailable (ps exit {rc})"
    out = []
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            out.append({"pid": int(parts[0]), "age": parts[1], "cwd": None, "cmd": parts[2]})
    return out


def win_list(run):
    rc, text, _ = run(["powershell", "-NoProfile", "-Command",
                       "Get-CimInstance Win32_Process | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"])
    if rc != 0:
        return f"unavailable (powershell exit {rc})"
    items = json.loads(text or "[]")
    items = [items] if isinstance(items, dict) else items
    return [{"pid": p["ProcessId"], "age": None, "cwd": None, "cmd": p["CommandLine"]} for p in items if p["CommandLine"]]


def processes(run, proc_root="/proc", which=shutil.which, os_name=os.name):
    """The host's process list, or a note why there is none (never an exception: Windows has no /proc and may lack ps)."""
    if os.path.exists(os.path.join(proc_root, "uptime")):
        return proc_list(proc_root)
    if os_name == "nt":  # before ps: Git Bash's ps takes no -o
        return win_list(run)
    if which("ps"):
        return ps_list(run)
    return "unavailable on this host (no /proc, ps or powershell)"


def path_forms(wt):
    """The spellings a command line may use for this path: native; for a Windows drive path also C:/, /c/ and /mnt/c/."""
    m = DRIVE.fullmatch(wt)
    if not m:
        return [wt]
    drive, rest = m.group(1), m.group(2).replace("\\", "/")
    return [wt, f"{drive}:/{rest}", f"/{drive.lower()}/{rest}", f"/mnt/{drive.lower()}/{rest}"]


END = r"(?=$|[\\/\s\"';:&|)>,])"  # a path ends at a separator, a quote, a space or shell punctuation


def names(p, wt):
    """The command line names the worktree's path (a whole path component: `wt7` is not `wt`; a drive path in any
    case), or the command or cwd is in its WSL snapshot clone, `.cache/ekit-verify/<basename>` (verify-wsl.sh)."""
    flags = re.I if DRIVE.fullmatch(wt) else 0
    if any(re.search(re.escape(f) + END, p["cmd"], flags) for f in path_forms(wt)):
        return True
    snap = r"(?:^|[\\/])\.cache[\\/]ekit-verify[\\/]" + re.escape(os.path.basename(wt.rstrip("\\/"))) + END
    return any(re.search(snap, text) for text in (p["cmd"], p["cwd"] or ""))


def _inside(cwd, wt):
    c, w = os.path.normcase(cwd), os.path.normcase(wt)
    return c == w or c.startswith(w.rstrip("\\/") + os.sep)


def owners(procs, wts):
    """{worktree: [its live test processes]}: each process goes to the deepest worktree that holds or names it."""
    out = {wt: [] for wt in wts}
    if isinstance(procs, str):
        return out
    for p in procs:
        if p["pid"] == os.getpid() or not TEST_PROC.search(p["cmd"]):
            continue
        hits = [wt for wt in wts if (p["cwd"] and _inside(p["cwd"], wt)) or names(p, wt)]
        if hits:
            out[max(hits, key=len)].append(p)
    return out


def _cut(cmd):
    return cmd if len(cmd) <= CMD_MAX else cmd[:CMD_MAX - 3] + "..."


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def gh_api(run, wt, endpoint):
    """(rc, parsed JSON or None, stderr) of `gh api <endpoint>` in the worktree ({owner}/{repo} from its remote)."""
    rc, out, err = run(["gh", "api", endpoint], cwd=wt)
    return rc, json.loads(out) if rc == 0 else None, err.strip()


def gh_pages(run, wt, endpoint, key):
    """Every item of a paged REST list (`key` of each page), paged by hand: `--paginate` can stop after one page."""
    items, page = [], 1
    while True:
        rc, body, err = gh_api(run, wt, f"{endpoint}?per_page={PER_PAGE}&page={page}")
        if rc != 0:
            return rc, None, err
        items += body[key]
        if len(body[key]) < PER_PAGE:
            return rc, items, err
        page += 1


def _counted(states):
    """How many of these conclusions and states are in each bucket, in BUCKETS' order; empty when there is none."""
    counts = {}
    for state in states:
        b = BUCKET_OF.get(state, "pending")
        counts[b] = counts.get(b, 0) + 1
    return ", ".join(f"{counts[b]} {b}" for b in BUCKETS if b in counts)


def ci_line(run, wt, branch):
    """The CI column from REST (#169: GraphQL, behind `gh pr checks`, is refused in cloud sessions): the branch's PR
    (an open one first), then its head commit's check runs (the latest per name) and commit statuses (the latest per
    context), counted in gh pr checks' buckets."""
    rc, pulls, err = gh_api(run, wt, f"repos/{{owner}}/{{repo}}/pulls?head={{owner}}:{branch}&state=all&per_page=100")
    if rc == 127:
        return f"gh unavailable ({err})"
    if rc != 0:
        return f"no PR ({err})"
    if not pulls:
        return f'no PR (no pull requests found for branch "{branch}")'
    pr = next((p for p in pulls if p["state"] == "open"), pulls[0])
    commit = f"repos/{{owner}}/{{repo}}/commits/{pr['head']['sha']}"
    rc, runs, err = gh_pages(run, wt, f"{commit}/check-runs", "check_runs")
    if rc == 0:
        rc, statuses, err = gh_pages(run, wt, f"{commit}/status", "statuses")
    if rc != 0:
        return f"gh unavailable ({err})" if rc == 127 else f"checks unreadable ({err})"
    states = [r["conclusion"] or r["status"] for r in runs]  # conclusion is null until the run completes
    states += [s["state"] for s in statuses]
    return _counted(states) or "no checks yet"


def _dirty(status):
    """How many files `git status --porcelain` lists, and the first few by name."""
    files = [x[3:] for x in status.splitlines() if x.strip()]
    if not files:
        return "none"
    more = f" (+{len(files) - DIRTY_MAX} more)" if len(files) > DIRTY_MAX else ""
    return f"{len(files)} file(s): {', '.join(files[:DIRTY_MAX])}{more}"


def report(run, procs, live, wt):
    """Lines for one worktree, and whether it is one."""
    def git(*args):
        rc, out, err = run(["git", "--no-optional-locks", "-C", wt, *args])
        return rc, out.rstrip("\n"), err.strip()

    rc, branch, err = git("rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        return [f"{wt}: not a git worktree ({err})"], False
    detached = branch == "HEAD"
    if detached:
        _, short, _ = git("rev-parse", "--short", "HEAD")
        lines = [f"{wt} [detached at {short}]"]
    else:
        lines = [f"{wt} [{branch}]"]
    _, top, _ = git("rev-parse", "--show-toplevel")
    if top and not _same(top, wt):
        lines.append(f"  note: not a worktree's top level (top: {os.path.normpath(top)})")
    if detached:
        lines.append("  commits: detached HEAD (no branch to compare)")
    else:
        rc, up, _ = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
        if rc != 0:
            up = f"origin/{branch}"
            rc, _, _ = git("rev-parse", "--verify", "--quiet", f"refs/remotes/{up}")
        if rc == 0:
            _, n, _ = git("rev-list", "--count", f"{up}..HEAD")
            lines.append(f"  commits: {n} ahead of {up}" + (" (all pushed)" if n == "0" else ""))
        elif git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main")[0] == 0:
            _, n, _ = git("rev-list", "--count", "origin/main..HEAD")
            lines.append(f"  commits: not pushed; {n} ahead of origin/main")
        else:
            lines.append("  commits: not pushed (no origin/main)")
    _, last, _ = git("log", "-1", "--format=%cr: %s")
    lines.append(f"  last commit: {last}")
    _, dirty, _ = git("status", "--porcelain", "--untracked-files=all")
    lines.append(f"  dirty: {_dirty(dirty)}")
    if isinstance(procs, str):
        lines.append(f"  processes: {procs}")
    else:
        lines.append(f"  processes: {len(live)} live" if live else "  processes: none")
        for p in live:
            lines.append(f"    pid {p['pid']}" + (f" ({p['age']})" if p["age"] else "") + f" {_cut(p['cmd'])}")
    if detached:
        lines.append("  CI: no PR lookup (detached HEAD)")
        return lines, True
    lines.append(f"  CI: {ci_line(run, wt, branch)}")
    return lines, True


def main(argv, run=run_cmd, procs=None):
    p = argparse.ArgumentParser(prog="orch-status.py", description="is an agent's worktree stuck? (#38)")
    p.add_argument("worktrees", nargs="+", metavar="WORKTREE")
    a = p.parse_args(argv)
    plist = procs() if procs else processes(run)
    wts = [os.path.abspath(wt) for wt in a.worktrees]
    live = owners(plist, wts)
    rc = 0
    for wt in wts:
        lines, ok = report(run, plist, live[wt], wt)
        rc = rc if ok else 2
        print("\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
