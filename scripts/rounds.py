#!/usr/bin/env python3
"""rounds: may the next fix round run? One word from the branch's fix commits (#186).

usage: python3 -I scripts/rounds.py --repo <checkout> --base <base> [--head <head>] [--source review|taste|ci]
                                    [--mech <id>]... [--finding <key>]...

The record: each fix round is one commit whose body carries `round: <source>` and one line per key it fixes,
`mech: <id>` for a mech entry, `finding: <key>` for a review finding (file plus a short title) or a taste failure (its
scenario id). A commit with a `mech: <id>` line and no `round:` line (failure-triage outside an orchestrated run) still
counts for its id. The body is the message less its first line, so a key line right under the subject counts. A line
matches only whole, spaces around it aside: `mech: R2-1` is no line of `mech: R2-10`.

Asked before the round that would fix the keys failing now, it reads the commit bodies in <base>..<head> (<head>:
HEAD unless given). Per key, the earlier commits naming it: 2 or more → stop (this is its 3rd failure); 1 → redesign
(its 2nd); none → continue. Per source, the commits carrying `round: <source>`: 3 or more → stop (this would be its
4th round). stop beats redesign, redesign beats continue.

stdout: the one word. stderr: one evidence line per key (mech ids, then findings), then one for the source: the count
and the short SHAs, oldest first, e.g. `mech: R2-41d0b3f2: 2 fix commits (a1b2c3d, e4f5a6b): stop, failure 3`. With
`continue`, one last line: the keys asked about are what to send, any other remark goes into the finish report (#326).
exit: 0 with a verdict; 2, nothing on stdout, on a usage error (an empty key, one with a line break), a repo that is
not a git repo, a base or head that names no commit, a head that shares no history with the base, or a range that
holds no commit (the head is the base or behind it: most often the wrong branch checked out, so pass --head). A base
branch that moved past the branch point is no refusal: <base>..<head> is still the branch's own commits.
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


def bodies(repo, base, head):
    """[(short SHA, set of its body lines, stripped)] of the commits in base..head, oldest first; None when git fails.
    The body is the message less its first line: `-m "fix<newline>mech: <id>"` has no blank line under the subject."""
    rc, out = git(repo, "log", "--reverse", "-z", "--format=%h%n%B", f"{base}..{head}")
    if rc:
        return None
    commits = []
    for record in out.split("\0"):  # a trailing empty record names no key: no guard needed
        sha, _, message = record.partition("\n")
        commits.append((sha, {line.strip() for line in message.partition("\n")[2].splitlines()}))
    return commits


def commit_of(repo, ref):
    """the full SHA ref names; empty when it names no commit or repo is no git repo (`--verify` prints nothing then)"""
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}")[1].strip()


def refuse(text):
    print(f"rounds: {text}", file=sys.stderr)
    return 2


def holding(commits, line):
    """the SHAs of the commits (of `bodies`) whose body has this line"""
    return [sha for sha, lines in commits if line in lines]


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


def to_send(keys):
    """the last line of a round that may run: these keys (`<kind>: <key>`) are the whole of it"""
    what = f"{'; '.join(keys)}, and nothing else" if keys else "only what has a key (`mech: <id>`, `finding: <key>`)"
    return f"rounds: send {what}: any other remark, however small, goes into the finish report"


def answer(checks, keys):
    """prints the evidence of checks, [(verdict, evidence line)], the line on what to send, and the strongest verdict"""
    for _, evidence in checks:
        print(evidence, file=sys.stderr)
    verdict = max((v for v, _ in checks), key=VERDICTS.index)
    if verdict == "continue":
        print(to_send(keys), file=sys.stderr)
    print(verdict)


def bad_range(a, base, head):
    """Why a.base..a.head, whose commits are base and head, is not the branch judged; None when it is."""
    if not base:
        return f"--base {a.base} names no commit in {a.repo}, or {a.repo} is not a git repo"
    if not head:
        return (f"--head {a.head} names no commit in {a.repo} (an unborn branch checked out?): pass --head "
                f"<the branch or SHA judged>")
    if git(a.repo, "merge-base", base, head)[0]:
        return (f"{a.base} and {a.head} share no history (an orphan or unrelated head): pass --head <the branch "
                f"or SHA judged>")
    if git(a.repo, "rev-list", "--count", f"{base}..{head}")[1].strip() == "0":
        return (f"{a.base}..{a.head} holds no commit of the branch judged (the head is the base or behind it): "
                f"most often the wrong branch is checked out; pass --head <the branch or SHA judged>")
    return None


def main(argv):
    p = argparse.ArgumentParser(prog="rounds.py")  # the module docstring is the help
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--head", default="HEAD")
    p.add_argument("--source", choices=SOURCES)
    p.add_argument("--mech", action="append", default=[])
    p.add_argument("--finding", action="append", default=[])
    a = p.parse_args(argv)
    keys = [("mech", k.strip()) for k in a.mech] + [("finding", k.strip()) for k in a.finding]
    if not (a.source or keys):
        p.error("name the round's --source or a key it fixes (--mech, --finding)")
    for kind, key in keys:
        if not key:
            p.error(f"--{kind}: an empty key names nothing")
        if "\n" in key or "\r" in key:
            p.error(f"--{kind} {key!r}: a key is one line, with no line break")
    base, head = commit_of(a.repo, a.base), commit_of(a.repo, a.head)
    bad = bad_range(a, base, head)
    if bad:
        return refuse(bad)
    commits = bodies(a.repo, base, head)
    if commits is None:
        return refuse(f"git log {a.base}..{a.head} failed in {a.repo}: pass --head <the branch or SHA judged>")
    checks = []
    asked = [f"{kind}: {key}" for kind, key in keys]
    for line in asked:
        checks.append(key_line(line, holding(commits, line)))
    if a.source:
        line = f"round: {a.source}"
        checks.append(source_line(line, holding(commits, line)))
    answer(checks, asked)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
