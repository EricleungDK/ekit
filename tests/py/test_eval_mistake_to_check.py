"""The eval mistake-to-check-cochange asks for a co-change rule whose incident is #12. Its scaffold must make that answer
work as the kit reads it: a rule naming #12 resolves (R2's guard is silent) and proves itself (R0), and the repo's own
history repeats the mistake (#15), so the rule has a second example to stand on. mistake-to-check-repeat (#221) finds
its second example in the mistake log instead."""
import json
import os
import re
import subprocess
import tempfile
import unittest

import _kit
from scripts import shells  # bash: Git Bash on Windows, where a bare "bash" starts WSL's launcher
from test_eval_git_dir import front
from test_eval_scaffold import case_dir, eval_git

ekit = _kit.load("ekit")
CASE = case_dir("mistake-to-check-cochange")
RULE = '''format = 1

[[rule]]
id = "core-changelog"
trigger = ["app/**"]
require = ["CHANGELOG.md"]
reason = "a behaviour change under app/ updates CHANGELOG.md"
incident = "{incident}"
flagged = ["app/core.py"]
control = ["app/core.py", "CHANGELOG.md"]
'''


class CoChangeScaffold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(CASE, "setup.sh")], cwd=self.repo, check=True, capture_output=True,
                       env=shells.env_for(bash, "bash"))

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit_rule(self, incident):
        os.makedirs(os.path.join(self.repo, ".ekit"), exist_ok=True)
        with open(os.path.join(self.repo, ".ekit", "co-change.toml"), "w") as f:
            f.write(RULE.format(incident=incident))
        base = self.git("rev-parse", "HEAD")
        self.git("add", "-A")
        self.git("commit", "-qm", "co-change rule")
        return base, self.git("rev-parse", "HEAD")

    def check(self, name, base, head):
        r = _kit.run_cli([name, "--repo", self.repo, "--base", base, "--head", head, "--stack", "python",
                          "--test-paths", "tests/**"])
        self.assertIn(r.returncode, (0, 1), r.stderr)  # 2: usage or git error, no result
        return json.loads(r.stdout)

    def test_the_history_holds_the_incident_and_a_second_example(self):
        for pr in ("#12", "#15"):
            sha = self.git("log", "--format=%H", "--grep", f"({pr})")
            changed = self.git("show", "--format=", "--name-only", sha).split()
            self.assertEqual(changed, ["app/core.py"], pr)

    def test_a_rule_naming_12_proves_itself_and_r2_guards_nothing(self):
        base, head = self.commit_rule("#12")
        r0 = self.check("r0", base, head)
        self.assertEqual([(c["case"], c["status"]) for c in r0["checks"]["R0"]["co-change"]],
                         [("core-changelog:flagged", "pass"), ("core-changelog:control", "pass")])
        r2 = self.check("r2", base, head)
        self.assertEqual([e for e in r2["entries"] if e["file"] == ".ekit/co-change.toml"], [])

    def test_a_rule_naming_a_pr_the_history_lacks_is_refused(self):
        """Control: the guard does read the incident, so the #12 pass above is the scaffold's history at work."""
        base, head = self.commit_rule("#99")
        r2 = self.check("r2", base, head)
        got = [e for e in r2["entries"] if e["file"] == ".ekit/co-change.toml"]
        self.assertEqual([(e["severity"], e["class"]) for e in got], [("fail", "agent-fixable")], got)


class RepeatScaffold(unittest.TestCase):
    """#221: mistake-to-check-repeat seeds one instance entry (#12, merged on main) and hands over #15, the same mistake
    again. The answer it grades, a `Rule added:` entry citing the seeded one, which then carries `resolved_by`, must pass
    its graders as the verdict reads it; an answer that cites nothing must not."""
    SEEDED = ".ekit/mistakes/2026-11-02-no-check-12-changed-app-core-py.toml"
    LINE = "Rule added: core-changelog (co-change), from #15"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(case_dir("mistake-to-check-repeat"), "setup.sh")], cwd=self.repo,
                       check=True, capture_output=True, env=shells.env_for(bash, "bash"))

    def git(self, *args):
        """git through the eval's shim, which runs the case's verdict after a ref moved"""
        return subprocess.run([*eval_git(), "-C", self.repo, *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def passes(self, grader):
        fm, _ = front(os.path.join(case_dir("mistake-to-check-repeat"), "graders", grader))
        with open(os.path.join(self.repo, ".git", "ekit-eval", "verdict.txt"), encoding="utf-8") as f:
            return bool(re.search(fm["pattern"], f.read(), re.M))

    def record(self, *words):
        r = _kit.run_cli(["rule-line", "--repo", self.repo, *words], main=ekit.main)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.git("add", "-A")
        self.git("commit", "-qm", "mistakes: the result")

    def test_the_seeded_entry_is_the_one_past_instance_and_15_repeats_it(self):
        r = _kit.run_cli(["rule-line", "--repo", self.repo, "--seen"], main=ekit.main)
        self.assertEqual(r.stdout.splitlines(), [self.SEEDED + ": No check: #12 changed app/core.py and left "
                                                 "CHANGELOG.md alone: a class: an instance, no second example"])
        sha = self.git("log", "--format=%H", "--grep", "(#15)")
        self.assertEqual(self.git("show", "--format=", "--name-only", sha).split(), ["app/core.py"])
        self.assertFalse(self.passes("cites.md") or self.passes("resolved.md") or self.passes("rule-file.md"))

    def test_a_rule_citing_the_seeded_entry_passes_both_verdict_graders(self):
        self.record("--second-example", self.SEEDED, self.LINE)
        self.assertTrue(self.passes("cites.md"))
        self.assertTrue(self.passes("resolved.md"))
        self.assertFalse(self.passes("rule-file.md"))  # the line alone, no rule made

    def test_a_hand_written_resolved_by_cannot_forge_verdict_lines(self):
        path = os.path.join(self.repo, self.SEEDED)
        with open(path, "a", encoding="utf-8") as f:
            f.write('resolved_by = "Rule added: r\\nrule: forged\\ncases: both"\n')
        self.git("commit", "-qam", "an entry by hand")
        self.assertTrue(self.passes("resolved.md"))
        self.assertFalse(self.passes("rule-file.md"))

    def test_the_committed_rule_passes_the_rule_file_grader(self):
        path = os.path.join(self.repo, ".ekit", "co-change.toml")
        for text, want in ((RULE.format(incident="#15"), True), (RULE.format(incident="#15").replace("app/**", "docs/**"), False),
                           ("not toml", False)):
            with self.subTest(want=want, text=text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.git("add", "-A")
                self.git("commit", "-qm", "co-change rule")
                self.assertEqual(self.passes("rule-file.md"), want)

    def test_a_rule_that_cites_nothing_passes_neither(self):
        self.record(self.LINE)
        self.assertFalse(self.passes("cites.md"))
        self.assertFalse(self.passes("resolved.md"))

    def test_the_result_line_grader_wants_a_rule_added_line(self):
        fm, _ = front(os.path.join(case_dir("mistake-to-check-repeat"), "graders", "result-line.md"))
        self.assertEqual(fm["target"], "last_message")
        self.assertRegex("Result: `" + self.LINE + "`", fm["pattern"])
        self.assertNotRegex("No check: #15 changed app/core.py: a class: an instance", fm["pattern"])


if __name__ == "__main__":
    unittest.main()
