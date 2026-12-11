"""ekit: the kit's one entry command (#181). The session-start hook prints it whole (`[ekit] Entry command:`), with the
Python the hook found and the kit's path, so an agent never works out either.

    ekit.py <tool> [args...]       run scripts/<tool>.py with args, in this process: its output and exit code
    ekit.py report [--repo DIR]    the finish report's lines, ready to paste
    ekit.py rule-line [--repo DIR] LINE
                                   record a mistake-to-check result line for the finish report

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
import importlib.util
import io
import json
import os
import re
import runpy
import sys
import traceback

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


def words_of(args):
    """the call's words less its `--repo DIR` / `--session ID` pairs, which a tool takes anywhere before `--`: the
    verb, then its own words (and from `--` on, a command's own, as given)"""
    words, i = [], 0
    while i < len(args):
        if args[i] == "--":
            return words + args[i:]
        if args[i] in ("--repo", "--session"):
            i += 2
            continue
        words.append(args[i])
        i += 1
    return words


def verb_of(args):
    """[the first word past the leading `--repo DIR` / `--session ID` pairs], or [] when there is none"""
    return words_of(args)[:1]


TRIAGE = "classify it with the failure-triage skill before editing code"
REFUSED = "usage:"  # every tool's refusal prints its usage line (argparse's, or the tool's own USAGE)
UNWRITABLE = "nothing recorded, cannot write"  # task-verify's line when the sandbox keeps the git dir read-only
NOT_HERE = "is n/a (env)"  # task-verify run's line when the command's shell or runner is missing here
SANDBOX = "the sandbox keeps the git dir read-only: run the same command outside the sandbox"
FEATURES = re.compile(r"\d+ of \d+ features working")  # scenarios check's features line, on exit 0 and 1 alike


NOT_RUN = re.compile(r"(?m)^NOT-RUN: \d+/\d+ scenarios$")  # scenarios run's verdict: nothing failed, one could not run
CANNOT_RUN = "cannot run here: "  # scenarios check's first line: the last full run failed only on what this host lacks
DEBT = ("install what its line names and run it again, or list it as verification debt (`<cmd> → <reason> → <where "
        "to rerun>`). It is never a pass.")
UNRUNNABLE = "could not run on this machine proves nothing either way: " + DEBT
NO_BASELINE = "cannot create worktree at "  # can-fail's line when it cannot check out the baseline (exit 2)
NA = re.compile(r"(?m)^N/A ")  # can-fail's and seeded's line for a scenario this host cannot run


def next_step(tool, args, rc, said="", shown=""):
    """the `[ekit] Next:` text for a tool that exited rc (not 0). said: what the tool itself wrote to stderr (never a
    child's output: `task-verify run` exits with its command's own code, so the code alone cannot tell a refusal
    from a command that exited 2). shown: what it wrote to stdout, read for the scenario runner only, whose verdict
    lines go there (a scenario's own output goes to its transcript)."""
    e, repo = entry(), repo_of(args)
    if REFUSED in said:
        return (f"the words were refused: the usage line above names the ones {tool} takes. Fix the call and run it "
                f"again (`{e}` alone lists the tools).")
    verb = verb_of(args)
    if tool == "task-verify":
        if UNWRITABLE in said:
            return f"{SANDBOX}, as the line above spells it."
        if verb == ["run"]:
            if NOT_HERE in said:
                return ("this machine lacks what the line above names: install it and run again, or list the command "
                        "as verification debt (`<cmd> → <reason> → <where to rerun>`).")
            return f"the command failed: {TRIAGE}, then run it again the same way."
        if rc == 4:
            return (f"declare the branch's verify commands first: `{e} task-verify --repo {repo} declare -- "
                    f"'<command>'` once per command (its test, build and lint), then run each with `run --`.")
        if verb in (["check"], ["finish"]):
            return (f"make each command named above pass on the files as they are: fix what is red ({TRIAGE}), run "
                    f"it with `{e} task-verify --repo {repo} run -- '<command>'`, then `{e} report --repo {repo}`.")
    if tool == "scenarios":
        again = f"`{e} scenarios --repo {repo} {' '.join(words_of(args)[:2])}` again"
        if verb == ["can-fail"] and rc == 2 and NO_BASELINE in shown:
            return ("can-fail could not check out the baseline, so nothing is proven and the criterion is not "
                    "verified: a check by hand is no `CAN-FAIL ✓`. A wrong ref: run it again with the right one. A "
                    f"read-only git dir (a sandbox): run {again.removesuffix(' again')} outside it, or list it as "
                    "verification debt (`<cmd> → <reason> → <where to rerun>`).")
        if verb in (["can-fail"], ["seeded"]) and rc == 2:
            return f"fix what the lines above name, then run {again}."
        if (verb in (["can-fail"], ["seeded"]) and rc == 4) or (verb == ["run"] and NOT_RUN.search(shown)):
            return f"a scenario that {UNRUNNABLE}"
        also = f" A scenario that {UNRUNNABLE}" if NA.search(shown) else ""  # exit 1 outranks an N/A's exit 4
        if verb == ["can-fail"] and rc == 1:
            return ("a CANNOT FAIL scenario passes without the change, so it proves nothing about it: tighten its "
                    f"assertion until it fails on the baseline, then run {again}. One that guards only behaviour "
                    f"older than the baseline may stay as it is.{also}")
        if verb == ["seeded"] and rc == 1:
            return ("a CHECKS NOTHING YET scenario passes before its feature exists, so it is not seeded: tighten its "
                    f"assertion until it fails on the repo as it is, then run {again}.{also}")
        if verb == ["check"] and rc == 1 and shown.startswith(CANNOT_RUN):
            return (f"the last full run failed only on what this machine lacks: install it and run `{e} scenarios "
                    f"--repo {repo} run` again, or give a blocked report (`## Finish: blocked`) that names each "
                    "scenario as verification debt.")
        if verb == ["check"] and rc == 1:
            return (f"run every scenario on the files as they are: `{e} scenarios --repo {repo} run`, then check again. "
                    f"A FAIL: {TRIAGE}.")
        if verb == ["run"] and rc == 1:
            return f"a scenario failed: {TRIAGE}, then run them all again."
    return (f"{tool} exited {rc}: the lines above say why. Run any command they name; a red test or check: {TRIAGE}. "
            f"The same blocker three times (a missing tool, auth, a denied command): stop and tell the user the exact "
            f"command.")


def say_next(text):
    sys.stdout.flush()
    print(f"[ekit] Next: {text}", file=sys.stderr)


class Tee:
    """a stream (stderr, stdout) as the tool writes it: passed on at once, and kept for next_step to read"""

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
    argv, err, out = sys.argv, sys.stderr, sys.stdout
    sys.argv, sys.stderr, sys.stdout = [path, *args], Tee(err), Tee(out)
    err_kept, out_kept = sys.stderr, sys.stdout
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
        sys.stderr, sys.stdout = err, out
        return crashed(tool)
    finally:
        sys.argv, sys.stderr, sys.stdout = argv, err, out
    if rc:
        say_next(next_step(tool, args, rc, "".join(err_kept.kept), "".join(out_kept.kept)))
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


RULE_PREFIXES = ("Rule added: ", "Rule promoted: ", "Rule removed: ")
RULE_USAGE = "usage: ekit.py rule-line [--repo DIR] 'Rule added: ...' (or 'Rule promoted: ...', 'Rule removed: ...')"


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


def rules_path(tv, top):
    return os.path.join(tv.store(top), "rules.json")


def rule_lines(tv, top):
    """the rule lines recorded for the checkout at top (its branch, as its verify commands are kept), in order"""
    held = tv.load(rules_path(tv, top), dict).get(tv.checkout(top))
    return [ln for ln in held if isinstance(ln, str)] if isinstance(held, list) else []


def rule_line(args):
    """`rule-line [--repo DIR] LINE`: keep one mistake-to-check result line for the checkout's finish report. Only the
    three lines that change a rule are kept (the finish report lists those); the same line twice is kept once."""
    repo, words = split_repo(args)
    line = " ".join(" ".join(words).split())
    if not line.startswith(RULE_PREFIXES):  # spaces collapsed: a prefix with nothing after it lost its space
        print(RULE_USAGE, file=sys.stderr)
        say_next("record only a `Rule added:`, `Rule promoted:` or `Rule removed:` line, as mistake-to-check gave it; "
                 "any other result line (`No check:`, `Made impossible:`, `Environment fix:`) is not a finish report "
                 "line.")
        return 2
    tv = script("task-verify")
    top = checkout_of(tv, repo)
    if top is None:
        return 2
    lines = rule_lines(tv, top)
    if line not in lines:
        held = tv.load(rules_path(tv, top), dict)
        held[tv.checkout(top)] = lines + [line]
        try:
            tv.save(rules_path(tv, top), held)
        except OSError as e:
            print(f"ekit: nothing recorded, cannot write {e.filename}: {e.strerror}", file=sys.stderr)
            say_next(f"{SANDBOX}.")
            return 3
    print(f"ekit: recorded for the finish report of {tv.where(tv.checkout(top))}: {line}", file=sys.stderr)
    return 0


def report(args):
    """`report [--repo DIR]`: the finish report's lines for the checkout, in the template's order: the features line,
    `Backed by:` (the scenarios' fresh PASS, then each verify command's backing run), `Env:`, the recorded rule lines.
    Exit 0 when a done report may be given; 1 when not, the reason on stderr and no `Backed by:` line (the features,
    Env and rule lines still print, for a blocked report); 2 for a call that is refused."""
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
    rc, out = captured(tv.cmd_finish, top)
    lines = list(features)
    if rc == 0:
        lines.append("Backed by: " + "; ".join(fresh + out))
    lines.append(script("preflight").env_line())
    lines += rule_lines(tv, top)
    print("\n".join(lines))
    if rc == 0:
        return 0
    sys.stdout.flush()
    for ln in out:
        print(ln.removeprefix("task-verify: "), file=sys.stderr)
    e, shown = entry(), launcher.shown(top)
    say_next(f"fix what the line above names, then run this again. No verify command yet: `{e} task-verify --repo "
             f"{shown} declare -- '<command>'`. A red or stale one: `{e} task-verify --repo {shown} run -- "
             f"'<command>'` ({TRIAGE} when it fails). Scenarios named: `{e} scenarios --repo {shown} run`. It cannot "
             f"pass here: the report is `## Finish: blocked`.")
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
