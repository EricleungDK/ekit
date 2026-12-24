"""tests/samples.py on the real sample repos, with a stand-in engine: it takes the seconds a test gives it, and finds what
a test puts in it."""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

sys.path.insert(0, os.path.join(_kit.ROOT, "tests"))
import samples

# both stand-ins: passing time is adding to the file the test's clock reads
TIME = """import hashlib, json, os, subprocess, sys
def spend(s):
    with open(os.environ["FAKE_CLOCK"], "r+") as f:
        now = float(f.read()) + s
        f.seek(0)
        f.write(str(now))
def option(name):
    return sys.argv[sys.argv.index(name) + 1]
"""
CHECKS = TIME + """
if os.listdir(option("--r0")):
    sys.exit("R0 read a pass from its cache")
changed = subprocess.check_output(["git", "-C", option("--repo"), "diff", "--name-only", option("--base"), option("--head")],
                                  text=True).split()
with open(__file__, "rb") as f:  # as the engine's: its own source is in it
    fingerprint = "fingerprint " + hashlib.sha256(f.read()).hexdigest()[:12] + " (ran)"
if sys.argv[1] == "all":
    if not changed:
        sys.exit("no change to check")
    spend(4)
    checks = {c: {"status": "pass", "note": ""} for c in ("R1", "R2", "R4")}
    said = "NOTE"
else:  # mutants: R3's control alone, on a range with nothing to mutate
    spend(1)
    checks, said = {"R3": {"status": "skipped" if not changed else "pass", "note": ""}}, "CONTROL"
print(json.dumps({"ekit": "VERSION", "checks": {"R0": {"status": "pass", "note": fingerprint}, **checks},
                  "entries": [changed, said]}))
"""
R3 = TIME + """
tools = option("--env-dir")
if os.path.exists(os.path.join(tools, "ready")):
    print("r3-local: env ready in", tools)
else:
    os.makedirs(tools, exist_ok=True)
    open(os.path.join(tools, "ready"), "w").close()
    spend(100)
if option("--wait-limit") != "0":
    spend(5000)
spend({"python": 9, "rust": 3, "ts": 7}[option("--stack")])
os.makedirs(os.path.join(tools, "out"))
with open(os.path.join(tools, "out", "mech-review-mutants-merged.json"), "w") as f:
    json.dump({"checks": {"R3": {"status": "fail", "note": "NOTE", "tested": 5, "timing": {"wall_s": os.getpid()}}}, "entries": []}, f)
sys.exit(1)
"""


@unittest.skipIf(sys.platform == "win32", "POSIX: r3-local.py runs nowhere else")
class Samples(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.clock = os.path.join(tmp.name, "root"), os.path.join(tmp.name, "clock")
        npm = os.path.join(tmp.name, "bin", "npm")
        self.write(npm, '#!/bin/sh\nmkdir node_modules && grep -o \'"vitest": "4[^"]*"\' package.json > node_modules/asked\n')
        os.chmod(npm, 0o755)
        self.write(self.clock, "0")
        for patch in (mock.patch.object(samples, "CACHE", os.path.join(tmp.name, "cache")),
                      mock.patch.object(samples, "clock", self.now),
                      mock.patch.dict(os.environ, {"FAKE_CLOCK": self.clock,
                                                   "PATH": os.path.dirname(npm) + os.pathsep + os.environ["PATH"]})):
            patch.start()
            self.addCleanup(patch.stop)
        subprocess.run(["git", "init", "-q", "-b", "main", self.root], check=True)
        self.engine()
        self.git("add", ".")
        self.git("commit", "-q", "-m", "the base's engine")

    def now(self):
        with open(self.clock, encoding="utf-8") as f:
            return float(f.read())

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                              capture_output=True, text=True).stdout

    def engine(self, checks=CHECKS, r3=R3):
        self.write(os.path.join(self.root, "scripts", "mech-review.py"), checks)
        self.write(os.path.join(self.root, "scripts", "r3-local.py"), r3)

    def run_samples(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = samples.main(["--base", "main", *argv], self.root)
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        return rc, [" ".join(line.split()) for line in out.getvalue().splitlines()]

    def test_a_pull_request_waits_for_the_slower_half_and_user_s_adds_the_waits(self):
        self.engine(CHECKS.replace("spend(4)", "spend(2)"), R3.replace('"python": 9', '"python": 5'))
        rc, out = self.run_samples()
        self.assertEqual(out, ["seconds, main -> this checkout", "wait checks R3 findings",
                               "python 10.0 -> 6.0 4.0 -> 2.0 10.0 -> 6.0 same",
                               "rust 4.0 -> 4.0 4.0 -> 2.0 4.0 -> 4.0 same",
                               "ts 8.0 -> 8.0 4.0 -> 2.0 8.0 -> 8.0 same",
                               "user_s 22.0 -> 18.0"])
        self.assertEqual(rc, 0)

    def test_a_finding_that_changed_is_named_and_a_timing_is_not_one(self):
        for was, changed in (("NOTE", {"checks": CHECKS.replace("NOTE", "new")}),
                             ("NOTE", {"r3": R3.replace("NOTE", "new")}),
                             ("CONTROL", {"checks": CHECKS.replace("CONTROL", "new")})):
            with self.subTest(was, **{k: "changed" for k in changed}):
                self.engine(**changed)
                rc, out = self.run_samples("--stack", "rust")
                self.assertEqual(out[2], "rust 4.0 -> 4.0 4.0 -> 4.0 4.0 -> 4.0 DIFFERENT")
                self.assertEqual([line.replace('"', "").split()[-1].strip(",") for line in out[3:]], [was, "new"])
                self.assertEqual(rc, 1)

    def test_a_new_version_number_is_not_a_finding(self):
        self.engine(CHECKS.replace("VERSION", "9.9.9"))
        self.assertEqual(self.run_samples("--stack", "rust"),
                         (0, ["seconds, main -> this checkout", "wait checks R3 findings",
                              "rust 4.0 -> 4.0 4.0 -> 4.0 4.0 -> 4.0 same"]))  # one sample's wait is no user_s

    def test_a_check_that_did_not_run_gives_no_number(self):
        na = 'checks["R1"] = {"status": "n/a", "note": "no runner (env)"}\n'
        for engine, why in (({"checks": CHECKS.replace('    said = "NOTE"\n', '    said = "NOTE"\n    ' + na)},
                             "R1 n/a: no runner (env)"),
                            ({"checks": CHECKS.replace('"R0": {"status": "pass"', '"R0": {"status": "n/a" if changed == [] else "pass"')
                              .replace('"note": fingerprint', '"note": "no tool (env)"')}, "R0 n/a: no tool (env)"),
                            ({"r3": R3.replace('"fail", "note": "NOTE"', '"partial", "note": "3 of 9 tested"')},
                             "R3 partial: 3 of 9 tested"),
                            ({"r3": R3.replace('"tested": 5, ', "")}, "R3 tested no mutant: NOTE"),
                            ({"r3": "import sys; sys.exit('r3-local: waited 0 min for the r3-local run of pid 7')"},
                             "r3-local.py: exit 1: r3-local: waited 0 min for the r3-local run of pid 7"),
                            ({"checks": "raise SystemExit('no such ref')"}, "mech-review.py: exit 1: no such ref"),
                            ({"r3": "raise SystemExit(2)"}, "r3-local.py: exit 2: no output"),
                            ({"r3": "print('R3 not run: no production file changed')"},
                             "r3-local.py: exit 0: R3 not run: no production file changed")):
            with self.subTest(why):
                self.engine(**engine)
                rc, out = self.run_samples("--stack", "python", "--stack", "ts")
                self.assertEqual(out[2:], [f"{s} NOT MEASURED, this checkout: {why}" for s in ("python", "ts")])
                self.assertEqual(rc, 2)

    def test_each_sample_is_a_repo_with_its_pull_request_on_a_branch(self):
        for stack, changed in (("python", ["shop/prices.py", "tests/test_prices.py"]),
                               ("rust", ["src/prices.rs", "tests/prices.rs"]),
                               ("ts", ["src/prices.ts", "tests/prices.test.ts"])):
            with self.subTest(stack):
                repo = os.path.join(self.root, stack)
                samples.build(stack, repo)
                git = lambda *args: subprocess.check_output(["git", "-C", repo, *args], text=True).splitlines()
                self.assertEqual(git("diff", "--name-status", "main", "pr"), [f"M\t{path}" for path in changed])
                self.assertEqual(git("status", "--porcelain", "--branch"), ["## pr"])  # node_modules is ignored
                self.assertEqual([path for path in git("ls-files") if path.endswith(".r0")], [])
        with open(os.path.join(repo, "node_modules", "asked"), encoding="utf-8") as f:
            self.assertEqual(f.read(), '"vitest": "4.1.12"\n')

    def test_an_install_that_fails_gives_no_number(self):
        bin_dir = os.environ["PATH"].split(os.pathsep)[0]
        self.write(os.path.join(bin_dir, "npm"), "#!/bin/sh\necho one; echo two >&2; exit 7\n")
        rc, out = self.run_samples()
        self.assertEqual(out[2:], ["python 10.0 -> 10.0 4.0 -> 4.0 10.0 -> 10.0 same",
                                   "rust 4.0 -> 4.0 4.0 -> 4.0 4.0 -> 4.0 same",
                                   "ts NOT MEASURED, the sample: npm: exit 7: two"])  # and no user_s
        self.assertEqual(rc, 2)
        os.remove(os.path.join(bin_dir, "npm"))
        self.write(os.path.join(bin_dir, "git"), f'#!/bin/sh\nexec "{shutil.which("git")}" "$@"\n')
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        with mock.patch.dict(os.environ, {"PATH": bin_dir}):  # a machine with no npm
            rc, out = self.run_samples("--stack", "ts")
        self.assertEqual((out[2:], rc), (["ts NOT MEASURED, the sample: npm: No such file or directory"], 2))
