"""Shared steps of the parser scenarios (imported by their run.py; not a scenario).

A user's repo in the temp cwd whose `.mini` tests only a parser command can read: the adapter file
`mini.toml` declares `[parser]` mini-facts 1.0 from pip. The parser is a hand-made wheel in a local
wheelhouse, installed offline (pip's PIP_NO_INDEX and PIP_FIND_LINKS), never from the network.
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

KIT = os.environ["EKIT_REPO"]
MR = os.path.join(KIT, "scripts", "mech-review.py")
MC = os.path.join(KIT, "scripts", "mech-comment.py")
FAKE_GH = os.path.join(KIT, "tests", "fixtures", "mech-waive", "fake_github.py")
FX = os.path.dirname(os.path.abspath(__file__))
TMP = os.getcwd()
R = os.path.join(TMP, "repo")
AD = os.path.join(TMP, "mini.toml")
HOME = os.path.join(TMP, "parsers")
WHEELS = os.path.join(TMP, "wheelhouse")
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
           HOME=os.path.join(TMP, "home"), EKIT_PARSER_HOME=HOME, PIP_NO_INDEX="1", PIP_FIND_LINKS=WHEELS,
           PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_CACHE_DIR="1")
os.makedirs(ENV["HOME"], exist_ok=True)


def fail(msg):
    sys.stderr.write("ASSERT FAILED: %s\n" % msg)
    sys.exit(1)


def eq(label, got, want):
    if got != want:
        fail("%s: expected [%s] got [%s]" % (label, want, got))


def has(label, text, part):
    if part not in (text or ""):
        fail("%s: expected output to contain [%s], got [%s]" % (label, part, text))


def hasnt(label, text, part):
    if part in (text or ""):
        fail("%s: output must not contain [%s], got [%s]" % (label, part, text))


def build_wheel(version="1.0"):
    """The parser's wheel, made by hand: one module and a console script `mini-facts`."""
    os.makedirs(WHEELS, exist_ok=True)
    di = "mini_facts-%s.dist-info" % version
    files = {
        "mini_facts.py": open(os.path.join(FX, "mini_facts.py"), "rb").read(),
        di + "/METADATA": ("Metadata-Version: 2.1\nName: mini-facts\nVersion: %s\n" % version).encode(),
        di + "/WHEEL": b"Wheel-Version: 1.0\nGenerator: hand\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        di + "/entry_points.txt": b"[console_scripts]\nmini-facts = mini_facts:main\n",
    }
    record = []
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record.append("%s,sha256=%s,%d" % (name, digest, len(data)))
    record.append(di + "/RECORD,,")
    files[di + "/RECORD"] = ("\n".join(record) + "\n").encode()
    path = os.path.join(WHEELS, "mini_facts-%s-py3-none-any.whl" % version)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def git(*args):
    p = subprocess.run(["git", "-C", R] + list(args), env=ENV, capture_output=True, text=True)
    if p.returncode != 0:
        fail("setup: git %s: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


def mk_repo(adapter_edit=None):
    """The base commit: calc.py, the runner, tests/calc.mini; the adapter file beside the repo. Returns base sha."""
    shutil.copytree(os.path.join(FX, "repo"), R)
    text = open(os.path.join(FX, "mini.toml")).read()
    if adapter_edit:
        text = adapter_edit(text)
    open(AD, "w").write(text)
    # committed where parser-install reads it, at the base: .ekit/adapters/<stack>.toml
    os.makedirs(os.path.join(R, ".ekit", "adapters"))
    open(os.path.join(R, ".ekit", "adapters", "mini.toml"), "w").write(text)
    subprocess.run(["git", "init", "-q", "-b", "main", R], env=ENV, check=True)
    git("add", "-A")
    git("commit", "-qm", "base")
    return git("rev-parse", "HEAD")


def commit(base, branch, files):
    """A head from base on `branch`, writing {path: text} (None deletes). Returns its sha."""
    git("checkout", "-q", "-B", branch, base)
    for path, text in files.items():
        full = os.path.join(R, path)
        if text is None:
            os.remove(full)
        else:
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "w").write(text)
    git("add", "-A")
    git("commit", "-qm", branch)
    return git("rev-parse", "HEAD")


def install(base):
    """The workflow's install step: parser-install --run, from the base's adapter file."""
    # the engine reads the adapter at the base: .ekit/adapters/mini.toml in the repo
    return run_mr(["parser-install", "--repo", R, "--base", base, "--stack", "mini", "--home", HOME, "--run"])


def install_steps(base):
    """The install as the workflow's step runs it today: parser-install prints the steps, the step runs them."""
    rc, out, err = run_mr(["parser-install", "--repo", R, "--base", base, "--stack", "mini", "--home", HOME])
    eq("parser-install exit", rc, 0)
    for argv in envelope("parser-install", out)["steps"]:
        p = subprocess.run(argv, env=ENV, capture_output=True, text=True, cwd=TMP)
        if p.returncode != 0:
            fail("setup: install step %s: %s" % (argv, (p.stdout + p.stderr)[-1500:]))


def outside_spans(line):
    """The text of a markdown line outside its code spans (CommonMark: a run of n backticks closes at the next run of n)."""
    out, i = [], 0
    while i < len(line):
        if line[i] != "`":
            out.append(line[i])
            i += 1
            continue
        j = i
        while j < len(line) and line[j] == "`":
            j += 1
        n, k, close = j - i, j, -1
        while k < len(line):
            if line[k] == "`":
                m = k
                while m < len(line) and line[m] == "`":
                    m += 1
                if m - k == n:
                    close = m
                    break
                k = m
            else:
                k += 1
        if close < 0:
            out.append(line[i:j])
            i = j
        else:
            out.append(" ")
            i = close
    return "".join(out)


def render_comment(env_path, head):
    """mech-comment.py's PR comment for one red result, posted to a fake GitHub; returns the comment body."""
    state, port = os.path.join(TMP, "gh-state.json"), os.path.join(TMP, "gh-port")
    json.dump({"head": head, "comments": [], "runs": [], "jobs": {}}, open(state, "w"))
    srv = subprocess.Popen([sys.executable, FAKE_GH, state, os.path.join(TMP, "gh-writes.log"), port], env=ENV)
    try:
        for _ in range(100):
            if os.path.exists(port) and open(port).read().strip():
                break
            time.sleep(0.1)
        else:
            fail("setup: the fake GitHub did not start")
        env = dict(ENV, GITHUB_API_URL="http://127.0.0.1:" + open(port).read().strip(), GITHUB_REPOSITORY="o/r",
                   GITHUB_TOKEN="t")
        p = subprocess.run([sys.executable, MC, "--pr", "1", "--head", head, "--envelope", "red=" + env_path],
                           env=env, capture_output=True, text=True, cwd=TMP)
        hasnt("no traceback from mech-comment", p.stderr, "Traceback")
    finally:
        srv.kill()
        srv.wait()
    bodies = [x["body"] for x in json.load(open(state))["comments"] if x["user"]["type"] == "Bot"]
    eq("one bot comment", len(bodies), 1)
    return bodies[0]


def run_mr(args):
    p = subprocess.run([sys.executable, "-I", MR] + args, env=ENV, capture_output=True, text=True, cwd=TMP)
    hasnt("no traceback from mech-review %s" % args[0], p.stderr, "Traceback")
    return p.returncode, p.stdout, p.stderr


def envelope(label, out):
    try:
        return json.loads(out)
    except ValueError:
        fail("%s: stdout is no result JSON: [%s]" % (label, out[-2000:]))


def r2(base, head, test_paths=("tests/**",)):
    args = ["r2", "--repo", R, "--base", base, "--head", head, "--stack", "mini", "--adapter", AD]
    args += ["--test-paths=%s" % t for t in test_paths]
    return run_mr(args)


def red(base, head):
    return run_mr(["red", "--repo", R, "--base", base, "--head", head, "--stack", "mini", "--adapter", AD,
                   "--test-paths=tests/**", "--head-branch", "claude/x"])
