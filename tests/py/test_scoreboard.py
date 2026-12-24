"""tests/scoreboard.py: `main(root)` on a small tree with a log of its own. GitHub's answers have the shape its API gave
for ekit's own runs in December 2026, cut to the fields read; api() is the one thing replaced."""
import ast
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import _kit

sys.path.insert(0, os.path.join(_kit.ROOT, "tests"))
import scoreboard

LOG = ("when\tticket\tmetric\tbefore\tafter\tnote\n"
       "2026-12-23T10:00:00Z\tbaseline\tsuite_s\t\t400\t\n"
       "2026-12-23T10:00:00Z\tbaseline\tgate_min\t\t50\t\n"
       "2026-12-23T11:00:00Z\tbaseline\tuser_s\t\t60\t\n"
       "2026-12-23T10:00:00Z\tbaseline\twait_min\t\t40\t\n"
       "2026-12-23T10:00:00Z\tbaseline\tjob_min\t\t100\t\n"
       "2026-12-23T10:00:00Z\tbaseline\tover_15\t\t5\t\n"
       "2026-12-24T10:00:00Z\t#1\tgate_min\t50\t30\t\n"
       "2026-12-25T10:00:00Z\t#2\tgate_min\t30\t20\t\n"
       "2026-12-25T10:00:00Z\t#2\tuser_s\t60\t45\t\n")
BUSY = "def busy(a):\n" + "".join(f"    if a == {n}:\n        return {n}\n" for n in range(15))  # 15 ifs: 16


def job(name, end, conclusion="success", start="09:00:00", steps=({"name": "checkout"},)):
    return {"name": name, "id": 7, "conclusion": conclusion, "started_at": f"2026-12-24T{start}Z",
            "completed_at": f"2026-12-24T{end}Z", "steps": list(steps)}


def suite(end, conclusion="success"):
    step = {"name": "tests/run.sh", "started_at": "2026-12-24T09:01:00Z", "completed_at": f"2026-12-24T{end}Z"}
    return job("suite", "09:10:00", conclusion, steps=[step])


def run(number, sha="", conclusion="success", attempt=1, created="2026-12-24T09:00:00Z"):
    return {"id": number, "head_sha": sha, "conclusion": conclusion, "run_attempt": attempt, "created_at": created}


R3 = "mech-review / mech-review baseline (R3, once)"
NO_MACHINE = job("hooks-macos", "09:45:00", "cancelled", steps=[])  # GitHub found none for it: it ran no step
MAIN = [run(1), run(2, conclusion="failure"), run(3), run(4, created="2026-12-23T09:00:00Z")]
TESTS = [run(11, "code"), run(12, "docs"), run(13, "red", "failure"), run(14, "again", attempt=2),
         run(15, "nomac", "failure", attempt=2), run(16, "nosuite", "failure")]
MECH = [run(21, "code"), run(22, "docs"), run(23, "red"), run(24, "again"), run(25, "nomac"), run(26, "nosuite")]
JOBS = {1: [suite("09:06:00")],  # 300 s
        2: [suite("09:04:20"), NO_MACHINE],  # 200 s
        3: [suite("09:01:01", "failure")],
        4: [suite("09:09:59")],
        11: [job("suite", "09:10:00"), job("hooks-macos", "09:50:00", start="09:20:00")],
        13: [job("suite", "09:10:00", "failure")],
        14: [job("suite", "09:10:00", "failure")],  # and passed on the re-run
        15: [job("suite", "09:10:00"), NO_MACHINE],
        16: [job("suite", "09:15:00", "cancelled", steps=[])],
        21: [job("guard", "09:00:30"), job(R3, "09:25:00")],
        22: [job("guard", "09:00:30"), job(R3, "09:00:00", "skipped", steps=[])],
        23: [job(R3, "09:25:00")], 24: [job(R3, "09:25:00")], 25: [job(R3, "09:30:00")], 26: [job(R3, "09:05:00")]}


def github(path):
    if path.endswith("/logs"):
        return "2026-12-24T09:06:00Z        tests/py: slowest, seconds (CPU): test_a.py 9 (1), test_b.py 1 (1)\n"
    if path.startswith("actions/runs/"):
        number, _, attempt, _ = path.split("?")[0].split("/")[2:]
        return {"jobs": JOBS[int(number)] if attempt == "1" else []}
    return {"workflow_runs": MAIN if "event=push&branch=main" in path else TESTS if "tests.yml" in path else MECH}


class Scoreboard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        for path, text in ((".ekit/loop/log.tsv", LOG), ("scripts/a.py", BUSY), ("docs/x.md", "x\n")):
            self.write(path, text)

    def write(self, path, text):
        os.makedirs(os.path.dirname(os.path.join(self.root, path)), exist_ok=True)
        with open(os.path.join(self.root, path), "w", encoding="utf-8") as f:
            f.write(text)

    def board(self, api, root=None):
        out = io.StringIO()
        with mock.patch.object(scoreboard, "api", api), contextlib.redirect_stdout(out):
            rc = scoreboard.main(root or self.root)
        return rc, out.getvalue()

    def test_each_measure_shows_its_values_since_the_baseline(self):
        rc, out = self.board(github)
        self.assertEqual([line.split() for line in out.splitlines()[:7]],
                         [["baseline", "now", "target", "newest", "first"],
                          ["suite_s", "400", "250", "80.0", "300", "200"],
                          ["gate_min", "50", "20", "10.0", "20"],  # each row replaces the one before
                          ["user_s", "60", "45", "12.0", "45"],
                          ["wait_min", "40", "40", "8.0", "50", "30"],  # to the end of the last job that ran
                          ["job_min", "100", "53", "20.0", "66", "40"],  # 10 + 30 + 0.5 + 25, and 10 + 30
                          ["over_15", "5", "1", "1.0", "1"]])
        self.assertEqual(rc, 0)

    def test_the_lists_say_where_the_cost_is(self):
        _, out = self.board(github)
        self.assertIn("minutes per job, the newest code PR (code):\n   30.0  hooks-macos\n   25.0  " + R3, out)
        self.assertIn("slowest, seconds (CPU): test_a.py 9 (1), test_b.py 1 (1)\n", out)
        self.assertIn("most complex functions:\n     16  scripts/a.py busy\n", out)
        self.assertIn("largest files, KB:\n      0  scripts/a.py\n      0  docs/x.md\n", out)

    def test_nothing_since_the_baseline_is_a_dash_and_says_so(self):
        self.write(".ekit/loop/log.tsv", LOG[:LOG.index("2026-12-24")])
        rc, out = self.board(lambda path: {"workflow_runs": []})
        self.assertEqual([line.split()[:3] for line in out.splitlines()[1:6]],
                         [["suite_s", "400", "-"], ["gate_min", "50", "-"], ["user_s", "60", "-"], ["wait_min", "40", "-"],
                          ["job_min", "100", "-"]])
        self.assertIn("minutes per job: no code PR has passed CI since the baseline\n", out)
        self.assertIn("slowest modules: no suite has passed on main since the baseline\n", out)
        self.assertEqual(rc, 0)

    def test_a_value_github_does_not_give_is_a_question_mark_with_the_reason(self):
        def refused(path):
            raise OSError(f"gh api {path.split('?')[0]}: HTTP 403")

        with open(os.path.join(_kit.ROOT, ".ekit", "loop", "log.tsv"), encoding="utf-8") as f:
            self.write(".ekit/loop/log.tsv", f.read())  # the committed log: its rows name the same six measures
        rc, out = self.board(refused)
        rows = {line.split()[0]: line.split()[2] for line in out.splitlines()[1:7]}
        self.assertEqual({k: rows[k] for k in ("suite_s", "wait_min", "job_min")},
                         {"suite_s": "?", "wait_min": "?", "job_min": "?"})
        self.assertEqual(sorted(rows), ["gate_min", "job_min", "over_15", "suite_s", "user_s", "wait_min"])
        self.assertIn("suites: not read: gh api actions/workflows/tests.yml/runs: HTTP 403\n", out)
        self.assertEqual(rc, 1)

    def test_a_suite_job_that_was_split_is_a_question_mark(self):
        halves = [dict(suite("09:03:00"), name=f"suite ({n})") for n in (1, 2)]
        with mock.patch.dict(JOBS, {1: halves}):
            rc, out = self.board(github)
        self.assertEqual(out.splitlines()[1].split()[:3], ["suite_s", "400", "?"])
        self.assertIn("suites: not read: run 1 on main has no suite job with a tests/run.sh step\n", out)
        self.assertEqual(rc, 1)

    def test_a_suite_log_without_the_slowest_modules_says_so(self):
        rc, out = self.board(lambda path: "ALL PASS\n" if path.endswith("/logs") else github(path))
        self.assertIn("slowest: not read: the newest suite log on main has no such line\n", out)
        self.assertEqual(rc, 1)

    def test_complexity_counts_each_way_through_a_function(self):
        for n, body in ((1, "return a"), (2, "if a: return 1"), (3, "if a and b: return 1"),
                        (4, "if a or b or c: return 1"), (3, "for x in a:\n  while x: x -= 1"),
                        (2, "return [x for x in a]"), (4, "return {x for x in a if x if b}"),
                        (3, "return 1 if a else 2 if b else 3"),
                        (3, "try: a()\n except OSError: pass\n except KeyError: pass"),
                        (3, "with a: assert b"), (3, "def inner():\n  if a: return b and c")):
            with self.subTest(body=body):
                fn = ast.parse(f"def f(a, b, c):\n {body}\n").body[0]
                self.assertEqual(scoreboard.complexity(fn), n)

    def test_a_method_is_named_by_its_class(self):
        self.write("scripts/a.py", "class A:\n    def m(self):\n        def inner():\n            pass\n")
        self.assertEqual(scoreboard.functions(self.root), {"scripts/a.py A.m": 1, "scripts/a.py A.m.inner": 1})


if __name__ == "__main__":
    unittest.main()
