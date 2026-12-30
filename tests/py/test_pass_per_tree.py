"""#141: a pass is recorded against the tree it ran on, whoever ran it, and the Stop gate's questions reuse it.

Scenarios: a full PASS of `scenarios.py run` (or of ci-local's scenarios step, which runs it) is kept per tree; `check`
reads any recorded full pass for the files as they are as green, and names the run that backs it. A filtered run never
records one. Verify commands: a pass counts for the tree it ran on; a command declared as covered by another
(`task-verify.py covers`) is green when the covering command passed on the same tree.
All in-process: scenarios.main, task-verify's main and ci-local's main (its scenarios step runs the real runner)."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit
from scripts import scenarios

tv = _kit.load("task-verify")
ci = _kit.load("ci-local")
fg = _kit.load("finish-gate")
ekit = _kit.load("ekit")

PASSES, FAILS = "pass\n", "raise SystemExit(1)\n"  # run.py bodies


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                       capture_output=True, text=True)
    return r.stdout.strip()


def write(repo, name, text):
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.base, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, "app.txt", "v1\n")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("EKIT_STATE", "EK_STATE", "CLAUDE_CODE_SESSION_ID"):
            os.environ.pop(name, None)  # records go to the repo's git dir, as the hook's and the agent's agree
        os.environ.update(EKIT_SHELL="bash", EKIT_PY="python3")

    def scenario(self, sid, body):
        write(self.repo, f".ekit/scenarios/{sid}/SCENARIO.md", "- story: s\n")
        write(self.repo, f".ekit/scenarios/{sid}/run.py", body)

    def commit(self, repo=None):
        git(repo or self.repo, "add", "-A")
        git(repo or self.repo, "commit", "-q", "--allow-empty", "-m", "c")

    def cli(self, *argv, repo=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", repo or self.repo, *argv])
        return int(e.exception.code or 0), out.getvalue()


class ScenarioPassPerTree(Case):
    def setUp(self):
        super().setUp()
        self.scenario("login", PASSES)
        self.scenario("logout", PASSES)
        self.commit()

    def test_a_full_pass_stays_green_after_a_filtered_run_on_the_same_tree(self):
        self.assertEqual(self.cli("run")[0], 0)
        self.assertEqual(self.cli("run", "login")[0], 0)  # results.json now holds a partial run
        code, out = self.cli("check")
        self.assertEqual(code, 0)
        self.assertRegex(out.splitlines()[0], r"^fresh PASS: 2 scenarios, a full run by scenarios\.py run at "
                                              r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ in " + self.repo + r" \(tree [0-9a-f]{12}\)$")

    def test_a_filtered_run_never_counts_as_a_full_pass(self):
        self.assertEqual(self.cli("run", "login")[0], 0)
        self.assertEqual(self.cli("check"), (1, "partial run: only 'login' was run; run all scenarios\n"))

    def test_any_change_to_the_tree_makes_the_record_stale(self):
        self.cli("run")
        write(self.repo, "app.txt", "v1 \n")  # one byte
        self.assertEqual(self.cli("check"), (1, "stale: tree changed since run\n"))
        write(self.repo, "app.txt", "v1\n")  # the files the pass ran on again
        self.assertEqual(self.cli("check")[0], 0)

    def test_a_pass_on_an_earlier_tree_is_kept_when_another_tree_is_run(self):
        self.cli("run")
        write(self.repo, "app.txt", "v2\n")
        self.scenario("logout", FAILS)
        self.assertEqual(self.cli("run")[0], 1)
        self.assertEqual(self.cli("check"), (1, "last run FAIL\n"))
        write(self.repo, "app.txt", "v1\n")
        self.scenario("logout", PASSES)
        self.assertEqual(self.cli("check")[0], 0)

    def test_a_pass_from_another_worktree_on_the_same_files_counts(self):
        wt = os.path.join(self.base, "wt")
        git(self.repo, "worktree", "add", "-q", "--detach", wt, "HEAD")
        self.assertEqual(self.cli("run", repo=wt)[0], 0)
        code, out = self.cli("check")
        self.assertEqual(code, 0)
        self.assertIn(f"in {wt} (tree", out)
        write(self.repo, "app.txt", "main moved on\n")
        self.assertEqual(self.cli("check")[0], 1)

    def test_who_ran_it_is_named_by_by(self):
        self.cli("run", "--by", "ci-local scenarios step")
        self.assertIn("a full run by ci-local scenarios step at", self.cli("check")[1])

    def test_a_run_that_modified_the_repo_records_no_pass(self):
        self.scenario("writer", "import os\nopen(os.path.join(os.environ['EKIT_REPO'], 'left.txt'), 'w').close()\n")
        self.commit()
        self.assertEqual(self.cli("run")[0], 1)
        os.remove(os.path.join(self.repo, "left.txt"))
        self.assertEqual(self.cli("check"), (1, "last run FAIL\n"))

    def test_check_keeps_the_features_line_of_the_backing_run(self):
        write(self.repo, ".ekit/scenarios/login/SCENARIO.md", "- story: s\n- feature: log in\n")
        self.commit()
        self.cli("run")
        self.cli("run", "logout")
        self.assertEqual(self.cli("check")[1].splitlines()[1:], ["1 of 1 features working"])


class CiLocalScenariosStep(Case):
    """ci-local's scenarios step records its pass for the tree: the Stop gate needs no second run (#141)."""

    def test_after_the_scenarios_step_passes_check_is_green_naming_it_with_no_second_run(self):
        self.scenario("login", PASSES)
        self.commit()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            # the runner on this test's own Python (R3's mutants import mutmut), the step's venv and env as they are
            rc = ci.main(["--repo", self.repo, "--base", "HEAD", "--step", "scenarios"],
                         run=lambda argv, cwd=None, env=None: ci.run_cmd(
                             [sys.executable] + argv[1:] if argv[1:3] == ["-I", ci.RUNNER] else argv, cwd, env))
        self.assertEqual(rc, 0, out.getvalue())
        with mock.patch.object(scenarios, "run_one", side_effect=AssertionError("check ran a scenario")):
            code, said = self.cli("check")
        self.assertEqual(code, 0)
        self.assertIn("a full run by ci-local scenarios step at", said)

    def test_the_step_names_itself_to_the_runner(self):
        calls = []

        def fake(argv, cwd=None, env=None):
            calls.append(argv)
            if argv[0] == "git":
                return 0, "a" * 40 + "\n" if "rev-parse" in argv else "", ""
            return 0, "PASS: 1/1 scenarios\n", ""
        with contextlib.redirect_stdout(io.StringIO()):
            ci.main(["--repo", self.repo, "--base", "HEAD", "--step", "scenarios"], run=fake)
        self.assertEqual(calls[-1][-5:], ["run", "--by", "ci-local scenarios step", "--jobs", str(os.cpu_count() or 1)])


class VerifyPerTree(Case):
    def setUp(self):
        super().setUp()
        self.commit()

    def call(self, *argv):
        err = io.StringIO()
        with mock.patch("sys.argv", ["task-verify.py", "--repo", self.repo, *argv]), contextlib.redirect_stderr(err):
            rc = tv.main()
        return rc or 0, err.getvalue()

    def declare(self, cmd):
        return self.call("declare", "--", cmd)

    def check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = self.call("check")[0]
        return rc, out.getvalue()

    def test_a_pass_stays_good_for_its_tree_after_runs_on_other_trees(self):
        self.declare("grep -q v1 app.txt")
        self.assertEqual(self.call("run", "--", "grep -q v1 app.txt")[0], 0)
        write(self.repo, "app.txt", "v2\n")
        self.assertEqual(self.call("run", "--", "grep -q v1 app.txt")[0], 1)
        write(self.repo, "app.txt", "v1\n")
        self.assertEqual(self.check(), (0, "`grep -q v1 app.txt`: passed on these files\n"))

    def test_a_later_failing_run_on_the_same_tree_replaces_its_pass(self):
        flag = os.path.join(self.repo, ".git", "flag")  # outside the tree
        self.declare("test ! -f .git/flag")
        self.call("run", "--", "test ! -f .git/flag")
        open(flag, "w").close()
        self.call("run", "--", "test ! -f .git/flag")
        self.assertEqual(self.check(), (1, "`test ! -f .git/flag`: the run exited 1\n"))

    def test_a_command_covered_by_another_is_green_when_the_covering_one_passed_on_these_files(self):
        self.declare("test -f app.txt")
        self.declare("true")
        self.assertEqual(self.call("covers", "test -f app.txt", "--", "true"),
                         (0, "task-verify: `true` covers `test -f app.txt`: a pass of `true` on the same files "
                             "counts for both\n"))
        self.call("run", "--", "true")
        self.assertEqual(self.check(), (0, "`test -f app.txt`: covered by `true`, which passed on these files\n"
                                           "`true`: passed on these files\n"))

    def test_with_no_declaration_both_run(self):
        self.declare("test -f app.txt")
        self.declare("true")
        self.call("run", "--", "true")
        self.assertEqual(self.check(), (1, "`test -f app.txt`: no run recorded\n"))

    def test_a_covering_pass_on_other_files_does_not_count(self):
        self.declare("test -f app.txt")
        self.call("covers", "test -f app.txt", "--", "true")
        self.call("run", "--", "true")
        write(self.repo, "app.txt", "v2\n")
        self.assertEqual(self.check(), (1, "`test -f app.txt`: no run recorded\n"))

    def test_a_cover_is_the_branchs_own(self):
        self.declare("test -f app.txt")
        subprocess.run(["git", "-C", self.repo, "checkout", "-q", "-b", "other"], check=True)
        self.call("covers", "test -f app.txt", "--", "true")
        subprocess.run(["git", "-C", self.repo, "checkout", "-q", "-"], check=True)
        self.call("run", "--", "true")
        self.assertEqual(self.check(), (1, "`test -f app.txt`: no run recorded\n"))

    def test_covers_needs_both_commands(self):
        for argv in (("covers", "--", "true"), ("covers", "x", "--"), ("covers", "x", "true")):
            with self.subTest(argv=argv):
                self.assertEqual(self.call(*argv)[0], 2)


class InnerWorktree(Case):
    """#327: the main checkout's passes, of its scenarios and of its verify command, while a helper works in a worktree
    inside it: they count until a file of the main checkout changes, for every command that asks."""

    def setUp(self):
        super().setUp()
        state = mock.patch.object(fg, "STATE", os.path.join(self.base, "state"))
        state.start()
        self.addCleanup(state.stop)
        self.scenario("login", PASSES)
        self.commit()
        self.assertEqual(self.cli("run")[0], 0)
        self.verify("declare", "--", "true")
        self.assertEqual(self.verify("run", "--", "true"), 0)

    def verify(self, *argv):
        with mock.patch("sys.argv", ["task-verify.py", "--repo", self.repo, *argv]):
            return self.quiet(tv.main)[0]

    def quiet(self, call, *args):
        """(exit code, stdout) of one in-process call"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = call(*args)
        return rc or 0, out.getvalue()

    def stop(self, session):
        """(1 when the Stop gate blocks a done report of an armed session, else 0)"""
        def hook(*flags, **payload):
            stdin = io.StringIO(json.dumps({"session_id": session, "cwd": self.repo, **payload}))
            with mock.patch("sys.stdin", stdin), mock.patch("sys.argv", ["finish-gate.py", *flags]):
                return self.quiet(fg.main)[1]
        hook("--arm", prompt="/ekit:orchestrate-agent do x")
        return int('"block"' in hook(hook_event_name="Stop", last_assistant_message="## Finish: done\n"))

    def answers(self, when):
        return {"scenarios check": self.cli("check")[0], "task-verify check": self.verify("check"),
                "task-verify finish": self.verify("finish"),
                "ekit report": self.quiet(ekit.main, ["report", "--repo", self.repo])[0], "Stop gate": self.stop(when)}

    def test_the_passes_count_until_a_file_of_the_main_checkout_changes(self):
        good, outdated = dict.fromkeys(self.answers("before"), 0), dict.fromkeys(self.answers("before"), 1)
        wt = os.path.join(self.repo, ".claude", "worktrees", "w")
        git(self.repo, "worktree", "add", "-q", "-b", "helper", wt)
        self.assertEqual(self.answers("added"), good)
        write(wt, "app.txt", "the helper's\n")
        self.commit(wt)
        self.assertEqual(self.answers("committed"), good)
        write(self.repo, "app.txt", "v2\n")
        self.assertEqual(self.answers("changed"), outdated)
        write(self.repo, "app.txt", "v1\n")
        git(self.repo, "worktree", "remove", "--force", wt)
        self.assertEqual(self.answers("removed"), good)


class FinishSkillNamesTheBackingRun(unittest.TestCase):
    """The finish report names the run behind each green, in the words the two checks print."""

    def read(self, name):
        with open(os.path.join(_kit.ROOT, "skills", "finish", name), encoding="utf-8") as f:
            return f.read()

    def test_the_done_template_has_a_backed_by_line_before_the_debt_block(self):
        text = self.read("SKILL.md")
        done = text[text.index("## Finish: done\n|"):text.index("```", text.index("## Finish: done\n|"))]
        self.assertIn("\nBacked by: ", done)
        self.assertLess(done.index("Backed by: "), done.index("Verification debt: "))

    def test_it_quotes_what_each_check_prints(self):
        text = self.read("SKILL.md")
        rec = {"tree": "f" * 40, "by": "<who>", "at": "<time>", "repo": "<checkout>", "scenarios": "N"}
        self.assertIn(f"`{scenarios.backing(rec).replace('f' * 12, '<hash>')}`", text)
        for said in ("passed on these files", "covered by <command>, which passed on these files"):
            self.assertIn(f"`{said}`", text)
        self.assertIn("`fresh PASS: ...`", self.read("scenarios.md"))

    def test_it_says_whose_run_counts_and_quotes_the_line_of_a_pass_in_a_linked_worktree(self):
        """#298: the main checkout may rest on a unit's pass, a linked worktree on its own runs alone"""
        text = re.sub(r"\s+", " ", self.read("SKILL.md"))
        for said in ("In the repo's main checkout, a verify command may also rest on a pass in a linked worktree, "
                     "such as a unit's, while that worktree is unchanged. A failed run on the main checkout's own files "
                     "comes first",
                     "In a linked worktree, run each command in that worktree: a pass on other files does not count.",
                     "One that rests on a linked worktree reads `passed in the worktree <path>, unchanged since`"):
            with self.subTest(said=said):
                self.assertIn(said, text)

    def test_a_scenario_row_lists_every_artifact_path_in_full(self):
        text = re.sub(r"\s+", " ", self.read("SKILL.md"))
        self.assertIn("List every `artifacts` path from results.json in that row, written out in full. "
                      "A screenshot is one of them.", text)

    def test_re_verifying_takes_a_fresh_pass_as_the_scenarios_result_not_a_cue_to_rerun(self):
        text = self.read("SKILL.md")
        step = re.sub(r"\s+", " ", text[text.index("## 1. Re-verify"):text.index("## 2. Close the loop")])
        self.assertIn("When `RUN check` exits 0 with a `fresh PASS` line, a full run has already passed on these files. "
                      "Do not rerun the scenarios then.", step)


if __name__ == "__main__":
    unittest.main()
