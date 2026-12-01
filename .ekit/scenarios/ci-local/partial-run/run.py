"""ci-local/partial-run: a --step run on a change under scripts/ names the steps it left out; the exit code is unchanged."""
import os
import re
import stat
import subprocess
import sys

HERE = os.getcwd()
KIT = os.path.join(HERE, "kit")
BIN = os.path.join(HERE, "bin")
ENV = dict(os.environ, EKIT_STATE=os.path.join(HERE, "state"), GIT_CONFIG_GLOBAL=os.devnull,
           GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", HOME=os.path.join(HERE, "home"))
os.makedirs(ENV["HOME"], exist_ok=True)
LINE = "not run here for this base: "
TAIL = " (left out by --step; a change under scripts/ runs every step: verification debt)"
STEPS = ("mech", "suite", "r3", "scenarios")  # CI's order
VERDICT = re.compile(r"^(mech|suite|r3|scenarios): (passed|failed|not run here): ")


def fail(msg):
    sys.exit(f"ASSERT FAILED: {msg}")


def sh(*args):
    r = subprocess.run(list(args), capture_output=True, text=True, env=ENV, cwd=KIT, timeout=300)
    if r.returncode:
        fail(f"{args}: exit {r.returncode}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


def write(rel, text):
    path = os.path.join(KIT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def ci_local(base, *steps):
    argv = [sys.executable, "-I", "scripts/ci-local.py", "--repo", KIT, "--base", base] + list(steps)
    r = subprocess.run(argv, capture_output=True, text=True, env=ENV, cwd=KIT, timeout=600)
    label = f"{base} {' '.join(steps) or '(no --step)'}"
    print(f"=== {label}: exit {r.returncode}\n{r.stdout}--- stderr\n{r.stderr}")
    if "Traceback" in r.stdout + r.stderr:
        fail(f"{label}: traceback")
    return label, r.returncode, r.stdout


def left_out(label, out, steps):
    """the run's last stdout line names exactly these left-out steps, once, after every step line"""
    lines = out.rstrip("\n").splitlines()
    want = LINE + steps + TAIL
    if not lines or lines[-1] != want:
        fail(f"{label}: last line should be [{want}], got [{lines[-1] if lines else ''}]")
    if sum(LINE in x for x in lines) != 1:
        fail(f"{label}: the left-out line is printed more than once")


def no_line(label, out):
    if LINE in out:
        fail(f"{label}: no left-out line expected, got [{out}]")


def exits(label, rc, want):
    if rc != want:
        fail(f"{label}: exit {rc}, expected {want}")


def verdicts(label, out, steps):
    """each selected step's verdict, from the one verdict line it printed before any left-out line. What a step gives
    depends on this machine's tools (R0's runtime half needs pytest, R3 mutmut), so no verdict is assumed here"""
    lines = out.splitlines()
    first = next((i for i, x in enumerate(lines) if x.startswith(LINE)), len(lines))
    got = [m.groups() for m in map(VERDICT.match, lines[:first]) if m]
    if [n for n, _ in got] != [n for n in STEPS if n in steps]:
        fail(f"{label}: one verdict line per selected step, in CI's order, before the left-out line; got {got}")
    if any(VERDICT.match(x) for x in lines[first:]):
        fail(f"{label}: a verdict line after the left-out line")
    return dict(got)


def derived(label, rc, out, steps, unrunnable_ok=False):
    """156-3: the exit is what the verdict lines give (0 only when every selected step passed; with --unrunnable-ok a
    scenarios step not run here may be excused), whatever the left-out line says"""
    v = verdicts(label, out, steps)
    if unrunnable_ok and v.get("scenarios") == "not run here" and all(
            x == "passed" for n, x in v.items() if n != "scenarios"):
        if rc not in (0, 1):
            fail(f"{label}: exit {rc}, expected 0 or 1")
        return rc
    exits(label, rc, 0 if all(x == "passed" for x in v.values()) else 1)
    return rc


# step 1: a developer's checkout, with one quick scenario in place of the real set
subprocess.run(["git", "clone", "-q", os.environ["EKIT_REPO"], KIT], env=ENV, check=True, timeout=300)
sh("git", "checkout", "-q", "-b", "base")
sh("git", "rm", "-rq", ".ekit/scenarios")
write(".ekit/scenarios/ok/run.py", "print('ok')\n")
write(".ekit/scenarios/ok/SCENARIO.md", "# ok\n- story: s\n- covers: c\n- steps: x\n- expected: y\n")
sh("git", "add", "-A")
sh("git", "commit", "-qm", "one quick scenario")
# step 2: a change under scripts/, a change outside it, and a base with no merge base
sh("git", "checkout", "-q", "-b", "doc", "base")
write("docs/notes.txt", "note\n")
write("scriptsold/notes.txt", "note\n")
sh("git", "add", "-A")
sh("git", "commit", "-qm", "outside scripts")
sh("git", "checkout", "-q", "--orphan", "orph")
sh("git", "rm", "-rqf", ".")
write("a.txt", "x\n")
sh("git", "add", "a.txt")
sh("git", "commit", "-qm", "unrelated")
sh("git", "checkout", "-qf", "-b", "scr", "base")
write("scripts/notes.txt", "note\n")
sh("git", "add", "-A")
sh("git", "commit", "-qm", "under scripts")
# step 3: no uv on this machine (a uv that is not found)
os.makedirs(BIN)
uv = os.path.join(BIN, "uv")
with open(uv, "w", encoding="utf-8") as f:
    f.write("#!/bin/sh\necho 'uv: not found' >&2\nexit 127\n")
os.chmod(uv, os.stat(uv).st_mode | stat.S_IXUSR)
ENV["PATH"] = BIN + os.pathsep + ENV.get("PATH", "")

# step 4: partial runs on the change under scripts/
label, rc, out = ci_local("base", "--step", "mech", "--step", "suite")
left_out(label, out, "r3, scenarios")
if "suite: not run here: uv not found" not in out:
    fail(f"{label}: the suite step should be not run here (no uv)")
scr_mech_suite = derived(label, rc, out, ("mech", "suite"))
exits(label, rc, 1)  # suite is not run here on every machine (the uv above)
label, rc, out = ci_local("base", "--step", "mech")
left_out(label, out, "suite, r3, scenarios")
scr_mech = derived(label, rc, out, ("mech",))
label, rc, out = ci_local("base", "--step", "scenarios", "--step", "mech")
left_out(label, out, "suite, r3")
derived(label, rc, out, ("mech", "scenarios"))
label, rc, out = ci_local("base", "--step", "scenarios", "--unrunnable-ok")
left_out(label, out, "mech, suite, r3")
derived(label, rc, out, ("scenarios",), unrunnable_ok=True)
label, rc, out = ci_local("base", "--step", "mech", "--step", "suite", "--step", "r3", "--step", "scenarios")
no_line(label, out)
derived(label, rc, out, STEPS)
exits(label, rc, 1)
label, rc, out = ci_local("base")
no_line(label, out)
derived(label, rc, out, STEPS)
exits(label, rc, 1)

# step 5: the same partial runs on a change outside scripts/: no line, the same exit codes
sh("git", "checkout", "-q", "doc")
label, rc, out = ci_local("base", "--step", "mech", "--step", "suite")
no_line(label, out)
derived(label, rc, out, ("mech", "suite"))
exits(label, rc, scr_mech_suite)
label, rc, out = ci_local("base", "--step", "mech")
no_line(label, out)
derived(label, rc, out, ("mech",))
exits(label, rc, scr_mech)

# step 6: a diff git cannot read, and a base that is not a commit
sh("git", "checkout", "-q", "scr")
label, rc, out = ci_local("orph", "--step", "scenarios")
last = out.rstrip("\n").splitlines()[-1] if out.strip() else ""
if not (last.startswith(LINE + "mech, suite, r3 (left out by --step; the change could not be read (")
        and last.endswith("so it may be under scripts/: verification debt)")):
    fail(f"{label}: last line should say mech, suite, r3 and that the change could not be read, got [{last}]")
derived(label, rc, out, ("scenarios",))
label, rc, out = ci_local("nope", "--step", "mech")
no_line(label, out)
if "== mech" in out:
    fail(f"{label}: no step should run on a base that is not a commit")
exits(label, rc, 2)
print("ok: ci-local partial runs name the left-out steps; exit codes unchanged")
