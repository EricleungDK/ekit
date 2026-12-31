#!/usr/bin/env python3
"""mech-head: the mech checks for the head a review request names, refused for any other commit (#184).

usage: ekit mech-head --repo WORKTREE --base BASE --head SHA [--pre-push | --pushed] [--stack S] [--project-dir D]
                      [--test-paths G]... [--protected-paths G]... [--agent-prefix P]... [mech-review all flags]

One call in place of four steps an orchestrator used to spell out: it reads the stack flags from the repo's mech-review
caller (the workflow under .github/workflows that `uses:` mech-review.yml: its stack, project-dir, test-paths,
protected-paths and agent-branch-prefix inputs, the workflow's defaults for an input it leaves out or with no caller),
runs `mech-review all` on BASE..SHA with the worktree's branch as --head-branch, then checks the result is the commit
under review as `verified-commit.py --expect SHA` does: SHA, the result's head and the worktree's head are one commit,
and the tip of the branch a push updates is that commit or (without --pushed) behind it; with --pushed a branch
that is not on its remote is refused. A flag given here replaces the caller's value for that flag; any other word goes
to `mech-review all` as given (--r0, --linked-issue, --test-cmd).
`stack: auto` is settled as the workflow's stack job settles it (`mech-review resolve`); a stack plan with several
stacks to run is refused, each one named with the flags of its own call.

The head is checked first, so a stale one is refused before any check runs; the result's own head must be it too.
A call before a push (--pre-push) or after it (--pushed) is then refused while the worktree holds an open mistake
(#220): a `Mistake:` entry of the mistake log, new on the branch, that no mistake-to-check result committed at HEAD cites
(ekit.py's `open_mistakes`; `ekit report` prints them as `Open mistake:` lines and counts uncommitted results too). The
review request's call never is; it notes the branch's first verified head in task-verify's store, for the `Extra after
review:` lines of `ekit report` (#326).

stdout: the result (the JSON `mech-review all` prints), only for a verified commit. stderr: the verdict line, then the
stack flags used; on exit 0 with --pre-push the last line is the command that pushes the checked commit to the branch
the verdict compared with (#328), or says why there is none when that is the remote's default branch and the branch here
has another name; a detached HEAD or no such remote has neither. No other outcome prints a push command, and mech-head
itself pushes nothing: the push is a command of its own, which the user's permission settings see.
exit: 0 verified, no fail entry; 1 verified, a fail entry (send the entries back); 2 no result (usage, a stack that
cannot be settled, mech-review gave none); 3 refused: SHA is not the worktree's head or the remote tip is not it (both
named), the branch is not pushed (--pushed), or a push while a mistake is open (each named); 4 cannot tell: SHA names no
commit, the path is no git worktree, the remote cannot be asked (why named). On 3 and 4 nothing is printed on stdout.
"""
import argparse
import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # -I drops the script dir from sys.path

import ekit  # noqa: E402 - the mistake log's reader
from mech_review import cli, doctor  # noqa: E402 - imported after the sys.path line above

WORKFLOWS = os.path.join(".github", "workflows")
# a caller of the reusable workflow: an adopter's `owner/repo/.github/workflows/mech-review.yml@ref`, or ekit's own
# `./.github/workflows/mech-review.yml`
USES = re.compile(r"^\s*-?\s*uses:\s*['\"]?(?:\./|[\w.-]+/[\w.-]+/)\.github/workflows/mech-review\.yml(?:@[^\s'\"#]*)?['\"]?\s*(?:#.*)?$")
AUTO = "auto"
# the workflow's defaults (.github/workflows/mech-review.yml) for the inputs read here
DEFAULTS = {"stack": AUTO, "project-dir": ".", "test-paths": doctor.DEFAULT_TEST_PATHS,
            "protected-paths": ".github/**", "agent-branch-prefix": "agent/\nclaude/\ncodex/\ncopilot/\ncursor/"}
NO_RESULT, REFUSED, UNTOLD = 2, 3, 4


def is_caller(line):
    return bool(USES.match(line))


def caller(repo):
    """{input: value} of the first workflow file (by name) that calls mech-review; {} when none does"""
    folder = os.path.join(repo, WORKFLOWS)
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith((".yml", ".yaml")))
    except OSError:
        return {}
    for name in names:
        try:
            with open(os.path.join(folder, name), "rb") as f:
                text = f.read().decode()  # UTF-8, whatever the locale
        except (OSError, UnicodeDecodeError):
            continue
        if any(is_caller(line) for line in text.splitlines()):
            return doctor.caller_inputs(text, starts=is_caller)
    return {}


def lines(value):
    return [ln.strip() for ln in value.splitlines() if ln.strip()]


def parse(argv):
    p = argparse.ArgumentParser(prog="mech-head", description="the mech checks for a named head (#184)")
    p.add_argument("--repo", required=True, help="the agent's worktree")
    p.add_argument("--base", required=True, help="base ref")
    p.add_argument("--head", required=True, help="the head SHA the review request names")
    when = p.add_mutually_exclusive_group()
    when.add_argument("--pushed", action="store_true", help="after the push: the remote tip must be the head itself")
    when.add_argument("--pre-push", action="store_true", help="before a push: refused while a mistake is open")
    p.add_argument("--stack")
    p.add_argument("--project-dir")
    p.add_argument("--test-paths", action="append")
    p.add_argument("--protected-paths", action="append")
    p.add_argument("--agent-prefix", action="append")
    return p.parse_known_args(argv)


def git(repo, *args):
    """git's stdout, stripped: "" when it fails (the calls here print nothing then)"""
    return subprocess.run(["git", "--no-optional-locks", "-C", repo, *args], capture_output=True, text=True).stdout.strip()


def engine(argv):
    """(exit code, stdout) of `mech-review <argv>` in this process; its stderr goes through"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            rc = cli.main(argv)
        except SystemExit as e:  # argparse's usage error
            rc = e.code
    return rc, out.getvalue()


def settle(a, project_dir):
    """(stack, project dir, None) as `mech-review resolve` settles `stack: auto`; (None, None, why) when it cannot:
    no single project, or a stack plan with several stacks (each named with the flags of its own call)"""
    rc, out = engine(["resolve", "--repo", a.repo, "--base", a.base, "--head", a.head, "--project-dir", project_dir])
    try:
        got = json.loads(out)
    except ValueError:
        return None, None, f"mech-review resolve exited {rc}"
    if got.get("stacks"):
        calls = "; ".join(f"`--stack {s['stack']} --project-dir {s['project_dir']}`" for s in got["stacks"])
        return None, None, f"the stack plan runs {len(got['stacks'])} stacks: run this once per stack, with {calls}"
    if not got.get("stack"):  # resolve: no stack and no stacks comes with its error
        return None, None, got["error"]
    return got["stack"], got["project_dir"], None


def verified_commit():
    spec = importlib.util.spec_from_file_location("ekit_verified_commit", os.path.join(HERE, "verified-commit.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def verdict(vc, head, a):
    """0 when head is the named head, the worktree's and (as --pushed asks) the remote tip's; else REFUSED or UNTOLD.
    The verdict line goes to stderr."""
    check = argparse.Namespace(worktree=a.repo, expect=a.head, allow_behind=not a.pushed)
    with contextlib.redirect_stdout(sys.stderr):
        try:
            return REFUSED if vc.compare(head, check, vc.run_cmd, pushed=a.pushed) else 0
        except vc.Refusal as e:
            print(f"refused: {e}")
            return UNTOLD


def onto_default(ask, remote, ref):
    """words that say why ref is, or may be, remote's default branch; "" when it is not. The remote itself is asked; for
    one that names no default branch (its HEAD names none it has) main and master may be it."""
    rc, out, err = ask("ls-remote", "--symref", remote, "HEAD")
    if rc != 0:
        return f"and {remote} did not say whether that is its default branch ({err})"
    if f"ref: {ref}\tHEAD" in out.splitlines():
        return f"the default branch of {remote}"
    if not out.startswith("ref: ") and ref in ("refs/heads/main", "refs/heads/master"):
        return f"and {remote} names no default branch"
    return ""


def push_line(vc, a, head):
    """the last line of a pass with --pre-push: the command that pushes head to the branch the verdict compared with, or
    why there is none (another branch's work would land on the remote's default branch); "" without --pre-push, on a
    detached HEAD or without that remote"""
    if not a.pre_push:
        return ""
    ask = vc.git_in(a.repo, vc.run_cmd)
    remote, ref = vc.push_target(ask)
    if remote is None:
        return ""
    _, branch, _ = ask("symbolic-ref", "HEAD")
    why = "" if ref == branch else onto_default(ask, remote, ref)
    if why:
        here, there = (r.removeprefix("refs/heads/") for r in (branch, ref))
        return f"mech-head: no push command: a push of {here} would update {there}, {why}"
    return "[ekit] Next: " + shlex.join(["git", "push", remote, f"{head}:{ref}"])


def say_push(line, rc):
    if line and rc == 0:
        sys.stdout.flush()
        print(line, file=sys.stderr)


def note_first(a, branch, head):
    """notes head as the first one a review of branch was asked for, unless the branch has one; `ekit report` names the
    commits after it that say nothing they fix (#326). Not for a call around a push, nor on a detached HEAD."""
    if a.pre_push or a.pushed or not branch:
        return
    tv = ekit.script("task-verify")
    path, first = ekit.first_review(tv, ekit.checkout_of(tv, a.repo), branch)
    if first:
        return
    try:
        tv.save(path, head)
    except OSError as e:
        print(f"mech-head: the first reviewed head is not noted ({e.strerror}): `ekit report` will name no commit "
              "after it", file=sys.stderr)


def main(argv):
    a, rest = parse(argv)
    vc = verified_commit()
    head = git(a.repo, "rev-parse", "--verify", "-q", "--end-of-options", a.head + "^{commit}")
    if not head:
        print(f"refused: --head {a.head} names no commit in {a.repo}", file=sys.stderr)
        return UNTOLD
    same = verdict(vc, head, a)
    if same:
        return same
    push = push_line(vc, a, head)  # read beside the verdict: the worktree may switch branches while the checks run
    if a.pre_push or a.pushed:
        tv = ekit.script("task-verify")
        top = ekit.checkout_of(tv, a.repo)
        found = ekit.open_mistakes(tv, top, ekit.entries(top), ekit.entries(top, at_head=True))
        for sha, text in found:
            print(f"refused: {ekit.OPEN}{sha}: {text}", file=sys.stderr)
        if found:
            return REFUSED
    return _run_checks(a, rest, head, push)


def _run_checks(a, rest, head, push):
    """main, once the head may be checked: the checks with the caller's inputs, their JSON printed, the verdict noted"""
    inputs = caller(a.repo)
    got = {**DEFAULTS, **inputs}
    stack = a.stack or got["stack"]
    project_dir = a.project_dir or got["project-dir"]
    if stack == AUTO:
        stack, project_dir, why = settle(a, project_dir)
        if why:
            print(f"mech-head: no result: {why}", file=sys.stderr)
            return NO_RESULT
    flags = ["--stack", stack, "--project-dir", project_dir]
    for flag, given, key in (("--test-paths", a.test_paths, "test-paths"),
                             ("--protected-paths", a.protected_paths, "protected-paths"),
                             ("--agent-prefix", a.agent_prefix, "agent-branch-prefix")):
        for g in given if given is not None else lines(got[key]):
            flags += [flag, g]
    branch = git(a.repo, "symbolic-ref", "--short", "-q", "HEAD")
    print("mech-head: stack flags: " + " ".join(shlex.quote(f) for f in flags), file=sys.stderr)
    if branch:
        flags += ["--head-branch", branch]
    rc, out = engine(["all", "--repo", a.repo, "--base", a.base, "--head", head, *flags, *rest])
    try:
        result = json.loads(out)  # all prints its JSON on exit 0 and 1 only
    except ValueError:
        result = None
    if result is None:
        print(f"mech-head: no result: mech-review all exited {rc}", file=sys.stderr)
        return NO_RESULT
    if result.get("head") != head:  # the engine read --head as given: a result for another commit is never printed
        print(f"refused: the result's head {result.get('head')} is not the named head {head}", file=sys.stderr)
        return REFUSED
    print(out, end="")
    note_first(a, branch, head)
    say_push(push, rc)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
