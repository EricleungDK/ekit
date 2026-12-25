"""What the built-in adapters read from one test file: the two sides of an assert, the function that owns it, the calls
of a function, a skip decided by its text, and the verdict of a run. Asked of the adapter itself, one small file each."""
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import stack

PY, RUST, TS = stack.PythonAdapter(), stack.RustAdapter(), stack.TsAdapter()


def skip_kind(condition):
    """how a python test skipped on this condition, with a reason, is marked: platform, or ignore (a skip like any)"""
    return PY.test_fns(f'@unittest.skipIf({condition}, "why")\ndef test_a():\n    pass\n')[0].markers


def sides(adapter, text):
    return [(a.kind, a.left, a.right) for a in adapter.assertions(text)]


def owners(adapter, text):
    """(test, in a test's scope, owning function) of each assert"""
    return [(a.fn, a.scope, a.owner) for a in adapter.assertions(text)]


class SkipConditions(unittest.TestCase):
    def test_a_condition_made_only_of_os_reads_and_strings_is_a_platform_skip(self):
        for cond in ('os.name == "nt"', 'not os.name == "nt"', 'sys.platform in ["linux", "darwin"]',
                     '"win" in sys.platform', 'sys.platform.startswith(("win", "cyg"))',
                     'os.name == "nt" and sys.platform == "win32"', 'platform.system().lower().startswith("win")',
                     'os.name in ("nt", sys.platform)', 'os.name',
                     'os.name.startswith(sys.platform)'):
            with self.subTest(cond):
                self.assertEqual(skip_kind(cond), ["platform"])

    def test_a_condition_with_any_other_part_is_a_skip(self):
        for cond in ('3', '"nt"', 'x == "nt"', 'os.name == x', 'os.name == 3', 'os.name in ("nt", x)', '-os.name',
                     'os.name.startswith(x)', 'os.name.startswith("n", x)', 'os.name.strip() == "nt"',
                     'os.name.lower(x=1) == "nt"', '"nt".lower() == "nt" or os.name == "nt"', 'x.lower() == "nt"',
                     'os.name == "nt" or x', 'not x', 'platform.system(1) == "Linux"', 'lower("nt") == os.name'):
            with self.subTest(cond):
                self.assertEqual(skip_kind(cond), ["ignore"])

    def test_a_string_a_documented_value_can_match_leaves_the_skip_to_the_os(self):
        for cond in ('sys.platform == "freebsd14"', '"freebsd14" == sys.platform', 'sys.platform.startswith("free")',
                     'sys.platform.startswith("freebsd14")', 'sys.platform.endswith("bsd")',
                     'sys.platform.endswith("bsd14")', 'sys.platform.endswith("14")', 'sys.platform.endswith("32")',
                     '"bsd" in sys.platform', 'sys.platform in ("linux", "win32")', 'sys.platform in "linux win32"'):
            with self.subTest(cond):
                self.assertEqual(skip_kind(cond), ["platform"])

    def test_a_string_no_documented_value_matches_decides_the_skip(self):
        for cond in ('sys.platform == "linux2"', 'sys.platform == "freebsdx"', '"plan9" == sys.platform',
                     'sys.platform.startswith("inux")', 'sys.platform.startswith("linux2")',
                     'sys.platform.endswith("win3")', 'sys.platform.endswith("linux2")',
                     'sys.platform.endswith("free14")', 'sys.platform.endswith(("32", "plan"))',
                     '"plan" in sys.platform', '"freebsd14" in sys.platform', 'sys.platform in ("linux", "bsd")',
                     'sys.platform in "abc"'):
            with self.subTest(cond):
                self.assertEqual(skip_kind(cond), ["ignore"])

    def test_no_string_to_compare_with_decides_nothing(self):
        for cond in ('sys.platform in ()', 'sys.platform == ()', 'os.name == sys.platform', 'os.name < "a"',
                     'sys.platform.startswith(())'):
            with self.subTest(cond):
                self.assertEqual(skip_kind(cond), ["platform"])


class PythonFile(unittest.TestCase):
    def test_a_function_calls_plain_names_and_its_own_methods(self):
        text = ("class T(unittest.TestCase):\n    def helper(self):\n        one()\n        self.two()\n"
                "        cls.three()\n        other.four()\n        a.self.five()\n        six()()\n\n"
                "        def inner():\n            seven()\n\n        eight()\n\n\nnine()\n")
        self.assertEqual(PY.calls(text), {"T::helper": {"one", "two", "three", "five", "six", "eight"},
                                          "T::helper::inner": {"seven"}})

    def test_the_two_sides_of_each_unittest_assert(self):
        for call, want in (("self.assertEqual(a, b)", ("eq", "a", "b")), ("self.assertNotEqual(a, b)", ("ne", "a", "b")),
                           ("self.assertEqual(a)", ("other", None, None)), ("self.assertIn(a, b)", ("other", None, None))):
            with self.subTest(call):
                self.assertEqual(sides(PY, f"def test_a(self):\n    {call}\n"), [want])

    def test_the_innermost_function_owns_an_assert(self):
        text = ("assert 0\n\n\ndef test_a():\n    def check():\n        assert 1\n\n    assert 2\n\n\n"
                "def helper():\n    assert 3\n")
        self.assertEqual(owners(PY, text), [(None, False, None), ("test_a", True, "test_a::check"),
                                            ("test_a", True, "test_a"), (None, False, "helper")])

    def test_the_verdict_of_a_run_that_exited_0(self):
        for out, verdict in (("1 passed in 0.1s", "pass"), ("1 passed, 2 skipped in 0.1s", "pass"),
                             ("Ran 1 test in 0.0s\n\nOK\n", "pass"), ("Ran 1 test in 0.0s\n\nOK (skipped=1)\n", "none"),
                             ("Ran 1 test in 0.0s\n", "error"), ("OK\n", "error"), ("0 passed", "error"),
                             ("1 skipped in 0.1s", "none")):
            with self.subTest(out):
                self.assertEqual(PY.outcome(0, out), verdict)


class RustFile(unittest.TestCase):
    def test_the_two_sides_of_each_assert_macro(self):
        for call, want in (("assert_eq!(a, b)", ("eq", "a", "b")), ("debug_assert_eq!(a, b)", ("eq", "a", "b")),
                           ("assert_ne!(a, b, c)", ("ne", "a", "b")), ("prop_assert_eq!(a, b)", ("eq", "a", "b")),
                           ("assert!(a == b)", ("eq", "a", "b")), ("prop_assert!(a != b)", ("ne", "a", "b")),
                           ("assert!(ok, a == b)", ("other", None, None)), ("assert!()", ("other", None, None)),
                           ("assert_eq!(a == b)", ("eq", None, None)), ("assert_ne!()", ("ne", None, None)),
                           ("assert_eq![a, b]", ("eq", None, None)), ("assert![a == b]", ("other", None, None)),
                           ("assert_matches!(a == b, c)", ("other", None, None))):
            with self.subTest(call):
                self.assertEqual(sides(RUST, f"#[test]\nfn t() {{ {call}; }}\n"), [want])


class TsFile(unittest.TestCase):
    def test_a_group_marks_the_tests_in_it_and_a_test_only_itself(self):
        text = ("describe.skip('g', () => {\n  it('a', () => {});\n});\n"
                "describe.only('h', () => {\n  describe('i', () => {\n    it.skip('b', () => {});\n  });\n});\n"
                "it.only('c', () => {});\nit('d', () => {});\n")
        self.assertEqual([(t.name, t.markers) for t in TS.test_fns(text)],
                         [("g > a", ["ignore"]), ("h > i > b", ["ignore", "only"]), ("c", ["only"]), ("d", [])])

    def test_the_test_and_the_function_around_an_assert(self):
        text = ("expect(0).toBe(0);\nfunction help() {\n  expect(1).toBe(1);\n}\n"
                "it('a', () => {\n  function inner() {\n    expect(2).toBe(2);\n  }\n  expect(3).toBe(3);\n});\n")
        self.assertEqual(owners(TS, text), [(None, False, None), (None, False, "help"), ("a", True, "inner"),
                                            ("a", True, "a")])


if __name__ == "__main__":
    unittest.main()
