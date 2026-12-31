"""A surviving mutant is written from mutmut's own files (#265): the engine starts `mutmut apply` only when they do not
hold it."""
import json
import os
import re
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutmut_apply
from test_mutmut_results import Keeping, meta, write_meta
from test_mutmut_run import EDITS, HEAD, SUB1, SUB2, DiffOfSub, FakeMutmut
from test_sweep import F1, F2, G1, G2, H1, SimMutmut, SweepRepo

VERSION = "mutmut, version 3.8.1\n"
BASE = ["python", "-m", "mutmut"]
SOURCE = '''"""prices – in cents"""
RATE = 2


# what one costs
def cost(n):
    text = """
of n"""
    return n * RATE, text


class Shop:
    @staticmethod
    def open(day):
        # not on sunday
        return day != 6

    async def sell(self, n):
        return n - 1
'''
# the copies mutmut 3.8.1 writes of SOURCE: each function whole, what stands above it included, under the copy's name
COPY = '''"""prices – in cents"""
RATE = 2


# what one costs
@_mutmut_mutated(mutants_x_cost__mutmut)
def cost(n):
    text = """
of n"""
    return n * RATE, text


# what one costs
def x_cost__mutmut_orig(n):
    text = """
of n"""
    return n * RATE, text


# what one costs
def x_cost__mutmut_1(n):
    text = """XX
of nXX"""
    return n * RATE, text


class Shop:
    @staticmethod
    def x\u01c1Shop\u01c1open__mutmut_orig(day):
        # not on sunday
        return day != 6
    @staticmethod
    def x\u01c1Shop\u01c1open__mutmut_1(day):
        # not on sunday
        return day == 6

    async def x\u01c1Shop\u01c1sell__mutmut_orig(self, n):
        return n - 1

    async def x\u01c1Shop\u01c1sell__mutmut_1(self, n):
        return n + 1
'''
SPANS = {"x_cost__mutmut_orig": [11, 17], "x_cost__mutmut_1": [18, 24],
         "x\u01c1Shop\u01c1open__mutmut_orig": [28, 31], "x\u01c1Shop\u01c1open__mutmut_1": [32, 35],
         "x\u01c1Shop\u01c1sell__mutmut_orig": [36, 38], "x\u01c1Shop\u01c1sell__mutmut_1": [39, 41]}
COST, OPEN, SELL = (f"shop.x{fn}__mutmut_1" for fn in ("_cost", "\u01c1Shop\u01c1open", "\u01c1Shop\u01c1sell"))


def write(crate, path, text):
    path = os.path.join(crate, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text if isinstance(text, str) else json.dumps(text))


class Writing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crate, self.started = tmp.name, []
        self.lay()

    def lay(self, source=SOURCE, copy=COPY, index=None, names=(COST, OPEN, SELL)):
        write(self.crate, "shop.py", source)
        write(self.crate, "mutants/shop.py", copy)
        write(self.crate, "mutants/shop.py.spans", {"version": 1, "spans": SPANS} if index is None else index)
        write_meta(self.crate, "shop.py", meta(dict.fromkeys(names, 0)))

    def source(self):
        with open(os.path.join(self.crate, "shop.py"), encoding="utf-8", newline="") as f:
            return f.read()

    def apply(self, name, paths=("shop.py",), version=VERSION, verb="apply"):
        def runner(argv, cwd, limit):
            self.started.append((argv, cwd, limit))
            return 7, "asked"
        self.started = []
        return mutmut_apply.writing(runner, BASE, self.crate, paths, version)(BASE + [verb, name], self.crate, 60)

    def written(self, name, old, new, **kwargs):
        """the mutant is in the source, and nothing else in it changed; mutmut was not started"""
        before = self.source()
        self.assertEqual((self.apply(name, **kwargs), self.started), ((0, ""), []))
        self.assertEqual(before.count(old), 1)
        self.assertEqual(self.source(), before.replace(old, new))

    def asked(self, name, **kwargs):
        """mutmut is started once, what it says is the answer, and the source is as it was"""
        before = self.source()
        self.assertEqual(self.apply(name, **kwargs), (7, "asked"))
        self.assertEqual(self.started, [(BASE + ["apply", name], self.crate, 60)])
        self.assertEqual(self.source(), before)

    def test_a_function_and_a_method_are_written_as_mutmut_mutated_them(self):
        for name, old, new in ((COST, '"""\nof n"""', '"""XX\nof nXX"""'), (OPEN, "day != 6", "day == 6"),
                               (SELL, "n - 1", "n + 1")):
            with self.subTest(name=name):
                self.lay()
                self.written(name, old, new)

    def test_a_function_of_one_line_is_written(self):
        """nothing in it is indented: any file's unit is its own"""
        for source in ("def one(n): return n + 1\n", "def one(n): return n + 1\n\n\ndef two():\n\treturn 2\n"):
            with self.subTest(source=source):
                name, copies = "shop.x_one__mutmut_1", "".join(
                    f"def x_one__mutmut_{n}(n): return n {op} 1\n" for n, op in (("orig", "+"), (1, "-")))
                self.lay(source, copies + source, {"version": 1, "spans": {"x_one__mutmut_orig": [1, 1],
                                                                           "x_one__mutmut_1": [2, 2]}}, (name,))
                self.written(name, "n + 1", "n - 1")

    def test_the_file_that_holds_the_mutant_is_the_one_written(self):
        write(self.crate, "other.py", SOURCE)
        write_meta(self.crate, "other.py", meta({"other.x_cost__mutmut_1": 0}))
        self.written(SELL, "n - 1", "n + 1", paths=("other.py", "nowhere.py", "shop.py"))
        with open(os.path.join(self.crate, "other.py"), encoding="utf-8") as f:
            self.assertEqual(f.read(), SOURCE)

    def test_the_folder_the_command_is_for_is_the_one_written(self):
        """#366: a copy of the checkout, asked by the runner of the checkout itself; and it says whether it is real"""
        copy = os.path.join(self.crate, "copy")
        for name in ("shop.py", "mutants/shop.py", "mutants/shop.py.spans", "mutants/shop.py.meta"):
            with open(os.path.join(self.crate, name), encoding="utf-8", newline="") as f:
                write(copy, name, f.read())

        def runner(argv, cwd, limit):  # mutmut 3.8.1 writes the first function of a name: another one than the mutant's
            write(cwd, "shop.py", twice.replace("n * 3", "n * 4"))
            return 0, ""
        twice = SOURCE + "\n\nclass Fair:\n    def cost(self, n):\n        return n * 3\n"
        for real in (True, False):
            runner.real = real
            run = mutmut_apply.writing(runner, BASE, self.crate, ("shop.py",), VERSION)
            self.assertEqual(run.real, real)
        for source in (SOURCE, twice):
            with self.subTest(twice=source == twice):
                write(copy, "shop.py", source)
                self.assertEqual(run(BASE + ["apply", COST], copy, 60), (0, ""))
                with open(os.path.join(copy, "shop.py"), encoding="utf-8") as f:
                    self.assertEqual(f.read(), source.replace('"""\nof n"""', '"""XX\nof nXX"""'))
                self.assertEqual(self.source(), SOURCE)

    def test_every_other_command_goes_to_the_runner(self):
        self.assertEqual(self.apply(COST, verb="show"), (7, "asked"))
        self.assertEqual(self.started, [(BASE + ["show", COST], self.crate, 60)])
        self.assertEqual(self.source(), SOURCE)

    def test_another_mutmut_version_is_asked(self):
        for version in ("mutmut, version 3.8.2\n", "", "warning\n" + VERSION):
            with self.subTest(version=version):
                self.asked(COST, version=version)

    def test_a_mutant_no_file_or_two_files_name_is_asked(self):
        self.asked("shop.x_cost__mutmut_2")
        self.asked(COST, paths=())
        write_meta(self.crate, "other.py", meta({COST: 0}))
        self.asked(COST, paths=("shop.py", "other.py"))

    def test_an_index_that_does_not_say_where_the_copies_are_is_asked(self):
        for index in ("", "[]", {"version": 1}, {"version": 1, "spans": []},
                      *({"version": 1, "spans": {**SPANS, copy: at}} for copy in ("x_cost__mutmut_orig", "x_cost__mutmut_1")
                        for at in (None, [1], ["1", "2"], [1, 4]))):
            with self.subTest(index=index):
                self.lay(index=index)
                self.asked(COST)
        os.remove(os.path.join(self.crate, "mutants", "shop.py.spans"))
        self.asked(COST)
        self.lay()
        os.remove(os.path.join(self.crate, "mutants", "shop.py"))
        self.asked(COST)

    def test_a_source_whose_function_is_not_the_one_mutmut_copied_is_asked(self):
        for source in (SOURCE.replace("n * RATE", "n * 3"), SOURCE.replace("\n", "\r\n"),
                       SOURCE + "\n\nclass Fair:\n    def cost(self):\n        return 0\n"):
            with self.subTest(source=source[-60:]):
                self.lay(source=source)
                self.asked(COST)

    def test_a_name_the_source_defines_twice_is_asked_however_it_is_written(self):
        """mutmut takes the first function of that name, whatever its class"""
        for name in ("cost", "\u4fdd\u5b58"):
            for twin in ("def {}(self)", "def  {} (self)", "def \\\n        {}(self)", "def {}[T](self)"):
                with self.subTest(name=name, twin=twin):
                    source, copy = (text.replace("cost", name) for text in (SOURCE, COPY))
                    index = {copy_name.replace("cost", name): at for copy_name, at in SPANS.items()}
                    mutant = COST.replace("cost", name)
                    fair = f"\n\nclass Fair:\n    {twin.format(name)}:\n        return 0\n"
                    self.lay(source + fair, copy + fair, {"version": 1, "spans": index}, (mutant,))
                    self.asked(mutant)

    def test_a_longer_name_that_starts_the_same_is_another_function(self):
        for name in ("cost_all", "costs", "cost2", "cost\u4fdd"):
            with self.subTest(name=name):
                more = f"\n\ndef {name}():\n    return 0\n"
                self.lay(SOURCE + more, COPY + more)
                self.written(COST, '"""\nof n"""', '"""XX\nof nXX"""')

    def test_a_file_mutmut_would_write_with_other_text_is_asked(self):
        """mutmut writes the whole file anew: LF for each line end, no BOM, no form feed before a `def`, and the function
        indented as the file's first block is"""
        for old, new in (("in cents", "in\rcents"), ("RATE = 2\n", "RATE = 2\r\n"), ("RATE = 2\n", "RATE = 2\n\f"),
                         ('"""prices', '\ufeff"""prices'), ("RATE = 2\n", "RATE = 2\nif RATE:\n  RATE = 3\n"),
                         ("RATE = 2\n", "RATE = 2\nif RATE:\n\tRATE = 3\n"),
                         ("RATE = 2\n", "RATE = (\n")):  # the last: a file python cannot read
            with self.subTest(new=new):
                self.assertEqual((SOURCE.count(old), COPY.count(old)), (1, 1))
                self.lay(SOURCE.replace(old, new), COPY.replace(old, new), {"version": 1, "spans": {
                    name: [n + new.count("\n") - old.count("\n") for n in at] for name, at in SPANS.items()}})
                self.asked(COST)
                self.asked(OPEN)

    def test_a_name_that_holds_mutmuts_own_mark_is_asked(self):
        for name in ("_mutmut_cost", "cost__mutmut"):
            with self.subTest(name=name):
                source, copy, index, mutant = (json.loads(json.dumps(x).replace("cost", name))
                                               for x in (SOURCE, COPY, SPANS, COST))
                self.lay(source, copy, {"version": 1, "spans": index}, (mutant,))
                self.asked(mutant)


COPY_DEF = re.compile(r"def (x\S+__mutmut_\w+)\(")


class Indexed(Keeping):
    """a fake mutmut whose every `run` leaves all three files mutmut 3.8.1 keeps for a mutated file: its .meta, the copies
    (copies: {path: text}, for a fake that writes none) and, unless index is False, where each is (here to a blank line)"""

    def __init__(self, fake, paths, copies=None, index=True):
        super().__init__(fake)
        self.paths, self.copies, self.index = paths, copies or {}, index

    def __call__(self, argv, cwd, timeout):
        out = super().__call__(argv, cwd, timeout)
        if argv[1:2] == ["run"]:
            for path, text in self.copies.items():
                write(cwd, "mutants/" + path, text)
            for path in self.paths if self.index else ():
                with open(os.path.join(cwd, "mutants", path)) as f:
                    lines = f.read().split("\n") + [""]
                spans = {m.group(1): [i + 1, lines.index("", i)] for i, m in enumerate(map(COPY_DEF.match, lines)) if m}
                write(cwd, f"mutants/{path}.spans", {"version": 1, "spans": spans})
        return out


class R3(DiffOfSub):
    def test_a_survivors_retries_never_start_mutmut_apply(self):
        """SUB1 is caught by the whole suite with the mutant in the file, SUB2 by nothing: as when mutmut writes them"""
        sub = HEAD[HEAD.index("def sub"):]
        copy = HEAD + "".join("\n\n" + text.replace("def sub(", f"def x_sub__mutmut_{n}(") for n, text in
                              (("orig", sub), (1, sub.replace(*EDITS[SUB1])), (2, sub.replace(*EDITS[SUB2]))))
        said, applied = [], []
        for index in (False, True):
            fake = FakeMutmut({SUB1: "survived", SUB2: "survived"}, edits=EDITS, suite_fails_on=(EDITS[SUB1][1],))
            check, entries, _ = self.r3(Indexed(fake, ["calc.py"], {"calc.py": copy}, index))
            check.pop("timing")
            said.append((check, entries, [source for _, source in fake.suite_runs]))
            applied.append(sorted(fake.applied))
        self.assertEqual(applied, [[SUB1, SUB2], []])
        self.assertEqual(said[1], said[0])
        check, entries, sources = said[1]
        self.assertEqual((check["status"], [e["line"] for e in entries]), ("fail", [7]))
        self.assertIn("1 more caught only by the whole suite", check["note"])
        self.assertEqual(sources[0], HEAD)
        self.assertEqual(sorted(sources[1:]), sorted(HEAD.replace(*EDITS[n]) for n in (SUB1, SUB2)))


class Sweep(SweepRepo):
    def test_a_sweeps_retries_never_start_mutmut_apply(self):
        statuses = {F1: "survived", F2: "survived", G1: "no tests", H1: "survived"}
        said, applied = [], []
        for index in (False, True):
            fake = SimMutmut(statuses, suite_kills=("a >= b",))
            said.append((self.sweep(Indexed(fake, ["src/calc.py", "src/text.py"], index=index), record_in=False),
                         fake.suite_runs))
            applied.append(set(fake.applied))
        self.assertEqual(applied, [{F1, F2, G1, H1}, set()])
        self.assertEqual(said[1], said[0])
        self.assertEqual({v["mutant"]: v["verdict"] for v in said[1][0]["verdicts"]},
                         {F1: "caught", F2: "missed", G1: "missed", G2: "caught", H1: "missed"})


if __name__ == "__main__":
    unittest.main()
