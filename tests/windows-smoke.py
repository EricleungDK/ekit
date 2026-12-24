"""Windows smoke: ekit in the real shells of a Windows machine, where the unit tests (tests/py) fake them.

    python tests/windows-smoke.py      (locally: verify step (a); no CI job runs the shell and hook checks)
    python tests/windows-smoke.py mech (the mech-review checks below alone, #108; CI: the tests workflow's windows-mech
                                        job, once the owner adds it)

Each check prints `ok` or `FAIL`; exit 1 when any fails. Not Windows: nothing to check, exit 0.
- the hook command in plain PowerShell: python3, py -3, python in that order, the version check, one message, stdin
  and the exit code kept, the plugin dir read from CLAUDE_PLUGIN_ROOT (a ' a $ and a space in it);
- every hooks.json hook in plain PowerShell with no Git Bash on PATH, only Python, Git's cmd dir and System32;
- task-verify: a command holding && declared in PowerShell and in Git Bash, each re-run in its own shell (found from
  the real process tree); a native exit code through PowerShell;
- shells: bash is Git Bash, never WSL's; the shell found under bash and under PowerShell; Git Bash's tools on PATH;
- a scenario timeout with only Git's cmd dir on PATH stops the whole tree in time and is a FAIL;
- run.py scenarios in plain PowerShell with no bash on PATH: a pass, a fail with its exit code, a run.ps1 beside
  them (one whose last native command fails: a FAIL with that code), and a timeout that stops the tree (a background
  child included) and is a FAIL;
- mech-review (#108): `parser-install --run` installs a pip-declared parser (a local wheel, no index) into the
  Windows venv layout and `red` finds it (R1 and R4 pass on the parser's facts, B1); a parser that exits 3 makes R1
  and R4 n/a with one CI env entry naming `exited with status 3` (B4); a package the index lacks fails install step 2,
  which R1's note names (B5); a file named `-x.mini` reaches the parser as a path (B3); the R0 runtime half (`red
  --r0`) on a Windows target OS with a project dir below the repo root passes its census and runner controls, with a
  runner listing `/` paths and one listing native `\\` paths (B2);
- the entry command (#181), in both parts: the line the SessionStart hook prints runs task-verify and report as
  printed, in plain PowerShell and in Git Bash, and a refusal's next step names the entry in its own form.
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)
import launcher  # noqa: E402 - the kit's scripts dir is put on sys.path just above
import shells  # noqa: E402 - imported after the sys.path line above, like the one before it

FAILS = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n       {detail}"))
    if not ok:
        FAILS.append(name)


def powershell():
    return shutil.which("pwsh") or shutil.which("powershell")


def git_root():
    d = os.path.dirname(os.path.realpath(shutil.which("git")))
    while d and not os.path.isdir(os.path.join(d, "cmd")) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    return d


def bare_path(*extra):
    """Python, Git's cmd dir (git.exe and no bash), PowerShell and System32: no Git Bash."""
    system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    dirs = [os.path.dirname(sys.executable), os.path.join(git_root(), "cmd"), os.path.dirname(powershell()), system32]
    return os.pathsep.join(dict.fromkeys(list(extra) + dirs))


def ps(command, env, cwd=None, stdin=""):
    r = subprocess.run([powershell(), "-NoProfile", "-NonInteractive", "-Command", command], input=stdin.encode(),
                       capture_output=True, env=env, cwd=cwd, timeout=300)
    return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")


def claude_code_fills(cmd, root):
    """What Claude Code does to a hook command before PowerShell: ${CLAUDE_PLUGIN_ROOT} becomes the path, pasted
    unescaped (the command reads the env var instead, so nothing is pasted into it)."""
    return cmd.replace("${CLAUDE_PLUGIN_ROOT}", root)


def odd_kit(tmp):
    """A copy of the kit at a path holding a ' a $ and a space."""
    kit = os.path.join(tmp, "O'Brien $HOME kit")
    shutil.copytree(SCRIPTS, os.path.join(kit, "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(kit, "hooks"))
    return kit


def launcher_in_powershell(tmp):
    print("launcher: the hook command in PowerShell")
    kit = os.path.join(tmp, "O'Brien $HOME probe")
    os.makedirs(os.path.join(kit, "scripts"))
    with open(os.path.join(kit, "scripts", "probe.py"), "w") as f:
        f.write("import os, sys\nprint('ran', os.environ.get('EKIT_PY'), sys.argv[1:], repr(sys.stdin.read()))\n"
                "sys.exit(2)\n")
    bin_ = os.path.join(tmp, "bin")
    os.mkdir(bin_)

    def fake(name, old):
        run = (f'if "%1"=="-3" shift\r\n"{sys.executable}" %1 %2 %3 %4 %5 %6 %7 %8 %9\r\n' if name == "py"
               else f'"{sys.executable}" %*\r\n')
        with open(os.path.join(bin_, name + ".cmd"), "w", newline="") as f:
            f.write("@echo off\r\n" + ("exit /b 1\r\n" if old else run + "exit /b %ERRORLEVEL%\r\n"))

    cmd = claude_code_fills(launcher.hook_command("probe.py", "--hook"), kit)
    env = dict(os.environ, PATH=os.pathsep.join([bin_, os.path.dirname(powershell()),
                                                 os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")]),
               CLAUDE_PLUGIN_ROOT=kit, PYTHONUTF8="1")
    env.pop("EKIT_PY", None)
    payload = '{"a": "caf\u00e9"}'
    fake("python3", True)
    fake("py", False)
    fake("python", False)
    rc, out, err = ps(cmd, env, stdin=payload)
    check("python3 too old → py -3; stdin, args and exit code kept",
          (rc, out.strip()) == (2, f"ran py -3 ['--hook'] {payload!r}"), (rc, out, err))
    os.remove(os.path.join(bin_, "py.cmd"))
    rc, out, err = ps(cmd, env, stdin=payload)
    check("no py → python", (rc, out.strip()) == (2, f"ran python ['--hook'] {payload!r}"), (rc, out, err))
    os.remove(os.path.join(bin_, "python.cmd"))
    rc, out, err = ps(cmd, env, stdin=payload)
    check("no Python 3.9+ → exit 1 and one message",
          rc == 1 and err.strip().splitlines()[-1:] == [launcher.MESSAGE], (rc, out, err))


def hooks_in_plain_powershell(tmp):
    print("hooks: every hooks.json command in plain PowerShell, no Git Bash on PATH")
    kit = odd_kit(tmp)
    repo = os.path.join(tmp, "repo")
    os.mkdir(repo)
    env = {k: v for k, v in os.environ.items() if k not in ("EKIT_PY", "EKIT_SHELL", "MSYSTEM", "SHELL")}
    env.update(PATH=bare_path(), CLAUDE_PLUGIN_ROOT=kit, EKIT_STATE=os.path.join(tmp, "state"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    found = shutil.which("bash", path=env["PATH"])
    check("no Git Bash on PATH", found is None or "system32" in found.lower(), found)
    check("no sh on PATH", shutil.which("sh", path=env["PATH"]) is None, shutil.which("sh", path=env["PATH"]))
    for args in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)
    with open(os.path.join(kit, "hooks", "hooks.json")) as f:
        hooks = {e: g[0]["hooks"][0]["command"] for e, g in json.load(f)["hooks"].items()}

    def hook(event, **payload):
        data = dict({"session_id": "s1", "cwd": repo, "hook_event_name": event}, **payload)
        return ps(claude_code_fills(hooks[event], kit), env, cwd=repo, stdin=json.dumps(data))

    rc, out, err = hook("SessionStart", source="startup")
    try:
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    except ValueError:
        ctx = ""
    check("SessionStart: context with the entry command and the OS",
          rc == 0 and "[ekit] Entry command: " in ctx and "os: Windows" in ctx,
          (rc, out, err))
    check("UserPromptSubmit: arms, silent", hook("UserPromptSubmit", prompt="/ekit:orchestrate-agent x")[:2] == (0, ""))
    check("PostToolUse (Skill): arms, silent",
          hook("PostToolUse", tool_name="Skill", tool_input={"skill": "ekit:orchestrate-agent"},
               tool_response={"success": True, "commandName": "ekit:orchestrate-agent"})[:2] == (0, ""))
    rc, out, err = hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "jq .a x"},
                        error="bash: jq: command not found")
    check("PostToolUseFailure: a hint", rc == 0 and "jq missing" in out, (rc, out, err))
    check("no task hook: declaring is explicit", not {"TaskCreated", "TaskCompleted"} & set(hooks), sorted(hooks))
    rc, out, err = hook("Stop", stop_hook_active=False)
    check("Stop: nothing changed → allowed", (rc, out) == (0, ""), (rc, out, err))


def hooks_in_git_bash(tmp):
    print("hooks: every hooks.json command in Git Bash, the plugin dir as Claude Code gives it there (/c/...)")
    kit = os.path.join(tmp, "gb", "O'Brien $HOME kit")
    os.makedirs(os.path.dirname(kit))
    shutil.copytree(os.path.join(tmp, "O'Brien $HOME kit"), kit)
    repo = os.path.join(tmp, "gbrepo")
    os.mkdir(repo)
    bash = shells.find("bash")
    git = git_root()
    env = {k: v for k, v in os.environ.items() if k not in ("EKIT_PY", "EKIT_SHELL")}
    env.update(PATH=os.pathsep.join([os.path.join(git, "usr", "bin"), os.path.join(git, "mingw64", "bin"),
                                     os.path.dirname(sys.executable), os.path.join(git, "cmd")]),
               EKIT_STATE=os.path.join(tmp, "gbstate"), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    unix = subprocess.run([bash, "-c", 'cygpath -u "$1"', "-", kit], capture_output=True, text=True,
                          env=env).stdout.strip()
    env["CLAUDE_PLUGIN_ROOT"] = unix
    check("the root is the /c/... form, a ' in it", unix.startswith("/") and "'" in unix, unix)
    for args in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)
    with open(os.path.join(kit, "hooks", "hooks.json")) as f:
        hooks = {e: g[0]["hooks"][0]["command"] for e, g in json.load(f)["hooks"].items()}

    def hook(event, **payload):
        data = dict({"session_id": "g1", "cwd": repo, "hook_event_name": event}, **payload)
        r = subprocess.run([bash, "-c", claude_code_fills(hooks[event], unix)], input=json.dumps(data).encode(),
                           capture_output=True, env=env, cwd=repo, timeout=300)
        return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")

    rc, out, err = hook("SessionStart", source="startup")
    check("SessionStart in Git Bash: context with the entry command", rc == 0 and "[ekit] Entry command: " in out,
          (rc, out, err))
    rc, out, err = hook("Stop", stop_hook_active=False)
    check("Stop in Git Bash: nothing changed → allowed", (rc, out) == (0, ""), (rc, out, err))


def printed_paths_in_both_shells(tmp):
    print("printed paths: each form read the same in bash and in PowerShell")
    bash = shells.find("bash")
    echo = "import sys; print(sys.argv[1])"
    for path in ("C:/a/my kit/x.py", "C:/a/O'Brien kit/x.py", "C:/a/my $HOME `b kit/x.py"):
        arg = launcher.shown(path)
        rb = subprocess.run([bash, "-c", f"\"{sys.executable.replace(chr(92), '/')}\" -c '{echo}' {arg}"],
                            capture_output=True, text=True, env=shells.env_for(bash, "bash"))
        rc, out, err = ps(f"& '{sys.executable}' -c '{echo}' {arg}", dict(os.environ))
        check(f"{arg}: bash and PowerShell both read {path}",
              rb.stdout.strip() == path and out.strip() == path, (rb.stdout, rb.stderr, out, err))


def verify_shells(tmp):
    print("task-verify: each command re-run in the shell it was declared in")
    repo = os.path.join(tmp, "vrepo")
    os.mkdir(repo)
    env = {k: v for k, v in os.environ.items() if k not in ("EKIT_SHELL", "MSYSTEM", "SHELL")}
    env.update(EKIT_STATE=os.path.join(tmp, "vstate"), CLAUDE_CODE_SESSION_ID="s1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_SYSTEM=os.devnull)
    subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True, env=env)
    with open(os.path.join(repo, "a.txt"), "w") as f:
        f.write("a\n")
    tv, py, bash = os.path.join(SCRIPTS, "task-verify.py"), sys.executable, shells.find("bash")
    slash = lambda p: p.replace("\\", "/")  # noqa: E731 - bash reads a Windows path with / only

    def in_ps(verb, line):
        return ps(f"& '{py}' -I '{tv}' {verb} -- '{line}'", dict(env, PATH=bare_path()), cwd=repo)

    def in_bash(verb, line):
        r = subprocess.run([bash, "-c", f'"{slash(py)}" -I "{slash(tv)}" {verb} -- \'{line}\'; true'], env=env,
                           cwd=repo, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    name = shells._name(powershell())
    ps_line, sh_line = "git --version && git status", "test -f a.txt && grep -q a a.txt"
    in_ps("declare", ps_line)
    in_bash("declare", sh_line)
    rc, _, err = in_ps("run", sh_line)
    check("a bash line declared in Git Bash, run from PowerShell, runs in bash", f"exited 0 in bash" in err, err)
    _, _, err = in_bash("run", ps_line)
    check(f"a && line declared in PowerShell, run from Git Bash, runs in {name}", f"in {name}" in err, err)
    _, _, err = in_ps("run", "git -C no-such-dir status")
    check("a native exit code comes through PowerShell", "exited 128 in" in err, err)


def shells_for_real():
    print("shells: on this machine")
    bash = shells.find("bash")
    check("bash is Git Bash, never WSL's launcher", bool(bash) and shells._not_wsl(bash), bash)
    ask = "import sys; sys.path.insert(0, sys.argv[1]); import shells; print(shells.current()['name'])"
    env = {k: v for k, v in os.environ.items() if k != "EKIT_SHELL"}
    py, here = sys.executable.replace("\\", "/"), SCRIPTS.replace("\\", "/")
    r = subprocess.run([bash, "-c", f'"{py}" -c "{ask}" "{here}"; true'], capture_output=True, text=True, env=env)
    check("a Python started from bash finds bash", r.stdout.strip() == "bash", (r.stdout, r.stderr))
    rc, out, err = ps(f"& '{sys.executable}' -c \"{ask}\" '{SCRIPTS}'", env)
    check("a Python started from PowerShell finds PowerShell", out.strip() == shells._name(powershell()), (out, err))
    r = subprocess.run(shells.command(bash, "bash", "grep -q x <<< x && sed --version >/dev/null && exit 6"),
                       env=shells.env_for(bash, "bash", {"PATH": os.path.dirname(sys.executable)}))
    check("Git Bash finds its own tools whatever PATH it is given; the exit code comes through", r.returncode == 6,
          r.returncode)


def scenario_timeout(tmp):
    print("scenarios: a timeout with only Git's cmd dir on PATH")
    repo = os.path.join(tmp, "srepo")
    d = os.path.join(repo, ".ekit", "scenarios", "slow")
    os.makedirs(d)
    with open(os.path.join(d, "SCENARIO.md"), "w") as f:
        f.write("- story: s\n")
    with open(os.path.join(d, "run.sh"), "w", newline="\n") as f:
        f.write("(sleep 30; echo late) &\nsleep 30\n")
    env = dict(os.environ, PATH=bare_path(), EKIT_SCENARIO_TIMEOUT="2", EKIT_STATE=os.path.join(tmp, "sstate"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "s"]):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)
    t0 = time.time()
    r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "scenarios.py"), "--repo", repo, "run"], env=env,
                       capture_output=True, text=True, timeout=120)
    took = time.time() - t0
    check("FAIL timeout, no traceback", "FAIL slow: timeout after 2s" in r.stdout and "Traceback" not in r.stderr,
          (r.stdout, r.stderr))
    check("the whole tree stopped in time (Git\\bin\\bash.exe starts the real shell: both in the job)", took < 20, took)


def scenario_run_py(tmp):
    print("scenarios: run.py in plain PowerShell, no bash on PATH")
    # a ', a $ and [ ]: each run.ps1 is called as that very file. The runner takes pwsh first, so on a machine with
    # pwsh (GitHub's runner) this covers pwsh 7, which looks the literal path up; Windows PowerShell 5.1's escaped
    # form runs only where pwsh is missing, and is covered by reading PowerShell's source only
    repo = os.path.join(tmp, "py'repo $x [1]")
    mark = os.path.join(tmp, "late-child")
    child = f"import time; time.sleep(6); open({mark!r}, 'w')"
    for sid, run_file, text in (
            ("a/pass", "run.py", "import os\nprint('hi')\n"
                                 "open(os.path.join(os.environ['EKIT_ARTIFACT_DIR'], 'shot.png'), 'w').write('png')\n"),
            ("a/fail", "run.py", "import sys\nsys.exit(3)\n"),
            ("a/ps", "run.ps1", "Write-Output 'from PowerShell'\nexit 0\n"),
            ("a/psfail", "run.ps1", "Write-Output 'the last native command fails, no exit'\ngit -C no-such-dir status\n"),
            ("slow", "run.py", f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\n"
                               "time.sleep(30)\n")):
        d = os.path.join(repo, ".ekit", "scenarios", *sid.split("/"))
        os.makedirs(d)
        for name, body in (("SCENARIO.md", "- story: s\n"), (run_file, text)):
            with open(os.path.join(d, name), "w", newline="\n") as f:
                f.write(body)
    env = {k: v for k, v in os.environ.items() if k not in ("EKIT_SCENARIO_TIMEOUT", "MSYSTEM", "SHELL")}
    env.update(PATH=bare_path(), EKIT_STATE=os.path.join(tmp, "pystate"), GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_SYSTEM=os.devnull)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "s"]):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)
    found = shutil.which("bash", path=env["PATH"])
    check("no Git Bash on PATH", found is None or "system32" in found.lower(), found)
    run = (f"& {shells.ps_call_path(sys.executable, shells._name(powershell()))} -I {shells.ps_literal(os.path.join(SCRIPTS, 'scenarios.py'))} "
           f"--repo {shells.ps_literal(repo)} run")
    rc, out, err = ps(run + " a", env)
    check("a run.py passes, a run.py fails with its exit code, a run.ps1 runs in PowerShell",
          rc == 1 and "PASS a/pass" in out and "FAIL a/fail: exit 3" in out and "PASS a/ps" in out
          and "FAIL: 2/4 scenarios" in out and "Traceback" not in err, (rc, out, err))
    check("a run.ps1 whose last native command fails is a FAIL with that exit code (not -File's 0)",
          "FAIL a/psfail: exit 128" in out, (rc, out, err))
    t0 = time.time()
    rc, out, err = ps(run + " slow", dict(env, EKIT_SCENARIO_TIMEOUT="2"))
    took = time.time() - t0
    check("a run.py timeout is a FAIL, in time", rc == 1 and "FAIL slow: timeout after 2s" in out and took < 30,
          (rc, out, err, took))
    time.sleep(8)
    check("the run.py's background child was stopped with it", not os.path.exists(mark), mark)


def engine(*argv, env=None, cwd=None):
    """scripts/mech-review.py with argv, as CI's steps run it: (exit code, stdout, stderr)."""
    r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "mech-review.py"), *argv], capture_output=True,
                       env=env, cwd=cwd, timeout=600)
    return r.returncode, r.stdout.decode(errors="replace"), r.stderr.decode(errors="replace")


def git_repo(path, *commits):
    """a git repo at path with one commit per {relpath: text} (each laid over the last): the commits' shas."""
    os.makedirs(path)
    git = ["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
    shas = []
    for files in commits:
        for rel, text in files.items():
            full = os.path.join(path, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", newline="\n") as f:
                f.write(text)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-qm", "c"], check=True)
        shas.append(subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                                   text=True).stdout.strip())
    return shas


def mini_facts_wheel(at, name="mini-facts", first=""):
    """a wheel of `name` 1.0.0 (written by hand: no build tool, no network) whose console script runs first (lines of
    Python, e.g. an early exit), then the stub parser tests/fixtures/parser/mini_facts.py; pip makes
    Scripts\\<name>.exe of it on Windows."""
    stub = os.path.join(ROOT, "tests", "fixtures", "parser", "mini_facts.py")
    mod = name.replace("-", "_")
    info = f"{mod}-1.0.0.dist-info/"
    files = {f"{mod}_pkg/__init__.py": f"import runpy, sys\n\n\ndef main():\n{first}    sys.argv = [{stub!r}] + "
                                       f"sys.argv[1:]\n    runpy.run_path({stub!r}, run_name='__main__')\n",
             info + "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n",
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: ekit-smoke\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             info + "entry_points.txt": f"[console_scripts]\n{name} = {mod}_pkg:main\n"}
    files[info + "RECORD"] = "".join(f"{p},,\n" for p in files) + info + "RECORD,,\n"
    with zipfile.ZipFile(os.path.join(at, f"{mod}-1.0.0-py3-none-any.whl"), "w") as z:
        for p, text in files.items():
            z.writestr(p, text)


PARSER_ADAPTER = """format = 1
name = "mini"
manifests = ["mini.json"]
extensions = [".mini"]
target-os = "windows"

[parser]
command = "mini-facts"
installer = "pip"
package = "mini-facts"
version = "1.0.0"

[commands]
install = ""
build = ""
lint = ""
test = "minitest"

[run]
test = ["--file", "{path}", "--only", "{name}"]

[run.outcome]
passed = '(\\d+) passed'
failed = '(\\d+) failed'
"""
# the runner: every test fails on the base's code and passes on head's, whose src/calc.mini says `fixed`
MINI_RUNNER = """import sys
fixed = "fixed" in open("src/calc.mini").read()
print("1 passed" if fixed else "1 failed")
sys.exit(0 if fixed else 1)
"""
TARGET_OS = "windows"  # the R0 check's target OS: this machine's
MINI_TEST = 'suite("Calc", {\n  test("adds", {\n    assertEquals(3, add(1, 2))\n  })\n})\n'


def parser_on_windows(tmp):
    print("mech-review: a pip-declared parser installs and R1/R4 find it (#108)")
    home, wheels = os.path.join(tmp, "parsers"), os.path.join(tmp, "wheels")
    os.makedirs(wheels)
    mini_facts_wheel(wheels)
    runner = os.path.join(tmp, "minitest.py")
    with open(runner, "w") as f:
        f.write(MINI_RUNNER)
    repo = os.path.join(tmp, "parser-repo")
    base, head = git_repo(repo, {".ekit/adapters/mini.toml": PARSER_ADAPTER, "mini.json": "{}\n",
                                 "src/calc.mini": "fn add(a, b) { a + b }\n", "tests/calc.mini": MINI_TEST},
                          {"src/calc.mini": "fn add(a, b) { a + b } # fixed\n",
                           "tests/calc.mini": MINI_TEST.replace("  })\n})", '  })\n  test("fresh", {\n    '
                                                                'assertEquals(2, add(1, 1))\n  })\n})')})
    env = dict(os.environ, EKIT_PARSER_HOME=home, PIP_NO_INDEX="1", PIP_FIND_LINKS=wheels,
               PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", MECH_TEST_STUB=runner)
    rc, out, err = engine("parser-install", "--repo", repo, "--base", base, "--stack", "mini", "--run", env=env)
    got = json.loads(out) if rc in (0, 1) and out.strip() else {}
    program = got.get("program") or ""
    check("parser-install --run installs it into the Windows venv layout (Scripts\\mini-facts.exe)",
          rc == 0 and got.get("failed") is None and program.endswith("/Scripts/mini-facts.exe")
          and os.path.isfile(program), (rc, out, err[-2000:]))
    rc, out, err = engine("red", "--repo", repo, "--base", base, "--head", head, "--stack", "mini", "--test-paths",
                          "tests/**", "--head-branch", "claude/x", env=env)
    checks = json.loads(out)["checks"] if rc in (0, 1) and out.strip() else {}
    check("red finds the parser: R1 and R4 pass on its facts",
          rc == 0 and [checks.get(c, {}).get("status") for c in ("R1", "R4")] == ["pass", "pass"], (rc, out, err))


def adapter_for(name):
    """PARSER_ADAPTER declaring the pip package `name` as its parser."""
    return PARSER_ADAPTER.replace('command = "mini-facts"', f'command = "{name}"').replace(
        'package = "mini-facts"', f'package = "{name}"')


def parser_failures_on_windows(tmp):
    print("mech-review: a failing parser, a failed install step and a path like an option (#108 B4, B5, B3)")
    home, wheels = os.path.join(tmp, "parsers-f"), os.path.join(tmp, "wheels-f")
    os.makedirs(wheels)
    mini_facts_wheel(wheels, "fail-facts", "    sys.exit(3)\n")
    mini_facts_wheel(wheels, "b3-facts", "    if sys.argv[-1].startswith('-'):\n        sys.exit(9)\n")
    runner = os.path.join(tmp, "minitest-f.py")
    with open(runner, "w") as f:
        f.write(MINI_RUNNER)
    env = dict(os.environ, EKIT_PARSER_HOME=home, PIP_NO_INDEX="1", PIP_FIND_LINKS=wheels,
               PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", MECH_TEST_STUB=runner)
    fresh = MINI_TEST.replace("  })\n})", '  })\n  test("fresh", {\n    assertEquals(2, add(1, 1))\n  })\n})')
    for name, want in (("fail-facts", "exited with status 3"), ("absent-facts", "install step 2 of 2 failed (exit 1)")):
        repo = os.path.join(tmp, f"repo-{name}")
        base, head = git_repo(repo, {".ekit/adapters/mini.toml": adapter_for(name), "mini.json": "{}\n",
                                     "src/calc.mini": "fn add(a, b) { a + b }\n", "tests/calc.mini": MINI_TEST},
                              {"src/calc.mini": "fn add(a, b) { a + b } # fixed\n", "tests/calc.mini": fresh})
        engine("parser-install", "--repo", repo, "--base", base, "--stack", "mini", "--run", env=env)
        rc, out, err = engine("red", "--repo", repo, "--base", base, "--head", head, "--stack", "mini", "--test-paths",
                              "tests/**", "--head-branch", "claude/x", env=env)
        got = json.loads(out) if rc in (0, 1) and out.strip() else {}
        checks, entries = got.get("checks", {}), got.get("entries", [])
        ci = [e for e in entries if e.get("check") == "CI" and e.get("class") == "env"]
        check(f"red with `{name}`: R1 and R4 n/a, one CI env entry, the note naming `{want}`",
              rc == 1 and [checks.get(c, {}).get("status") for c in ("R1", "R4")] == ["n/a", "n/a"] and len(ci) == 1
              and want in checks["R1"].get("note", "") and want in ci[0].get("problem", ""), (rc, out[-3000:], err[-2000:]))
    repo = os.path.join(tmp, "repo-b3")
    base, head = git_repo(repo, {".ekit/adapters/mini.toml": adapter_for("b3-facts"), "mini.json": "{}\n",
                                 "src/calc.mini": "fn add(a, b) { a + b }\n"},
                          {"-x.mini": "# lint-off unused\nfn x() { 1 }\n"})
    engine("parser-install", "--repo", repo, "--base", base, "--stack", "mini", "--run", env=env)
    rc, out, err = engine("r2", "--repo", repo, "--base", base, "--head", head, "--stack", "mini", env=env)
    problems = [e.get("problem") for e in (json.loads(out).get("entries", []) if rc in (0, 1) and out.strip() else [])]
    check("a file named -x.mini reaches the parser as a path (R2 reads its suppression; the parser exits 9 on an "
          "option-like last word)", problems == ["`lint-off unused` added without a reason"], (rc, out[-3000:], err))


def r0_runtime_on_windows(tmp):
    print("mech-review: the R0 runtime half with a project dir below the root (#108)")
    tests_py = os.path.join(ROOT, "tests", "py")
    with open(os.path.join(tests_py, "test_r0_runtime.py"), encoding="utf-8") as f:  # its runner stub, not imported
        consts = {n.targets[0].id: n.value for n in ast.parse(f.read()).body
                  if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    stub = os.path.join(tmp, "mini_runner.py")
    with open(stub, "w") as f:
        f.write(ast.literal_eval(consts["STUB"]))
    fixtures = os.path.join(ROOT, "tests", "fixtures", "adapters")
    with open(os.path.join(fixtures, "minirun.toml"), encoding="utf-8") as f:
        text = f.read()
    # without its [mutation.tool] (the file's last table): `red` runs no R3, and the fixture's tool `mut` is not on the
    # engine's list (#107), which only tests/py/_kit.fixture_tools widens, in a test process; this engine is a subprocess
    cut = text.index("\n[mutation.tool]\n")
    adapter = os.path.join(tmp, "minirun.toml")
    with open(adapter, "w") as out:
        out.write(text[:cut + 1].replace('extensions = [".mini"]\n',
                                         f'extensions = [".mini"]\ntarget-os = "{TARGET_OS}"\n', 1))
    repo = os.path.join(tmp, "r0-repo")
    base, = git_repo(repo, {"sub/mini.json": "{}\n", "sub/src/calc.mini": ast.literal_eval(consts["SRC"]),
                            "sub/tests/calc.mini": ast.literal_eval(consts["TESTS"])})
    rc, out, err = engine("red", "--repo", repo, "--base", base, "--head", base, "--stack", "minirun", "--adapter",
                          adapter, "--fixtures", os.path.join(fixtures, "minirun.r0"), "--test-paths", "sub/tests/**",
                          "--project-dir", "sub", "--r0", os.path.join(tmp, "r0-cache"),
                          env=dict(os.environ, MECH_TEST_STUB=stub))
    r0 = json.loads(out)["checks"].get("R0", {}) if rc in (0, 1) and out.strip() else {}
    check("red --r0 --project-dir sub: the run part passes (census 2/2, controls read right)",
          rc == 0 and r0.get("status") == "pass" and r0.get("census", {}).get("repo") ==
          {"found": 2, "listed": 2, "misses": []}, (rc, r0.get("note"), err[-2000:]))
    # the same runner listing paths with this machine's separator (`tests\\calc.mini` on the Windows runner):
    # r0_runtime reads them as git's. The case is real on a Windows runner only; tests/py/test_issue108_parser.py
    # WindowsProjectDir fakes the host for the same listing. Only the listing's paths change: the stub's own file walk
    # keeps `/`, which its `tests/` filter needs
    native = ast.literal_eval(consts["STUB"]).replace('print(p + " :: " + name)',
                                                      'print(p.replace("/", os.sep) + " :: " + name)')
    with open(stub, "w") as f:
        f.write(native)
    rc, out, err = engine("red", "--repo", repo, "--base", base, "--head", base, "--stack", "minirun", "--adapter",
                          adapter, "--fixtures", os.path.join(fixtures, "minirun.r0"), "--test-paths", "sub/tests/**",
                          "--project-dir", "sub", "--r0", os.path.join(tmp, "r0-cache-native"),
                          env=dict(os.environ, MECH_TEST_STUB=stub))
    r0 = json.loads(out)["checks"].get("R0", {}) if rc in (0, 1) and out.strip() else {}
    check("red --r0 --project-dir sub with a runner listing native paths: the census reads them as the repo's (2/2)",
          native != ast.literal_eval(consts["STUB"]) and rc == 0 and r0.get("status") == "pass"
          and r0.get("census", {}).get("repo") == {"found": 2, "listed": 2, "misses": []},
          (rc, r0.get("note"), err[-2000:]))


def entry_in_both_shells(tmp):
    """#181: the entry command the SessionStart hook prints runs the kit's tools as printed, in plain PowerShell (no
    Git Bash on PATH) and in Git Bash, from a kit path holding a ' and a space."""
    print("entry command: the printed line runs task-verify and report in PowerShell and in Git Bash")
    kit = os.path.join(tmp, "O'Brien entry kit")
    shutil.copytree(SCRIPTS, os.path.join(kit, "scripts"), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(kit, "hooks"))
    repo = os.path.join(tmp, "entryrepo")
    os.mkdir(repo)
    env = {k: v for k, v in os.environ.items() if k not in ("EKIT_PY", "EKIT_SHELL", "MSYSTEM", "SHELL")}
    env.update(PATH=bare_path(), CLAUDE_PLUGIN_ROOT=kit, EKIT_STATE=os.path.join(tmp, "entrystate"),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    for args in (["init", "-q"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=env)
    with open(os.path.join(kit, "hooks", "hooks.json")) as f:
        start = json.load(f)["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    rc, out, err = ps(claude_code_fills(start, kit), env, cwd=repo, stdin=json.dumps({"session_id": "e1", "cwd": repo}))
    try:
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    except ValueError:
        ctx = ""
    lines = [ln[len("[ekit] Entry command: "):] for ln in ctx.splitlines() if ln.startswith("[ekit] Entry command: ")]
    check("SessionStart prints the entry command", rc == 0 and len(lines) == 1, (rc, out, err))
    if not lines:
        return
    e, where = lines[0], launcher.shown(repo)
    rc, out, err = ps(f"{e} task-verify --repo {where} declare -- 'git status'", env, cwd=repo)
    check("PowerShell: the printed line declares a verify command", rc == 0 and "is a verify command" in err,
          (e, rc, out, err))
    rc, out, err = ps(f"{e} task-verify --repo {where} run -- 'git status'", env, cwd=repo)
    check("PowerShell: the printed line runs it", rc == 0, (rc, out, err))
    rc, out, err = ps(f"{e} report --repo {where}", env, cwd=repo)
    check("PowerShell: report prints Backed by and Env, exit 0",
          rc == 0 and "Backed by: `git status`: passed on these files" in out and "Env: " in out, (rc, out, err))
    rc, out, err = ps(f"{e} task-verify --repo {where} check; exit $LASTEXITCODE",  # -Command: else 1 for any
                      dict(env, EKIT_STATE=os.path.join(tmp, "empty")), cwd=repo)
    check("PowerShell: a refusal ends with the next step in the entry's own form",
          rc == 4 and f"{e} task-verify --repo {where} declare" in err, (rc, out, err))
    bash = shells.find("bash")
    if not bash:
        check("Git Bash is installed", False, "no bash")
        return
    r = subprocess.run([bash, "-c", f"{e} report --repo {where}"], capture_output=True, text=True,
                       env=dict(shells.env_for(bash, "bash"), EKIT_STATE=env["EKIT_STATE"]), cwd=repo)
    check("Git Bash: the same printed line runs report", r.returncode == 0 and "Backed by: " in r.stdout,
          (r.returncode, r.stdout, r.stderr))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # → in a check's name, on a pipe read as cp1252
    if os.name != "nt":
        print("windows-smoke: not Windows, nothing to check")
        return 0
    if sys.argv[1:] == ["mech"]:  # the mech-review checks alone (#108): no shell or hook check
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            parser_on_windows(tmp)
            parser_failures_on_windows(tmp)
            r0_runtime_on_windows(tmp)
            entry_in_both_shells(tmp)  # #181: the only Windows CI job today runs this part
        print(f"windows-smoke mech: {'FAIL ' + str(len(FAILS)) if FAILS else 'ALL PASS'}")
        return 1 if FAILS else 0
    if not powershell():
        print("  FAIL no PowerShell on this Windows machine")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        tmp = os.path.realpath(tmp)
        launcher_in_powershell(tmp)
        hooks_in_plain_powershell(tmp)
        hooks_in_git_bash(tmp)
        printed_paths_in_both_shells(tmp)
        verify_shells(tmp)
        shells_for_real()
        scenario_timeout(tmp)
        scenario_run_py(tmp)
        parser_on_windows(tmp)
        parser_failures_on_windows(tmp)
        r0_runtime_on_windows(tmp)
        entry_in_both_shells(tmp)
    print(f"windows-smoke: {'FAIL ' + str(len(FAILS)) if FAILS else 'ALL PASS'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
