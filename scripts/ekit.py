"""ekit: the kit's one entry command (#181). The session-start hook prints it whole (`[ekit] Entry command:`), with the
Python the hook found and the kit's path, so an agent never works out either.

    ekit.py <tool> [args...]       run scripts/<tool>.py with args, in this process: its output and exit code
    ekit.py report [--repo DIR]    the finish report's lines, ready to paste
    ekit.py rule-line [--repo DIR] [--mistake TEXT] [--evidence TEXT] [--round SHA]... LINE
                                   write a mistake-to-check result or round line as an entry of the mistake log
                                   (.ekit/mistakes/), for the agent to commit

A tool is every scripts/<name>.py with a `__main__` block, except the hooks (the scripts hooks/hooks.json runs) and
the launcher's helpers: derived from the folder, so a new script is a tool with no list to edit. A tool that refuses
(exit 2), fails or crashes ends with one `[ekit] Next:` line on stderr: what to do now, with any command in the entry
command's own form. A tool that passes prints none. The old way of calling a script (`<python> -I scripts/<tool>.py`)
works as before: the entry adds the next step and nothing else.

An install without hooks (Codex, Copilot, skills copied into a repo) has no `[ekit] Entry command:` line. FALLBACK is
the text that says how to find the entry command then: each skill on the entry command keeps a copy as its entry.md,
since a copied skill folder can read nothing outside itself. FALLBACK is the one source; a copy that differs fails
tests/py/test_entry.py.
"""
import contextlib
import datetime
import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import runpy
import subprocess
import sys
import traceback

try:
    import tomllib
except ImportError:  # Python < 3.11: read_entry's own reader of the format toml_value writes
    tomllib = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # -I drops the script dir from sys.path

import launcher  # noqa: E402 - the sys.path line above has to run first

ROOT = os.path.dirname(HERE)
SELF = os.path.abspath(__file__)
HELPERS = ("ekit", "launcher", "shells")  # a main block for a test or a hook command, not a tool an agent runs
BUILTIN = ("report", "rule-line")
ISSUES = "https://github.com/EricleungDK/ekit/issues"
USAGE = "usage: ekit.py <tool> [args...]"


FALLBACK = """# The entry command

Every ekit tool runs through one entry command. ekit's session-start hook prints it whole on the
`[ekit] Entry command:` line. Copy it from that line.

An agent without ekit's hooks (Codex, Copilot, or skills copied into a repo) has no such line. The entry command is
then the first of these that exists:

1. This skill is part of an ekit plugin when the folder that holds this skill's folder is named `skills` and has a
   `scripts/ekit.py` beside it. The entry command is then `python3 -I "<that scripts/ekit.py, as a full path>"`.
2. Otherwise it is ekit's clone in the home folder: `python3 -I "$HOME/.ekit/scripts/ekit.py"`. If `$HOME/.ekit` is
   missing, clone it once: `git clone --depth 1 https://github.com/EricleungDK/ekit "$HOME/.ekit"`.

On Windows, write `py -3` in place of `python3`. The quoted `"$HOME/..."` path reads the same in bash, zsh and
PowerShell. The entry command run with no words lists the tools.
"""
COPY = "entry.md"  # FALLBACK's copy in each skill on the entry command
NAMES_COPY = f"]({COPY})"  # a skill on the entry command links its copy


def on_entry(root):
    """the skills under root/skills whose SKILL.md links entry.md: the skills on the entry command"""
    skills = os.path.join(root, "skills")
    found = []
    for name in sorted(os.listdir(skills)):
        try:
            with open(os.path.join(skills, name, "SKILL.md"), encoding="utf-8") as f:
                if NAMES_COPY in f.read():
                    found.append(name)
        except OSError:
            continue
    return found


def drifted(root):
    """the copies (paths under root) of the skills on the entry command that are missing or differ from FALLBACK"""
    bad = []
    for name in on_entry(root):
        rel = os.path.join("skills", name, COPY)
        try:
            with open(os.path.join(root, rel), encoding="utf-8", newline="") as f:
                if f.read() == FALLBACK:
                    continue
        except OSError:
            pass  # a missing copy is a drifted one
        bad.append(rel)
    return bad


def hooks():
    """the script names hooks/hooks.json runs (each `scripts/<name>.py` in a hook command)"""
    try:
        with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return set()
    names = set()
    for groups in doc.get("hooks", {}).values():
        for g in groups:
            for h in g.get("hooks", []):
                names.update(re.findall(r"/scripts/([\w-]+)\.py", h.get("command", "")))
    return names


def tools():
    """the tools ekit runs: scripts/<name>.py with a `__main__` block, less the hooks and HELPERS; then BUILTIN"""
    skip = hooks() | set(HELPERS)
    found = []
    for name in sorted(os.listdir(HERE)):
        stem, ext = os.path.splitext(name)
        if ext != ".py" or stem in skip:
            continue
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            if 'if __name__ == "__main__":' in f.read():
                found.append(stem)
    return found + list(BUILTIN)


def entry(py=None):
    """the entry command as an agent runs it: the Python the hook found (py, else launcher.command()), -I, this file's
    path"""
    return f"{py or launcher.command()} -I {launcher.shown(SELF)}"


def repo_of(args):
    """the --repo the call names, as a command argument; `.` when none. Words after `--` are a command's own."""
    for i, a in enumerate(args[:-1]):
        if a == "--":
            break
        if a == "--repo":
            return launcher.shown(os.path.abspath(args[i + 1]))
    return "."


def verb_of(args):
    """[the first word past the leading `--repo DIR` / `--session ID` pairs], or [] when there is none"""
    i = 0
    while args[i:i + 1] in (["--repo"], ["--session"]):
        i += 2
    return args[i:i + 1]


TRIAGE = "classify it with the failure-triage skill before editing code"
REFUSED = "usage:"  # every tool's refusal prints its usage line (argparse's, or the tool's own USAGE)
UNWRITABLE = "nothing recorded, cannot write"  # task-verify's line when the sandbox keeps the git dir read-only
NOT_HERE = "is n/a (env)"  # task-verify run's line when the command's shell or runner is missing here
SANDBOX = "the sandbox keeps the git dir read-only: run the same command outside the sandbox"
RUNNER_NEXT = re.compile(r"(?m)^next: ")  # scenarios.py's own step for a verdict that is not green (#182)
FEATURES = re.compile(r"\d+ of \d+ features working")  # scenarios check's features line, on exit 0 and 1 alike


class Call:
    """a tool's call as next_step reads it: the entry command, the repo its words name, its verb, words, exit code
    and what it wrote to stderr"""

    def __init__(self, args, rc, said):
        self.entry, self.repo, self.verb = entry(), repo_of(args), verb_of(args)
        self.args, self.rc, self.said = args, rc, said


def task_verify_step(c):
    if UNWRITABLE in c.said:
        return f"{SANDBOX}, as the line above spells it."
    if c.verb == ["run"]:
        if NOT_HERE in c.said:
            return ("this machine lacks what the line above names: install it and run again, or list the command "
                    "as verification debt (`<cmd> → <reason> → <where to rerun>`).")
        return f"the command failed: {TRIAGE}, then run it again the same way."
    if c.rc == 4:
        return (f"declare the branch's verify commands first: `{c.entry} task-verify --repo {c.repo} declare -- "
                f"'<command>'` once per command (its test, build and lint), then run each with `run --`.")
    if c.verb in (["check"], ["finish"]):
        return (f"make each command named above pass on the files as they are: fix what is red ({TRIAGE}), run "
                f"it with `{c.entry} task-verify --repo {c.repo} run -- '<command>'`, then `{c.entry} report --repo {c.repo}`.")
    return None


def scenarios_step(c):
    if RUNNER_NEXT.search(c.said):
        return (f"do what the runner's `next:` line above says; its commands run through this one: `{c.entry} scenarios "
                f"--repo {c.repo} <words>`.")
    if c.verb == ["check"] and c.rc == 1:
        return (f"run every scenario on the files as they are: `{c.entry} scenarios --repo {c.repo} run`, then check "
                f"again. A FAIL: {TRIAGE}.")
    if c.verb == ["run"] and c.rc == 1:
        return f"a scenario failed: {TRIAGE}, then run them all again."
    return None


def mech_review_step(c):  # #183: ci-doctor lists no exit code of doctor or drift
    if c.rc == 1 and c.verb == ["doctor"]:
        return (f"doctor gave a `fail` entry: go by its result's `mode` (ci-doctor's Diagnose step). `adopt`: do what "
                f"each entry's `hint` says, commit, then run `{c.entry} mech-review doctor --repo {c.repo}` again; `ask`: "
                f"ask the user which project, never pick one; `setup` or `repair`: follow that mode's file; null: read "
                f"the entry. A hint that asks for a newer Python: run doctor with that Python in place of the entry "
                f"command's own Python; none here: stop and report it.")
    if c.rc == 1 and c.verb == ["drift"]:
        return ("drift found a manifest no stack plan entry covers: give its folder an entry in "
                "`.ekit/stack-plan.toml` or put it under `ignore` (ci-doctor's Stack plan section), commit, then run "
                "the same drift command again.")
    return None


def mech_head_step(c):  # #184: orchestrate-agent lists no exit code of mech-head
    if c.rc == 1:
        return ("the result above has a `fail` entry: send each one, verbatim, to the agent whose head this is, with "
                "the review's must-fix findings (orchestrate-agent's review relay).")
    if c.rc == 3 and f"refused: {OPEN}" in c.said:
        return (f"run the mistake-to-check skill on each open mistake above, record its result with `{c.entry} "
                f"rule-line --repo {c.repo} --round <sha> '<result>'`, commit it (a result not committed does not count), "
                f"then run this again. Until it passes, no push.")
    if c.rc == 3 and " is not pushed (" in c.said:  # printed with --pushed only
        return ("the branch is not pushed, as the line above says. Run this call with `--pre-push` in place of "
                "`--pushed`: a pass ends with the push command, or says why there is none. Push with it, then run this "
                "call again. A detached HEAD or a missing remote gets no command: check the branch out or add the "
                "remote first. Until this call passes, no push counts as verified.")
    if c.rc == 3:
        pushed = " Until it passes, no push counts as verified." if "--pushed" in c.args else ""
        return ("the result is not the named head's: no review. Send the refusal line above, verbatim, to the agent "
                "whose review request named the head; review its next request, for the commit its worktree is at."
                + pushed)
    if c.rc == 4:
        return ("the check could not tell which commit this is: the line above says why (a remote that cannot be "
                "asked, a head that names no commit, a path that is no git worktree). Fix that and run the same call "
                "again; until it passes, no review and no push. It is no fault of the agent's: never send it to the "
                "agent.")
    if "mech-head: no result" in c.said:  # printed with exit 2 only
        return ("no mech-review result: the line above says why. A stack plan with several stacks: one call per stack, "
                "with the flags it names. A project that `stack: auto` cannot settle: never pick one; ask the user, "
                "or have the repo's mech-review caller name its `stack` and `project-dir`. A stack without mech "
                "checks: list `mech-review: unsupported stack` as verification debt and go on to review.")
    return None


STEPS = {"task-verify": task_verify_step, "scenarios": scenarios_step, "mech-review": mech_review_step,
         "mech-head": mech_head_step}  # a tool's own steps; any other tool, or a case its step leaves, gets the default


def next_step(tool, args, rc, said=""):
    """the `[ekit] Next:` text for a tool that exited rc (not 0). said: what the tool itself wrote to stderr (never a
    child's output: `task-verify run` exits with its command's own code, so the code alone cannot tell a refusal
    from a command that exited 2)."""
    if REFUSED in said:
        return (f"the words were refused: the usage line above names the ones {tool} takes. Fix the call and run it "
                f"again (`{entry()}` alone lists the tools).")
    if tool in STEPS:
        step = STEPS[tool](Call(args, rc, said))
        if step:
            return step
    return (f"{tool} exited {rc}: the lines above say why. Run any command they name; a red test or check: {TRIAGE}. "
            f"The same blocker three times (a missing tool, auth, a denied command): stop and tell the user the exact "
            f"command.")


def say_next(text):
    sys.stdout.flush()
    print(f"[ekit] Next: {text}", file=sys.stderr)


class Tee:
    """stderr as the tool writes it: passed on at once, and kept for next_step to read"""

    def __init__(self, to):
        self.to, self.kept = to, []

    def write(self, text):
        self.kept.append(text)
        return self.to.write(text)

    def flush(self):
        self.to.flush()

    def __getattr__(self, name):  # encoding, fileno, isatty, reconfigure...: the real stream's
        return getattr(self.to, name)


def crashed(tool):
    traceback.print_exc()
    say_next(f"{tool} crashed: a bug in the kit, not in your work. List `{tool}` as verification debt and report the "
             f"traceback above at {ISSUES}.")
    return 1


def run_tool(tool, args):
    """scripts/<tool>.py with args as its argv, in this process; its exit code"""
    path = os.path.join(HERE, tool + ".py")
    argv, err = sys.argv, sys.stderr
    sys.argv, sys.stderr = [path, *args], Tee(err)
    tee = sys.stderr
    try:
        runpy.run_path(path, run_name="__main__")
        rc = 0
    except SystemExit as e:  # sys.exit(): None is 0, a message is printed and is 1, as Python itself exits
        rc = e.code
        if rc is None:
            rc = 0
        elif not isinstance(rc, int):
            print(rc, file=sys.stderr)
            rc = 1
    except Exception:  # noqa: BLE001 - a crash is reported with its traceback and a next step, never swallowed
        sys.stderr = err
        return crashed(tool)
    finally:
        sys.argv, sys.stderr = argv, err
    if rc:
        say_next(next_step(tool, args, rc, "".join(tee.kept)))
    return rc


def script(name):
    """scripts/<name>.py as a module (task-verify, scenarios: not importable by name)"""
    spec = importlib.util.spec_from_file_location(f"ekit_{name.replace('-', '_')}", os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def captured(fn, *args):
    """(exit code, stdout lines) of fn(*args), its stdout caught; its stderr goes through"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(*args)
    return rc, [ln for ln in out.getvalue().splitlines() if ln.strip()]


RESULTS = ("Rule added: ", "Rule promoted: ", "Rule removed: ", "Made impossible: ", "Environment fix: ", "No check: ")
ROUND_LINE = re.compile(r"(?:Mistake|Not a mistake): ([0-9a-fA-F]{4,64}): (.+)")
RULE_OPTIONS = ("--repo", "--mistake", "--evidence", "--round", "--second-example")
RULE_USAGE = ("usage: ekit.py rule-line [--repo DIR] [--mistake TEXT] [--evidence TEXT] [--round SHA]... "
              "[--second-example ENTRY] LINE, LINE one of `Rule added: `, `Rule promoted: `, `Rule removed: `, "
              "`Made impossible: `, `Environment fix: `, `No check: ` and its text, or `Mistake: <sha>: <line>`, "
              "`Not a mistake: <sha>: <why>`; or ekit.py rule-line [--repo DIR] --seen")
LOG = ".ekit/mistakes"  # the mistake log (#219): one TOML entry file per result line, committed on the work branch
DEFAULTS = ("origin/main", "origin/master", "main", "master")  # the default branch when origin/HEAD names none


def split_repo(args):
    """(repo dir, the other words) of `[--repo DIR] words...`"""
    if args[:1] == ["--repo"] and len(args) > 1:
        return os.path.abspath(args[1]), args[2:]
    return os.getcwd(), args


def checkout_of(tv, repo):
    """the repo's top folder, as the OS spells it; None, said, when repo is in no git repo"""
    top = tv.git(repo, "rev-parse", "--show-toplevel")
    if not top:
        print(f"ekit: not a git repo: {launcher.shown(repo)}", file=sys.stderr)
        return None
    return os.path.normpath(top)


def toml_value(v):
    """v as a TOML basic string, or an array of them: JSON's escapes are TOML's, and TOML escapes DEL too"""
    if isinstance(v, list):
        return "[" + ", ".join(map(toml_value, v)) + "]"
    return json.dumps(v, ensure_ascii=False).replace("\x7f", "\\u007f")


def strings(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def parsed(text):
    """an entry file's text as a dict, every key kept (those later tools add too); a ValueError when it is no entry"""
    if tomllib:
        return tomllib.loads(text)
    lines = [ln for ln in text.split("\n") if ln.strip() and not ln.lstrip().startswith("#")]
    held = {k.strip(): json.loads(v) for k, _, v in (ln.partition("=") for ln in lines)}
    json.dumps(held, ensure_ascii=False).encode()  # JSON reads a lone surrogate's escape, which TOML forbids
    return held


def git_bytes(top, *args, stdin=None):
    """git's stdout as it stands: an entry file is UTF-8 whatever the locale; empty when git fails"""
    return subprocess.run(["git", "-C", top, *args], input=stdin, capture_output=True).stdout


def log_at(top, ref):
    """{file name: blob} of the log's files that ref holds"""
    rows = [row.partition(b"\t") for row in git_bytes(top, "ls-tree", "-z", f"{ref}:{LOG}").split(b"\0")]
    return {os.fsdecode(name): meta.split()[2] for meta, _, name in rows if b" blob " in meta}


def head_texts(top):
    """{file name: bytes} of the log's files HEAD holds, in one git call"""
    blobs, texts = log_at(top, "HEAD"), {}
    out = io.BytesIO(git_bytes(top, "cat-file", "--batch", stdin=b"".join(b + b"\n" for b in blobs.values())))
    for name in blobs:  # each: `<blob> blob <size>`, the text, a line break
        texts[name] = out.read(int(out.readline().split()[2]))
        out.readline()
    return texts


def tree_texts(top):
    """{file name: bytes, or the OSError that reading it gave} of the log's files in the working tree at top"""
    d, texts = os.path.join(top, LOG), {}
    for name in os.listdir(d) if os.path.isdir(d) else []:
        try:
            with open(os.path.join(d, name), "rb") as f:
                texts[name] = f.read()
        except OSError as e:
            texts[name] = e
    return texts


def entries(top, at_head=False):
    """{file name: entry} of the mistake log's entry files, by name: those in the working tree at top, committed or not;
    at_head: those HEAD holds. A file that does not read is skipped, said."""
    held, texts = {}, head_texts(top) if at_head else tree_texts(top)
    for n in sorted(n for n in texts if n.endswith(".toml")):
        shown = f"HEAD:{LOG}/{n}" if at_head else launcher.shown(os.path.join(top, LOG, n))
        try:
            if isinstance(texts[n], OSError):
                raise texts[n]
            e = parsed(texts[n].decode())
        except (OSError, ValueError) as err:  # TOMLDecodeError, JSONDecodeError and UnicodeDecodeError are ValueErrors
            print(f"ekit: skipped {shown}: not a mistake-log entry ({err})", file=sys.stderr)
            continue
        if isinstance(e.get("result"), str):
            held[n] = e
            if not strings(e.get("rounds", [])):
                print(f"ekit: {shown} names no round: its `rounds` is no list of strings", file=sys.stderr)
    return held


def rounds_of(e):
    """the commits an entry names; none when a hand edit left `rounds` something else"""
    return e["rounds"] if strings(e.get("rounds")) else []


class Once:
    """task-verify as tv, for one look at a repo that changes no commit and no branch: tv.git keeps each answer, so the
    functions below that need the same one (branch_base's) start git for it once"""

    def __init__(self, tv):
        self.tv, self.git = tv, functools.lru_cache(maxsize=None)(tv.git)

    def __getattr__(self, name):  # store, load...: task-verify's own
        return getattr(self.tv, name)


def default_branch(tv, top):
    """the default branch: origin/HEAD's target, else the first of DEFAULTS that exists; None when none does"""
    named = tv.git(top, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    for ref in filter(None, (named, *DEFAULTS)):  # an empty name resolves to no commit
        if tv.git(top, "rev-parse", "--verify", ref + "^{commit}"):
            return ref
    return None


def new_entries(tv, top, held):
    """those of the entries held new on the branch, by file name (so by date, one day's by their words): those the
    merge-base with the default branch does not hold (on the default branch itself, those HEAD does not hold); with no
    default branch, every entry. With none held, git is not asked"""
    if not held:
        return {}
    base = branch_base(tv, top)
    old = log_at(top, base) if base else {}
    return {n: e for n, e in held.items() if n not in old}


def new_of_each(tv, top, *sides):
    """new_entries of each of sides, the entries one side after the other; git is asked for all of them at once, as an
    entry is new by its file name alone"""
    new = new_entries(tv, top, {n: e for held in sides for n, e in held.items()})
    return [e for held in sides for n, e in held.items() if n in new]


def branch_base(tv, top):
    """the commit the branch starts from: its merge-base with the default branch; HEAD on the default branch itself;
    None with no default branch"""
    base = default_branch(tv, top)
    if base:
        here = tv.git(top, "symbolic-ref", "--short", "HEAD")
        base = "HEAD" if here == base.removeprefix("origin/") else tv.git(top, "merge-base", base, "HEAD")
    return base


ROUND_BODY = re.compile(r"(?:round|mech): \S.*")  # a fix round's body line, whole, as scripts/rounds.py reads it
FIX_BODY = re.compile(r"(?:round|mech|finding): \S.*")  # a body line that says what the commit fixes
OPEN = "Open mistake: "


def commits(top, line, carried, *which):
    """[(full sha, subject)] of the commits `git log <which>` gives, oldest first, whose body, the message less its
    first line, carries a line that matches the pattern line; with carried false, of those whose body carries none"""
    log = git_bytes(top, "log", "--reverse", "-z", "--encoding=UTF-8", "--format=%H%n%B",
                    *which)
    found = []
    for record in filter(None, log.decode(errors="replace").split("\0")):
        sha, _, message = record.partition("\n")
        subject, _, body = message.partition("\n")
        if any(line.fullmatch(ln.strip()) for ln in body.splitlines()) == carried:
            found.append((sha, subject))
    return found


def round_commits(tv, top):
    """commits' pairs of the branch's fix rounds (a `round:` or `mech:` line): those after branch_base (with none, every
    commit of HEAD)"""
    base = branch_base(tv, top)
    return commits(top, ROUND_BODY, True, f"{base}..HEAD" if base else "HEAD")


def first_review(tv, top, branch):
    """(the file that notes the first head a review of branch was asked for (#326), that head): mech-head writes it, in
    task-verify's store, a file per branch, since the units of one repo are checked at the same time. The head is ""
    with none noted, and for one that is no commit of this branch: no ancestor of HEAD (a rebase), or on the default
    branch already (a name used again after its merge)"""
    path = os.path.join(tv.store(top), "first-review", hashlib.sha256(branch.encode()).hexdigest())
    sha, base = tv.load(path, str), branch_base(tv, top)

    def holds(tip):
        return tv.git(top, "merge-base", sha, tip) == sha

    return path, sha if sha and holds("HEAD") and not (base and holds(base)) else ""


def extra_lines(tv, top):
    """an `Extra after review:` line per commit after the branch's first reviewed head that says nothing it fixes (no
    `round:`, `mech:` or `finding:` line): of the branch's own line, no merge, and not of the mistake log alone"""
    _, first = first_review(tv, top, tv.git(top, "symbolic-ref", "--short", "HEAD"))
    # with none noted the range is `..HEAD`, which holds nothing
    found = commits(top, FIX_BODY, False, "--first-parent", "--no-merges", f"{first}..HEAD",
                    f":(exclude){LOG}")
    return [f"Extra after review: {sha[:7]} {subject}" for sha, subject in found]


def open_mistakes(tv, top, tree, head=None):
    """[(sha, text)] of the `Mistake: <sha>: <text>` lines new on the branch whose commit no result entry's rounds name,
    from tree, the working tree's entries. With head, HEAD's (a push): only a result HEAD holds counts, and a line HEAD
    holds is open too, whatever the working tree did to it"""
    cited = [r for e in (tree if head is None else head).values() if e["result"].startswith(RESULTS)
             for r in rounds_of(e)]
    found = []
    for e in new_of_each(tv, top, tree, head or {}):
        m = ROUND_LINE.fullmatch(e["result"])
        if m and e["result"].startswith("Mistake: ") and m.groups() not in found:
            short = m.group(1).lower()
            sha = next((r for r in rounds_of(e) if r.startswith(short)), short)  # rule-line keeps the full sha
            if not any(r.startswith(sha) for r in cited):
                found.append(m.groups())
    return found


def rule_args(args):
    """({option: [its values]}, the line: the other words, spaces collapsed) of rule-line's words; None when an option
    has no value, or stands after the start of an unquoted line, which it may be a word of"""
    got, words, late, it = {o: [] for o in (*RULE_OPTIONS, "--seen")}, [], False, iter(args)
    for w in it:
        if w not in got:
            words.append(w)
            continue
        late = late or bool(words)
        v = w if w == "--seen" else next(it, None)
        if v is None:
            return None
        got[w].append(v)
    return None if late and len(words) > 1 else (got, " ".join(" ".join(words).split()))


def instances(top):
    """{entry path from the top: entry} of the log's past mistakes a repeat may match (#221), with no `resolved_by` yet:
    each `No check:` line, whatever stopped it, and each `Mistake: <sha>:` round line whose commit no result entry's
    rounds name (an open mistake); no symlink, which a citation would write through"""
    held = entries(top)
    cited = [r for e in held.values() if e["result"].startswith(RESULTS) for r in rounds_of(e)]

    def past(e):
        m = ROUND_LINE.fullmatch(e["result"])
        if not (m and e["result"].startswith("Mistake: ")):
            return e["result"].startswith("No check: ")
        sha = next((r for r in rounds_of(e) if r.startswith(m.group(1).lower())), m.group(1).lower())
        return not any(r.startswith(sha) for r in cited)

    return {f"{LOG}/{n}": e for n, e in held.items() if not os.path.islink(os.path.join(top, LOG, n))
            and "resolved_by" not in e and past(e)}


def own_round(tv, top, cited, rounds, line):
    """True when the cited entry is of the mistake the line handles: it names one of the line's commits (its rounds, or
    the incident a `from <sha>` names), or is the `Mistake:` line of one"""
    incident = re.search(r"\bfrom ([0-9a-fA-F]{4,64})\b", line)
    own = set(rounds)
    if incident:  # a sha that names no commit is no incident of this repo
        own |= {tv.git(top, "rev-parse", "--verify", incident.group(1) + "^{commit}")} - {""}
    m = ROUND_LINE.fullmatch(cited["result"])
    shas = rounds_of(cited) + ([m.group(1)] if m else [])  # --seen lists no `Not a mistake:` line
    return any(c and r.startswith(c.lower()) for c in shas for r in own)


def citable(tv, top, cited, open_ones, rounds, line):
    """True when the line may cite the entry at cited as its second example: one --seen lists (open_ones), in rule-line's
    form, of another round than the line's own (own_round); else False, said"""
    if not (cited in open_ones and plain(open_ones[cited])):
        print(f"ekit: nothing recorded, `{cited}` is no entry of {LOG} that --seen lists, in rule-line's form "
              "(strings and lists of strings)", file=sys.stderr)
        say_next(f"cite an entry `{entry()} rule-line --repo {launcher.shown(top)} --seen` lists, as it prints it; "
                 "none of the same mistake: record the line without `--second-example`.")
        return False
    if own_round(tv, top, open_ones[cited], rounds, line):
        print(f"ekit: nothing recorded, `{cited}` is the entry of this mistake's own round, no second example of it",
              file=sys.stderr)
        say_next("cite a past entry of the same mistake from another round, as `--seen` lists it; none: record the "
                 "line without `--second-example`.")
        return False
    return True


def plain(held):
    """True when toml_value writes the entry back as it read: bare keys, each value a string or a list of strings"""
    return all(re.fullmatch(r"[A-Za-z0-9_-]+", k) and (isinstance(v, str) or strings(v)) for k, v in held.items())


def from_top(top, path):
    """path (absolute, or from top) as --seen prints one: from top, `/` between its parts; as given when outside top"""
    folder, name = os.path.split(os.path.join(top, path.strip()))
    full = os.path.join(os.path.realpath(folder), name)  # a symlinked entry stays one: instances lists none
    return full[len(top) + 1:].replace(os.sep, "/") if full.startswith(top + os.sep) else path


def write_entries(top, files, line):
    """write {(path from top, open mode): entry}, the entry line is recorded in first; its exit code. Every text is built
    before a file is opened, and a new file goes when a later one cannot be written: the same call can run again"""
    try:
        texts = {at: "".join(f"{k} = {toml_value(v)}\n" for k, v in held.items()).encode() for at, held in files.items()}
    except UnicodeEncodeError:  # argv bytes the locale cannot decode reach here as lone surrogates
        print("ekit: nothing recorded, the line or an option's value is not UTF-8 text", file=sys.stderr)
        say_next("give the line and each option's value as UTF-8 text.")
        return 2
    made = []
    try:
        os.makedirs(os.path.join(top, LOG), exist_ok=True)
        for (file, mode), text in texts.items():
            path = os.path.join(top, file)
            out = path if mode == "x" else path + ".new"
            if out != path and os.path.lexists(out):  # a killed run's, or a symlink: never written through
                os.remove(out)
            with open(out, "xb") as f:
                made.append(out)
                f.write(text)
            if out != path:  # replaced whole: a write cut short would leave neither the old entry nor the new
                os.replace(out, path)
    except OSError as e:
        for new in made:
            os.remove(new)
        # a failed write names no file, unlike a failed open
        print(f"ekit: nothing recorded, cannot write {e.filename or path}: {e.strerror}", file=sys.stderr)
        say_next(f"{SANDBOX}.")
        return 3
    print(f"ekit: recorded in {next(iter(files))[0]}; commit it on the work branch: {line}", file=sys.stderr)
    return 0


def rule_line(args):
    """`rule-line [--repo DIR] [--mistake TEXT] [--evidence TEXT] [--round SHA]... [--second-example ENTRY] LINE`: write
    one mistake-log entry file for a mistake-to-check result line or a round line, for the agent to commit. `mistake`
    defaults to the line's text; a round line's own sha is its first round; each round is kept as its commit's full sha.
    The same line already in an entry of the working tree writes nothing, or adds each round it lacks to it when that
    entry is new on the branch. ENTRY, an entry as `rule-line --seen` prints it, is kept as `second_example`; a `Rule added:` or `Made impossible:` line citing it
    writes itself into ENTRY as `resolved_by`."""
    opts, line = rule_args(args) or (None, "")
    seen = opts and opts["--seen"]
    is_round = ROUND_LINE.fullmatch(line)
    text = is_round.group(2) if is_round else next((line[len(p):] for p in RESULTS if line.startswith(p)), None)
    if opts is None or (line if seen else text is None):  # spaces collapsed: a bare prefix lost its space
        print(RULE_USAGE, file=sys.stderr)
        say_next("record one mistake-to-check result line as the skill gives it, or a round line, in the form the "
                 "usage line above shows: the line quoted as one word, each option with its value.")
        return 2
    tv = script("task-verify")
    top = checkout_of(tv, os.path.abspath(opts["--repo"][-1]) if opts["--repo"] else os.getcwd())
    if top is None:
        return 2
    if seen:
        print("".join(f"{path}: {e['result']}\n" for path, e in instances(top).items()), end="")
        return 0
    return _record(tv, top, opts, line, is_round, text)


def _record(tv, top, opts, line, is_round, text):
    """rule_line's exit code once its line may be recorded: the line's entry, or a round added to the entry it has."""
    rounds = []
    for sha in ([is_round.group(1)] if is_round else []) + opts["--round"]:
        full = tv.git(top, "rev-parse", "--verify", sha + "^{commit}")  # git's stderr is not shown
        if not full:
            print(f"ekit: nothing recorded, no commit `{sha}` in {launcher.shown(top)}", file=sys.stderr)
            say_next("name each round by a commit of this repo (`git log` lists them): the round line's own sha and "
                     "each `--round`.")
            return 2
        rounds += [full] * (full not in rounds)
    same = {n: e for n, e in entries(top).items() if e["result"] == line}
    more = [r for r in rounds if not any(r in rounds_of(e) for e in same.values())]
    if same and not more:
        print(f"ekit: already recorded in {LOG}/{next(iter(same))}: {line}", file=sys.stderr)
        return 0
    # a new round goes into the branch's own entry of the line: one merged before is another branch's, a symlink no file
    # of the log, and the line then gets an entry of its own
    for name, held in new_entries(tv, top, same).items():
        if os.path.islink(os.path.join(top, LOG, name)):
            continue
        if not plain(held):
            print(f"ekit: nothing recorded, {LOG}/{name} holds the line but not in rule-line's form (strings and lists "
                  "of strings)", file=sys.stderr)
            say_next(f"add {', '.join(more)} to that entry's `rounds` by hand, and commit it.")
            return 2
        return write_entries(top, {(f"{LOG}/{name}", "w"): {**held, "rounds": rounds_of(held) + more}}, line)
    return _new_entry(tv, top, opts, line, text, rounds)


def _new_entry(tv, top, opts, line, text, rounds):
    """rule_line's exit code for a line no entry of this branch holds: it gets one of its own."""
    cited = from_top(top, opts["--second-example"][-1]) if opts["--second-example"] else None
    open_ones = instances(top)
    if cited is not None and not citable(tv, top, cited, open_ones, rounds, line):
        return 2
    date, branch = datetime.date.today().isoformat(), tv.git(top, "symbolic-ref", "--short", "HEAD")
    fields = {"result": line, "mistake": (opts["--mistake"] or [text])[-1],
              "evidence": (opts["--evidence"] or [""])[-1], "rounds": rounds, "date": date, "branch": branch}
    if cited is not None:
        fields["second_example"] = cited
    # the mark tells apart two lines of one day that start alike, on parallel branches too, whose merge would conflict
    mark = hashlib.sha256(f"{branch}\n{line}".encode(errors="replace")).hexdigest()[:6]
    stem, n = "-".join([date, *re.findall(r"[a-z0-9]+", line.lower())[:6], mark]), 1
    name = stem + ".toml"
    while os.path.lexists(os.path.join(top, LOG, name)):
        n += 1
        name = f"{stem}-{n}.toml"
    files = {(f"{LOG}/{name}", "x"): fields}
    if cited is not None and line.startswith(("Rule added: ", "Made impossible: ")):
        files[(cited, "w")] = {**open_ones[cited], "resolved_by": line}
    return write_entries(top, files, line)


def report(args):
    """`report [--repo DIR]`: the finish report's lines for the checkout, in the template's order: the features line,
    `Backed by:` (the scenarios' fresh PASS, then each verify command's backing run), `Env:`, the recorded rule lines,
    an `Open mistake:` line per open mistake (open_mistakes), an `Extra after review:` line per commit after the first
    review that says nothing it fixes (extra_lines); these two leave the exit code alone. Exit 0 when a done report
    may be given; 1 when not (a verify command that has not passed, or a fix round no entry covers: round_commits),
    the reasons on stderr and no `Backed by:` line (the features, Env and rule lines still print, for a blocked
    report); 2 for a call that is refused."""
    repo, rest = split_repo(args)
    if rest:
        print("usage: ekit.py report [--repo DIR]", file=sys.stderr)
        say_next(f"`{entry()} report --repo <checkout>`.")
        return 2
    tv = script("task-verify")
    top = checkout_of(tv, repo)
    if top is None:
        say_next(f"name the checkout of the work: `{entry()} report --repo <checkout>`.")
        return 2
    sc = script("scenarios")
    fresh, features = [], []
    if os.path.isdir(sc.root(top)):
        _, out = captured(sc.cmd_check, top)
        features = [ln for ln in out if FEATURES.fullmatch(ln)]
        fresh = [ln for ln in out if ln.startswith("fresh PASS")]
    return _finish_lines(tv, top, features, fresh)


def _finish_lines(tv, top, features, fresh):
    """report's lines and exit code, once the scenarios' lines are known: its features lines and their fresh PASS."""
    rc, out = captured(tv.cmd_finish, top)
    tv, held = Once(tv), entries(top)
    covered = {r for e in held.values() for r in rounds_of(e)}
    uncovered = [(sha, subject) for sha, subject in round_commits(tv, top) if sha not in covered]
    lines = list(features)
    if rc == 0 and not uncovered:
        lines.append("Backed by: " + "; ".join(fresh + out))
    lines.append(script("preflight").env_line())
    lines += [e["result"] for e in new_entries(tv, top, held).values()]
    lines += [f"{OPEN}{sha}: {text}" for sha, text in open_mistakes(tv, top, held)]
    lines += extra_lines(tv, top)
    print("\n".join(lines))
    if rc == 0 and not uncovered:
        return 0
    return _not_done(top, rc, out, uncovered)


def _not_done(top, rc, out, uncovered):
    """Says on stderr why no done report may be given yet, and what to do: 1. rc, out: what task-verify's finish said."""
    sys.stdout.flush()
    e, shown, steps = entry(), launcher.shown(top), []
    if rc:
        for ln in out:
            print(ln.removeprefix("task-verify: "), file=sys.stderr)
        steps.append(f"fix what the verify lines above name, then run this again. No verify command yet: `{e} "
                     f"task-verify --repo {shown} declare -- '<command>'`. A red or stale one: `{e} task-verify --repo {shown} run "
                     f"-- '<command>'` ({TRIAGE} when it fails). Scenarios named: `{e} scenarios --repo {shown} run`. "
                     f"It cannot pass here: the report is `## Finish: blocked`.")
    for sha, subject in uncovered:
        print(f"ekit: fix round {sha[:7]} ({subject}) is in no mistake-log entry's rounds", file=sys.stderr)
    if uncovered:
        steps.append(f"{'Account' if steps else 'account'} for each fix round named above: `{e} rule-line --repo "
                     f"{shown} 'Mistake: <sha>: <what you did, the rule it broke>'` for your own mistake, `'Not a mistake: <sha>: <why>'` for a "
                     f"bug of the task, or a mistake-to-check result with `--round <sha>`; commit the entry, then run "
                     f"this again. Its entry is there under an older sha (a rebase gives a round a new sha): record "
                     f"it again for the sha above.")
    say_next(" ".join(steps))
    return 1


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    known = tools()
    if not args:
        print(f"{USAGE}\ntools: {', '.join(known)}", file=sys.stderr)
        return 2
    tool, rest = args[0], args[1:]
    if tool not in known:
        print(f"ekit: no tool `{tool}`. Tools: {', '.join(known)}", file=sys.stderr)
        say_next(f"run one of the tools above: `{entry()} <tool> [args...]`.")
        return 2
    if tool in BUILTIN:
        try:
            return (report if tool == "report" else rule_line)(rest)
        except Exception:  # noqa: BLE001 - as run_tool: a traceback and a next step
            return crashed(tool)
    return run_tool(tool, rest)


if __name__ == "__main__":
    sys.exit(main())
