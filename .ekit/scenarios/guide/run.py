"""guide: follow .ekit/scenarios/GUIDE.md step by step with drive.py, asserting each step's observable result."""
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402 - the sys.path line above has to run first

HERE = os.getcwd()
fail = drive.fail

# Launch: isolated env, a sample repo, the real user install into it
env = drive.isolated_env(home=True)
sample = drive.sample_repo(os.path.join(HERE, "sample"), env)
r = drive.install_kit(sample, env)
print(f"install.sh: exit {r.returncode}\n{r.stdout}{r.stderr}")
if r.returncode:
    fail(f"install.sh exit {r.returncode}")
if f"ekit installed into {sample}" not in r.stdout:
    fail(f"install.sh did not say it installed into {sample}: {r.stdout!r}")

# Ready: every kit hook and skill installed, nothing in git status
missing = drive.ready(sample, env)
if missing:
    fail(f"not ready: {missing}")

# Doctor: the SessionStart hook's context gives the entry command; nothing makes the instance not worth driving
start = drive.hook(sample, "SessionStart", "s1", env)
ctx = drive.context(start)
print(f"SessionStart: exit {start.returncode}\n{ctx}\n{start.stderr}")
entry = drive.entry_command(ctx)
if not entry or not os.path.isfile(entry[-1]) or os.path.basename(entry[-1]) != "ekit.py":
    fail(f"no runnable entry command in the session context: {entry}")
why = drive.doctor(start, entry, sample, env)
if why:
    fail(f"doctor says the real install is not worth driving: {why}")
# a host with python3 but no bare `python` (nor jq, rg, gh): preflight advises, the instance is still worth driving
PY3_ONLY = os.path.join(HERE, "python3-only")
os.makedirs(PY3_ONLY)
for name in ("python3", "bash", "git"):
    os.symlink(os.path.realpath(shutil.which(name)), os.path.join(PY3_ONLY, name))
py3 = dict(env, PATH=PY3_ONLY)
start3 = drive.hook(sample, "SessionStart", "s3", py3)
print(f"SessionStart with python3 only: exit {start3.returncode}\n{drive.context(start3)}\n{start3.stderr}")
if "⚠ python: missing" not in drive.context(start3):
    fail("setup: preflight gave no `⚠ python: missing` advisory on a PATH with python3 but no python")
why3 = drive.doctor(start3, drive.entry_command(drive.context(start3)), sample, py3)
if why3:
    fail(f"doctor says a host with python3 but no bare `python` is not worth driving: {why3}")
# a host whose PATH has bash but no Python: the doctor says so
BASH_ONLY = os.path.join(HERE, "bash-only")
os.makedirs(BASH_ONLY)
os.symlink(os.path.realpath(shutil.which("bash")), os.path.join(BASH_ONLY, "bash"))
no_py = dict(env, PATH=BASH_ONLY)
start0 = drive.hook(sample, "SessionStart", "s0", no_py)
why0 = drive.doctor(start0, drive.entry_command(drive.context(start0)), sample, no_py)
print(f"doctor with no Python: {why0}")
if not any("no Python 3.9+" in w for w in why0):
    fail(f"doctor on a PATH with no Python does not say so: {why0}")
if not any("no `[ekit] Entry command:` line" in w for w in why0):
    fail(f"doctor on a PATH with no Python does not name the missing entry command: {why0}")

# Drive: the finish gate's hooks, and a kit tool through the entry command
arm = drive.hook(sample, "UserPromptSubmit", "s1", env, prompt="/orchestrate-agent do x")
if arm.returncode:
    fail(f"arm hook exit {arm.returncode}: {arm.stderr}")
stop = drive.hook(sample, "Stop", "s1", env, stop_hook_active=False)
if stop.returncode or stop.stdout.strip():
    fail(f"Stop with no work should allow (exit 0, no output): exit {stop.returncode} {stop.stdout!r}")
scn = os.path.join(sample, ".ekit", "scenarios", "hello")  # the work: a scenario, not run yet
os.makedirs(scn)
with open(os.path.join(scn, "SCENARIO.md"), "w") as f:
    f.write("# hello\n- story: s\n- covers: c\n- steps: x\n- expected: y\n")
with open(os.path.join(scn, "run.py"), "w") as f:
    f.write("print('hello')\n")
stop = drive.hook(sample, "Stop", "s1", env, stop_hook_active=False)
print(f"Stop after the work: {stop.stdout}")
if '"decision": "block"' not in stop.stdout or "Scenarios not green" not in stop.stdout:
    fail(f"Stop after the work should block with `Scenarios not green`: {stop.stdout!r}")
run = drive.ekit(entry, "scenarios", "run", cwd=sample, env=env)
print(f"<entry command> scenarios run: exit {run.returncode}\n{run.stdout}{run.stderr}")
if run.returncode or "PASS hello" not in run.stdout.splitlines():
    fail(f"`<entry command> scenarios run` should exit 0 with PASS hello: exit {run.returncode}")
stop = drive.hook(sample, "Stop", "s1", env, stop_hook_active=False)
print(f"Stop after the green run: {stop.stdout}")
if "Scenarios not green" in stop.stdout or "## Finish: done" not in stop.stdout:
    fail(f"Stop after a green run should ask only for the finish report: {stop.stdout!r}")

# Cleanup: nothing of ekit's is left running; keep the evidence before the runner removes the temp cwd
STATE = env["EKIT_STATE"]
if not os.path.isdir(STATE) or not os.listdir(STATE):
    fail(f"the session state is not under the temp cwd's EKIT_STATE: {STATE}")
kept = drive.keep(os.path.join(sample, ".claude", "settings.json"), STATE)
for k in kept:
    if not os.path.exists(k) or not k.startswith(os.environ["EKIT_ARTIFACT_DIR"]):
        fail(f"not kept in EKIT_ARTIFACT_DIR: {k}")
print(f"kept: {kept}")
print("guide ok")
