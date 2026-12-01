"""R2 and a platform-only test (#138): a test skipped by a condition that reads only the operating system (`os.name`,
`sys.platform`, `platform.system()`), with a non-empty reason, is one `confirm` entry per test: never silent, never a
`fail`. An unconditional skip, a condition that reads anything else, or a platform condition with no reason stays the
skip's `fail`. Through `cli.main(["r2", ...])` on a fixture repo (python stack)."""
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from test_adapter_cli import Repo, r2

TESTS = '''    def test_a(self):
        self.assertEqual(1, 1)

    def test_b(self):
        self.assertEqual(2, 2)
'''
BASE = "import os\nimport sys\nimport platform\nimport unittest\n\n\nclass Shim(unittest.TestCase):\n" + TESTS
PYTEST_BASE = "import sys\n\nimport pytest\n\n\ndef test_a():\n    assert 1 == 1\n"


def on_class(decorator):
    return BASE.replace("class Shim", decorator + "\nclass Shim")


def platform_entries(*names):
    return [("confirm", f"test `{n}` skipped on some operating systems (a platform condition with a reason)")
            for n in names]


def skip_fails(*names):
    return [("fail", f"test `{n}` marked skipped (skip or xfail)") for n in names]


class PlatformSkip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(os.path.join(self.tmp.name, "r"))
        self.repo.commit({"pyproject.toml": "[project]\nname = 'x'\n"}, "init")

    def entries(self, before, after, path="tests/test_shim.py"):
        base = self.repo.commit({path: before}, "base")
        head = self.repo.commit({path: after}, "head")
        res = r2(self.repo, base, head, adapter=None, stack="python")
        return [(e["severity"], e["problem"]) for e in json.loads(res.stdout)["entries"]]

    def test_a_class_skipped_on_windows_with_a_reason_is_one_confirm_per_test(self):
        head = on_class('@unittest.skipIf(os.name == "nt", "a bash script named git on PATH: POSIX only")')
        self.assertEqual(self.entries(BASE, head), platform_entries("Shim::test_a", "Shim::test_b"))

    def test_each_platform_form_with_a_reason_is_a_confirm(self):
        for deco in ('@unittest.skipIf(sys.platform == "win32", reason="POSIX only")',
                     '@unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")',
                     '@unittest.skipIf(platform.system() in ("Windows", "Darwin"), "linux only")',
                     '@unittest.skipIf(not (os.name == "posix"), "POSIX only")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), platform_entries("Shim::test_a", "Shim::test_b"))

    def test_a_pytest_skipif_on_the_platform_with_a_reason_is_a_confirm(self):
        head = PYTEST_BASE.replace("def test_a", '@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")\n'
                                                 "def test_a")
        self.assertEqual(self.entries(PYTEST_BASE, head, "tests/test_p.py"), platform_entries("test_a"))

    def test_an_unconditional_skip_is_still_a_fail(self):
        for deco in ('@unittest.skip("POSIX only")', '@unittest.skipIf(True, "POSIX only")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), skip_fails("Shim::test_a", "Shim::test_b"))

    def test_a_platform_condition_with_no_reason_is_a_fail(self):
        for deco in ('@unittest.skipIf(os.name == "nt", "")', '@unittest.skipIf(os.name == "nt", reason=" ")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), skip_fails("Shim::test_a", "Shim::test_b"))
        head = PYTEST_BASE.replace("def test_a", '@pytest.mark.skipif(sys.platform == "win32")\ndef test_a')
        self.assertEqual(self.entries(PYTEST_BASE, head, "tests/test_p.py"), skip_fails("test_a"))

    def test_a_condition_that_reads_more_than_the_platform_is_a_fail(self):
        for deco in ('@unittest.skipIf(os.environ.get("CI"), "not on CI")',
                     '@unittest.skipIf(os.name == "nt" or True, "POSIX only")',
                     '@unittest.skipIf(sys.version_info < (3, 11), "needs tomllib")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), skip_fails("Shim::test_a", "Shim::test_b"))

    def test_a_platform_condition_decided_by_its_text_is_a_fail(self):
        # review of #138: an OS read compared with itself, or with a value Python documents for no platform, never
        # turns: the skip is unconditional
        for deco in ('@unittest.skipIf(sys.platform == sys.platform, "x")',
                     '@unittest.skipIf(sys.platform != "plan9", "x")',
                     '@unittest.skipIf(os.name == "windows", "x")',
                     '@unittest.skipUnless(platform.system() == "linux", "x")',
                     '@unittest.skipIf(platform.system().lower() != "Windows", "x")',
                     '@unittest.skipIf(sys.platform in ("win32", "win64"), "x")',
                     '@unittest.skipUnless(sys.platform.startswith("plan"), "x")',
                     '@unittest.skipIf("x" == "x" or os.name == "nt", "x")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), skip_fails("Shim::test_a", "Shim::test_b"))

    def test_each_documented_platform_value_is_a_confirm(self):
        for deco in ('@unittest.skipIf(os.name == "java", "x")',
                     '@unittest.skipIf(sys.platform in ("darwin", "cygwin", "freebsd14"), "x")',
                     '@unittest.skipUnless(sys.platform.startswith("win"), "x")',
                     '@unittest.skipIf(platform.system().lower() == "windows", "x")',
                     '@unittest.skipIf(platform.system() == "iOS", "x")'):
            with self.subTest(deco):
                self.assertEqual(self.entries(BASE, on_class(deco)), platform_entries("Shim::test_a", "Shim::test_b"))

    def test_a_platform_skip_already_on_the_base_gives_no_entry(self):
        both = on_class('@unittest.skipIf(os.name == "nt", "POSIX only")')
        self.assertEqual(self.entries(both, both.replace("assertEqual(2, 2)", "assertEqual(2, 2)  # same")), [])

    def test_a_platform_skip_made_unconditional_is_a_fail(self):
        self.assertEqual(self.entries(on_class('@unittest.skipIf(os.name == "nt", "POSIX only")'),
                                      on_class('@unittest.skip("POSIX only")')),
                         skip_fails("Shim::test_a", "Shim::test_b"))

    def test_a_platform_skip_and_an_unconditional_one_together_are_a_fail(self):
        head = on_class('@unittest.skipIf(os.name == "nt", "POSIX only")').replace(
            "    def test_b", '    @unittest.skip("later")\n    def test_b')
        self.assertEqual(self.entries(BASE, head), platform_entries("Shim::test_a") + skip_fails("Shim::test_b"))


if __name__ == "__main__":
    unittest.main()
