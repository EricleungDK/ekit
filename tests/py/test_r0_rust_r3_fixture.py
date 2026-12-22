"""R0's Rust R3 control fixtures (#215) under the mutants cargo-mutants 27.1.0 makes for `twice` (`n + n`): the body
replaced by 0, 1 and -1, and `+` replaced by `-` and `*` (its `--list` on the fixture). Each mutant is applied by hand
and the fixture's tests run with `cargo test`, on the project r0_runtime builds (r3/base laid under r3/strong or
r3/weak, `.r0` dropped): the strong tests must catch every mutant, the weak ones must let one survive. cargo-mutants
itself is not needed, only cargo. A machine without cargo cannot run the tests: it checks only that each mutation
applies to the fixture's `twice` (no test is skipped)."""
import os
import shutil
import subprocess
import tempfile
import unittest

import _kit  # noqa: F401  (puts the repo on sys.path)
from scripts.mech_review import r0, r0_runtime

CARGO = shutil.which("cargo")
BODY = "n + n"
# cargo-mutants 27.1.0's mutants of `twice`, as `cargo mutants --list` names them, and the body each leaves
MUTANTS = (("replace twice -> i32 with 0", "0"), ("replace twice -> i32 with 1", "1"),
           ("replace twice -> i32 with -1", "-1"), ("replace + with - in twice", "n - n"),
           ("replace + with * in twice", "n * n"))


class RustR3Fixture(unittest.TestCase):
    def survivors(self, which):
        """the mutants of `twice` the fixture's `which` (strong or weak) tests let pass, after asserting they pass
        unmutated. None: no cargo here."""
        rt = r0_runtime.load_runtime(r0.builtin_fixtures("rust"))
        tree = getattr(rt, which)
        source = tree["src/twice.rs"].decode()
        self.assertEqual(source.count(BODY), 1, source)
        if not CARGO:
            return None
        tmp = tempfile.TemporaryDirectory(prefix="ekit-r3-fixture-")
        self.addCleanup(tmp.cleanup)
        proj = os.path.join(tmp.name, "proj")
        r0_runtime._write_tree(proj, rt.r3_base, tree)
        env = dict(os.environ, CARGO_TARGET_DIR=os.path.join(tmp.name, "target"))

        def passes(body):
            with open(os.path.join(proj, "src", "twice.rs"), "w") as f:
                f.write(source.replace(BODY, body))
            r = subprocess.run([CARGO, "test", "-q", "--offline"], cwd=proj, env=env, capture_output=True, text=True)
            self.assertNotIn("error[", r.stderr, f"{which} {body}: does not build")
            return r.returncode == 0

        self.assertTrue(passes(BODY), f"the {which} fixture's tests fail unmutated")
        return [name for name, body in MUTANTS if passes(body)]

    def test_strong_tests_catch_every_mutant_and_weak_tests_miss_one(self):
        for which, want_missed in (("strong", False), ("weak", True)):
            with self.subTest(which):
                missed = self.survivors(which)
                if missed is None:
                    continue
                if want_missed:
                    self.assertTrue(missed, "the weak fixture's tests catch every mutant")
                else:
                    self.assertEqual(missed, [], "the strong fixture's tests miss these mutants")


if __name__ == "__main__":
    unittest.main()
