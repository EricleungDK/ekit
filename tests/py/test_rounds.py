"""scripts/rounds.py (#186): `ekit rounds` reads a branch's fix commits and prints one word, continue, redesign or stop.

main(argv) in this process on throwaway git repos. A fix round is one commit whose body carries `round: <source>` and a
`mech: <id>` or `finding: <key>` line per key it fixes. Asked before the round that would fix the keys failing now: a
key with 2 earlier fix commits fails a 3rd time (stop), with 1 a 2nd time (redesign); a source with 3 rounds would run
its 4th (stop)."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit

rounds = _kit.load("rounds")
ekit = _kit.load("ekit")

REST = "any other remark, however small, goes into the finish report"  # the end of a `continue`'s last line (#326)
KEYLESS = f"rounds: send only what has a key (`mech: <id>`, `finding: <key>`): {REST}\n"


class Repo:
    """a repo with one commit on main and a branch `unit` cut from it with one work commit; base is main's commit"""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.path = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.path)
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("base")
        self.git("checkout", "-q", "-b", "unit")
        self.commit("work")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.path, "-c", "user.email=t@t", "-c", "user.name=t",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, subject, *body):
        """an empty commit with this subject and these body lines; its short SHA"""
        msg = ["-m", subject] + (["-m", "\n".join(body)] if body else [])
        self.git("commit", "-q", "--allow-empty", *msg)
        return self.git("rev-parse", "--short", "HEAD")

    def commit_message(self, message):
        """an empty commit with this message as given (one -m: no blank line after the subject); its short SHA"""
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "--short", "HEAD")

    def rounds(self, *args):
        return _kit.run_cli(["--repo", self.path, "--base", self.base, *args], main=rounds.main)


class Verdict(unittest.TestCase):
    """stdout is one word; the cases of #186's first criterion"""

    def test_each_case_prints_its_verdict(self):
        # (name, fix commits on the branch as body lines, the call's words, the verdict)
        cases = (
            ("no fix commit yet: continue", [], ["--source", "review", "--mech", "R2-41d0b3f2"], "continue"),
            ("a key's 2nd failure: redesign", [["round: review", "mech: R2-41d0b3f2"]],
             ["--source", "review", "--mech", "R2-41d0b3f2"], "redesign"),
            ("a mech id's 3rd failure: stop", [["round: review", "mech: R2-41d0b3f2"]] * 2,
             ["--source", "review", "--mech", "R2-41d0b3f2"], "stop"),
            ("a finding's 3rd failure: stop",
             [["round: review", "finding: slug.py: empty input"], ["round: taste", "finding: slug.py: empty input"]],
             ["--source", "review", "--finding", "slug.py: empty input"], "stop"),
            ("a finding's 2nd failure in another source: redesign", [["round: taste", "finding: slug-dash"]],
             ["--source", "review", "--finding", "slug-dash"], "redesign"),
            ("a source's 4th round, fresh keys: stop", [["round: review", "finding: a.py: one"],
                                                       ["round: review", "finding: b.py: two"],
                                                       ["round: review", "mech: R2-00000001"]],
             ["--source", "review", "--finding", "c.py: three", "--mech", "R2-00000002"], "stop"),
            ("a source's 3rd round: continue", [["round: review", "finding: a.py: one"],
                                                ["round: review", "finding: b.py: two"]],
             ["--source", "review", "--finding", "c.py: three"], "continue"),
            ("3 review rounds leave CI's rounds alone", [["round: review", f"finding: f{i}.py: x"] for i in range(3)],
             ["--source", "ci", "--mech", "R3-7c2e91aa"], "continue"),
            ("stop beats redesign", [["round: ci", "mech: R3-aaaaaaaa"], ["round: ci", "mech: R3-aaaaaaaa"],
                                     ["round: ci", "mech: R3-bbbbbbbb"]],
             ["--source", "ci", "--mech", "R3-bbbbbbbb", "--mech", "R3-aaaaaaaa"], "stop"),
            ("redesign beats continue", [["round: ci", "mech: R3-bbbbbbbb"]],
             ["--source", "ci", "--mech", "R3-cccccccc", "--mech", "R3-bbbbbbbb"], "redesign"),
            ("an old commit with only a mech line still counts for its id", [["mech: R4-7a8b9c0d"]] * 2,
             ["--mech", "R4-7a8b9c0d"], "stop"),
            ("a commit with no round line is no round", [["mech: R4-7a8b9c0d"]] * 3,
             ["--source", "ci", "--mech", "R4-00000000"], "continue"),
            ("a longer id that starts with the asked one is another id", [["round: ci", "mech: R2-41d0b3f2x"]] * 2,
             ["--mech", "R2-41d0b3f2"], "continue"),
            ("a line that only holds the key is no match", [["see mech: R2-41d0b3f2 above"]] * 2,
             ["--mech", "R2-41d0b3f2"], "continue"),
            ("a finding line is not a mech line", [["finding: R2-41d0b3f2"]] * 2, ["--mech", "R2-41d0b3f2"],
             "continue"),
            ("an indented body line counts", [["  round: review", "\tmech: R2-41d0b3f2"]] * 2,
             ["--mech", "R2-41d0b3f2"], "stop"),
            ("an asked key is stripped before matching", [["mech: R2-41d0b3f2"]],
             ["--mech", " R2-41d0b3f2 "], "redesign"),
            ("one commit naming a key twice is one failure", [["mech: R2-41d0b3f2", "mech: R2-41d0b3f2"]],
             ["--mech", "R2-41d0b3f2"], "redesign"),
        )
        for name, fixes, argv, verdict in cases:
            with self.subTest(name=name):
                repo = Repo(self)
                for i, body in enumerate(fixes):
                    repo.commit(f"fix {i}", *body)
                r = repo.rounds(*argv)
                self.assertEqual((r.returncode, r.stdout), (0, verdict + "\n"), r.stderr)

    def test_a_subject_line_is_no_body_line(self):
        repo = Repo(self)
        repo.commit("mech: R2-41d0b3f2")
        repo.commit("mech: R2-41d0b3f2")
        r = repo.rounds("--mech", "R2-41d0b3f2")
        self.assertEqual((r.returncode, r.stdout), (0, "continue\n"), r.stderr)

    def test_a_subject_that_ends_in_a_key_line_is_no_body_line(self):
        """the whole first line is the subject, not its first word: `fix mech: <id>` with no body names no key"""
        repo = Repo(self)
        repo.commit("fix mech: R2-41d0b3f2")
        repo.commit("fix round: ci")
        r = repo.rounds("--source", "ci", "--mech", "R2-41d0b3f2")
        self.assertEqual((r.returncode, r.stdout), (0, "continue\n"), r.stderr)
        self.assertEqual(r.stderr.splitlines(), ["mech: R2-41d0b3f2: no fix commit: continue",
                                                 "round: ci: 0 rounds: continue, round 1",
                                                 f"rounds: send mech: R2-41d0b3f2, and nothing else: {REST}"])

    def test_a_message_with_no_blank_line_after_the_subject_still_counts(self):
        """`git commit -m "fix<newline>mech: <id>"`: git's %s holds the whole first paragraph, %b nothing"""
        repo = Repo(self)
        repo.commit_message("fix: wait for ack\nmech: R4-7a8b9c0d")
        repo.commit_message("fix: reset server\nround: ci\nmech: R4-7a8b9c0d")
        r = repo.rounds("--source", "ci", "--mech", "R4-7a8b9c0d")
        self.assertEqual((r.returncode, r.stdout), (0, "stop\n"), r.stderr)
        self.assertIn("round: ci: 1 round (", r.stderr)

    def test_head_names_the_branch_judged_whatever_is_checked_out(self):
        """an orchestrator's checkout has main checked out; the unit's branch is named with --head"""
        repo = Repo(self)
        repo.commit("fix 1", "round: review", "mech: R2-41d0b3f2")
        repo.commit("fix 2", "round: review", "mech: R2-41d0b3f2")
        repo.git("checkout", "-q", "main")
        r = repo.rounds("--head", "unit", "--source", "review", "--mech", "R2-41d0b3f2")
        self.assertEqual((r.returncode, r.stdout), (0, "stop\n"), r.stderr)

    def test_a_base_branch_that_moved_on_still_judges_the_branch(self):
        """CI's envelope `base` is the base branch's tip, no ancestor of the head once main moves past the branch
        point: base..head is still the branch's own commits"""
        repo = Repo(self)
        repo.commit("fix 1", "round: ci", "mech: R4-7a8b9c0d")
        repo.commit("fix 2", "round: ci", "mech: R4-7a8b9c0d")
        repo.git("checkout", "-q", "main")
        repo.commit("main moves on", "mech: R4-7a8b9c0d")
        repo.base = repo.git("rev-parse", "HEAD")
        for head in ([], ["--head", "unit"]):
            with self.subTest(head=head):
                if not head:
                    repo.git("checkout", "-q", "unit")
                r = repo.rounds(*head, "--source", "ci", "--mech", "R4-7a8b9c0d")
                self.assertEqual((r.returncode, r.stdout), (0, "stop\n"), r.stderr)
                self.assertIn("mech: R4-7a8b9c0d: 2 fix commits", r.stderr)

    def test_commits_before_the_base_are_not_counted(self):
        repo = Repo(self)
        repo.commit("old fix", "round: review", "mech: R2-41d0b3f2")
        repo.commit("old fix", "round: review", "mech: R2-41d0b3f2")
        repo.commit("old fix", "round: review", "finding: x")
        repo.base = repo.git("rev-parse", "HEAD")
        repo.commit("work after the base")
        r = repo.rounds("--source", "review", "--mech", "R2-41d0b3f2")
        self.assertEqual((r.returncode, r.stdout), (0, "continue\n"), r.stderr)


class Evidence(unittest.TestCase):
    """stderr: one line per key (mech ids, then findings) and one for the source, with the count and the short SHAs,
    oldest first"""

    def test_one_line_per_key_and_for_the_source(self):
        repo = Repo(self)
        a = repo.commit("fix 1", "round: review", "mech: R2-41d0b3f2")
        b = repo.commit("fix 2", "round: review", "mech: R2-41d0b3f2", "finding: title.py: blank title")
        r = repo.rounds("--source", "review", "--mech", "R2-41d0b3f2", "--finding", "title.py: blank title",
                        "--mech", "R2-99999999")
        self.assertEqual(r.stdout, "stop\n")
        self.assertEqual(r.stderr.splitlines(), [
            f"mech: R2-41d0b3f2: 2 fix commits ({a}, {b}): stop, failure 3",
            "mech: R2-99999999: no fix commit: continue",
            f"finding: title.py: blank title: 1 fix commit ({b}): redesign, failure 2",
            f"round: review: 2 rounds ({a}, {b}): continue, round 3",
        ])

    def test_a_source_at_its_limit_names_its_rounds(self):
        repo = Repo(self)
        shas = [repo.commit(f"fix {i}", "round: taste", f"finding: s{i}") for i in range(3)]
        r = repo.rounds("--source", "taste", "--finding", "s9")
        self.assertEqual(r.stdout, "stop\n")
        self.assertEqual(r.stderr.splitlines(), [
            "finding: s9: no fix commit: continue",
            f"round: taste: 3 rounds ({', '.join(shas)}): stop, round 4",
        ])


    def test_a_source_with_no_round_or_one_round(self):
        repo = Repo(self)
        r = repo.rounds("--source", "ci")
        self.assertEqual((r.stdout, r.stderr), ("continue\n", "round: ci: 0 rounds: continue, round 1\n" + KEYLESS))
        sha = repo.commit("fix", "round: ci", "mech: R3-7c2e91aa")
        r = repo.rounds("--source", "ci")
        self.assertEqual((r.stdout, r.stderr),
                         ("continue\n", f"round: ci: 1 round ({sha}): continue, round 2\n" + KEYLESS))

    def test_a_round_that_may_run_ends_with_the_keys_to_send(self):
        """#326: two remarks sent as small extras each brought in a new bug"""
        repo = Repo(self)
        r = repo.rounds("--source", "review", "--finding", " slug.py: two dashes ", "--mech", "R2-41d0b3f2",
                        "--finding", "slug.py: upper case")
        self.assertEqual(r.stdout, "continue\n")
        self.assertEqual(r.stderr.splitlines()[-2:], [
            "round: review: 0 rounds: continue, round 1",
            "rounds: send mech: R2-41d0b3f2; finding: slug.py: two dashes; finding: slug.py: upper case, and nothing "
            f"else: {REST}"])

    def test_a_round_that_may_not_run_names_nothing_to_send(self):
        repo = Repo(self)
        for verdict in ("redesign", "stop"):
            repo.commit("fix", "round: ci", "mech: R3-7c2e91aa")
            with self.subTest(verdict=verdict):
                r = repo.rounds("--source", "ci", "--mech", "R3-7c2e91aa", "--mech", "R3-00000000")
                self.assertEqual(r.stdout, verdict + "\n")
                self.assertTrue(r.stderr.splitlines()[-1].startswith("round: ci: "), r.stderr)


class Refusals(unittest.TestCase):
    """exit 2 with the reason on stderr and nothing on stdout; through the entry, an `[ekit] Next:` line follows"""

    def test_bad_calls_exit_2_with_no_verdict(self):
        repo = Repo(self)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        cases = (
            ("no key and no source", ["--repo", repo.path, "--base", repo.base],
             "usage: rounds.py"),  # and its error line, checked whole below
            ("an unknown source", ["--repo", repo.path, "--base", repo.base, "--source", "lint"], "usage:"),
            ("no base", ["--repo", repo.path, "--mech", "R2-1"], "usage:"),
            ("no repo", ["--base", repo.base, "--mech", "R2-1"], "usage:"),
            ("not a git repo", ["--repo", outside.name, "--base", "HEAD", "--mech", "R2-1"], "not a git repo"),
            ("a base that names no commit", ["--repo", repo.path, "--base", "no-such-ref", "--mech", "R2-1"],
             "names no commit"),
            ("a base that is a tree", ["--repo", repo.path, "--base", repo.git("rev-parse", "HEAD^{tree}"), "--mech",
                                       "R2-1"], "names no commit"),
            ("a head that names no commit", ["--repo", repo.path, "--base", repo.base, "--head", "no-such-ref",
                                             "--mech", "R2-1"], "names no commit"),
            ("an empty mech id", ["--repo", repo.path, "--base", repo.base, "--mech", ""], "empty"),
            ("a blank finding key", ["--repo", repo.path, "--base", repo.base, "--finding", "  "], "empty"),
            ("a key with a line break", ["--repo", repo.path, "--base", repo.base, "--finding", "a.py: x\nmech: y"],
             "line break"),
            ("a key with a carriage return", ["--repo", repo.path, "--base", repo.base, "--mech", "R2-1\rR2-2"],
             "line break"),
        )
        for name, argv, said in cases:
            with self.subTest(name=name):
                r = _kit.run_cli(argv, main=rounds.main)
                self.assertEqual((r.returncode, r.stdout), (2, ""))
                self.assertIn(said, r.stderr)
                if name == "no key and no source":
                    self.assertEqual(r.stderr.splitlines()[-1], "rounds.py: error: name the round's --source or a key "
                                                                "it fixes (--mech, --finding)")
                r = _kit.run_cli(["rounds", *argv], main=ekit.main)
                self.assertEqual((r.returncode, r.stdout), (2, ""))
                self.assertIn("[ekit] Next:", r.stderr.splitlines()[-1])

    def test_a_range_that_holds_no_branch_commit_is_refused(self):
        """an empty or reversed range, or a head with no history shared with the base, judges no branch: likely the
        wrong head"""

        def tip_as_base(repo):
            return ["--base", repo.git("rev-parse", "HEAD")]

        def swapped(repo):
            return ["--base", repo.git("rev-parse", "HEAD"), "--head", repo.base]

        def main_checked_out(repo):
            repo.git("checkout", "-q", "main")
            return ["--base", repo.base]

        def orphan(repo):
            repo.git("checkout", "-q", "--orphan", "lone")
            repo.commit("lone")
            return ["--base", repo.base]

        def unborn(repo):
            repo.git("checkout", "-q", "--orphan", "lone")
            return ["--base", repo.base]

        for setup in (tip_as_base, swapped, main_checked_out, orphan, unborn):
            with self.subTest(case=setup.__name__):
                repo = Repo(self)
                argv = ["--repo", repo.path, *setup(repo), "--mech", "R2-1"]
                r = _kit.run_cli(argv, main=rounds.main)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertIn("--head", r.stderr)
                r = _kit.run_cli(["rounds", *argv], main=ekit.main)
                self.assertEqual(r.returncode, 2)
                self.assertIn("[ekit] Next:", r.stderr.splitlines()[-1])

    def test_each_refusal_says_what_is_wrong_and_what_to_pass(self):
        repo = Repo(self)
        tip = repo.git("rev-parse", "HEAD")
        repo.git("checkout", "-q", "--orphan", "lone")
        repo.commit("lone")
        judged = "pass --head <the branch or SHA judged>"
        cases = (
            (["--base", "nope", "--head", "nope"],
             f"rounds: --base nope names no commit in {repo.path}, or {repo.path} is not a git repo"),
            (["--base", tip, "--head", "nope"],
             f"rounds: --head nope names no commit in {repo.path} (an unborn branch checked out?): {judged}"),
            (["--base", tip, "--head", "lone"],
             f"rounds: {tip} and lone share no history (an orphan or unrelated head): {judged}"),
            (["--base", tip, "--head", tip],
             f"rounds: {tip}..{tip} holds no commit of the branch judged (the head is the base or behind it): most "
             f"often the wrong branch is checked out; {judged}"),
        )
        for argv, said in cases:
            with self.subTest(argv=argv):
                r = _kit.run_cli(["--repo", repo.path, *argv, "--source", "ci"], main=rounds.main)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", said + "\n"))

    def test_a_failing_git_log_is_refused_not_read_as_no_commits(self):
        """the range checks pass first, so git log fails only on a broken repo: faked at the git boundary (exit 128,
        no output, as git exits on a missing object)"""
        repo = Repo(self)
        real = rounds.git

        def git(path, *args):
            return (128, "") if args[0] == "log" else real(path, *args)

        with mock.patch.object(rounds, "git", git):
            r = repo.rounds("--mech", "R2-1")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("git log", r.stderr)
        self.assertIn("--head", r.stderr)

    def test_the_entry_runs_it_as_a_tool(self):
        repo = Repo(self)
        repo.commit("fix", "round: ci", "mech: R3-7c2e91aa")
        r = _kit.run_cli(["rounds", "--repo", repo.path, "--base", repo.base, "--source", "ci", "--mech",
                          "R3-7c2e91aa"], main=ekit.main)
        self.assertEqual((r.returncode, r.stdout), (0, "redesign\n"), r.stderr)
        self.assertNotIn("[ekit] Next:", r.stderr)


if __name__ == "__main__":
    unittest.main()
