"""What single steps of the engine read and say: the comment's parts in their order, a declaration's markers, a caller's
inputs, the source entries of doctor's sandbox and the adapter files it knows, a diff's paths, a mutation report's
object, the version probes, why a program cannot start, and when a retiring stack gets its reminder."""
import os
import tempfile
import unittest
from collections import namedtuple
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import (comment, declared, doctor, gitio, mutants, mutation_tool, r0_runtime, red,
                                 stack_plan)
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


@unittest.skipIf(_kit.WIN, "a program's execute bit and its #! line are POSIX")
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


if __name__ == "__main__":
    unittest.main()
