"""The mistake log (#219): `ekit rule-line` writes one TOML entry file per mistake-to-check result or round line under
`.ekit/mistakes/`, and `ekit report` prints every entry new on the branch.

Everything runs in this process (`ekit.main(argv)`), as R3 needs (#35)."""
import contextlib
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit

ekit = _kit.load("ekit")

LOG = ".ekit/mistakes"
RESULTS = ("Rule added: a (x), from #1", "Rule promoted: b to fail, after #2 and #3", "Rule removed: c, misfired on #4",
           "Made impossible: d: the list is derived", "Environment fix: e: macOS CI",
           "No check: f: a class: an instance")


DAY = datetime.date.today()
TODAY = DAY.isoformat()


def run(*argv):
    return _kit.run_cli(argv, main=ekit.main)


class Repo:
    """a throwaway git repo with one commit on branch `main`; its state in a temp EKIT_STATE"""

    def __init__(self, test, branch="main"):
        tmp = tempfile.TemporaryDirectory()
        test.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.top)
        self.git("init", "-q", "-b", branch)
        self.write("app.txt", "v1\n")
        self.commit("one")
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(tmp.name), "state"),
                                           "EKIT_PY": "python3"})
        # ekit's clock stands at the day of this module's import: the suite can run past midnight
        clock = mock.patch.object(ekit, "datetime", mock.Mock(**{"date.today.return_value": DAY}))
        for patch in (env, clock):
            patch.start()
            test.addCleanup(patch.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.top, "-c", "user.email=t@t", "-c", "user.name=t",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def write(self, rel, text):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def entries(self):
        d = os.path.join(self.top, LOG)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def read(self, name):
        with open(os.path.join(self.top, LOG, name), encoding="utf-8") as f:
            return f.read()


def record(repo, *words):
    return run("rule-line", "--repo", repo.top, *words)


def named(slug, line, branch="main"):
    """the file rule-line writes line to on branch: the day, the line's first words, a mark of the branch and the line"""
    return f"{TODAY}-{slug}-{hashlib.sha256(f'{branch}{chr(10)}{line}'.encode()).hexdigest()[:6]}.toml"


class Writing(unittest.TestCase):
    """rule-line accepts the six results and the two round lines, one entry file per call."""

    def setUp(self):
        self.repo = Repo(self)

    def test_each_result_line_writes_one_entry_with_its_fields(self):
        for n, line in enumerate(RESULTS, 1):
            with self.subTest(line=line):
                r = record(self.repo, line)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(r.stderr.endswith(f"; commit it on the work branch: {line}\n"), r.stderr)
                self.assertEqual(len(self.repo.entries()), n)
        self.assertEqual(self.repo.read(named("rule-added-a-x-from-1", RESULTS[0])),
                         'result = "Rule added: a (x), from #1"\n'
                         'mistake = "a (x), from #1"\n'
                         'evidence = ""\n'
                         'rounds = []\n'
                         f'date = "{TODAY}"\n'
                         'branch = "main"\n')

    def test_a_round_line_names_its_own_commit_as_a_round_and_the_options_fill_the_rest(self):
        one = self.repo.git("rev-parse", "HEAD")
        self.repo.write("app.txt", "v2\n")
        two = self.repo.commit("round: review")
        r = record(self.repo, "--evidence", 'CI run 7 said "red"\n\tagain', "--round", one[:7],
                   f"Mistake: {two[:8]}: pushed before review, the relay's rule")
        self.assertEqual(r.returncode, 0, r.stderr)
        [name] = self.repo.entries()
        self.assertEqual(name, named(f"mistake-{two[:8]}-pushed-before-review-the",
                                     f"Mistake: {two[:8]}: pushed before review, the relay's rule"))
        self.assertEqual(self.repo.read(name),
                         f'result = "Mistake: {two[:8]}: pushed before review, the relay\'s rule"\n'
                         'mistake = "pushed before review, the relay\'s rule"\n'
                         'evidence = "CI run 7 said \\"red\\"\\n\\tagain"\n'
                         f'rounds = ["{two}", "{one}"]\n'
                         f'date = "{TODAY}"\n'
                         'branch = "main"\n')

    def test_not_a_mistake_and_a_given_mistake_text(self):
        sha = self.repo.git("rev-parse", "HEAD")
        r = record(self.repo, "--mistake", "the spec changed", f"Not a mistake: {sha}: the task's own bug")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.repo.read(self.repo.entries()[0])
        self.assertIn('mistake = "the spec changed"\n', text)
        self.assertIn(f'rounds = ["{sha}"]\n', text)

    def test_the_old_call_form_still_works(self):
        r = run("rule-line", "--repo", self.repo.top, "Rule", "added:", "a", "(x),", "from", "#1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('result = "Rule added: a (x), from #1"\n', self.repo.read(self.repo.entries()[0]))
        self.assertIn(f"{LOG}/{named('rule-added-a-x-from-1', RESULTS[0])}", r.stderr)

    def test_with_no_repo_named_it_records_in_the_current_folders_repo(self):
        here = os.getcwd()
        os.chdir(self.repo.top)
        self.addCleanup(os.chdir, here)
        self.assertEqual(run("rule-line", RESULTS[1]).returncode, 0)
        self.assertEqual(len(self.repo.entries()), 1)

    def test_a_taken_name_gets_a_number(self):
        line = "No check: a b c d e f g: x"
        name = named("no-check-a-b-c-d", line)
        stem = name[:-len(".toml")]
        taken = []
        for free in (name, f"{stem}-2.toml", f"{stem}-3.toml"):
            self.assertEqual(record(self.repo, line).returncode, 0)
            self.assertEqual(self.repo.entries(), sorted([*taken, free]))
            taken.append(free)
            self.repo.write(f"{LOG}/{free}", 'result = "No check: by hand: x"\n')  # taken, by another line

    def test_parallel_branches_recording_lines_that_start_alike_merge_without_a_conflict(self):
        """#218 story 3: the same line too, as two units that met one environment gap record it"""
        same = "Environment fix: jq missing: installed it in the setup script"
        for branch, other in (("one", "no check run"), ("two", "no suite run")):
            self.repo.git("checkout", "-q", "-b", branch, "main")
            for line in (same, f"No check: a report was given with {other}: a class: an instance"):
                self.assertEqual(record(self.repo, line).returncode, 0)
            self.repo.commit(f"{branch}'s entries")
        self.repo.git("merge", "-q", "--no-edit", "one")  # check=True: a conflict raises
        self.assertEqual(len(self.repo.entries()), 4)

    def test_the_same_line_twice_is_kept_once(self):
        self.assertEqual(record(self.repo, RESULTS[0]).returncode, 0)
        r = record(self.repo, "  Rule added:  a (x), from #1 ")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already recorded", r.stderr)
        self.assertEqual(len(self.repo.entries()), 1)

    def test_the_same_line_with_a_new_round_adds_the_round_to_its_entry(self):
        """a rebased round, or a second fix round of one mistake: the line is recorded once, each round in it"""
        one = self.repo.git("rev-parse", "HEAD")
        self.repo.write("app.txt", "v2\n")
        two = self.repo.commit("two")
        self.assertEqual(record(self.repo, "--evidence", "CI", "--round", one, RESULTS[0]).returncode, 0)
        [name] = self.repo.entries()
        before = self.repo.read(name)
        r = record(self.repo, "--round", one, "--round", two, RESULTS[0])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.repo.entries(), [name])
        self.assertEqual(self.repo.read(name), before.replace(f'["{one}"]', f'["{one}", "{two}"]'))
        self.assertIn(f"ekit: recorded in {LOG}/{name}; commit it on the work branch: {RESULTS[0]}\n", r.stderr)
        self.assertIn("already recorded", record(self.repo, "--round", two, RESULTS[0]).stderr)

    def test_a_line_merged_before_gets_an_entry_of_its_own_for_a_new_round(self):
        """the round in the old entry would leave the branch's report without the line, and two branches in conflict"""
        self.assertEqual(record(self.repo, RESULTS[4]).returncode, 0)
        [old] = self.repo.entries()
        self.repo.commit("merged before")
        before = self.repo.read(old)
        self.repo.git("checkout", "-q", "-b", "feat")
        self.repo.write("app.txt", "v2\n")
        sha = self.repo.commit("a fix\n\nround: ci")
        self.assertEqual(record(self.repo, RESULTS[4]).returncode, 0)
        self.assertEqual(self.repo.entries(), [old])  # no new round: recorded already
        self.assertEqual(record(self.repo, "--round", sha, RESULTS[4]).returncode, 0)
        [new] = [n for n in self.repo.entries() if n != old]
        self.assertEqual(self.repo.read(old), before)
        self.assertIn(f'rounds = ["{sha}"]\n', self.repo.read(new))
        self.assertIn(RESULTS[4], run("report", "--repo", self.repo.top).stdout.splitlines())

    def test_a_round_is_not_written_through_a_symlinked_entry(self):
        outside = os.path.join(os.path.dirname(self.repo.top), "outside.toml")
        with open(outside, "w", encoding="utf-8") as f:
            f.write(f'result = "{RESULTS[5]}"\n')
        os.makedirs(os.path.join(self.repo.top, LOG))
        os.symlink(outside, os.path.join(self.repo.top, LOG, "link.toml"))
        self.assertEqual(record(self.repo, "--round", "HEAD", RESULTS[5]).returncode, 0)
        with open(outside, encoding="utf-8") as f:
            self.assertEqual(f.read(), f'result = "{RESULTS[5]}"\n')
        self.assertEqual(len(self.repo.entries()), 2)
        os.rename(os.path.join(self.repo.top, LOG, "link.toml"), os.path.join(self.repo.top, LOG, "0.toml"))
        self.repo.write("app.txt", "v2\n")
        two = self.repo.commit("two")
        self.repo.git("checkout", "-q", "-b", "feat", "HEAD~1")
        self.repo.git("checkout", "-q", "main", "--", LOG)
        self.assertEqual(record(self.repo, "--round", two, RESULTS[5]).returncode, 0)
        self.assertEqual(len(self.repo.entries()), 2)  # past the link, the branch's own entry took the round

    def test_an_entry_merged_under_a_name_git_quotes_is_not_new(self):
        self.repo.write(f"{LOG}/\u00e9.toml", 'result = "No check: x: an instance"\n')
        self.repo.commit("main's entry")
        self.repo.git("checkout", "-q", "-b", "feat")
        self.assertNotIn("No check: x", run("report", "--repo", self.repo.top).stdout)

    def test_a_round_is_not_added_to_an_entry_rule_line_cannot_write_back(self):
        one = self.repo.git("rev-parse", "HEAD")
        self.repo.write("app.txt", "v2\n")
        two = self.repo.commit("two")
        for extra in ("count = 3\n", '"seen by" = "retro"\n'):
            with self.subTest(extra=extra):
                text = f'result = "{RESULTS[5]}"\n{extra}'
                self.repo.write(f"{LOG}/x.toml", text)
                r = record(self.repo, "--round", "HEAD", "--round", one, RESULTS[5])
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(f"ekit: nothing recorded, {LOG}/x.toml holds the line but not in rule-line's form (strings "
                              "and lists of strings)\n", r.stderr)
                self.assertIn(f"[ekit] Next: add {two}, {one} to that entry's `rounds` by hand, and commit it.", r.stderr)
                self.assertEqual((self.repo.entries(), self.repo.read("x.toml")), (["x.toml"], text))

    def test_a_detached_head_has_no_branch(self):
        self.repo.git("checkout", "-q", "--detach")
        self.assertEqual(record(self.repo, RESULTS[0]).returncode, 0)
        self.assertIn('branch = ""\n', self.repo.read(self.repo.entries()[0]))


class Refusing(unittest.TestCase):
    """Any other line, or a round that names no commit, is refused (exit 2) with a next step; nothing is written."""

    def setUp(self):
        self.repo = Repo(self)

    def test_a_line_with_no_known_prefix_is_refused(self):
        sha = self.repo.git("rev-parse", "HEAD")
        for line in ("Rule added:", "rule added: x", "", "Mistake: x", f"Mistake: {sha}:", f"Mistake: {sha} no colon",
                     "Not a mistake: zzz: why", "Open mistake: x", "Rule changed: x"):
            with self.subTest(line=line):
                r = record(self.repo, line)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("usage: ekit.py rule-line [--repo DIR]", r.stderr)
                self.assertIn("[ekit] Next: record one mistake-to-check result line", r.stderr)
        self.assertEqual(self.repo.entries(), [])

    def test_a_round_that_names_no_commit_is_refused(self):
        sha = self.repo.git("rev-parse", "HEAD")
        tree = self.repo.git("rev-parse", "HEAD^{tree}")
        for words in (["--round", "0" * 40, RESULTS[0]], ["--round", tree, RESULTS[0]], [f"Mistake: {'a' * 12}: x"]):
            with self.subTest(words=words):
                r = record(self.repo, *words)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertRegex(r.stderr, r"^ekit: nothing recorded, no commit `[0-9a-f]+` in " + re.escape(self.repo.top)
                                 + r"\n\[ekit\] Next: name each round by a commit of this repo \(`git log` lists them\): "
                                   r"the round line's own sha and each `--round`\.\n$")
        self.assertEqual(record(self.repo, "--round", sha, RESULTS[0]).returncode, 0)

    def test_a_sha256_repos_full_sha_is_a_round(self):
        top = os.path.join(os.path.dirname(self.repo.top), "sha256")
        os.mkdir(top)
        self.repo.top = top
        self.repo.git("init", "-q", "-b", "main", "--object-format=sha256")
        self.repo.write("app.txt", "v1\n")
        sha = self.repo.commit("one")
        self.assertEqual(len(sha), 64)
        self.assertEqual(record(self.repo, f"Not a mistake: {sha}: the spec moved").returncode, 0)
        self.assertIn(f'rounds = ["{sha}"]\n', self.repo.read(self.repo.entries()[0]))
        self.assertEqual(record(self.repo, f"Not a mistake: {sha}0: the spec moved").returncode, 2)

    def test_an_option_with_no_value_is_refused(self):
        for opt in ("--repo", "--mistake", "--evidence", "--round"):
            with self.subTest(opt=opt):
                r = run("rule-line", "--repo", self.repo.top, RESULTS[0], opt)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("[ekit] Next:", r.stderr)
        self.assertEqual(self.repo.entries(), [])

    def test_an_option_after_the_start_of_an_unquoted_line_is_refused(self):
        """it may be the line's own word or an option: only a quoted line tells"""
        for words in (["No", "check:", "use", "--evidence", "flag:", "x"], ["No check: a", "--round", "HEAD", "b"],
                      ["No", "check:", "x", "--seen"]):
            with self.subTest(words=words):
                r = record(self.repo, *words)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn("in the form the usage line above shows: the line quoted as one word, each option with its "
                              "value.\n", r.stderr.split("[ekit] Next: ", 1)[1])
        self.assertEqual(self.repo.entries(), [])
        r = record(self.repo, RESULTS[0], "--evidence", "--seen")  # after a quoted line; a value is never an option
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('evidence = "--seen"\n', self.repo.read(self.repo.entries()[0]))

    def test_text_that_is_not_utf8_is_refused_and_leaves_no_file(self):
        for words in (["No check: caf\udce9: x"], ["--evidence", "caf\udce9", RESULTS[0]]):
            with self.subTest(words=words):
                r = record(self.repo, *words)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(r.stderr, "ekit: nothing recorded, the line or an option's value is not UTF-8 text\n"
                                           "[ekit] Next: give the line and each option's value as UTF-8 text.\n")
        self.assertEqual(self.repo.entries(), [])

    def test_a_name_taken_since_it_was_chosen_is_never_overwritten(self):
        name = named("rule-added-a-x-from-1", RESULTS[0])
        self.repo.write(f"{LOG}/{name}", 'result = "another call wrote this"\n')
        with mock.patch.object(ekit.os.path, "lexists", return_value=False):
            r = record(self.repo, RESULTS[0])
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(self.repo.read(name), 'result = "another call wrote this"\n')

    def test_not_a_git_repo_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            r = run("rule-line", "--repo", d, RESULTS[0])
            self.assertEqual(r.returncode, 2)
            self.assertIn("not a git repo", r.stderr)
            self.assertEqual(os.listdir(d), [])

    def test_an_unwritable_log_records_nothing_and_says_run_it_outside_the_sandbox(self):
        self.repo.write(".ekit/mistakes", "a file, not a folder\n")
        r = record(self.repo, RESULTS[0])
        self.assertEqual(r.returncode, 3)
        self.assertIn("ekit: nothing recorded, cannot write", r.stderr)
        self.assertIn(f"[ekit] Next: {ekit.SANDBOX}.", r.stderr)


class Reporting(unittest.TestCase):
    """`ekit report` prints, after its Env line, the result line of each entry new on the branch, oldest first by file
    name: none the merge-base with the default branch holds; uncommitted ones too."""

    def setUp(self):
        self.repo = Repo(self)

    def report(self):
        run("task-verify", "--repo", self.repo.top, "declare", "--", "true")
        run("task-verify", "--repo", self.repo.top, "run", "--", "true")
        r = run("report", "--repo", self.repo.top)
        lines = r.stdout.splitlines()
        env = [n for n, ln in enumerate(lines) if ln.startswith("Env: ")]
        self.assertEqual(len(env), 1, r.stdout)
        return r, lines[env[0] + 1:]

    def entry(self, name, result, extra=""):
        self.repo.write(f"{LOG}/{name}", f'result = "{result}"\nmistake = "m"\nevidence = ""\nrounds = []\n'
                                         f'date = "2026-01-01"\nbranch = "b"\n{extra}')

    def test_only_the_entries_new_since_the_merge_base_print_of_any_prefix_uncommitted_too(self):
        self.entry("2026-01-01-on-main.toml", "No check: on main: an instance")
        self.repo.commit("main's entry")
        self.repo.git("checkout", "-q", "-b", "feat")
        self.entry("2026-01-03-b.toml", "Not a mistake: abc1234: the spec moved")
        self.entry("2026-01-02-a.toml", "Rule added: a (x), from abc1234")
        self.repo.commit("feat's entries")
        self.repo.git("checkout", "-q", "main")
        self.entry("2026-01-04-later-on-main.toml", "No check: later on main: an instance")
        self.repo.commit("main moves on")
        self.repo.git("checkout", "-q", "feat")
        self.entry("2026-01-05-c.toml", "Mistake: abc1234: pushed before review")
        r, tail = self.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(tail, ["Rule added: a (x), from abc1234", "Not a mistake: abc1234: the spec moved",
                                "Mistake: abc1234: pushed before review",
                                "Open mistake: abc1234: pushed before review"])  # #220: no result cites it

    def test_origin_head_names_the_default_branch_before_main(self):
        first = self.repo.git("rev-parse", "HEAD")
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.commit("main's entry")
        self.repo.git("checkout", "-q", "-b", "feat")
        self.assertEqual(self.report()[1], [])
        self.repo.git("update-ref", "refs/remotes/origin/trunk", first)
        self.repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        self.assertEqual(self.report()[1], ["No check: x: an instance"])

    def test_origin_main_comes_before_main_and_master_before_main(self):
        first = self.repo.git("rev-parse", "HEAD")
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.commit("main's entry")
        self.repo.git("checkout", "-q", "-b", "feat")
        for ref in ("refs/remotes/origin/master", "refs/remotes/origin/main"):
            with self.subTest(ref=ref):
                self.repo.git("update-ref", ref, first)
                self.assertEqual(self.report()[1], ["No check: x: an instance"])

    def test_master_is_a_default_branch_and_none_means_every_entry_is_new(self):
        self.repo.git("branch", "-m", "trunk")
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.commit("an entry")
        self.repo.git("checkout", "-q", "-b", "feat")
        self.assertEqual(self.report()[1], ["No check: x: an instance"])
        self.repo.git("branch", "master", "trunk")
        self.assertEqual(self.report()[1], [])

    def test_with_no_default_branch_a_branch_named_none_holds_no_old_entries(self):
        """no default branch: every entry is new, whatever a ref of any name (here `None`) holds"""
        self.repo.git("branch", "-m", "trunk")
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.commit("an entry")
        self.repo.git("branch", "None")
        self.assertEqual(self.report()[1], ["No check: x: an instance"])

    def test_on_the_default_branch_only_entries_head_does_not_hold_are_new(self):
        first = self.repo.git("rev-parse", "HEAD")
        self.repo.git("update-ref", "refs/remotes/origin/main", first)
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.commit("an entry on main, ahead of origin/main")
        self.entry("2026-01-02-y.toml", "No check: y: an instance")
        self.assertEqual(self.report()[1], ["No check: y: an instance"])
        self.repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.assertEqual(self.report()[1], ["No check: y: an instance"])  # origin/HEAD names it: the same

    def test_what_rule_line_writes_report_prints(self):
        self.assertEqual(record(self.repo, "--evidence", 'a "quoted"\\ path\x7f\x01', RESULTS[0]).returncode, 0)
        self.assertEqual(self.report()[1], [RESULTS[0]])

    def test_later_keys_are_kept_and_a_file_that_does_not_read_is_skipped_and_named(self):
        self.entry("2026-01-01-x.toml", "No check: x: an instance",
                   'second_example = ".ekit/mistakes/old.toml"\nresolved_by = "Rule added: r (x), from #9"\n')
        self.repo.write(f"{LOG}/2026-01-02-broken.toml", "result = not toml\n")
        self.repo.write(f"{LOG}/2026-01-03-no-result.toml", 'mistake = "m"\n')
        self.repo.write(f"{LOG}/notes.md", "not an entry\n")
        r, tail = self.report()
        self.assertEqual(tail, ["No check: x: an instance"])
        self.assertIn(f"ekit: skipped {self.repo.top}/{LOG}/2026-01-02-broken.toml: not a mistake-log entry", r.stderr)
        self.assertIn("2026-01-02-broken.toml: not a mistake-log entry", r.stderr)
        self.assertNotIn("no-result", r.stderr)

    def test_malformed_rounds_name_no_round_and_the_entry_still_counts(self):
        """report reads every entry's rounds, so one hand-edited value must not crash it, nor drop the entry's line"""
        self.repo.git("checkout", "-q", "-b", "feat")
        sha = self.repo.git("rev-parse", "HEAD")
        self.repo.write("app.txt", "v2\n")
        self.repo.commit("a fix\n\nround: review")
        self.entry("2026-01-01-x.toml", f"Mistake: {sha}: pushed early")
        for n, value in enumerate(("[1]", '[["x"]]', f'"{sha}"', "7")):
            self.repo.write(f"{LOG}/2026-01-02-bad{n}.toml", f'result = "No check: bad {n}: an instance"\nrounds = {value}\n')
        r, tail = self.report()
        self.assertEqual(r.returncode, 1, r.stderr)  # the round is in no entry's rounds
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(tail, [f"Mistake: {sha}: pushed early", *(f"No check: bad {n}: an instance" for n in range(4)),
                                f"Open mistake: {sha}: pushed early"])
        for n in range(4):
            self.assertRegex(r.stderr, rf"2026-01-02-bad{n}\.toml names no round: its `rounds` is no list of strings")

    def test_the_kits_own_reader_skips_text_that_no_output_can_print(self):
        self.repo.write(f"{LOG}/2026-01-01-x.toml", 'result = "No check: \\ud800: an instance"\n')
        for own in (False, True):
            with self.subTest(own=own), mock.patch.object(ekit, "tomllib", None if own else ekit.tomllib):
                r, tail = self.report()
                self.assertEqual(tail, [])
                self.assertIn("2026-01-01-x.toml: not a mistake-log entry", r.stderr)

    def test_a_folder_named_as_an_entry_is_skipped_and_named(self):
        self.repo.write(f"{LOG}/d.toml/x", "x\n")
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        r, tail = self.report()
        self.assertEqual(tail, ["No check: x: an instance"])
        self.assertIn(f"{LOG}/d.toml: not a mistake-log entry (", r.stderr)

    def test_entries_at_head_are_those_committed_and_a_skipped_one_says_so(self):
        self.entry("2026-01-01-x.toml", "No check: x: an instance")
        self.repo.write(f"{LOG}/2026-01-02-broken.toml", "result = not toml\n")
        self.entry("a\ttab.toml", "No check: tab: an instance")
        self.repo.commit("entries")
        self.entry("2026-01-01-x.toml", "No check: changed: an instance")
        self.entry("2026-01-03-new.toml", "No check: new: an instance")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            held = ekit.entries(self.repo.top, at_head=True)
        self.assertEqual({n: e["result"] for n, e in held.items()},
                         {"2026-01-01-x.toml": "No check: x: an instance", "a\ttab.toml": "No check: tab: an instance"})
        self.assertTrue(err.getvalue().startswith(f"ekit: skipped HEAD:{LOG}/2026-01-02-broken.toml: "), err.getvalue())

    def test_the_own_reader_and_tomllib_read_line_ends_and_escapes_alike(self):
        evidence = 'a "quoted"\\ path\x7f\x01\u2028'
        self.assertEqual(record(self.repo, "--evidence", evidence, RESULTS[0]).returncode, 0)
        [name] = self.repo.entries()
        with open(os.path.join(self.repo.top, LOG, name), "rb") as f:
            text = f.read()
        with open(os.path.join(self.repo.top, LOG, name), "wb") as f:
            f.write(text.replace(b"\n", b"\r\n") + b"\r\n")
        for own in (False, True):
            with self.subTest(own=own), mock.patch.object(ekit, "tomllib", None if own else ekit.tomllib):
                self.assertEqual(ekit.entries(self.repo.top)[name]["evidence"], evidence)

    def test_the_kits_own_reader_passes_over_a_comment_as_tomllib_does(self):
        self.repo.write(f"{LOG}/2026-01-01-x.toml", '  # by hand = yes\nresult = "No check: x: an instance"\n')
        self.assertEqual(self.report()[1], ["No check: x: an instance"])
        with mock.patch.object(ekit, "tomllib", None):
            self.assertEqual(self.report()[1], ["No check: x: an instance"])

    def test_without_tomllib_the_kits_own_reader_reads_what_rule_line_wrote(self):
        sha = self.repo.git("rev-parse", "HEAD")
        line = f"Mistake: {sha[:7]}: a = b, \"quoted\", \\ \u00e9"
        self.assertEqual(record(self.repo, "--evidence", "x\ny\x7f", "--round", sha, line).returncode, 0)
        self.entry("2026-01-01-x.toml", "No check: x: an instance",
                   'second_example = ".ekit/mistakes/old.toml"\n\n')
        with mock.patch.object(ekit, "tomllib", None):
            self.assertEqual(self.report()[1], ["No check: x: an instance", line,
                                                f"Open mistake: {sha[:7]}: a = b, \"quoted\", \\ \u00e9"])
            self.repo.write(f"{LOG}/2026-01-02-broken.toml", "result = not toml\n")
            r, tail = self.report()
        self.assertEqual(tail, ["No check: x: an instance", line, f"Open mistake: {sha[:7]}: a = b, \"quoted\", \\ \u00e9"])
        self.assertIn("2026-01-02-broken.toml: not a mistake-log entry", r.stderr)


    def test_without_tomllib_a_unicode_line_separator_in_a_field_keeps_the_entry(self):
        for sep in ("\u2028", "\u2029", "\x85"):
            with self.subTest(sep=repr(sep)):
                line = f"No check: x{ord(sep)}: an instance"
                with mock.patch.object(ekit, "tomllib", None):
                    self.assertEqual(record(self.repo, "--evidence", f"log 1{sep}log 2", "--mistake", f"a{sep}b",
                                            line).returncode, 0)
                    n = len(self.repo.entries())
                    r = record(self.repo, line)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn("already recorded", r.stderr)
                    self.assertEqual(len(self.repo.entries()), n)
                    r, tail = self.report()
                self.assertIn(line, tail)
                self.assertNotIn("skipped", r.stderr)

class MechReviewOnLogOnlyRanges(unittest.TestCase):
    """A PR that changes only mistake-log entry files gets no R1 or R2 entry from mech-review's python stack with ekit's
    own test paths (#219): an entry file is data, neither a test nor code needing one. A code change is the control."""

    def check(self, check, base, head):
        r = _kit.run_cli([check, "--repo", self.repo.top, "--base", base, "--head", head, "--stack", "python",
                          "--test-paths", "tests/**", "--test-paths", ".ekit/scenarios/**",
                          "--head-branch", "claude/work"])
        return json.loads(r.stdout)

    def test_an_entry_only_range_has_no_r1_or_r2_entry(self):
        self.repo = Repo(self)
        self.repo.write("pyproject.toml", "[project]\nname = 'app'\n")
        self.repo.write("app.py", "def f():\n    return 1\n")
        self.repo.write("tests/test_app.py", "import app\n\n\ndef test_f():\n    assert app.f() == 1\n")
        base = self.repo.commit("app")
        self.assertEqual(record(self.repo, "--round", base, "No check: x: a class: an instance").returncode, 0)
        self.assertEqual(record(self.repo, f"Not a mistake: {base}: the task's own bug").returncode, 0)
        log = self.repo.commit("mistakes: two entries")
        self.repo.write("app.py", "def f():\n    return 2\n")
        code = self.repo.commit("app: f gives 2")
        for check, head, want in (("r2", log, []), ("red", log, []), ("red", code, ["R1"])):
            with self.subTest(check=check, head=head):
                env = self.check(check, base, head)
                self.assertEqual([e["check"] for e in env["entries"] if e["check"] in ("R1", "R2")], want,
                                 env["entries"])


if __name__ == "__main__":
    unittest.main()
