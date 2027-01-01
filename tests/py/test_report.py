"""The engine's report module, and what `ekit report` says of the work done after a branch's first review (#326)."""
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import report

ekit = _kit.load("ekit")
mh = _kit.load("mech-head")
LOG = ".ekit/mistakes"

class TestVersion(unittest.TestCase):
    def test_the_version_is_the_plugin_manifests(self):
        # a file in a temp dir, not a NamedTemporaryFile: Windows will not open that one a second time
        with tempfile.TemporaryDirectory() as tmp, open(os.path.join(tmp, "plugin.json"), "w") as f:
            json.dump({"name": "ekit", "version": "9.8.7"}, f)
            f.flush()
            with mock.patch.object(report, "PLUGIN", f.name):
                self.assertEqual(report.ekit_version(), "9.8.7")

    def test_the_manifest_path_is_the_plugins_beside_scripts(self):
        self.assertEqual(report.PLUGIN, os.path.join(_kit.ROOT, ".claude-plugin", "plugin.json"))

    def test_no_manifest_beside_the_scripts_is_unknown_not_a_crash(self):
        with mock.patch.object(report, "PLUGIN", os.path.join(tempfile.gettempdir(), "ekit-no-such", "plugin.json")):
            self.assertEqual(report.ekit_version(), "unknown")

    def test_a_manifest_that_is_not_json_or_has_no_version_is_unknown(self):
        for text in ("{", "{}"):
            with tempfile.TemporaryDirectory() as tmp, open(os.path.join(tmp, "plugin.json"), "w") as f:
                f.write(text)
                f.flush()
                with mock.patch.object(report, "PLUGIN", f.name):
                    self.assertEqual(report.ekit_version(), "unknown", text)


class TestSummary(unittest.TestCase):
    def checks(self, **status):
        return {c: {"status": status.get(c, "skipped"), "note": ""} for c in report.CHECKS}

    def test_the_checks_that_ran_are_listed_with_single_spaces(self):
        self.assertEqual(report.summarize("abc", self.checks(R1="pass", R2="pass", R4="pass"), [{"severity": "confirm"}]),
                         "pass abc (0 fail, 1 confirm; ran: R1 R2 R4; skipped: R3)")

    def test_no_check_ran_reads_none(self):
        self.assertEqual(report.summarize("abc", self.checks(R3="n/a"), [{"severity": "fail"}]),
                         "fail abc (1 fail, 0 confirm; ran: none; skipped: R1 R2 R4; n/a: R3)")


    def test_the_drift_check_is_named_only_when_the_envelope_holds_it(self):
        checks = self.checks(R2="pass")
        self.assertEqual(report.summarize("abc", checks, []), "pass abc (0 fail, 0 confirm; ran: R2; skipped: R1 R3 R4)")
        with_d = dict(checks, D={"status": "pass", "note": ""})
        self.assertEqual(report.summarize("abc", with_d, []), "pass abc (0 fail, 0 confirm; ran: R2 D; skipped: R1 R3 R4)")

    def test_a_failed_drift_check_fails_the_summary_and_keeps_all_pass_away(self):
        every = {c: {"status": "pass", "note": ""} for c in report.CHECKS}
        self.assertEqual(report.summarize("abc", every, []), "all pass abc")
        self.assertEqual(report.summarize("abc", dict(every, D={"status": "pass", "note": ""}), []), "all pass abc")
        self.assertEqual(report.summarize("abc", dict(every, D={"status": "fail", "note": ""}), []),
                         "fail abc (0 fail, 0 confirm; ran: R1 R2 R3 R4 D)")

    def test_each_status_is_named_after_the_checks_that_ran_in_a_fixed_order(self):
        checks = dict(self.checks(R1="pass", R2="n/a"), R0={"status": "unproven", "note": ""},
                      R3={"status": "partial", "note": "", "tested": 3, "total": 8})
        self.assertEqual(report.summarize("abc", checks, []),
                         "pass abc (0 fail, 0 confirm; ran: R0 R1 R3; partial: R3 (3/8); unproven: R0; skipped: R4; n/a: R2)")

    def test_several_checks_with_one_status_are_listed_with_single_spaces(self):
        for status, shown in (("unproven", "ran: R1 R2 R3 R4; unproven: R2 R4"), ("skipped", "ran: R1 R3; skipped: R2 R4"),
                              ("n/a", "ran: R1 R3; n/a: R2 R4"), ("partial", "ran: R1 R2 R3 R4; partial: R2 R4")):
            checks = dict(self.checks(R1="pass", R3="pass"), R2={"status": status}, R4={"status": status})
            self.assertEqual(report.summarize("abc", checks, []), f"pass abc (0 fail, 0 confirm; {shown})")

    def test_a_partial_check_with_no_list_of_mutants_shows_a_question_mark(self):
        checks = dict(self.checks(R1="pass", R2="pass", R4="pass"), R3={"status": "partial", "tested": 0, "total": None})
        self.assertEqual(report.summarize("abc", checks, []),
                         "pass abc (0 fail, 0 confirm; ran: R1 R2 R3 R4; partial: R3 (0/?))")

    def test_waived_entries_are_counted_apart(self):
        entries = [{"severity": s} for s in ("fail", "waived", "confirm", "waived", "waived", "confirm")]
        self.assertEqual(report.summarize("abc", self.checks(R2="fail"), entries),
                         "fail abc (1 fail, 2 confirm, 3 waived; ran: R2; skipped: R1 R3 R4)")


class Repo:
    """a throwaway git repo: one commit on `main`, then branch `feat` checked out; its state in a temp EKIT_STATE"""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.top)
        self.git("init", "-q", "-b", "main")
        self.base = self.change("base", "app.txt")
        self.git("checkout", "-q", "-b", "feat")
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(tmp.name), "state"),
                                           "EKIT_PY": "python3"})
        env.start()
        test.addCleanup(env.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.top, "-c", "user.email=t@t", "-c", "user.name=t",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def change(self, msg, *files):
        """a commit with message msg that adds a line to each of files; its full sha"""
        for rel in files:
            path = os.path.join(self.top, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "a", encoding="utf-8", newline="\n") as f:
                f.write("a line\n")
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def fix(self, subject, line):
        """a fix-round commit whose body holds line, then its round entry in a commit of its own"""
        sha = self.change(f"{subject}\n\n{line}", "app.txt")
        self.ekit("rule-line", f"Not a mistake: {sha}: a bug of the task")
        self.git("add", "-A")
        self.git("commit", "-qm", "the round entry")

    def ekit(self, tool, *words):
        return _kit.run_cli([tool, "--repo", self.top, *words], main=ekit.main)

    def review(self):
        """mech-head's call before a review; the engine behind it says no entry"""
        head = self.git("rev-parse", "HEAD")
        with mock.patch.object(mh, "engine", lambda argv: (0, json.dumps({"head": head}))):
            r = _kit.run_cli(["--repo", self.top, "--base", self.base, "--head", head, "--stack", "python"],
                             main=mh.main)
        assert r.returncode == 0, r.stderr

    def report(self):
        self.ekit("task-verify", "declare", "--", "true")
        self.ekit("task-verify", "run", "--", "true")
        return self.ekit("report")

    def extras(self):
        return [ln for ln in self.report().stdout.splitlines() if ln.startswith("Extra after review: ")]


class ExtraAfterReview(unittest.TestCase):
    """one `Extra after review:` line per commit of the branch's own line, after the first head a review was asked for,
    that says nothing it fixes"""

    def setUp(self):
        self.repo = Repo(self)
        self.repo.change("the work", "app.txt")

    def test_the_history_of_298_names_its_one_extra_commit(self):
        self.repo.review()
        self.repo.fix("review round 1", "round: review")
        extra = self.repo.change("one more thing\n\nsee mech: R2-1", "app.txt")
        self.repo.review()  # a later review: the first one stays the mark
        self.repo.fix("review round 2", "round: review")
        self.repo.git("checkout", "-q", "-b", "other", "main")
        self.repo.change("another unit's work", "other.txt")
        self.repo.git("checkout", "-q", "feat")
        self.repo.git("merge", "-q", "--no-ff", "-m", "Merge the other unit", "other")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[-1], f"Extra after review: {extra[:7]} one more thing")
        self.assertTrue(lines[-2].startswith("Not a mistake: "), lines)
        self.assertEqual(r.stdout.count("Extra after review: "), 1)

    def test_a_branch_whose_later_commits_say_what_they_fix_gets_no_line(self):
        self.repo.review()
        self.repo.fix("review round 1", "round: review")
        self.repo.fix("a mech entry", "mech: R2-41d0b3f2")
        self.assertEqual(self.repo.extras(), [])

    def test_a_commit_that_names_only_its_finding_says_what_it_fixes(self):
        """`ekit rounds` counts it for that finding; it is no fix round, so it needs no entry of the mistake log"""
        self.repo.review()
        self.repo.change("dashes per run\n\nfinding: a.py: two dashes", "app.txt")
        sha = self.repo.change("one\n\nfinding:\nsee finding: a.py: two dashes", "app.txt")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([ln for ln in r.stdout.splitlines() if ln.startswith("Extra after review: ")],
                         [f"Extra after review: {sha[:7]} one"])

    def test_extras_are_named_oldest_first_and_one_that_also_writes_the_log_is_one(self):
        self.repo.review()
        one = self.repo.change("one", "app.txt")
        two = self.repo.change("two", "app.txt", f"{LOG}/note.txt")
        self.repo.change("the log alone", f"{LOG}/note.txt")
        self.assertEqual(self.repo.extras(),
                         [f"Extra after review: {one[:7]} one", f"Extra after review: {two[:7]} two"])

    def test_a_blocked_report_names_them_too(self):
        self.repo.review()
        sha = self.repo.change("one", "app.txt")
        r = self.repo.ekit("report")  # no verify command declared
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], f"Extra after review: {sha[:7]} one")

    def test_no_review_on_the_branch_no_line(self):
        self.repo.change("one", "app.txt")
        self.assertEqual(self.repo.extras(), [])

    def test_a_first_reviewed_head_the_branch_no_longer_holds_gives_no_line(self):
        self.repo.review()
        self.repo.git("commit", "-q", "--amend", "-m", "the work, reworded")
        self.repo.change("one", "app.txt")
        self.assertEqual(self.repo.extras(), [])

    def test_a_branch_name_used_again_after_its_merge_starts_anew(self):
        """the old first head is an ancestor of the new branch too, by way of main: main's own commits are no extras"""
        self.repo.review()
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--no-ff", "-m", "merge feat", "feat")
        self.repo.change("main moves on", "main.txt")
        self.repo.git("checkout", "-q", "-B", "feat", "main")
        self.repo.change("the next work", "app.txt")
        self.assertEqual(self.repo.extras(), [])
        self.repo.review()
        sha = self.repo.change("one", "app.txt")
        self.assertEqual(self.repo.extras(), [f"Extra after review: {sha[:7]} one"])

    def test_with_no_default_branch_to_compare_with_they_are_named(self):
        self.repo.git("branch", "-m", "main", "trunk")
        self.repo.review()
        sha = self.repo.change("one", "app.txt")
        self.assertEqual(self.repo.extras(), [f"Extra after review: {sha[:7]} one"])

    def test_each_branch_has_its_own_first_review(self):
        self.repo.review()
        self.repo.change("one", "app.txt")
        self.repo.git("checkout", "-q", "-b", "next")
        self.assertEqual(self.repo.extras(), [])
        self.repo.git("checkout", "-q", "--detach", "feat")
        self.assertEqual(self.repo.extras(), [])

    def test_one_report_asks_git_once_where_the_branch_starts(self):
        """#361: its rounds, new entries, open mistakes and extra commits each need the answer"""
        self.repo.review()
        self.repo.fix("review round 1", "round: review")
        sha = self.repo.change("one", "app.txt")
        self.repo.report()
        seen, run = [], subprocess.run

        def noted(argv, *a, **kw):
            seen.append(tuple(argv[3:]))
            return run(argv, *a, **kw)
        with mock.patch.object(subprocess, "run", noted):
            r = self.repo.ekit("report")
        self.assertEqual(r.stdout.splitlines()[-1], f"Extra after review: {sha[:7]} one")
        for question in (("symbolic-ref", "--short", "refs/remotes/origin/HEAD"), ("symbolic-ref", "--short", "HEAD"),
                         ("rev-parse", "--verify", "main^{commit}"), ("merge-base", "main", "HEAD")):
            with self.subTest(question=question):
                self.assertEqual(seen.count(question), 1)

    def test_the_finish_skill_puts_the_line_in_the_report(self):
        with open(os.path.join(_kit.ROOT, "skills", "finish", "SKILL.md"), encoding="utf-8") as f:
            said = " ".join(f.read().split("\n## 3. Report", 1)[1].split())
        self.assertIn("Paste the lines `ekit report` printed as one block, as printed, each `Extra after review:` "
                      "line too.", said)


if __name__ == "__main__":
    unittest.main()
