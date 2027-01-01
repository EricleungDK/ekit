#!/usr/bin/env python3
"""Task verification: work is checked with verify commands that were named before it was called done.

One workflow for every agent (Claude Code, Codex, Copilot, Cursor, a person): declare, run, finish. Every enforcement
point (a git pre-push hook, an agent's stop hook) calls this CLI; none holds logic of its own.

A verify command belongs to a checkout: the branch it has checked out, kept in the repo's common git dir, so every
worktree of that branch and every agent and shell sees the same commands. A detached HEAD has no branch: its
commands belong to that worktree (its top folder) until a branch is checked out there, and do not follow to the
branch. `task-verify.py [--repo DIR] declare -- CMD...` makes CMD one. A command stays once it is there: no call takes
one away. Commands declared under a session id (ekit 0.5 and older: `--session ID`, $CLAUDE_CODE_SESSION_ID, a task's
``Verify:`` line) are left in the store as they are and never read: declare them again on the branch. `--session ID`
is still accepted, and ignored.

`task-verify.py [--repo DIR] run -- CMD...` runs CMD in the repo root and records its exit code with the tree hash.
The agent runs it through its own shell tool, so the command passes the agent's permission rules and sandbox.

A command line means what its shell makes of it (bash, zsh, PowerShell): the first `declare` or `run` of a command
keeps the shell it was given in (shells.current()), and every later `run` of it uses that shell, whichever shell
calls `run`. A command whose shell this machine lacks is not run: `run` exits 5, and the command reads
`n/a (env)`, never a pass. So does a run that failed because its runner is not installed (#117), naming what to
install: after a failing exit of a line that is one plain command, task-verify asks whether its runner is there
(missing_runner; any other line is a failed run, never a guess), through the run's own shell started as the run is,
so it finds what the run finds: for `<python> -m <module>` that python whether it finds the module (`install
module pytest for python3 (that Python finds no pytest; ...)`), for any other command the shell whether it finds
the word (`install jq (bash finds no jq)`). A runner that is there and fails is a failed run, whatever it printed; the run's output is not read.

`task-verify.py [--repo DIR] covers COVERED -- CMD...` declares that CMD runs a superset of the checkout's command
COVERED (the whole suite after a unit's tests): a run of CMD then speaks for COVERED as its own does. Declared,
never inferred: with no declaration both run. It stays once there, as a verify command does.

`task-verify.py [--repo DIR] check` asks: did every verify command of the checkout pass on the files as they are now?
(The main checkout may rest on a linked worktree's pass: the last paragraph.) Exit 0 when so, with one line per
command naming the run that backs it (its own pass, or the covering command's); 1 with one line per command that did
not; 4 when the checkout has no verify command. The pre-push hook asks this. An argument after `check` (the session id
older callers pass) is ignored.

`task-verify.py [--repo DIR] finish` is what an agent runs before it reports the work done: the checks the finish gate
runs for a `## Finish: done` report (finish-gate.done_verdict: the scenarios of a repo with .ekit/scenarios/, then
`check`). Exit 0 with the check's lines when done may be reported; 1 with what to do instead. `finish --hook` is the
same check as an agent's stop hook (stdin: the hook payload): a stop whose last message is not a `## Finish: done`
report passes, as does the stop right after a block (stop_hook_active); a payload with no last message counts as a
done claim. A refusal is `{"decision": "block", "reason": ...}` on stdout, the form Claude Code and Copilot read.

`task-verify.py [--repo DIR] install-pre-push` installs a git pre-push hook that runs `check` (opt-in; installing again
updates it). A pre-push hook that ekit did not write is never replaced: the install stops and names the line to add
to that hook instead.

Commands and runs sit in the repo's common git dir (<git dir>/ekit/, or $EKIT_STATE/verify/<repo key>/): the hook
process and a sandboxed Bash command agree on that place, and a linked worktree shares it with the main checkout.
A sandbox that keeps the git dir read-only cannot write there: `declare` and `run` then exit 3 and say so, and the
same command outside the sandbox is the next step.
One record per tree (#141): a run replaces the command's earlier run on the same tree only, so a pass stays good for
the tree it ran on. The tree hash is the scenario runner's: a commit alone changes nothing.
Whose run counts (#298, why_not):
- The runs on the files as they are come first, whichever checkout made them. A command is green by its own pass, or
  by a covering command's that came after any failed run of its own: `passed on these files`. With no such pass, a
  failed run of either is why it is not green, whatever a run on other files gave. An n/a run is neither: a failed run
  on the same files stays.
- With none of these, the main checkout may rest on a pass in a linked worktree (an orchestrator's unit) while that
  worktree's files are still the ones it passed on and the pass counts there by the same rule: `passed in the worktree
  <path>, unchanged since`.
- A linked worktree rests on no other checkout: without a run on its own files its command is not green.
"""
import contextlib
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # -I drops the script dir from sys.path

import launcher  # noqa: E402 - the sys.path line above has to run first
import scenarios  # noqa: E402 - imported after the sys.path line above, like the one before it
import shells  # noqa: E402 - imported after the sys.path line above, like the one before it

def git(repo, *args):
    """stdout of a git query; empty when git fails (not a repo)."""
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout.strip()


def tree(top):
    """The tree hash of the worktree at `top`: empty when the worktree is gone, None when it cannot be hashed."""
    try:
        return scenarios.tree_hash(top)
    except SystemExit:
        return None


def git_dir(top, which):
    """The git dir `git rev-parse <which>` names for the checkout at `top`; git may print it relative to `top`."""
    return os.path.realpath(os.path.join(top, git(top, "rev-parse", which)))


@functools.cache
def common_dir(top):
    """The git dir all checkouts of the repo share, asked once per process: every read and write of the store needs it.
    cmd_run forgets it once its command ran, which may have moved it."""
    return git_dir(top, "--git-common-dir")


def linked(top):
    """Whether the checkout at `top` is a linked worktree (`git worktree add`): the main checkout's git dir is the
    common one, a linked worktree has its own beside it."""
    return git_dir(top, "--git-dir") != common_dir(top)


def store(top):
    """The directory that holds this repo's verify commands and runs."""
    common = common_dir(top)
    state = scenarios.env("STATE")
    if state:
        return os.path.join(state, "verify", hashlib.sha1(common.encode()).hexdigest())
    return os.path.join(common, "ekit")


def load(path, kind):
    """The JSON value in the file when it is a `kind` (list of runs, dict of sessions); else an empty one."""
    try:
        with open(path) as f:
            value = json.load(f)
    except (OSError, ValueError):
        return kind()
    return value if isinstance(value, kind) else kind()


def save(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(value, f)
    os.replace(tmp, path)


def runs_of(top):
    return load(os.path.join(store(top), "verify.json"), list)


KEEP_TREES = 20  # the latest runs of a command kept, per checkout; the removed worktrees count as one


def ran_in(top, run):
    """Whether `run` was made in the checkout at `top`: the same folder, however git and the OS spell it."""
    return os.path.realpath(run["top"]) == os.path.realpath(top)


def too_old(runs, new):
    """Those of `runs`, oldest first, that the store forgets when the run `new` comes in: of its command, the oldest ones
    in its checkout and in all removed worktrees together, KEEP_TREES each. None on the tree of `new`."""
    others = [r for r in runs if r["cmd"] == new["cmd"] and r["tree"] != new["tree"]]
    mine = [r for r in others if ran_in(new["top"], r)]
    gone = [r for r in others if r not in mine and not os.path.isdir(r["top"])]
    return mine[:max(0, len(mine) + 1 - KEEP_TREES)] + gone[:-KEEP_TREES]


def record(top, cmd, rc, shell=None, na=None, head_tree=None):
    """Replaces the earlier run of `cmd` on the same tree (one record per tree, whichever worktree ran it); runs on
    other trees stay, KEEP_TREES per checkout and as many of all removed worktrees together: one's runs never push out
    another's. na: why it could not run here (rc None); such a run says nothing about the files, so a failed one on them
    stays. head_tree: the tree of the commit HEAD was when the run started (the push gate counts a pass for a commit
    only when it ran on that commit's own files: a command may judge the commit, as R2's --head HEAD does)."""
    run = {"cmd": cmd, "top": top, "tree": tree(top), "rc": rc, "shell": shell, "head_tree": head_tree}
    if na:
        run["na"] = na
    runs = [r for r in runs_of(top) if (r["cmd"], r["tree"]) != (cmd, run["tree"]) or na and r["rc"]]
    drop = too_old(runs, run)
    runs = [r for r in runs if not any(r is d for d in drop)] + [run]
    save(os.path.join(store(top), "verify.json"), runs)


def shell_of(top, cmd):
    """The shell `cmd` was first given in ({"name", "exe"}), else the current one."""
    sh = load(os.path.join(store(top), "shells.json"), dict).get(cmd)
    return sh if isinstance(sh, dict) and sh.get("name") else shells.current()


def keep_shell(top, cmd, sh):
    """`sh` becomes the shell of `cmd` unless it has one."""
    path = os.path.join(store(top), "shells.json")
    known = load(path, dict)
    if not (isinstance(known.get(cmd), dict) and known[cmd].get("name")):
        known[cmd] = sh
        save(path, known)


def checkout(top):
    """The key the verify commands of the checkout at `top` are kept under: `branch:<name>` for the branch it has
    checked out (an unborn one too), else `worktree:<its top folder>` (a detached HEAD). The store's older keys are
    session ids, which never start so: they are never read."""
    ref = git(top, "symbolic-ref", "-q", "HEAD")
    if ref:
        return "branch:" + (ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref)
    return "worktree:" + os.path.realpath(top)


def where(key):
    """The checkout `key` names, as the messages say it."""
    kind, _, name = key.partition(":")
    return f"branch `{name}`" if kind == "branch" else f"the detached HEAD in {launcher.shown(name)}"


def keep(top, key, cmd):
    """Keep `cmd` as a verify command of the checkout `key` (checkout()); one already there stays."""
    path = os.path.join(store(top), "declared.json")
    held = load(path, dict)
    mine = held.setdefault(key, {})
    if f"cmd:{cmd}" not in mine:
        mine[f"cmd:{cmd}"] = cmd
        save(path, held)


def commands(top, key=None):
    """The verify commands of the checkout `key` (default: the one at `top`), each once."""
    mine = load(os.path.join(store(top), "declared.json"), dict).get(key or checkout(top), {})
    return sorted(set(mine.values())) if isinstance(mine, dict) else []


def spelled(words):
    """The command line the words stand for, whitespace collapsed: one word is a shell line already."""
    return " ".join((words[0] if len(words) == 1 else shlex.join(words)).split())


PYTHON = re.compile(r"(?:python[\d.]*|py)(?:\.exe)?", re.I)  # python3, python3.12, py, python.exe: a basename
PLAIN = re.compile(r"[A-Za-z0-9_./:+=-]+")  # a word no shell reads anything into: no quote, separator, expansion
# a plain name or path: led by a letter, digit, `_`, `/`, `./` or `../`, never only dots (`.`, `..`: PowerShell's
# dot-sourcing and the like), never `-` or `=` (an option; an assignment, which changes what the run finds)
COMMAND = re.compile(r"(?=.*[A-Za-z0-9_])(?:[A-Za-z0-9_/]|\.\.?/)[A-Za-z0-9_./:-]*")
MODULE = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*")  # a dotted module name
PROBE_SECONDS = 10  # what one question about the runner may take; past it, the run reads as failed
FINDS = "import importlib.util as u, sys; sys.exit(0 if u.find_spec(sys.argv[1]) else 3)"  # 3: no such module


def first_command(cmd):
    """(folders, words) when the command line is one plain simple command, after the leading `cd <dir> &&` steps
    session-start writes for a stack's folder (they give the folder, `<dir>` a plain word). Plain: split on
    whitespace, every word only letters, digits and `_ . / : + = -`, so no shell reads anything into it (no
    separator, redirect, subshell, quote, glob or expansion anywhere), and the first word a plain name or path
    (COMMAND), so no leading `NAME=value` either, in any shell. Anything else is not parsed (None): a failed run,
    never a guess."""
    words, folders = cmd.split(), []
    while words[2:3] == ["&&"] and words[0] == "cd" and PLAIN.fullmatch(words[1]):
        folders.append(words[1])
        words = words[3:]
    if not words or not all(PLAIN.fullmatch(w) for w in words) or not COMMAND.fullmatch(words[0]):
        return None
    return folders, words


def cmd_finds(word, cwd, env):
    """Whether cmd.exe, in `cwd`, finds `word`: cmd looks in its own folder first, then on PATH; a path, and a
    relative PATH entry, are that folder's, not task-verify's own."""
    if "/" in word:  # a path: a plain word holds no backslash
        return shutil.which(os.path.join(cwd, word)) is not None
    dirs = [cwd] + [os.path.join(cwd, d) for d in env.get("PATH", "").split(os.pathsep)]  # absolute entries stay
    return shutil.which(word, path=os.pathsep.join(dirs)) is not None


def python_m(words):
    """(flags, top package) of `<python> [flags] -m <module>`; None for any other command"""
    if not PYTHON.fullmatch(re.split(r"[\\/]", words[0])[-1]):
        return None
    flags, rest = [], words[1:]
    while rest:
        w = rest.pop(0)
        if w.startswith("-m"):  # `-m pkg` or `-mpkg`
            module = w[2:] or (rest[0] if rest else "")
            return (flags, module.split(".")[0]) if MODULE.fullmatch(module) else None
        if w in ("-X", "-W") and rest:
            flags += [w, rest.pop(0)]
        elif w.startswith("-") and not w.startswith("-c"):
            flags.append(w)
        else:
            return None  # a script, -c, or no -m: not a module run
    return None


def probe(argv, cwd, env):
    """the exit code of one bounded question; None when it could not be asked or did not answer in time"""
    try:
        return subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=PROBE_SECONDS).returncode
    except (OSError, subprocess.SubprocessError):
        return None


def shell_lacks(exe, shell, word, cwd, env):
    """True when `shell` says it finds no command `word` (builtins, functions and aliases count as found); False
    when it finds one or cannot tell. The word is plain (first_command): no shell reads anything into it."""
    if shell in shells.PS_SHELLS:
        line = f"if (Get-Command -ErrorAction SilentlyContinue '{word}') {{ exit 0 }} else {{ exit 3 }}"
        return probe(shells.command(exe, shell, line), cwd, env) == 3
    if shell == "cmd":
        return not cmd_finds(word, cwd, env)
    # `command -v` exits 1 for none in bash and zsh, 127 in dash
    return probe(shells.command(exe, shell, f"command -v {word} >/dev/null 2>&1"), cwd, env) in (1, 127)


def finds_module(exe, shell, words, flags, pkg, cwd, env):
    """The exit of `<python as the line names it> <flags> -c <find_spec line> <pkg>` run by the run's own shell, as
    the run is started (shell, cwd, env): the python asked is the one the run's line reaches, its startup files
    (BASH_ENV, ~/.zshenv) and PATH included. 0: found, 3: no such module; anything else: no answer from that python.
    The words are plain (first_command); the find_spec line is double-quoted, one word in every shell: it holds no
    `$`, backtick, `!`, `%` or quote for bash, PowerShell or cmd to read into."""
    line = f'{" ".join([words[0], *flags])} -c "{FINDS}" {pkg}'
    return probe(shells.command(exe, shell, line), cwd, env)


def missing_runner(top, cmd, rc, exe, shell):
    """What to install when the run failed because its runner is not there; None when the runner is there (a failed
    run, whatever it printed), the run passed, or it cannot be told. Asked after a failing exit, and only of a line
    that is one plain simple command (first_command; `a && b`, `a; b`, `NAME=x a`, a redirect, quote or `$` is never
    asked). Every question goes through the run's own shell, started as the run is (shell, folder, environment),
    so it finds what the run finds:
    - `<python> [flags] -m <module>`: that shell runs `<python> [flags] -c <find_spec>` for the module's top package
      (finds_module); 3 is no such module, 9009 no Python (the Windows Store stub, or cmd finding none).
    - any other command, and a python that gave no answer: after an exit that shell gives a missing command (bash,
      sh: 127; cmd: 9009; PowerShell: 1), the shell is asked whether it finds the word (shell_lacks).
    A question that fails or takes over PROBE_SECONDS reads as a failed run, never n/a."""
    if not rc:
        return None
    first = first_command(cmd)
    if not first:
        return None
    folders, words = first
    cwd, env = os.path.join(top, *folders), shells.env_for(exe, shell)  # the run's own folder and environment
    module = python_m(words)
    if module:
        flags, pkg = module
        answer = finds_module(exe, shell, words, flags, pkg, cwd, env)
        if answer == 3:
            readme = "; ekit's README § Development names the version CI installs" if pkg == "pytest" else ""
            return f"install module {pkg} for {' '.join([words[0], *flags])} (that Python finds no {pkg}{readme})"
        if answer == 9009:
            return f"install Python: {words[0]} ran no Python (exit 9009, the Microsoft Store stub)"
    if rc == (1 if shell in shells.PS_SHELLS else 9009 if shell == "cmd" else 127):
        if shell_lacks(exe, shell, words[0], cwd, env):
            return f"install {words[0]} ({shell} finds no {words[0]})"
    return None


def cmd_run(top, words):
    cmd = spelled(words)
    sh = shell_of(top, cmd)
    exe = shells.find(sh)
    if not exe:
        na = f"its shell {sh['name']} is not on this machine"
        record(top, cmd, None, sh["name"], na)
        keep_shell(top, cmd, sh)
        print(f"task-verify: `{cmd}` is n/a (env): {na}", file=sys.stderr)
        return 5
    head_tree = git(top, "rev-parse", "-q", "--verify", "HEAD^{tree}") or None
    rc = subprocess.run(shells.command(exe, sh["name"], cmd), cwd=top, env=shells.env_for(exe, sh["name"])).returncode
    common_dir.cache_clear()
    na = missing_runner(top, cmd, rc, exe, sh["name"])
    if na:
        record(top, cmd, None, sh["name"], na)
        keep_shell(top, cmd, sh)
        print(f"task-verify: `{cmd}` is n/a (env): {na}", file=sys.stderr)
        return 5
    # hashed after the run: what the command left is what the hook will see
    record(top, cmd, rc, sh["name"], head_tree=head_tree)
    keep_shell(top, cmd, sh)
    print(f"task-verify: `{cmd}` exited {rc} in {sh['name']}", file=sys.stderr)
    return rc


def cmd_declare(top, words):
    cmd, key = spelled(words), checkout(top)
    keep(top, key, cmd)
    keep_shell(top, cmd, shells.current())
    print(f"task-verify: `{cmd}` is a verify command of {where(key)}", file=sys.stderr)
    return 0


def covering(top, cmd, key):
    """The commands declared as covering `cmd` (`covers`) on the checkout `key`, in that order."""
    mine = load(os.path.join(store(top), "covers.json"), dict).get(key, {})
    return mine.get(cmd, []) if isinstance(mine, dict) else []


def cmd_covers(top, covered, words):
    """`covers COVERED -- CMD`: a pass of CMD counts for COVERED on the same files (CMD runs a superset of it, as the
    whole suite does of a unit's tests). Declared, never inferred; the checkout's own, kept like a verify command."""
    covered, cmd = spelled([covered]), spelled(words)
    path = os.path.join(store(top), "covers.json")
    held = load(path, dict)
    mine = held.setdefault(checkout(top), {}).setdefault(covered, [])
    if cmd not in mine:
        mine.append(cmd)
        save(path, held)
    print(f"task-verify: `{cmd}` covers `{covered}`: a pass of `{cmd}` on the same files counts for both",
          file=sys.stderr)
    return 0


def said_of(cmd, c, did):
    """What a run of `c` says of `cmd`: `did`, by way of the covering command when the run is not its own."""
    return did if c == cmd else f"covered by `{c}`, which {did}"


def that_count(runs, cmd):
    """Those of `runs`, all on one tree, oldest first, that say something of `cmd`: the last one of each command that
    passed or failed (an n/a run did neither). When `cmd` itself failed there, only that run and the later ones: no
    covering pass from before it counts."""
    last = {r["cmd"]: i for i, r in enumerate(runs) if r["rc"] is not None}
    since = last[cmd] if cmd in last and runs[last[cmd]]["rc"] else 0
    return [runs[i] for i in sorted(last.values()) if i >= since]


def on_these_files(here, cmd, covers):
    """why_not's answer by `here`, the runs on the files as they are, oldest first; None when none of them passed or
    failed. `cmd`'s own pass backs it, else a covering command's (that_count). With no pass that counts, the failed run
    is why not: its own, else the last covering one."""
    runs = that_count(here, cmd)
    passed = [r["cmd"] for r in runs if r["rc"] == 0]
    for c in (cmd, *covers):
        if c in passed:
            return None, said_of(cmd, c, "passed on these files")
    if not runs:
        return None
    if runs[0]["cmd"] == cmd:
        return f"the run exited {runs[0]['rc']}", None
    return f"covered by `{runs[-1]['cmd']}`, which exited {runs[-1]['rc']}", None


def in_another_worktree(passes, runs, cmd, covers):
    """What backs `cmd` by `passes`, those of `runs` made in other worktrees, oldest first: the latest one in a worktree
    whose files are still the ones it passed on, `cmd`'s own before a covering command's, when it still counts there
    (that_count). None: there is no such pass."""
    hashed = functools.cache(tree)  # each worktree once, however many passes it has
    for c in (cmd, *covers):
        for r in reversed(passes):
            if r["cmd"] == c and r["tree"] and hashed(r["top"]) == r["tree"]:
                if r in that_count([x for x in runs if x["tree"] == r["tree"]], cmd):
                    return said_of(cmd, c, f"passed in the worktree {launcher.shown(r['top'])}, unchanged since")
    return None


def why_none(runs):
    """Why none of `runs`, those of one command, oldest first, backs it: no pass or failed run is on the files as they
    are."""
    if not runs:
        return "no run recorded"
    if any(r["rc"] == 0 for r in runs):
        return "the files changed since the passing run"
    return f"n/a (env): {runs[-1]['na']}" if runs[-1].get("na") else f"the run exited {runs[-1]['rc']}"


def passes_elsewhere(top, runs, own, now):
    """The passes of `runs` the checkout at `top` may rest on beside its `own`: none in a linked worktree, nor when its
    files cannot be hashed (`now`: their tree, or None)."""
    return [r for r in runs if r["rc"] == 0 and r not in own] if now and not linked(top) else []


def why_not(top, cmd, covers=(), now=None):
    """(None, what backs it) when `cmd` is green for the checkout at `top`, else (what is missing, None). A run of a
    command declared as covering it (`covers`) speaks for it as its own does. now: `top`'s tree, when already hashed.
    The runs on the files as they are come first, whichever checkout made them. When none of them passed or failed,
    the main checkout rests on a pass in a linked worktree that has not changed since. A linked worktree rests on no
    other checkout (#298), nor does one whose files cannot be hashed. The line then says what its own runs ended in."""
    now = tree(top) if now is None else now
    runs = [r for r in runs_of(top) if r["cmd"] in (cmd, *covers)]
    here = [r for r in runs if now and r["tree"] == now]
    answer = on_these_files(here, cmd, covers)
    if answer:
        return answer
    own = [r for r in runs if ran_in(top, r)]
    others = passes_elsewhere(top, runs, own, now)
    how = in_another_worktree(others, runs, cmd, covers)
    if how:
        return None, how
    return why_none([r for r in runs if r["cmd"] == cmd and r in here + own + others]), None


def cmd_check(top):
    """Exit 1 with a line per command that is not green; 0 with a line per command naming the run that backs it."""
    key = checkout(top)
    cmds = commands(top, key)
    if not cmds:
        print(f"no verify command was declared for {where(key)}")
        return 4
    now = tree(top)
    said = [(cmd, why_not(top, cmd, covering(top, cmd, key), now)) for cmd in cmds]
    red = [f"`{cmd}`: {why}" for cmd, (why, _) in said if why]
    print("\n".join(red or [f"`{cmd}`: {how}" for cmd, (_, how) in said]))
    return 1 if red else 0


def finish_gate():
    """finish-gate.py as a module: the checks `finish` runs are its done_verdict, the Stop gate's own."""
    spec = importlib.util.spec_from_file_location("ekit_finish_gate", os.path.join(HERE, "finish-gate.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def checked(top):
    """(exit code, stdout) of `check` for `top`, in this process: what the finish gate asks a process for."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cmd_check(top)
    return rc, out.getvalue().strip()


def cmd_finish(top):
    """Exit 0 with the check's lines when a done report may be given for the files as they are; 1 with why not."""
    verdict = finish_gate().done_verdict(top, checked)
    print(f"task-verify: not done: {verdict[0]}" if verdict else checked(top)[1])
    return 1 if verdict else 0


def finish_hook(repo):
    """`finish --hook`: an agent's stop hook (stdin: its payload; Claude Code's and Copilot's field names). A refusal
    is a block decision on stdout; every other stop passes silently. Translates fields only: the check is finish's."""
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    data = data if isinstance(data, dict) else {}
    if data.get("stop_hook_active") or data.get("stopHookActive"):
        return 0  # the stop right after a block: the agent saw the reason once
    fg = finish_gate()
    msg = data.get("last_assistant_message")
    if isinstance(msg, str) and msg and fg.report_kind(data) != "done":
        return 0  # a message that is not a done report: nothing is claimed
    top = git(data.get("cwd") or repo, "rev-parse", "--show-toplevel")
    if not top:
        return 0
    verdict = fg.done_verdict(os.path.normpath(top), checked)
    if verdict:
        print(json.dumps({"decision": "block", "reason": f"[ekit] {verdict[0]}"}))
    return 0


HOOK_MARK = "# ekit pre-push hook, written by task-verify.py install-pre-push"


def pre_push_script(py, tool):
    """The pre-push hook: `check` for the checkout being pushed from; a missing task-verify.py is a refusal too."""
    q = shlex.quote
    return f"""#!/bin/sh
{HOOK_MARK}: a push waits until every verify command of
# the checkout passed on the files as they are. Push anyway, once: git push --no-verify. Installing again rewrites it.
py={q(py)}
tv={q(tool)}
if [ ! -f "$tv" ]; then
  echo "[ekit] pre-push: $tv is gone (ekit moved or updated): run install-pre-push again, or git push --no-verify" >&2
  exit 1
fi
"$py" "$tv" --repo . check >&2 && exit 0
echo "[ekit] pre-push: not pushed: the check above is not green for these files. Declare and run the verify" \
  "commands ($py $tv declare -- <command>, then run -- <command>), or push anyway: git push --no-verify" >&2
exit 1
"""


def cmd_install_pre_push(top):
    """Write the pre-push hook into the repo's hooks dir (core.hooksPath when set). Exit 0 when it is there (written
    or rewritten); 1, changing nothing, when a hook ekit did not write is there."""
    hooks = os.path.join(top, git(top, "rev-parse", "--git-path", "hooks"))
    path = os.path.join(hooks, "pre-push")
    tool = os.path.abspath(__file__).replace(os.sep, "/")
    py = sys.executable.replace(os.sep, "/")
    try:
        with open(path) as f:
            mine = HOOK_MARK in f.read()
    except OSError:
        mine = None  # no hook yet
    if mine is False:
        print(f"task-verify: {launcher.shown(path)} is a pre-push hook ekit did not write: nothing changed. To add "
              f"ekit's check to it, add the line `{shlex.quote(py)} {shlex.quote(tool)} --repo . check || exit 1` "
              "before its end.", file=sys.stderr)
        return 1
    os.makedirs(hooks, exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(pre_push_script(py, tool))
    os.chmod(path, 0o755)
    print(f"task-verify: {'rewrote' if mine else 'installed'} {launcher.shown(path)}: a push runs `check` first",
          file=sys.stderr)
    return 0


USAGE = ("usage: task-verify.py [--repo DIR] declare -- CMD... | covers COVERED -- CMD... | run -- CMD... | check | "
         "finish [--hook] | install-pre-push")
VERBS = ("declare", "run", "covers")


def _must_fit(a, bare, covered):
    """IndexError when the words from the verb on, COVERED taken out, are not what the usage line names"""
    if bare:  # check takes one word more (an older caller's session id, ignored), finish --hook
        fits = len(a) == 1 or a[0] == "check" and len(a) == 2 or a == ["finish", "--hook"]
    else:
        fits = a[0] in VERBS and a[1] == "--" and any(w.strip() for w in a[2:]) and (covered is None or covered.strip())
    if not fits:
        raise IndexError


def main():
    a = sys.argv[1:]
    if a == ["--hook"]:
        return 0  # the TaskCreated/TaskCompleted hook of ekit 0.5: an older hooks.json may still run it
    repo, old = os.getcwd(), False
    try:
        while a[0] in ("--repo", "--session"):  # either order
            if a[0] == "--repo":
                repo = os.path.abspath(a[1])
            elif not a[1]:
                raise IndexError
            else:
                old = True
            a = a[2:]
        bare = a[0] in ("check", "finish", "install-pre-push")
        covered = None
        if a[0] == "covers":  # `covers COVERED -- CMD...`: the same checks as declare's, past the covered command
            covered = a[1]
            a = ["covers"] + a[2:]
        _must_fit(a, bare, covered)
    except IndexError:  # a word is missing, or is not the one the usage line names
        print(USAGE, file=sys.stderr)
        return 2
    if old:
        print("task-verify: --session is ignored: verify commands belong to the checkout's branch", file=sys.stderr)
    if a == ["finish", "--hook"]:
        return finish_hook(repo)
    top = git(repo, "rev-parse", "--show-toplevel")
    if not top:
        print(f"task-verify: not a git repo: {repo}", file=sys.stderr)
        return 2
    if bare:
        return {"check": cmd_check, "finish": cmd_finish, "install-pre-push": cmd_install_pre_push}[a[0]](top)
    try:
        if a[0] == "covers":
            return cmd_covers(top, covered, a[2:])
        return cmd_declare(top, a[2:]) if a[0] == "declare" else cmd_run(top, a[2:])
    except OSError as e:
        verb = f"covers {shlex.quote(spelled([covered]))}" if covered else a[0]
        print(f"task-verify: nothing recorded, cannot write {e.filename}: {e.strerror}. A sandbox keeps the git dir "
              f"read-only: run it outside the sandbox, as `{launcher.line(os.path.abspath(__file__))} --repo "
              f"{launcher.shown(top)} {verb} -- {shlex.quote(spelled(a[2:]))}`.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
