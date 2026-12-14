#!/usr/bin/env python3
"""rounds: may the next fix round run? One word from the branch's fix commits (#186).

usage: python3 -I scripts/rounds.py --repo <checkout> --base <base> [--source review|taste|ci] [--mech <id>]...
                                    [--finding <key>]...

The record: each fix round is one commit whose body carries `round: <source>` and one line per key it fixes,
`mech: <id>` for a mech entry, `finding: <key>` for a review finding (file plus a short title) or a taste failure (its
scenario id). A commit with a `mech: <id>` line and no `round:` line (failure-triage outside an orchestrated run) still
counts for its id. A line matches only whole: `mech: R2-1` is no line of `mech: R2-10`.

Asked before the round that would fix the keys failing now, it reads the commit bodies in <base>..HEAD. Per key, the
earlier commits naming it: 2 or more → stop (this is its 3rd failure); 1 → redesign (its 2nd); none → continue.
Per source, the commits carrying `round: <source>`: 3 or more → stop (this would be its 4th round). stop beats
redesign, redesign beats continue.

stdout: the one word. stderr: one evidence line per key (mech ids, then findings), then one for the source: the count
and the short SHAs, oldest first, e.g. `mech: R2-41d0b3f2: 2 fix commits (a1b2c3d, e4f5a6b): stop, failure 3`.
exit: 0 with a verdict; 2 on a usage error, a repo that is not a git repo, or a base that names no commit.
"""
import argparse
import subprocess
import sys

SOURCES = ("review", "taste", "ci")
VERDICTS = ("continue", "redesign", "stop")


def git(repo, *args):
    """(exit code, stdout) of a git command in repo"""
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return p.returncode, p.stdout


def bodies(repo, base):
    """[(short SHA, set of the body's lines)] of the commits in base..HEAD, oldest first"""
    _, out = git(repo, "log", "--reverse", "-z", "--format=%h%n%b", f"{base}..HEAD")
    commits = []
    for record in out.split("\0"):
        if record.strip():
            sha, _, body = record.partition("\n")
            commits.append((sha, {line.strip() for line in body.splitlines()}))
    return commits


def key_line(line, found):
    """(verdict, evidence line) of a key with these earlier fix commits"""
    n = len(found)
    verdict = "stop" if n >= 2 else "redesign" if n else "continue"
    if not n:
        return verdict, f"{line}: no fix commit: continue"
    return verdict, f"{line}: {n} fix commit{'s' * (n > 1)} ({', '.join(found)}): {verdict}, failure {n + 1}"


def source_line(line, found):
    """(verdict, evidence line) of a source with these earlier rounds"""
    n = len(found)
    verdict = "stop" if n >= 3 else "continue"
    listed = f" ({', '.join(found)})" if found else ""
    return verdict, f"{line}: {n} round{'' if n == 1 else 's'}{listed}: {verdict}, round {n + 1}"


def main(argv):
    p = argparse.ArgumentParser(prog="rounds.py", description="may the next fix round run? (#186)")
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--mech", action="append", default=[], metavar="ID")
    p.add_argument("--finding", action="append", default=[], metavar="KEY")
    a = p.parse_args(argv)
    if not (a.source or a.mech or a.finding):
        p.error("name the round's --source or a key it fixes (--mech, --finding)")
    if git(a.repo, "rev-parse", "--git-dir")[0]:
        print(f"rounds: {a.repo} is not a git repo", file=sys.stderr)
        return 2
    if git(a.repo, "rev-parse", "--verify", "--quiet", f"{a.base}^{{commit}}")[0]:
        print(f"rounds: --base {a.base} names no commit in {a.repo}", file=sys.stderr)
        return 2
    commits = bodies(a.repo, a.base)
    checks = []
    for line in [f"mech: {k}" for k in a.mech] + [f"finding: {k}" for k in a.finding]:
        checks.append(key_line(line, [sha for sha, lines in commits if line in lines]))
    if a.source:
        line = f"round: {a.source}"
        checks.append(source_line(line, [sha for sha, lines in commits if line in lines]))
    for _, evidence in checks:
        print(evidence, file=sys.stderr)
    print(max((v for v, _ in checks), key=VERDICTS.index))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
