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
