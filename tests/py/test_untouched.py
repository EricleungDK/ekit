"""#341: the baseline says in the stats' key (`untouched`) whether its listing left the checkout as it was, beside mutmut's
`mutants`. What a suite writes there (a conftest that makes a data file, or the source again) mutmut's next run copies or
mutates, so a shard may leave its own listing out only when nothing was."""
import json
import os
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, mutated_files
from test_mutated_files import Generating
from test_r3_stats import STATUSES, Handoff


class Writing(Generating):
    """Generating whose suite does this in the checkout, called with the folder mutmut runs in"""

    def __init__(self, suite):
        super().__init__(STATUSES)
        self.suite = suite

    def __call__(self, argv, cwd, timeout):
        if argv[1:2] == ["run"]:
            self.suite(cwd)
        return super().__call__(argv, cwd, timeout)


def put(name):
    def suite(cwd):
        path = os.path.join(cwd, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("b")
    return suite


class Untouched(Handoff):
    FILES = {"pkg/data.txt": "a", "pkg/mutants/data.txt": "a", "app/pyproject.toml": "", "app/calc.py": "x = 1\n"}

    def says(self, suite, *options):
        """the key's word after a baseline whose suite does this"""
        self.baseline_cli(Writing(suite), *options)
        with open(os.path.join(self.stats, mutants.STATS_KEY)) as f:
            return json.load(f)["untouched"]

    def test_a_suite_that_leaves_the_checkout_alone(self):
        self.head_files(self.FILES)
        os.symlink("nowhere", os.path.join(self.repo, "pkg", "dead"))
        self.head_files({})
        for what, suite in {"nothing": lambda cwd: None, "mutmut's folder": put("mutants/new.txt"),
                            "bytecode": put("pkg/__pycache__/calc.cpython-313.pyc")}.items():
            with self.subTest(what):
                self.assertIs(self.says(suite), True)
        self.assertIs(self.says(put("mutants/new.txt"), "--project-dir", "app"), True)

    def test_a_suite_that_writes_into_the_checkout(self):
        self.head_files(self.FILES)

        def at(name):
            return lambda cwd: os.path.join(cwd, name)
        for what, suite in {
                "a new file": put("new.txt"), "one in a folder": put("pkg/new.txt"),
                "a text of the same size": put("pkg/data.txt"), "a folder named mutants": put("pkg/mutants/new"),
                "data beside bytecode": put("pkg/__pycache__/new.json"),
                "a new folder": lambda cwd: os.mkdir(at("pkg/new")(cwd)),
                "a folder closed": lambda cwd: os.chmod(at("pkg/mutants")(cwd), 0o700),
                "a link to a folder": lambda cwd: os.symlink("mutants", at("pkg/link")(cwd)),
                "a file gone": lambda cwd: os.remove(at("pkg/data.txt")(cwd))}.items():
            with self.subTest(what):
                self.assertIs(self.says(suite), False)
        self.assertIs(self.says(put("../pkg/new.txt"), "--project-dir", "app"), False)

    def test_a_repo_with_a_mutants_folder_of_its_own(self):
        self.head_files({"mutants/notes.txt": "ours\n"})
        self.assertIs(self.says(lambda cwd: None), False)

    def test_a_file_that_goes_away_while_the_baseline_looks(self):
        lstat = os.lstat
        self.addCleanup(setattr, mutated_files.os, "lstat", lstat)

        def gone(path, **kw):
            if os.path.basename(path) == "calc.py" and not kw:
                raise FileNotFoundError(path)
            return lstat(path, **kw)
        # from the listing on: the look before it is over then
        self.assertIs(self.says(lambda cwd: setattr(mutated_files.os, "lstat", gone)), False)


if __name__ == "__main__":
    unittest.main()
