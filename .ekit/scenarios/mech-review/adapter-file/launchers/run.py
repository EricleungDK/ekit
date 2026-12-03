"""mech-review/adapter-file/launchers: a launcher as an adapter file's [parser] or [mutation.tool] command fails to load."""
import json
import os
import shutil
import subprocess
import sys

KIT = os.environ["EKIT_REPO"]
MR = os.path.join(KIT, "scripts", "mech-review.py")
FIX = os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures")
HERE = os.getcwd()
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, HOME=os.path.join(HERE, "home"),
                  GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
os.makedirs(os.environ["HOME"])


def fail(msg):
    sys.exit(f"ASSERT FAILED: {msg}")


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    with open(path, "w", newline="\n") as f:
        f.write(text)


REPO = os.path.join(HERE, "repo")
shutil.copytree(os.path.join(FIX, "base"), REPO)
git("init", "-q", "-b", "main"); git("add", "-A"); git("commit", "-qm", "base")
BASE = git("rev-parse", "HEAD")
calc = os.path.join(REPO, "src", "Calc.kt")
write(calc, open(calc).read().replace("a + b", "a + b + 0"))
git("commit", "-qam", "head")
HEAD = git("rev-parse", "HEAD")

# a fake stryker, first on PATH outside the checkout: logs each call, writes one killed mutant on the changed line
BIN = os.path.join(HERE, "bin"); os.makedirs(BIN)
LOG = os.path.join(HERE, "ran.log")
REPORT = {"schemaVersion": "1", "thresholds": {"high": 80, "low": 60}, "files": {"src/Calc.kt": {
    "language": "kotlin", "source": "", "mutants": [{"id": "1", "mutatorName": "ArithmeticOperator", "replacement": "a - b",
    "location": {"start": {"line": 2, "column": 12}, "end": {"line": 2, "column": 17}}, "status": "Killed"}]}}}
write(os.path.join(BIN, "stryker"), "#!/bin/sh\necho \"stryker $*\" >> '%s'\nmkdir -p reports\ncat > reports/mutation.json <<'J'\n%s\nJ\n"
      % (LOG, json.dumps(REPORT)))
os.chmod(os.path.join(BIN, "stryker"), 0o755)
ENV = dict(os.environ, PATH=BIN + os.pathsep + os.environ["PATH"])


def mech(sub, stack, adapter):
    r = subprocess.run([sys.executable, "-I", MR, sub, "--repo", REPO, "--base", BASE, "--head", HEAD, "--stack", stack,
                        "--adapter", adapter, "--test-paths", "tests/**"], capture_output=True, text=True, env=ENV)
    if "Traceback" in r.stderr:
        fail(f"{sub} {adapter}: traceback: {r.stderr}")
    return r.returncode, r.stdout, r.stderr


def refused(label, sub, stack, adapter, want):
    rc, out, err = mech(sub, stack, adapter)
    if rc != 2:
        fail(f"{label}: exit {rc}, want 2 (stderr: {err.strip()!r}; stdout: {out[:300]!r})")
    if out:
        fail(f"{label}: stdout must be empty, got {out[:300]!r}")
    if want not in err:
        fail(f"{label}: stderr {err.strip()!r} lacks {want!r}")


# 1. [parser]: the package's own program loads; a launcher in its place is a load error naming parser.command
PARSER = 'format = 1\nname = "rbspec"\nextensions = [".kt"]\n\n[parser]\ncommand = "%s --long"\n' \
         'installer = "pip"\npackage = "rb-test-facts"\nversion = "1.0.0"\n'
write("parser-ok.toml", PARSER % "rb-test-facts")
rc, out, err = mech("r2", "rbspec", "parser-ok.toml")
if rc == 2 or "launcher" in err:
    fail(f"control parser: a usage error ({rc}): {err.strip()!r}")
probs = [e["problem"] for e in json.loads(out)["entries"]]
if not any("not installed" in p for p in probs):
    fail(f"control parser: want the CI entry that the parser is not installed, got {probs}")
for i, word in enumerate(["setsid", "STDBUF.exe", "Unshare", "chroot", "flock", "strace", "script", "watch", "make",
                          "ld-linux-x86-64.so.2", "LD.SO"]):
    f = f"parser-{i}.toml"
    write(f, PARSER % word)
    refused(f"parser {word}", "r2", "rbspec", f, f"adapter file {f}: parser.command: `{word}` is a launcher")

# 2. [mutation.tool]: a listed tool loads and runs; a launcher in front of it is a load error, nothing runs
KT = open(os.path.join(FIX, "ktspec.toml")).read()
TOOL = KT + '\n[mutation.tool]\nname = "mut"\ncommand = "%s"\nreport = "reports/mutation.json"\n' \
            'format = "mutation-testing-elements"\nos = ["linux"]\n'
write("tool-ok.toml", TOOL % "stryker run")
rc, out, err = mech("mutants", "ktspec", "tool-ok.toml")
res = json.loads(out) if out else {}
if rc != 0 or res.get("checks", {}).get("R3", {}).get("status") != "pass":
    fail(f"control tool: exit {rc}, R3 {res.get('checks', {}).get('R3')}, stderr {err.strip()!r}")
if "ran: R3" not in res["summary"]:
    fail(f"control tool: summary {res['summary']!r} lacks `ran: R3`")
calls = open(LOG).read().splitlines()
if len(calls) != 1:
    fail(f"control tool: the fake stryker ran {len(calls)} times, want 1: {calls}")
for i, cmd in enumerate(["setsid stryker run", "STDBUF.EXE stryker", "unshare stryker", "chroot / stryker",
                         "flock x stryker", "strace stryker", "Script -c stryker", "watch stryker", "make mutate",
                         "make.exe mutate", "ld-linux-x86-64.so.2 /usr/bin/stryker", "ld.so stryker"]):
    f = f"tool-{i}.toml"
    write(f, TOOL % cmd)
    word = cmd.split()[0]
    refused(f"tool {cmd}", "mutants", "ktspec", f,
            f"adapter file {f}: mutation.tool.command: `{word}` is an interpreter, shell or launcher")
if open(LOG).read().splitlines() != calls:
    fail(f"a refused file ran the tool: {open(LOG).read()!r}")

if git("status", "--porcelain"):
    fail("the user's checkout changed")
print("mech-review adapter-file launchers ok")
