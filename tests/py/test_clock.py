"""No file of tests/py/ has more places that judge by the clock on the wall than its number here (tests/clock.py says
what a place is). Such a test turns red on a slow machine, although the code is fine: 5 of the 6 red Mac runs from 26
to 29 December 2026 (#325). A number only goes down, with the place it counted.

The examples are in tests/fixtures/clock/, not here: text here counts as this file's own. They do not end in .py: ekit
would take their test functions for tests and run them."""
import os
import re
import shutil
import sys
import tempfile
import unittest

import _kit

sys.path.insert(0, os.path.join(_kit.ROOT, "tests"))
import clock

EXAMPLES = os.path.join(_kit.ROOT, "tests", "fixtures", "clock")


def example(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return f.read()


class Suite(unittest.TestCase):
    maxDiff = None

    def test_no_file_has_more_places_than_its_number_or_fewer(self):
        # Inside the test, not above it: R1 runs a test on the old code only when the test's own source changed
        numbers = {
            "tests/py/test_failure_match.py": 1,
            "tests/py/test_kit_gone.py": 1,
            "tests/py/test_mutants_stop.py": 1,
            "tests/py/test_parser_cli.py": 1,
            "tests/py/test_preflight.py": 1,
            "tests/py/test_r0_r3_control_at_once.py": 1,
            "tests/py/test_r3_local.py": 2,
            "tests/py/test_scenarios.py": 8,
            "tests/py/test_session_start.py": 2,
            "tests/py/test_shells.py": 3,
            "tests/py/test_task_verify.py": 2,
        }
        self.assertEqual("\n".join(clock.complaints(clock.suite(_kit.ROOT), numbers)), "")


class Rule(unittest.TestCase):
    def test_each_form_counts_or_not_as_the_examples_say(self):
        source = example("rule.example")
        said = [(n, getattr(clock, kind)) for n, line in enumerate(source.split("\n"), 1)
                for kind in re.findall(r"[A-Z]+", line.rpartition("  # ")[2] if "  # " in line else "")]
        self.assertEqual(clock.places(source), said)

    def test_the_tests_repaired_before_are_places_and_their_repairs_are_not(self):
        for issue, was in (("267", [clock.MEASURES]), ("293", [clock.MEASURES] * 2), ("307", [clock.SHORT]),
                           ("309", [clock.ACTS] * 2)):
            with self.subTest(issue=issue):
                self.assertEqual([kind for _, kind in clock.places(example(f"{issue}_before.example"))], was)
                self.assertEqual(clock.places(example(f"{issue}_after.example")), [])

    def test_a_stub_stands_still_for_as_long_as_the_kit_says(self):
        self.assertEqual(clock.STILL, _kit.LONG)


class Complaints(unittest.TestCase):
    def of(self, numbers):
        """the complaints about a suite of one file with one place, in a folder of tests/py/"""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "tests", "py", "sub"))
            shutil.copy(os.path.join(EXAMPLES, "307_before.example"),
                        os.path.join(root, "tests", "py", "sub", "test_new.py"))
            return clock.complaints(clock.suite(root), numbers)

    def test_a_new_place_is_named_with_its_line_and_what_to_do_instead(self):
        self.assertEqual(self.of({}), [
            "tests/py/sub/test_new.py: places that judge by the clock on the wall: 1, allowed: 0. Instead of a new "
            "one, let the test wait for a signal (a file, a line of output, the end of a process), or count CPU time "
            "(_kit.growth, _kit.within) instead of time on the wall. All of them:",
            "  tests/py/sub/test_new.py:6: gives under a second to end"])

    def test_a_number_with_room_to_spare_is_lowered(self):
        self.assertEqual(self.of({"tests/py/sub/test_new.py": 2, "tests/py/test_gone.py": 1}), [
            "tests/py/sub/test_new.py: places that judge by the clock on the wall: 1, its number: 2. Now lower its "
            "number in tests/py/test_clock.py to 1",
            "tests/py/test_gone.py: places that judge by the clock on the wall: 0, its number: 1. Now take its line "
            "out of tests/py/test_clock.py"])

    def test_a_number_that_fits_is_no_complaint(self):
        self.assertEqual(self.of({"tests/py/sub/test_new.py": 1}), [])


if __name__ == "__main__":
    unittest.main()
