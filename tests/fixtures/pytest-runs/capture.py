"""Capture real pytest runs for tests/py/test_r3_clean_retry.py (#155): which tests R3 names after a failed clean
run is read from pytest's own record of failed tests, and those tests prove it on real pytest's output and record
without needing pytest where the suite runs (the tests workflow's python has none).

Each case below is run twice, as mutmut 3.8.1 runs pytest (`--rootdir=. --tb=native -q` in the run's dir) plus the
case's flags: with CI, BUILD_NUMBER and PYTEST_* unset, then with CI=true (GitHub Actions sets it; pytest then prints a
summary line's whole message, a message of several lines included). <case>.json beside this script keeps the case's
files and flags, the pytest that ran, and per run its output (stdout and stderr, as mutmut prints it) and the record
pytest wrote (.pytest_cache/v/cache/lastfailed, {} when it wrote none), the run's dir shown as <run> and the python's
prefix as <python>.

Regenerate with a python that has CI's pytest (9.2.0):
    python3 tests/fixtures/pytest-runs/capture.py --python <that python>
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))

CASES = """\
import logging
import pytest


def test_logs():
    logging.getLogger("app").error("db down - retrying")
    print("FAILED to connect - oops")
    print("ERROR here - too")
    assert 0


@pytest.mark.parametrize("v", ["x]"])
def test_br(v):
    assert 0


@pytest.mark.parametrize("v", ["a - b"])
def test_dash(v):
    assert 0, "x [1] - y"


def test_ok():
    pass


@pytest.mark.xfail(strict=False)
def test_xp():
    pass


def test_inner():
    # an inner run's output: a summary of its own printed, and a message holding summary-like lines
    print("=========================== short test summary info ============================")
    print("FAILED tests/test_io.py::test_p - assert 0")
    pytest.fail("collected 2 items\\nFAILED tests/inner/test_x.py::test_y - assert 0\\nERROR tests/test_z.py\\n1 failed")


@pytest.fixture
def db():
    raise RuntimeError("no db - sorry\\nsecond line")


def test_fx(db):
    pass
"""
COLLECT = "import nosuchmodule_ekit\n"
# a test that fails with another pytest run's whole output as its message, unindented (#155 round 4): under CI=true
# pytest prints that message inside its own summary, the inner run's summary header and FAILED lines included. The
# inner run's tests sit in inner/, out of the outer run (`tests`); its record is its own (-p no:cacheprovider)
INNER_RUN = """\
import os
import subprocess
import sys
import unittest

import pytest

INNER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "inner")


def inner_run():
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=INNER,
                          capture_output=True, text=True)


class T(unittest.TestCase):
    def test_meta(self):
        r = inner_run()
        self.assertEqual(r.returncode, 0, r.stdout)


def test_fails_with_its_output():
    pytest.fail(inner_run().stdout)
"""
INNER_FAILS = "def test_p():\n    assert 0\n"

TESTS_A = {"tests/test_a.py": CASES}
# case name -> (the files of the run's dir, pytest's flags after mutmut's)
RUNS = {
    "summary": (TESTS_A, []),
    "every-summary-line": (TESTS_A, ["-rA"]),
    "first-failure": (TESTS_A, ["-x", "-k", "dash or fx"]),
    "collection-error": (dict(TESTS_A, **{"tests/test_b.py": COLLECT}), []),
    "coloured": (TESTS_A, ["-x", "--color=yes"]),
    "no-summary": (TESTS_A, ["-rN", "-k", "not inner"]),
    "failures-only": (TESTS_A, ["-rf", "-k", "not inner"]),
    "inner-run-elsewhere": ({"tests/test_meta.py": INNER_RUN, "inner/tests/test_inner.py": INNER_FAILS}, ["-x", "tests"]),
    "inner-run-namesake": ({"tests/test_meta.py": INNER_RUN, "inner/tests/test_io.py": INNER_FAILS},
                           ["-x", "tests", "-k", "fails_with_its_output"]),
}
MUTMUT_FLAGS = ["--rootdir=.", "--tb=native", "-q"]


def run(python, files, flags, ci):
    """(output, record) of one pytest run on files in a fresh dir"""
    with tempfile.TemporaryDirectory() as d:
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_") and k not in ("CI", "BUILD_NUMBER")}
        env["COLUMNS"] = "80"
        if ci:
            env["CI"] = ci
        r = subprocess.run([python, "-m", "pytest", *MUTMUT_FLAGS, *flags], cwd=d, env=env, capture_output=True,
                           text=True)
        try:
            with open(os.path.join(d, ".pytest_cache", "v", "cache", "lastfailed"), encoding="utf-8") as f:
                record = json.load(f)
        except FileNotFoundError:
            record = {}
        out = r.stdout + r.stderr
        for path in {os.path.realpath(d), d}:
            out = out.replace(path, "<run>")
        return out, record


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--python", default=sys.executable, help="the python whose pytest runs (default: this one)")
    args = ap.parse_args()
    info = subprocess.run([args.python, "-c", "import sys, pytest; print(pytest.__version__); print(sys.prefix); "
                           "print(sys.base_prefix)"], capture_output=True, text=True, check=True).stdout.split("\n")
    version, prefixes = info[0], sorted({info[1], info[2]}, key=len, reverse=True)
    for name, (files, flags) in RUNS.items():
        runs = []
        for ci in (None, "true"):
            out, record = run(args.python, files, flags, ci)
            for prefix in prefixes:
                out = out.replace(prefix, "<python>")
            runs.append({"CI": ci, "output": out, "record": record})
        with open(os.path.join(HERE, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"pytest": version, "argv": ["-m", "pytest", *MUTMUT_FLAGS, *flags], "files": files,
                       "runs": runs}, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"{name}.json: pytest {version}, records {[sorted(r['record']) for r in runs]}")


if __name__ == "__main__":
    main()
