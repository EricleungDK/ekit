"""mutant-count.py (#352): the mutants R3 tests in a Python change, counted before the push, exit 1 over the cap. In
process, so R3 sees each line. mutmut itself is a stand-in here: its mutated copy is the one mutmut 3.8.1 writes (as in
test_mutant_files.py), and R3's own filters read it. The count of the real mutmut matches CI's R3 on past PRs (the PR
that added this lists them)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import _kit

mc = _kit.load("mutant-count")

TESTS = ["--test-paths", "tests/**"]
SRC = "import os\n\n\ndef add(a, b=1):\n    total = a + b\n    return total\n\n\nLIMIT = 3\n"
MUTATED = """\
import os
from mutmut.mutation.trampoline import wrap_in_trampoline as _mutmut_mutated, MutantDict
mutants_x_add__mutmut: MutantDict = {}  # type: ignore


@_mutmut_mutated(mutants_x_add__mutmut)
def add(a, b=1):
    total = a + b
    return total


def x_add__mutmut_orig(a, b=1):
    total = a + b
    return total


def x_add__mutmut_1(a, b=2):
    total = a + b
    return total


def x_add__mutmut_2(a, b=1):
    total = a - b
    return total


def x_add__mutmut_3(a, b=1):
    total = a + b
    return None

mutants_x_add__mutmut['x_add__mutmut_1'] = x_add__mutmut_1  # type: ignore
mutants_x_add__mutmut['x_add__mutmut_2'] = x_add__mutmut_2  # type: ignore
mutants_x_add__mutmut['x_add__mutmut_3'] = x_add__mutmut_3  # type: ignore


LIMIT = 3
"""


def keys(module):
    return [f"{module}.x_add__mutmut_{n}" for n in (1, 2, 3)]


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


class Repo(unittest.TestCase):
    """a repo whose main holds app.py (SRC), gone.py, sub/b.py and tests/test_app.py; branch work checked out"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.repo = os.path.realpath(t.name)
        git(self.repo, "init", "-q", "-b", "main")
        write(self.repo, "app.py", SRC)
        write(self.repo, "gone.py", "x = 1\n")
        write(self.repo, "sub/b.py", "y = 1\n")
        write(self.repo, "tests/test_app.py", "def test_f():\n    assert True\n")
        self.commit("base")
        git(self.repo, "checkout", "-q", "-b", "work")

    def commit(self, msg="work"):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)

    def files(self, *argv):
        a = mc.parse(["--repo", self.repo, "--base", "main", *TESTS, *argv])
        return mc.changed_files(a.repo, a.base, a.head, a.test_paths, a.project_dir)


class ChangedFiles(Repo):
    def test_the_production_files_the_change_touches_at_head_are_taken(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        write(self.repo, "tests/test_app.py", "def test_f():\n    assert False\n")
        write(self.repo, "notes.md", "a\n")
        write(self.repo, "sub/b.py", "")  # lines taken away only: R3 lists it too
        os.remove(os.path.join(self.repo, "gone.py"))
        self.commit()
        write(self.repo, "app.py", "uncommitted = 1\n")  # the head's files are counted, not the working tree's
        self.assertEqual(self.files(), {"app.py": (SRC.replace("a + b", "a - b"), [(5, "    total = a - b")]),
                                        "sub/b.py": ("", [])})

    def test_a_renamed_file_is_taken_with_no_changed_line(self):
        git(self.repo, "mv", "app.py", "moved.py")
        self.commit()
        self.assertEqual(self.files(), {"moved.py": (SRC, [])})

    def test_head_names_the_commit(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        self.commit()
        self.assertEqual(self.files("--head", "main"), {})
        self.assertEqual(list(self.files("--head", "work")), ["app.py"])

    def test_the_test_paths_decide_what_is_production(self):
        write(self.repo, "checks/test_more.py", "x = 2\n")
        self.commit()
        self.assertEqual(list(self.files()), ["checks/test_more.py"])
        self.assertEqual(self.files("--test-paths", "checks/**"), {})

    def test_only_files_under_the_project_dir_are_taken(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        write(self.repo, "sub/b.py", "y = 2\n")
        write(self.repo, "subway.py", "z = 2\n")
        self.commit()
        self.assertEqual(list(self.files("--project-dir", "sub")), ["sub/b.py"])
        self.assertEqual(list(self.files()), ["app.py", "sub/b.py", "subway.py"])

    def test_the_project_dir_is_spelled_as_r3s_cli_takes_it(self):
        write(self.repo, "sub/b.py", "y = 2\n")
        self.commit()
        for spelling in ("sub/", "./sub", "./sub/"):
            self.assertEqual(list(self.files("--project-dir", spelling)), ["sub/b.py"], spelling)

    def test_a_project_dir_that_is_not_there_is_a_usage_error(self):
        for bad in ("nope", "../x", "/abs"):
            with mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit) as e:
                self.files("--project-dir", bad)
            self.assertEqual(e.exception.code, 2, bad)
            self.assertIn("--project-dir", err.getvalue())
        with mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit):
            self.files("--project-dir", "nope")
        self.assertIn(f"--project-dir nope: no such directory in {self.repo}", err.getvalue())

    def test_an_unknown_ref_is_a_stop_naming_it(self):
        with self.assertRaises(mc.Stop) as e:
            self.files("--head", "nope")
        self.assertEqual(str(e.exception), "git: unknown ref: nope")


class OnChangedLines(unittest.TestCase):
    """R3's filters on mutmut's copy: only a mutant whose edit is on a changed line counts"""

    def count(self, changed, path="app.py", project_dir=".", module="app"):
        files = {path: (SRC, [(n, "") for n in changed])}
        crate = path if project_dir == "." else path[len(project_dir) + 1:]
        return mc.on_changed_lines(files, {crate: (keys(module), MUTATED)}, project_dir)

    def test_a_mutant_counts_on_the_line_its_edit_is_on(self):
        self.assertEqual(self.count([5]), {"app.py": 1})  # a + b -> a - b
        self.assertEqual(self.count([4]), {"app.py": 1})  # b=1 -> b=2, on the def line
        self.assertEqual(self.count([4, 5, 6]), {"app.py": 3})

    def test_a_changed_line_outside_every_function_has_none(self):
        self.assertEqual(self.count([9]), {"app.py": 0})
        self.assertEqual(self.count([1, 9]), {"app.py": 0})

    def test_files_of_one_folder_each_count_for_themselves(self):
        files = {f"pkg/{n}.py": (SRC, [(5, "")] if n == "a" else [(4, ""), (6, "")]) for n in "ab"}
        copies = {f"pkg/{n}.py": (keys(f"pkg.{n}"), MUTATED) for n in "ab"}
        self.assertEqual(mc.on_changed_lines(files, copies, "."), {"pkg/a.py": 1, "pkg/b.py": 2})

    def test_a_copy_that_is_not_ascii_is_read_as_mutmut_wrote_it(self):
        src, copy = SRC.replace("import os", "import os  # é"), MUTATED.replace("import os", "import os  # é")
        got = mc.on_changed_lines({"app.py": (src, [(5, "")])}, {"app.py": (keys("app"), copy)}, ".")
        self.assertEqual(got, {"app.py": 1})

    def test_a_file_under_the_project_dir_is_its_crate_path_there(self):
        self.assertEqual(self.count([5], "sub/pkg/app.py", "sub", "pkg.app"), {"sub/pkg/app.py": 1})


class Run(Repo):
    """main on the repo, mutmut's worker a stand-in that gives MUTATED and its keys"""

    def main(self, *argv, copies=None):
        got, out, err = [], io.StringIO(), io.StringIO()

        def made(texts, python):
            got.append((texts, python))
            return copies if copies is not None else {p: (keys(p[:-3].replace("/", ".")), MUTATED) for p in texts}

        with mock.patch.object(mc, "made", made), mock.patch("sys.stderr", err):
            rc = mc.main(["--repo", self.repo, "--base", "main", *TESTS, *argv], out=out, python="py")
        return rc, out.getvalue(), err.getvalue(), got

    def test_the_changed_lines_mutants_are_counted_file_by_file(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        self.commit()
        rc, out, err, got = self.main()
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(got, [({"app.py": SRC.replace("a + b", "a - b")}, "py")])
        self.assertEqual(out, "     1  app.py\nmutant-count: 1 mutants on the changed lines, at most R3's cap of 40\n")

    def test_mutmut_is_given_crate_paths(self):
        write(self.repo, "sub/b.py", SRC)
        self.commit()
        rc, out, _, got = self.main("--project-dir", "sub", copies={"b.py": (keys("b"), MUTATED)})
        self.assertEqual(got[0][0], {"b.py": SRC})
        self.assertEqual((rc, out.splitlines()[0]), (0, "     3  sub/b.py"))

    def test_a_change_with_no_production_line_counts_nothing_and_sets_up_no_mutmut(self):
        write(self.repo, "tests/test_app.py", "def test_f():\n    assert False\n")
        self.commit()
        with mock.patch.object(mc, "mutmut_python", side_effect=AssertionError("set up")):
            rc, out, err, got = self.main()
        self.assertEqual((rc, out, err, got),
                         (0, "mutant-count: 0 mutants on the changed lines, at most R3's cap of 40\n", "", []))

    def test_the_venv_is_set_up_in_the_env_dir_when_no_python_is_given(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        self.commit()
        asked = []

        def made(texts, python):
            asked.append(python)
            return {"app.py": (keys("app"), MUTATED)}

        with mock.patch.object(mc, "mutmut_python", lambda d: asked.append(d) or "venv-py"), \
                mock.patch.object(mc, "made", made):
            rc = mc.main(["--repo", self.repo, "--base", "main", "--env-dir", "/e"], out=io.StringIO())
        self.assertEqual((rc, asked), (0, ["/e", "venv-py"]))
        self.assertEqual(mc.parse(["--base", "main"]).env_dir,
                         os.path.join(os.path.expanduser("~"), ".cache", "ekit", "mutant-count"))

    def test_r3_locals_setup_is_loaded_from_beside_the_script(self):
        local = mc._r3_local()
        self.assertEqual(local.__name__, "r3_local")
        self.assertEqual(os.path.basename(local.__file__), "r3-local.py")

    def test_an_unforeseen_error_is_exit_2_not_over_the_cap(self):
        write(self.repo, "app.py", SRC.replace("a + b", "a - b"))
        self.commit()
        err = io.StringIO()
        with mock.patch.object(mc, "made", side_effect=OSError("disk full")), mock.patch("sys.stderr", err):
            rc = mc.main(["--repo", self.repo, "--base", "main", *TESTS], out=io.StringIO(), python="py")
        self.assertEqual((rc, err.getvalue()), (2, "mutant-count: OSError: disk full\n"))

    def test_the_worker_runs_only_on_the_word_alone(self):
        with mock.patch.object(mc, "worker", side_effect=AssertionError("worker")), \
                mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
            mc.main([mc.WORKER, "--base"])

    def test_the_defaults(self):
        a = mc.parse(["--base", "b"])
        self.assertEqual((a.repo, a.head, a.test_paths, a.project_dir, a.max_mutants), (".", "HEAD", ["tests/**"], ".", 40))
        with mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit) as e:
            mc.parse([])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("the following arguments are required: --base", err.getvalue())

    def test_a_stop_is_exit_2_said_on_stderr(self):
        rc, out, err, got = self.main("--head", "nope")
        self.assertEqual((rc, out, got), (2, "", []))
        self.assertEqual(err, "mutant-count: git: unknown ref: nope\n")


class TheCap(unittest.TestCase):
    def report(self, counts, cap):
        out = io.StringIO()
        return mc.report(counts, cap, out), out.getvalue().splitlines()

    def test_a_total_at_the_cap_passes(self):
        self.assertEqual(self.report({"b.py": 3, "app.py": 4}, 7), (0, [
            "     4  app.py", "     3  b.py", "mutant-count: 7 mutants on the changed lines, at most R3's cap of 7"]))

    def test_a_total_over_the_cap_is_exit_1_and_says_what_to_do(self):
        rc, lines = self.report({"b.py": 3, "app.py": 4}, 6)
        self.assertEqual(rc, 1)
        self.assertEqual(lines, [
            "     4  app.py", "     3  b.py",
            "mutant-count: 7 mutants on the changed lines, over R3's cap of 6: R3 would test 6 and read partial",
            "[ekit] Next: split the change into pull requests of at most the cap each, or change fewer lines; then count "
            "again. A stacked layer counts from the layer under it: `--base <its own base>` (with `task-verify covers "
            "'<this command>' -- '<that one>'` when the push gate asks for this one)."])

    def test_the_cap_is_a_whole_number_of_one_or_more(self):
        self.assertEqual(mc.parse(["--base", "b", "--max-mutants", "1"]).max_mutants, 1)
        for n in ("0", "-1"):
            with self.subTest(n=n), mock.patch("sys.stderr", io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as e:
                mc.parse(["--base", "main", "--max-mutants", n])
            self.assertEqual(e.exception.code, 2)
            self.assertTrue(err.getvalue().endswith(": error: --max-mutants N: want N >= 1\n"), err.getvalue())


class Setup(unittest.TestCase):
    """the venv with R3's pinned mutmut, through r3-local's setup"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.env = t.name
        self.py = os.path.join(self.env, "venv", "bin", "python")
        self.ran = []

    def run_ok(self, argv, env=None, cwd=None):
        self.ran.append(argv)
        if argv[:3] == ["python3", "-m", "venv"]:
            os.makedirs(os.path.dirname(self.py), exist_ok=True)
            open(self.py, "w").close()
        return 0, "", ""

    def setup_once(self):
        err = io.StringIO()
        with mock.patch("sys.stderr", err), mock.patch("sys.stdout", io.StringIO()) as out:
            py = mc.mutmut_python(self.env, self.run_ok)
        self.assertEqual(out.getvalue(), "")
        return py, err.getvalue()

    def test_it_installs_r3s_pins_once_and_gives_the_venvs_python(self):
        py, _ = self.setup_once()
        self.assertEqual(py, self.py)
        self.assertEqual(self.ran, [["python3", "-m", "venv", os.path.join(self.env, "venv")],
                                    [py, "-m", "pip", "install", "--quiet", "pytest==9.2.0", "mutmut==3.8.1"]])
        self.ran.clear()
        self.assertEqual(self.setup_once(), (py, f"r3-local: env ready in {self.env}\n"))
        self.assertEqual(self.ran, [])

    def test_a_venv_whose_python_is_gone_is_set_up_again(self):
        self.setup_once()
        os.remove(self.py)
        self.ran.clear()
        self.setup_once()
        self.assertEqual(len(self.ran), 2)

    def test_a_failed_install_is_a_stop_saying_what_it_needs(self):
        with self.assertRaises(mc.Stop) as e:
            mc.mutmut_python(self.env, lambda argv, env=None, cwd=None: (1, "", "no network"))
        said = str(e.exception)
        self.assertIn("mutmut: setup failed: python3 -m venv", said)
        self.assertIn("no network", said)
        self.assertTrue(said.endswith(f"\n[ekit] Next: the first run installs mutmut 3.8.1 from PyPI into {self.env}: "
                                      "run it once with network, on Python 3.10+"), said)


class FakeMutmut:
    """mutate_file_contents and get_mutant_name as mutmut 3.8.1 has them, on MUTATED; notes where they ran"""

    def __init__(self):
        self.seen = []

    def mutate(self, name, code):
        assert os.path.isdir("src"), "mutmut wants its source_paths there"
        with open("setup.cfg") as f:
            self.seen.append((name, code, os.getcwd(), f.read()))
        return types.SimpleNamespace(mutant_names=["x_add__mutmut_1", "x_add__mutmut_2"], code=MUTATED)

    @staticmethod
    def key(path, name):
        return f"{str(path)[:-3].replace(os.sep, '.')}.{name}"


class Worker(unittest.TestCase):
    TEXTS = {"pkg/a.py": SRC, "b.py": "x = 1\n"}

    def test_it_names_each_files_mutants_and_gives_its_copy_from_a_dir_of_its_own(self):
        fake, out, was = FakeMutmut(), io.StringIO(), os.getcwd()
        self.assertEqual(mc.worker(io.StringIO(json.dumps(self.TEXTS)), out, (fake.mutate, fake.key)), 0)
        self.assertEqual(json.loads(out.getvalue()), {
            "pkg/a.py": [["pkg.a.x_add__mutmut_1", "pkg.a.x_add__mutmut_2"], MUTATED],
            "b.py": [["b.x_add__mutmut_1", "b.x_add__mutmut_2"], MUTATED]})
        self.assertEqual(os.getcwd(), was)
        self.assertEqual([s[:2] for s in fake.seen], [("pkg/a.py", SRC), ("b.py", "x = 1\n")])
        top = fake.seen[0][2]
        self.assertNotEqual(top, was)
        self.assertTrue(os.path.basename(top).startswith("ekit-mutant-count-"))
        self.assertEqual(fake.seen[0][3], "[mutmut]\nsource_paths=src\n")
        self.assertFalse(os.path.exists(top))

    def test_the_folder_is_left_and_the_file_named_when_mutmut_fails(self):
        def mutate(name, code):
            if name == "b.py":
                raise ValueError("bad source")
            return types.SimpleNamespace(mutant_names=[], code=code)
        was = os.getcwd()
        with mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(ValueError):
            mc.worker(io.StringIO(json.dumps(self.TEXTS)), io.StringIO(), (mutate, FakeMutmut.key))
        self.assertEqual(os.getcwd(), was)
        self.assertEqual(err.getvalue(), "in b.py:\n")

    def test_main_runs_the_worker_on_mutmuts_own_functions(self):
        fake = FakeMutmut()
        mutation = types.ModuleType("mutmut.mutation.file_mutation")
        mutation.mutate_file_contents = fake.mutate
        utils = types.ModuleType("mutmut.utils.format_utils")
        utils.get_mutant_name = fake.key
        names = {"mutmut": types.ModuleType("mutmut"), "mutmut.mutation": types.ModuleType("mutmut.mutation"),
                 "mutmut.mutation.file_mutation": mutation, "mutmut.utils": types.ModuleType("mutmut.utils"),
                 "mutmut.utils.format_utils": utils}
        out = io.StringIO()
        with mock.patch.dict(sys.modules, names), mock.patch("sys.stdin", io.StringIO(json.dumps({"b.py": SRC}))):
            self.assertEqual(mc.main([mc.WORKER], out=out), 0)
        self.assertEqual(json.loads(out.getvalue()), {"b.py": [["b.x_add__mutmut_1", "b.x_add__mutmut_2"], MUTATED]})


class Made(unittest.TestCase):
    """made() runs the worker in the venv's python; here a stand-in python script"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def python(self, body):
        path = os.path.join(self.dir, "python")
        with open(path, "w") as f:
            f.write(f"#!{sys.executable}\nimport json, sys\n{body}\n")
        os.chmod(path, 0o755)
        return path

    def test_it_sends_the_texts_and_reads_the_keys_and_copies(self):
        py = self.python("assert sys.argv[1:] == ['-I', %r, '--worker'], sys.argv\n"
                         "texts = json.load(sys.stdin)\n"
                         "print(json.dumps({p: [[p + '.k'], t.upper()] for p, t in texts.items()}))"
                         % os.path.abspath(mc.__file__))
        self.assertEqual(mc.made({"a.py": "x\n"}, py), {"a.py": (["a.py.k"], "X\n")})

    def test_a_worker_that_fails_is_a_stop_with_its_last_line(self):
        py = self.python("sys.stderr.write('Traceback\\nModuleNotFoundError: mutmut\\n'); sys.exit(1)")
        with self.assertRaises(mc.Stop) as e:
            mc.made({"a.py": "x\n"}, py)
        self.assertEqual(str(e.exception), "mutmut could not make the mutants: ModuleNotFoundError: mutmut")
        with self.assertRaises(mc.Stop) as e:
            mc.made({"a.py": "x\n"}, self.python("sys.exit(3)"))
        self.assertEqual(str(e.exception), "mutmut could not make the mutants: no output")
        py = self.python("sys.stderr.write('in pkg/a.py:\\nTraceback (most recent call last):\\nParserSyntaxError: bad\\n'); sys.exit(1)")
        with self.assertRaises(mc.Stop) as e:
            mc.made({"pkg/a.py": "x\n"}, py)
        self.assertEqual(str(e.exception), "mutmut could not make the mutants of pkg/a.py: ParserSyntaxError: bad")


if __name__ == "__main__":
    unittest.main()
