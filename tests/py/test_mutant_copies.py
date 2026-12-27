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
from scripts.mech_review import mutant_copies, mutants
from scripts.mech_review.gitio import Review, merge_base
from scripts.mech_review.stack import ADAPTERS
from test_mutmut_run import SUB1, SUB2
from test_r3_stats import STATUSES, Handoff, StatsMutmut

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


def _mutmut_run():
    return 1
'''
# each function's mutants: (mangled name, indent, its def line's words, its body, the bodies of its mutants)
ADD, CALC_ADD, CALC_SUB, SUB = "x_add", "x\u01c1Calc\u01c1add", "x\u01c1Calc\u01c1sub", "x_sub"
RUN = "x__mutmut_run"  # mutmut's own mark is in the function's name
BODY = {ADD: ("(a, b)", ["return a + b"], [["return a - b"], ["return None"]]),
        CALC_ADD: ("(self, a)", ['"""adds', 'a"""', "return self.n + a"],
                   [['"""adds', 'a"""', "return self.n - a"], ['"""adds', 'a"""', "return None"]]),
        CALC_SUB: ("(self, a)", ["return self.n - a"], [["return self.n + a"]]),
        SUB: ("(a, b)", ["return a - b"], [["return a + b"], ["return None"]]),
        RUN: ("()", ["return 1"], [["return 2"]])}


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
    for fn in (SUB, RUN):
        lines.append(f"mutants_{fn}__mutmut: MutantDict = {{}}  # type: ignore")
        functions(fn, "")
        entries(fn)
    return "\n".join(lines) + "\n", spans


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def generate(copy):
    """the three files mutmut leaves in mutants/ for one it mutated"""
    code, spans = mutated()
    write(copy, code)
    write(copy + ".meta", '{"exit_code_by_key": {}}')
    write(copy + ".spans", json.dumps({"version": 1, "spans": spans}))


def loaded(text):
    """{function: the names in its table of mutants} of a mutated file's text, run as a module"""
    body = text.replace("from mutmut.mutation.trampoline import wrap_in_trampoline as _mutmut_mutated", "")
    space = {"_mutmut_mutated": lambda table: lambda f: f, "MutantDict": dict}
    exec(compile(body, "mutated", "exec"), space)
    return {fn: list(space[f"mutants_{fn}__mutmut"]) for fn in BODY}


class Copies(unittest.TestCase):
    """shrink and large, on a mutated file"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.copy = tmp.name, os.path.join(tmp.name, "a.py")

    def shrink(self, touched=(CALC_SUB,)):
        generate(self.copy)
        return mutant_copies.shrink(self.copy, lambda name: name.rpartition("__mutmut_")[0] not in touched)

    def test_only_the_touched_functions_keep_their_mutants(self):
        for touched in ([CALC_SUB], [ADD], [SUB, CALC_ADD], [RUN], [], list(BODY)):
            with self.subTest(touched=touched):
                self.assertIs(self.shrink(touched), True)
                self.assertEqual(loaded(read(self.copy)), {
                    fn: ["_mutmut_orig"] + [f"{fn}__mutmut_{i + 1}" for i in range(len(BODY[fn][2])) if fn in touched]
                    for fn in BODY})

    def test_what_stays_is_on_its_line(self):
        # mutmut's spans say where a function is: `mutmut apply` cuts the mutant out of the file by them
        self.shrink()
        was, spans = mutated()
        was, now = was.split("\n"), read(self.copy).split("\n")
        self.assertEqual(len(now), len(was))
        for name, (first, last) in spans.items():
            fn, _, n = name.rpartition("__mutmut_")
            stays = fn == CALC_SUB or n == "orig"
            self.assertEqual(now[first - 1:last], was[first - 1:last] if stays else [""] * (last - first + 1), name)
        gone = [i for i, line in enumerate(was) if now[i] != line]
        self.assertTrue(all(now[i] == "" for i in gone))
        self.assertTrue(all("__mutmut_1" in was[i] or "__mutmut_2" in was[i] or was[i].startswith("    ") for i in gone))

    def test_the_file_keeps_its_time_and_mode(self):
        # newer than its source (mutmut then leaves it) and not newer than its .meta (it is then handed to the shards)
        generate(self.copy)
        os.chmod(self.copy, 0o755)
        os.utime(self.copy, ns=(10 ** 18, 10 ** 18))
        self.assertTrue(mutant_copies.shrink(self.copy, lambda name: True))
        got = os.stat(self.copy)
        self.assertEqual((got.st_mtime_ns, stat.S_IMODE(got.st_mode)), (10 ** 18, 0o755))

    def test_a_file_that_does_not_read_as_mutmuts_is_refused(self):
        for spans in (None, '{"spa', "{}"):
            with self.subTest(spans=spans):
                generate(self.copy)
                os.remove(self.copy + ".spans")
                if spans:
                    write(self.copy + ".spans", spans)
                self.assertIs(mutant_copies.shrink(self.copy, lambda name: True), False)

    def test_a_large_file_is_one_of_that_many_bytes(self):
        path = os.path.join(self.dir, "b.py")
        os.symlink("nowhere", path)
        self.assertFalse(mutant_copies.large(path))
        os.remove(path)
        for size, is_large in ((mutant_copies.LARGE - 1, False), (mutant_copies.LARGE, True)):
            write(path, "#" * size)
            self.assertEqual(mutant_copies.large(path), is_large)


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
    """StatsMutmut that mutates calc.py and these files: GENERATE writes their mutated files, and ends as `ends` says, and
    so does a `run` that finds none. scripts: the argv of each GENERATE, its script left out. seen: calc.py's mutated file
    as each `run` finds it, and the run's limit."""

    def __init__(self, statuses, files=(), ends=lambda cwd: 0, generate_s=30, **kw):
        super().__init__(statuses, **kw)
        self.files, self.ends, self.generate_s, self.scripts, self.seen = ("calc.py", *files), ends, generate_s, [], []

    def __call__(self, argv, cwd, timeout):
        if argv[-1] == mutant_copies.GENERATE:
            self.scripts.append(argv[:-1])
            self.limit = timeout
            self.clock.now += self.generate_s
            self.make(cwd)
            return self.ends(cwd), ""
        if argv[1:2] == ["run"]:
            if not os.path.exists(os.path.join(cwd, "mutants", "calc.py")):
                self.make(cwd)
            self.copies = [loaded(read(os.path.join(cwd, "mutants", name))) for name in self.files]
            self.seen.append((self.copies[0], timeout))
        return super().__call__(argv, cwd, timeout)

    def make(self, cwd):
        for name in self.files:
            generate(os.path.join(cwd, "mutants", name))


class Steps(Handoff):
    """the baseline and a shard, on DiffOfSub's repo (its diff changes `sub` alone)"""

    ALL = {fn: len(BODY[fn][2]) for fn in BODY}
    # the repo's calc.py has no class Calc and no _mutmut_run: whether the diff touches them is not known, so they stay
    TOUCHED = dict(ALL, **{ADD: 0})

    def go(self, step, fake, large=1):
        with mock.patch.object(mutant_copies, "LARGE", large):
            got = step(fake)
        got["checks"]["R3"].pop("timing", None)
        return got

    def mutants_of(self, fake):
        return {fn: len(names) - 1 for fn, names in fake.seen[0][0].items()}

    def test_the_baselines_listing_works_on_the_touched_functions(self):
        fake, plain = Generating(STATUSES), Generating(STATUSES)
        self.assertEqual(self.go(self.baseline_cli, fake), self.go(self.baseline_cli, plain, large=10 ** 9))
        self.assertEqual((len(fake.scripts), len(plain.scripts)), (1, 0))
        self.assertEqual((self.mutants_of(fake), self.mutants_of(plain)), (self.TOUCHED, self.ALL))
        # the listing gets what the budget has left
        self.assertEqual((fake.limit, fake.seen[0][1], plain.seen[0][1]), (600, 570, 600))

    def test_a_shard_without_the_baselines_files_has_mutmut_make_its_own(self):
        fake = Generating(STATUSES)
        self.go(self.shard, fake)
        self.assertEqual((fake.scripts, self.mutants_of(fake)), ([], self.ALL))

    def test_another_mutmut_makes_its_own(self):
        # the command's own word: the python that would generate may have another one
        fake = Generating(STATUSES, version="mutmut, version 3.8.0")
        self.go(self.baseline_cli, fake)
        self.assertEqual((fake.scripts, self.mutants_of(fake)), ([], self.ALL))

    def test_each_changed_file_is_done_when_one_is_large(self):
        self.head_files({"other.py": "def other():\n    return 1\n" + "#" * 999})
        fake = Generating(STATUSES, files=["other.py"])
        self.go(self.baseline_cli, fake, large=999)
        self.assertEqual([len(tables[ADD]) - 1 for tables in fake.copies], [0, 0])

    def test_mutmut_starts_afresh_when_the_files_are_not_all_right(self):
        def spoiled(cwd):
            os.remove(os.path.join(cwd, "mutants", "calc.py.spans"))
            return 0
        want = self.go(self.baseline_cli, Generating(STATUSES), large=10 ** 9)
        for what, ends in {"failed": lambda cwd: 1, "late": lambda cwd: "timeout", "not started": lambda cwd: None,
                           "not all written": spoiled}.items():
            with self.subTest(what):
                fake = Generating(STATUSES, ends=ends)
                self.assertEqual(self.go(self.baseline_cli, fake), want)
                self.assertEqual((len(fake.scripts), self.mutants_of(fake)), (1, self.ALL))

    def test_a_generation_that_leaves_no_folder_is_no_error(self):
        # it stops before it makes one when that python has no mutmut
        fake = Generating(STATUSES, ends=lambda cwd: shutil.rmtree(os.path.join(cwd, "mutants")) or 1)
        self.go(self.baseline_cli, fake)
        self.assertEqual(self.mutants_of(fake), self.ALL)

    def test_the_python_of_the_mutmut_command_generates(self):
        # the first python3 on PATH may have no mutmut, or another one
        mutmut = os.path.join(os.path.dirname(self.stats), "mutmut")
        write(mutmut, "#!/venv/bin/python3\n")
        os.chmod(mutmut, 0o755)
        fake = Generating(STATUSES)
        self.go(lambda fake: self.baseline_cli(fake, "--mutants-cmd", mutmut), fake)
        self.assertEqual(fake.scripts, [["/venv/bin/python3", "-c"]])

    def test_files_made_for_another_base_are_not_used(self):
        # which functions keep their mutants depends on the diff; mutmut's stats do not
        self.go(self.baseline_cli, Generating(STATUSES))
        key = os.path.join(self.stats, "ekit-r3-stats-key.json")
        for theirs, untouched in (({}, 0), ({"merge_base": "another"}, 2)):
            with self.subTest(theirs):
                write(key, json.dumps({**json.loads(read(key)), **theirs}))
                fake = Generating(STATUSES)
                got = self.go(lambda fake: self.shard(fake, "--stats-in", self.stats), fake, large=10 ** 9)
                self.assertIn("stats from the baseline", got["checks"]["R3"]["note"])
                self.assertEqual(len(fake.seen[0][0][ADD]) - 1, untouched)

    def test_a_generation_that_took_the_whole_budget_leaves_the_listing_one_second(self):
        fake = Generating(STATUSES, generate_s=900)
        self.go(self.baseline_cli, fake)
        self.assertEqual(fake.seen[0][1], 1)

    def test_without_a_budget_neither_has_a_limit(self):
        fake = Generating(STATUSES)
        with mock.patch.object(mutant_copies, "LARGE", 1):
            _, head, mb = merge_base(self.repo, "HEAD~1", "HEAD")
            mutants.baseline(Review(self.repo, mb, head, ADAPTERS["python"](), ["tests/**"], "."), runner=fake)
        self.assertEqual((len(fake.scripts), fake.limit, fake.seen[0][1]), (1, None, None))


if __name__ == "__main__":
    unittest.main()
