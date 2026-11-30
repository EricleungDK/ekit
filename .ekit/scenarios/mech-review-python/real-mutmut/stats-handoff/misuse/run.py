import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    "handoff", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "handoff.py"))
h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h)
eq, has, hasnt, fail = h.eq, h.has, h.hasnt, h.fail

# no mutmut needed: every case is a usage error before any tool runs
B, H = h.mk_repo()
before = h.checkout_state()
T = h.TMP
D = os.path.join(T, "stats-dir")
FILE = os.path.join(T, "a-file")
with open(FILE, "w") as f:
    f.write("not a dir\n")
COMMON = ["--repo", h.R, "--base", B, "--head", H, "--stack", "python", "--test-paths", "tests/**"]


def usage(what, sub, *flags, names):
    rc, doc, err = h.mr(sub, *COMMON, *flags)
    eq(f"{what}: exit", rc, 2)
    eq(f"{what}: no JSON on stdout", doc, None)
    has(f"{what}: stderr names the flag", err, names)
    hasnt(f"{what}: a known flag, not an unknown one", err, "unrecognized arguments")


# a flag on the wrong subcommand
usage("--stats-out on mutants", "mutants", "--stats-out", D, names="--stats-out")
usage("--stats-out on mutants (shard)", "mutants", "--shard", "0/2", "--stats-out", D, names="--stats-out")
usage("--stats-in on baseline", "baseline", "--stats-in", D, names="--stats-in")
for sub in ("r2", "plan", "merge", "red", "all"):
    usage(f"--stats-out on {sub}", sub, "--stats-out", D, names="--stats-out")
    usage(f"--stats-in on {sub}", sub, "--stats-in", D, names="--stats-in")
# an empty value
usage("empty --stats-out", "baseline", "--stats-out", "", names="--stats-out")
usage("empty --stats-out=", "baseline", "--stats-out=", names="--stats-out")
usage("empty --stats-in", "mutants", "--shard", "0/2", "--stats-in", "", names="--stats-in")
# a path that is an existing file
usage("--stats-out an existing file", "baseline", "--stats-out", FILE, names="--stats-out")
usage("--stats-in an existing file", "mutants", "--shard", "0/2", "--stats-in", FILE, names="--stats-in")
eq("the file is left as it was", open(FILE).read(), "not a dir\n")
eq("no stats dir made by a usage error", os.path.exists(D), False)

# not misuse: each flag on its own subcommand is accepted (no mutmut here: R3 n/a, never a usage error)
rc, doc, err = h.mr("baseline", *COMMON, "--shards", "4", "--stats-out", D)
eq(f"baseline --stats-out accepted (stderr: {err[-500:]})", rc, 0)
rc, doc, err = h.mr("mutants", *COMMON, "--shard", "0/2", "--stats-in", os.path.join(T, "no-such-dir"))
if rc == 2 or doc is None:
    fail(f"mutants --stats-in <a dir that is not there> is not a usage error (the artifact may be missing): exit {rc}, {err[-500:]}")

eq("checkout untouched", h.checkout_state(), before)
print("stats flags misuse: exit 2 each")
