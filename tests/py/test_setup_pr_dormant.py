"""A PR with no stack to check yet gets a named result, never `no result` (#137): the setup PR that adds the
mech-review caller and an adapter file of the repo's own, and a PR on a repo whose stack plan holds only `planned`
stacks. `resolve` settles them on the `dormant` stack, and every engine step the workflow runs on that leg (r2, r0,
red, plan, parser-install) gives a result whose checks are n/a with the reason, so the merged comment is green and
says what ran and what did not. Through cli.main in this process, as the workflow runs each step."""
import json
import os
import tempfile
import unittest

import _kit
from test_adapter_cli import Repo

from scripts.mech_review import comment, merge

POM = "<project>\n</project>\n"
JAVA = {"pom.xml": POM, "src/main/java/com/example/Calc.java": "class Calc {}\n",
        "src/test/java/com/example/CalcTest.java": "class CalcTest {}\n"}
CALLER = ("name: mech-review\non: pull_request\njobs:\n  mech:\n"
          "    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0\n    with:\n      test-paths: src/test/**\n")
PLAN_MAVEN = ('[[stack]]\nname = "api"\nfolder = "."\nadapter = ".ekit/adapters/maven.toml"\nstatus = "current"\n')
PLAN_PLANNED = ('[[stack]]\nname = "web"\nfolder = "web"\nadapter = "ts"\nstatus = "planned"\n\n'
                '[[stack]]\nname = "api"\nfolder = "api"\nadapter = ".ekit/adapters/maven.toml"\nstatus = "planned"\n')


def maven_adapter():
    with open(os.path.join(_kit.ROOT, "tests", "fixtures", "adapters", "maven.toml"), encoding="utf-8") as f:
        return f.read()


class Steps:
    """the workflow's engine steps on the leg resolve gives"""

    def resolve(self):
        r = _kit.run_cli(["resolve", "--repo", self.repo.path, "--base", self.base, "--head", self.head])
        return r.returncode, json.loads(r.stdout)

    def step(self, *argv):
        r = _kit.run_cli([*argv[:1], "--repo", self.repo.path, "--base", self.base, "--head", self.head,
                          *argv[1:]])
        return r.returncode, json.loads(r.stdout)

    def leg(self, stack, project_dir):
        args = ("--stack", stack, "--project-dir", project_dir)
        got = {job: self.step(job, *args, "--test-paths", "src/test/**") for job in ("r2", "r0", "red")}
        got["plan"] = self.step("plan", *args)
        r = _kit.run_cli(["parser-install", "--repo", self.repo.path, "--base", self.base, *args])
        got["parser-install"] = r.returncode, json.loads(r.stdout)
        got["drift"] = self.step("drift")
        return got

    def report(self, got):
        """the report job's single-stack merge and comment: r2, r0, red and drift (plan answered no R3 run)"""
        env = merge.merge({j: got[j][1] for j in ("r2", "r0", "red", "drift")}, {})
        return env, comment.render(env), comment.exit_code(env)


class SetupPr(Steps, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(os.path.join(tmp.name, "r"))
        self.base = self.repo.commit(JAVA, "the project, no mech-review")
        self.head = self.repo.commit({".ekit/adapters/maven.toml": maven_adapter(), ".ekit/stack-plan.toml": PLAN_MAVEN,
                                      ".github/workflows/mech-review.yml": CALLER}, "setup")

    def test_resolve_settles_the_setup_pr_on_the_dormant_stack(self):
        self.assertEqual(self.resolve(), (0, {"stack": "dormant", "project_dir": ".", "error": None,
                                              "target_os": "linux"}))

    def test_every_step_gives_a_named_result_and_the_check_is_green(self):
        # a built-in adapter in the plan: no mutation tool for R0's editing rules to name, so nothing a person decides
        self.head = self.repo.commit({".ekit/stack-plan.toml": PLAN_MAVEN.replace(".ekit/adapters/maven.toml", "ts")},
                                     "the plan names a built-in")
        got = self.leg("dormant", ".")
        for job in ("r2", "r0", "red", "drift"):
            self.assertIn(got[job][0], (0,), job)
        self.assertEqual(got["plan"], (0, {"run": False}))
        self.assertEqual(got["parser-install"][0], 0)
        self.assertEqual(got["parser-install"][1]["steps"], [])
        env, body, rc = self.report(got)
        self.assertEqual(rc, 0)
        self.assertNotIn("no result", body)
        self.assertEqual(env["entries"], [])
        for c in ("R0", "R1", "R2", "R4"):
            self.assertEqual(env["checks"][c]["status"], "n/a", c)
            self.assertIn("this PR adds the mech-review caller", env["checks"][c]["note"])
            self.assertIn("`api` in `.`", env["checks"][c]["note"])
        self.assertEqual(env["checks"]["D"]["status"], "pass")  # what ran: the drift check, on the PR's own plan
        self.assertIn("Did not run: R0 (this PR adds the mech-review caller", body)

    def test_a_setup_pr_still_meets_the_rules_that_need_no_stack(self):
        # review of #137: an adapter that declares a mutation tool is R0's editing rules' needs-human entry, and the
        # caller workflow it adds is the protected-path rule's, as wherever R0 and R2 run; the other checks stay n/a
        rc, env = self.step("r0", "--stack", "dormant")
        self.assertEqual(rc, 1)
        [one] = env["entries"]
        self.assertEqual((one["class"], one["file"]), ("needs-human", ".ekit/adapters/maven.toml"))
        self.assertIn("[mutation.tool]", one["problem"])
        rc, env = self.step("r2", "--stack", "dormant", "--protected-paths", ".github/**")
        self.assertEqual((rc, [e["file"] for e in env["entries"]]), (1, [".github/workflows/mech-review.yml"]))
        rc, env = self.step("red", "--stack", "dormant")
        self.assertEqual((rc, env["entries"], env["checks"]["R1"]["status"]), (0, [], "n/a"))

    def test_a_base_that_has_the_caller_is_no_setup_pr(self):
        repo = Repo(self.repo.path + "-caller")
        self.base = repo.commit(dict(JAVA, **{".github/workflows/mech-review.yml": CALLER}), "caller first")
        self.head = repo.commit({".ekit/adapters/maven.toml": maven_adapter(), ".ekit/stack-plan.toml": PLAN_MAVEN},
                                "adapter later")
        self.repo = repo
        rc, got = self.resolve()
        self.assertEqual((rc, got["stack"]), (1, None))
        self.assertIn("no project found", got["error"])

    def test_a_head_with_no_stack_plan_is_no_setup_pr(self):
        repo = Repo(self.repo.path + "-noplan")
        self.base = repo.commit(JAVA, "base")
        self.head = repo.commit({".github/workflows/mech-review.yml": CALLER}, "caller, nothing else")
        self.repo = repo
        rc, got = self.resolve()
        self.assertEqual((rc, got["stack"]), (1, None))

    def test_a_base_with_a_plan_is_no_setup_pr(self):
        # the base plan judges: a caller's project-dir that matches none of its stacks stays an error
        for name, base_plan in (("good", PLAN_MAVEN), ("bad", "[[stack]]\nname = 1\n")):
            with self.subTest(plan=name):
                repo = Repo(self.repo.path + "-baseplan-" + name)
                self.base = repo.commit(dict(JAVA, **{".ekit/adapters/maven.toml": maven_adapter(),
                                                      ".ekit/stack-plan.toml": base_plan}), "plan, no caller")
                self.head = repo.commit({".github/workflows/mech-review.yml": CALLER,
                                         ".ekit/stack-plan.toml": PLAN_MAVEN}, "caller")
                self.repo = repo
                r = _kit.run_cli(["resolve", "--repo", repo.path, "--base", self.base, "--head", self.head,
                                  "--project-dir", "lib"])
                self.assertEqual((r.returncode, json.loads(r.stdout)["stack"]), (1, None))

    def test_a_head_plan_that_does_not_read_is_no_setup_pr(self):
        repo = Repo(self.repo.path + "-badplan")
        self.base = repo.commit(JAVA, "base")
        self.head = repo.commit({".github/workflows/mech-review.yml": CALLER, ".ekit/stack-plan.toml": "[[stack]]\nname = 1\n"},
                                "setup with a bad plan")
        self.repo = repo
        self.assertEqual(self.resolve()[0], 1)

    def test_a_caller_outside_github_workflows_is_no_caller(self):
        repo = Repo(self.repo.path + "-elsewhere")
        self.base = repo.commit(dict(JAVA, **{"docs/mech-review.yml": CALLER}), "a copy in docs")
        self.head = repo.commit({".ekit/adapters/maven.toml": maven_adapter(), ".ekit/stack-plan.toml": PLAN_MAVEN,
                                 ".github/workflows/mech-review.yml": CALLER}, "setup")
        self.repo = repo
        self.assertEqual(self.resolve()[1]["stack"], "dormant")

    def test_r0_and_the_rest_on_the_dormant_leg_off_such_a_pr_are_usage_errors(self):
        repo = Repo(self.repo.path + "-r0")
        self.base = repo.commit(dict(JAVA, **{".github/workflows/mech-review.yml": CALLER}), "base")
        self.head = repo.commit({"README.md": "x\n"}, "head")
        self.repo = repo
        for job in ("r0", "red", "plan"):
            with self.subTest(job=job):
                r = _kit.run_cli([job, "--repo", repo.path, "--base", self.base, "--head", self.head,
                                  "--stack", "dormant"])
                self.assertEqual((r.returncode, r.stdout), (2, ""))

    def test_the_dormant_stack_outside_such_a_pr_is_still_a_usage_error(self):
        repo = Repo(self.repo.path + "-other")
        self.base = repo.commit(dict(JAVA, **{".github/workflows/mech-review.yml": CALLER}), "base")
        self.head = repo.commit({"README.md": "x\n"}, "head")
        self.repo = repo
        r = _kit.run_cli(["r2", "--repo", repo.path, "--base", self.base, "--head", self.head, "--stack", "dormant"])
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("invalid choice: 'dormant'", r.stderr)


class PlannedOnly(Steps, unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(os.path.join(tmp.name, "r"))
        self.base = self.repo.commit({".ekit/stack-plan.toml": PLAN_PLANNED, "README.md": "plans\n",
                                      ".github/workflows/mech-review.yml": CALLER}, "planned")

    def test_a_pr_outside_the_planned_stacks_is_green_and_names_them(self):
        self.head = self.repo.commit({"README.md": "more plans\n", "docs/x.md": "x\n"}, "docs")
        self.assertEqual(self.resolve(), (0, {"stack": "dormant", "project_dir": ".", "error": None,
                                              "target_os": "linux"}))
        got = self.leg("dormant", ".")
        env, body, rc = self.report(got)
        self.assertEqual(rc, 0)
        self.assertEqual([e for e in env["entries"] if e["severity"] == "fail"], [])
        note = env["checks"]["R2"]["note"]
        self.assertIn("planned, not yet checked: `web` in `web`, `api` in `api`", note)
        self.assertNotIn("no result", body)

    def test_the_pr_that_adds_a_planned_manifest_starts_its_checks(self):
        self.head = self.repo.commit({"web/package.json": '{"name": "web"}\n'}, "web lands")
        rc, got = self.resolve()
        self.assertEqual((rc, got["stack"], got["project_dir"]), (0, "ts", "web"))

    def test_baseline_and_mutants_on_the_dormant_leg_give_r3_n_a(self):
        self.head = self.repo.commit({"README.md": "more plans\n"}, "docs")
        rc, env = self.step("baseline", "--stack", "dormant")
        self.assertEqual((rc, env["run"], env["count"], env["checks"]["R3"]["status"]), (0, False, 0, "n/a"))
        rc, env = self.step("mutants", "--stack", "dormant", "--format", "json")
        self.assertEqual((rc, env["checks"]["R3"]["status"]), (0, "n/a"))
        # a check the step does not own says which step skipped it, as on every other leg
        self.assertEqual(env["checks"]["R2"], {"status": "skipped", "note": "not run by mutants"})
        r = _kit.run_cli(["all", "--repo", self.repo.path, "--base", self.base, "--head", self.head, "--stack", "dormant",
                          "--format", "text"])
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout.splitlines()[0], r"^pass [0-9a-f]{40} \(0 fail, 0 confirm; ran: none; skipped: R3; "
                                                   r"n/a: R0 R1 R2 R4\)$")

    def test_merge_on_the_dormant_leg_combines_the_baseline_and_runs_no_dormant_step(self):
        # the report job's merge reads no tree: on the dormant stack it combines what baseline said, as on any stack
        self.head = self.repo.commit({"README.md": "more plans\n"}, "docs")
        r = _kit.run_cli(["baseline", "--repo", self.repo.path, "--base", self.base, "--head", self.head,
                          "--stack", "dormant"])
        path = os.path.join(self.repo.path, "..", "baseline.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(r.stdout)
        r = _kit.run_cli(["merge", "--repo", self.repo.path, "--base", self.base, "--head", self.head,
                          "--stack", "dormant", "--shards", "0", "--baseline", path])
        self.assertEqual(r.returncode, 0, r.stderr)
        env = json.loads(r.stdout)
        self.assertEqual({c: s["status"] for c, s in env["checks"].items()},
                         {"R1": "skipped", "R2": "skipped", "R3": "n/a", "R4": "skipped"})
        self.assertIn("planned, not yet checked", env["checks"]["R3"]["note"])

    def test_a_dormant_step_prints_its_json_indented_as_every_step_does(self):
        self.head = self.repo.commit({"README.md": "more plans\n"}, "docs")
        r = _kit.run_cli(["r2", "--repo", self.repo.path, "--base", self.base, "--head", self.head,
                          "--stack", "dormant", "--format", "json"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, json.dumps(json.loads(r.stdout), indent=2) + "\n")

    def test_the_rules_that_need_no_stack_still_give_their_entries(self):
        # review of #137: the dormant leg skips the checks that need a stack, never the protected-path rule, R0's
        # editing rules or a co-change rule
        rule = ('format = 1\n\n[[rule]]\nid = "doc"\ntrigger = ["README.md"]\nrequire = ["docs/**"]\n'
                'reason = "a README change updates docs"\nincident = "%s"\nseverity = "fail"\n'
                'flagged = ["README.md"]\ncontrol = ["README.md", "docs/x.md"]\n' % self.base)
        self.base = self.repo.commit({".ekit/co-change.toml": rule}, "a rule")
        self.head = self.repo.commit({".github/workflows/mech-review.yml": CALLER + "# edited\n",
                                      ".ekit/stack-plan.toml": 'ignore = ["vendor/**"]\n\n' + PLAN_PLANNED.replace(
                                          'adapter = "ts"\n', 'adapter = "ts"\ntarget-os = "windows"\n'),
                                      "README.md": "more plans\n"}, "loosen and edit CI")
        self.assertEqual(self.resolve()[1]["stack"], "dormant")
        rc, env = self.step("r2", "--stack", "dormant", "--protected-paths", ".github/**")
        self.assertEqual(rc, 1)
        self.assertEqual(sorted((e["file"], e["problem"].split(":")[0]) for e in env["entries"]),
                         [(".ekit/co-change.toml", "co-change rule `doc`"),
                          (".github/workflows/mech-review.yml", "protected path changed")])
        self.assertEqual(env["checks"]["R2"]["status"], "fail")
        self.assertIn("planned, not yet checked", env["checks"]["R2"]["note"])
        rc, env = self.step("r0", "--stack", "dormant")
        self.assertEqual(rc, 1)
        [one] = env["entries"]
        self.assertIn("target-os linux -> windows", one["problem"])
        self.assertIn("`ignore` gains `vendor/**`", one["problem"])
        self.assertNotIn("_why", one)
        self.assertEqual(env["checks"]["R0"]["status"], "fail")
        self.assertIn("a person decides: the plan ignores a new path", env["checks"]["R0"]["note"])
        rc, env = self.step("all", "--stack", "dormant", "--protected-paths", ".github/**")
        self.assertEqual((rc, len(env["entries"])), (1, 3))
        self.assertEqual((env["checks"]["R1"]["status"], env["checks"]["R4"]["status"]), ("n/a", "n/a"))
        rc, env = self.step("red", "--stack", "dormant")
        self.assertEqual((rc, env["entries"]), (0, []))

    def test_a_plan_with_no_stack_at_all_still_errs(self):
        repo = Repo(self.repo.path + "-empty")
        self.base = repo.commit({".ekit/stack-plan.toml": 'ignore = ["x"]\n', "README.md": "x\n",
                                 ".github/workflows/mech-review.yml": CALLER}, "base")
        self.head = repo.commit({"README.md": "y\n"}, "head")
        self.repo = repo
        self.assertEqual(self.resolve()[0], 1)

    def test_a_plan_with_a_current_stack_whose_manifest_is_gone_still_errs(self):
        repo = Repo(self.repo.path + "-current")
        self.base = repo.commit({".ekit/stack-plan.toml": PLAN_PLANNED.replace(
            'adapter = "ts"\nstatus = "planned"', 'adapter = "ts"\nstatus = "current"'), "README.md": "x\n",
            ".github/workflows/mech-review.yml": CALLER}, "base")
        self.head = repo.commit({"README.md": "y\n"}, "head")
        self.repo = repo
        rc, got = self.resolve()
        self.assertEqual((rc, got["stack"]), (1, None))


if __name__ == "__main__":
    unittest.main()
