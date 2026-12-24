"""R2 on one file's text (r2_file): which rename wins when several fit, and what hides nothing: a helper that gained no
assert, a platform condition in place of a skip."""
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review.r2 import r2_file
from scripts.mech_review.stack import PythonAdapter, RustAdapter

BODY = ["shop = open_shop()", "order = shop.order(3)", "bill = order.bill()", "note = bill.note()"]
OTHER = ["a = 1", "b = 2"]


def src(name, *asserts, body=()):
    return "\n".join([f"def {name}():", *(f"    {line}" for line in [*body, *(f"assert {a}" for a in asserts)]), "", ""])


def renamed(old, new):
    return "confirm", f"test `{old}` renamed to `{new}`, assertions changed"


def removed(name):
    return "fail", f"test fn `{name}` removed"


class R2File(unittest.TestCase):
    def check(self, before, after, *want, adapter=PythonAdapter, path="tests/test_shop.py"):
        """the entries of the change from before to after, in R2's order"""
        got = r2_file(adapter(), ["tests/**"], path, path, "".join(before), "".join(after))
        self.assertEqual([(e["severity"], e["problem"]) for e in got], list(want))

    def test_the_closest_body_is_the_rename(self):
        self.check([src("test_old", "bill.sum == 3", body=BODY)],
                   [src("test_near", "note.sum == 4", body=BODY[:3] + OTHER),
                    src("test_same", "note.sum == 5", body=BODY)],
                   renamed("test_old", "test_same"))

    def test_of_two_equal_bodies_the_first_in_the_file_is_the_rename(self):
        self.check([src("test_old", "bill.sum == 3", body=BODY)],
                   [src("test_z", "note.sum == 4", body=BODY), src("test_a", "note.sum == 5", body=BODY)],
                   renamed("test_old", "test_z"))

    def test_one_new_test_is_the_rename_of_one_removed_test(self):
        self.check([src("test_one", "bill.sum == 3", body=BODY), src("test_two", "bill.sum == 4", body=BODY)],
                   [src("test_new", "note.sum == 5", body=BODY)],
                   removed("test_two"), renamed("test_one", "test_new"))

    def test_equal_matches_are_listed_in_the_order_of_the_removed_tests(self):
        self.check([src("test_one", "bill.sum == 3", "bill.tax == 1", body=BODY),
                    src("test_two", "bill.sum == 4", body=BODY)],
                   [src("test_x", "note.sum == 5", body=BODY), src("test_y", "note.sum == 6", "note.tax == 2", body=BODY)],
                   renamed("test_one", "test_y"), renamed("test_two", "test_x"))

    def test_the_closest_name_is_the_rename_of_a_short_test(self):
        self.check([src("test_refund_cap_kept", "refund(5) == 3")],
                   [src("test_refund_cap_lost", "refund(6) == 4"), src("test_refund_cap_kept_twice", "refund(7) == 5")],
                   renamed("test_refund_cap_kept", "test_refund_cap_kept_twice"))

    def test_a_skip_that_became_a_platform_condition_gives_no_entry(self):
        old = src("test_old", "refund(5) == 3")
        self.check(["import sys\nimport pytest\n\n", "@pytest.mark.skip\n", old],
                   ["import sys\nimport pytest\n\n", '@pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")\n', old])

    def test_a_rename_with_changed_asserts_keeps_the_skip_it_had(self):
        skip = "import pytest\n\n\n@pytest.mark.skip\n"
        self.check([skip, src("test_old", "bill.sum == 3", body=BODY)], [skip, src("test_new", "note.sum == 4", body=BODY)],
                   renamed("test_old", "test_new"))

    def test_should_panic_on_a_test_the_base_has_is_one_confirm(self):
        old = "#[test]\nfn refunds() { assert!(refund(5)); }\n"
        new = "#[test]\n#[should_panic]\nfn refuses() { refund(9); }\n"
        self.check([old], [old.replace("fn ", "#[should_panic]\nfn "), new],
                   ("confirm", "test `refunds` now expects a panic (#[should_panic] added)"),
                   adapter=RustAdapter, path="tests/shop.rs")

    def lost(self, before, after):
        self.check(before, after, ("fail", "assertions in test `test_old` dropped from 2 to 1"))

    def test_a_helper_that_gained_no_assert_explains_no_lost_one(self):
        helper = "def check(x):\n    assert x.sum\n\n\n"
        self.lost([helper, src("test_old", "bill.sum == 3", "bill.tax", body=["check(bill)"])],
                  [helper, src("test_old", "bill.sum == 3", body=["check(bill)"])])

    def test_an_assert_gained_by_another_test_explains_no_lost_one(self):
        self.lost([src("test_old", "bill.sum == 3", "bill.tax", body=["test_other()"]), src("test_other", "refund(5)")],
                  [src("test_old", "bill.sum == 3", body=["test_other()"]), src("test_other", "refund(5)", "refund(6)")])


if __name__ == "__main__":
    unittest.main()
