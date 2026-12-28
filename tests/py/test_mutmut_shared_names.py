"""#273: a survivor is tried in the method it belongs to, whichever class of the file that is. mutmut 3.8.1's `apply`
writes it into the first function of its name; a mutant whose place is not certain is reported, never counted as caught.

mutmut is Shop, a stand-in that leaves the files mutmut 3.8.1 does and has its `apply`; the suite it is asked to run
is a python check, run on the file as it is then."""
import ast
import fnmatch
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, mutmut_apply
from test_mutmut_results import meta, write_meta
from test_mutmut_run import git
from test_r3_unconfirmed import Cli, Clock, mutation
from test_sweep import SweepRepo

VERSION = "mutmut, version 3.8.1"
BASE = ["python", "-m", "mutmut"]
CART = "class Cart:\n    def total(self, a, b):\n        return a * b\n"
ORDER = "class Order:\n    def total(self, a, b):\n        return a + b\n"
INVOICE = "class Invoice:\n    def total(self, a, b):\n        return a * b + 5\n"
OLD, MINUS, DIVIDED = "a * b + 5", "a * b - 5", "a / b + 5"
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def defined(source):
    """[(class or None, function's node)] in the order mutmut's `apply` looks for a name"""
    out = []
    for node in ast.parse(source).body:
        out += [(None, node)] if isinstance(node, DEFS) else []
        out += [(node.name, m) for m in node.body if isinstance(m, DEFS)] if isinstance(node, ast.ClassDef) else []
    return out


def top(lines, node):
    """the index of a function's first line: what stands above its `def` is part of it, for mutmut"""
    at = node.lineno - 1
    while at and lines[at - 1].strip()[:1] in ("", "@", "#"):
        at -= 1
    return at


def spliced(source, node, text):
    lines = source.split("\n")
    lines[top(lines, node):node.end_lineno] = text.split("\n")
    return "\n".join(lines)


class Shop:
    """mutmut for one file. edits: [(class or None, function, old, new)], a mutant each, of the last definition of that
    name; check: what the suite asserts, given the file's names."""

    def __init__(self, path, edits, check=lambda names: None):
        self.path, self.edits, self.check, self.clock, self.applied, self.copies = path, edits, check, Clock(), [], {}

    def read(self, cwd):
        with open(os.path.join(cwd, self.path), encoding="utf-8") as f:
            return f.read().lstrip("\ufeff")

    def mutate(self, cwd):
        """the files mutmut leaves: every copy, its lines, and the names of the mutants"""
        source, text, spans = self.read(cwd), "", {}
        for cls, fn, old, new in self.edits:
            node = [n for c, n in defined(source) if (c, n.name) == (cls, fn)][-1]
            lines = source.split("\n")
            was = "\n".join(lines[top(lines, node):node.end_lineno])
            stem = f"x\u01c1{cls}\u01c1{fn}" if cls else f"x_{fn}"
            number = sum(1 for c in self.copies if c.rpartition("__mutmut_")[0] == stem) + 1
            self.copies[f"{stem}__mutmut_{number}"] = was.replace(old, new)
            for copy, body in ((f"{stem}__mutmut_orig", was), (f"{stem}__mutmut_{number}", was.replace(old, new))):
                text += f"\n\nclass {cls}:\n" if cls else "\n\n"
                first = text.count("\n") + 1
                text += body.replace(f"def {fn}", f"def {copy}", 1) + "\n"
                spans[copy] = [first, text.count("\n")]
        path = os.path.join(cwd, "mutants", self.path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for name, data in ((path, text), (path + ".spans", json.dumps({"version": 1, "spans": spans}))):
            with open(name, "w", encoding="utf-8") as f:
                f.write(data)
        write_meta(cwd, self.path, meta(dict.fromkeys(self.names(), 0)))

    def names(self):
        return [f"{self.path[:-3].replace('/', '.')}.{copy}" for copy in self.copies]

    def apply(self, name, cwd):
        """into the first function of that name, whatever its class, and the file written anew with LF line ends"""
        self.applied.append(name)
        copy, source = name.rpartition(".")[2], self.read(cwd)
        fn = copy.rpartition("__mutmut_")[0].rpartition("\u01c1")[2]
        fn = fn if "\u01c1" in copy else fn[2:]
        node = next(n for _, n in defined(source) if n.name == fn)
        with open(os.path.join(cwd, self.path), "w", encoding="utf-8", newline="") as f:
            f.write(spliced(source, node, self.copies[copy]))
        return 0, ""

    def suite(self, cwd):
        names = {}
        try:
            exec(compile(self.read(cwd), self.path, "exec"), names)
            self.check(names)
        except Exception:
            return 1, "1 failed"
        return 0, "passed"

    def __call__(self, argv, cwd, timeout):
        if argv[:len(mutants.SUITE)] == mutants.SUITE:
            return self.suite(cwd)
        if argv[1] == "--version":
            return 0, VERSION
        if argv[-2] == "apply":
            return self.apply(argv[-1], cwd)
        if argv[1] == "results":
            return 0, "".join(f"    {n}: survived\n" for n in self.names())
        if not self.copies:
            self.mutate(cwd)
        if any(fnmatch.fnmatchcase(n, pat) for pat in argv[2:] for n in self.names()):
            return 0, "done"
        return 1, mutants.NO_MATCH


def total(cls, want=None):
    """a check: cls's total(3, 4) is want, or anything but None"""
    def check(names):
        got = names[cls]().total(3, 4)
        assert got is not None if want is None else got == want
    return check


def both(*checks):
    return lambda names: [check(names) for check in checks]


WEAK, STRONG = both(total("Cart", 12), total("Invoice")), both(total("Cart", 12), total("Invoice", 17))
EDITS = [("Invoice", "total", OLD, MINUS), ("Invoice", "total", OLD, DIVIDED)]
DESCS = [f"return {OLD} -> return {new}" for new in (MINUS, DIVIDED)]
PLACES = {"second": (CART, INVOICE), "last of three": (CART, ORDER, INVOICE), "first": (INVOICE, CART, ORDER)}


class R3(Cli):
    def pull(self, source, edits, check, old=OLD):
        """R3 on a pull request that wrote the line holding old: (its status, its MISSED mutants, its note)"""
        for text, words in ((source.replace(old, "a * b"), ["-m", "base"]), (source, ["-m", "head"])):
            with open(os.path.join(self.repo, "calc.py"), "w", encoding="utf-8", newline="") as f:
                f.write(text)
            git(self.repo, "commit", "-q", "-a", *words)
        env, _ = self.mutants_cli(Shop("calc.py", edits, check), 10)
        return env["checks"]["R3"]["status"], [mutation(e) for e in env["entries"]], env["checks"]["R3"]["note"]

    def test_a_shared_name_gets_the_result_a_name_of_its_own_gets(self):
        for place, classes in PLACES.items():
            with self.subTest(place=place):
                source = "\n\n".join(classes)
                line = source[:source.index(OLD)].count("\n") + 1
                status, missed, _ = self.pull(source, EDITS, WEAK)
                self.assertEqual((status, missed), ("fail", [("calc.py", line, desc) for desc in DESCS]))
                status, missed, note = self.pull(source, EDITS, STRONG)
                self.assertEqual((status, missed), ("pass", []))
                self.assertIn("2 more caught only by the whole suite", note)

    def test_a_mutant_that_reads_as_another_classs_method_is_caught(self):
        """mutmut writes it over that method: the file's text changes there, and what python runs does not"""
        cart = CART.replace("a * b", MINUS + "  # as the mutant")
        for end in ("\n", "\r\n"):
            with self.subTest(end=end):
                status, missed, note = self.pull("\n\n".join((cart, INVOICE)).replace("\n", end), EDITS[:1],
                                                 total("Invoice", 17))
                self.assertEqual((status, missed), ("pass", []))
                self.assertIn("1 more caught only by the whole suite", note)

    def test_an_init_two_classes_have(self):
        head = "class {}:\n    def __init__(self, a, b):\n        self.v = {}\n"
        source = "\n\n".join((head.format("Cart", "a * b"), head.format("Invoice", OLD)))
        for want, status in ((None, "fail"), (17, "pass")):
            def check(names, want=want):
                assert names["Cart"](3, 4).v == 12
                assert names["Invoice"](3, 4).v in ((want,) if want else (17, 7))
            with self.subTest(want=want):
                got = self.pull(source, [("Invoice", "__init__", OLD, MINUS)], check)
                self.assertEqual(got[:2], (status, [] if want else [
                    ("calc.py", 8, f"self.v = {OLD} -> self.v = {MINUS}")]))

    def test_a_mutant_whose_place_is_not_certain_is_missed(self):
        """the class is there twice: the suite would fail with the mutant in either"""
        status, missed, _ = self.pull("\n\n".join((INVOICE, INVOICE)), EDITS[:1], total("Invoice", 17))
        self.assertEqual((status, missed), ("fail", [("calc.py", 3, DESCS[0])]))


class Sweep(SweepRepo):
    def verdicts(self, source, edits, check):
        self.commit("src/calc.py", source)
        out = self.sweep(Shop("src/calc.py", edits, check), record_in=False)
        return ([v["verdict"] for v in out["verdicts"]], [v["why"] for v in out["unconfirmed"]])

    def test_a_shared_name_is_confirmed_in_its_own_class(self):
        for place, classes in PLACES.items():
            with self.subTest(place=place):
                self.assertEqual(self.verdicts("\n\n".join(classes), EDITS, WEAK), (["missed"] * 2, []))
                self.assertEqual(self.verdicts("\n\n".join(classes) + "\n", EDITS, STRONG), (["caught"] * 2, []))

    def test_a_mutant_whose_place_is_not_certain_is_unconfirmed(self):
        got = self.verdicts("\n\n".join((INVOICE, INVOICE)), EDITS[:1], total("Invoice", 17))
        self.assertEqual(got, ([], ["mutmut apply failed or wrote nothing"]))


class Writing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crate = tmp.name

    def put(self, source, path="shop.py"):
        with open(os.path.join(self.crate, path), "w", encoding="utf-8", newline="") as f:
            f.write(source)

    def get(self, path="shop.py"):
        with open(os.path.join(self.crate, path), encoding="utf-8", newline="") as f:
            return f.read()

    def lay(self, source, edit=EDITS[0]):
        self.put(source)
        self.shop = Shop("shop.py", [edit])
        self.shop.mutate(self.crate)

    def write(self, paths=("shop.py",), version=VERSION, runner=None):
        run = mutmut_apply.writing(runner or self.shop, BASE, self.crate, paths, version)
        rc, self.said = run(BASE + ["apply", self.shop.names()[0]], self.crate, 60)
        return rc

    def refused(self, source, **kwargs):
        self.assertEqual((self.write(**kwargs), self.get()), (1, source))
        self.assertEqual(self.said, f"ekit: no certain place in the source for {self.shop.names()[0]}")

    def test_the_mutant_is_in_the_class_its_name_says(self):
        """want: the source with the mark written as the mutant has it, and nothing else changed"""
        same = CART.replace("a * b", "<>")
        invoice = same.replace("Cart", "Invoice")
        cart = same.replace("<>", OLD)
        function = "def total(a, b):\n    return <>\n"
        overload = "    @overload\n    def total(self, a): ...\n\n"
        for name, source, cls in (
                ("the same text in both classes", cart + "\n\n" + invoice, "Invoice"),
                ("another class of that name inside a class before it",
                 "class Box:\n    " + cart.replace("Cart", "Invoice").replace("\n    ", "\n        ") + "\n\n" + invoice, "Invoice"),
                ("another class of that name under an if", "if 1:\n    " + cart.replace("Cart", "Invoice").replace(
                    "\n    ", "\n        ") + "\n\n" + CART + "\n\n" + invoice, "Invoice"),
                ("a method after a function", function.replace("<>", OLD) + "\n\n" + invoice, "Invoice"),
                ("a function after a method", cart + "\n\n" + function, None),
                ("a property and its setter before it", "class Cart:\n    @property\n    def total(self):\n        return 1\n\n"
                 "    @total.setter\n    def total(self, a):\n        pass\n\n\n" + invoice, "Invoice"),
                ("its own overloads before it", invoice.replace("    def", overload + overload + "    def", 1), "Invoice"),
                ("a static method", cart + "\n\n" + invoice.replace("    def", "    @staticmethod\n    def"), "Invoice"),
                ("a class method", cart + "\n\n" + invoice.replace("    def", "    # why\n    @classmethod\n    def"), "Invoice"),
                ("a coroutine", cart + "\n\n" + invoice.replace("def", "async def"), "Invoice"),
                ("a space after the name", cart + "\n\n" + invoice.replace("total(", "total ("), "Invoice"),
                ("another indent", cart + "\n\n" + invoice.replace("    ", "\t"), "Invoice"),
                ("a form feed", cart + "\n\f\n" + invoice, "Invoice"),
                ("a BOM", "\ufeff" + cart + "\n\n" + invoice, "Invoice"),
                ("no line end at the end", cart + "\n\n" + invoice.rstrip(), "Invoice")):
            with self.subTest(name=name):
                self.lay(source.replace("<>", OLD), (cls, "total", OLD, MINUS))
                self.assertEqual((self.write(), self.said, self.get()), (0, "", source.replace("<>", MINUS)))

    def test_a_file_with_other_line_ends_is_written_with_lf_as_mutmut_does(self):
        for end in ("\r\n", "\r"):
            with self.subTest(end=end):
                self.lay("\n\n".join((CART, INVOICE)).replace("\n", end))
                self.assertEqual((self.write(), self.get()), (0, "\n\n".join((CART, INVOICE.replace(OLD, MINUS)))))

    def test_a_method_there_twice_is_refused(self):
        twice = INVOICE + "\n    def total(self, a, b):\n        return a * b + 5\n"
        static = INVOICE + "\n    @staticmethod\n    def total(self, a, b):\n        return a * b + 5\n"
        for source in ("\n\n".join((INVOICE, INVOICE)), "\n\n".join((CART, INVOICE, INVOICE)), twice, static):
            with self.subTest(source=source):
                self.lay(source)
                self.refused(source)

    def test_what_mutmut_writes_into_the_right_method_stands(self):
        """asked for whatever its files do not say plainly, another version's too"""
        source = "\n\n".join((INVOICE, CART))
        for version in (VERSION, "mutmut, version 3.9.0"):
            with self.subTest(version=version):
                self.lay(source)
                self.assertEqual((self.write(version=version), self.get()), (0, source.replace(OLD, MINUS)))
                self.assertEqual(self.shop.applied, self.shop.names())

    def test_what_mutmut_writes_into_a_function_whose_name_holds_its_mark_stands(self):
        """size__mutmut_b, beside size: its first mutant's copy is x_size__mutmut_b__mutmut_1"""
        source = "def size(a, b):\n    return a * b\n\n\ndef size__mutmut_b(a, b):\n    return a * b + 5\n"
        self.lay(source, (None, "size__mutmut_b", OLD, MINUS))
        self.assertEqual((self.write(), self.get()), (0, source.replace(OLD, MINUS)))
        self.assertEqual(self.shop.applied, ["shop.x_size__mutmut_b__mutmut_1"])

    def test_what_mutmut_writes_elsewhere_is_refused_when_its_files_do_not_hold_the_mutant(self):
        source = "\n\n".join((CART, INVOICE))
        self.lay(source)
        self.refused(source, version="mutmut, version 3.9.0")
        os.remove(os.path.join(self.crate, "mutants", "shop.py.spans"))
        self.refused(source)

    def test_a_copy_that_is_not_the_sources_method_is_refused(self):
        self.lay("\n\n".join((CART, INVOICE)))
        source = "\n\n".join((CART, INVOICE.replace(OLD, "a * b + 7")))
        self.put(source)
        self.refused(source)

    def test_a_method_the_source_does_not_define_is_refused(self):
        self.lay("\n\n".join((CART, INVOICE)))
        source = "\n\n".join((CART, ORDER))
        self.put(source)
        self.refused(source)

    def test_a_source_this_python_cannot_read_is_refused(self):
        self.lay("\n\n".join((CART, INVOICE)))
        for more in ("\nx = (\n", "\nx = " + "(" * 5000 + ")" * 5000 + "\n", "\nx = '\0'\n"):
            source = "\n\n".join((CART, INVOICE)) + more

            def elsewhere(argv, cwd, limit, source=source):
                self.put(source.replace("return a * b\n", "return 0\n"))
                return 0, ""
            with self.subTest(more=more[:9]):
                self.put(source)
                self.refused(source, runner=elsewhere)

    def test_a_mutant_mutmut_writes_nothing_of_is_refused(self):
        source = "\n\n".join((INVOICE, CART))
        self.lay(source)
        self.refused(source, runner=lambda *a: (0, ""), version="mutmut, version 3.9.0")

    def test_a_mutant_two_files_name_is_refused_and_both_files_are_as_they_were(self):
        source = "\n\n".join((INVOICE, CART))
        self.lay(source)
        self.put(source, "other.py")
        write_meta(self.crate, "other.py", meta(dict.fromkeys(self.shop.names(), 0)))
        self.refused(source, paths=("other.py", "gone.py", "shop.py"))
        self.assertEqual(self.get("other.py"), source)

    def test_a_mutant_that_changes_two_files_is_refused(self):
        source = "\n\n".join((INVOICE, CART))
        self.lay(source)
        self.put(source, "other.py")

        def wide(argv, cwd, limit):
            self.put("x = 1\n", "other.py")
            return self.shop(argv, cwd, limit)
        self.refused(source, paths=("other.py", "shop.py"), runner=wide, version="mutmut, version 3.9.0")
        self.assertEqual(self.get("other.py"), source)


if __name__ == "__main__":
    unittest.main()
