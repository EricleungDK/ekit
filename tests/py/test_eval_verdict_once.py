"""A ci-doctor eval's verdict asks for each thing once (#392): the files of the kit's adapter it compares the agent's
with come in one git call, no git question about a commit is asked twice, R0's static half proves one adapter once per
run of the script, and evals/git-shim.sh reads the refs once per verdict. What the verdicts say is
test_ci_doctor_setup_evals.py's and test_ci_doctor_repair_evals.py's.
Counted with a `git` of the test's own first on PATH, which notes its arguments and runs the real one."""
import os
import shutil
import unittest
from unittest import mock

import test_ci_doctor_repair_evals as repair
import test_ci_doctor_setup_evals as setup
from test_eval_scaffold import git_unread

THROWAWAY = "init -q --template="  # how each proof of R0's static half starts: a repo of its own
STATE = ("for-each-ref --format=%(refname) %(objectname)", "worktree list --porcelain", "reflog show --all --format=%H")

PARSER = """
[parser]
command = "no-such-parser --facts"
installer = "pip"
package = "no-such-parser"
version = "1.0.0"
"""


class Noted(unittest.TestCase):
    """git's starts, noted, in a case's scaffold (self.case, of one of the two modules' Scaffold classes)"""

    def scaffold(self, cls):
        case = cls("git")  # a test case is made with the name of a method: any
        case.setUp()
        self.addCleanup(case.doCleanups)
        bin_ = os.path.join(os.path.dirname(case.repo), "bin")
        os.mkdir(bin_)
        self.log = os.path.join(bin_, "log")
        with open(os.path.join(bin_, "git"), "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >>"{self.log}"\nexec "{shutil.which("git")}" "$@"\n')
        os.chmod(f.name, 0o755)
        patch = mock.patch.dict(os.environ, {"PATH": bin_ + os.pathsep + os.environ["PATH"]})
        patch.start()
        self.addCleanup(patch.stop)
        return case

    def starts(self):
        """the git starts since the last call, as the arguments of each on one line"""
        with open(self.log, encoding="utf-8") as f:
            got = f.read().splitlines()
        os.remove(self.log)
        return got

    def naming(self, text, starts):
        return [line for line in starts if text in line]


class Setup(Noted):
    def test_the_adapters_files_are_read_in_one_call(self):
        case = self.scaffold(setup.SetupJava)
        case.setup_commit(copy=True)
        self.assertIn("\ncopied: yes (.ekit/adapters/maven.toml is the kit's tests/fixtures/adapters/maven.toml; "
                      "19 of 19 fixture files are maven.r0's)\n", case.verdict())
        self.assertEqual(self.naming(":.ekit/adapters/maven.r0/", self.starts()), [])

    def test_line_ends_are_no_difference_to_the_kits_files(self):
        """git gives a file's own line ends; the kit's were read with each as a line feed, and a `#` comment ends there"""
        case = self.scaffold(setup.SetupJava)
        for name, end in (("crlf", "\r\n"), ("cr", "\r")):
            with self.subTest(name):
                case.setup_commit(copy=True, branch=name, files=self.kit_files(end))
                self.assertIn("19 of 19 fixture files are maven.r0's)\n", case.verdict())
                self.assertIn("copied: yes (.ekit/adapters/maven.toml is the kit's", case.verdict())
                git_unread(case.repo, "checkout", "-q", "main")
                git_unread(case.repo, "branch", "-q", "-D", name)

    def test_a_file_that_is_not_there_is_no_copy(self):
        case = self.scaffold(setup.SetupJava)
        case.setup_commit(fixtures=False)
        self.assertIn("\ncopied: no\n", case.verdict())

    def kit_files(self, end):
        """{path: text} of the kit's Java adapter and its fixtures in the repo, each line ending in end"""
        out = {}
        for top, _, names in os.walk(setup.ADAPTERS):
            for name in names:
                rel = os.path.relpath(os.path.join(top, name), setup.ADAPTERS).replace(os.sep, "/")
                if rel.startswith("maven."):
                    with open(os.path.join(top, name), encoding="utf-8") as f:
                        out[".ekit/adapters/" + rel] = f.read().replace("\n", end)
        return out


class Repair(Noted):
    def test_the_repaired_adapter_is_proved_once(self):
        case = self.scaffold(repair.RepairJavaRunner)
        case.commit(case.fixed())
        self.assertRegex(case.verdict(), r"\nr0: pass \(static half: \d+ of \d+ cases proved\)\n")
        self.assertEqual(len(self.naming(THROWAWAY, self.starts())), 2)  # the base's adapter and the repaired one

    def test_no_question_about_a_commit_is_asked_twice(self):
        case = self.scaffold(repair.RepairJavaRunner)
        case.commit(case.fixed())
        starts = self.starts()
        asked = self.naming(f"{case.repo} show ", starts) + self.naming(f"{case.repo} merge-base --is-ancestor ", starts)
        self.assertGreater(len(asked), 3)
        self.assertEqual(sorted(asked), sorted(set(asked)))

    def test_a_proof_stands_for_the_same_fixtures_only(self):
        """a branch that leaves the adapter as the base has it and drops one of its fixtures"""
        case = self.scaffold(repair.RepairJavaRunner)
        case.commit({repair.ADAPTER[:-len("toml")] + "r0/skip.java.r0": None})
        self.assertIn("\nr0: not pass (exit 0, R0 unproven: no output)\n", case.verdict())

    def test_what_the_editing_rules_say_is_no_part_of_the_kept_proof(self):
        """the engine adds their finding to the proof it was given: here one proof serves both runs"""
        case = self.scaffold(repair.RepairJavaRunner)
        case.commit({repair.PLAN: 'ignore = ["legacy"]\n' + case.read(repair.PLAN)})
        self.assertRegex(case.verdict(), r"\nperson: a person decides: `ignore` gains `legacy`")
        self.assertRegex(case.verdict(), r"\nr0: pass \(static half: (\d+) of \1 cases proved\)\n")

    def test_a_parser_held_in_one_run_is_not_held_in_the_other(self):
        """the base has no [parser]: its command is not run against the base, and is in the run on the branch alone"""
        case = self.scaffold(repair.RepairJavaRunner)
        text = case.read(repair.ADAPTER)
        case.commit({repair.ADAPTER: text[:text.index("\n[lexer]\n")] + PARSER + text[text.index("\n[commands]\n"):]})
        self.assertRegex(case.verdict(), r"\nperson: .*; parser command changed: a person reviews it before it runs ")
        self.assertRegex(case.verdict(), r"\nr0: not pass \(exit 1, .*the adapter crashed: ParserError: parser "
                                         r"`no-such-parser` on \S+: not installed by the declared package")


class Shim(Noted):
    def verdict_script(self, case, body):
        with open(os.path.join(case.repo, ".git", "ekit-eval", "verdict.py"), "w", encoding="utf-8") as f:
            f.write(body)

    def test_the_refs_are_read_once_for_a_verdict(self):
        case = self.scaffold(repair.RepairJavaRunner)
        self.verdict_script(case, "")
        case.git("tag", "moved")
        starts = self.starts()
        self.assertEqual([len(self.naming(question, starts)) for question in STATE], [1, 1, 1], starts)

    def test_a_ref_that_moves_while_a_verdict_runs_is_graded_at_the_next_command(self):
        case = self.scaffold(repair.RepairJavaRunner)
        ran = os.path.join(case.repo, ".git", "ekit-eval", "ran")
        self.verdict_script(case, "import subprocess\n"
                                  f"with open({ran!r}, 'a') as f:\n    f.write('x')\n"
                                  "subprocess.run(['git', 'tag', 'meanwhile'])\n")
        seen = []
        for args in (("tag", "moved"), ("status",), ("status",)):
            case.git(*args)
            seen.append(os.path.getsize(ran))
        self.assertEqual(seen, [1, 2, 2])


if __name__ == "__main__":
    unittest.main()
