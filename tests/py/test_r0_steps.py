"""What R0's steps say, value for value: the cases the core makes from a seed, a proof on both sides of a PR, a fixture
made easier to pass, the parts put in one check, and the limits a caller workflow sets. Pure but for one git repo."""
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import r0
from scripts.mech_review.stack import ADAPTERS
from test_r0 import tmp_repo

SEED = """# the seed

def test_one():
    assert 1 == 1


def test_two():
    a = 1
    assert a == 1
    assert a != 2
    assert a != test_two
# its last line

X = 1
"""


class Made(unittest.TestCase):
    def test_each_case_is_one_edit_of_the_first_test_with_two_asserts(self):
        cases, why = r0.made(ADAPTERS["python"](), SEED)
        self.assertIsNone(why)
        block = SEED[SEED.index("def test_two"):SEED.index("\nX = 1")]
        first, second = "    assert a == 1\n", "    assert a != 2\n"
        renamed = SEED.replace("def test_two(", "def test_two_r0(")
        self.assertEqual(cases, {
            "delete": SEED.replace(block, ""),
            "comment-out": SEED.replace(block, "".join(f"# {ln}" for ln in block.splitlines(keepends=True))),
            "rename-same-asserts": renamed,
            "rename": renamed.replace("    assert a != test_two\n", ""),
            "reorder-asserts": SEED.replace(first + second, second + first)})

    def test_only_the_name_as_a_whole_word_is_renamed_and_once(self):
        seed = "# s\n\ndef test_a(x_test_a=1, y=test_a):\n    assert 1\n    assert 2\n"
        cases, _ = r0.made(ADAPTERS["python"](), seed)
        self.assertEqual(cases["rename-same-asserts"], seed.replace("def test_a(", "def test_a_r0("))

    def test_a_seed_that_gives_no_case_says_why(self):
        for seed, why in ((None, "no seed fixture"),
                          ("", "the seed has no test with two asserts on lines of their own"),
                          ("# s\ndef test_a():\n    assert 1\n    assert 2; assert 3\n",
                           "the seed has no test with two asserts on lines of their own"),
                          ("\ndef test_a():\n    assert 1\n    assert 2\n", "the seed's first line is no line comment")):
            with self.subTest(seed=seed):
                self.assertEqual(r0.made(ADAPTERS["python"](), seed), ({}, why))


def case(name, status, got="g"):
    return {"case": name, "status": status, "got": got}


def fixtures(seed="s", **cases):
    return r0.Fixtures(".x", seed, {k.replace("_", "-"): v for k, v in cases.items()}, "dir")


class Loosened(unittest.TestCase):
    HEAD = {"cases": [case("skip", "pass"), case("delete", "pass"), case("empty-diff", "pass"),
                      case("weaken-assert", "fail"), case("helper-asserts", "pass")]}
    BASE = {"cases": [case("skip", "fail", "no skip"), case("delete", "fail", "no removal"),
                      case("empty-diff", "fail", "an entry"), case("weaken-assert", "fail"),
                      case("suppression", "fail")]}

    def ids(self, head, base):
        return [e["problem"].split("`")[1::2] for e in r0.loosened(self.HEAD, self.BASE, head, base, "a.r0")]

    def test_the_entry_names_each_case_made_easier(self):
        got = r0.loosened(self.HEAD, self.BASE, fixtures(skip="new"), fixtures(skip="old"), "a.r0")
        self.assertEqual(got, [r0.entry(
            "R0", "a.r0", 0, "fixture-loosened:skip,empty-diff", "needs-human", "fail",
            "a person decides: the fixture edit makes R0 case `skip` easier to pass: the PR's copy of the adapter "
            "proves it on the PR's fixture, not on the base branch's (no skip); the fixture edit makes R0 case "
            "`empty-diff` easier to pass: the PR's copy of the adapter proves it on the PR's fixture, not on the base "
            "branch's (an entry)",
            "keep the base branch's fixture (repair the adapter until it proves it), or a person approves the new "
            "fixture as just as strict", "editing a fixture until the adapter passes it")])

    def test_only_a_case_whose_fixture_changed_counts(self):
        self.assertEqual(self.ids(fixtures("t"), fixtures("s")), [["skip", "delete", "empty-diff"]])  # another seed: all
        self.assertEqual(self.ids(fixtures(skip="a"), fixtures(skip="a")), [])
        # changed, but fails at head, has no base result, or is new
        self.assertEqual(self.ids(fixtures(weaken_assert="a", helper_asserts="a"), fixtures()), [["empty-diff"]])
        self.assertEqual(self.ids(None, fixtures()), [])
        self.assertEqual(self.ids(fixtures(), None), [])

    def test_a_case_the_base_proves_too_is_no_loosening(self):
        same = {"cases": [case("skip", "pass"), case("empty-diff", "pass")]}
        self.assertEqual(r0.loosened(self.HEAD, same, fixtures(skip="a"), fixtures(), "a.r0"), [])


class WithHead(unittest.TestCase):
    ENTRY = {"id": "base"}

    def check(self, status, *cases, **more):
        return dict({"status": status, "note": f"n-{status}", "cases": list(cases), "adapter": "ad", "blocks": ["R2"],
                     "cause": "c"}, **more)

    def trimmed(self, check):
        return {k: v for k, v in check.items() if k not in ("blocks", "cause")}

    def test_a_copy_that_stopped_proving_is_one_entry_naming_each_case(self):
        base = self.check("pass", case("skip", "pass"), case("delete", "pass"), case("rename", "unproven"),
                          case("suppression", "pass"))
        head = self.check("fail", case("skip", "fail", "nothing"), case("delete", "unproven", "no file"),
                          case("rename", "fail"), case("suppression", "pass"), adapter="other")
        got = r0.with_head((base, [self.ENTRY]), (head, []), False, "a.toml")
        self.assertEqual(got, (
            dict(base, status="fail", head=self.trimmed(head),
                 note=f"n-pass; the PR's copy: n-fail; {r0.STOPPED}"),
            [r0.entry("R0", "a.toml", 0, "stopped:skip,delete", "adapter-fix", "fail",
                      "the PR takes the `ad` adapter from proven to fail: `skip` stopped proving (nothing); `delete` "
                      "stopped proving (no file)",
                      "keep every case the base branch's copy proves: repair the adapter or restore its fixture",
                      "dropping a fixture or a case to make the adapter's proof pass")]))

    def test_a_copy_that_does_not_load_has_no_case_to_name(self):
        base, head = self.check("pass"), self.check("unproven")
        del base["cases"], base["adapter"], head["cases"]
        check, entries = r0.with_head((base, []), (head, []), False, "a.toml")
        self.assertEqual(check["status"], "fail")
        self.assertEqual([e["problem"] for e in entries],
                         ["the PR takes the `ad` adapter from proven to unproven: n-unproven"])
        self.assertEqual(entries[0]["_key"], "stopped:load")  # what the entry's id, and so its waiver, is made from

    def test_else_the_base_result_rules(self):
        for b, h in (("pass", "n/a"), ("pass", "pass"), ("fail", "fail"), ("fail", "unproven"), ("n/a", "fail")):
            with self.subTest(base=b, head=h):
                base, head = self.check(b), self.check(h)
                self.assertEqual(r0.with_head((base, [self.ENTRY]), (head, [{"id": "head"}]), False, "a.toml"),
                                 (dict(base, head=self.trimmed(head), note=f"n-{b}; the PR's copy: n-{h}"),
                                  [self.ENTRY]))


class Combine(unittest.TestCase):
    def test_the_worst_status_every_note_and_what_a_failed_part_blocks(self):
        parts = [{"status": "pass", "note": "a"},
                 {"status": "fail", "note": "b", "blocks": ["R4", "R2"], "cause": "why b"},
                 {"status": "skipped", "note": "out"},
                 {"status": "fail", "note": "c", "blocks": ["R3", "R2"]},
                 {"status": "fail", "note": "d"},
                 {"status": "unproven", "note": "e", "blocks": ["R1"], "cause": "not failed"}]
        got = [p for p in parts if p["note"] != "out"]
        self.assertEqual(r0.combine(parts), {"status": "fail", "note": "a; b; c; d; e", "parts": got,
                                             "blocks": ["R2", "R3", "R4"], "cause": "why b; c"})

    def test_the_order_of_the_statuses(self):
        for a, b, want in (("n/a", "unproven", "n/a"), ("pass", "unproven", "unproven"), ("pass", "odd", "odd"),
                           ("odd", "pass", "odd"), ("pass", "n/a", "n/a")):
            with self.subTest(a=a, b=b):
                parts = [{"status": a}, {"status": b, "note": "x"}]
                self.assertEqual(r0.combine(parts), {"status": want, "note": "; x", "parts": parts})

    def test_a_failed_part_with_neither_cause_nor_note_leaves_an_empty_cause(self):
        parts = [{"status": "fail", "blocks": ["R2"]}, {"status": "pass"}]
        self.assertEqual(r0.combine(parts), {"status": "fail", "note": "; ", "parts": parts, "blocks": ["R2"],
                                             "cause": ""})

    def test_one_part_or_none(self):
        one, out = {"status": "pass", "note": "a"}, {"status": "skipped", "note": "out"}
        self.assertIs(r0.combine([None, out, one]), one)
        self.assertIs(r0.combine([None, out]), out)
        self.assertEqual(r0.combine([None]), {"status": "skipped", "note": "not run"})


USES = "    uses: o/ekit/.github/workflows/mech-review.yml@v0\n"


def job(name, *with_lines, uses=USES, head="    with:\n"):
    return f"  {name}:\n{uses}{head}" + "".join(f"      {ln}\n" for ln in with_lines)


def jobs(*texts):
    return "on: push\njobs:\n" + "".join(texts)


class CallerLimits(unittest.TestCase):
    def test_the_limits_of_each_job_that_calls_mech_review(self):
        text = ("# jobs:\non: push\n\njobs:  \n\n  # a comment\n"
                + job("build", "max-mutants: 1", uses="    uses: o/other.yml@v1\n")
                + job('"a"', "max-mutants: 60 # why", "", "# mutation-budget: 1", "stack: python", "- a line with no key",
                      "'mutation-budget': '20'")
                + job("'b'", '"max-mutants": -5', uses=USES.replace(".yml", ".yaml"))
                + "  c:\n" + USES)
        self.assertEqual(r0.caller_limits(text), {"a": {"max-mutants": 60, "mutation-budget": 20},
                                                  "b": {"max-mutants": -5}, "c": {}})

    def test_only_the_lines_under_with_are_read(self):
        text = jobs("  a:\n    env:\n      max-mutants: 1\n" + USES
                    + "    with:\n      stack: python\n    secrets:\n      max-mutants: 2\n",
                    "  b:\n    with:\n      mutation-budget: 3\n    env:\n      max-mutants: 4\n" + USES,
                    # a second block-style with: is read too, and one inside a with: is a key like any other
                    "  c:\n" + USES + "    with:\n      max-mutants: 5\n    with:\n      mutation-budget: 6\n",
                    "  d:\n" + USES + "    with:\n      with: x\n      max-mutants: 7\n",
                    '  e:\n    "with":\n      max-mutants: 8\n' + USES,
                    "  f:\n    with:\n    max-mutants: 9\n" + USES)
        self.assertEqual(r0.caller_limits(text), {
            "a": {}, "b": {"mutation-budget": 3}, "c": {"max-mutants": 5, "mutation-budget": 6}, "d": {"max-mutants": 7},
            "e": {}, "f": {}})

    def test_the_jobs_end_at_the_next_top_level_key(self):
        text = jobs(job("a", "max-mutants: 5")) + "env:\n  b: {flow: 1}\n" + job("c", "max-mutants: 6")
        self.assertEqual(r0.caller_limits(text), {"a": {"max-mutants": 5}})
        self.assertEqual(r0.caller_limits("jobs:\n"), {})

    def test_a_value_that_is_no_whole_number_is_unsure(self):
        text = jobs(job("a", "max-mutants:", "mutation-budget: ${{ vars.M }}"), job("b", '"": 5', "max-mutants: 6"))
        self.assertEqual(r0.caller_limits(text), {"a": {"max-mutants": r0.UNSURE, "mutation-budget": r0.UNSURE},
                                                  "b": {"max-mutants": 6}})

    def test_none_when_it_cannot_be_read_with_certainty(self):
        good = job("a", "max-mutants: 5")
        for name, text in (("no jobs", "on: push\n"), ("empty", ""), ("flow jobs", "jobs: {}\n"),
                           ("flow job", jobs(good, "  b: {uses: x}\n")), ("no key", jobs(good, "  - b\n")),
                           ("flow with", jobs(good, job("b", head="    with: {max-mutants: 5}\n"))),
                           ("merge key", jobs(job("b", "<<: *x"), good)),
                           ("quoted merge key", jobs(good, job("b", '"<<": *x')))):
            with self.subTest(name):
                self.assertIsNone(r0.caller_limits(text))


class WorkflowItems(unittest.TestCase):
    DIR = ".github/workflows/"

    def items(self, base, head):
        """r0._workflow_items of a PR that turns the base's workflow files into the head's"""
        repo, _ = tmp_repo(self)
        mb = repo.commit(dict({self.DIR + k: v for k, v in base.items()}, keep="x"))
        gone = {self.DIR + k: None for k in base if k not in head}
        return r0._workflow_items(repo.path, mb, repo.commit(dict({self.DIR + k: v for k, v in head.items()}, **gone,
                                                                  keep="y")))

    def closed(self, name):
        return self.DIR + name, [f"workflow limits changed and could not be compared: {self.DIR}{name}"]

    def test_each_file_and_each_loosened_limit_in_order(self):
        old, new = "max-mutants: 60", "max-mutants: 50"
        base = {"a.yml": jobs(job("z", old, "mutation-budget: 9"), job("b", old), job("c", old)),
                "b.yaml": jobs(job("a", "stack: python")), "c.txt": jobs(job("a", old)), "d.yml": jobs(job("a", old)),
                "e.yml": "on: push\n", "f.yml": jobs(job("a", old))}
        head = {"a.yml": jobs(job("z", new, "mutation-budget: 8"), job("b", "max-mutants: 61"), job("c", new)),
                "b.yaml": jobs(job("a", "max-mutants: 39", "mutation-budget: 10")), "c.txt": jobs(job("a", new)),
                "d.yml": base["d.yml"], "e.yml": "on: pull_request\n", "f.yml": jobs(job("a", new))}
        a, b, f = (f"{self.DIR}{n}" for n in ("a.yml", "b.yaml", "f.yml"))
        self.assertEqual(self.items(base, head), [
            (a, [f"`max-mutants` 60 -> 50 in {a}, job `c`", f"`max-mutants` 60 -> 50 in {a}, job `z`",
                 f"`mutation-budget` 9 -> 8 in {a}, job `z`"]),
            (b, [f"`max-mutants` 40 -> 39 in {b}, job `a`"]),
            (f, [f"`max-mutants` 60 -> 50 in {f}, job `a`"])])

    def test_a_file_or_job_with_no_partner(self):
        limit, none = jobs(job("a", "max-mutants: 60")), jobs(job("a", "stack: python"))
        self.assertEqual(self.items({"gone.yml": limit, "gone-none.yml": none, "job.yml": limit, "job-none.yml": none},
                                    {"new.yml": limit, "new-none.yml": none,
                                     "job.yml": jobs(job("b", "stack: python")),
                                     "job-none.yml": jobs(job("b", "stack: python"))}),
                         [self.closed("gone.yml"), self.closed("job.yml"), self.closed("new.yml")])

    def test_a_value_that_cannot_be_read(self):
        expr, other = "max-mutants: ${{ vars.A }}", "max-mutants: ${{ vars.B }}"
        budget = "mutation-budget: 5"
        good, flow = jobs(job("a", "max-mutants: 60")), jobs(job("a", head="    with: {max-mutants: 60}\n"))
        self.assertEqual(self.items(
            {"a.yml": jobs(job("a", expr)), "b.yml": jobs(job("a", expr)), "c.yml": good, "d.yml": jobs(job("a", expr)),
             "e.yml": good, "f.yml": flow},
            {"a.yml": jobs(job("a", other)), "b.yml": jobs(job("a", expr, budget)), "c.yml": jobs(job("a", expr)),
             "d.yml": good, "e.yml": flow, "f.yml": good}),
            [self.closed("a.yml"),
             (self.DIR + "b.yml", [f"`mutation-budget` 10 -> 5 in {self.DIR}b.yml, job `a`"]),
             self.closed("c.yml"), self.closed("d.yml"), self.closed("e.yml"), self.closed("f.yml")])

    def test_a_value_that_cannot_be_read_hides_the_limits_loosened_before_it(self):
        self.assertEqual(self.items({"a.yml": jobs(job("a", "max-mutants: 60"), job("b", "max-mutants: 60"))},
                                    {"a.yml": jobs(job("a", "max-mutants: 50"), job("b", "max-mutants: x"))}),
                         [self.closed("a.yml")])

    def test_a_value_that_cannot_be_read_and_moves_to_another_job_changed_both(self):
        expr = "max-mutants: ${{ vars.M }}"
        self.assertEqual(self.items({"a.yml": jobs(job("a", expr), job("b", "stack: python"))},
                                    {"a.yml": jobs(job("a", "stack: python"), job("b", expr))}), [self.closed("a.yml")])

    def test_a_limit_that_is_looser_when_higher_is_named_when_it_rises(self):
        with mock.patch.object(r0, "WF_LIMITS", ("max-mutants", "assert-density")):
            base = jobs(*(job(n, "assert-density: 20") for n in "abc"))
            head = jobs(*(job(n, f"assert-density: {v}") for n, v in zip("abc", (19, 20, 21))))
            self.assertEqual(self.items({"a.yml": base}, {"a.yml": head}),
                             [(self.DIR + "a.yml", [f"`assert-density` 20 -> 21 in {self.DIR}a.yml, job `c`"])])

    def test_bytes_that_are_no_text_are_replaced(self):
        repo, _ = tmp_repo(self)
        path = self.DIR + "a.yml"
        shas = []
        for n in (b"60", b"50"):
            repo.commit({path: ""})
            with open(f"{repo.path}/{path}", "wb") as f:
                f.write(b"# \xff\n" + jobs(job("a", "max-mutants: N")).encode().replace(b"N", n))
            repo.git("commit", "-qam", "bytes")
            shas.append(repo.git("rev-parse", "HEAD").strip())
        self.assertEqual(r0._workflow_items(repo.path, *shas), [(path, [f"`max-mutants` 60 -> 50 in {path}, job `a`"])])

    def test_a_commit_git_does_not_know_has_no_files(self):
        repo, _ = tmp_repo(self)
        head = repo.commit({self.DIR + "a.yml": jobs(job("a", "max-mutants: 60"))})
        self.assertEqual(r0._workflow_items(repo.path, "0" * 40, head), [self.closed("a.yml")])


if __name__ == "__main__":
    unittest.main()
