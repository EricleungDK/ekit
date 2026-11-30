import importlib.util
import json
import os
import re
import signal
import subprocess

_spec = importlib.util.spec_from_file_location(
    "handoff", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "handoff.py"))
h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h)
eq, has, hasnt, fail = h.eq, h.has, h.hasnt, h.fail

# r3-local makes its own venv with the workflow's pins; pip is pointed at the wheel cache (the user's pip config),
# so the run reads no network. Every mutant is caught (strong tests), so the shards fit a small budget.
h.ensure_wheels()
B, H = h.mk_repo(strong=True)
before = h.checkout_state()
ENVDIR = os.path.join(h.TMP, "r3env")
env = dict(h.ENV, PIP_NO_INDEX="1", PIP_FIND_LINKS=h.WHEELS)

# budget 0.25 min: 3 mutants x the 4 s suite is more than half of it, so the baseline asks for 2 shards
p = subprocess.Popen(["python3", "-I", h.R3L, "--repo", h.R, "--base", B, "--stack", "python",
                      "--mutation-budget", "0.25", "--env-dir", ENVDIR, "--wait-limit", "5"],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, start_new_session=True)
try:
    out, err = p.communicate(timeout=480)
except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL)
    p.communicate()
    fail("r3-local timed out")
hasnt("no traceback", err, "Traceback")
eq(f"r3-local exit (stderr: {err[-1500:]})", p.returncode, 0)

o = os.path.join(ENVDIR, "out")
base = json.load(open(os.path.join(o, "mech-review-baseline.json")))
n = base.get("count")
if not isinstance(n, int) or n < 2:
    fail(f"setup: the baseline asked for {n} shard(s), want at least 2: {base.get('checks', {}).get('R3')}")
eq("baseline stats handed over", sorted(os.listdir(os.path.join(o, "r3-stats"))),
   ["ekit-r3-stats-key.json", "mutmut-stats.json"])

# 130.4: each shard's note, in its result and in r3-local's output, says the stats came from the baseline
SUFFIX = "stats from the baseline (no stats run here)"
for k in range(n):
    doc = json.load(open(os.path.join(o, f"mech-review-mutants-{k}.json")))
    eq(f"shard {k}/{n} note ends", h.note(doc).endswith("; " + SUFFIX), True)
    lines = [x for x in out.splitlines() if x.startswith(f"shard {k}/{n}: ")]
    eq(f"r3-local prints shard {k}/{n}'s note once", len(lines), 1)
    has(f"r3-local's line for shard {k}/{n}", lines[0], SUFFIX)
eq("r3-local prints one line per shard", len(re.findall(rf"^shard \d+/{n}: ", out, re.M)), n)
has("merged summary", out.splitlines()[0], f"pass {H} (0 fail")

eq("checkout untouched", h.checkout_state(), before)
print(f"r3-local: {n} shards, each with the baseline's stats")
