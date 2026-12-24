"""The one-test pattern for vitest and jest (`-t`): both runners match it, as a regex, against the test's full name, its
describe names and its own joined: with a space in jest (29.7.0) and in vitest up to 4.1.12, with ` > ` in vitest from
5.0.0. The engine does not know which vitest it runs, so its pattern for vitest selects the one test in both (#236).
The built-in ts adapter and ts.toml give the same argv; regex characters in a name stay literal."""
import os
import re
import unittest

import _kit
from scripts.mech_review import adapter_file, stack

TS_FILE = os.path.join(_kit.ROOT, "scripts", "mech_review", "adapters", "ts.toml")
ADAPTERS = {"built-in": stack.TsAdapter(), "ts.toml": adapter_file.load(TS_FILE)}

# the tests of one file: the engine's name for each -> its full name in vitest 4.1.12, and in vitest 5
FULL_NAMES = {
    "adds": ("adds", "adds"),
    "Calc > adds": ("Calc adds", "Calc > adds"),
    "Calc > adds more": ("Calc adds more", "Calc > adds more"),
    "Calc > adds (1) [x]": ("Calc adds (1) [x]", "Calc > adds (1) [x]"),
    "Calc > sums %i and %i": ("Calc sums 1 and 2", "Calc > sums 1 and 2"),
    "Calc > inner > adds": ("Calc inner adds", "Calc > inner > adds"),
    "Calc > keeps a > b": ("Calc keeps a > b", "Calc > keeps a > b"),
    "Other Calc > adds": ("Other Calc adds", "Other Calc > adds"),
}


class SpaceJoined(unittest.TestCase):
    def pattern(self, adapter, cmd, name):
        return ADAPTERS[adapter].test_argv(cmd, "tests/calc.test.ts", name)[-1]

    def test_vitest_4_and_vitest_5_run_the_named_test_and_no_other(self):
        for a in ADAPTERS:
            for name in FULL_NAMES:
                pattern = self.pattern(a, "node_modules/.bin/vitest run", name)
                for i, version in enumerate(("4.1.12", "5")):
                    with self.subTest(adapter=a, vitest=version, pattern=pattern):
                        ran = [n for n, full in FULL_NAMES.items() if re.search(pattern, full[i])]
                        self.assertEqual(ran, [name])

    def test_vitest_joins_describe_and_test_with_a_space_or_an_arrow(self):
        for a in ADAPTERS:
            with self.subTest(adapter=a):
                self.assertEqual(self.pattern(a, "node_modules/.bin/vitest run", "Calc > inner > deep"),
                                 "^Calc( >)? inner( >)? deep$")

    def test_jest_joins_with_a_space(self):
        for a in ADAPTERS:
            with self.subTest(adapter=a):
                self.assertEqual(self.pattern(a, "node_modules/.bin/jest", "Calc > inner > deep"), "^Calc inner deep$")

    def test_regex_characters_stay_literal(self):
        for a in ADAPTERS:
            with self.subTest(adapter=a):
                self.assertEqual(self.pattern(a, "node_modules/.bin/vitest run", "Calc > adds (1) [x]"),
                                 "^Calc( >)? adds \\(1\\) \\[x\\]$")


if __name__ == "__main__":
    unittest.main()
