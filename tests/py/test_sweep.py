"""#132: the scheduled sweep on main (`mech-review.py sweep`) works through the mutants no run has tested yet.

The engine's command line in this process (`_kit.run_cli`); mutmut is SimMutmut, a scripted runner: its list-only run
writes mutmut's files (the function copies under mutants/ and each file's .meta), a run with filters runs the mutants
they match, `results` lists each one's status, `apply` writes a mutant into the worktree and the whole-suite run fails
when the file holds a text the suite catches. The repo: src/calc.py with `f` (a branch and arithmetic) and `g` (a
return and arithmetic), src/text.py with `h`; tests under tests/."""
import fnmatch
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import mutants

CALC = ("def f(a, b):\n"
        "    if a > b:\n"
        "        return a - b\n"
        "    return 0\n"
        "\n"
        "\n"
        "def g(x):\n"
        "    return x * 2\n")
TEXT = ("def h(s):\n"
        "    return s.strip()\n")

# (file, function, number, old text, new text): the edit of each mutant, as mutmut writes it into its copy
SPEC = [("src/calc.py", "f", 1, "a > b", "a >= b"),           # a branch condition
        ("src/calc.py", "f", 2, "a - b", "a + b"),            # arithmetic
        ("src/calc.py", "g", 1, "x * 2", "x / 2"),            # arithmetic
        ("src/calc.py", "g", 2, "return x * 2", "return None"),  # a return
        ("src/text.py", "h", 1, "return s.strip()", "return None")]  # a return


def name(file, fn, n):
    return f"{file[:-3].replace('/', '.')}.x_{fn}__mutmut_{n}"


F1, F2, G1, G2 = (name("src/calc.py", fn, n) for fn, n in (("f", 1), ("f", 2), ("g", 1), ("g", 2)))
H1 = name("src/text.py", "h", 1)


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                   capture_output=True)


def function_text(src, fn):
    """the lines of the module function fn in src, from its def line to the next line at column 0."""
    lines = src.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith(f"def {fn}("))
    end = next((j for j in range(start + 1, len(lines)) if lines[j] and not lines[j][0].isspace()), len(lines))
    while not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


class SimMutmut:
    """mutmut 3.8.1 as the sweep drives it. statuses: {mutant name: the status a run of it ends with} (default killed);
    suite_kills: texts whose presence in a file makes the whole suite fail (the suite catches that mutant)."""

    def __init__(self, statuses=None, suite_kills=(), spec=SPEC, cut_run=False, targeted_kills=None):
        # cut_run: the budget ends the run of the batch once its mutants ran (the runner reads it as `timeout`);
        # targeted_kills: {test file: texts}: a run of the suite on given test files (#131's targeted retry) fails when
        # one of them is a test file here and a production file holds one of its texts; any other such run passes
        self.statuses, self.suite_kills, self.spec, self.cut_run = dict(statuses or {}), tuple(suite_kills), spec, cut_run
        self.targeted_kills = dict(targeted_kills or {})
        self.ran, self.runs, self.applied, self.budgets, self.config = set(), [], [], [], None
        self.suite_runs, self.targeted_runs = 0, []  # whole-suite runs; the test files of each targeted run
        self.list_rc, self.results_rc = None, 0  # list_rc: how the list-only run ends instead of mutmut's no-match

    def names(self):
        return [name(file, fn, n) for file, fn, n, _, _ in self.spec]

    def __call__(self, argv, cwd, timeout):
        if argv[:len(mutants.SUITE)] == mutants.SUITE and len(argv) > len(mutants.SUITE):
            tests = argv[len(mutants.SUITE):]
            self.targeted_runs.append(tests)
            texts = [t for test in tests for t in self.targeted_kills.get(test, ())]
            for file in {s[0] for s in self.spec}:
                with open(os.path.join(cwd, file)) as f:
                    if any(t in f.read() for t in texts):
                        return 1, "1 failed"
            return 0, f"{len(tests)} passed"
        if argv == mutants.SUITE:
            self.suite_runs += 1
            for file in {s[0] for s in self.spec}:
                with open(os.path.join(cwd, file)) as f:
                    if any(t in f.read() for t in self.suite_kills):
                        return 1, "1 failed"
            return 0, "3 passed"
        verb, args = argv[1], argv[2:]
        if verb == "--version":
            return 0, "mutmut, version 3.8.1"
        if verb == "results":
            if self.results_rc:
                return self.results_rc, "Traceback (most recent call last):\nOSError: mutants/ unreadable"
            return 0, "".join(f"    {n}: {self.statuses.get(n, 'killed') if n in self.ran else 'not checked'}\n"
                              for n in self.names())
        if verb == "apply":
            self.applied.append(args[0])
            file, _, _, old, new = next(s for s in self.spec if name(*s[:3]) == args[0])
            path = os.path.join(cwd, file)
            with open(path) as f:
                src = f.read()
            with open(path, "w") as f:
                f.write(src.replace(old, new, 1))
            return 0, ""
        if verb != "run":
            return 2, f"unexpected {argv}"
        self.runs.append(args)
        self.budgets.append(timeout)
        if args == [mutants.LIST_ONLY]:
            with open(os.path.join(cwd, "pyproject.toml")) as f:
                self.config = f.read()
            self.write_copies(cwd)
            return self.list_rc or (1, mutants.NO_MATCH)
        self.ran |= {n for n in self.names() if any(fnmatch.fnmatchcase(n, p) for p in args)}
        return ("timeout", "") if self.cut_run else (0, "done")

    def write_copies(self, cwd):
        for file in sorted({s[0] for s in self.spec}):
            with open(os.path.join(cwd, file)) as f:
                src = f.read()
            out, keys = src, []
            for fn in sorted({s[1] for s in self.spec if s[0] == file}):
                lines = function_text(src, fn)
                body = "\n".join(lines[1:])
                out += f"\n\n{lines[0].replace(f'def {fn}(', f'def x_{fn}__mutmut_orig(')}\n{body}\n"
                for f_, fn_, n, old, new in self.spec:
                    if f_ == file and fn_ == fn:
                        keys.append(name(file, fn, n))
                        out += (f"\n\n{lines[0].replace(f'def {fn}(', f'def x_{fn}__mutmut_{n}(')}\n"
                                f"{body.replace(old, new, 1)}\n")
            os.makedirs(os.path.dirname(os.path.join(cwd, "mutants", file)), exist_ok=True)
            with open(os.path.join(cwd, "mutants", file), "w") as f:
                f.write(out)
            with open(os.path.join(cwd, "mutants", file + ".meta"), "w") as f:
                json.dump({"exit_code_by_key": dict.fromkeys(keys)}, f)


class SweepRepo(unittest.TestCase):
    """a python repo at main: src/calc.py and src/text.py, a test under tests/."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, "src"))
        os.makedirs(os.path.join(self.repo, "tests"))
        for rel, text in (("pyproject.toml", "[project]\nname = 'calc'\n"), ("src/calc.py", CALC),
                          ("src/text.py", TEXT), ("tests/test_calc.py", "def test_f():\n    pass\n")):
            self.write(rel, text)
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "main")
        self.record = os.path.join(self.tmp.name, "record.json")
        self.issues = os.path.join(self.tmp.name, "issues.json")

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as f:
            f.write(text)

    def commit(self, rel, text):
        self.write(rel, text)
        git(self.repo, "commit", "-q", "-am", f"edit {rel}")

    def sweep(self, fake, *extra, rc=0, record_in=True):
        """one sweep run at HEAD: the record it reads is the one the previous run wrote (record_in)."""
        args = ["sweep", "--repo", self.repo, "--head", "HEAD", "--paths", "src/**", "--test-paths", "tests/**",
                "--record-out", self.record, *extra]
        if record_in:
            args += ["--record-in", self.record]
        with mock.patch.object(mutants, "default_runner", lambda: fake):
            r = _kit.run_cli(args)
        self.assertEqual(r.returncode, rc, r.stderr)
        return json.loads(r.stdout)

    @staticmethod
    def picked(out):
        return [v["mutant"] for v in out["verdicts"]]


class TestUntestedFirst(SweepRepo):
    def test_two_runs_on_an_unchanged_main_test_different_mutants_riskiest_first(self):
        first = self.sweep(SimMutmut(), "--max-mutants", "2")
        self.assertEqual(self.picked(first), [F1, G2])  # a branch condition, then a return (calc.py before text.py)
        second_fake = SimMutmut()
        second = self.sweep(second_fake, "--max-mutants", "2")
        self.assertEqual(self.picked(second), [H1, F2])  # the other return, then arithmetic: none of the first's
        self.assertEqual(second_fake.ran, {H1, F2})
        third = self.sweep(SimMutmut(), "--max-mutants", "2")
        self.assertEqual(self.picked(third), [G1])


class TestEditedFunction(SweepRepo):
    def test_a_function_edited_after_it_was_tested_is_tested_again_and_only_it(self):
        first = self.sweep(SimMutmut(), "--max-mutants", "10")
        self.assertEqual(sorted(self.picked(first)), sorted([F1, F2, G1, G2, H1]))
        self.assertEqual(self.picked(self.sweep(SimMutmut())), [])  # nothing left untested
        # g changes (a comment line); f in the same file and h do not
        self.commit("src/calc.py", CALC.replace("def g(x):\n", "def g(x):\n    # doubled\n"))
        fake = SimMutmut()
        self.assertEqual(self.picked(self.sweep(fake)), [G2, G1])
        self.assertEqual(fake.ran, {G1, G2})

    def test_the_record_drops_the_keys_of_a_function_that_changed(self):
        self.sweep(SimMutmut())
        self.commit("src/text.py", TEXT.replace("s.strip()", "s.strip()  # trimmed"))
        self.sweep(SimMutmut())
        with open(self.record) as f:
            keys = json.load(f)["tested"]
        self.assertEqual(sorted(k.split("::")[1] for k in keys), sorted([F1, F2, G1, G2, H1]))


class TestMissedIssue(SweepRepo):
    """F2 (`return a - b -> return a + b`, src/calc.py line 3) survives mutmut and the whole suite: a MISSED mutant."""

    def head(self):
        return subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()

    def open_issues(self, issues):
        with open(self.issues, "w") as f:
            json.dump(issues, f)
        return ["--open-issues", self.issues]

    def test_a_missed_mutant_opens_one_issue_naming_the_mutant_its_file_line_and_the_command(self):
        out = self.sweep(SimMutmut({F2: "survived"}), *self.open_issues([]))
        self.assertEqual([(v["mutant"], v["verdict"], v["file"], v["line"]) for v in out["verdicts"]
                          if v["verdict"] == "missed"], [(F2, "missed", "src/calc.py", 3)])
        (issue,) = out["issues"]
        self.assertEqual((issue["action"], issue["file"], issue["title"], issue["labels"]),
                         ("create", "src/calc.py", "mech-sweep: mutants no test kills in src/calc.py", ["mech-sweep"]))
        body = issue["body"]
        self.assertIn("<!-- mech-sweep file: src/calc.py -->", body)
        self.assertIn(f"- `src/calc.py:3`: `return a - b -> return a + b` (mutant `{F2}`)", body)
        self.assertIn(f"python3 -I scripts/mech-review.py sweep --repo . --head {self.head()} --paths src/calc.py "
                      f"--test-paths 'tests/**' --mutant {F2}", body)

    def test_a_mutant_the_whole_suite_kills_opens_no_issue(self):
        out = self.sweep(SimMutmut({F1: "survived"}, suite_kills=["a >= b"]), *self.open_issues([]))
        self.assertEqual([v["verdict"] for v in out["verdicts"] if v["mutant"] == F1], ["caught"])
        self.assertEqual(out["issues"], [])

    def test_a_second_run_opens_no_duplicate_even_without_the_record(self):
        first = self.sweep(SimMutmut({F2: "survived"}), *self.open_issues([]))
        posted = [{"number": 7, "body": first["issues"][0]["body"], "comments": []}]
        # the record kept: F2 is tested, so no run tries it again
        again = self.sweep(SimMutmut({F2: "survived"}), *self.open_issues(posted))
        self.assertEqual((again["verdicts"], again["issues"]), ([], []))
        # the record lost: F2 is tested again and still survives; the open issue already names it
        os.remove(self.record)
        lost = self.sweep(SimMutmut({F2: "survived"}), *self.open_issues(posted))
        self.assertIn(F2, self.picked(lost))
        self.assertEqual(lost["issues"], [])

    def test_a_new_missed_mutant_of_a_file_with_an_open_issue_is_a_comment_on_it(self):
        first = self.sweep(SimMutmut({F2: "survived"}), *self.open_issues([]))
        posted = [{"number": 7, "body": first["issues"][0]["body"], "comments": []},
                  {"number": 9, "body": "<!-- mech-sweep file: src/text.py -->"}]
        os.remove(self.record)
        out = self.sweep(SimMutmut({F2: "survived", G1: "survived"}), *self.open_issues(posted))
        (comment,) = out["issues"]
        self.assertEqual((comment["action"], comment["issue"], comment["file"]), ("comment", 7, "src/calc.py"))
        self.assertIn(f"- `src/calc.py:8`: `return x * 2 -> return x / 2` (mutant `{G1}`)", comment["body"])
        self.assertNotIn(F2, comment["body"])
        # the comment posted: a later run without the record names neither again
        posted[0]["comments"] = [comment["body"]]
        os.remove(self.record)
        self.assertEqual(self.sweep(SimMutmut({F2: "survived", G1: "survived"}),
                                    *self.open_issues(posted))["issues"], [])


class TestUnconfirmed(SweepRepo):
    def test_a_survivor_the_budget_left_unconfirmed_is_listed_not_recorded_and_tried_again(self):
        out = self.sweep(SimMutmut({F2: "survived"}, cut_run=True), "--open-issues", self.write_issues([]))
        self.assertEqual([(v["mutant"], v["file"], v["line"], v["desc"]) for v in out["unconfirmed"]],
                         [(F2, "src/calc.py", 3, "return a - b -> return a + b")])
        self.assertNotIn(F2, self.picked(out))
        self.assertEqual(out["issues"], [])
        self.assertIn(f"`src/calc.py:3`: `return a - b -> return a + b` (mutant `{F2}`)", out["summary"])
        again = self.sweep(SimMutmut({F2: "survived"}))
        self.assertEqual(self.picked(again), [F2])
        self.assertEqual([i["action"] for i in again["issues"]], ["create"])

    def write_issues(self, issues):
        with open(self.issues, "w") as f:
            json.dump(issues, f)
        return self.issues


class TestSummary(SweepRepo):
    def test_the_summary_says_tested_over_total_per_risk_class_so_far(self):
        first = self.sweep(SimMutmut(), "--max-mutants", "2")  # F1 (branch) and G2 (return)
        self.assertEqual(first["by_risk"], {"branch": {"tested": 1, "total": 1}, "return": {"tested": 1, "total": 2},
                                            "arithmetic": {"tested": 0, "total": 2}})
        self.assertIn("tested so far by risk class, tested/total: branch conditions 1/1, returns 1/2, arithmetic 0/2",
                      first["summary"])
        second = self.sweep(SimMutmut(), "--max-mutants", "2")  # H1 (return) and F2 (arithmetic): counts add up
        self.assertEqual(second["by_risk"], {"branch": {"tested": 1, "total": 1}, "return": {"tested": 2, "total": 2},
                                             "arithmetic": {"tested": 1, "total": 2}})
        self.assertIn("2 tested this run: 2 caught, 0 missed", second["summary"])

    def test_an_unconfirmed_survivor_is_not_counted_as_tested(self):
        out = self.sweep(SimMutmut({F2: "survived"}, cut_run=True))
        self.assertEqual(out["by_risk"]["arithmetic"], {"tested": 1, "total": 2})  # G1 only


class NoMutmut(SimMutmut):
    def __call__(self, argv, cwd, timeout):
        return (None, "mutmut: not found") if argv[1:2] == ["--version"] else super().__call__(argv, cwd, timeout)


class TestRunEdges(SweepRepo):
    def test_the_reproduce_command_tests_its_one_mutant_whatever_the_record_holds(self):
        self.sweep(SimMutmut())
        fake = SimMutmut({F2: "survived"})
        out = self.sweep(fake, "--paths", "src/calc.py", "--mutant", F2)
        self.assertEqual((self.picked(out), fake.ran), ([F2], {F2}))
        self.assertEqual([v["verdict"] for v in out["verdicts"]], ["missed"])

    def test_no_mutmut_is_n_a_exit_1_and_the_record_is_kept(self):
        self.sweep(SimMutmut(), "--max-mutants", "2")
        with open(self.record) as f:
            before = json.load(f)
        out = self.sweep(NoMutmut(), rc=1)
        self.assertEqual((out["status"], out["verdicts"], out["issues"]), ("n/a", [], []))
        self.assertIn("mutmut not installed", out["summary"])
        with open(self.record) as f:
            self.assertEqual(json.load(f), before)

    def test_an_unreadable_record_starts_over(self):
        with open(self.record, "w") as f:
            f.write("{not json")
        out = self.sweep(SimMutmut(), "--max-mutants", "1")
        self.assertEqual(self.picked(out), [F1])

    def test_open_issues_that_are_not_a_list_is_a_usage_error(self):
        with open(self.issues, "w") as f:
            json.dump({"number": 1}, f)
        r = _kit.run_cli(["sweep", "--repo", self.repo, "--paths", "src/**", "--open-issues", self.issues])
        self.assertEqual(r.returncode, 2, r.stderr)


class TestRunStops(SweepRepo):
    """a run that tests nothing: status n/a or fail, exit 1, the record as the last run left it."""

    def stopped(self, fake, status, note, then=lambda: None):
        self.sweep(SimMutmut(), "--max-mutants", "1")
        with open(self.record) as f:
            before = json.load(f)
        then()
        out = self.sweep(fake, rc=1)
        self.assertEqual((out["status"], out["verdicts"], out["by_risk"]), (status, [], {}))
        self.assertIn(note, out["note"])
        with open(self.record) as f:
            self.assertEqual(json.load(f), before)
        return out

    def test_a_listing_the_budget_ends_tests_nothing(self):
        fake = SimMutmut()
        fake.list_rc = ("timeout", "")
        self.stopped(fake, "n/a", "budget hit before mutmut listed the mutants")

    def test_a_red_suite_at_head_is_a_fail(self):
        fake = SimMutmut()
        fake.list_rc = (1, "Failed to run clean test\n")
        self.stopped(fake, "fail", "baseline tests fail at head")

    def test_mutmut_results_that_fail_test_nothing(self):
        fake = SimMutmut()
        fake.results_rc = 1
        self.stopped(fake, "n/a", "mutmut results failed: Traceback (most recent call last):")

    def test_a_repo_that_configures_mutmut_is_not_overridden(self):
        self.stopped(SimMutmut(), "n/a", "already configures mutmut", then=lambda: self.commit(
            "pyproject.toml", "[project]\nname = 'calc'\n\n[tool.mutmut]\nsource_paths = ['src']\n"))


class TestRunInputs(SweepRepo):
    def test_mutmut_mutates_the_production_files_paths_names_and_no_test_file(self):
        fake = SimMutmut()
        self.sweep(fake)
        self.assertIn('only_mutate = ["src/calc.py", "src/text.py"]', fake.config)

    def test_paths_that_name_no_production_file_test_nothing_and_pass(self):
        r = _kit.run_cli(["sweep", "--repo", self.repo, "--paths", "lib/**", "--record-out", self.record])
        out = json.loads(r.stdout)
        self.assertEqual((r.returncode, out["status"], out["note"]), (0, "ok", "no production file matches --paths"))

    def test_the_budget_bounds_the_listing_and_the_batch(self):
        fake = SimMutmut()
        self.sweep(fake, "--mutation-budget", "2")
        listing, batch = fake.budgets
        self.assertEqual(listing, 120)
        self.assertTrue(1 <= batch <= 120, batch)


if __name__ == "__main__":
    unittest.main()
