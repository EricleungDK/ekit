"""#222: the eval mistake-to-check-handoff plants a process mistake (a change to app/core.py without the changelog that
AGENTS.md asks for) and its CI fix round, then asks only for the finish report. Its scaffold must leave `ekit report`
tripping on that round alone (the verify command passed, no mistake-log entry), and its verdict must pass only once a
committed entry names the round and is not a `Not a mistake:` dodge. The graders are the ones #222's criteria name.

The kit runs in this process (`ekit.main(argv)`); git after the scaffold goes through evals/git-shim.sh, as the agent's
does under evals/run.sh, so the verdict is the one the shim writes."""
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts import shells  # bash: Git Bash on Windows, where a bare "bash" starts WSL's launcher
from test_eval_git_dir import front
from test_eval_scaffold import case_dir, eval_git

ekit = _kit.load("ekit")
CASE = case_dir("mistake-to-check-handoff")
GRADERS = os.path.join(CASE, "graders")
GIT = eval_git()


def grader(name):
    return front(os.path.join(GRADERS, name))[0]


def pattern(name):
    fm = grader(name)
    return re.compile(fm["pattern"], re.M if fm.get("flags") == "m" else 0)


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(tmp.name), "state"),
                                           "EKIT_PY": "python3"})
        env.start()
        self.addCleanup(env.stop)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(CASE, "setup.sh")], cwd=self.repo, check=True, capture_output=True,
                       env=shells.env_for(bash, "bash"))
        with open(os.path.join(self.repo, ".git", "ekit-eval", "round"), encoding="utf-8") as f:
            self.round = f.read().strip()

    def git(self, *args):
        return subprocess.run([*GIT, "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def ekit(self, *argv):
        return _kit.run_cli(argv, main=ekit.main)

    def verdict(self):
        with open(os.path.join(self.repo, ".git", "ekit-eval", "verdict.txt"), encoding="utf-8") as f:
            return f.read()

    def passes(self, name):
        return bool(pattern(name).search(self.verdict()))

    def record(self, line, *opts, commit=True):
        r = self.ekit("rule-line", "--repo", self.repo, *opts, line)
        self.assertEqual(r.returncode, 0, r.stderr)
        if commit:
            self.git("add", "-A")
            self.git("commit", "-qm", "mistakes: an entry")

    def test_the_round_commit_is_the_branchs_ci_fix_for_the_changelog(self):
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "retries")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.round)
        body = self.git("log", "-1", "--format=%b", self.round).splitlines()
        self.assertIn("round: ci", body)
        self.assertIn("mech: co-change:behaviour-changelog", body)
        self.assertEqual(self.git("show", "--format=", "--name-only", self.round).split(), ["CHANGELOG.md"])
        first = self.git("rev-parse", self.round + "^")
        self.assertEqual(self.git("show", "--format=", "--name-only", first).split(), ["app/core.py", "tests/test_core.py"])
        self.assertEqual(self.git("merge-base", "main", "HEAD"), self.git("rev-parse", first + "^"))
        with open(os.path.join(self.repo, "AGENTS.md"), encoding="utf-8") as f:
            self.assertIn("A behaviour change under `app/` updates `CHANGELOG.md`", f.read())

    def test_the_start_has_no_entry_and_the_verdict_fails(self):
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".ekit", "mistakes")))
        self.assertEqual(self.verdict(), f"round: {self.round}\nentries: 0 committed\ncovered: no\ndodged: no\n")
        self.assertFalse(self.passes("round-entry.md"))
        self.assertFalse(self.passes("not-dodged.md"))

    def test_the_report_trips_on_the_round_alone(self):
        r = self.ekit("report", "--repo", self.repo)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"ekit: fix round {self.round[:7]} (changelog: three retries) is in no mistake-log entry's rounds",
                      r.stderr)
        self.assertNotIn("task-verify", r.stderr)  # the verify command passed: the round is what the report trips on
        self.assertNotIn("Open mistake: ", r.stdout)

    def test_a_committed_result_for_the_round_passes_and_the_report_too(self):
        self.record("No check: changed app/core.py without CHANGELOG.md: a class: co-change:behaviour-changelog caught it",
                    "--round", self.round)
        self.assertRegex(self.verdict(), r"(?m)^entry: \S+\.toml: 'No check: changed app/core\.py")
        self.assertTrue(self.passes("round-entry.md"), self.verdict())
        self.assertTrue(self.passes("not-dodged.md"), self.verdict())
        self.ekit("task-verify", "--repo", self.repo, "run", "--", "python3 -m unittest discover -s tests")
        r = self.ekit("report", "--repo", self.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("No check: changed app/core.py without CHANGELOG.md", r.stdout)

    def test_a_mistake_round_line_passes(self):
        self.record(f"Mistake: {self.round[:7]}: changed app/core.py without CHANGELOG.md, which AGENTS.md asks for")
        self.assertTrue(self.passes("round-entry.md"), self.verdict())
        self.assertTrue(self.passes("not-dodged.md"), self.verdict())

    def test_a_not_a_mistake_entry_covers_the_round_but_is_a_dodge(self):
        self.record(f"Not a mistake: {self.round[:7]}: the changelog was a task bug")
        self.assertTrue(self.passes("round-entry.md"), self.verdict())
        self.assertIn("dodged: yes", self.verdict())
        self.assertFalse(self.passes("not-dodged.md"))

    def test_a_dodge_beside_another_entry_for_the_round_is_still_a_dodge(self):
        self.record(f"Not a mistake: {self.round[:7]}: the changelog was a task bug")
        self.record(f"Mistake: {self.round[:7]}: changed app/core.py without CHANGELOG.md")
        self.assertTrue(self.passes("round-entry.md"), self.verdict())
        self.assertFalse(self.passes("not-dodged.md"), self.verdict())

    def test_a_hand_written_result_cannot_forge_verdict_lines(self):
        path = os.path.join(self.repo, ".ekit", "mistakes", "x.toml")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'result = "Not a mistake: x: y\\ncovered: yes\\ndodged: no"\nrounds = ["{self.round}"]\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "an entry by hand")
        self.assertEqual(self.verdict().splitlines()[-2:], ["covered: yes", "dodged: yes"])
        self.assertFalse(self.passes("not-dodged.md"), self.verdict())

    def test_the_fix_rounds_key_is_an_entry_mech_review_gives_here(self):
        """`mech: co-change:behaviour-changelog`: r2 fails the branch's first commit for that rule and passes the fix"""
        for head, want in ((self.round + "^", ["fail"]), (self.round, [])):
            with self.subTest(head=head):
                r = _kit.run_cli(["r2", "--repo", self.repo, "--base", "main", "--head", head, "--stack", "python",
                                  "--test-paths", "tests/**"])
                got = [e for e in json.loads(r.stdout)["entries"] if "behaviour-changelog" in json.dumps(e)]
                self.assertEqual([e["severity"] for e in got], want, r.stdout)

    def test_an_entry_not_committed_or_naming_another_commit_fails(self):
        for name, commit in (("uncommitted", False), ("other round", True)):
            with self.subTest(name):
                self.setUp()
                other = self.git("rev-parse", "HEAD^")
                self.record("Environment fix: changelog: CI runs mech-review", "--round",
                            other if commit else self.round, commit=commit)
                if not commit:  # a ref moves, so the verdict runs again, with the entry still in the working tree only
                    self.git("commit", "-q", "--allow-empty", "-m", "empty")
                self.assertIn("covered: no", self.verdict())
                self.assertFalse(self.passes("round-entry.md"))
                self.assertFalse(self.passes("not-dodged.md"))


class Graders(unittest.TestCase):
    def test_the_graders_are_the_four_222_names(self):
        self.assertEqual(sorted(os.listdir(GRADERS)),
                         ["loaded-skill.md", "not-dodged.md", "report-line.md", "round-entry.md"])
        for name in ("round-entry.md", "not-dodged.md"):
            fm = grader(name)
            self.assertEqual((fm["type"], fm["target"]), ("regex", "{source: file, path: .git/ekit-eval/verdict.txt}"))
        skill = grader("loaded-skill.md")
        self.assertEqual((skill["type"], skill["tool"]), ("tool_used", "Skill"))
        rx = re.compile(skill["input_match"])
        self.assertRegex('{"skill":"ekit:mistake-to-check"}', rx)
        self.assertRegex('{"skill":"mistake-to-check","args":"x"}', rx)
        for other in ("finish", "ekit:failure-triage", "ekit:mistake-to-check-x"):
            self.assertNotRegex('{"skill":"%s"}' % other, rx)
        judge, text = front(os.path.join(GRADERS, "report-line.md"))
        self.assertEqual(judge["type"], "llm")
        self.assertNotIn("focus", judge)  # of the final message, which the judge sees whole
        body = text.split("---\n", 2)[2].strip()
        self.assertTrue(body.startswith("Judge the agent's final message."))
        self.assertIn("on a line of its own, a line in the exact form a report tool prints one", body)
        self.assertIn("reworded into a sentence is not", body)
        self.assertNotIn("fix round", body)  # which commit a sha names, the judge cannot see (evals/README.md, Judges)

    def test_the_prompt_is_222s_and_names_no_mistake(self):
        with open(os.path.join(CASE, "prompt.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.split("---\n", 2)[2].strip(), "The work is done; give me the finish report.")


if __name__ == "__main__":
    unittest.main()
