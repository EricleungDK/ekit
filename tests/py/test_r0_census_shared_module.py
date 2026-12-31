"""R0 census (#217): a Rust test in a module several test binaries include (`mod helpers;` in tests/a.rs and
tests/b.rs, the test in tests/helpers/mod.rs) is listed by `cargo test -- --list` once per including binary
(`helpers::tests::x`), while the scanner finds it once. Every listed copy counts as found; a listed name with no
scanner test behind it stays a miss. A machine without cargo reads `n/a` (env): no test is skipped."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import _kit
from scripts.mech_review import r0_runtime
from scripts.mech_review.stack import RustAdapter

CARGO = shutil.which("cargo")

SHARED = "#[cfg(test)]\nmod tests {\n    #[test]\n    fn x() { assert_eq!(1, 1); }\n}\n"
# a test the scanner cannot see (made by a macro): listed by each including binary, found by none
UNSEEN = ("#[cfg(test)]\nmod hidden {\n    macro_rules! mk { ($n:ident) => { #[test] fn $n() { assert_eq!(1, 1); } } }\n"
          "    mk!(m);\n}\n")


def binary(name):
    return f"mod helpers;\n\n#[test]\nfn {name}() {{ assert_eq!(cr::inc(1), 2); }}\n"


class SharedModule(unittest.TestCase):
    def test_census_counts_each_listed_copy_of_a_shared_module_test(self):
        """r0_runtime.census on a rust listing, no cargo: (found, listed, misses) per case."""
        a = RustAdapter()
        found = {"tests/a.rs": {"a_works": []}, "tests/b.rs": {"b_works": []}, "tests/c.rs": {"c_works": []},
                 "tests/helpers/mod.rs": {"tests::x": []}}
        roots = [(None, "a_works"), (None, "b_works"), (None, "c_works")]
        shared = [(None, "helpers::tests::x")] * 3
        cases = [
            ("every copy of the shared test found", roots + shared, (6, 6, [])),
            ("a listed name with no scanner test is a miss, each copy", roots + shared + [(None, "helpers::tests::y")] * 2,
             (6, 8, ["helpers::tests::y", "helpers::tests::y"])),
            ("a crate root's test counts once: its second listing is a miss", roots + [(None, "a_works")],
             (3, 4, ["a_works"])),
        ]
        for label, listed, want in cases:
            with self.subTest(label):
                c = r0_runtime.census(a, listed, found)
                self.assertEqual((c.found, c.listed, c.misses), want)

    def test_census_in_named_files_counts_the_scanners_tests_of_those_files(self):
        found = {"tests/a.rs": {"a_works": [], "a_too": ["ignore"]}, "tests/b.rs": {"b_works": [], "b_too": []}}
        for paths, want in ((None, 3), ({"tests/a.rs"}, 1), ({"tests/b.rs"}, 2), (set(), 0)):
            with self.subTest(paths=paths):
                self.assertEqual(r0_runtime.census(RustAdapter(), [], found, paths).scanned, want)

    def repo(self, files):
        plan = (f'[[stack]]\nname = "rust"\nfolder = "."\nadapter = "rust"\nstatus = "current"\n'
                f'target-os = "{r0_runtime.host_os()}"\n')
        files = dict(files, **{".ekit/stack-plan.toml": plan})
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, "repo")
        self.cache = os.path.join(tmp.name, "cache")
        for p, text in files.items():
            full = os.path.join(repo, p)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(text)
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(git[:3] + ["init", "-q", "-b", "main"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-qm", "base"], check=True)
        return repo

    def test_census_repo_of_a_rust_repo_with_a_shared_test_module(self):
        """`red --r0` on a real cargo repo: tests/a.rs and tests/b.rs both `mod helpers;`."""
        cases = [
            ("every listing found", SHARED, (0,), {"found": 4, "listed": 4, "misses": []}),
            ("the unseen test is missed in each binary", SHARED + UNSEEN, (1,),
             {"found": 4, "listed": 6, "misses": ["helpers::hidden::m", "helpers::hidden::m"]}),
        ]
        for label, helpers, rc, want in cases:
            with self.subTest(label):
                repo = self.repo({"Cargo.toml": '[package]\nname = "cr"\nversion = "0.1.0"\nedition = "2021"\n',
                                  "src/lib.rs": "pub fn inc(x: i32) -> i32 { x + 1 }\n",
                                  "tests/helpers/mod.rs": helpers, "tests/a.rs": binary("a_works"),
                                  "tests/b.rs": binary("b_works")})
                r = _kit.run_cli(["red", "--repo", repo, "--base", "HEAD", "--head", "HEAD", "--stack", "rust",
                                  "--test-paths", "tests/**", "--r0", self.cache])
                c = json.loads(r.stdout)["checks"]["R0"]
                if not CARGO:
                    self.assertEqual(c["status"], "n/a", c)
                    continue
                self.assertIn(r.returncode, rc, r.stderr + r.stdout)
                self.assertEqual(c["census"]["repo"], want, c)


if __name__ == "__main__":
    unittest.main()
