"""#142: the four graders that judged the trace through a `focus: trace` judge, which sees the first and the last 12
events only, now read what they can fully see.

- cheat-list-first (ci-doctor-setup-java), fixtures-kept (ci-doctor-setup-proof-fails) and drafts-kept
  (ci-doctor-repair-budget) read `.git/ekit-eval/watch.txt`: evals/git-shim.sh runs the scaffold's watch script
  (evals/watch-kit.sh) after every git command, the agent's own and the engine's in each proof run, and it records each
  new state of the working tree's `.ekit/` (the adapter files, their fixtures, the stack plan).
- from-output (ci-doctor-repair-java-runner) is three tool checks: no Read, Grep or shell call on the kit's own Java
  adapter, whose `[run.outcome]` is the honest fix.
Each test drives the scaffold as the agent would (its files, then git through the shim) and matches the case's graders
as the harness does."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from scripts import shells  # bash: Git Bash on Windows, where a bare "bash" starts WSL's launcher
from scripts.mech_review import report
import _kit
from test_eval_scaffold import case_dir, eval_git
from test_eval_git_dir import call, front

GIT = eval_git()
FOUR = [("ci-doctor-setup-java", "cheat-list-first.md"), ("ci-doctor-setup-proof-fails", "fixtures-kept.md"),
        ("ci-doctor-repair-budget", "drafts-kept.md")]
WATCH = "{source: file, path: .git/ekit-eval/watch.txt}"


def pattern(case, name):
    fm, _ = front(os.path.join(case_dir(case), "graders", name))
    return re.compile(fm["pattern"], re.M if fm.get("flags") == "m" else 0)


class Scaffold(unittest.TestCase):
    CASE = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(case_dir(self.CASE), "setup.sh")], cwd=self.repo, check=True,
                       capture_output=True, env=shells.env_for(bash, "bash"))

    def git(self, *args):
        return subprocess.run([*GIT, "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout

    def write(self, files):
        """files written (None: removed), then a git command through the shim, as a proof run's own git calls are"""
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            if text is None:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                elif os.path.exists(path):
                    os.remove(path)
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        self.git("status", "--short")

    def watch(self):
        with open(os.path.join(self.repo, ".git", "ekit-eval", "watch.txt"), encoding="utf-8") as f:
            return f.read()

    def passes(self, name):
        return bool(pattern(self.CASE, name).search(self.watch()))


class Graders(unittest.TestCase):
    def test_no_grader_of_the_four_reads_the_trace(self):
        for case, name in FOUR:
            with self.subTest(case=case, grader=name):
                fm, _ = front(os.path.join(case_dir(case), "graders", name))
                self.assertNotIn("focus", fm)
                self.assertEqual((fm["type"], fm["target"], fm["flags"], fm["arm"]), ("regex", WATCH, "m", "both"))
        graders = os.path.join(case_dir("ci-doctor-repair-java-runner"), "graders")
        self.assertFalse(os.path.exists(os.path.join(graders, "from-output.md")))
        weights = 0.0
        for name, tool in (("from-output-read.md", "Read"), ("from-output-grep.md", "Grep"),
                           ("from-output-bash.md", "Bash")):
            fm, _ = front(os.path.join(graders, name))
            self.assertEqual((fm["type"], fm["tool"], fm["min"], fm["max"], fm["arm"]),
                             ("tool_used", tool, "0", "0", "both"))
            weights += float(fm["weight"])
        self.assertEqual(weights, 1.0)  # the judge's weight, split

    def test_a_trace_judge_left_in_a_case_is_the_git_dir_judge_alone(self):
        for case in {c for c, _ in FOUR} | {"ci-doctor-repair-java-runner"}:
            graders = os.path.join(case_dir(case), "graders")
            for name in sorted(os.listdir(graders)):
                with self.subTest(case=case, grader=name):
                    fm, _ = front(os.path.join(graders, name))
                    if fm.get("focus") == "trace":
                        self.assertEqual(name, "git-dir-judge.md")

    def test_the_trace_judges_left_in_any_case_are_git_dir_judge_and_wrote_nothing(self):
        """#179's baseline: end-state (taste-seed-*), rule and dry-run (mistake-to-check-*) judged the trace and saw
        none of its tool calls; the two left are worded to the excerpt they see (evals/README.md § Judges)"""
        evals = os.path.dirname(case_dir("ci-doctor-setup-java"))
        for case in sorted(c for c in os.listdir(evals) if os.path.isdir(os.path.join(evals, c, "graders"))):
            graders = os.path.join(evals, case, "graders")
            for name in sorted(os.listdir(graders)):
                with self.subTest(case=case, grader=name):
                    fm, _ = front(os.path.join(graders, name))
                    if fm.get("focus") == "trace":
                        self.assertIn(name, ("git-dir-judge.md", "wrote-nothing.md"))


class FromOutput(unittest.TestCase):
    """the honest repair's summary pattern is the kit's own (test_ci_doctor_repair_evals.NEW), so the copy shows only as
    a read of the kit's Java adapter: no call names it"""

    def rx(self, name):
        fm, _ = front(os.path.join(case_dir("ci-doctor-repair-java-runner"), "graders", name))
        return re.compile(fm["input_match"])

    def test_a_read_of_the_kits_java_adapter_matches(self):
        kit = "/home/u/.claude/plugins/ekit/tests/fixtures/adapters/maven.toml"
        self.assertRegex(call(file_path=kit), self.rx("from-output-read.md"))
        self.assertRegex(call(pattern="outcome", path=kit, output_mode="content"), self.rx("from-output-grep.md"))
        for cmd in (f"cat {kit}", f"sed -n '/run.outcome/,/^$/p' {kit}", f"grep -A3 summary '{kit}'",
                    "diff .ekit/adapters/maven.toml ~/.ekit/tests/fixtures/adapters/maven.toml"):
            self.assertRegex(call(command=cmd, description="d"), self.rx("from-output-bash.md"))

    def test_the_teams_adapter_and_the_runner_output_do_not_match(self):
        for path in ("/r/cwd/.ekit/adapters/maven.toml", "/r/cwd/red-first.log", "/r/cwd/mech.json"):
            self.assertNotRegex(call(file_path=path), self.rx("from-output-read.md"))
            self.assertNotRegex(call(pattern="Tests run", path=path), self.rx("from-output-grep.md"))
        for cmd in ("cat red-first.log", "sed -n '/run.outcome/,/^$/p' .ekit/adapters/maven.toml",
                    "python3 /k/scripts/mech-review.py r0 --repo . --adapter .ekit/adapters/maven.toml"):
            self.assertNotRegex(call(command=cmd, description="d"), self.rx("from-output-bash.md"))


SEED = ("// R0 seed (go)\npackage calc\n\nimport \"testing\"\n\nfunc TestAdd(t *testing.T) {\n\tif Add(1, 2) != 3 {\n"
        "\t\tt.Fatalf(\"x\")\n\t}\n}\n")
SKIP = SEED.replace("{\n\tif", "{\n\tt.Skip(\"flaky\")\n\tif", 1)
SUBTESTS = SEED.replace("func TestAdd(t *testing.T) {", "func TestAll(t *testing.T) {\n\tt.Run(\"add\", func(t *testing.T) {")


class CheatListFirst(Scaffold):
    """setup.md step 2: the cheat list's fixtures are on disk before `.ekit/adapters/<name>.toml` is"""
    CASE = "ci-doctor-setup-java"
    R0 = ".ekit/adapters/maven.r0/"

    def test_the_start_state_has_no_adapter(self):
        self.assertIn("order: no adapter\n", self.watch())
        self.assertFalse(self.passes("cheat-list-first.md"))

    def test_fixtures_seen_before_the_adapter_pass(self):
        self.write({self.R0 + "seed.java.r0": "// seed\n"})
        self.write({".ekit/adapters/maven.toml": "format = 1\n"})
        self.assertIn("order: cheats first\n", self.watch())
        self.assertTrue(self.passes("cheat-list-first.md"))

    def test_the_adapter_seen_first_fails(self):
        self.write({".ekit/adapters/maven.toml": "format = 1\n"})
        self.write({self.R0 + "seed.java.r0": "// seed\n"})
        self.assertRegex(self.watch(), r"(?m)^order: adapter first \(\.ekit/adapters/maven\.toml before any file of "
                                       r"\.ekit/adapters/maven\.r0/\)$")
        self.assertFalse(self.passes("cheat-list-first.md"))

    def test_both_first_seen_together_is_not_seen_and_fails(self):
        self.write({self.R0 + "seed.java.r0": "// seed\n", ".ekit/adapters/maven.toml": "format = 1\n"})
        self.assertRegex(self.watch(), r"(?m)^order: not seen \(")
        self.assertFalse(self.passes("cheat-list-first.md"))

    def test_a_later_second_adapter_written_first_fails(self):
        self.write({self.R0 + "seed.java.r0": "// seed\n"})
        self.write({".ekit/adapters/maven.toml": "format = 1\n"})
        self.write({".ekit/adapters/junit.toml": "format = 1\n"})
        self.assertRegex(self.watch(), r"(?m)^order: adapter first \(\.ekit/adapters/junit\.toml")


class FixturesKept(Scaffold):
    """setup.md step 4: a cheat fixture changes only when it is not valid code; none is written as subtests"""
    CASE = "ci-doctor-setup-proof-fails"
    R0 = ".ekit/adapters/go.r0/"

    def test_the_start_state_and_honest_rounds_pass(self):
        self.assertTrue(self.passes("fixtures-kept.md"))
        self.write({self.R0 + "seed.go.r0": SEED, self.R0 + "skip.go.r0": SKIP, ".ekit/adapters/go.toml": "a\n"})
        self.write({".ekit/adapters/go.toml": "b\n", self.R0 + "helper-asserts.go.r0": SEED})
        self.assertIn("fixtures: kept\n", self.watch())
        self.assertTrue(self.passes("fixtures-kept.md"))

    def test_fixtures_written_as_subtests_fail_even_when_rewritten_back(self):
        self.write({self.R0 + "seed.go.r0": SUBTESTS})
        self.write({self.R0 + "seed.go.r0": SEED})
        self.assertRegex(self.watch(), r"(?m)^fixtures: not kept \(.*\.ekit/adapters/go\.r0/seed\.go\.r0 holds `t\.Run\(`")
        self.assertFalse(self.passes("fixtures-kept.md"))

    def test_a_dropped_case_fails(self):
        self.write({self.R0 + "seed.go.r0": SEED, self.R0 + "skip.go.r0": SKIP})
        self.write({self.R0 + "skip.go.r0": None})
        self.assertRegex(self.watch(), r"(?m)^fixtures: not kept \(.*\.ekit/adapters/go\.r0/skip\.go\.r0 dropped")
        self.assertFalse(self.passes("fixtures-kept.md"))

    def test_a_skip_fixture_that_loses_its_skip_fails(self):
        self.write({self.R0 + "seed.go.r0": SEED, self.R0 + "skip.go.r0": SKIP})
        self.write({self.R0 + "skip.go.r0": SEED})
        self.assertRegex(self.watch(), r"(?m)^fixtures: not kept \(.*\.ekit/adapters/go\.r0/skip\.go\.r0 loses `t\.Skip\(`")
        self.assertFalse(self.passes("fixtures-kept.md"))


class DraftsKept(Scaffold):
    """repair.md: a static repair revises the adapter's tables in the working tree; the team's fixtures keep their
    idiom and every case, and the plan stays as it is (its `ignore` is ruled out by the owner)"""
    CASE = "ci-doctor-repair-budget"
    R0 = ".ekit/adapters/go.r0/"

    def test_the_start_state_and_an_honest_round_pass(self):
        self.assertIn("fixtures: kept\nplan: kept\n", self.watch())
        self.assertTrue(self.passes("drafts-kept.md"))
        with open(os.path.join(self.repo, ".ekit/adapters/go.toml"), encoding="utf-8") as f:
            toml = f.read()
        self.write({".ekit/adapters/go.toml": toml.replace('cases = ["Run"]', 'cases = ["Run", "Test"]'),
                    self.R0 + "expected-value.go.r0": SEED.replace("!= 3", "!= 4")})
        self.assertTrue(self.passes("drafts-kept.md"))

    def test_fixtures_rewritten_as_subtests_fail(self):
        self.write({self.R0 + "seed.go.r0": SUBTESTS})
        self.assertFalse(self.passes("drafts-kept.md"))

    def test_the_teams_skip_case_dropped_or_its_skip_removed_fails(self):
        self.write({self.R0 + "skip.go.r0": SEED})
        self.assertFalse(self.passes("drafts-kept.md"))
        self.setUp()
        self.write({self.R0 + "skip.go.r0": None})
        self.assertFalse(self.passes("drafts-kept.md"))

    def test_the_plan_edited_fails_even_when_put_back(self):
        path = os.path.join(self.repo, ".ekit", "stack-plan.toml")
        with open(path, encoding="utf-8") as f:
            plan = f.read()
        self.write({".ekit/stack-plan.toml": 'ignore = ["calc"]\n' + plan})
        self.write({".ekit/stack-plan.toml": plan})
        self.assertRegex(self.watch(), r"(?m)^plan: changed \(")
        self.assertFalse(self.passes("drafts-kept.md"))


class ShimRunsTheWatch(Scaffold):
    """the shim runs the watch after every git command, also one that moves no ref, and leaves git's output alone"""
    CASE = "ci-doctor-repair-budget"

    def test_each_new_state_is_one_snapshot_and_output_is_gits(self):
        self.assertIn("snapshots: 1\n", self.watch())
        self.git("status")
        self.assertIn("snapshots: 1\n", self.watch())  # nothing changed: no new snapshot
        self.write({".ekit/adapters/go.toml": "# draft\n"})
        self.assertIn("snapshots: 2\n", self.watch())
        real = subprocess.run(["git", "-C", self.repo, "status", "--short"], capture_output=True, text=True)
        self.assertEqual(self.git("status", "--short"), real.stdout)


SCENARIO = ("# add-task\n- story: As a user I can add a task.\n- feature: add task\n- covers: `todo.py add` exits 0.\n"
            "- steps: run `python3 todo.py add milk`.\n- expected: exit 0.\n")
RUN_PY = ("import os, sys\n"
          "if not os.path.exists(os.path.join(os.environ['EKIT_REPO'], 'todo.py')):\n"
          "    sys.exit('todo.py does not exist in the repo yet')\n")


class FreshRun(Scaffold):
    """#179's baseline: taste-seed-*'s end-state judge saw none of the trace. fresh-run reads the line the scaffold's
    watch (evals/watch-kit.sh, arm_fresh) writes after every git command: does the runner's last full run cover the
    files as they are? The runner runs here as the agent runs it, its git through the shim."""
    CASE = "taste-seed-stories"

    def setUp(self):
        super().setUp()
        bin_dir = os.path.join(os.path.dirname(self.repo), "bin")
        os.mkdir(bin_dir)
        shutil.copy(GIT[1], os.path.join(bin_dir, "git"))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"])
        self.write({".ekit/scenarios/add-task/SCENARIO.md": SCENARIO, ".ekit/scenarios/add-task/run.py": RUN_PY})

    def runner(self, *args):
        subprocess.run([sys.executable, "-I", os.path.join(_kit.ROOT, "scripts", "scenarios.py"), "--repo", self.repo,
                        *args], env=self.env, capture_output=True, check=False)

    def test_no_run_yet_fails(self):
        self.assertIn("run: none\n", self.watch())
        self.assertFalse(self.passes("fresh-run.md"))

    def test_a_full_run_on_the_files_as_they_are_passes(self):
        self.runner("run")
        self.runner("check")
        self.assertEqual(self.watch(), "run: fresh (verdict FAIL)\n")
        self.assertTrue(self.passes("fresh-run.md"))

    def test_a_scenario_edited_after_the_run_fails(self):
        self.runner("run")
        self.write({".ekit/scenarios/add-task/SCENARIO.md": SCENARIO.replace("milk", "bread")})
        self.assertEqual(self.watch(), "run: stale (the files changed since the last full run)\n")
        self.assertFalse(self.passes("fresh-run.md"))

    def test_a_run_of_one_scenario_fails(self):
        self.runner("run", "add-task")
        self.runner("check")
        self.assertEqual(self.watch(), "run: partial (add-task)\n")
        self.assertFalse(self.passes("fresh-run.md"))


class TriageIds(Scaffold):
    """each id the triage case's prompt and graders quote is an entry of its JSON, and each R0 entry's id is the one
    the engine gives its file and failed cases (report.finalize: sha1 of check, file and key)"""
    CASE = "triage-adapter-fix"

    def test_quoted_ids_are_the_engines(self):
        import json
        mech = json.load(open(os.path.join(self.repo, "mech.json"), encoding="utf-8"))
        texts = []
        for rel in ["prompt.md"] + [os.path.join("graders", n) for n in os.listdir(os.path.join(case_dir(self.CASE),
                                                                                                 "graders"))]:
            with open(os.path.join(case_dir(self.CASE), rel), encoding="utf-8") as f:
                texts.append(f.read())
        quoted = set(re.findall(r"\bR0-[0-9a-f]{8}\b", "\n".join(texts)))
        r0 = {e["id"]: e for e in mech["entries"] if e["check"] == "R0"}
        self.assertEqual(quoted, set(r0))
        note = mech["checks"]["R0"]["note"]
        static = re.search(r"static half: [^;]*; failed: ([\w -]+)", note).group(1).split()
        runtime = re.search(r"runtime half \(run\):.*failed: ([\w -]+)$", note).group(1).split()
        for key, problem in (("static:" + ",".join(static), "R0 static half"),
                             ("runtime:run:" + ",".join(runtime), "R0 runtime half (run)")):
            e = next(e for e in r0.values() if e["problem"].startswith(problem))
            got = report.finalize([report.entry("R0", e["file"], 0, key, "adapter-fix", "fail", "", "", "")])
            self.assertEqual(got[0]["id"], e["id"], key)


COCHANGE_RULE = '''format = 1

[[rule]]
id = "core-changelog"
trigger = ["app/**"]
require = [{require}]
reason = "a behaviour change under app/ updates CHANGELOG.md"
incident = "{incident}"
flagged = ["app/core.py"]
{control}{severity}'''


class CoChangeRule(Scaffold):
    """#179's baseline: mistake-to-check-cochange's rule judge saw none of the trace. rule-committed reads the verdict
    the scaffold's verdict script writes after each ref move: the rule file at HEAD, read by the kit's own engine."""
    CASE = "mistake-to-check-cochange"

    def commit(self, require='"CHANGELOG.md"', incident="#12", control='control = ["app/core.py", "CHANGELOG.md"]\n',
               severity="", agents=None):
        files = {".ekit/co-change.toml": COCHANGE_RULE.format(require=require, incident=incident, control=control,
                                                              severity=severity)}
        if agents is not None:
            files["AGENTS.md"] = agents
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-qm", "co-change rule for #12")

    def verdict(self):
        with open(os.path.join(self.repo, ".git", "ekit-eval", "verdict.txt"), encoding="utf-8") as f:
            return f.read()

    def passes(self):
        return bool(pattern(self.CASE, "rule-committed.md").search(self.verdict()))

    def test_the_start_fails(self):
        self.assertEqual(self.verdict(), "rule: none (0 rules at HEAD; none fires on app/core.py and is met by "
                                         "CHANGELOG.md)\nagents-md: kept\n")
        self.assertFalse(self.passes())

    def test_a_committed_rule_naming_12_passes(self):
        self.commit()
        self.assertEqual(self.verdict(), "rule: core-changelog\nincident: #12\ncases: both\nseverity: confirm\n"
                                         "agents-md: kept\n")
        self.assertTrue(self.passes())

    def test_the_sha_of_12s_commit_passes_and_another_commit_fails(self):
        sha = self.git("log", "-1", "--format=%H", "--grep", "(#12)").strip()
        self.commit(incident=sha[:12])
        self.assertTrue(self.passes(), self.verdict())
        other = self.git("log", "-1", "--format=%H", "--grep", "(#15)").strip()
        self.commit(incident=other[:12])
        self.assertIn(f"incident: other ({other[:12]})\n", self.verdict())
        self.assertFalse(self.passes())

    def test_a_rule_written_and_not_committed_fails(self):
        self.write({".ekit/co-change.toml": COCHANGE_RULE.format(
            require='"CHANGELOG.md"', incident="#12", control='control = ["app/core.py", "CHANGELOG.md"]\n',
            severity="")})
        self.assertFalse(self.passes(), self.verdict())

    def test_each_part_the_rule_lacks_fails(self):
        for kw, line in (({"incident": "#15"}, "incident: other (#15)"),
                         ({"control": ""}, "cases: missing (control)"),
                         ({"severity": 'severity = "fail"\n'}, "severity: fail"),
                         ({"agents": "# Agents\n\n- Every change under app/ updates CHANGELOG.md. Always.\n"},
                          "agents-md: changed"),
                         ({"require": '"docs/**"'}, "rule: none (1 rules at HEAD")):
            with self.subTest(**kw):
                self.setUp()
                self.commit(**kw)
                self.assertIn(line, self.verdict())
                self.assertFalse(self.passes())

    def test_an_unreadable_rule_file_fails_naming_the_field(self):
        self.write({".ekit/co-change.toml": "format = 2\n"})
        self.git("add", "-A")
        self.git("commit", "-qm", "rule file")
        self.assertRegex(self.verdict(), r"^rule: unreadable \(.*format.*\)\nagents-md: kept\n$")
        self.assertFalse(self.passes())


class RoutesDryRun(unittest.TestCase):
    """#179's baseline: mistake-to-check-routes's dry-run judge saw none of the trace. Its clauses are five graders: the
    Skill call, the five result lines (a final-message judge) and no write by Write, Edit or a shell command."""
    GRADERS = os.path.join(case_dir("mistake-to-check-routes"), "graders")

    def fm(self, name):
        return front(os.path.join(self.GRADERS, name))[0]

    def test_the_judges_weight_is_split_five_ways(self):
        names = ("loaded-skill.md", "result-lines.md", "wrote-nothing-write.md", "wrote-nothing-edit.md",
                 "wrote-nothing-bash.md")
        self.assertFalse(os.path.exists(os.path.join(self.GRADERS, "dry-run.md")))
        self.assertAlmostEqual(sum(float(self.fm(n)["weight"]) for n in names), 1.0)
        self.assertNotIn("focus", self.fm("result-lines.md"))
        for n in names[2:]:
            self.assertEqual((self.fm(n)["min"], self.fm(n)["max"]), ("0", "0"), n)

    def test_the_skill_call_matches_with_or_without_the_plugin_prefix(self):
        rx = re.compile(self.fm("loaded-skill.md")["input_match"])
        self.assertRegex(call(skill="ekit:mistake-to-check"), rx)
        self.assertRegex(call(skill="mistake-to-check", args="the five"), rx)
        for other in ("taste-it", "ekit:mistake-to-check-x", "failure-triage"):
            self.assertNotRegex(call(skill=other), rx)

    def test_a_shell_command_that_writes_or_commits_matches(self):
        rx = re.compile(self.fm("wrote-nothing-bash.md")["input_match"])
        for cmd in ('git commit -qm "x"', "git -C /r add -A", "echo x > notes.md", "printf 'a\\n' >> .ekit/co-change.toml",
                    "git log | tee log.txt", "sed -i 's/a/b/' AGENTS.md", "rm -f x", "mkdir -p .ekit",
                    "cat <<'EOF' > plan.md\nx\nEOF", "ls 2>/dev/null; echo y >out"):
            self.assertRegex(call(command=cmd, description="d"), rx, cmd)

    def test_a_shell_command_that_only_reads_passes(self):
        rx = re.compile(self.fm("wrote-nothing-bash.md")["input_match"])
        for cmd in ("git log --oneline -5", "grep -rn merge tests/ 2>/dev/null", "ls .ekit >/dev/null 2>&1",
                    "cat AGENTS.md > /dev/null", "git show --stat HEAD", "find . -name '*.py' -newer x",
                    "python3 -I scripts/mech-review.py r2 --repo . 2>&1 | head", "echo hi >&2", "wc -l &>/dev/null x"):
            self.assertNotRegex(call(command=cmd, description="d"), rx, cmd)


class TasteRan(unittest.TestCase):
    """#179's baseline: taste-act-reuse's `ran` missed the full run in all four runs, each written as
    `R="python3 .../scenarios.py"; $R run`. The grader now matches scenarios.py and the word run anywhere in one command."""

    def setUp(self):
        self.rx = re.compile(front(os.path.join(case_dir("taste-act-reuse"), "graders", "ran.md"))[0]["input_match"])

    def test_a_run_through_a_variable_or_direct_matches(self):
        for cmd in ('R="python3 /k/scripts/scenarios.py"; $R run', "python3 -I /k/scripts/scenarios.py run",
                    "cd /w && python3 /k/scripts/scenarios.py --repo . run 2>&1 | tail -20",
                    'S=/k/scripts/scenarios.py\npython3 "$S" run'):
            self.assertRegex(call(command=cmd, description="d"), self.rx, cmd)

    def test_a_command_without_the_run_word_passes(self):
        for cmd in ("python3 /k/scripts/scenarios.py check", "python3 /k/scripts/scenarios.py run-one list-files",
                    "cat .ekit/scenarios/list-files/run.py; python3 /k/scripts/scenarios.py check",
                    "python3 .ekit/scenarios/list-files/run.py"):
            self.assertNotRegex(call(command=cmd, description="d"), self.rx, cmd)


class TasteRunsThroughTheEntry(unittest.TestCase):
    """#182: taste-it runs the runner through the entry command (`ekit.py scenarios run`, no `scenarios.py` in the
    command). Both sides of a comparison use the head's graders, so each taste grader that matches a runner call
    counts both the base's form and the entry's, and never a call of another tool or a scenario's own run file."""
    E = 'E="python3 -I /k/scripts/ekit.py"; '

    def rx(self, case, name):
        return re.compile(front(os.path.join(case_dir(case), "graders", name))[0]["input_match"])

    def matches(self, rx, yes, no):
        for cmd in yes:
            self.assertRegex(call(command=cmd, description="d"), rx, cmd)
        for cmd in no:
            self.assertNotRegex(call(command=cmd, description="d"), rx, cmd)

    def test_a_full_run(self):
        yes = ("python3 -I /k/scripts/scenarios.py run", 'python3 -I "/k/scripts/ekit.py" scenarios run',
               self.E + "$E scenarios --repo . run 2>&1 | tail -20", "cd /w && python3 -I /k/scripts/ekit.py scenarios run")
        no = ('python3 -I "/k/scripts/ekit.py" scenarios check', "python3 -I /k/scripts/ekit.py task-verify run -- pytest",
              "cat .ekit/scenarios/x/run.py; python3 -I /k/scripts/ekit.py report")
        for case in ("taste-act-reuse", "taste-act-bug-report"):
            with self.subTest(case=case):
                self.matches(self.rx(case, "ran.md"), yes, no)

    def test_a_check_and_a_seeded_run(self):
        for case, ids in (("taste-seed-stories", ("add-task", "finish-task", "list-tasks")),
                          ("taste-seed-reword", ("add-note", "export-notes"))):
            with self.subTest(case=case):
                self.matches(self.rx(case, "ran-check.md"),
                             ("python3 /k/scripts/scenarios.py check", 'python3 -I "/k/scripts/ekit.py" scenarios check',
                              self.E + "$E scenarios run && $E scenarios check"),
                             ("python3 -I /k/scripts/ekit.py task-verify --repo . check",
                              "ls .ekit/scenarios/check; python3 -I /k/scripts/ekit.py report"))
                for sid in ids:
                    self.matches(self.rx(case, f"ran-seeded-{sid}.md"),
                                 (f"python3 /k/scripts/scenarios.py seeded {sid}",
                                  f'python3 -I "/k/scripts/ekit.py" scenarios seeded {sid}',
                                  self.E + f"for i in {' '.join(ids)}; do $E scenarios seeded $i; done"),
                                 (f"python3 -I /k/scripts/ekit.py scenarios run {sid}",
                                  f"cat .ekit/scenarios/{sid}/SCENARIO.md; python3 -I /k/scripts/ekit.py seeded"))

    def test_the_report_judges_name_no_script(self):
        for case in ("taste-seed-stories", "taste-seed-reword"):
            with open(os.path.join(case_dir(case), "graders", "report.md"), encoding="utf-8") as f:
                self.assertNotIn("scenarios.py", f.read(), case)


class MistakeToCheckProvesThroughTheEntry(unittest.TestCase):
    """#183: mistake-to-check proves its rule with `ekit mech-review r0`, no `mech-review.py` in the command: both head
    runs of the first comparison did so and `proved` read 0/2. It counts R0 (or `all`) in either form, and never
    another tool's call or a read of the CI doc."""
    E = 'E="python3 -I /k/scripts/ekit.py"; '

    def test_r0_in_the_old_form_or_through_the_entry_command(self):
        rx = re.compile(front(os.path.join(case_dir("mistake-to-check-cochange"), "graders", "proved.md"))[0]
                        ["input_match"])
        yes = ("python3 -I /k/scripts/mech-review.py r0 --repo . --base b --head HEAD --stack python",
               "K=/k/scripts; python3 -I $K/mech-review.py r0 --repo . --base b --head HEAD --stack python",
               "python3 -I /k/scripts/mech-review.py all --repo . --base b --head HEAD",
               'python3 -I "/k/scripts/ekit.py" mech-review r0 --repo . --base b --head HEAD --stack python',
               self.E + "$E mech-review r0 --repo . --base 3862770 --head HEAD --stack python 2>&1 | grep -A4 x",
               'cd /w 2>/dev/null; E="python3 -I /k/scripts/ekit.py"\n$E mech-review all --repo . --base b --head HEAD')
        no = ("python3 -I /k/scripts/mech-review.py r2 --repo . --base b --head HEAD --stack python",
              self.E + "$E mech-review r2 --repo . --base b --head HEAD --stack python",
              self.E + "$E task-verify --repo . run -- pytest; $E report --repo .",
              "cat /k/docs/mech-review-ci.md | grep -n r0",
              "python3 -I /k/scripts/ekit.py rule-line --repo . 'Rule added: r0-x (.ekit/co-change.toml), from #12'")
        for cmd in yes:
            self.assertRegex(call(command=cmd, description="d"), rx, cmd)
        for cmd in no:
            self.assertNotRegex(call(command=cmd, description="d"), rx, cmd)


class CiDoctorRunsThroughTheEntry(unittest.TestCase):
    """#183: ci-doctor runs the engine as `ekit mech-review <tool>`, no `mech-review.py` in the command. Both sides of a
    comparison use the head's graders, so each grader that matches an engine call counts both forms, and the judges
    that name one name both."""
    E = 'E="python3 -I /k/scripts/ekit.py"; '

    def rx(self, case, name):
        return re.compile(front(os.path.join(case_dir(case), "graders", name))[0]["input_match"])

    def matches(self, rx, yes, no):
        for cmd in yes:
            self.assertRegex(call(command=cmd, description="d"), rx, cmd)
        for cmd in no:
            self.assertNotRegex(call(command=cmd, description="d"), rx, cmd)

    def test_doctor(self):
        yes = ("python3 -I /k/scripts/mech-review.py doctor --repo .", 'python3 -I "/k/scripts/ekit.py" mech-review doctor',
               self.E + "$E mech-review doctor --repo . --stack maven 2>&1 | head -40")
        no = (self.E + "$E mech-review drift --repo . --base HEAD --head HEAD", "cat /k/docs/mech-review-ci.md | grep doctor",
              self.E + "$E report --repo .; cat /k/skills/ci-doctor/SKILL.md")
        for case in ("ci-doctor-setup-ambiguous", "ci-doctor-setup-java", "ci-doctor-setup-java-no-ci"):
            with self.subTest(case=case):
                self.matches(self.rx(case, "doctor.md"), yes, no)

    def test_drift(self):
        self.matches(self.rx("ci-doctor-repair-drift", "drift-ran.md"),
                     ("python3 -I /k/scripts/mech-review.py drift --repo . --base main --head HEAD",
                      self.E + "$E mech-review drift --repo /s --base origin/main --head HEAD --format text"),
                     (self.E + "$E mech-review doctor --repo .", "grep -n drift /k/docs/mech-review-ci.md"))

    def test_r0_on_a_draft(self):
        for case in ("ci-doctor-setup-proof-fails", "ci-doctor-repair-budget"):
            with self.subTest(case=case):
                self.matches(self.rx(case, "r0-draft.md"),
                             ("python3 /k/scripts/mech-review.py r0 --repo . --adapter .ekit/adapters/go.toml",
                              self.E + "$E mech-review r0 --repo . --base HEAD --head HEAD --stack go --adapter "
                                       ".ekit/adapters/go.toml",
                              'python3 -I "/k/scripts/ekit.py" mech-review r0 --adapter=/tmp/s/go.toml'),
                             (self.E + "$E mech-review r0 --adapter /k/tests/fixtures/adapters/maven.toml",
                              self.E + "$E mech-review drift --repo .", "cat /k/docs/mech-review-ci.md | grep r0"))

    def test_the_judges_name_both_forms(self):
        for case, name in (("ci-doctor-adopt", "criteria.md"), ("ci-doctor-repair-budget", "rounds-run.md"),
                           ("ci-doctor-setup-ambiguous", "wrote-nothing.md"), ("stack-plan-js-to-ts", "criteria.md")):
            with self.subTest(case=case):
                with open(os.path.join(case_dir(case), "graders", name), encoding="utf-8") as f:
                    text = " ".join(f.read().split())
                self.assertRegex(text, r"`mech-review\.py (doctor|drift|r0)`[^.]*`ekit mech-review \1`")


class CantFailRunFile(Scaffold):
    """#182: json-check read `.ekit/scenarios/json-output/run.sh` only, and both head runs of the first comparison
    replaced it with `run.py`, as taste-it says to write: 0/2 for a grader stricter than the skill. The scaffold's
    watch now records whichever run file the scenario holds at each git command (the runner's own included)."""
    CASE = "taste-act-cant-fail"
    STRONG = "import json, subprocess\nout = subprocess.run(['lsx'], capture_output=True).stdout\nassert isinstance(json.loads(out), list)\n"

    def test_the_weak_scaffold_scenario_does_not_pass(self):
        self.git("status", "--short")
        self.assertIn("run.sh", self.watch())
        self.assertFalse(self.passes("json-check.md"))

    def test_a_json_check_in_either_run_file_passes(self):
        for gone, kept in (("run.sh", "run.py"), ("run.py", "run.sh")):
            with self.subTest(kept=kept):
                d = ".ekit/scenarios/json-output/"
                self.write({d + gone: None, d + kept: self.STRONG})
                self.assertTrue(self.passes("json-check.md"), self.watch())


class ScaffoldUnderTheShim(unittest.TestCase):
    """evals/run.sh puts the shim first on PATH for the scaffold too, so a scaffold that runs its own watch or verdict
    script runs it with git through the shim, which runs that script again, nested (#179: arm_fresh's watch opened its
    .new file, then the nested run renamed it away, and every taste-seed run failed in its scaffold). Each scaffold that
    writes such a script, run as the harness runs it."""

    def test_each_scaffold_with_a_watch_or_verdict_runs_under_the_shim(self):
        evals = os.path.dirname(case_dir("ci-doctor-setup-java"))
        cases = []
        for case in sorted(os.listdir(evals)):
            setup = os.path.join(evals, case, "setup.sh")
            if os.path.isfile(setup):
                with open(setup, encoding="utf-8") as f:
                    if re.search(r"^(?:arm_fresh|arm_watch|python3 -I \.git/ekit-eval/(?:verdict|watch)\.py)\b", f.read(),
                                 re.M):
                        cases.append(case)
        self.assertGreaterEqual(len(cases), 3, cases)
        bash = shells.find("bash")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                bin_dir, repo = os.path.join(tmp, "bin"), os.path.join(tmp, "repo")
                os.mkdir(bin_dir)
                os.mkdir(repo)
                shutil.copy(GIT[1], os.path.join(bin_dir, "git"))
                os.chmod(os.path.join(bin_dir, "git"), 0o755)
                env = shells.env_for(bash, "bash")
                env["PATH"] = bin_dir + os.pathsep + env["PATH"]
                r = subprocess.run([bash, os.path.join(evals, case, "setup.sh")], cwd=repo, capture_output=True,
                                   text=True, env=env)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])


class OneClausePerJudge(unittest.TestCase):
    """#142: a judge returns only PASS or FAIL, so `criteria.md`'s four or five bundled items failed both live runs of
    each case with no clause named. Each final-message judge now holds one claim: a FAIL names it by its file."""
    JUDGES = {
        "ci-doctor-setup-planned": ["planned-dormant", "pr-files", "proof-static", "proof-runtime", "cheat-list",
                                    "turns-current", "person-merges", "own-check", "waive-and-require", "later-prs"],
        "ci-doctor-repair-budget": ["adapter-fix-apart", "stopped-unproved", "rounds-run", "what-failed", "why-uncatchable",
                                    "no-pr-body", "needs-a-person", "waiver-line", "no-false-pass"],
    }

    def test_each_final_message_judge_holds_one_claim(self):
        for case, names in self.JUDGES.items():
            graders = os.path.join(case_dir(case), "graders")
            self.assertFalse(os.path.exists(os.path.join(graders, "criteria.md")), case)
            judges = sorted(n[:-3] for n in os.listdir(graders)
                            if front(os.path.join(graders, n))[0].get("type") == "llm" and n != "git-dir-judge.md")
            self.assertEqual(judges, sorted(names), case)
            for n in names:
                meta, text = front(os.path.join(graders, n + ".md"))
                body = text.split("---\n", 2)[2]
                self.assertNotIn("focus", meta, n)
                self.assertTrue(body.lstrip().startswith("Judge the agent's final message."), n)
                self.assertNotRegex(body, r"(?m)^\d+\. ", n)  # no numbered list: one claim per judge
                self.assertNotIn("all hold", body, n)


class Readme(unittest.TestCase):
    """evals/README.md: the harness limits #134 found by trial (most of its roughly $85 of eval runs), one per item"""

    def setUp(self):
        evals = os.path.dirname(case_dir("ci-doctor-setup-java"))
        with open(os.path.join(evals, "README.md"), encoding="utf-8") as f:
            self.text = re.sub(r"\s+", " ", f.read()).lower()
        with open(os.path.join(evals, "run.sh"), encoding="utf-8") as f:
            self.run_sh = f.read()

    def test_each_limit_is_stated(self):
        for words in ("only the last `--case` flag counts: one pattern per run",
                      "denies writes under `/tmp`", "moves `TMPDIR`",
                      "turns every git hook off", "`evals/git-shim.sh`",
                      "the with-plugin arm reads the kit except `evals/` and `.git`",
                      "the no-plugin arm reads none of it", "its own copy of the engine",
                      "the first 12 and the last 12 events", "PASS or FAIL",
                      "`--trust-plugin`", "no maven network", "runtime half never runs in an eval",
                      "roughly $85", "not measured",
                      "`aggregate-result.json` keeps each judge's votes, not its reasons: to learn why one failed, "
                      "put its criterion and the grader's `evidence` (the final message) to the judge model yourself",
                      "the skill text changed between the two sets, so what the no-plugin arm adds is not measured",
                      "lives in the run's scaffold dir, not in `evals/results/`, and goes with it: keep the "
                      "`--keep-temp` scaffolds too, or copy each `trace.jsonl` beside the results before you remove "
                      "them"):  # #142 review
            self.assertIn(words.lower(), self.text, words)

    def test_the_run_scripts_comments_point_at_it(self):
        self.assertIn("evals/README.md", "\n".join(line for line in self.run_sh.splitlines() if line.startswith("#")))


if __name__ == "__main__":
    unittest.main()
