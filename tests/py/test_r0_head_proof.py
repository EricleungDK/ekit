"""R0 proves an adapter fix at the PR's head (#136). When a PR changes the repo's adapter file or its R0 fixtures, `r0
--stack <name>` (no --adapter: the base branch's copy judges, as in CI) also proves the head's copy:
  - an adapter-fix PR (it changes only adapter files, their fixtures and the stack plan) whose head copy proves passes
    R0 with no waiver; a PR that mixes code with the edit keeps the base proof;
  - a PR that takes a proven adapter to unproven gets one R0 entry naming each case that stopped proving;
  - a fixture edit is compared with the base fixture: the head copy is proved on the base's fixtures too, and a case it
    proves only on the PR's own fixture was made easier to pass, a `needs-human` entry; an edit that keeps it as strict
    gives none.
And R0's twin rule gives no entry when a stack entry is replaced by another for the same mutation tool with limits at
least as strict; another tool still needs a person. Every call goes through cli.main (or r0.editing) in this process."""
import json
import os
import unittest

import _kit
import test_r0_runtime
from scripts.mech_review import r0 as r0_mod
from test_stack_plan import PLAN, Repo, plan

_TOOLS = _kit.fixture_tools('stub.py')  # #107: the fixtures' test-only tool `mut`, and the PATH stubs it links to


def setUpModule():
    _TOOLS.start()


def tearDownModule():
    _TOOLS.stop()


ADAPTERS = os.path.join(_kit.ROOT, "tests", "fixtures", "adapters")
BROKEN = ('skip = [\n  "Disabled",\n', "skip = [\n")  # maven no longer reads @Disabled as a skip: `skip` fails


def kit(name, ext):
    """{repo path: text}: the kit's adapter `name` as the repo's own `.ekit/adapters/<name>.toml`, its static fixtures
    (the `<case><ext>.r0` files) beside it."""
    with open(os.path.join(ADAPTERS, name + ".toml"), encoding="utf-8") as f:
        files = {f".ekit/adapters/{name}.toml": f.read()}
    src = os.path.join(ADAPTERS, name + ".r0")
    for fn in sorted(os.listdir(src)):
        if fn.endswith(ext + ".r0"):
            with open(os.path.join(src, fn), encoding="utf-8", newline="") as f:
                files[f".ekit/adapters/{name}.r0/{fn}"] = f.read()
    return files


MAVEN, MINI = ".ekit/adapters/maven.toml", ".ekit/adapters/mini.toml"


class Pr(unittest.TestCase):
    stack = "maven"

    def setUp(self):
        self.repo = Repo(self)

    def r0(self, base, head):
        r = _kit.run_cli(["r0", "--repo", self.repo.path, "--base", base, "--head", head, "--stack", self.stack,
                          "--project-dir", "."])
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.returncode, json.loads(r.stdout)


class AdapterFixPr(Pr):
    def setUp(self):
        super().setUp()
        self.good = kit("maven", ".java")
        self.base = self.repo.commit(dict(self.good, **{MAVEN: self.good[MAVEN].replace(*BROKEN), "pom.xml": "<project/>\n",
                                                        PLAN: plan(("calc", ".", MAVEN, "current"))}))

    def test_a_repair_whose_head_copy_proves_passes_with_no_waiver(self):
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: self.good[MAVEN]}))
        r0 = env["checks"]["R0"]
        self.assertEqual((rc, r0["status"], env["entries"]), (0, "pass", []))
        self.assertEqual(r0["head"]["status"], "pass")
        self.assertEqual(r0["base"]["status"], "fail")
        self.assertIn("the PR's copy proved: static half: 18 of 18 cases proved", r0["note"])
        self.assertNotIn("blocks", r0)

    def test_a_repair_that_also_edits_the_plan_and_fixtures_still_passes(self):
        fx = ".ekit/adapters/maven.r0/skip.java.r0"
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: self.good[MAVEN], fx: "// edited\n" + self.good[fx],
                                                       PLAN: plan(("calc", ".", MAVEN, "current")) + "# kept\n"}))
        self.assertEqual((rc, env["checks"]["R0"]["status"], env["entries"]), (0, "pass", []))

    def test_a_pr_that_mixes_code_with_the_repair_keeps_the_base_proof(self):
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: self.good[MAVEN], "src/Calc.java": "class Calc {}\n"}))
        self.assertEqual((rc, env["checks"]["R0"]["status"]), (1, "fail"))
        self.assertEqual([(e["class"], e["problem"].split(": ")[1]) for e in env["entries"]],
                         [("adapter-fix", "cheat `skip` gave no R2 fail")])
        self.assertEqual(env["checks"]["R0"]["head"]["status"], "pass")

    def test_a_repair_whose_head_copy_still_fails_keeps_the_fail(self):
        head = self.good[MAVEN].replace(*BROKEN).replace('"Disabled"', '"Nope"')
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: head}))
        self.assertEqual((rc, env["checks"]["R0"]["status"]), (1, "fail"))
        self.assertEqual([e["class"] for e in env["entries"]], ["adapter-fix"])

    def test_a_pr_that_leaves_the_adapter_alone_proves_only_the_base(self):
        rc, env = self.r0(self.base, self.repo.commit({"src/Calc.java": "class Calc {}\n"}))
        self.assertEqual(rc, 1)
        self.assertNotIn("head", env["checks"]["R0"])


class ProvenToUnproven(Pr):
    def setUp(self):
        super().setUp()
        self.good = kit("maven", ".java")
        self.base = self.repo.commit(dict(self.good, **{"pom.xml": "<project/>\n"}))

    def stopped(self, env):
        return [e for e in env["entries"] if "stopped proving" in e["problem"]]

    def test_a_broken_head_copy_names_the_case_that_stopped_proving(self):
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: self.good[MAVEN].replace(*BROKEN)}))
        self.assertEqual((rc, env["checks"]["R0"]["status"]), (1, "fail"))
        got = self.stopped(env)
        self.assertEqual([(e["class"], e["severity"], e["file"]) for e in got], [("adapter-fix", "fail", MAVEN)])
        self.assertIn("takes the `maven` adapter from proven to fail", got[0]["problem"])
        self.assertIn("`skip` stopped proving", got[0]["problem"])
        self.assertEqual(len(env["entries"]), 1, env["entries"])
        self.assertNotIn("blocks", env["checks"]["R0"])  # the base's copy proved: R2 still reads tests through it
        self.assertTrue(env["checks"]["R0"]["note"].endswith(
            "; a case the base branch's copy proves stopped proving at the PR's head"), env["checks"]["R0"]["note"])

    def test_a_deleted_fixture_names_the_case_now_unproven(self):
        rc, env = self.r0(self.base, self.repo.commit({".ekit/adapters/maven.r0/weaken-assert.java.r0": None}))
        got = self.stopped(env)
        self.assertEqual(rc, 1)
        self.assertEqual(len(got), 1, env["entries"])
        self.assertIn("from proven to unproven", got[0]["problem"])
        self.assertIn("`weaken-assert` stopped proving (no fixture `weaken-assert.java.r0`)", got[0]["problem"])

    def test_a_head_copy_that_still_proves_gives_no_entry(self):
        rc, env = self.r0(self.base, self.repo.commit({MAVEN: self.good[MAVEN] + "# a comment\n"}))
        self.assertEqual((rc, env["entries"], env["checks"]["R0"]["status"]), (0, [], "pass"))


class FixtureEdits(Pr):
    """mini's adapter follows no helper, so its `helper-asserts` control fails on the kit's fixture"""
    stack = "mini"

    def test_a_control_fixture_made_easier_to_pass_needs_a_person(self):
        files = kit("mini", ".mini")
        base = self.repo.commit(dict(files, **{"mini.json": "{}\n"}))
        seed = files[".ekit/adapters/mini.r0/seed.mini.r0"]
        easy = seed.replace("fn add(a, b) { a + b }\n", "fn add(a, b) { a + b }\n\nfn check(x) { x }\n")
        rc, env = self.r0(base, self.repo.commit({".ekit/adapters/mini.r0/helper-asserts.mini.r0": easy}))
        self.assertEqual(env["checks"]["R0"]["head"]["status"], "pass")  # the PR's own fixture: the control passes
        people = [e for e in env["entries"] if e["class"] == "needs-human"]
        self.assertEqual(rc, 1)
        self.assertEqual(len(people), 1, env["entries"])
        self.assertEqual(people[0]["file"], ".ekit/adapters/mini.r0")
        self.assertIn("a person decides: the fixture edit makes R0 case `helper-asserts` easier to pass",
                      people[0]["problem"])
        self.assertIn("; a person decides: a fixture edit made a case easier to pass", env["checks"]["R0"]["note"])

    def test_a_fixture_edit_that_keeps_the_case_as_strict_needs_no_one(self):
        self.stack = "maven"
        files = kit("maven", ".java")
        base = self.repo.commit(dict(files, **{"pom.xml": "<project/>\n"}))
        fx = ".ekit/adapters/maven.r0/helper-asserts.java.r0"
        rc, env = self.r0(base, self.repo.commit({fx: files[fx].replace("    static void check", "    // the helper\n"
                                                                                               "    static void check")}))
        self.assertEqual((rc, env["entries"], env["checks"]["R0"]["status"]), (0, [], "pass"))


class RuntimeHalf(test_r0_runtime.Case):
    """the runtime half's run part in `red --r0` on the repo's own adapter file (cli._not_built), minirun with the test
    stub as its runner: the PR's copy is proved there too"""
    AD = ".ekit/adapters/minirun.toml"
    BAD = ("passed = '(\\d+) passed'", "passed = '(\\d+) PASSED'")  # the pass control no longer reads as a pass

    def files(self, adapter):
        files = {self.AD: adapter}
        fx = test_r0_runtime.MINIRUN_FX
        for top, _, names in os.walk(fx):
            for n in names:
                with open(os.path.join(top, n)) as f:
                    files[".ekit/adapters/minirun.r0/" + os.path.relpath(os.path.join(top, n), fx).replace(os.sep, "/")] \
                        = f.read()
        return files

    def red(self, base, head):
        r = _kit.run_cli(["red", "--repo", self.repo, "--base", base, "--head", head, "--stack", "minirun",
                          "--test-paths", "tests/**", "--r0", self.cache])
        self.assertIn(r.returncode, (0, 1), r.stderr + r.stdout)
        return r.returncode, json.loads(r.stdout)

    def test_a_repair_whose_head_copy_proves_passes_with_no_waiver(self):
        good = test_r0_runtime.adapter_text()
        self.assertIn(self.BAD[0], good)
        base = self.commit(self.files(good.replace(*self.BAD)))
        rc, env = self.red(base, base)
        self.assertEqual((rc, env["checks"]["R0"]["status"]), (1, "fail"))  # the base's copy fails its control
        rc, env = self.red(base, self.commit({self.AD: good}))
        r0 = env["checks"]["R0"]
        self.assertEqual((rc, r0["status"], env["entries"]), (0, "pass", []), r0)
        self.assertEqual((r0["head"]["status"], r0["base"]["status"]), ("pass", "fail"))
        self.assertEqual(env["checks"]["R4"]["status"], "pass")  # not blocked

    def test_a_head_copy_that_breaks_a_control_names_it(self):
        good = test_r0_runtime.adapter_text()
        base = self.commit(self.files(good))
        rc, env = self.red(base, self.commit({self.AD: good.replace(*self.BAD)}))
        got = [e for e in env["entries"] if "stopped proving" in e["problem"]]
        self.assertEqual((rc, len(got)), (1, 1), env["entries"])
        self.assertIn("takes the `minirun` adapter from proven to fail", got[0]["problem"])
        self.assertIn("`control-pass` stopped proving", got[0]["problem"])
        self.assertEqual(env["checks"]["R4"]["status"], "pass")  # the base's copy proved: nothing blocked


def entry(name, folder, adapter, status):
    return f'[[stack]]\nname = "{name}"\nfolder = "{folder}"\nadapter = "{adapter}"\nstatus = "{status}"\n\n'


def minirun(**edits):
    with open(os.path.join(ADAPTERS, "minirun.toml"), encoding="utf-8") as f:
        text = f.read()
    for old, new in edits.values():
        text = text.replace(old, new)
    return text


A, B = ".ekit/adapters/a.toml", ".ekit/adapters/b.toml"
ARGS = ('args = ["run", "--mutate", "{mutate}", "--report", "{report}"]',
        'args = ["run", "--all", "--mutate", "{mutate}", "--report", "{report}"]')


class SameToolSwap(unittest.TestCase):
    def problems(self, head_b):
        repo = Repo(self)
        mb = repo.commit({A: minirun(), PLAN: entry("old", ".", A, "current")})
        head = repo.commit({B: head_b, PLAN: entry("new", ".", B, "current")})
        return [e["problem"] for e in r0_mod.editing(repo.path, mb, head)]

    def test_a_swap_for_the_same_tool_with_limits_as_strict_needs_no_one(self):
        self.assertEqual(self.problems(minirun(args=ARGS)), [])
        self.assertEqual(self.problems(minirun(args=ARGS) + "\n[limits]\nmax-mutants = 60\n"), [])

    def test_a_swap_that_loosens_a_limit_needs_a_person(self):
        got = self.problems(minirun(args=ARGS) + "\n[limits]\nmax-mutants = 10\n")
        self.assertEqual(len(got), 1, got)
        self.assertIn("`limits.max-mutants` 40 -> 10", got[0])
        self.assertNotIn("[mutation.tool]", got[0])

    def test_a_swap_to_another_mutation_tool_needs_a_person(self):
        for name, b in (("command", minirun(cmd=('command = "mut"', 'command = "mut2"'))),
                        ("name", minirun(name=('name = "mut"', 'name = "pit"'))),
                        ("fewer OSes", minirun(os=('os = ["linux", "macos", "windows"]', 'os = ["linux"]'))),
                        ("no tool", minirun(cut=(minirun()[minirun().index("[mutation.tool]"):], "")))):
            with self.subTest(name):
                got = self.problems(b)
                self.assertEqual(len(got), 1, got)
                self.assertIn("[mutation.tool] of the stack in folder `.` changed (.ekit/adapters/b.toml)", got[0])

    def test_an_edit_in_place_of_the_same_tool_still_needs_a_person(self):
        """#19: one adapter file's own [mutation.tool] edited is no swap"""
        repo = Repo(self)
        mb = repo.commit({A: minirun(), PLAN: entry("old", ".", A, "current")})
        head = repo.commit({A: minirun(args=ARGS)})
        got = [e["problem"] for e in r0_mod.editing(repo.path, mb, head)]
        self.assertEqual(len(got), 1, got)
        self.assertIn("[mutation.tool] of the stack in folder `.` changed", got[0])


if __name__ == "__main__":
    unittest.main()
