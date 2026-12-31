"""mistake-to-check/repeat: a logged mistake, met again, is cited and resolved by the rule it becomes."""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402 - the sys.path line above has to run first

HERE = os.getcwd()
KIT = os.path.join(HERE, "kit")
ENV = drive.isolated_env(home=True)
fail = drive.fail
R = os.path.join(HERE, "sample")
LOG = os.path.join(R, ".ekit", "mistakes")


def run(args, cwd=None):
    return subprocess.run(args, capture_output=True, text=True, env=ENV, cwd=cwd, timeout=300)


def sh(*args):
    r = run(["git", "-C", R, *args])
    if r.returncode:
        fail(f"git {args}: exit {r.returncode}\n{r.stdout}{r.stderr}")
    return r.stdout.strip()


drive.clone_kit(KIT, ENV)
ENTRY = [sys.executable, "-I", os.path.join(KIT, "scripts", "ekit.py")]  # what `[ekit] Entry command:` names


def ekit(*args):
    r = run(ENTRY + list(args), cwd=R)
    print(f"$ ekit {' '.join(args)}\n  exit {r.returncode}\n{r.stdout}{r.stderr}")
    if "Traceback" in r.stdout + r.stderr:
        fail(f"traceback from ekit {args}")
    return r


def rule_line(*args):
    r = ekit("rule-line", "--repo", R, *args)
    if r.returncode:
        fail(f"rule-line refused {args}: exit {r.returncode}")
    return r


def seen():
    r = ekit("rule-line", "--repo", R, "--seen")
    if r.returncode:
        fail(f"--seen: exit {r.returncode}")
    listed = {}
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        path, _, result = line.partition(": ")
        if not result:
            fail(f"--seen line is not `<path>: <result line>`: {line!r}")
        listed[path] = result
    return listed


def entry_of(result):
    """the log entry file whose result is `result`, as a repo-relative path"""
    for name in os.listdir(LOG):
        text = open(os.path.join(LOG, name), encoding="utf-8").read()
        if f'result = "{result}"' in text.splitlines():
            return ".ekit/mistakes/" + name
    fail(f"no entry under .ekit/mistakes records {result!r}: {os.listdir(LOG)}")


def field(path, key):
    m = re.search(r'(?m)^' + key + r' = "(.*)"$', open(os.path.join(R, path), encoding="utf-8").read())
    return m.group(1) if m else None


def refused(cite, why):
    before = sh("status", "--porcelain")
    r = ekit("rule-line", "--repo", R, "--second-example", cite, f"Rule added: {why} (ruff), from {fix}")
    if r.returncode == 0:
        fail(f"--second-example {cite!r} ({why}) was accepted")
    if "[ekit] Next:" not in r.stderr + r.stdout:
        fail(f"the refusal of {cite!r} ({why}) has no `[ekit] Next:` line")
    if sh("status", "--porcelain") != before:
        fail(f"the refused citation of {cite!r} wrote files:\n{sh('status', '--porcelain')}")


# step 1: a sample repo, work branch `first`
os.makedirs(R)
sh("init", "-q", "-b", "main")
with open(os.path.join(R, "app.py"), "w") as f:
    f.write("X = 1\n")
sh("add", "-A")
sh("commit", "-qm", "base")
base = sh("rev-parse", "HEAD")
sh("checkout", "-qb", "first")

# step 2: no log yet: nothing listed
if seen():
    fail("--seen lists entries in a repo with no mistake log")

# step 3: two instances, a not-a-mistake, an environment result and an open mistake, merged to main
DEEP = "No check: test relied on RecursionError at deep nesting: a class: an instance"
LIST = "No check: module left out of a hand-kept list: a class: an instance"
NOT = f"Not a mistake: {base}: the reviewer misread it, an instance of nothing"
ENVL = "No check: tests failed on macOS only: environment: macOS CI covers it"
MIS = f"Mistake: {base}: pushed before running the local check that fails on it"
rule_line("--mistake", "test relied on RecursionError at deep nesting", "--evidence", "CI run 1", DEEP)
rule_line("--mistake", "module left out of a hand-kept list", "--evidence", "CI run 2", LIST)
rule_line(NOT)
rule_line(ENVL)
rule_line(MIS)
deep, lst, not_a, env_entry, mis = (entry_of(x) for x in (DEEP, LIST, NOT, ENVL, MIS))
sh("add", "-A")
sh("commit", "-qm", "mistake log")
sh("checkout", "-q", "main")
sh("merge", "-q", "--ff-only", "first")
sh("checkout", "-qb", "second")

# step 4: --seen lists every past mistake a repeat may match: the instances, the environment result, the open mistake
listed = seen()
if listed != {deep: DEEP, lst: LIST, env_entry: ENVL, mis: MIS}:
    fail(f"--seen: want the entries {[deep, lst, env_entry, mis]}, got {listed}")

# step 5: misuse: paths that --seen does not list are refused, nothing written
with open(os.path.join(R, "app.py"), "w") as f:
    f.write("X = 2\n")
sh("add", "-A")
sh("commit", "-qm", "fix the deep nesting test")
fix = sh("rev-parse", "HEAD")
refused(".ekit/mistakes/no-such-entry.toml", "a missing path")
refused(not_a, "a Not a mistake entry")
refused("", "an empty value")

# step 6: the repeat cites the first instance with the rule it becomes
ADDED = f"Rule added: deep-nesting (ruff), from {fix}"
rule_line("--evidence", "CI run 3", "--second-example", deep, ADDED)
added = entry_of(ADDED)
if field(added, "second_example") != deep:
    fail(f"the new entry does not record its citation: second_example = {field(added, 'second_example')!r}")
if field(deep, "resolved_by") != ADDED:
    fail(f"the cited entry's resolved_by is {field(deep, 'resolved_by')!r}, want {ADDED!r}")
listed = seen()
if listed != {lst: LIST, env_entry: ENVL, mis: MIS}:
    fail(f"--seen after the rule: want {[lst, env_entry, mis]}, got {listed}")
sh("add", "-A")
sh("commit", "-qm", "rule deep-nesting")
r = ekit("report", "--repo", R)
if ADDED not in r.stdout.splitlines():
    fail("`ekit report` does not print the Rule added line")

# step 7: Made impossible resolves the other instance
MADE = "Made impossible: module left out of a hand-kept list: the list is derived from the directory"
rule_line("--second-example", lst, MADE)
if field(lst, "resolved_by") != MADE:
    fail(f"Made impossible did not resolve {lst}: resolved_by = {field(lst, 'resolved_by')!r}")
if seen() != {env_entry: ENVL, mis: MIS}:
    fail(f"--seen after Made impossible: want {[env_entry, mis]}, got {seen()}")
sh("add", "-A")
sh("commit", "-qm", "made impossible")

# step 8: a check moved before the push resolves the environment result and the open mistake
for cite, rid in ((env_entry, "macos-before-push"), (mis, "local-check-before-push")):
    line = f"Rule added: {rid} (.ekit/pre-push.toml), from {fix}"
    rule_line("--second-example", cite, line)
    if field(cite, "resolved_by") != line:
        fail(f"{line!r} did not resolve {cite}: resolved_by = {field(cite, 'resolved_by')!r}")
if seen():
    fail(f"--seen still lists entries after every past mistake was resolved: {seen()}")
sh("add", "-A")
sh("commit", "-qm", "checks before the push")

# step 9: a resolved entry cannot be cited again
refused(deep, "a resolved entry")
drive.keep(LOG)
print("OK")
