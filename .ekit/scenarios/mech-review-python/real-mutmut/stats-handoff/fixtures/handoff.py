"""Shared setup for the #130 stats-handoff scenarios (imported by their run.py; not a scenario). cwd = the scenario's temp dir.

The kit is used from the tree under test by path ($EKIT_REPO/scripts), as the real-mutmut scenarios use it.
The user's CI install: a fresh venv in the temp dir with pytest 9.2.0 and mutmut 3.8.1, installed with no index from
the wheels the real-mutmut scenarios build once per machine (${XDG_CACHE_HOME:-~/.cache}/ekit-scenarios/), then put
first on PATH. The sample repo is a small src-layout project whose suite holds one slow test (4 s), so mutmut's
stats run (the whole suite, traced) is a cost a shard's listing step shows.
"""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import sysconfig

TMP = os.getcwd()
KIT = os.environ["EKIT_REPO"]
MR = os.path.join(KIT, "scripts", "mech-review.py")
R3L = os.path.join(KIT, "scripts", "r3-local.py")
R = os.path.join(TMP, "repo")
PINS = ["pytest==9.2.0", "mutmut==3.8.1"]
SLOW_S = 4
OLDHOME = os.environ.get("HOME", TMP)
CACHE = os.environ.get("XDG_CACHE_HOME") or os.path.join(OLDHOME, ".cache")
WHEELS = os.path.join(CACHE, "ekit-scenarios", "wheels-%s-%s-%s" % (
    sys.implementation.cache_tag, sysconfig.get_platform(), "-".join(PINS)))

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
           HOME=os.path.join(TMP, "home"), PIP_DISABLE_PIP_VERSION_CHECK="1")
for k in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD", "PYTHONHASHSEED", "PYTHONPATH"):
    ENV.pop(k, None)
os.makedirs(ENV["HOME"], exist_ok=True)


def fail(msg):
    sys.exit(f"ASSERT FAILED: {msg}")


def eq(what, got, want):
    if got != want:
        fail(f"{what}: expected [{want}] got [{got}]")


def has(what, text, part):
    if part not in (text or ""):
        fail(f"{what}: expected output to contain [{part}], got [{text}]")


def hasnt(what, text, part):
    if part in (text or ""):
        fail(f"{what}: output must not contain [{part}], got [{text}]")


def sh(cmd, env=None, cwd=None, check=True):
    p = subprocess.run(cmd, env=env or ENV, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        fail(f"setup: {cmd} exited {p.returncode}: {p.stderr[-2000:]}")
    return p


def git(*a):
    return sh(["git", "-C", R, *a]).stdout.strip()


def write(path, text):
    path = os.path.join(R, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def ensure_wheels():
    """the pinned wheels, built once per machine (the real-mutmut scenarios' cache); a run reads no network after that"""
    if os.path.isdir(WHEELS):
        return
    os.makedirs(os.path.dirname(WHEELS), exist_ok=True)
    tmpv = os.path.join(TMP, "wheel-venv")
    sh([sys.executable, "-m", "venv", tmpv])
    w = WHEELS + ".%d" % os.getpid()
    p = sh([os.path.join(tmpv, "bin", "pip"), "wheel", "-q", "-w", w, *PINS], check=False)
    if p.returncode == 0:
        try:
            os.rename(w, WHEELS)
        except OSError:
            pass
    shutil.rmtree(w, ignore_errors=True)
    if not os.path.isdir(WHEELS):
        fail(f"pip wheel pytest mutmut failed: {p.stderr[-1000:]}")


def install_venv():
    """fresh venv with the pins, first on PATH (real mutmut, no stub)"""
    ensure_wheels()
    v = os.path.join(TMP, "v")
    sh([sys.executable, "-m", "venv", v])
    p = sh([os.path.join(v, "bin", "pip"), "install", "-q", "--no-index", "--find-links", WHEELS, *PINS], check=False)
    if p.returncode != 0:
        fail(f"pip install pytest mutmut failed (wheels: {WHEELS}): {p.stderr[-1000:]}")
    ENV["PATH"] = os.path.join(v, "bin") + os.pathsep + ENV.get("PATH", "")
    eq("mutmut resolves to the venv", shutil.which("mutmut", path=ENV["PATH"]), os.path.join(v, "bin", "mutmut"))
    return v


def mk_repo(strong=False):
    """sample repo: base B, head H changes add and is_positive. strong: is_positive's tests kill every mutant"""
    shutil.rmtree(R, ignore_errors=True)
    os.makedirs(R)
    git("init", "-q", "-b", "main")
    write("pyproject.toml", '[project]\nname = "calc"\nversion = "0.0.1"\n\n[tool.pytest.ini_options]\npythonpath = ["src"]\n')
    write("src/calc/__init__.py", "")
    write("src/calc/core.py", "def add(a, b):\n    return a + b\n\n\ndef is_positive(n):\n    return n > 0\n")
    write("src/calc/slow.py", f"import time\n\n\ndef wait():\n    time.sleep({SLOW_S})\n    return 1\n")
    extra = "    assert is_positive(1)\n    assert not is_positive(0)\n" if strong else ""
    write("tests/test_core.py", "from calc.core import add, is_positive\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
          "    assert add(-1, 1) == 0\n\n\ndef test_is_positive():\n    assert is_positive(5)\n" + extra)
    write("tests/test_slow.py", "from calc.slow import wait\n\n\ndef test_wait():\n    assert wait() == 1\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    b = git("rev-parse", "HEAD")
    git("checkout", "-q", "-b", "head")
    write("src/calc/core.py", "def add(a, b):\n    return b + a\n\n\ndef is_positive(n):\n    return 0 < n\n")
    git("commit", "-qam", "head")
    return b, git("rev-parse", "HEAD")


def mr(*args, env=None, limit=300):
    """mech-review.py under a hard limit; returns (exit code, parsed JSON or None, stderr)"""
    e = env or ENV
    py = shutil.which("python3", path=e["PATH"]) or sys.executable
    p = subprocess.Popen([py, "-I", MR, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        fail(f"mech-review {args[0]} timed out after {limit} s")
    hasnt(f"{args[0]}: no traceback", err, "Traceback")
    try:
        doc = json.loads(out) if out.strip() else None
    except ValueError:
        doc = None
    return p.returncode, doc, err


def baseline(base, head, stats_out, *extra):
    return mr("baseline", "--repo", R, "--base", base, "--head", head, "--stack", "python",
              "--test-paths", "tests/**", "--shards", "4", "--stats-out", stats_out, *extra)


def shard(base, head, k, n, stats_in=None, env=None, *extra):
    a = ["--stats-in", stats_in] if stats_in is not None else []
    return mr("mutants", "--repo", R, "--base", base, "--head", head, "--stack", "python",
              "--test-paths", "tests/**", "--shard", f"{k}/{n}", *a, *extra, env=env)


def r3(doc):
    return doc["checks"]["R3"]


def note(doc):
    return r3(doc).get("note", "")


def listing_s(doc, what):
    v = r3(doc).get("timing", {}).get("listing_s")
    if not isinstance(v, (int, float)):
        fail(f"{what}: checks.R3.timing.listing_s is not a number: {r3(doc).get('timing')}")
    return v


def verdict(doc):
    """what a user acts on: R3's status, its tested count, and the entries (id, file, line, problem)"""
    return (r3(doc)["status"], note(doc).split(";")[0].split(":")[0],
            sorted((x["id"], x.get("file"), x.get("line"), x["problem"]) for x in doc["entries"]))


def tree_hash(d):
    h = hashlib.sha256()
    for root, dirs, files in sorted(os.walk(d)):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            h.update(os.path.relpath(p, d).encode())
            with open(p, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()


def checkout_state():
    return git("status", "--porcelain") + "|" + git("rev-parse", "HEAD")
