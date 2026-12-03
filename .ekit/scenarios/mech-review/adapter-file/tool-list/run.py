"""mech-review/adapter-file/tool-list: only a mutation tool the engine lists loads and runs; others refused, nothing runs."""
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


def write(path, text, mode=None):
    with open(path, "w", newline="\n") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


REPO = os.path.join(HERE, "repo")
shutil.copytree(os.path.join(FIX, "base"), REPO)
git("init", "-q", "-b", "main"); git("add", "-A"); git("commit", "-qm", "base")
BASE = git("rev-parse", "HEAD")
calc = os.path.join(REPO, "src", "Calc.kt")
write(calc, open(calc).read().replace("a + b", "a + b + 0"))
git("commit", "-qam", "head")
HEAD = git("rev-parse", "HEAD")

# fakes outside the checkout: stryker writes one mutant on the changed line with the status in STATUS; mytool only logs
BIN = os.path.join(HERE, "bin"); os.makedirs(BIN)
LOG, STATUS = os.path.join(HERE, "ran.log"), os.path.join(HERE, "status")
REPORT = {"schemaVersion": "1", "thresholds": {"high": 80, "low": 60}, "files": {"src/Calc.kt": {
    "language": "kotlin", "source": "", "mutants": [{"id": "1", "mutatorName": "ArithmeticOperator", "replacement": "a - b",
    "location": {"start": {"line": 2, "column": 12}, "end": {"line": 2, "column": 17}}, "status": "@S@"}]}}}
STRYKER, MYTOOL = os.path.join(BIN, "stryker"), os.path.join(BIN, "mytool")
write(STRYKER, "#!/bin/sh\necho \"stryker $*\" >> '%s'\nmkdir -p reports\ns=$(cat '%s')\n"
      "sed \"s/@S@/$s/\" > reports/mutation.json <<'J'\n%s\nJ\n" % (LOG, STATUS, json.dumps(REPORT)), 0o755)
write(MYTOOL, "#!/bin/sh\necho \"mytool $*\" >> '%s'\n" % LOG, 0o755)
write(LOG, "")
LINKBIN = os.path.join(HERE, "linkbin"); os.makedirs(LINKBIN)
os.symlink(MYTOOL, os.path.join(LINKBIN, "stryker"))


def mech(adapter, *extra, path=None):
    env = dict(os.environ, PATH=(path or BIN) + os.pathsep + os.environ["PATH"])
    r = subprocess.run([sys.executable, "-I", MR, "mutants", "--repo", REPO, "--base", BASE, "--head", HEAD, "--stack",
                        "ktspec", "--adapter", adapter, "--test-paths", "tests/**", *extra], capture_output=True, text=True,
                       env=env)
    if "Traceback" in r.stderr:
        fail(f"{adapter} {extra}: traceback: {r.stderr}")
    return r.returncode, r.stdout, r.stderr


KT = open(os.path.join(FIX, "ktspec.toml")).read()
TOOL = KT + '\n[mutation.tool]\nname = "mut"\ncommand = "%s"\nreport = "reports/mutation.json"\n' \
            'format = "mutation-testing-elements"\nos = ["linux"]\n'
LISTED = "(stryker, dotnet-stryker, mull-runner, mvn, gradle)"

# 1. at load: a program the engine does not list is a usage error that says how to get one added
for i, cmd in enumerate(["mutmut run", "cargo-mutants", "mytool run", f"{MYTOOL} run", "pytest"]):
    f = f"unlisted-{i}.toml"
    write(f, TOOL % cmd)
    rc, out, err = mech(f)
    word = cmd.split()[0]
    if rc != 2 or out:
        fail(f"unlisted {cmd}: exit {rc}, want 2 with empty stdout (stderr {err.strip()!r}; stdout {out[:300]!r})")
    for want in (f"adapter file {f}: mutation.tool.command: `{word}` is not a mutation tool the engine lists {LISTED}",
                 "to add one, open an ekit issue naming the tool and its report format"):
        if want not in err:
            fail(f"unlisted {cmd}: stderr {err.strip()!r} lacks {want!r}")

# 2. at load: a listed tool, in any case, with .exe, versioned or by absolute path, is no load error
for i, cmd in enumerate(["MVN.exe", "Gradle", "dotnet-stryker", "mull-runner-17", f"{STRYKER} run"]):
    f = f"listed-{i}.toml"
    write(f, TOOL % cmd)
    rc, out, err = mech(f)
    if rc == 2 or "not a mutation tool" in err:
        fail(f"listed {cmd}: refused at load ({rc}): {err.strip()!r}")

# 3. a listed tool runs and its report is read: a killed mutant passes, a survivor on the changed line is MISSED
write("ok.toml", TOOL % "stryker run")
write(STATUS, "Killed"); write(LOG, "")  # the absolute stryker of step 2 loaded, so it ran: start the log here
rc, out, err = mech("ok.toml")
res = json.loads(out)
if rc != 0 or res["checks"]["R3"]["status"] != "pass":
    fail(f"listed stryker, killed: exit {rc}, R3 {res['checks']['R3']}")
write(STATUS, "Survived")
rc, out, err = mech("ok.toml")
missed = [e["problem"] for e in json.loads(out)["entries"] if e["problem"].startswith("MISSED")]
if rc != 1 or len(missed) != 1 or not missed[0].startswith("MISSED mutant src/Calc.kt:2"):
    fail(f"listed stryker, survived: exit {rc}, MISSED {missed}")
calls = open(LOG).read().splitlines()
if calls != ["stryker run", "stryker run"]:
    fail(f"the listed tool's calls: {calls}")


# 4. at run: an unlisted --mutants-cmd, a launcher in front of one, a `stryker` that links to another program:
# one R3 needs-human fail each, and nothing runs
def refused_at_run(label, want, *extra, path=None):
    rc, out, err = mech("ok.toml", *extra, path=path)
    res = json.loads(out)
    ents = [(e["check"], e["class"], e["severity"], e["problem"]) for e in res["entries"]]
    if rc != 1 or res["checks"]["R3"]["status"] != "fail":
        fail(f"{label}: exit {rc}, R3 {res['checks']['R3']}")
    if len(ents) != 1 or ents[0][:3] != ("R3", "needs-human", "fail") or want not in ents[0][3]:
        fail(f"{label}: want one R3 needs-human fail containing {want!r}, got {ents}")
    if open(LOG).read().splitlines() != calls:
        fail(f"{label}: a program ran: {open(LOG).read()!r}")


refused_at_run("unlisted --mutants-cmd", f"the mutation tool `{MYTOOL}` ({MYTOOL}) is not one the engine lists {LISTED}: "
               "mutants not run", "--mutants-cmd", f"{MYTOOL} run")
refused_at_run("launcher --mutants-cmd", "is an interpreter, shell or launcher: mutants not run",
               "--mutants-cmd", f"setsid {MYTOOL}")
refused_at_run("stryker linking to mytool", f"the mutation tool `stryker` ({MYTOOL}) is not one the engine lists {LISTED}: "
               "mutants not run", path=LINKBIN)

if git("status", "--porcelain"):
    fail("the user's checkout changed")
print("mech-review adapter-file tool-list ok")
