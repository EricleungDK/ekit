#!/usr/bin/env python3
"""Task verification: work is checked with verify commands that were named before it was called done.

A verify command belongs to a session. It gets there in one of two ways:
- `task-verify.py [--repo DIR] [--session ID] declare -- CMD...`, run by the agent. The session is --session's ID,
  else $CLAUDE_CODE_SESSION_ID, which Claude Code sets for Bash commands. This works in every session; the commands
  ekit prints pass --session, which reads the same in bash and PowerShell.
- a task whose description carries a line ``Verify: `<command>` ``, in a harness with a task list (the hook below).
A command stays once it is there: no call takes one away, and a task keeps the command it was first seen with.

`task-verify.py [--repo DIR] run -- CMD...` runs CMD in the repo root and records its exit code with the tree hash.
The agent runs it, through the Bash tool, so the command passes the session's permission rules and sandbox.

A command line means what its shell makes of it (bash, zsh, PowerShell): the first `declare` or `run` of a command
keeps the shell it was given in (shells.current()), and every later `run` of it uses that shell, whichever shell
calls `run`. A command whose shell this machine lacks is not run: `run` exits 5, and the command reads
`n/a (env)`, never a pass. So does a run that failed because its runner is not installed (#117), naming what to
install: after a failing exit of a line that is one plain command, task-verify asks whether its runner is there
(missing_runner; any other line is a failed run, never a guess), through the run's own shell started as the run is,
so it finds what the run finds: for `<python> -m <module>` that python whether it finds the module (`install
module pytest for python3 (that Python finds no pytest; ...)`), for any other command the shell whether it finds
the word (`install jq (bash finds no jq)`). A runner that is there and fails is a failed run, whatever it printed; the run's output is not read.

`task-verify.py --hook` (stdin: hook payload) is the TaskCreated and TaskCompleted hook. It runs nothing but git:
- TaskCreated: the task's Verify command becomes a command of the session.
- TaskCompleted: allowed when a recorded run of the task's command exited 0 and the tree it ran on is unchanged;
  otherwise exit 2, and the reason goes to the agent on stderr. A task without a Verify line is never gated.

`task-verify.py [--repo DIR] [--session ID] covers COVERED -- CMD...` declares that CMD runs a superset of the
session's command COVERED (the whole suite after a unit's tests): a pass of CMD on the same files then counts for
COVERED too. Declared, never inferred: with no declaration both run. It stays once there, as a verify command does.

`task-verify.py [--repo DIR] check SESSION` is the Stop gate's question at a `## Finish: done` report: did every
verify command of the session pass on the files as they are now? Exit 0 when so, with one line per command naming
the run that backs it (its own pass, or the covering command's); 1 with one line per command that did not; 4 when the
session has no verify command.

Commands and runs sit in the repo's common git dir (<git dir>/ekit/, or $EKIT_STATE/verify/<repo key>/): the hook
process and a sandboxed Bash command agree on that place, and a linked worktree shares it with the main checkout.
A sandbox that keeps the git dir read-only cannot write there: `declare` and `run` then exit 3 and say so, and the
same command outside the sandbox is the next step.
One record per tree (#141): a run replaces the command's earlier run on the same tree only, so a pass stays good for
the tree it ran on. A pass counts while the files as they are hash to that tree, or while the worktree it ran in
(each run names it) still does. The tree hash is the scenario runner's: a commit alone changes nothing.

A teammate's turn end fires TaskCompleted too (agent teams). There the block is given once per tree and reason:
a block on every try would hold the turn open for good.
"""
import hashlib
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

STATE = os.environ.get("EKIT_STATE") or os.environ.get("EK_STATE") or os.path.join(
    os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.expanduser("~/.cache/ekit"), "state"
)
LINE = re.compile(r"^[ \t]*(?:[-*][ \t]+)?\**verify:\**[ \t]*(\S.*?)[ \t]*$", re.I | re.M)
QUOTED = re.compile(r"`([^`]*)`")  # the whole value in one pair of backticks


def declared(description):
    """The command of the first `Verify:` line, whitespace collapsed; None when the text has no such line."""
    m = LINE.search(str(description))
    if not m:
        return None
    cmd = m.group(1)
    quoted = QUOTED.fullmatch(cmd)
    if quoted:
        cmd = quoted.group(1)
    return " ".join(cmd.split()) or None


def git(repo, *args):
    """stdout of a git query; empty when git fails (not a repo)."""
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout.strip()


def tree(top):
    """The tree hash of the worktree at `top`: empty when the worktree is gone, None when it cannot be hashed."""
    try:
        return scenarios.tree_hash(top)
    except SystemExit:
        return None


def store(top):
    """The directory that holds this repo's verify commands and runs."""
    common = os.path.realpath(os.path.join(top, git(top, "rev-parse", "--git-common-dir")))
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


KEEP_TREES = 20  # runs kept per command: one per tree, the latest trees


def record(top, cmd, rc, shell=None, na=None):
    """Replaces the earlier run of `cmd` on the same tree (one record per tree, whichever worktree ran it); runs on
    other trees stay. na: why it could not run here (rc None)."""
    run = {"cmd": cmd, "top": top, "tree": tree(top), "rc": rc, "shell": shell}
    if na:
        run["na"] = na
    runs = [r for r in runs_of(top) if (r["cmd"], r["tree"]) != (cmd, run["tree"])]
    mine = [r for r in runs if r["cmd"] == cmd]
    drop = mine[:max(0, len(mine) + 1 - KEEP_TREES)]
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


def keep(top, session, key, cmd):
    """The session's command under `key`: the one already there, else `cmd`, which is then kept (None is not)."""
    path = os.path.join(store(top), "declared.json")
    sessions = load(path, dict)
    mine = sessions.setdefault(session, {})
    if key not in mine and cmd:
        mine[key] = cmd
        save(path, sessions)
    return mine.get(key)


def commands(top, session):
    """The session's verify commands, each once."""
    return sorted(set(load(os.path.join(store(top), "declared.json"), dict).get(session, {}).values()))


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
    rc = subprocess.run(shells.command(exe, sh["name"], cmd), cwd=top, env=shells.env_for(exe, sh["name"])).returncode
    na = missing_runner(top, cmd, rc, exe, sh["name"])
    if na:
        record(top, cmd, None, sh["name"], na)
        keep_shell(top, cmd, sh)
        print(f"task-verify: `{cmd}` is n/a (env): {na}", file=sys.stderr)
        return 5
    record(top, cmd, rc, sh["name"])  # hashed after the run: what the command left is what the hook will see
    keep_shell(top, cmd, sh)
    print(f"task-verify: `{cmd}` exited {rc} in {sh['name']}", file=sys.stderr)
    return rc


def cmd_declare(top, words, session=None):
    """session: --session's value, else $CLAUDE_CODE_SESSION_ID."""
    session = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        print("task-verify: CLAUDE_CODE_SESSION_ID is not set: run this as a Claude Code Bash command, or set it to "
              "the session id", file=sys.stderr)
        return 2
    cmd = spelled(words)
    keep(top, session, f"cmd:{cmd}", cmd)
    keep_shell(top, cmd, shells.current())
    print(f"task-verify: `{cmd}` is a verify command of this session", file=sys.stderr)
    return 0


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def write(path, text):
    os.makedirs(STATE, exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def covering(top, session, cmd):
    """The commands the session declared as covering `cmd` (`covers`), in the order declared."""
    return load(os.path.join(store(top), "covers.json"), dict).get(session, {}).get(cmd, [])


def cmd_covers(top, covered, words, session=None):
    """`covers COVERED -- CMD`: a pass of CMD counts for COVERED on the same files (CMD runs a superset of it, as the
    whole suite does of a unit's tests). Declared, never inferred; the session's own, kept like a verify command."""
    session = session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        print("task-verify: CLAUDE_CODE_SESSION_ID is not set: run this as a Claude Code Bash command, or set it to "
              "the session id", file=sys.stderr)
        return 2
    covered, cmd = spelled([covered]), spelled(words)
    path = os.path.join(store(top), "covers.json")
    sessions = load(path, dict)
    mine = sessions.setdefault(session, {}).setdefault(covered, [])
    if cmd not in mine:
        mine.append(cmd)
        save(path, sessions)
    print(f"task-verify: `{cmd}` covers `{covered}`: a pass of `{cmd}` on the same files counts for both",
          file=sys.stderr)
    return 0


def why_not(top, cmd, covers=(), now=None):
    """(None, what backs it) when a recorded run of `cmd`, or of a command declared as covering it, passed on files
    that are still the same: the files as they are now (`top`'s tree), or the unchanged worktree it ran in.
    Else (what is missing, None). now: `top`'s tree, when already hashed."""
    now = tree(top) if now is None else now
    runs = runs_of(top)

    def passed(c):
        return any(r["cmd"] == c and r["rc"] == 0 and r["tree"] and (r["tree"] == now or tree(r["top"]) == r["tree"])
                   for r in runs)
    if passed(cmd):
        return None, "passed on these files"
    for c in covers:
        if c != cmd and passed(c):
            return None, f"covered by `{c}`, which passed on these files"
    runs = [r for r in runs if r["cmd"] == cmd]
    if not runs:
        return "no run recorded", None
    if runs[-1].get("na") and not any(r["rc"] == 0 for r in runs):
        return f"n/a (env): {runs[-1]['na']}", None
    here = [r for r in runs if now and r["tree"] == now]
    if here and here[-1]["rc"] is not None:  # a pass on these files was replaced by a later failing run
        return f"the run exited {here[-1]['rc']}", None
    if not any(r["rc"] == 0 for r in runs):
        return f"the run exited {runs[-1]['rc']}", None
    return "the files changed since the passing run", None


def cmd_check(top, session):
    """Exit 1 with a line per command that is not green; 0 with a line per command naming the run that backs it."""
    cmds = commands(top, session)
    if not cmds:
        print("no verify command was declared for this session")
        return 4
    now = tree(top)
    said = [(cmd, why_not(top, cmd, covering(top, session, cmd), now)) for cmd in cmds]
    red = [f"`{cmd}`: {why}" for cmd, (why, _) in said if why]
    print("\n".join(red or [f"`{cmd}`: {how}" for cmd, (_, how) in said]))
    return 1 if red else 0


def hook():
    data = json.load(sys.stdin)
    session, task = data.get("session_id"), data.get("task_id")
    top = git(data.get("cwd") or os.getcwd(), "rev-parse", "--show-toplevel")
    if not top:
        return 0
    cmd = keep(top, session, f"task:{task}", declared(data.get("task_description")))
    if not cmd or data.get("hook_event_name") == "TaskCreated":
        return 0
    why = why_not(top, cmd, covering(top, session, cmd))[0]
    if why is None:
        return 0
    if data.get("teammate_name"):
        name = hashlib.sha1(f"{session} {task}".encode()).hexdigest()
        seen, mark = os.path.join(STATE, f"{name}.taskblock"), f"{tree(top)} {why}"
        if read(seen) == mark:
            return 0
        write(seen, mark)
    print(f"[ekit] Task \"{data.get('task_subject')}\" is not verified for the current files: {why}. "
          f"Run `{launcher.line(os.path.abspath(__file__))} run -- {cmd}` in the checkout that holds the work, fix what it "
          "shows, and mark the task completed once it exits 0. The command is the one the task was created with: "
          "a different one is the user's call. It cannot pass here → leave the task open and report it blocked "
          "(finish skill).", file=sys.stderr)
    return 2


USAGE = ("usage: task-verify.py [--repo DIR] [--session ID] declare -- CMD... | covers COVERED -- CMD... | "
         "run -- CMD... | check SESSION | task-verify.py --hook")


def main():
    a = sys.argv[1:]
    if a == ["--hook"]:
        return hook()
    repo, session = os.getcwd(), None
    try:
        while a[0] in ("--repo", "--session"):  # either order; --session: the session id in a shell without
            if a[0] == "--repo":                # `VAR=x cmd` (PowerShell)
                repo = os.path.abspath(a[1])
            elif not a[1]:
                raise IndexError
            else:
                session = a[1]
            a = a[2:]
        check = a[0] == "check" and len(a) == 2
        covered = None
        if a[0] == "covers":  # `covers COVERED -- CMD...`: the same checks as declare's, past the covered command
            covered = a[1]
            if not covered.split():
                raise IndexError
            a = ["covers"] + a[2:]
        if not check and (a[0] not in ("declare", "run", "covers") or a[1] != "--" or not any(w.strip() for w in a[2:])):
            raise IndexError
    except IndexError:  # a word is missing, or is not the one the usage line names
        print(USAGE, file=sys.stderr)
        return 2
    top = git(repo, "rev-parse", "--show-toplevel")
    if not top:
        print(f"task-verify: not a git repo: {repo}", file=sys.stderr)
        return 2
    if check:
        return cmd_check(top, a[1])
    try:
        if a[0] == "covers":
            return cmd_covers(top, covered, a[2:], session)
        return cmd_declare(top, a[2:], session) if a[0] == "declare" else cmd_run(top, a[2:])
    except OSError as e:
        # the session id goes along for declare and covers: a shell outside the session (the user's own) lacks it
        sid = f"--session {session or os.environ.get('CLAUDE_CODE_SESSION_ID')} " if a[0] != "run" else ""
        verb = f"covers {shlex.quote(spelled([covered]))}" if covered else a[0]
        print(f"task-verify: nothing recorded, cannot write {e.filename}: {e.strerror}. A sandbox keeps the git dir "
              f"read-only: run it outside the sandbox, as `{launcher.line(os.path.abspath(__file__))} --repo "
              f"{launcher.shown(top)} {sid}{verb} -- {shlex.quote(spelled(a[2:]))}`.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
