"""Round accounting (#220): `ekit report` exits 1 while a fix-round commit of the branch (a body line `round: <source>`
or `mech: <id>`) is in no mistake-log entry's `rounds`, and prints each `Mistake:` entry no result cites as an
`Open mistake:` line, leaving the exit code alone.

Everything runs in this process (`ekit.main(argv)`), as R3 needs (#35)."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit

ekit = _kit.load("ekit")

LOG = ".ekit/mistakes"


def run(*argv):
    return _kit.run_cli(argv, main=ekit.main)


class Repo:
    """a throwaway git repo: one commit on `main`, then branch `feat` checked out; its state in a temp EKIT_STATE"""

    def __init__(self, test):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.top)
        self.git("init", "-q", "-b", "main")
        self.n = 0
        self.change("one")
        self.git("checkout", "-q", "-b", "feat")
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(tmp.name), "state"),
                                           "EKIT_PY": "python3"})
        env.start()
        test.addCleanup(env.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.top, "-c", "user.email=t@t", "-c", "user.name=t",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def change(self, msg):
        """a commit changing app.txt with message msg; its full sha"""
        self.n += 1
        self.write("app.txt", f"v{self.n}\n")
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def record(self, *words):
        r = run("rule-line", "--repo", self.top, *words)
        assert r.returncode == 0, r.stderr
        return r

    def commit_log(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "mistakes: entries")

    def report(self, verified=True):
        if verified:
            run("task-verify", "--repo", self.top, "declare", "--", "true")
            run("task-verify", "--repo", self.top, "run", "--", "true")
        return run("report", "--repo", self.top)


def tail(r):
    """report's lines after its Env line"""
    lines = r.stdout.splitlines()
    return lines[[n for n, ln in enumerate(lines) if ln.startswith("Env: ")][0] + 1:]


class UncoveredRounds(unittest.TestCase):
    """A round commit is one in merge-base(default branch, HEAD)..HEAD whose body carries a whole line `round: <source>`
    or `mech: <id>`; it is covered when an entry of the working tree's log lists its full sha in `rounds`."""

    def setUp(self):
        self.repo = Repo(self)

    def test_each_uncovered_round_commit_is_named_and_report_exits_1(self):
        review = self.repo.change("app: fix the parser\n\nround: review\nfinding: app.py parser")
        mech = self.repo.change("app: the changelog line\nmech: R2-1a2b3c4d")
        r = self.repo.report()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn(f"{review[:7]} (app: fix the parser)", r.stderr)
        self.assertIn(f"{mech[:7]} (app: the changelog line)", r.stderr)
        self.assertIn("[ekit] Next: ", r.stderr)
        next_line = r.stderr.split("[ekit] Next: ", 1)[1]
        self.assertTrue(next_line.startswith("account for each fix round named above: `"), next_line)
        for words in ("rule-line --repo", "Mistake: <sha>:", "Not a mistake: <sha>:", "--round <sha>", "commit",
                      "run this again"):
            with self.subTest(words=words):
                self.assertIn(words, next_line)
        self.assertNotIn("Backed by:", r.stdout)

    def test_a_commit_message_the_locale_cannot_decode_is_read_as_utf8(self):
        """git log's text on a Windows code page: \u201d has a byte cp1252 leaves undefined"""
        self.repo.change("app: a \u201csmart\u201d subject\n\nround: review")
        real = subprocess.run

        def on_cp1252(*args, text=False, **kw):
            return real(*args, **kw, **({"encoding": "cp1252"} if text else {}))

        with mock.patch("subprocess.run", on_cp1252):
            [(_, subject)] = ekit.round_commits(ekit.script("task-verify"), self.repo.top)
        self.assertEqual(subject, "app: a \u201csmart\u201d subject")

    def test_a_message_in_another_encoding_or_in_none_is_read(self):
        self.repo.git("config", "i18n.logOutputEncoding", "ISO-8859-1")
        self.repo.change("app: caf\u00e9\n\nround: review")
        # `git commit` repairs a message's bytes: only a commit object written another way holds them
        top = self.repo.top
        tree, who = self.repo.git("rev-parse", "HEAD^{tree}"), "t <t@t> 1700000000 +0000"
        raw = f"tree {tree}\nparent {self.repo.git('rev-parse', 'HEAD')}\nauthor {who}\ncommitter {who}\n\n".encode()
        sha = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=top, check=True, capture_output=True,
                             input=raw + b"app: caf\xe9 bytes\n\nround: ci\n").stdout.decode().strip()
        self.repo.git("reset", "-q", "--soft", sha)
        got = [subject for _, subject in ekit.round_commits(ekit.script("task-verify"), self.repo.top)]
        self.assertEqual(got, ["app: caf\u00e9", "app: caf\ufffd bytes"])

    def test_with_no_default_branch_every_commit_of_head_counts(self):
        self.repo.git("branch", "-m", "main", "trunk")
        sha = self.repo.change("app: one\n\nround: review")
        self.assertEqual(ekit.round_commits(ekit.script("task-verify"), self.repo.top), [(sha, "app: one")])

    def test_a_round_line_only_counts_whole_and_in_the_body(self):
        self.repo.change("round: review")  # the subject is not the body
        self.repo.change("app: x\n\nsee round: review above\nmech:\nround: ")
        self.repo.change("app: y\n\n  round: review  ")  # spaces around it aside, a whole line
        r = self.repo.report()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stderr.count("(app: "), 1, r.stderr)
        self.assertIn("(app: y)", r.stderr)

    def test_round_commits_on_the_default_branch_before_the_merge_base_do_not_count(self):
        self.repo.git("checkout", "-q", "main")
        self.repo.change("main: a round of its own\n\nround: ci")
        self.repo.git("checkout", "-q", "feat")
        self.assertEqual(self.repo.report().returncode, 0)
        self.repo.git("merge", "-q", "main")
        self.assertEqual(self.repo.report().returncode, 0)

    def test_on_the_default_branch_itself_no_commit_is_a_branch_round(self):
        self.repo.git("checkout", "-q", "main")
        self.repo.change("main: fix\n\nround: review")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_each_round_line_or_a_results_round_covers_its_commit_and_report_exits_0(self):
        one = self.repo.change("app: one\n\nround: review")
        two = self.repo.change("app: two\n\nround: ci")
        three = self.repo.change("app: three\n\nmech: R2-1")
        self.repo.record(f"Mistake: {one[:8]}: pushed before review, the relay's rule")
        r = self.repo.report()
        self.assertEqual(r.returncode, 1)
        self.assertNotIn(one[:7], r.stderr)
        self.assertIn(two[:7], r.stderr)
        self.repo.record(f"Not a mistake: {two}: the spec changed")
        self.repo.record("--round", three, "No check: x: a class: an instance")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Backed by: ", r.stdout)
        self.assertNotIn("[ekit] Next:", r.stderr)

    def test_a_committed_entry_covers_its_round(self):
        sha = self.repo.change("app: one\n\nround: review")
        self.repo.record(f"Not a mistake: {sha}: the task's own bug")
        self.repo.commit_log()
        self.assertEqual(self.repo.report().returncode, 0)

    def test_an_entry_with_no_rounds_key_covers_nothing_and_breaks_nothing(self):
        self.repo.write(f"{LOG}/2026-01-01-x.toml", 'result = "No check: x: an instance"\n')
        self.repo.change("app: one\n\nround: review")
        self.assertEqual(self.repo.report().returncode, 1)

    def test_uncovered_rounds_are_named_oldest_first(self):
        first = self.repo.change("app: first\n\nround: review")
        second = self.repo.change("app: second\n\nround: ci")
        r = self.repo.report()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertLess(r.stderr.index(f"{first[:7]} (app: first)"), r.stderr.index(f"{second[:7]} (app: second)"))

    def test_a_result_entry_with_no_rounds_key_leaves_an_open_mistake_open_and_report_passing(self):
        sha = self.repo.change("app: fix\n\nround: review")
        self.repo.record(f"Mistake: {sha}: skipped the changelog, the co-change rule")
        self.repo.write(f"{LOG}/2026-01-01-x.toml", 'result = "No check: x: a class: an instance"\n')
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn(f"Open mistake: {sha}: skipped the changelog, the co-change rule", tail(r))

    def test_a_failing_verify_command_and_an_uncovered_round_are_both_said(self):
        sha = self.repo.change("app: one\n\nround: review")
        r = self.repo.report(verified=False)
        self.assertEqual(r.returncode, 1)
        self.assertIn(sha[:7], r.stderr)
        next_line = r.stderr.split("[ekit] Next: ", 1)[1]
        self.assertIn("task-verify --repo", next_line)
        self.assertIn("Not a mistake: <sha>:", next_line)
        self.assertEqual(r.stderr.count("[ekit] Next: "), 1)
        self.assertIn("fix what the verify lines above name", next_line)
        self.assertIn(" Account for each fix round named above", next_line)

    def test_after_a_rebase_the_next_step_says_why_the_entry_no_longer_counts(self):
        sha = self.repo.change("app: one\n\nround: review")
        self.repo.record(f"Not a mistake: {sha}: the task's own bug")
        self.repo.commit_log()
        self.repo.git("checkout", "-q", "main")
        self.repo.write("other.txt", "x\n")
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "main moves on")
        self.repo.git("checkout", "-q", "feat")
        self.repo.git("rebase", "-q", "main")
        r = self.repo.report()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("a rebase gives a round a new sha", r.stderr.split("[ekit] Next: ", 1)[1])

    def test_the_rebase_step_works_for_a_result_and_for_a_round_line(self):
        self.repo.change("app: one\n\nround: review")
        for line in ("No check: pushed early: a class: an instance", "Not a mistake: {}: the task's own bug"):
            with self.subTest(line=line):
                old = self.repo.git("rev-parse", "HEAD")
                self.repo.record("--round", old, line.format(old))
                self.assertEqual(self.repo.report().returncode, 0)
                self.repo.git("commit", "-q", "--amend", "--only", "-m", f"app: {len(line)}\n\nround: review")
                self.assertEqual(self.repo.report().returncode, 1)
                new = self.repo.git("rev-parse", "HEAD")
                self.repo.record("--round", new, line.format(new))
                self.assertEqual(self.repo.report().returncode, 0)


class OpenMistakes(unittest.TestCase):
    """A `Mistake:` entry new on the branch that no result entry (one of the six result prefixes) cites in its `rounds`
    prints as `Open mistake: <sha>: <line>`, after the entry lines, and leaves the exit code alone."""

    def setUp(self):
        self.repo = Repo(self)
        self.sha = self.repo.change("app: fix\n\nround: review")
        self.line = "pushed before review, the relay's rule"
        self.repo.record(f"Mistake: {self.sha[:9]}: {self.line}")

    def test_an_open_mistake_prints_after_the_entry_lines_and_report_still_exits_0(self):
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(tail(r), [f"Mistake: {self.sha[:9]}: {self.line}",
                                   f"Open mistake: {self.sha[:9]}: {self.line}"])

    def test_a_result_citing_its_sha_closes_it(self):
        self.repo.record("--round", self.sha, "No check: pushing early: a class: an instance")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([ln for ln in tail(r) if ln.startswith("Open mistake: ")], [])

    def test_a_result_for_another_commit_with_the_same_short_sha_leaves_it_open(self):
        short, other = self.sha[:4], self.sha[:4] + "0" * 36
        self.repo.write(f"{LOG}/2026-01-01-short.toml", f'result = "Mistake: {short}: x"\nrounds = ["{self.sha}"]\n')
        self.repo.write(f"{LOG}/2026-01-02-other.toml",
                        f'result = "No check: y: a class: an instance"\nrounds = ["{other}"]\n')
        self.assertIn(f"Open mistake: {short}: x", tail(self.repo.report()))
        self.repo.record("--round", self.sha, "No check: pushing early: a class: an instance")
        self.assertNotIn(f"Open mistake: {short}: x", tail(self.repo.report()))

    def test_a_mistake_written_by_hand_with_no_rounds_is_closed_by_its_line_sha(self):
        self.repo.write(f"{LOG}/2026-01-01-x.toml", f'result = "Mistake: {self.sha[:7].upper()}: by hand"\n')
        opened = f"Open mistake: {self.sha[:7].upper()}: by hand"
        self.repo.record("--round", "HEAD~1", "No check: y: a class: an instance")
        self.assertIn(opened, tail(self.repo.report()))
        self.repo.record("--round", self.sha, "No check: z: a class: an instance")
        self.assertNotIn(opened, tail(self.repo.report()))

    def test_at_a_push_the_heads_results_count_and_both_sides_mistakes(self):
        tv, line = ekit.script("task-verify"), (self.sha[:9], self.line)

        def both():
            return ekit.open_mistakes(tv, self.repo.top, ekit.entries(self.repo.top), ekit.entries(self.repo.top, at_head=True))

        self.assertEqual(both(), [line])  # in the working tree alone
        self.repo.commit_log()
        self.repo.record("--round", self.sha, "No check: pushing early: a class: an instance")
        self.assertEqual(ekit.open_mistakes(tv, self.repo.top, ekit.entries(self.repo.top)), [])
        self.assertEqual(both(), [line])  # the result is not HEAD's
        self.repo.commit_log()
        self.assertEqual(both(), [])

    def test_a_round_line_citing_its_sha_leaves_it_open(self):
        self.repo.record("--round", self.sha, f"Not a mistake: {self.sha}: a second look")
        self.repo.record("--round", self.sha, f"Mistake: {self.sha}: the same, again")
        lines = [ln for ln in tail(self.repo.report()) if ln.startswith("Open mistake: ")]
        self.assertEqual(lines, [f"Open mistake: {self.sha[:9]}: {self.line}",
                                 f"Open mistake: {self.sha}: the same, again"])

    def test_a_mistake_already_on_the_default_branch_is_not_open_here(self):
        self.repo.commit_log()
        self.repo.git("checkout", "-q", "main")
        self.repo.git("merge", "-q", "--no-ff", "-m", "merge feat", "feat")
        self.repo.git("checkout", "-q", "-b", "next")
        r = self.repo.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(tail(r), [])


def skill_text(*parts):
    with open(os.path.join(_kit.ROOT, "skills", *parts), encoding="utf-8") as f:
        return f.read()


def flat(text):
    return " ".join(text.split())


def section(text, heading):
    """the text under the `## <heading>` line, up to the next `## ` heading"""
    return text.split(f"\n## {heading}", 1)[1].split("\n## ", 1)[0]


class SkillText(unittest.TestCase):
    """#220: the hand-offs act on the report's round accounting, with no way out."""

    def test_finish_acts_on_the_uncovered_rounds_and_open_mistakes_with_no_way_out(self):
        s = flat(section(skill_text("finish", "SKILL.md"), "2. Close the loop"))
        self.assertNotIn("If the mistake is new to mistake-to-check", s)
        for words in ("`ekit report` names each fix-round commit of the branch that no mistake-log entry accounts for",
                      "an `Open mistake:` line for each `Mistake:` entry no mistake-to-check result cites",
                      "hand it to the mistake-to-check skill before the report",
                      "`Not a mistake: <sha>: <why>`", "`Mistake: <sha>: <line>`", "with `--round <sha>`",
                      "Commit each entry, then run `ekit report` again"):
            with self.subTest(words=words):
                self.assertIn(words, s)

    def test_failure_triage_requires_a_round_entry_for_every_fix_round(self):
        s = flat(section(skill_text("failure-triage", "SKILL.md"), "An agent's mistake"))
        for words in ("Every fix round gets a round entry, a mistake or not",
                      "`ekit rule-line --repo <checkout>` after the fix commit",
                      "the mistake-to-check result with `--round <fix sha>`",
                      "`Mistake: <fix sha>: <what you did, the rule it broke>`",
                      "`Not a mistake: <fix sha>: <why>`", "`ekit report` exits 1 while a fix round has none"):
            with self.subTest(words=words):
                self.assertIn(words, s)


if __name__ == "__main__":
    unittest.main()
