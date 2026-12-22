"""Repeats become rules (#221): `ekit rule-line --seen` lists the mistake log's unresolved instance entries (`No check:`
lines naming an instance), `--second-example <entry>` cites one in a new entry, and a rule-making result citing it
writes `resolved_by` into it, so one instance never seeds two rules.

Everything runs in this process (`ekit.main(argv)`), as R3 needs (#35)."""
import os
import resource
import unittest
from unittest import mock

from test_mistake_log import LOG, TODAY, Repo, named, record, run

INSTANCE = "No check: a test relied on RecursionError: a class: an instance"


def seen(repo):
    return run("rule-line", "--repo", repo.top, "--seen")


class Seen(unittest.TestCase):
    """--seen prints `<path>: <result>` per unresolved instance entry in the working tree's log, by file name."""

    def setUp(self):
        self.repo = Repo(self)

    def test_it_lists_the_unresolved_instance_entries_and_nothing_else(self):
        sha = self.repo.git("rev-parse", "HEAD")
        for line in (INSTANCE, "No check: b: decidable: it needs judgment", "Rule added: c (co-change), from #1",
                     f"Not a mistake: {sha}: an instance of a task bug", "No check: d: A Class: An Instance"):
            self.assertEqual(record(self.repo, line).returncode, 0)
        self.repo.write(f"{LOG}/{TODAY}-old.toml", 'result = "No check: e: a class: an instance"\n'
                                                   'resolved_by = "Rule added: e (co-change), from #2"\n')
        r = seen(self.repo)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, f"{LOG}/{named('no-check-a-test-relied-on', INSTANCE)}: {INSTANCE}\n"
                                   f"{LOG}/{named('no-check-d-a-class-an', 'No check: d: A Class: An Instance')}: "
                                   "No check: d: A Class: An Instance\n")

    def test_entries_merged_on_the_default_branch_are_listed_with_the_branchs_own(self):
        self.repo.write(f"{LOG}/2026-01-02-past.toml", 'result = "No check: past: a class: an instance"\n')
        self.repo.commit("a past session's entry")
        self.repo.git("checkout", "-qb", "work")
        self.assertEqual(record(self.repo, INSTANCE).returncode, 0)
        self.assertEqual(seen(self.repo).stdout.splitlines(),
                         [f"{LOG}/2026-01-02-past.toml: No check: past: a class: an instance",
                          f"{LOG}/{named('no-check-a-test-relied-on', INSTANCE, 'work')}: {INSTANCE}"])

    def test_an_empty_log_lists_nothing_and_passes(self):
        r = seen(self.repo)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_seen_with_a_line_is_refused(self):
        r = run("rule-line", "--repo", self.repo.top, "--seen", INSTANCE)
        self.assertEqual(r.returncode, 2)
        self.assertIn("[ekit] Next:", r.stderr)
        self.assertEqual(self.repo.entries(), [])


class SecondExample(unittest.TestCase):
    """--second-example cites an unresolved instance entry; a rule-making result resolves it."""

    def setUp(self):
        self.repo = Repo(self)
        self.assertEqual(record(self.repo, INSTANCE).returncode, 0)
        [self.cited] = self.repo.entries()
        self.path = f"{LOG}/{self.cited}"
        self.before = self.repo.read(self.cited)

    def cite(self, line, path=None):
        return record(self.repo, "--second-example", path or self.path, line)

    def new(self):
        [name] = [n for n in self.repo.entries() if n != self.cited]
        return self.repo.read(name)

    def test_a_rule_making_result_records_the_citation_and_resolves_the_cited_entry(self):
        for line in ("Rule added: no-recursion-limit (ruff banned-api), from 4e1a9c2",
                     "Made impossible: a test relied on RecursionError: the parser has its own depth limit"):
            with self.subTest(line=line):
                self.repo.write(f"{LOG}/{self.cited}", self.before)
                for n in self.repo.entries():
                    if n != self.cited:
                        os.remove(os.path.join(self.repo.top, LOG, n))
                r = self.cite(line)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f'second_example = "{self.path}"\n', self.new())
                self.assertEqual(self.repo.read(self.cited), self.before + f"resolved_by = {_q(line)}\n")
                self.assertEqual(seen(self.repo).stdout, "")

    def test_a_result_that_makes_no_rule_records_the_citation_and_leaves_the_entry_open(self):
        for line in ("No check: a test relied on RecursionError: visible at check time: only on one runner",
                     "Rule promoted: x to fail, after #3 and #4"):
            with self.subTest(line=line):
                for n in self.repo.entries():
                    if n != self.cited:
                        os.remove(os.path.join(self.repo.top, LOG, n))
                r = self.cite(line)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f'second_example = "{self.path}"\n', self.new())
                self.assertEqual(self.repo.read(self.cited), self.before)
                self.assertEqual(seen(self.repo).stdout, f"{self.path}: {INSTANCE}\n")

    def test_a_missing_non_instance_or_resolved_entry_is_refused(self):
        self.assertEqual(record(self.repo, "No check: b: decidable: it needs judgment").returncode, 0)
        other = f"{LOG}/{named('no-check-b-decidable-it-needs', 'No check: b: decidable: it needs judgment')}"
        self.assertIn(os.path.basename(other), self.repo.entries())
        self.repo.write(f"{LOG}/{TODAY}-done.toml", 'result = "No check: e: a class: an instance"\n'
                                                    'resolved_by = "Rule added: e (co-change), from #2"\n')
        held = self.repo.entries()
        for path in (f"{LOG}/{TODAY}-no-such.toml", other, f"{LOG}/{TODAY}-done.toml", "app.txt", self.cited,
                     os.path.join(os.path.dirname(self.repo.top), "elsewhere.toml")):
            with self.subTest(path=path):
                r = self.cite("Rule added: no-recursion-limit (ruff banned-api), from 4e1a9c2", path)
                self.assertEqual(r.returncode, 2)
                self.assertIn(f"ekit: nothing recorded, `{path}` is no unresolved instance entry of {LOG} in rule-line's "
                              "form (strings and lists of strings)\n", r.stderr)
                self.assertRegex(r.stderr, r"\[ekit\] Next: cite an entry `.*--seen` lists, as it prints it; none of the "
                                           r"same mistake: record the line without `--second-example`\.\n")
                self.assertEqual(self.repo.entries(), held)
                self.assertEqual(self.repo.read(self.cited), self.before)

    def test_any_form_of_the_entrys_path_is_kept_as_seen_prints_it(self):
        line = "No check: a test relied on RecursionError: visible at check time: only on one runner"
        self.repo.write(f"{LOG}/{self.cited}", self.before + 'Seen_By-2 = "retro"\n')  # a bare key of every kind
        for path in (f"./{self.path}", os.path.join(self.repo.top, LOG, self.cited), f"{LOG}/../mistakes/{self.cited}",
                     f"  {self.path} "):
            with self.subTest(path=path):
                for n in self.repo.entries():
                    if n != self.cited:
                        os.remove(os.path.join(self.repo.top, LOG, n))
                r = self.cite(line, path)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f'second_example = "{self.path}"\n', self.new())

    def test_an_absolute_path_through_a_linked_folder_is_the_entrys(self):
        link = os.path.join(os.path.dirname(self.repo.top), "link")
        os.symlink(self.repo.top, link)
        r = self.cite("Rule added: r (co-change), from #2", os.path.join(link, LOG, self.cited))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'second_example = "{self.path}"\n', self.new())

    def test_a_cited_entry_that_cannot_be_written_leaves_no_new_entry(self):
        """so the same call again still resolves the citation: with the new entry left, it would say already recorded; with
        the cited one cut short, it would find no such entry"""
        line, before = "Rule added: r (co-change), from #2", self.before + f'note = "{"x" * 5000}"\n'
        self.repo.write(f"{LOG}/{self.cited}", before)
        limits = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (3000, limits[1]))  # as a full disk: the new entry fits, the cited not
        try:
            r = self.cite(line)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, limits)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn(f"cannot write {self.repo.top}/{LOG}/{self.cited}", r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.repo.top, LOG)), [self.cited])
        self.assertEqual(self.repo.read(self.cited), before)
        with mock.patch("os.replace", side_effect=PermissionError(13, "Permission denied", "x")):
            self.assertEqual(self.cite(line).returncode, 3)
        self.assertEqual(os.listdir(os.path.join(self.repo.top, LOG)), [self.cited])
        self.assertEqual(self.cite(line).returncode, 0)
        self.assertIn("resolved_by", self.repo.read(self.cited))

    def test_a_file_left_or_linked_where_the_text_is_written_first_is_replaced(self):
        outside, new = os.path.join(os.path.dirname(self.repo.top), "outside"), os.path.join(self.repo.top, self.path + ".new")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("kept")
        for at, line in (("left", "Rule added: r (co-change), from #2"), ("linked", "Rule added: s (co-change), from #2")):
            with self.subTest(at=at):
                self.repo.write(self.path, self.before)
                os.symlink(outside, new) if at == "linked" else self.repo.write(self.path + ".new", "cut sh")
                self.assertEqual(self.cite(line).returncode, 0)
                self.assertFalse(os.path.lexists(new) or os.path.islink(new[:-len(".new")]))
                self.assertEqual(self.repo.read(self.cited), self.before + f"resolved_by = {_q(line)}\n")
        with open(outside, encoding="utf-8") as f:
            self.assertEqual(f.read(), "kept")

    def test_a_symlinked_entry_is_not_listed_and_citing_it_writes_nothing_through_it(self):
        outside = os.path.join(os.path.dirname(self.repo.top), "outside.toml")
        text = 'result = "No check: outside: a class: an instance"\n'
        with open(outside, "w", encoding="utf-8") as f:
            f.write(text)
        os.symlink(outside, os.path.join(self.repo.top, LOG, "2026-01-01-link.toml"))
        self.assertEqual(seen(self.repo).stdout, f"{self.path}: {INSTANCE}\n")
        r = self.cite("Rule added: r (co-change), from #2", f"{LOG}/2026-01-01-link.toml")
        self.assertEqual(r.returncode, 2, r.stderr)
        with open(outside, encoding="utf-8") as f:
            self.assertEqual(f.read(), text)

    def test_an_entry_rule_line_cannot_write_back_is_refused_and_nothing_changes(self):
        """a hand-edited entry TOML reads (a date value, a table) but toml_value cannot write: refused before any write"""
        for name, text in (("dated.toml", 'result = "No check: z: a class: an instance"\ndate = 2026-11-02\n'),
                           ("table.toml", 'result = "No check: z: a class: an instance"\n\n[meta]\nby = "retro"\n'),
                           ("quoted.toml", 'result = "No check: z: a class: an instance"\n"seen by" = "retro"\n')):
            with self.subTest(entry=name):
                self.repo.write(f"{LOG}/{name}", text)
                held = self.repo.entries()
                r = self.cite("Rule added: r (co-change), from #2", f"{LOG}/{name}")
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertIn(f"`{LOG}/{name}`", r.stderr)
                self.assertRegex(r.stderr, r"\[ekit\] Next: .*--seen")
                self.assertEqual(self.repo.entries(), held)
                self.assertEqual(self.repo.read(name), text)

    def test_the_same_cited_line_twice_is_kept_once(self):
        line = "Rule added: no-recursion-limit (ruff banned-api), from 4e1a9c2"
        self.assertEqual(self.cite(line).returncode, 0)
        r = self.cite(line)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already recorded", r.stderr)
        self.assertEqual(len(self.repo.entries()), 2)


def _q(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


if __name__ == "__main__":
    unittest.main()
