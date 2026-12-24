"""The launch code ekit's run.py scenarios share (imported; not a scenario: no run file sits beside it).

GUIDE.md walks it step by step; lib.sh is the same for run.sh files. A run.py imports it with

    sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
    import drive  # noqa: E402

cwd is the scenario's fresh temp dir, EKIT_REPO the kit under test. Everything here writes under cwd, never into
EKIT_REPO. Assertions stay in the run.py (`fail` is how one reports): these functions set up, launch and return what
they saw.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys

KIT = os.environ["EKIT_REPO"]
# a git that reads no user or system config and commits as t <t@t>, whoever runs the scenario
GIT_ID = dict(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
              GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
ENTRY = "[ekit] Entry command: "
HOOKS = ("SessionStart", "UserPromptSubmit", "PostToolUse", "PostToolUseFailure", "Stop")  # what install.sh merges into settings
NO_PYTHON = "[ekit] no Python 3.9+ found"  # every hook's line when it finds no Python to run


def fail(msg):
    sys.exit(f"ASSERT FAILED: {msg}")


def isolated_env(state=True, home=False):
    """os.environ with GIT_ID; state: EKIT_STATE=<cwd>/state (the hooks' and tools' session state); home:
    HOME=<cwd>/home, made, so nothing reads or writes the user's home"""
    here = os.getcwd()
    env = dict(os.environ, **GIT_ID)
    if state:
        env["EKIT_STATE"] = os.path.join(here, "state")
    if home:
        env["HOME"] = os.path.join(here, "home")
        os.makedirs(env["HOME"], exist_ok=True)
    return env


def user_env():
    """the user's shell: os.environ without the outer runner's EKIT_* variables"""
    return {k: v for k, v in os.environ.items() if not k.startswith("EKIT_")}


def clone_kit(dest, env=None):
    """the kit as a developer gets it: a git clone of the tree under test at dest"""
    r = subprocess.run(["git", "clone", "-q", KIT, str(dest)], capture_output=True, text=True, env=env, timeout=300)
    if r.returncode:
        sys.exit(f"setup: git clone of the kit failed: {r.stderr}")
    return str(dest)


def user_repo(path, env):
    """a developer's own repo: git init (no commit), their name and email in its config"""
    os.makedirs(path)
    for args in (["init", "-q"], ["config", "user.email", "dev@example.com"], ["config", "user.name", "dev"]):
        r = subprocess.run(["git", *args], cwd=path, capture_output=True, text=True, env=env, timeout=300)
        if r.returncode:
            sys.exit(f"setup: git {' '.join(args)} failed: {r.stderr}")
    return path


def python_and_git_only(bin_dir):
    """a dir for PATH holding only python3 (this Python) and git: no bash, no sh, no PowerShell (POSIX: symlinks)"""
    os.makedirs(bin_dir)
    for name, exe in (("python3", sys.executable), ("git", shutil.which("git"))):
        os.symlink(os.path.realpath(exe), os.path.join(bin_dir, name))
    return bin_dir


def sample_repo(path, env):
    """lib.sh's mk_repo: a git repo on main with app.py, one commit, no kit yet"""
    os.makedirs(path)
    with open(os.path.join(path, "app.py"), "w", newline="\n") as f:
        f.write("print('hi')\n")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-C", path, *args], check=True, capture_output=True, env=env)
    return path


def install_kit(sample, env):
    """lib.sh's install_kit: the real user install (cloud/install.sh, bash) into the sample repo"""
    return subprocess.run(["bash", os.path.join(KIT, "cloud", "install.sh"), sample], capture_output=True, text=True,
                          env=env, timeout=120)


def ready(sample, env):
    """what proves the install took, as a list of what is missing (empty: ready): settings.json holds every kit
    hook, .claude/skills holds every kit skill, and git status shows neither"""
    missing = []
    try:
        hooks = json.load(open(os.path.join(sample, ".claude", "settings.json"))).get("hooks", {})
    except (OSError, ValueError) as e:
        hooks = {}
        missing.append(f".claude/settings.json unreadable: {e}")
    missing += [f"no {e} hook in .claude/settings.json" for e in HOOKS if not hooks.get(e)]
    for name in sorted(os.listdir(os.path.join(KIT, "skills"))):
        if not os.path.isfile(os.path.join(sample, ".claude", "skills", name, "SKILL.md")):
            missing.append(f"no .claude/skills/{name}/SKILL.md")
    st = subprocess.run(["git", "-C", sample, "status", "--porcelain"], capture_output=True, text=True, env=env)
    if st.stdout.strip():
        missing.append(f"the install shows in git status: {st.stdout.strip()}")
    return missing


def launch(sample, env):
    """Launch, Ready and Doctor in one, for a scenario that drives the kit past them: the sample repo at `sample`,
    the real install into it, ready, then the SessionStart hook; returns the entry command (argv). Exits with a
    `setup:` line naming the step that went wrong (the guide scenario asserts each step on its own)"""
    sample_repo(sample, env)
    r = install_kit(sample, env)
    if r.returncode:
        sys.exit(f"setup: install.sh exit {r.returncode}: {r.stdout}{r.stderr}")
    missing = ready(sample, env)
    if missing:
        sys.exit(f"setup: install not ready: {missing}")
    start = hook(sample, "SessionStart", "launch", env)
    entry = entry_command(context(start))
    why = doctor(start, entry, sample, env)
    if why:
        sys.exit(f"setup: not worth driving: {why}")
    return entry


def add_scenario(sample, sid, code, feature=None, md=""):
    """a documented run.py scenario `sid` (a/b: a child) in the sample's .ekit/scenarios: `code` is its run.py,
    `feature` its `- feature:` line (None: none), `md` more SCENARIO.md text; returns its folder"""
    d = os.path.join(sample, ".ekit", "scenarios", *sid.split("/"))
    os.makedirs(d, exist_ok=True)
    text = f"# {sid}\n\n- story: s\n- covers: c\n- steps: s\n- expected: e\n"
    if feature is not None:
        text += f"- feature: {feature}\n"
    with open(os.path.join(d, "SCENARIO.md"), "w", newline="\n") as f:
        f.write(text + md)
    with open(os.path.join(d, "run.py"), "w", newline="\n") as f:
        f.write(code + "\n")
    return d


def hook_cmd(sample, event):
    """lib.sh's hook_cmd: the installed command for an event, read from the sample's settings.json"""
    return json.load(open(os.path.join(sample, ".claude", "settings.json")))["hooks"][event][0]["hooks"][0]["command"]


def hook(sample, event, session, env, **fields):
    """lib.sh's hook: run the installed hook as Claude Code does (bash, the payload on stdin, cwd the sample)"""
    payload = dict(session_id=session, cwd=sample, hook_event_name=event, **fields)
    return subprocess.run(["bash", "-c", hook_cmd(sample, event)], input=json.dumps(payload), capture_output=True,
                          text=True, cwd=sample, env=env, timeout=120)


def context(r):
    """the additionalContext a SessionStart hook run printed ('' when it printed none)"""
    try:
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError, TypeError):
        return ""


def entry_command(ctx):
    """the entry command, as argv, from the session context's `[ekit] Entry command:` line (None: no such line)"""
    line = next((x for x in ctx.splitlines() if x.startswith(ENTRY)), None)
    return shlex.split(line[len(ENTRY):]) if line else None


def ekit(entry, *args, cwd, env):
    """a kit tool through the entry command: `<entry command> <tool> [args]`"""
    return subprocess.run([*entry, *args], capture_output=True, text=True, cwd=cwd, env=env, timeout=600)


def doctor(start, entry, cwd, env):
    """whether this instance is worth driving: what makes it not (empty: worth it). start: the SessionStart hook
    run. Not worth it, and only then: the hook failed or found no Python 3.9+, the context has no entry command, or
    the entry command alone does not list the scenarios tool. Preflight's `⚠` lines are advice (no bare `python`
    beside python3, git identity, a missing jq or gh): never a reason here"""
    why = []
    if start.returncode:
        why.append(f"SessionStart hook exit {start.returncode}: {start.stderr.strip()[-300:]}")
    if NO_PYTHON in start.stdout + start.stderr:
        why.append("the hooks found no Python 3.9+")
    if entry is None:
        why.append("no `[ekit] Entry command:` line in the session context")
        return why
    tools = ekit(entry, cwd=cwd, env=env)  # its usage, on stderr: a `tools:` line naming each tool
    said = (tools.stdout + tools.stderr).splitlines()
    if "scenarios" not in next((x for x in said if x.startswith("tools: ")), "").replace(",", " ").split():
        why.append(f"the entry command lists no scenarios tool: {' '.join(said)[-300:]}")
    return why


def keep(*paths):
    """cleanup keeps the evidence: copy each file or dir into EKIT_ARTIFACT_DIR before the runner removes the temp
    cwd (the runner lists what is there beside the transcript)"""
    art = os.environ["EKIT_ARTIFACT_DIR"]
    kept = []
    for p in paths:
        dest = os.path.join(art, os.path.basename(p.rstrip(os.sep)))
        if os.path.isdir(p):
            shutil.copytree(p, dest)
        else:
            shutil.copy2(p, dest)
        kept.append(dest)
    return kept
