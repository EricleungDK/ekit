import importlib.util
import json
import os
import re
import subprocess
import sys
import time

_spec = importlib.util.spec_from_file_location(
    "handoff", os.path.join(os.environ["EKIT_SCENARIO_DIR"], "fixtures", "handoff.py"))
h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h)
eq, has, hasnt, fail = h.eq, h.has, h.hasnt, h.fail

h.install_venv()
B, H = h.mk_repo()
before = h.checkout_state()
STATS = os.path.join(h.TMP, "r3-stats")
FROM_BASELINE = "; stats from the baseline (no stats run here)"

# 1. the baseline job: --stats-out writes mutmut's stats and the key they are valid for
rc, base, err = h.baseline(B, H, STATS)
eq("baseline exit", rc, 0)
eq("baseline run", base["run"], True)
eq("stats dir files", sorted(os.listdir(STATS)), ["ekit-r3-stats-key.json", "mutmut-stats.json"])
key = json.load(open(os.path.join(STATS, "ekit-r3-stats-key.json")))
eq("key head", key.get("head"), H)
eq("key project dir", key.get("project_dir"), ".")
has("key mutmut version", key.get("mutmut"), "3.8.1")
stats_hash = h.tree_hash(STATS)

# 2. the shards, with the baseline's stats and without (as before #130)
withs, withouts = [], []
for k in (0, 1):
    rc_w, w, _ = h.shard(B, H, k, 2, STATS)
    rc_o, o, _ = h.shard(B, H, k, 2)
    if w is None or o is None:
        fail(f"shard {k}/2 printed no JSON")
    withs.append((rc_w, w))
    withouts.append((rc_o, o))
    # 130.4-style note: the shard says it ran no stats run of its own
    eq(f"shard {k}/2 note with the handoff ends", h.note(w).endswith(FROM_BASELINE), True)
    hasnt(f"shard {k}/2 note without --stats-in", h.note(o), "stats from the baseline")
    hasnt(f"shard {k}/2 note without --stats-in", h.note(o), "own stats run")
    # 130.1: the fixed time (listing step) drops by at least half
    lw, lo = h.listing_s(w, f"shard {k}/2 with"), h.listing_s(o, f"shard {k}/2 without")
    if lo < h.SLOW_S:
        fail(f"shard {k}/2 without the handoff: listing_s {lo} is under the suite's {h.SLOW_S} s slow test (no stats run?)")
    if not lw <= lo / 2:
        fail(f"shard {k}/2: listing_s with the baseline's stats {lw} s is not at most half of {lo} s without")
    # 130.2: the same verdicts with and without
    eq(f"shard {k}/2 exit with = without", rc_w, rc_o)
    eq(f"shard {k}/2 verdict with = without", h.verdict(w), h.verdict(o))
eq("the shards never write into the baseline's stats dir", h.tree_hash(STATS), stats_hash)
# the fixture's weak is_positive gives a fail somewhere, so the comparison covers a MISSED verdict
eq("a MISSED found", any(x[0] == 1 for x in withs), True)


def merge(shards):
    files = []
    for k, (_, doc) in enumerate(shards):
        p = os.path.join(h.TMP, f"shard-{k}-{len(files)}-{time.time_ns()}.json")
        json.dump(doc, open(p, "w"))
        files += ["--envelope", f"{k}={p}"]
    bp = os.path.join(h.TMP, "baseline.json")
    json.dump(base, open(bp, "w"))
    return h.mr("merge", "--repo", h.R, "--base", B, "--head", H, "--stack", "python", "--test-paths", "tests/**",
                "--shards", "2", "--baseline", bp, *files)


rc_mw, mw, _ = merge(withs)
rc_mo, mo, _ = merge(withouts)
eq("merge exit with = without", rc_mw, rc_mo)
eq("merge exit", rc_mw, 1)
eq("merge summary with = without", mw["summary"], mo["summary"])
eq("merge verdict with = without", h.verdict(mw), h.verdict(mo))
msum = h.listing_s(mw, "merged with")
eq("merged listing_s is the shards' sum", round(msum, 2),
   round(sum(h.listing_s(d, "shard") for _, d in withs), 2))
if not msum <= h.listing_s(mo, "merged without") / 2:
    fail(f"merged listing_s {msum} is not at most half of {h.listing_s(mo, 'merged without')}")

# 3. the report job's comment states that time (the kit's fake GitHub, never the network)
state = os.path.join(h.TMP, "gh-state.json")
port = os.path.join(h.TMP, "gh-port")
json.dump({"head": H, "comments": [], "runs": [], "jobs": {}}, open(state, "w"))
srv = subprocess.Popen([sys.executable, os.path.join(h.KIT, "tests", "fixtures", "mech-waive", "fake_github.py"),
                        state, os.path.join(h.TMP, "gh-writes.log"), port], env=h.ENV)
try:
    for _ in range(100):
        if os.path.exists(port) and open(port).read().strip():
            break
        time.sleep(0.1)
    else:
        fail("setup: the fake GitHub did not start")
    env = dict(h.ENV, GITHUB_API_URL=f"http://127.0.0.1:{open(port).read().strip()}", GITHUB_REPOSITORY="o/r",
               GITHUB_TOKEN="t")
    mp = os.path.join(h.TMP, "merged-with.json")
    json.dump(mw, open(mp, "w"))
    p = subprocess.run([sys.executable, os.path.join(h.KIT, "scripts", "mech-comment.py"), "--pr", "1", "--head", H,
                        "--envelope", f"mutants={mp}"], cwd=h.R, env=env, capture_output=True, text=True)
    hasnt("no traceback from mech-comment", p.stderr, "Traceback")
    bodies = [c["body"] for c in json.load(open(state))["comments"] if c["user"]["type"] == "Bot"]
    eq("one sticky comment", len(bodies), 1)
finally:
    srv.kill()
line = next((x for x in bodies[0].splitlines() if x.startswith("R3 timing:")), "")
m = re.search(r"([0-9.]+)s in the shards' listing", line)
if not m:
    fail(f"the comment's R3 timing line states no listing time: [{line}]")
eq("the comment's listing time is the merged listing_s", round(float(m.group(1)), 2), round(msum, 2))

eq("checkout untouched", h.checkout_state(), before)
print("stats handoff ok: listing %.2f s with the baseline's stats, %.2f s without; same verdicts"
      % (msum, h.listing_s(mo, "merged without")))
