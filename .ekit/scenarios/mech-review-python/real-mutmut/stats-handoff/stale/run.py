import importlib.util
import json
import os
import shutil

_spec = importlib.util.spec_from_file_location(
    "handoff", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "handoff.py"))
h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h)
eq, has, fail = h.eq, h.has, h.fail

v = h.install_venv()
B, H = h.mk_repo()
before = h.checkout_state()
T = h.TMP
STATS = os.path.join(T, "r3-stats")
KEY, STAT = "ekit-r3-stats-key.json", "mutmut-stats.json"

rc, base, _ = h.baseline(B, H, STATS)
eq("baseline exit", rc, 0)

# reference: shard 1/2 with the baseline's stats as they are
rc, ref, _ = h.shard(B, H, 1, 2, STATS)
eq("reference note", h.note(ref).endswith("; stats from the baseline (no stats run here)"), True)
REF = (rc, h.verdict(ref))


def own_run(what, why, stats_in, base_ref=B, head=H, env=None, same_verdict=True):
    """the shard runs its own stats run (listing_s holds the 4 s slow test), names why, and finds what it found before"""
    rc, doc, _ = h.shard(base_ref, head, 1, 2, stats_in, env)
    if doc is None:
        fail(f"{what}: the shard printed no JSON (exit {rc})")
    eq(f"{what}: note ends", h.note(doc)[-80:].split("; ")[-1], f"own stats run: the baseline's stats are {why}")
    ls = h.listing_s(doc, what)
    if ls < h.SLOW_S:
        fail(f"{what}: listing_s {ls} s is under the suite's {h.SLOW_S} s test: no stats run of its own")
    if same_verdict:
        eq(f"{what}: verdict as with the baseline's stats", (rc, h.verdict(doc)), REF)


def variant(name, edit):
    d = os.path.join(T, name)
    shutil.copytree(STATS, d)
    edit(d)
    return d


def set_key(field, value):
    def edit(d):
        k = json.load(open(os.path.join(d, KEY)))
        if field not in k:
            fail(f"setup: the key has no {field}: {k}")
        k[field] = value
        json.dump(k, open(os.path.join(d, KEY), "w"))
    return edit


def put(name, data):
    def edit(d):
        with open(os.path.join(d, name), "wb") as f:
            f.write(data)
    return edit


raw = open(os.path.join(STATS, STAT), "rb").read()
stats = json.loads(raw)

# missing: no dir (the artifact never came), an empty dir, a key without the stats file
own_run("no dir", "missing", os.path.join(T, "no-such-dir"))
os.makedirs(os.path.join(T, "empty"))
own_run("empty dir", "missing", os.path.join(T, "empty"))
own_run("key without stats", "missing", variant("key-only", lambda d: os.remove(os.path.join(d, STAT))))

# unreadable: a key that is not JSON, a stats file with a UTF-8 BOM, a duration that is NaN
own_run("key not JSON", "unreadable", variant("key-text", put(KEY, b"not json\n")))
own_run("stats with a BOM", "unreadable", variant("bom", put(STAT, b"\xef\xbb\xbf" + raw)))
nan = json.loads(raw)
first = next(iter(nan["duration_by_test"]))
nan["duration_by_test"][first] = float("nan")
own_run("a NaN duration", "unreadable", variant("nan", put(STAT, json.dumps(nan).encode())))

# for another head: the user pushed again; the shard runs on the new head with the old head's stats
h.git("checkout", "-q", "-b", "head2", H)
h.write("src/calc/core.py", "def add(a, b):\n    return (b + a)\n\n\ndef is_positive(n):\n    return 0 < n\n")
h.git("commit", "-qam", "head2")
H2 = h.git("rev-parse", "HEAD")
own_run("another head", "for another head", STATS, head=H2, same_verdict=False)

# for another project dir / mutmut version: a key written for them
own_run("another project dir", "for another project dir", variant("pd", set_key("project_dir", "app")))
own_run("another mutmut version", "for another mutmut version",
        variant("ver", set_key("mutmut", "mutmut, version 3.9.0")))

# for another mutmut config: the baseline of a range whose changed files differ (R3's [tool.mutmut] table lists them)
h.git("checkout", "-q", "-b", "head3", H)
h.write("src/calc/fmt.py", 'def label(n):\n    return "n=" + str(n)\n')
h.write("tests/test_fmt.py", 'from calc.fmt import label\n\n\ndef test_label():\n    assert label(2) == "n=2"\n')
h.git("add", "-A")
h.git("commit", "-qm", "head3")
H3 = h.git("rev-parse", "HEAD")
S3 = os.path.join(T, "r3-stats-3")
rc, _, _ = h.baseline(B, H3, S3)
eq("baseline of B..head3 exit", rc, 0)
own_run("another mutmut config", "for another mutmut config", S3, base_ref=H, head=H3, same_verdict=False)

# for other test environment variables: the shard job sets one the baseline job did not
own_run("PYTHONHASHSEED set", "for other test environment variables", STATS, env=dict(h.ENV, PYTHONHASHSEED="0"))
own_run("PYTEST_ADDOPTS set", "for other test environment variables", STATS,
        env=dict(h.ENV, PYTEST_ADDOPTS="-p no:cacheprovider"))

# for another python environment: the shard's venv holds one more installed distribution
site = h.sh([os.path.join(v, "bin", "python"), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"]).stdout.strip()
dist = os.path.join(site, "ekitextra-1.0.dist-info")
os.makedirs(dist)
with open(os.path.join(dist, "METADATA"), "w") as f:
    f.write("Metadata-Version: 2.1\nName: ekitextra\nVersion: 1.0\n")
own_run("another python environment", "for another python environment", STATS)
shutil.rmtree(dist)

# the fallbacks never touched the baseline's dir: it is still good for a shard
rc, again, _ = h.shard(B, H, 1, 2, STATS)
eq("stats still used afterwards", h.note(again).endswith("; stats from the baseline (no stats run here)"), True)

h.git("checkout", "-q", "head")
eq("checkout untouched", h.checkout_state(), before)
print("stale stats: each reason named, own stats run, same verdict")
