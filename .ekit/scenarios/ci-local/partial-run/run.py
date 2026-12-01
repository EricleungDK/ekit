"""ci-local/partial-run: a --step run on a change under scripts/ names the steps it left out; the exit code is unchanged."""
import os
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
scr_mech_suite = rc
exits(label, rc, 1)
label, rc, out = ci_local("base", "--step", "mech")
left_out(label, out, "suite, r3, scenarios")
if "mech: passed:" not in out:
    fail(f"{label}: the mech step should pass on this change")
scr_mech = rc
exits(label, rc, 0)
label, rc, out = ci_local("base", "--step", "scenarios", "--step", "mech")
left_out(label, out, "suite, r3")
exits(label, rc, 0)
label, rc, out = ci_local("base", "--step", "scenarios", "--unrunnable-ok")
left_out(label, out, "mech, suite, r3")
exits(label, rc, 0)
label, rc, out = ci_local("base", "--step", "mech", "--step", "suite", "--step", "r3", "--step", "scenarios")
no_line(label, out)
exits(label, rc, 1)
label, rc, out = ci_local("base")
no_line(label, out)
if "scenarios: passed:" not in out:
    fail(f"{label}: a full run should reach the scenarios step")
exits(label, rc, 1)

# step 5: the same partial runs on a change outside scripts/: no line, the same exit codes
sh("git", "checkout", "-q", "doc")
label, rc, out = ci_local("base", "--step", "mech", "--step", "suite")
no_line(label, out)
exits(label, rc, scr_mech_suite)
label, rc, out = ci_local("base", "--step", "mech")
no_line(label, out)
exits(label, rc, scr_mech)

# step 6: a diff git cannot read, and a base that is not a commit
sh("git", "checkout", "-q", "scr")
label, rc, out = ci_local("orph", "--step", "scenarios")
last = out.rstrip("\n").splitlines()[-1] if out.strip() else ""
if not (last.startswith(LINE + "mech, suite, r3 (left out by --step; the change could not be read (")
        and last.endswith("so it may be under scripts/: verification debt)")):
    fail(f"{label}: last line should say mech, suite, r3 and that the change could not be read, got [{last}]")
exits(label, rc, 0)
label, rc, out = ci_local("nope", "--step", "mech")
no_line(label, out)
if "== mech" in out:
    fail(f"{label}: no step should run on a base that is not a commit")
exits(label, rc, 2)
print("ok: ci-local partial runs name the left-out steps; exit codes unchanged")
