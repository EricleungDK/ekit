"""Shared setup for the mech-comment-inert scenarios (imported by their run.py; not a scenario). cwd = the scenario's temp dir.

The kit as a user gets it: the engine and comment step from the checkout under test (`$EKIT_REPO/scripts`), run against
a fresh git repo built here. The comment is posted to the kit's fake GitHub API (as the mech-waive scenario uses it),
never the network; the sticky comment's body is read back from the fake's state.
"""
import json
import os
import re
import subprocess
import sys
import time

TMP = os.getcwd()
KIT = os.environ["EKIT_REPO"]
MR = os.path.join(KIT, "scripts", "mech-review.py")
MC = os.path.join(KIT, "scripts", "mech-comment.py")
FAKE_GH = os.path.join(KIT, "tests", "fixtures", "mech-waive", "fake_github.py")


def fail(msg):
    sys.exit(f"ASSERT FAILED: {msg}")


def eq(what, got, want):
    if got != want:
        fail(f"{what}: expected [{want!r}] got [{got!r}]")


def has(what, text, part):
    if part not in text:
        fail(f"{what}: expected [{part!r}] in [{text!r}]")


def hasnt(what, text, part):
    if part in text:
        fail(f"{what}: must not contain [{part!r}], got [{text!r}]")


ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
           GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
           HOME=os.path.join(TMP, "home"))
ENV.pop("MECH_TEST_STUB", None)
os.makedirs(ENV["HOME"], exist_ok=True)


class Repo:
    """a fresh git repo under the temp dir; write() takes any file name git allows on Linux"""

    def __init__(self, name):
        self.path = os.path.join(TMP, name)
        os.makedirs(self.path)
        self.git("init", "-q", "-b", "main")

    def git(self, *a):
        p = subprocess.run(["git", "-C", self.path, *a], env=ENV, capture_output=True, text=True)
        if p.returncode != 0:
            fail(f"setup: git {a} exit {p.returncode}: {p.stderr}")
        return p.stdout.strip()

    def write(self, rel, text):
        p = os.path.join(self.path, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.path, rel))

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")


def engine(repo, sub, *args):
    """mech-review.py <sub> in the user's repo as a CI job runs it: (exit code, result file path, parsed result)"""
    p = subprocess.run([sys.executable, "-I", MR, sub, "--repo", repo.path, *args], cwd=repo.path, env=ENV,
                       capture_output=True, text=True)
    hasnt(f"no traceback from {sub}", p.stderr, "Traceback")
    try:
        out = json.loads(p.stdout)
    except ValueError:
        fail(f"{sub} printed no result (exit {p.returncode}): {p.stderr}")
    path = os.path.join(TMP, f"{sub}-{len(os.listdir(TMP))}.json")
    with open(path, "w") as f:
        f.write(p.stdout)
    return p.returncode, path, out


def report(head, envelopes):
    """the report job's comment step against a fake GitHub: envelopes is [(job, file)]; returns (exit code, body)"""
    state = os.path.join(TMP, "gh-state.json")
    port = os.path.join(TMP, "gh-port")
    if os.path.exists(port):
        os.remove(port)
    with open(state, "w") as f:
        json.dump({"head": head, "comments": [], "runs": [], "jobs": {}}, f)
    srv = subprocess.Popen([sys.executable, FAKE_GH, state, os.path.join(TMP, "gh-writes.log"), port], env=ENV)
    try:
        for _ in range(100):
            if os.path.exists(port) and open(port).read().strip():
                break
            time.sleep(0.1)
        else:
            fail("setup: the fake GitHub did not start")
        env = dict(ENV, GITHUB_API_URL=f"http://127.0.0.1:{open(port).read().strip()}", GITHUB_REPOSITORY="o/r",
                   GITHUB_TOKEN="t")
        argv = [sys.executable, MC, "--pr", "1", "--head", head]
        for job, f in envelopes:
            argv += ["--envelope", f"{job}={f}"]
        p = subprocess.run(argv, cwd=TMP, env=env, capture_output=True, text=True)
        hasnt("no traceback from mech-comment", p.stderr, "Traceback")
    finally:
        srv.kill()
    with open(state) as f:
        bodies = [c["body"] for c in json.load(f)["comments"] if c["user"]["type"] == "Bot"]
    eq("one sticky comment", len(bodies), 1)
    with open(os.path.join(os.environ["EKIT_ARTIFACT_DIR"], "comment.md"), "w", encoding="utf-8") as f:
        f.write(bodies[0])
    return p.returncode, bodies[0]


def rendered(body):
    """the part of the comment GitHub renders as markdown: everything above the fenced JSON block"""
    return body.split("```json", 1)[0]


_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


def live(line):
    """a line with its code spans removed: the text GitHub renders live (CommonMark: a run of n backticks closes
    at the next run of exactly n)"""
    return _SPAN.sub("", line)


def table_rows(md):
    """the entries table's data rows, split on unescaped pipes"""
    rows = []
    for line in md.splitlines():
        if line.startswith("| ") and not line.startswith("| id |"):
            rows.append([c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]])
    return rows
