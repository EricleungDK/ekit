"""What single steps of the engine read and say: the comment's parts in their order, a declaration's markers, a caller's
inputs, the source entries of doctor's sandbox and the adapter files it knows, a diff's paths, a mutation report's
object, the version probes, why a program cannot start, when a retiring stack gets its reminder, what a sweep has said
before, what R4 says of a test that did not pass, the files that describe a project, which assert is another one with one
operand changed, where a string literal and a declaration's parts end, what the retry of a survivor showed, when a check
reads `waived`, R3's lines in the comment, a PIT mutant, and the JDK a version probe runs on."""
import contextlib
import os
import tempfile
import unittest
from collections import namedtuple
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import (comment, declared, detect, doctor, gitio, mutants, mutation_tool, r0_runtime, r2, red,
                                 scan, stack_plan, sweep, waiver)
from test_adapter_cli import Repo


class CommentParts(unittest.TestCase):
    WAIVED = {"id": "R2-1", "severity": "waived", "check": "R2", "class": "confirm", "file": "a.py", "line": 3,
              "problem": "p", "forbidden": "f", "waiver": {"by": "ann", "reason": "fine"}}
    CHECKS = {"R0": {"status": "pass", "note": "6 proved"}, "R1": {"status": "n/a", "note": "no tool"},
              "R3": {"status": "pass", "tested": 2, "total": 2, "timing": {"wall_s": 5}},
              "D": {"status": "pass", "messages": ["one is planned"]}}

    def above(self, **env):
        """the comment's lines between its headline and its head line"""
        got = comment._body(dict({"head": "abc", "summary": "sum", "entries": []}, **env), [], None).splitlines()
        self.assertEqual(got[:4], [comment.MARKER, "## mech-review", "", "**sum**"])
        self.assertEqual(got[got.index("head `abc`"):][:3], ["head `abc`", "", "No entries." if not env.get("entries")
                                                             else ""])
        return got[4:got.index("head `abc`")]

    def test_each_part_that_has_lines_is_there_in_order_with_a_blank_line_after_it(self):
        self.assertEqual(self.above(checks=self.CHECKS, entries=[self.WAIVED]), [
            "", "Did not run: R1 (no tool)", "", "R0: `6 proved`", "",
            "<details><summary>1 waived: who and why</summary>", "", "Waived: R2-1 by `ann`: fine", "", "</details>", "",
            "Stack plan: `one is planned`", "", "R3 timing: 2/2 mutants, 5s wall", ""])

    def test_a_part_with_no_line_leaves_nothing(self):
        self.assertEqual(self.above(), [""])
        self.assertEqual(self.above(checks={"R0": {"status": "pass", "note": "6 proved"}}), ["", "R0: `6 proved`", ""])

    def test_several_stacks_come_first_and_name_their_own_lines(self):
        stacks = [{"name": n, "stack": "python", "project_dir": n, "summary": "ok", "checks": self.CHECKS} for n in "ab"]
        self.assertEqual(self.above(stacks=stacks, checks={"D": self.CHECKS["D"]}), [
            "", "| stack | adapter | project dir | result |", "|---|---|---|---|", "| a | python | a | ok |",
            "| b | python | b | ok |", "", "a: Did not run: R1 (no tool)", "b: Did not run: R1 (no tool)", "",
            "a: R0: `6 proved`", "b: R0: `6 proved`", "", "Stack plan: `one is planned`", "",
            "a: R3 timing: 2/2 mutants, 5s wall", "b: R3 timing: 2/2 mutants, 5s wall", ""])


class Markers(unittest.TestCase):
    Lexer = namedtuple("Lexer", "opens closes member is_ident", defaults=("([", ")]", ".", str.isidentifier))

    def marks(self, before, prefix="@"):
        """the markers in the text before a declaration"""
        return declared.markers(self.Lexer(), before + "adds()", len(before), prefix)

    def test_whitespace_of_any_kind_and_length_is_passed_over(self):
        self.assertEqual(self.marks("@Test @Slow "), ["Slow", "Test"])
        self.assertEqual(self.marks("@Test\n\t \n@Slow   \n  public\t"), ["Slow", "Test"])
        self.assertEqual(self.marks("  \n "), [])
        self.assertEqual(self.marks(""), [])

    def test_whitespace_before_a_markers_group_is_passed_over(self):
        self.assertEqual(self.marks('@Off("a")'), ["Off"])
        self.assertEqual(self.marks('@Off \n ("a")  '), ["Off"])
        self.assertEqual(self.marks("  (a) "), [])
        self.assertEqual(self.marks("(a)"), [])

    def test_the_last_position_with_no_whitespace(self):
        self.assertEqual([declared._before_space(m, j) for m, j in (("ab  ", 3), ("ab  ", 1), ("a  ", 2), ("  ", 1),
                                                                    (" a", 0), ("a", -1))], [1, 1, 0, -1, -1, -1])


class CallerInputs(unittest.TestCase):
    def inputs(self, *lines):
        return doctor.caller_inputs("\n".join(["jobs:", "  a:", "    uses: x", "    with:", *lines]),
                                    lambda line: "uses:" in line)

    def test_a_value_is_read_without_its_space_and_quotes(self):
        self.assertEqual(self.inputs("      a: rust", "      b:   'x y'  ", '      c: "10"', "      d:"),
                         {"a": "rust", "b": "x y", "c": "10", "d": ""})
        self.assertEqual(self.inputs('      a: X"', "      b: ' x '"), {"a": "X", "b": " x "})

    def test_a_block_scalar_has_its_lines_and_not_its_mark(self):
        self.assertEqual(self.inputs("      a: |", "        one", "        two", "      b: > ", "        three", "      c: |x"),
                         {"a": "one\ntwo", "b": "three", "c": "|x"})


class Sandbox(unittest.TestCase):
    def test_the_entries_that_hold_a_py_file_are_the_sources_but_for_what_is_copied_anyway(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Repo(os.path.realpath(tmp.name))
        head = repo.commit({"pyproject.toml": "", "app.py": "", "lib/deep/a.py": "", "lib/b.txt": "", "docs/a.md": "",
                            "docs/x.pyc": "", "more/a.py": "", "tests/test_a.py": ""}, "head")
        copied = []
        with mock.patch.object(doctor, "_copy_source", lambda crate, name, box: copied.append(name)), \
                mock.patch.object(mutants, "also_copy", return_value=["more"]):
            box, held = doctor.sandbox(repo.path, head, repo.path, ".", repo.path)
        self.assertEqual((copied, box, held), (["app.py", "lib"], os.path.join(repo.path, "mutants"), {}))
        self.assertLessEqual({"tests"}, mutants.MUTMUT_COPIES)


class RepoAdapters(unittest.TestCase):
    Adapter = namedtuple("Adapter", "name")

    def entry(self, ref, name=None):
        return stack_plan.Entry("s", ".", ref, self.Adapter(name) if name else None, None, "current")

    def read(self, *entries, files=(), plan=True):
        """_repo_adapters' first two results where the plan has these entries and .ekit/adapters these files"""
        paths = [f"{stack_plan.ADAPTERS_DIR}/{f}.toml" for f in files] + [stack_plan.PATH]
        found = stack_plan.Plan(entries, ("old",)) if plan else None
        with mock.patch.object(doctor, "_reads_toml", return_value=True), \
                mock.patch.object(stack_plan, "at", return_value=found), \
                mock.patch.object(stack_plan, "repo_adapters",
                                  lambda repo, head, ps: {p.rpartition("/")[2][:-5]: "file's" for p in ps}):
            mine, own, bad, ignore = doctor._repo_adapters("repo", "head", paths)
        self.assertEqual((bad, ignore), ([], ("old",) if plan else ()))
        return mine, own

    def test_the_adapter_files_the_plan_names_are_added_once(self):
        self.assertEqual(self.read(self.entry("b.toml", "b"), self.entry("python", "python"), self.entry("a.toml", "a"),
                                   self.entry("a.toml", "a")),
                         ({"b": (self.Adapter("b"), "b.toml"), "a": (self.Adapter("a"), "a.toml")}, ["a.toml", "b.toml"]))

    def test_one_that_does_not_read_yet_is_named_with_no_adapter(self):
        self.assertEqual(self.read(self.entry("new.toml")), ({}, ["new.toml"]))

    def test_a_file_of_the_repos_own_stays_the_one_that_was_read(self):
        own = f"{stack_plan.ADAPTERS_DIR}/go.toml"
        self.assertEqual(self.read(self.entry(own, "go"), self.entry("z.toml", "z"), files=["go"]),
                         ({"go": ("file's", own), "z": (self.Adapter("z"), "z.toml")}, [own, "z.toml"]))

    def test_with_no_plan_only_the_files_count(self):
        self.assertEqual(self.read(files=["go"], plan=False),
                         ({"go": ("file's", f"{stack_plan.ADAPTERS_DIR}/go.toml")}, [f"{stack_plan.ADAPTERS_DIR}/go.toml"]))


class DiffPaths(unittest.TestCase):
    def test_the_path_of_each_kind_of_line_git_writes(self):
        for line, path in (("+++ b/src/a.py", "src/a.py"), ("+++ b/a b.py\t", "a b.py"), ("+++ b/x", "x"),
                           ('+++ "b/caf\\303\\251.py"', "caf\u00e9.py"), ('+++ "b/a\\tb c.py"\t', "a\tb c.py"),
                           ('+++ b/a"', 'a"'), ('+++ "b/ab', None), ("+++ /dev/null", None)):
            with self.subTest(line), mock.patch.object(gitio, "git", return_value=line + "\n"):
                self.assertEqual(gitio.added_lines("repo", "a", "b"), {} if path is None else {path: []})

    def test_a_deleted_file_adds_no_line_and_the_next_file_has_its_own(self):
        text = "--- a/x\n+++ /dev/null\n@@ -1 +0,0 @@\n-old\n--- a/y\n+++ b/y\n@@ -3,0 +4,2 @@\n+one\n+two"
        with mock.patch.object(gitio, "git", return_value=text):
            self.assertEqual(gitio.added_lines("repo", "a", "b"), {"y": [(4, "one"), (5, "two")]})


class ReportObject(unittest.TestCase):
    def test_only_an_object_is_read_and_each_refusal_says_why(self):
        self.assertEqual(mutation_tool.read_elements(b'{"files": {}}', "."), ([], 0))
        for raw, why in ((b"[]", "not a JSON object"), (b"{", "not JSON: Expecting property name"), (b"{}", "no files"),
                         (b"[" * 5000, "not JSON: nested too deep (more than")):
            with self.subTest(why), self.assertRaises(mutation_tool.ReportError) as e:
                mutation_tool.read_elements(raw, ".")
            self.assertIn(why, str(e.exception))


class PitMutants(unittest.TestCase):
    MUTANT = ("<mutation status='{}'><sourceFile>A.java</sourceFile><mutatedClass>{}</mutatedClass>"
              "<mutatedMethod>add</mutatedMethod>{}<mutator>org.pitest.MathMutator</mutator>"
              "<description>Replaced + with -</description></mutation>")

    def read(self, *mutants):
        xml = "".join(self.MUTANT.format(*m) for m in mutants)
        return mutation_tool.read_pit(f"<mutations>{xml}</mutations>".encode())

    def test_every_field_of_a_mutant_is_read(self):
        line = "<lineNumber>{}</lineNumber>".format
        self.assertEqual(self.read(("SURVIVED", "org.x.A", line(7)), ("KILLED", "A", line(1))), [
            ("org/x/A.java", 7, "missed", "MathMutator in add: Replaced + with -", "survived", True, False),
            ("A.java", 1, "caught", "MathMutator in add: Replaced + with -", None, True, False)])

    def test_a_line_that_is_no_whole_number_of_one_or_more_is_none(self):
        for text, want in ((" 12 ", 12), ("1", 1), ("0", None), ("-3", None), ("x", None), ("", None), ("1.5", None),
                           ("\u00b2", None)):
            with self.subTest(text=text):
                self.assertEqual(self.read(("KILLED", "A", f"<lineNumber>{text}</lineNumber>"))[0].line, want)
        self.assertIsNone(self.read(("KILLED", "A", ""))[0].line)


class TimingLines(unittest.TestCase):
    def lines(self, **r3):
        return comment._timing_lines({"checks": {"R3": r3}})

    def test_the_count_and_the_seconds_come_first_then_what_the_cap_cut_then_the_slowest(self):
        timing = {"wall_s": 9, "listing_s": 2, "mutant_build_s": 3, "mutant_test_s": 4.5, "avg_s_per_mutant": 1.25,
                  "baseline_build_s": 6, "baseline_test_s": 7, "slowest": [{"name": "a", "s": 5}, {"name": "b", "s": 2}]}
        risk = {"branch": {"tested": 2, "total": 2}, "rest": {"tested": 4, "total": 6}}
        got = self.lines(status="partial", tested=6, total=8, by_risk=risk, timing=timing)
        self.assertEqual(got, ["R3 timing: 6/8 mutants, 9s wall, 2s in the shards' listing, summed, avg 1.25s per mutant "
                               "(build 3s, test 4.5s), baseline (build 6s, test 7s)",
                               "R3 by risk class, tested/total: branch conditions 2/2, rest 4/6",
                               "R3 slowest: a 5s, b 2s"])
        self.assertEqual(self.lines(status="pass", tested=6, total=8, timing=timing), got[:1])

    def test_with_no_count_and_no_seconds_there_is_no_timing_line(self):
        self.assertEqual(self.lines(status="partial", timing={"slowest": [{"name": "a", "s": 5}]}), ["R3 slowest: a 5s"])
        self.assertEqual(self.lines(status="pass", tested=0, total=0), [])
        self.assertEqual(self.lines(status="pass"), [])


class VersionProbes(unittest.TestCase):
    TOOL = {"command": "mut run", "version": ["-V", "-q"]}

    def probes(self, part, *cmds, tool=TOOL):
        return r0_runtime.probes(mock.Mock(from_file=True, mutation_tool=tool), part, cmds)

    def test_the_r3_tools_own_version_words_are_used_for_its_program_alone(self):
        self.assertEqual(self.probes("r3", "mut other words", "sh x"),
                         [(["mut", "-V", "-q"], "tool"), (["sh", "--version"], "tool")])

    def test_a_tool_that_declares_none_and_a_part_that_is_not_r3_ask_for_version(self):
        for part, tool, kind in (("r3", {"command": "mut run"}, "tool"), ("r3", {"version": ["-V"]}, "tool"),
                                 ("r3", None, "tool"), ("r1", self.TOOL, True), ("r1", {"version": ["-V"]}, True)):
            with self.subTest(part=part, tool=tool):
                self.assertEqual(self.probes(part, "mut run", tool=tool), [(["mut", "--version"], kind)])


@unittest.skipIf(os.name == "nt", "a program of the test's own is a sh script")
class ProbedJdk(unittest.TestCase):
    def test_a_build_tool_is_asked_on_the_jdk_the_tests_run_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            tool = os.path.join(tmp, "tool")
            with open(tool, "w") as f:
                f.write('#!/bin/sh\necho "$1 on ${JAVA_HOME:-no JDK}"\n')
            os.chmod(tool, 0o755)
            jdk = os.path.join(tmp, "jdk")
            for home, want in ((jdk, f"--version on {jdk}"), ("", "--version on no JDK")):
                with self.subTest(home=home), mock.patch.dict(os.environ, {"JAVA_HOME": home}):
                    self.assertEqual(r0_runtime.probe([tool, "--version"], None, []), f"{tool} --version: {want}")


class CannotStart(unittest.TestCase):
    def test_the_program_is_looked_for_where_exec_looks(self):
        gone, denied = FileNotFoundError(2, "No such file"), PermissionError(13, "Permission denied")
        with tempfile.TemporaryDirectory() as cwd:
            os.makedirs(os.path.join(cwd, "bin", "adir"))
            with open(os.path.join(cwd, "bin", "tool"), "w") as f:
                f.write("#!/no/such/sh -e\n")
            with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["/no/such/dir", "bin"])}):
                for prog, err, why in (("bin/tool", gone, "bad interpreter `/no/such/sh`"), ("nope", gone, ""),
                                       ("tool", gone, "bad interpreter `/no/such/sh`"), ("./tool", gone, ""),
                                       ("adir", denied, "Is a directory"), ("tool", denied, "Permission denied"),
                                       ("nope", denied, "Permission denied")):
                    with self.subTest(prog=prog, err=err):
                        self.assertEqual(red.cannot_start(prog, cwd, err), why)


class Retiring(unittest.TestCase):
    NOW = 1_000 * stack_plan.DAY

    def said(self, start):
        entry = stack_plan.Entry("app", ".", "python", mock.Mock(manifests=("setup.py",)), None, "retiring")
        asked = []
        uncovered, (message,) = stack_plan.judge(stack_plan.Plan((entry,), ()), ["setup.py"],
                                                 lambda name: asked.append(name) or start, self.NOW, ("setup.py",))
        self.assertEqual((uncovered, asked), ([], ["app"]))
        head = "retiring stack `app` (.): its manifest setup.py is still here: finish the migration, then remove its entry"
        self.assertEqual(message[:len(head)], head)
        return message[len(head):]

    def test_the_reminder_starts_on_the_thirtieth_day(self):
        late = "; retiring for {} days (30 or more): finish the migration or drop it"
        self.assertEqual([self.said(self.NOW - s) for s in (0, 30 * stack_plan.DAY - 1, 30 * stack_plan.DAY,
                                                            45 * stack_plan.DAY + 9)],
                         ["", "", late.format(30), late.format(45)])

    def test_with_no_known_start_there_is_no_reminder(self):
        self.assertEqual(self.said(None), "")
        self.assertEqual(self.said(0), "; retiring for 1000 days (30 or more): finish the migration or drop it")


class SaidBefore(unittest.TestCase):
    def test_a_marker_in_any_text_of_any_open_issue_keeps_its_mutant_out(self):
        keys = ["body", "comment", "second", "inside", "new"]
        missed = [{"verdict": "missed", "key": k, "file": "a.py", "line": 1, "desc": "d", "mutant": k} for k in keys]
        mark = {k: sweep.mutant_marker(k) for k in keys}
        issues = [(4, [f"text\n  {mark['body']}\nmore", f"note\n{mark['comment']}"]), (5, ["", mark["second"]]),
                  (6, [f"see {mark['inside']}"])]
        for given, want in ((issues, ["inside", "new"]), ([], keys)):
            with self.subTest(issues=len(given)):
                result = {"head": "f" * 40, "verdicts": missed, "record": {"reported": []}}
                (act,) = sweep.issue_actions(result, given, lambda v, head: "run")["issues"]
                self.assertEqual(act["keys"], want)


class Unsteady(unittest.TestCase):
    FLAKY = ("find the nondeterminism (time, order, shared state, sleep) and fix it; never retry to green",
             "retrying a test until it passes")

    def said(self, *verdicts):
        """R4's (check, [(problem, hint, forbidden)]) of one test whose runs at head end in these verdicts"""
        left = list(verdicts)
        adapter = mock.Mock(test_cmd_in=lambda path: ["run"])
        with mock.patch.multiple(red, touched=lambda rv: [("t.py", "test_x", 3)], unparseable=lambda rv: [],
                                 worktree=lambda repo, head: contextlib.nullcontext("wt"),
                                 run_in=lambda *a: (left.pop(0), "")):
            got, entries = red.r4(("repo", "mb", "head", adapter, [], "."), None, None)
        self.assertEqual((left, got["status"]), ([], "fail" if entries else "pass"))
        self.assertEqual([(e["file"], e["line"], e["severity"]) for e in entries], [("t.py", 3, "fail")] * len(entries))
        return [(e["problem"], e["hint"], e["forbidden"]) for e in entries]

    def test_runs_that_all_gave_no_result_are_a_test_that_did_not_run(self):
        self.assertEqual(self.said(*["none"] * 5),
                         [("test `test_x` did not run at head", red.NOT_RUN_HINT, "a check that did not run")])

    def test_any_other_mix_counts_the_bad_runs_and_names_each_kind_once(self):
        for runs, count, kinds in ((["none"] * 4 + ["pass"], 4, "none"), (["none"] * 4 + ["fail"], 5, "fail, none"),
                                   (["fail"] * 5, 5, "fail"),
                                   (["pass", "timeout", "fail", "pass", "timeout"], 3, "fail, timeout")):
            with self.subTest(runs=runs):
                self.assertEqual(self.said(*runs),
                                 [(f"test `test_x` failed {count} of 5 runs at head ({kinds})", *self.FLAKY)])

    def test_five_passes_leave_no_entry(self):
        self.assertEqual(self.said(*["pass"] * 5), [])


class ProjectEvidence(unittest.TestCase):
    def test_only_manifests_of_the_build_and_its_extra_files_outside_skipped_folders_are_read(self):
        read = ["App.sln", "Directory.Build.props", "src/App.csproj", "src/Directory.Build.props", "tests/T/T.csproj"]
        left = ["pom.xml", "src/Program.cs", "node_modules/x/X.csproj", "src/vendor/Y.csproj",
                "vendor/Directory.Build.props", "src/Directory.Build.props.bak"]
        asked = []
        with mock.patch.object(detect, "_text", lambda repo, head, p: asked.append(p) or ""):
            (got,) = detect.projects("repo", "head", sorted(read + left), (), build="dotnet")
        self.assertEqual(asked, read)
        self.assertEqual((got["project_dir"], got["test_framework"], got["target_os"]), (".", None, "linux"))

    def test_a_build_with_no_extra_file_reads_its_manifests_alone(self):
        asked = []
        with mock.patch.object(detect, "_text", lambda repo, head, p: asked.append(p) or "JUnit.jupiter"):
            (got,) = detect.projects("repo", "head", ["Directory.Build.props", "a/pom.xml", "pom.xml"], ())
        self.assertEqual((asked, got["test_framework"]), (["a/pom.xml", "pom.xml"], "junit5"))


class ChangedAsserts(unittest.TestCase):
    Assert = namedtuple("Assert", "fn kind left right text line")

    def one(self, fn, kind, left, right, line=0):
        return self.Assert(fn, kind, left, right, f"{left} {kind} {right}", line)

    def said(self, before, after):
        return [(e["line"], e["problem"]) for e in r2._changed_asserts("t.py", before, after)]

    def test_one_changed_operand_of_an_equality_is_a_changed_expected_value(self):
        for kind in ("eq", "ne"):
            for left, right, was, now in (("n", "2", "1", "2"), ("m", "1", "n", "m")):
                with self.subTest(kind=kind, left=left):
                    self.assertEqual(self.said([self.one("f", kind, "n", "1")], [self.one("f", kind, left, right, 5)]),
                                     [(5, f"expected value changed in `f`: was {was}, now {now}")])

    def test_both_operands_changed_or_another_kind_is_a_replaced_assert(self):
        for old, new in ((("eq", "n", "1"), ("eq", "m", "2")), (("eq", "n", "1"), ("ne", "n", "2")),
                         (("lt", "n", "1"), ("lt", "n", "2"))):
            with self.subTest(old=old, new=new):
                a, b = self.one("f", *old), self.one("f", *new, 5)
                self.assertEqual(self.said([a], [b]), [(5, f"assertion replaced in `f`: `{a.text}` -> `{b.text}`")])

    def test_another_functions_assert_is_no_pair(self):
        self.assertEqual(self.said([self.one("f", "eq", "n", "1")], [self.one("g", "eq", "n", "2", 5)]), [])

    def test_an_assert_that_does_not_fit_is_passed_over_and_each_pairs_once(self):
        got = self.said([self.one("f", "eq", "n", "1"), self.one("f", "eq", "n", "3"), self.one("f", "eq", "n", "4")],
                        [self.one("g", "eq", "n", "2", 5), self.one("f", "eq", "m", "7", 6),
                         self.one("f", "eq", "n", "8", 7), self.one("f", "eq", "n", "9", 8)])
        self.assertEqual(got, [(7, "expected value changed in `f`: was 1, now 8"),
                               (8, "expected value changed in `f`: was 3, now 9"),
                               (6, "assertion replaced in `f`: `n eq 4` -> `m eq 7`")])


class RetriedSurvivors(unittest.TestCase):
    BASE = ["mutmut"]

    def confirm(self, exits, clean=0, passed=(), why=None, unreached=()):
        """sweep._confirm's answer when the retry runs the whole suite once clean, then on each mutant of exits
        {name: [the exit of each run with it in place]}, and says passed, why and unreached"""
        codes = iter([clean] + [x for name in exits for rc in exits[name] for x in (0, rc)])

        def retry(run, base, *_):
            run(mutants.SUITE, ".", 9)
            for name in exits:
                for _rc in exits[name]:
                    run([*base, "apply", name], ".", 9)
                    run(mutants.SUITE, ".", 9)
            return None, {"passed": set(passed), "why": why or {}, "unreached": list(unreached)}
        with mock.patch.object(mutants, "retry_survivors", retry):
            return sweep._confirm(lambda *_: (next(codes), ""), self.BASE, ".", ".", [(name,) for name in exits], 60)

    def test_what_the_runs_with_a_survivor_in_place_say(self):
        late = {"a": ("late", "no budget left")}
        for want, exits, more in ((("missed", None), [0], {"passed": "a"}), (("caught", None), [1], {}),
                                  (("caught", None), [2, "timeout"], {}), (("other", None), ["timeout"], {}),
                                  (("unconfirmed", "no budget left"), ["timeout"], {"why": late, "unreached": "a"}),
                                  (("caught", None), [1], {"why": late, "unreached": "a"}),
                                  (("missed", None), [1], {"passed": "a", "why": late})):
            with self.subTest(want=want, exits=exits):
                self.assertEqual(self.confirm({"a": exits}, **more), ({"a": want}, None))

    def test_no_run_that_says_something_is_unconfirmed(self):
        why = ("1 survivor(s) unconfirmed: the whole suite did not run with them in place (mutmut apply failed or wrote "
               "nothing)")
        for exits in ([], [0], ["timeout", 0], [True]):
            with self.subTest(exits=exits):
                self.assertEqual(self.confirm({"a": exits}),
                                 ({"a": ("unconfirmed", "mutmut apply failed or wrote nothing")}, why))

    def test_a_suite_that_fails_unmutated_confirms_only_what_a_run_showed(self):
        red = "the whole suite fails on the unmutated tree"
        got = self.confirm({"a": ["timeout"], "b": [1], "c": [], "d": []}, clean=4, why={"d": ("late", "no budget left")})
        self.assertEqual(got, ({"a": ("unconfirmed", red), "b": ("caught", None), "c": ("unconfirmed", red),
                                "d": ("unconfirmed", "no budget left")}, f"{red} (exit 4): 3 survivor(s) unconfirmed"))


class WaivedChecks(unittest.TestCase):
    def checks(self, entries, waived, **checks):
        env = {"head": "abc", "checks": checks, "entries": [
            {"id": i, "check": c, "severity": s} for i, c, s in entries]}
        return waiver.apply(env, {i: {"by": "ann"} for i in waived})["checks"]

    def test_a_failed_check_whose_fails_are_all_waived_reads_waived_and_counts_them(self):
        fail = {"status": "fail", "note": "3 found"}
        got = self.checks([("a", "R2", "fail"), ("b", "R2", "fail"), ("c", "R2", "confirm"), ("d", "R4", "fail"),
                           ("e", "R4", "fail"), ("f", "R1", "fail")], "abdf", R2=fail, R4=fail, R3=fail, R0={"status": "fail"},
                          R1={"status": "fail"})
        self.assertEqual(got, {"R2": {"status": "waived", "note": "3 found; 2 waived by a person"}, "R4": fail, "R3": fail,
                               "R0": {"status": "fail"}, "R1": {"status": "waived", "note": "1 waived by a person"}})
        self.assertEqual(fail, {"status": "fail", "note": "3 found"})

    def test_a_check_that_did_not_fail_or_is_not_there_stays_as_it_is(self):
        self.assertEqual(self.checks([("a", "R2", "fail"), ("b", "R4", "fail")], "ab", R2={"status": "partial", "note": "n"}),
                         {"R2": {"status": "partial", "note": "n"}})


class LexerSteps(unittest.TestCase):
    def lexer(self, *strings):
        return scan.Lexer([("(", ")"), ("{", "}")], "$", ".", [], [], strings, None, False)

    def masked(self, text, quote="'", **more):
        got, _, errors = self.lexer(dict(more, quote=quote)).mask(text)
        self.assertEqual(errors, [])
        return got

    def test_a_single_line_string_ends_past_its_quote_or_at_the_line_end(self):
        for text, want in (("a'bc'd", "a    d"), ("a''d", "a  d"), ("a'bc", "a   "), ("a'bc\nd'e'f", "a   \nd   f"),
                           ("a'", "a "), ("a'\nd", "a \nd")):
            with self.subTest(text=text):
                self.assertEqual(self.masked(text), want)

    def test_an_escaped_quote_does_not_end_it_and_no_escape_goes_past_the_text(self):
        for text, want in (("'a\\'b'c", "      c"), ("'a\\\\'c", "     c"), ("'a\\", "   "), ("'\\a'c", "    c")):
            with self.subTest(text=text):
                self.assertEqual(self.masked(text, escape="\\"), want)
        self.assertEqual(self.masked("'a\\'b"), "    b")

    def test_a_quote_of_two_characters_is_passed_whole(self):
        self.assertEqual(self.masked("a%%b%c%%d", quote="%%"), "a" + " " * 7 + "d")

    def shapes(self, shape, text):
        lexer = self.lexer()
        return lexer._match(text, lexer.parse_shape(shape).elems, 0, 0, {})

    def test_a_word_is_one_of_the_shapes_words_and_a_name_starts_with_no_digit(self):
        for shape, text, want in (("fn|def NAME (...)", "def adds()", (10, "adds", 8)),
                                  ("fn|def NAME (...)", "class adds()", None), ("fn NAME (...)", "fn 2adds()", None),
                                  ("fn NAME (...)", "fn ()", None), ("fn NAME (...)", "fn $a2()", (8, "$a2", 6)),
                                  ("fn ID NAME (...)", "fn int adds()", (13, "adds", 11)),
                                  ("fn ID NAME (...)", "fn 3 adds()", None), ("9a NAME (...)", "9a adds()", (9, "adds", 7))):
            with self.subTest(shape=shape, text=text):
                self.assertEqual(self.shapes(shape, text), want)

    def test_a_run_is_what_stands_before_the_next_literal_on_its_line(self):
        shape = "let NAME :... = BODY"
        for text, want in (("let a: int = 1;", (14, "a", 13)), ("let a:b=1;", (9, "a", 8)), ("let a:=1;", None),
                           ("let a: int\n = 1;", (15, "a", 14)),
                           ("let\na: int = 1;", (14, "a", 13)), ("let a:==1;", None),
                           ("let a: int\nb = 1;", None), ("let a: int", None), ("let a = 1;", None)):
            with self.subTest(text=text):
                self.assertEqual(self.shapes(shape, text), want)
        self.assertEqual(self.shapes("let NAME :... =? BODY", "let a: int"), (10, "a", 10))

    def parsed(self, shape):
        """the (kind, value, optional) of each element of the shape, or what is wrong with it"""
        try:
            return [tuple(e) for e in self.lexer().parse_shape(shape).elems]
        except scan.ShapeError as e:
            return str(e)

    def test_what_each_element_of_a_shape_stands_for(self):
        for element, kind, value in (("ID", "id", None), ("BODY", "body", None), ("fn", "word", ("fn",)),
                                     ("fn|def|$a_1", "word", ("fn", "def", "$a_1")), ("NAMES", "word", ("NAMES",)),
                                     ("(...)", "group", "("), ("{...}", "group", "{"), ("...(...)", "block", "("),
                                     ("...{...}", "block", "{"), ("=>", "punct", "=>"), ("?", "punct", "?"),
                                     ("()", "punct", "()"), ("|+", "punct", "|+")):
            for written, optional in ((element, False), (element + "?", True)):
                with self.subTest(element=written):
                    self.assertEqual(self.parsed(f"let {written} NAME (...)"),
                                     [("word", ("let",), False), (kind, value, optional), ("name", None, False),
                                      ("group", "(", False)])

    def test_a_run_is_the_literal_before_its_dots(self):
        for written, value, optional in ((":...", ":", False), ("->...", "->", False), ("....", ".", False), (":...?", ":", True),
                                         ("(...]...", "(...]", False), (")...(...", ")...(", False)):
            with self.subTest(element=written):
                self.assertEqual(self.parsed(f"let NAME {written} = BODY"),
                                 [("word", ("let",), False), ("name", None, False), ("run", value, optional),
                                  ("punct", "=", False), ("body", None, False)])

    def test_an_element_that_stands_for_nothing_is_named_as_it_is_written(self):
        for element in ("...", "<...>", "(...}", "...(...}", "{...)", "(...)x", "x(...)", "a|", "|a", "a||b", "a+", "+a", "a.b",
                        "+.", "a...", "+a...", "...a...", "a...?"):
            with self.subTest(element=element):
                self.assertEqual(self.parsed(f"let {element} NAME (...)"), f"unknown element `{element}`")

    def test_elements_that_are_no_shape_together(self):
        one = "want exactly one NAME"
        body = "must end with a body: `{...}`, `...{...}` or BODY"
        word = "the first required element must be a word"
        for shape, want in (("", one), ("fn (...)", one), ("fn NAME NAME (...)", one), ("fn NAME NAME? (...)", one),
                            ("fn NAME? (...)", "NAME cannot be optional"), ("fn NAME", body), ("fn NAME (...) =", body),
                            ("fn NAME (...)?", body), ("fn NAME BODY?", body), ("fn NAME (...) :...", body),
                            ("NAME (...)", word), ("fn? NAME (...)", word), ("= fn NAME (...)", word), ("ID NAME (...)", word),
                            ("fn NAME :... (...)", "`:...` must be followed by a literal"),
                            ("fn NAME = ->...? fn = BODY", "`->...` must be followed by a literal")):
            with self.subTest(shape=shape):
                self.assertEqual(self.parsed(shape), want)

    def test_a_shape_can_start_with_optional_elements_and_end_with_each_kind_of_body(self):
        for end, last in (("(...)", ("group", "(", False)), ("...{...}", ("block", "{", False)), ("BODY", ("body", None, False))):
            with self.subTest(end=end):
                self.assertEqual(self.parsed(f"=? pub? fn NAME (...)? {end}"),
                                 [("punct", "=", True), ("word", ("pub",), True), ("word", ("fn",), False),
                                  ("name", None, False), ("group", "(", True), last])


if __name__ == "__main__":
    unittest.main()
