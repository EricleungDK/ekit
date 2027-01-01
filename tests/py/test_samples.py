"""tests/samples.py on the real sample repos, with a stand-in engine: it takes the seconds a test gives it, and finds what
a test puts in it."""
import contextlib
import hashlib  # noqa: F401 - the stand-ins use it: ForkedEngine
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
import rust_setups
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
# `red`: R4's entries are what ANSWERS says of the first file the pull request changes. As the engine's: exit 1 on an entry,
# and the note has the number of new and changed tests, here the test functions (one line each) that the diff adds
RED = """
import json, re, subprocess, sys
def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
ANSWERS = {}
if sys.argv[1] == "red":
    changed = subprocess.check_output(["git", "-C", option("--repo"), "diff", "--name-only", option("--base"), option("--head")],
                                      text=True).split()
    asked = [option("--stack"), option("--project-dir"), option("--test-cmd")]
    r1, problems = "pass", ANSWERS.get(changed[0], {})
    entries = [{"check": "R4", "file": f, "problem": p} for f, ps in problems.items() for p in ps]
    r4 = "fail" if entries else "pass"
    diff = subprocess.check_output(["git", "-C", option("--repo"), "diff", option("--base"), option("--head")], text=True)
    ran = len(re.findall(r"(?m)^\\+ *fn \\w+[(][)] { assert_eq!", diff))
    note = f"{ran} new or changed test(s) run 5x at head"
    # HERE
    print(json.dumps({"ekit": "VERSION", "checks": {"R1": {"status": r1, "note": "R1 NOTE"}, "R4": {"status": r4, "note": note}},
                      "entries": entries}))
    sys.exit(1 if entries else 0)
"""
CHECKS = RED + TIME + """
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


class ForkedEngine(_kit.ForkedStub):
    """samples.py starts a stand-in about 400 times in these tests (#386), several at once from threads of its own. That is
    safe here: what a stand-in imports, this module has imported, so a fork never waits for another thread's import"""
    @staticmethod
    def stub(args):
        script = os.path.basename(args[2]) if args[:2] == [sys.executable, "-I"] and args[2:] else None
        return args[2:] if script in ("mech-review.py", "r3-local.py") else []


_FORKED = _kit.forked_stub(ForkedEngine)


def setUpModule():
    _FORKED.start()


def tearDownModule():
    _FORKED.stop()


@unittest.skipIf(sys.platform == "win32", "POSIX: r3-local.py runs nowhere else")
class Engines(unittest.TestCase):
    cases = [rust_setups.case("the only one", {"src/a.rs": ""}, {"src/a.rs": "fn a() {}\n"}, {})]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.clock = os.path.join(tmp.name, "root"), os.path.join(tmp.name, "clock")
        npm = os.path.join(tmp.name, "bin", "npm")
        self.write(npm, '#!/bin/sh\nmkdir node_modules && grep -o \'"vitest": "4[^"]*"\' package.json > node_modules/asked\n')
        os.chmod(npm, 0o755)
        self.write(self.clock, "0")
        for patch in (mock.patch.object(samples, "CASES", self.cases),
                      mock.patch.object(samples, "CACHE", os.path.join(tmp.name, "cache")),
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
        lines = [" ".join(line.split()) for line in out.getvalue().splitlines()]
        table = next((i for i, line in enumerate(lines) if line.startswith("Rust setups,")), len(lines))
        self.setups = lines[table:]
        return rc, lines[:table]


class Samples(Engines):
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


DID_NOT_RUN, FAILED = "test `a` did not run at head", "test `a` failed 5 of 5 runs at head (fail)"  # as red.py says it


def setup(name, answer, file="src/a.rs", **inputs):
    return rust_setups.case(name, {"src/gone.rs": "x"}, {file: rust_setups.unit_test("a"), "src/gone.rs": None},
                            answer, **inputs)


class RustSetups(Engines):
    """each case is one file: what the engine says of it is what a test puts in ANSWERS"""
    cases = [setup("good test", {}, "a.rs"), setup("bad test", {"b.rs": rust_setups.FAILS}, "b.rs"),
             setup("unbuilt test", {"c.rs": rust_setups.NOT_RUN}, "c.rs")]
    RIGHT = {"b.rs": {"b.rs": [FAILED]}, "c.rs": {"c.rs": [DID_NOT_RUN]}}

    def engines(self, was, now, edit=("", "")):
        """commit the base's engine with the answers `was`, and give the checkout `now`, edited"""
        self.engine(CHECKS.replace("ANSWERS = {}", f"ANSWERS = {was}"))
        self.git("commit", "-q", "--allow-empty", "-am", "answers")
        self.engine(CHECKS.replace("ANSWERS = {}", f"ANSWERS = {now}").replace(*edit))

    def test_a_setup_that_goes_from_right_to_wrong_is_named_and_exits_1(self):
        self.engines(self.RIGHT, {"a.rs": {"a.rs": [DID_NOT_RUN]}, "c.rs": {"c.rs": [DID_NOT_RUN]}})
        rc, table = self.run_samples("--stack", "rust")
        self.assertEqual(table[-1], "rust 4.0 -> 4.0 4.0 -> 4.0 4.0 -> 4.0 same")
        self.assertEqual(self.setups, ["Rust setups, main -> this checkout",
                                       "worse good test", "passes -> a.rs did not run",
                                       "worse bad test", "b.rs fails -> passes",
                                       "3 setups: 1 right, 2 worse"])
        self.assertEqual(rc, 1)

    def test_better_and_wrong_in_both_are_named_and_exit_0(self):
        both = {"c.rs": {"c.rs": ["does not build at head: `a` cannot run", DID_NOT_RUN]}}
        self.engines({"b.rs": {"b.rs": ["test `a` cannot run at head: no such file"]}, **both},
                     {"b.rs": {"b.rs": [FAILED]}, **both})
        rc, _ = self.run_samples("--stack", "rust")
        self.assertEqual(self.setups[1:], [
            "better bad test", "b.rs cannot run -> b.rs fails",
            "known unbuilt test", "c.rs did not run, does not build -> c.rs did not run, does not build "
            "(right: c.rs did not run)", "3 setups: 1 better, 1 known, 1 right"])
        self.assertEqual(rc, 0)

    def test_an_answer_is_right_for_its_file_alone_and_a_text_nobody_knows_is_shown(self):
        self.engines(self.RIGHT, {"b.rs": {"b.rs": [FAILED], "x.rs": [FAILED]}, "c.rs": {"c.rs": ["gone"]}})
        rc, _ = self.run_samples("--stack", "rust")
        self.assertEqual(self.setups[1:5], ["worse bad test", "b.rs fails -> b.rs fails; x.rs fails",
                                            "worse unbuilt test", "c.rs did not run -> c.rs gone"])
        self.assertEqual(rc, 1)

    def test_a_setup_without_an_answer_exits_2_unless_another_got_worse(self):
        no_cargo = 'if changed[0] == "a.rs": r4, note = "n/a", "R4 NOTE"'  # what the engine says without cargo: exit 0 and no entry
        for edit, why in ((no_cargo, "R4 n/a: R4 NOTE"),
                          ('if changed[0] == "a.rs": sys.exit("it broke")', "mech-review.py: exit 1: it broke")):
            for now, rc_wanted, tally in ((self.RIGHT, 2, "1 no answer, 2 right"),
                                          ({}, 1, "1 no answer, 2 worse")):
                with self.subTest(why, exit=rc_wanted):
                    self.engines(self.RIGHT, now, ("# HERE", edit))
                    rc, table = self.run_samples("--stack", "rust")
                    self.assertEqual(table[-1].split()[-1], "same")
                    self.assertEqual(self.setups[1:3], ["NO ANSWER, this checkout: good test", why])
                    self.assertEqual(self.setups[-1], f"3 setups: {tally}")
                    self.assertEqual(rc, rc_wanted)

    def test_a_setup_whose_new_test_the_engine_never_ran_is_worse(self):
        note = "1 new or changed test(s) run 5x at head"
        for edit, says in (('note = "0 new or changed tests"', "R4 pass: 0 new or changed tests"),
                           ('note = "2" + note[1:]', "R4 pass: 2 new or changed test(s) run 5x at head"),
                           ('note = "ran them all"', "R4 pass: ran them all"),
                           ('r4, note = "skipped", "not run"', "R4 skipped: not run"),
                           ('r4 = "skipped"', "R4 skipped: " + note)):
            with self.subTest(says):
                self.engines(self.RIGHT, self.RIGHT, ("# HERE", edit))
                rc, _ = self.run_samples("--stack", "rust")
                fails = says.replace("R4 pass", "R4 fail")  # its status where it has an entry
                self.assertEqual(self.setups[1:], [
                    "worse good test", f"passes -> {says} (tests to run: 1)",
                    "worse bad test", f"b.rs fails -> b.rs fails; {fails} (tests to run: 1)",
                    "worse unbuilt test", f"c.rs did not run -> c.rs did not run; {fails} (tests to run: 1)",
                    "3 setups: 3 worse"])
                self.assertEqual(rc, 1)

    def test_r1_counts_only_in_a_case_that_says_what_it_should_be(self):
        self.engines(self.RIGHT, self.RIGHT, ("# HERE", 'r1 = "fail"'))
        judged = setup("red first", {}, "d.rs", r1="pass")
        with mock.patch.object(samples, "CASES", [*self.cases, judged]):
            rc, _ = self.run_samples("--stack", "rust")
        self.assertEqual(self.setups[1:], ["worse red first", "passes -> R1 fail; passes", "4 setups: 3 right, 1 worse"])
        self.assertEqual(rc, 1)

    def test_a_case_s_project_dir_and_test_command_reach_the_engine(self):
        self.engines({}, {}, ("# HERE", 'entries = [{"check": "R4", "file": "asked", "problem": str(asked)}]'))
        cases = [setup("plain", {}), setup("both", {}, project="app", command="cargo test -p api")]
        with mock.patch.object(samples, "CASES", cases):
            self.run_samples("--stack", "rust")
        self.assertEqual(self.setups[1:5], ["worse plain", "passes -> asked ['rust', '.', None]",
                                            "worse both", "passes -> asked ['rust', 'app', 'cargo test -p api']"])

    def test_only_a_run_with_rust_has_the_setups_and_they_come_after_the_samples(self):
        self.engines(self.RIGHT, self.RIGHT)
        self.assertEqual(self.run_samples("--stack", "python", "--stack", "ts")[0], 0)
        self.assertEqual(self.setups, [])
        self.assertEqual(self.run_samples()[1][-1], "user_s 22.0 -> 22.0")
        self.assertEqual(self.setups, ["Rust setups, main -> this checkout", "3 setups: 3 right"])


class TheRealSetups(Engines):
    cases = rust_setups.CASES

    def test_each_of_the_32_is_a_pull_request_with_its_own_name(self):
        self.assertEqual(len({case["name"] for case in self.cases}), 32)
        rc, _ = self.run_samples("--stack", "rust")  # an engine that finds nothing: right where nothing is to be found
        self.assertEqual(self.setups[-1], "32 setups: 14 known, 18 right")
        self.assertEqual(rc, 0)
