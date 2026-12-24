"""mutmut's results read from its own files (#244): the engine starts `mutmut results` only when they do not say it."""
import json
import os
import tempfile
import unittest
import unittest.mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants
from scripts.mech_review.gitio import Review, merge_base
from scripts.mech_review.stack import ADAPTERS
from test_mutmut_run import SUB1, SUB2, DiffOfSub, FakeMutmut
from test_sweep import F1, F2, G1, G2, H1, SimMutmut, SweepRepo

VERSION = "mutmut, version 3.8.1\n"
ASKED = "    asked.x_f__mutmut_1: survived\n"  # what the started mutmut prints below: no file here holds that name
# what mutmut 3.8.1 calls each exit code (its stats.py, status_by_exit_code), and two it has no name for
NAMED = {None: "not checked", 0: "survived", 1: "killed", 2: "check was interrupted by user", 3: "killed",
         5: "no tests", 24: "timeout", 33: "no tests", 34: "skipped", 35: "suspicious", 36: "timeout",
         37: "caught by type check", 152: "timeout", 255: "timeout", -24: "timeout", -11: "segfault", -9: "segfault",
         4: "suspicious", -6: "suspicious"}


def meta(codes, **more):
    """a .meta as mutmut 3.8.1 saves it, with these exit codes"""
    return {"exit_code_by_key": codes, "hash_by_function_name": {}, "type_check_error_by_key": {},
            "durations_by_key": {}, "estimated_durations_by_key": {}, **more}


def write_meta(crate, path, doc):
    path = os.path.join(crate, "mutants", path + ".meta")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))


class Results(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.crate, self.started = tmp.name, []

    def results(self, *paths, version=VERSION, rc=0):
        def runner(argv, cwd, timeout):
            self.started.append((argv, cwd, timeout))
            return rc, ASKED
        return mutants.results(runner, ["python", "-m", "mutmut"], self.crate, paths, version)

    def asks(self, *paths, **kwargs):
        """mutmut is started once, and what it says is the answer"""
        self.started = []
        self.assertEqual(self.results(*paths, **kwargs), (kwargs.get("rc", 0), ASKED))
        self.assertEqual(self.started, [(["python", "-m", "mutmut", "results", "--all", "True"], self.crate,
                                         mutants.PROBE_TIMEOUT)])

    def test_every_exit_code_reads_as_the_status_mutmut_prints(self):
        names = {f"calc.x_f__mutmut_{i}": code for i, code in enumerate(NAMED)}
        write_meta(self.crate, "calc.py", meta(names))
        rc, text = self.results("calc.py")
        self.assertEqual((rc, self.started), (0, []))
        self.assertEqual(text, "".join(f"    {n}: {NAMED[code]}\n" for n, code in names.items()))
        self.assertEqual(mutants.parse_results(text), [(n, NAMED[code]) for n, code in names.items()])

    def test_every_mutated_file_is_read_and_one_without_mutants_adds_none(self):
        write_meta(self.crate, "src/a.py", meta({"a.x_f__mutmut_1": 0}))
        write_meta(self.crate, "src/b.py", meta({}))
        write_meta(self.crate, "src/c.py", meta({"c.x\u01c1K\u01c1g__mutmut_1": 1}))
        self.assertEqual(self.results("src/a.py", "src/b.py", "src/c.py"),
                         (0, "    a.x_f__mutmut_1: survived\n    c.x\u01c1K\u01c1g__mutmut_1: killed\n"))
        self.assertEqual(self.started, [])

    def test_mutmut_is_asked_when_a_file_does_not_say_it(self):
        good = meta({"a.x_f__mutmut_1": 0})
        write_meta(self.crate, "a.py", good)
        missing = {k: v for k, v in good.items() if k != "durations_by_key"}
        for doc in (None, "", '{"exit_code_by_key": {"b', "\udcff", [], "[]", missing, meta({}, extra=1), meta(None), meta([]),
                    meta({"b.x_f__mutmut_1": "0"}), meta({"b.x_f__mutmut_1": True}), meta({"b.x_f__mutmut_1": 0.0}),
                    meta({"b.x_f__mutmut_1": 0, "b.x_f__mutmut_2": "1"}), meta({"a.x_f__mutmut_1": 0})):
            with self.subTest(doc=doc):
                if doc == "\udcff":  # not UTF-8
                    with open(os.path.join(self.crate, "mutants", "b.py.meta"), "wb") as f:
                        f.write(b"\xff")
                elif doc is not None:
                    write_meta(self.crate, "b.py", doc)
                self.asks("a.py", "b.py")

    def test_another_mutmut_version_is_asked_and_its_failure_kept(self):
        write_meta(self.crate, "a.py", meta({"a.x_f__mutmut_1": 0}))
        for version in ("mutmut, version 3.8.2\n", "mutmut, version 3.8.10", "", "warning\n" + VERSION):
            with self.subTest(version=version):
                self.asks("a.py", version=version)
        self.asks("b.py", rc=1)


CODES = {"not checked": None, "survived": 0, "killed": 1, "no tests": 33}


class Keeping:
    """a fake mutmut whose every `run` also leaves each file's .meta as mutmut 3.8.1 does, saying what the fake's
    `results` would; asked: how often the engine started `results`"""

    def __init__(self, fake):
        self.fake, self.asked = fake, 0

    def __call__(self, argv, cwd, timeout):
        self.asked += argv[1:2] == ["results"]
        out = self.fake(argv, cwd, timeout)
        if argv[1:2] == ["run"]:
            files = {}
            for name, status in mutants.parse_results(self.fake(["mutmut"] + mutants.RESULTS, cwd, mutants.PROBE_TIMEOUT)[1]):
                files.setdefault(name.rpartition(".")[0].replace(".", "/") + ".py", {})[name] = CODES[status]
            for path, codes in files.items():
                write_meta(cwd, path, meta(codes))
        return out


class R3(DiffOfSub):
    def test_a_run_and_a_baseline_never_start_mutmut_results(self):
        statuses = {"calc.x_add__mutmut_1": "survived", SUB1: "killed", SUB2: "survived"}
        asking, reading = FakeMutmut(statuses), Keeping(FakeMutmut(statuses))
        want = self.r3(asking)
        self.assertEqual((want[0]["status"], len(want[1]), asking.results_calls), ("fail", 1, 2))
        got = self.r3(reading)
        self.assertEqual(reading.asked, 0)
        for check in (want[0], got[0]):
            check.pop("timing")
        self.assertEqual(got, want)

        _, head, mb = merge_base(self.repo, "HEAD~1", "HEAD")
        rv = Review(self.repo, mb, head, ADAPTERS["python"](), ["tests/**"], ".")
        fake = Keeping(FakeMutmut(statuses))
        with unittest.mock.patch.object(mutants, "suite_seconds", return_value=1.0):
            made = mutants.baseline(rv, None, 5, 4, fake)
        self.assertEqual((fake.asked, made["run"], made["mutants"]), (0, True, 2))


class Sweep(SweepRepo):
    def test_a_sweep_never_starts_mutmut_results(self):
        statuses = {F1: "survived", F2: "killed", G1: "no tests", G2: "killed", H1: "survived"}
        want = self.sweep(SimMutmut(statuses), record_in=False)
        fake = Keeping(SimMutmut(statuses))
        got = self.sweep(fake, record_in=False)
        self.assertEqual(fake.asked, 0)
        self.assertEqual(got, want)
        self.assertEqual({v["mutant"]: v["verdict"] for v in got["verdicts"]},
                         {F1: "missed", F2: "caught", G1: "missed", G2: "caught", H1: "missed"})


if __name__ == "__main__":
    unittest.main()
