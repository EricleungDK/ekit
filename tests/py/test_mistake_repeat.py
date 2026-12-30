"""Repeats become rules (#221): `ekit rule-line --seen` lists every past mistake of the log a repeat may match (each
unresolved `No check:` line, whatever stopped it, and each `Mistake:` round line no result's rounds name),
`--second-example <entry>` cites one in a new entry, and a rule-making result citing it writes `resolved_by` into it,
so one past mistake never seeds two rules.

Everything runs in this process (`ekit.main(argv)`), as R3 needs (#35)."""
import os
import resource
import unittest
from unittest import mock

from test_mistake_log import LOG, TODAY, Repo, ekit, named, record, run

INSTANCE = "No check: a test relied on RecursionError: a class: an instance"


def seen(repo):
    return run("rule-line", "--repo", repo.top, "--seen")


class Seen(unittest.TestCase):
    """--seen prints `<path>: <result>` per past mistake a repeat may match in the working tree's log, by file name."""

    def setUp(self):
        self.repo = Repo(self)

    def test_it_lists_the_unresolved_no_check_entries_and_nothing_else(self):
        sha = self.repo.git("rev-parse", "HEAD")
        b = "No check: b: decidable: it needs judgment"
        for line in (INSTANCE, b, "Rule added: c (co-change), from #1",
                     f"Not a mistake: {sha}: an instance of a task bug", "No check: d: A Class: An Instance"):
            self.assertEqual(record(self.repo, line).returncode, 0)
        self.repo.write(f"{LOG}/{TODAY}-old.toml", 'result = "No check: e: a class: an instance"\n'
                                                   'resolved_by = "Rule added: e (co-change), from #2"\n')
        r = seen(self.repo)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, f"{LOG}/{named('no-check-a-test-relied-on', INSTANCE)}: {INSTANCE}\n"
                                   f"{LOG}/{named('no-check-b-decidable-it-needs', b)}: {b}\n"
                                   f"{LOG}/{named('no-check-d-a-class-an', 'No check: d: A Class: An Instance')}: "
                                   "No check: d: A Class: An Instance\n")

    def test_every_open_mistake_and_every_unresolved_no_check_is_listed_whatever_its_reason(self):
        """a repeat may match any past mistake: a `No check:` closed for any reason, or a `Mistake:` round line no
        result's rounds cite yet; never a `Not a mistake:`, a resolved entry, or a result that made a check"""
        fixes = []
        for n in "123":
            self.repo.write("app.txt", n)
            fixes.append(self.repo.commit(f"fix {n}"))
        one, two, three = fixes
        held = {"01-instance": INSTANCE,
                "02-decidable": "No check: b: decidable: it needs judgment",
                "03-class": "No check: c: a class: no second example",
                "04-visible": "No check: d: visible at check time: only on one runner",
                "05-upkeep": "No check: e: worth its upkeep: R3 of ci-local already fails on it",
                "06-env": "No check: f: environment: ci-local runs what CI runs",
                "07-rule": "Rule added: g (co-change), from #1",
                "08-made": "Made impossible: h: the list is derived",
                "09-envfix": "Environment fix: i: macOS CI",
                "10-promoted": "Rule promoted: j to fail, after #3 and #4",
                "11-removed": "Rule removed: k, misfired on #5",
                "12-not": f"Not a mistake: {one}: a reviewer's remark",
                "13-open": f"Mistake: {one[:8]}: pushed before running the local check",
                "14-cited": f"Mistake: {two}: pushed a skip mark",
                "15-short": f"Mistake: {three[:7]}: an entry written by hand, no rounds"}
        rounds = {"12-not": [one], "13-open": [one], "14-cited": [two], "05-upkeep": [two, three]}
        for name, line in held.items():
            self.repo.write(f"{LOG}/{name}.toml", f"result = {_q(line)}\n"
                            + (f"rounds = {ekit.toml_value(rounds[name])}\n" if name in rounds else ""))
        self.repo.write(f"{LOG}/16-resolved.toml", 'result = "No check: l: worth its upkeep: CI catches it"\n'
                                                  'resolved_by = "Rule added: l (pre-push), from #6"\n')
        self.repo.write(f"{LOG}/17-resolved.toml", f'result = "Mistake: {one}: again"\n'
                                                  'resolved_by = "Rule added: m (pre-push), from #7"\n')
        r = seen(self.repo)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.splitlines(), [f"{LOG}/{n}.toml: {held[n]}" for n in
                                                 ("01-instance", "02-decidable", "03-class", "04-visible", "05-upkeep",
                                                  "06-env", "13-open")])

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


    def test_a_mistakes_short_sha_is_its_full_round_and_no_other_commit_sharing_the_prefix(self):
        """a `Mistake:` line's sha, in any case, stands for the full commit its rounds name: a result citing that commit
        closes it; a result citing another commit that only shares the short prefix does not"""
        mine, other = "abcd1234" + "1" * 32, "abcd1234" + "2" * 32
        for case, short, rounds in (("lower", "abcd1234", f'rounds = ["{mine}"]\n'),
                                    ("upper", "ABCD1234", f'rounds = ["{mine}"]\n'), ("upper, no rounds", "ABCD1234", "")):
            for cites, listed in ((mine, False), (other, bool(rounds))):
                with self.subTest(case=case, cites=cites[8:12]):
                    for n in self.repo.entries():
                        os.remove(os.path.join(self.repo.top, LOG, n))
                    line = f"Mistake: {short}: pushed before the local suite"
                    self.repo.write(f"{LOG}/{TODAY}-mis.toml", f'result = "{line}"\n' + rounds)
                    self.repo.write(f"{LOG}/{TODAY}-fix.toml", 'result = "No check: x: decidable: judgment"\n'
                                                               f'rounds = ["{cites}"]\n')
                    out = seen(self.repo).stdout
                    self.assertEqual(f"{LOG}/{TODAY}-mis.toml: {line}\n" in out, listed, out)


class SecondExample(unittest.TestCase):
    """--second-example cites an entry --seen lists; a rule-making result resolves it."""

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
                listed = {f"{self.path}: {INSTANCE}"} | ({f"{LOG}/{n}: {line}" for n in self.repo.entries()
                                                         if n != self.cited} if line.startswith("No check: ") else set())
                self.assertEqual(seen(self.repo).stdout, "".join(f"{x}\n" for x in sorted(listed)))

    def test_any_entry_seen_lists_is_cited_and_a_rule_resolves_it(self):
        """a `No check:` closed for any reason, or an open `Mistake:` line, is a repeat's second example"""
        past_fix = self.repo.git("rev-parse", "HEAD")
        self.repo.write("app.txt", "v2\n")
        fix = self.repo.commit("the repeat's fix")
        for n, past in enumerate(("No check: b: decidable: it needs judgment",
                                  "No check: c: worth its upkeep: R3 of ci-local already fails on it",
                                  "No check: d: environment: ci-local runs what CI runs",
                                  f"Mistake: {past_fix}: pushed before running the local check")):
            for line in (f"Rule added: r{n} (.ekit/pre-push.toml), from {fix[:7]}", f"Made impossible: m{n}: one command"):
                with self.subTest(past=past, line=line):
                    for n in self.repo.entries():
                        os.remove(os.path.join(self.repo.top, LOG, n))
                    self.assertEqual(record(self.repo, past).returncode, 0)
                    [name] = self.repo.entries()
                    path, before = f"{LOG}/{name}", self.repo.read(name)
                    self.assertEqual(seen(self.repo).stdout, f"{path}: {past}\n")
                    r = record(self.repo, "--second-example", path, line)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    [new] = [n for n in self.repo.entries() if n != name]
                    self.assertIn(f'second_example = "{path}"\n', self.repo.read(new))
                    self.assertEqual(self.repo.read(name), before + f"resolved_by = {_q(line)}\n")
                    self.assertEqual(seen(self.repo).stdout, "")

    def test_the_mistake_being_handled_is_not_its_own_second_example(self):
        """the entry of this mistake's own round (its Mistake: line, or an entry naming that round) is no repeat of it:
        cited, the mistake would pass question 2 alone"""
        self.repo.write("app.txt", "v2\n")
        sha = self.repo.commit("fix x")

        def refused(path, *words):
            held, texts = self.repo.entries(), {n: self.repo.read(n) for n in self.repo.entries()}
            r = record(self.repo, "--second-example", path, *words)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn(f"ekit: nothing recorded, `{path}` is the entry of this mistake's own round", r.stderr)
            self.assertIn("[ekit] Next: cite a past entry of the same mistake from another round", r.stderr)
            self.assertEqual(self.repo.entries(), held)
            self.assertEqual({n: self.repo.read(n) for n in held}, texts)

        self.assertEqual(record(self.repo, f"Mistake: {sha[:8]}: pushed without running the local suite").returncode, 0)
        [mis] = [f"{LOG}/{n}" for n in self.repo.entries() if n != self.cited]
        for words in ([f"Rule added: local-suite (.ekit/pre-push.toml), from {sha[:7]}"],
                      ["--round", sha, "Made impossible: x: one command"],
                      ["Rule added: local-suite (.ekit/pre-push.toml), from " + sha]):
            with self.subTest(path=mis, words=words):
                refused(mis, *words)
        os.remove(os.path.join(self.repo.top, mis))
        self.assertEqual(record(self.repo, "--round", sha, "No check: y: decidable: it needs judgment").returncode, 0)
        [nocheck] = [f"{LOG}/{n}" for n in self.repo.entries() if n != self.cited]
        with self.subTest(path=nocheck):
            refused(nocheck, "--round", sha[:10], "Rule added: s (x), from #9")
        os.remove(os.path.join(self.repo.top, nocheck))
        upper = f"{LOG}/{TODAY}-upper.toml"  # a hand-written line, no rounds: its own sha, in any case, is its round
        self.repo.write(upper, f'result = "Mistake: {sha[:8].upper()}: pushed without running the suite"\n')
        with self.subTest(path=upper):
            refused(upper, f"Rule added: local-suite (.ekit/pre-push.toml), from {sha[:7]}")

    def test_a_missing_not_a_mistake_or_resolved_entry_is_refused(self):
        sha = self.repo.git("rev-parse", "HEAD")
        self.assertEqual(record(self.repo, f"Not a mistake: {sha}: a reviewer's remark").returncode, 0)
        [other] = [f"{LOG}/{n}" for n in self.repo.entries() if n != self.cited]
        self.assertIn(os.path.basename(other), self.repo.entries())
        self.repo.write(f"{LOG}/{TODAY}-done.toml", 'result = "No check: e: a class: an instance"\n'
                                                    'resolved_by = "Rule added: e (co-change), from #2"\n')
        held = self.repo.entries()
        for path in (f"{LOG}/{TODAY}-no-such.toml", other, f"{LOG}/{TODAY}-done.toml", "app.txt", self.cited,
                     os.path.join(os.path.dirname(self.repo.top), "elsewhere.toml")):
            with self.subTest(path=path):
                r = self.cite("Rule added: no-recursion-limit (ruff banned-api), from 4e1a9c2", path)
                self.assertEqual(r.returncode, 2)
                self.assertIn(f"ekit: nothing recorded, `{path}` is no entry of {LOG} that --seen lists, in rule-line's "
                              "form (strings and lists of strings)\n", r.stderr)
                self.assertRegex(r.stderr, r"\[ekit\] Next: cite an entry `.*--seen` lists, as it prints it; none of the "
                                           r"same mistake: record the line without `--second-example`\.\n")
                self.assertEqual(self.repo.entries(), held)
                self.assertEqual(self.repo.read(self.cited), self.before)

    def test_a_result_a_closed_or_cited_mistake_or_an_empty_value_is_refused(self):
        """a result that made a check, a `Mistake:` line resolved or named by a result's rounds: --seen lists none"""
        sha = self.repo.git("rev-parse", "HEAD")
        for name, text in (("rule", 'result = "Rule added: e (co-change), from #2"\n'),
                           ("closed", f'result = "Mistake: {sha}: pushed early"\n'
                                      'resolved_by = "Rule added: f (x), from #3"\n'),
                           ("cited", f'result = "Mistake: {sha[:7]}: pushed early"\n'),
                           ("cites", f'result = "Environment fix: pushed early: ci-local"\nrounds = ["{sha}"]\n')):
            self.repo.write(f"{LOG}/{TODAY}-{name}.toml", text)
        self.assertEqual(seen(self.repo).stdout, f"{self.path}: {INSTANCE}\n")
        held = self.repo.entries()
        for path in (*(f"{LOG}/{TODAY}-{n}.toml" for n in ("rule", "closed", "cited", "cites")), ""):
            with self.subTest(path=path):
                r = record(self.repo, "--second-example", path, "Rule added: r (ruff banned-api), from 4e1a9c2")
                self.assertEqual(r.returncode, 2)
                self.assertIn(f"ekit: nothing recorded, `{path}` is no entry of {LOG} that --seen lists", r.stderr)
                self.assertIn("[ekit] Next: cite an entry", r.stderr)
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
