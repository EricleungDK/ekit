"""#258: in the mutated copy of a large file only the functions the diff touches keep their mutants. mutmut 3.8.1 writes a
whole copy of a function per mutant, and python 3.12 and 3.14 read such a file in time that grows with the square of its
size. R3 has mutmut generate the files as it does (GENERATE), empties the lines of the other functions' mutants, and the
listing after it generates nothing: a mutated copy newer than its source stays. mutmut lists from `.meta`, which keeps
every mutant.

mutmut is a fake here: it writes a mutated file as mutmut 3.8.1 lays one out (combine_mutations_to_source in its
mutation/file_mutation.py), and its spans and meta."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit
from scripts.mech_review import mutant_copies
from test_mutmut_run import SUB1, SUB2
from test_r3_stats import STATUSES, Handoff, StatsMutmut

VERSION = "mutmut, version 3.8.1\n"
PYTHON = ["/venv/bin/python", "-c"]
SOURCE = '''"""a module"""


def add(a, b):
    return a + b


class Calc:
    def add(self, a):
        """adds
        a"""
        return self.n + a

    def sub(self, a):
        return self.n - a


def sub(a, b):
    return a - b
'''
# each function's mutants: (mangled name, indent, its def line's words, its body, the bodies of its mutants)
ADD, CALC_ADD, CALC_SUB, SUB = "x_add", "x\u01c1Calc\u01c1add", "x\u01c1Calc\u01c1sub", "x_sub"
BODY = {ADD: ("(a, b)", ["return a + b"], [["return a - b"], ["return None"]]),
        CALC_ADD: ("(self, a)", ['"""adds', 'a"""', "return self.n + a"],
                   [['"""adds', 'a"""', "return self.n - a"], ['"""adds', 'a"""', "return None"]]),
        CALC_SUB: ("(self, a)", ["return self.n - a"], [["return self.n + a"]]),
        SUB: ("(a, b)", ["return a - b"], [["return a + b"], ["return None"]])}


def mutated():
    """(the text of the mutated file, {function name: [first line, last line]}) of SOURCE"""
    lines, spans = ['"""a module"""', "from mutmut.mutation.trampoline import wrap_in_trampoline as _mutmut_mutated"], {}

    def functions(fn, indent):
        args, body, mutants = BODY[fn]
        plain = fn.rpartition("\u01c1")[2] if "\u01c1" in fn else fn[2:]
        lines.extend([f"{indent}@_mutmut_mutated(mutants_{fn}__mutmut)", f"{indent}def {plain}{args}:"]
                     + [f"{indent}    {line}" for line in body])
        for n, text in [("orig", body)] + [(i + 1, m) for i, m in enumerate(mutants)]:
            first = len(lines) + 1
            lines.extend(["", f"{indent}def {fn}__mutmut_{n}{args}:"] + [f"{indent}    {line}" for line in text])
            spans[f"{fn}__mutmut_{n}"] = [first, len(lines)]

    def entries(fn, scope=""):
        name = f"mutants_{fn}__mutmut"
        lines.extend(["", f"{name}['_mutmut_orig'] = {scope}{fn}__mutmut_orig # type: ignore # mutmut generated"])
        lines.extend(f"{name}['{fn}__mutmut_{i + 1}'] = {scope}{fn}__mutmut_{i + 1} # type: ignore # mutmut generated"
                     for i in range(len(BODY[fn][2])))

    lines.append(f"mutants_{ADD}__mutmut: MutantDict = {{}}  # type: ignore")
    functions(ADD, "")
    entries(ADD)
    lines.extend(f"mutants_{fn}__mutmut: MutantDict = {{}}  # type: ignore" for fn in (CALC_ADD, CALC_SUB))
    lines.extend(["", "class Calc:", "    n = 5"])
    functions(CALC_ADD, "    ")
    functions(CALC_SUB, "    ")
    entries(CALC_ADD, "Calc.")
    entries(CALC_SUB, "Calc.")
    lines.append(f"mutants_{SUB}__mutmut: MutantDict = {{}}  # type: ignore")
    functions(SUB, "")
    entries(SUB)
    return "\n".join(lines) + "\n", spans


def write(path, text, at=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if at is not None:
        os.utime(path, ns=(at, at))


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def generate(crate, paths, now=10 ** 18):
    """what GENERATE leaves in mutants/ for paths"""
    code, spans = mutated()
    for path in paths:
        copy = os.path.join(crate, "mutants", path)
        write(copy, code, now)
        names = {f"pkg.{name}": None for name in spans if not name.endswith("_orig")}
        write(copy + ".meta", json.dumps({"exit_code_by_key": names}), now + 1)
        write(copy + ".spans", json.dumps({"version": 1, "spans": spans}), now + 2)


def loaded(text):
    """{function: the names in its table of mutants} of a mutated file's text, run as a module"""
    body = text.replace("from mutmut.mutation.trampoline import wrap_in_trampoline as _mutmut_mutated", "")
    space = {"_mutmut_mutated": lambda table: lambda f: f, "MutantDict": dict}
    exec(compile(body, "mutated", "exec"), space)
    return {fn: list(space[f"mutants_{fn}__mutmut"]) for fn in BODY}


class Copies(unittest.TestCase):
    PATHS = ["pkg/a.py", "b.py"]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crate, self.calls = tmp.name, []
        for path in self.PATHS:
            write(os.path.join(self.crate, path), SOURCE + "#" * mutant_copies.LARGE)

    def run_it(self, touched=(CALC_SUB,), rc=0, make=generate, version=VERSION, budget=60):
        def runner(argv, cwd, timeout):
            self.calls.append((argv, cwd, timeout))
            make(self.crate, self.PATHS)
            return rc, ""
        return mutant_copies.keep_touched(runner, PYTHON, self.crate, version, self.PATHS,
                                          lambda name: name.rpartition("__mutmut_")[0] not in touched, budget)

    def copy(self, path="pkg/a.py"):
        return os.path.join(self.crate, "mutants", path)

    def test_only_the_touched_functions_keep_their_mutants(self):
        for touched in ([CALC_SUB], [ADD], [SUB, CALC_ADD], []):
            with self.subTest(touched=touched):
                self.run_it(touched)
                for path in self.PATHS:
                    self.assertEqual(loaded(read(self.copy(path))), {
                        fn: ["_mutmut_orig"] + [f"{fn}__mutmut_{i + 1}" for i in range(len(BODY[fn][2])) if fn in touched]
                        for fn in BODY})
                shutil.rmtree(os.path.join(self.crate, "mutants"))

    def test_what_stays_is_on_its_line(self):
        # mutmut's spans say where a function is: `mutmut apply` cuts the mutant out of the file by them
        self.run_it()
        was, spans = mutated()
        was, now = was.split("\n"), read(self.copy()).split("\n")
        self.assertEqual(len(now), len(was))
        self.assertEqual(json.loads(read(self.copy() + ".spans"))["spans"], spans)
        for name, (first, last) in spans.items():
            fn, _, n = name.rpartition("__mutmut_")
            stays = fn == CALC_SUB or n == "orig"
            self.assertEqual(now[first - 1:last], was[first - 1:last] if stays else [""] * (last - first + 1), name)
        gone = [i for i, line in enumerate(was) if now[i] != line]
        self.assertTrue(all(now[i] == "" for i in gone))
        self.assertTrue(all("__mutmut_1" in was[i] or "__mutmut_2" in was[i] or was[i].startswith("    ") for i in gone))

    def test_mutmuts_list_keeps_every_mutant(self):
        self.run_it()
        self.assertEqual(list(json.loads(read(self.copy() + ".meta"))["exit_code_by_key"]),
                         [f"pkg.{name}" for name in mutated()[1] if not name.endswith("_orig")])

    def test_the_file_keeps_its_time_and_mode(self):
        # newer than its source (mutmut then leaves it) and not newer than its .meta (it is then handed to the shards)
        def script(crate, paths):
            generate(crate, paths)
            os.chmod(self.copy(), 0o755)
        self.run_it(make=script)
        got = os.stat(self.copy())
        self.assertEqual((got.st_mtime_ns, stat.S_IMODE(got.st_mode)), (10 ** 18, 0o755))

    def test_mutmuts_python_generates_in_the_crate_within_the_budget(self):
        self.run_it(budget=7)
        self.assertEqual(self.calls, [(PYTHON + [mutant_copies.GENERATE], self.crate, 7)])

    def test_the_listing_has_what_the_budget_has_left(self):
        for budget, left in ((60, 45), (15.5, 1), (None, None)):
            with self.subTest(budget=budget), mock.patch.object(mutant_copies, "time") as clock:
                clock.monotonic.side_effect = [100, 115]
                self.assertEqual(self.run_it(budget=budget), left)
                shutil.rmtree(os.path.join(self.crate, "mutants"))

    def test_nothing_runs_when_no_file_is_large(self):
        for size, runs in ((mutant_copies.LARGE - 1, 0), (mutant_copies.LARGE, 1)):
            with self.subTest(size=size):
                write(os.path.join(self.crate, "pkg/a.py"), "#")
                write(os.path.join(self.crate, "b.py"), "#" * size)
                self.assertEqual(self.run_it() == 60, not runs)  # with nothing run, the whole budget is left
                self.assertEqual(len(self.calls), runs)

    def test_a_source_that_is_no_file_is_not_large(self):
        for path in self.PATHS:
            os.remove(os.path.join(self.crate, path))
        os.symlink("nowhere", os.path.join(self.crate, "b.py"))
        self.assertEqual((self.run_it(), self.calls), (60, []))

    def test_another_mutmut_makes_its_own(self):
        self.run_it(version="mutmut, version 3.8.2\n")
        self.assertEqual(self.calls, [])

    def test_files_already_there_are_left_alone(self):
        # the baseline's, handed to a shard
        write(self.copy(), "the baseline's")
        self.run_it()
        self.assertEqual((self.calls, read(self.copy())), ([], "the baseline's"))

    def test_mutmut_starts_afresh_when_the_files_are_not_all_right(self):
        def without(kind):
            def make(crate, paths):
                generate(crate, paths)
                os.remove(self.copy("b.py") + kind)
            return make

        def spans(text):
            def make(crate, paths):
                generate(crate, paths)
                write(self.copy("b.py") + ".spans", text)
            return make
        cases = {"failed": dict(rc=1), "late": dict(rc="timeout"), "not started": dict(rc=None),
                 "nothing written": dict(rc=1, make=lambda crate, paths: None),
                 "no file": dict(make=without("")), "no spans": dict(make=without(".spans")),
                 "spans cut short": dict(make=spans('{"spa')), "other spans": dict(make=spans("{}"))}
        for what, how in cases.items():
            with self.subTest(what):
                self.run_it(**how)
                self.assertFalse(os.path.exists(os.path.join(self.crate, "mutants")))
                self.assertEqual(read(os.path.join(self.crate, "b.py"))[:len(SOURCE)], SOURCE)


class Script(unittest.TestCase):
    """GENERATE itself, on a stand-in for mutmut's package: it writes b.py's mutated file, as given, and notes its steps"""

    MAIN = '''import ast, json, os, shutil
from pathlib import Path
def note(*step):
    with open("said.json", "a") as f:
        f.write(json.dumps(step) + "\\n")
def copy_src_dir():
    note("copied", os.path.isdir("mutants"))
def create_mutants(children):
    note("generated", children, ast.parse("def x(:"))
    for name in ("b.py", "b.py.spans"):
        shutil.copy(os.path.join("..", name), os.path.join("mutants", name))
def walk_mutatable_files():
    return [Path("b.py")]
'''

    def script(self, code, spans, version="3.8.1"):
        """(exit code, the steps noted) of GENERATE when mutmut writes this file"""
        with tempfile.TemporaryDirectory() as top:
            crate, site = os.path.join(top, "crate"), os.path.join(top, "site")
            write(os.path.join(top, "b.py"), code)
            write(os.path.join(top, "b.py.spans"), json.dumps({"version": 1, "spans": spans}))
            write(os.path.join(site, "mutmut", "__init__.py"), "")
            write(os.path.join(site, "mutmut", "__main__.py"), self.MAIN)
            write(os.path.join(site, f"mutmut-{version}.dist-info", "METADATA"), f"Name: mutmut\nVersion: {version}\n")
            write(os.path.join(crate, "mutmut.py"), "raise SystemExit('the repo has a module of that name')")
            r = subprocess.run([sys.executable, "-c", mutant_copies.GENERATE], cwd=crate, capture_output=True, text=True,
                               env={**os.environ, "PYTHONPATH": site})
            said = os.path.join(crate, "said.json")
            return r.returncode, [json.loads(line) for line in read(said).splitlines()] if os.path.exists(said) else []

    STEPS = [["copied", True], ["generated", os.cpu_count() or 4, None]]

    def test_it_copies_the_sources_then_generates_without_mutmuts_check_of_the_whole_file(self):
        self.assertEqual(self.script(*mutated()), (0, self.STEPS))

    def test_a_mutant_that_is_no_python_fails_it_wherever_it_is(self):
        # as in mutmut's own check: a function the diff does not touch counts too, and so does the rest of the file
        code, spans = mutated()
        lines = code.split("\n")
        for name in (f"{ADD}__mutmut_2", f"{CALC_SUB}__mutmut_1", f"{SUB}__mutmut_orig"):
            with self.subTest(name):
                last = spans[name][1]
                broken = lines[:last - 1] + [lines[last - 1] + " +"] + lines[last:]
                self.assertEqual(self.script("\n".join(broken), spans), (1, self.STEPS))
        self.assertEqual(self.script(code + "x = (", spans), (1, self.STEPS))

    def test_another_mutmut_in_that_python_generates_nothing(self):
        self.assertEqual(self.script(*mutated(), version="3.8.0"), (1, []))


class Generating(StatsMutmut):
    """StatsMutmut on the repo's calc.py: GENERATE writes the mutated file, and so does a `run` that finds none. seen: the
    mutated file each `run` works with, and its limit."""

    def __init__(self, statuses, generate_s=30, **kw):
        super().__init__(statuses, **kw)
        self.generate_s, self.scripts, self.seen = generate_s, [], []

    def __call__(self, argv, cwd, timeout):
        copy = os.path.join(cwd, "mutants", "calc.py")
        if argv[-1] == mutant_copies.GENERATE:
            self.scripts.append(argv[:-1])
            self.clock.now += self.generate_s
            self.make(cwd)
            return 0, ""
        if argv[1:2] == ["run"]:
            if not os.path.exists(copy):
                self.make(cwd)
            self.seen.append((read(copy), timeout))
        return super().__call__(argv, cwd, timeout)

    def make(self, cwd):
        code, spans = mutated()
        copy = os.path.join(cwd, "mutants", "calc.py")
        write(copy, code)
        write(copy + ".meta", '{"exit_code_by_key": {}}')
        write(copy + ".spans", json.dumps({"version": 1, "spans": spans}))


class Steps(Handoff):
    """the two steps that have mutmut list its mutants, on DiffOfSub's repo (its diff changes `sub` alone)"""

    @staticmethod
    def timed(step, fake):
        with mock.patch.object(mutant_copies, "time", fake.clock):
            return step(fake)

    def both(self, step):
        """step's (JSON without its seconds, fake) with calc.py a large file, and without"""
        out = []
        for large in (1, 10 ** 9):
            fake = Generating(STATUSES)
            with mock.patch.object(mutant_copies, "LARGE", large):
                got = self.timed(step, fake)
            got["checks"]["R3"].pop("timing", None)
            out.append((got, fake))
        return out

    def assert_touched_only(self, step):
        (got, fake), (want, plain) = self.both(step)
        self.assertEqual(got, want)
        self.assertEqual((len(fake.scripts), len(plain.scripts)), (1, 0))
        # the repo's calc.py has no class Calc: whether the diff touches its methods is not known, so they stay
        self.assertEqual({k: len(v) - 1 for k, v in loaded(fake.seen[0][0]).items()},
                         {ADD: 0, CALC_ADD: 2, CALC_SUB: 1, SUB: 2})
        self.assertEqual({k: len(v) - 1 for k, v in loaded(plain.seen[0][0]).items()},
                         {ADD: 2, CALC_ADD: 2, CALC_SUB: 1, SUB: 2})
        self.assertEqual((fake.seen[0][1], plain.seen[0][1]), (570, 600))  # the listing gets what the budget has left

    def test_the_baselines_listing_works_on_the_touched_functions(self):
        self.assert_touched_only(self.baseline_cli)

    def test_a_shards_own_listing_works_on_the_touched_functions(self):
        self.assert_touched_only(self.shard)

    def test_the_python_of_the_mutmut_command_generates(self):
        # the first python3 on PATH may have no mutmut, or another one
        mutmut = os.path.join(os.path.dirname(self.stats), "mutmut")
        write(mutmut, "#!/venv/bin/python3\n")
        os.chmod(mutmut, 0o755)
        for step in (self.baseline_cli, self.shard):
            fake = Generating(STATUSES)
            with mock.patch.object(mutant_copies, "LARGE", 1):
                self.timed(lambda fake: step(fake, "--mutants-cmd", mutmut), fake)
            self.assertEqual(fake.scripts, [["/venv/bin/python3", "-c"]])

    def test_files_made_for_another_base_are_not_used(self):
        # which functions keep their mutants depends on the diff; mutmut's stats do not
        base = Generating(STATUSES)
        with mock.patch.object(mutant_copies, "LARGE", 1):
            self.timed(self.baseline_cli, base)
        key = os.path.join(self.stats, "ekit-r3-stats-key.json")
        for theirs, untouched in (({}, 0), ({"merge_base": "another"}, 2)):
            with self.subTest(theirs):
                write(key, json.dumps({**json.loads(read(key)), **theirs}))
                fake = Generating(STATUSES)
                got = self.shard(fake, "--stats-in", self.stats)
                self.assertIn("stats from the baseline", got["checks"]["R3"]["note"])
                self.assertEqual(len(loaded(fake.seen[0][0])[ADD]) - 1, untouched)

    def test_a_generation_that_took_the_whole_budget_leaves_the_listing_one_second(self):
        fake = Generating(STATUSES, generate_s=900)
        with mock.patch.object(mutant_copies, "LARGE", 1):
            self.timed(self.shard, fake)
        self.assertEqual(fake.seen[0][1], 1)


if __name__ == "__main__":
    unittest.main()
