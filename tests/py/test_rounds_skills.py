"""#186: no skill restates the fix-round counting rule; the skills that count rounds name `ekit rounds`, which counts.

The rule's figures (3 rounds per source, a 2nd failure, a 3rd failure or round, a 4th round) and failure-triage's
`git log --grep ... | wc -l` count lived in five skills, each worded its own way. Other budgets stay: ci-doctor's repair
has its own (`Budget: 5 rounds`), and no pattern here reaches it."""
import os
import re
import unittest

import _kit

SKILLS = os.path.join(_kit.ROOT, "skills")

# each a way the counting rule was written in a skill before #186
RESTATED = (
    r"\b3 rounds\b",
    r"\b3rd (fix )?round",
    r"\b(2nd|3rd) (time|failure)",
    r"\b4th round",
    r"\bmax 3\b",
    r"\b3-strike",
    r"\brounds left\b",
    r"\bcount ≥ ?2",
    r"\bunresolved after 2 fix rounds",
    r"git log[^\n`]*\| *wc -l",
)

# the files that count rounds today, each naming the script that counts
NAMES_SCRIPT = (
    ("orchestrate-agent", "fix-loop.md"),
    ("orchestrate-agent", "review-relay.md"),
    ("orchestrate-agent", "worker-contract.md"),
    ("orchestrate-agent", "brief-template.md"),
    ("failure-triage", "mech.md"),
    ("finish", "SKILL.md"),
    ("taste-it", "SKILL.md"),
)


def skill_files():
    for root, _, names in os.walk(SKILLS):
        for name in sorted(names):
            if name.endswith(".md"):
                yield os.path.join(root, name)


def flat(path):
    with open(path, encoding="utf-8") as f:
        return " ".join(f.read().split())


class NoSkillRestatesTheRule(unittest.TestCase):
    def test_no_skill_file_states_the_counting_rule(self):
        for path in skill_files():
            text = flat(path)
            for pattern in RESTATED:
                with self.subTest(file=os.path.relpath(path, SKILLS), pattern=pattern):
                    self.assertIsNone(re.search(pattern, text, re.I))

    def test_each_file_that_counts_rounds_names_the_script(self):
        for skill, name in NAMES_SCRIPT:
            with self.subTest(skill=skill, file=name):
                self.assertIn("`ekit rounds", flat(os.path.join(SKILLS, skill, name)))

    def test_the_round_record_is_said_where_the_fixer_commits(self):
        """the commit body lines `ekit rounds` reads: the worker contract's commit task, failure-triage's fix step"""
        contract = flat(os.path.join(SKILLS, "orchestrate-agent", "worker-contract.md"))
        for line in ("`round: <source>`", "`mech: <id>`", "`finding: <key>`"):
            with self.subTest(line=line):
                self.assertIn(line, contract)
        triage = flat(os.path.join(SKILLS, "failure-triage", "mech.md"))
        self.assertIn("Commit each fix with the body line `mech: <id>`, and `round: <source>`", triage)

    def test_the_round_that_builds_a_picked_design_asks_no_second_time(self):
        """after `redesign` no fix commit has landed, so a second call would print `redesign` again: a loop"""
        for skill, name in (("orchestrate-agent", "fix-loop.md"), ("orchestrate-agent", "worker-contract.md"),
                            ("failure-triage", "mech.md")):
            with self.subTest(skill=skill, file=name):
                self.assertIn("picked design runs no new call" if skill != "failure-triage" else
                              "the fix that builds the picked one runs no new call",
                              flat(os.path.join(SKILLS, skill, name)))

    def test_the_orchestrator_names_the_head_it_judges(self):
        """its checkout need not have the unit's branch checked out"""
        for name, head in (("fix-loop.md", "--head <the unit's head>"), ("review-relay.md", "`--head <head>`")):
            with self.subTest(file=name):
                self.assertIn(head, flat(os.path.join(SKILLS, "orchestrate-agent", name)))

    def test_failure_triage_runs_the_call_while_it_triages_not_in_its_plan(self):
        """#186's eval comparison: triage-mech-3x asked for a plan only; both head runs wrote `ekit rounds` into the
        plan as step 1, never ran it, and planned a 3rd fix the base's runs had stopped"""
        text = flat(os.path.join(SKILLS, "failure-triage", "mech.md"))
        gate = text.split("## Gate", 1)[1].split("## Class map", 1)[0]
        self.assertIn("4. `severity: fail` → run its `ekit rounds` call now ([Rounds](#rounds)), then classify below.",
                      gate)
        rounds = text.split("## Rounds", 1)[1]
        self.assertIn("Run it during the triage, before the answer opens, a plan-only ask included: it only reads git.",
                      rounds)
        self.assertIn("`stop` → no fix: the entry's label is `Needs-you`", rounds)

    def test_other_budgets_are_not_the_rule(self):
        """ci-doctor's repair budget reads as before: the patterns above leave it alone"""
        repair = flat(os.path.join(SKILLS, "ci-doctor", "repair.md"))
        self.assertIn("Budget: 5 rounds", repair)


if __name__ == "__main__":
    unittest.main()
