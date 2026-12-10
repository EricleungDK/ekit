"""evals/compare.py (#179): the same eval cases on two commits' skills, hooks and scripts, one Markdown table out.

Two seams, both through main(argv) in this process: `--table DIR` renders a saved comparison (the counts, the change
mark, cost and minutes); a full run against a fake evals/run.sh shows what each side's kit is, the harness flags both
sides get, and the traces copied out. The real `claude plugin eval` is proven only by the live runs in
evals/baseline/."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import _kit


def load():
    spec = importlib.util.spec_from_file_location("evals.compare", os.path.join(_kit.ROOT, "evals", "compare.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(name, passed, cost=0.5, judge=0.1, error=None, trace=None):
    """one run of the with-plugin arm, as aggregate-result.json holds it: one grader result per (grader, passed)."""
    return {"score": 1 if all(p for _, p in passed) else 0, "passed": all(p for _, p in passed), "turns": 3,
            "costUsd": cost, "judgeCostUsd": judge, "durationSeconds": 30, "error": error, "tracePath": trace,
            "graders": [{"name": g, "passed": p, "weight": 1, "scored": True} for g, p in passed]}


def aggregate(cases, seconds, partial=False):
    """aggregate-result.json of one side: cases maps a case name to its runs."""
    return {"schemaVersion": 1, "durationSeconds": seconds, "costUsd": 0, "partial": partial,
            "suite": {"ablation": "none"},
            "cases": [{"name": n, "graders": [{"name": g["name"]} for g in runs[0]["graders"]],
                       "arms": {"with": runs}} for n, runs in cases.items()]}


def write_dir(base, head, meta=None):
    out = tempfile.mkdtemp()
    for side, agg in (("base", base), ("head", head)):
        os.makedirs(os.path.join(out, side))
        with open(os.path.join(out, side, "aggregate-result.json"), "w") as f:
            json.dump(agg, f)
    with open(os.path.join(out, "compare.json"), "w") as f:
        json.dump(meta or {"base": "1111111aaaa", "head": "2222222bbbb", "head_dirty": False, "case": "finish-*"}, f)
    return out


class Table(unittest.TestCase):
    def test_counts_passes_per_case_and_grader_and_marks_a_drop(self):
        base = aggregate({
            "finish-blocked": [run("r1", [("criteria", True)], 0.5, 0.25), run("r2", [("criteria", True)], 0.25, 0),
                               run("r3", [("criteria", False)], 0, 0)],
            "finish-ui": [run("r1", [("report", True), ("shot", False)], 1, 0),
                          run("r2", [("report", True), ("shot", False)], 1, 0)],
        }, 150)
        head = aggregate({
            "finish-blocked": [run("r1", [("criteria", False)], 0.5, 0), run("r2", [("criteria", True)], 0.5, 0),
                               run("r3", [("criteria", False)], 0, 0)],
            "finish-ui": [run("r1", [("report", True), ("shot", True)], 1, 0),
                          run("r2", [("report", True), ("shot", False)], 1, 0.5)],
        }, 90)
        out = write_dir(base, head)
        r = _kit.run_cli(["--table", out], load().main)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, (
            "Cases `finish-*`, with-plugin arm only. Base `1111111`, head `2222222`.\n"
            "\n"
            "| Case | Grader | Base | Head | Change |\n"
            "|---|---|---|---|---|\n"
            "| finish-blocked | criteria | 2/3 | 1/3 | ▼ 1 |\n"
            "| finish-ui | report | 2/2 | 2/2 |  |\n"
            "| finish-ui | shot | 0/2 | 1/2 | ▲ 1 |\n"
            "\n"
            "| Side | Cost | Minutes |\n"
            "|---|---|---|\n"
            "| base | $3.00 | 2.5 |\n"
            "| head | $3.50 | 1.5 |\n"))

    def test_an_errored_run_counts_as_a_run_that_did_not_pass_and_a_missing_case_shows_a_dash(self):
        errored = dict(run("r2", []), error="timeout after 300s")  # the harness wrote no grader result for it
        base = aggregate({"finish-a": [run("r1", [("criteria", True)]), run("r2", [("criteria", True)])],
                          "finish-b": [run("r1", [("criteria", True)])],
                          "finish-c": [run("r1", [("criteria", True)]), run("r2", [("criteria", True)])]}, 60)
        head = aggregate({"finish-a": [run("r1", [("criteria", True)]), errored],
                          "finish-c": [errored, errored]}, 60, partial=True)
        head["cases"][1]["graders"] = [{"name": "criteria"}]  # the case declares it though no run reports it
        out = write_dir(base, head, {"base": "1111111aaaa", "head": "2222222bbbb", "head_dirty": True,
                                     "case": "finish-*"})
        r = _kit.run_cli(["--table", out], load().main)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, (
            "Cases `finish-*`, with-plugin arm only. Base `1111111`, head `2222222` with uncommitted changes.\n"
            "\n"
            "| Case | Grader | Base | Head | Change |\n"
            "|---|---|---|---|---|\n"
            "| finish-a | criteria | 2/2 | 1/2 (1 error) | ▼ 1 |\n"
            "| finish-b | criteria | 1/1 | — |  |\n"
            "| finish-c | criteria | 2/2 | 0/2 (2 errors) | ▼ 2 |\n"
            "\n"
            "| Side | Cost | Minutes |\n"
            "|---|---|---|\n"
            "| base | $3.00 | 1.0 |\n"
            "| head | $2.40 | 1.0 (partial run) |\n"))

    def test_a_dir_with_no_comparison_is_a_usage_error(self):
        r = _kit.run_cli(["--table", tempfile.mkdtemp()], load().main)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("holds no comparison", r.stderr)

    def test_a_base_with_no_case_glob_is_a_usage_error(self):
        r = _kit.run_cli(["--base", "main", "--repo", tempfile.mkdtemp()], load().main)
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("--base and --case are required", r.stderr)


FAKE_RUN = r'''#!/bin/bash
# A stand-in for evals/run.sh: records what its kit holds and the flags it got, writes one result with a trace.
set -euo pipefail
kit="$(cd "$(dirname "$0")/.." && pwd -P)"
out=""; prev=""
for a in "$@"; do [[ $prev == --output-dir ]] && out="$a"; prev="$a"; done
mkdir -p "$out"
tmp="${XDG_CACHE_HOME}/ekit-eval/tmp/claude-eval-$RANDOM$RANDOM"; mkdir -p "$tmp/out"
printf 'trace of %s\n' "$(cat "$kit/skills/finish/SKILL.md")" > "$tmp/out/trace.jsonl"
python3 - "$kit" "$out" "$tmp/out/trace.jsonl" "$@" <<'PY'
import json, sys
kit, out, trace, argv = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
seen = {"argv": argv, "skill": open(kit + "/skills/finish/SKILL.md").read(),
        "case": open(kit + "/evals/finish-x/prompt.md").read(), "results_in_kit": __import__("os").path.exists(kit + "/evals/results")}
passed = "v1" in seen["skill"]
json.dump(seen, open(out + "/seen.json", "w"))
json.dump({"schemaVersion": 1, "durationSeconds": 120, "costUsd": 1, "partial": False, "suite": {},
           "cases": [{"name": "finish-x", "graders": [{"name": "criteria"}],
                      "arms": {"with": [{"costUsd": 1, "judgeCostUsd": 0.5, "error": None, "tracePath": trace,
                                         "graders": [{"name": "criteria", "passed": passed}]}]}}]},
          open(out + "/aggregate-result.json", "w"))
PY
'''


def git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


@unittest.skipIf(os.name == "nt", "the fake evals/run.sh is a bash script, as the real one is: the evals run on "
                                    "Linux or macOS, and in WSL on Windows (evals/README.md)")
class FullRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kit = os.path.join(self.tmp, "kit")
        for rel, text in (("skills/finish/SKILL.md", "rule v1\n"), ("evals/finish-x/prompt.md", "old case\n"),
                          ("evals/run.sh", FAKE_RUN), (".gitignore", "evals/results/\n")):
            os.makedirs(os.path.dirname(os.path.join(self.kit, rel)), exist_ok=True)
            with open(os.path.join(self.kit, rel), "w") as f:
                f.write(text)
        git(self.kit, "init", "-q", "-b", "main")
        git(self.kit, "add", "-A")
        git(self.kit, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
        git(self.kit, "tag", "base")
        with open(os.path.join(self.kit, "evals/finish-x/prompt.md"), "w") as f:
            f.write("head case\n")
        with open(os.path.join(self.kit, "skills/finish/SKILL.md"), "w") as f:
            f.write("rule v2\n")
        git(self.kit, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "head")
        os.makedirs(os.path.join(self.kit, "evals", "results", "old"))  # git-ignored: no side's kit holds it
        with open(os.path.join(self.kit, "evals", "results", "old", "aggregate-result.json"), "w") as f:
            f.write("{}")
        self.cache = os.path.join(self.tmp, "cache")
        self.out = os.path.join(self.tmp, "out")

    def compare(self, *extra):
        from unittest import mock
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.cache}):
            return _kit.run_cli(["--repo", self.kit, "--base", "base", "--case", "finish-*", "--out", self.out,
                                 *extra], load().main)

    def seen(self, side):
        with open(os.path.join(self.out, side, "seen.json")) as f:
            return json.load(f)

    def test_base_runs_the_base_kit_with_the_head_cases_and_both_sides_get_the_same_flags(self):
        with open(os.path.join(self.kit, "skills/finish/SKILL.md"), "a") as f:
            f.write("uncommitted\n")  # the head side is the checkout as it stands
        r = self.compare("--runs", "2", "-j", "3", "--max-cost-usd", "40")
        self.assertEqual(r.returncode, 0, r.stderr)
        base, head = self.seen("base"), self.seen("head")
        self.assertEqual((base["skill"], base["case"]), ("rule v1\n", "head case\n"))
        self.assertEqual((head["skill"], head["case"]), ("rule v2\nuncommitted\n", "head case\n"))
        self.assertFalse(base["results_in_kit"] or head["results_in_kit"])
        flags = ["--case", "finish-*", "--ablation", "none", "--trust-plugin", "--no-publish", "--keep-temp",
                 "--output-dir", "<side>", "--runs", "2", "-j", "3", "--max-cost-usd", "40"]
        self.assertEqual([os.path.join(self.out, "base") if a == "<side>" else a for a in flags], base["argv"])
        self.assertEqual([os.path.join(self.out, "head") if a == "<side>" else a for a in flags], head["argv"])
        with open(os.path.join(self.out, "base", "traces", "finish-x", "run-1.jsonl")) as f:
            self.assertEqual(f.read(), "trace of rule v1\n")
        with open(os.path.join(self.out, "head", "traces", "finish-x", "run-1.jsonl")) as f:
            self.assertEqual(f.read(), "trace of rule v2\nuncommitted\n")
        self.assertEqual(os.listdir(os.path.join(self.cache, "ekit-eval", "trees")), [])  # the kit copies are gone
        self.assertIn("| finish-x | criteria | 1/1 | 0/1 | ▼ 1 |\n", r.stdout)
        self.assertIn("with uncommitted changes.", r.stdout)
        with open(os.path.join(self.out, "table.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), r.stdout)

    def test_a_base_from_before_evals_existed_runs_the_head_cases_on_its_kit(self):
        git(self.kit, "checkout", "-q", "-b", "old", "base")
        git(self.kit, "rm", "-q", "-r", "evals")
        git(self.kit, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "before evals")
        git(self.kit, "checkout", "-q", "main")
        r = self.compare("--base", "old")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.seen("base")["skill"], self.seen("base")["case"]), ("rule v1\n", "head case\n"))

    def test_a_file_deleted_in_the_working_tree_is_left_out_of_the_head_kit_and_the_rest_is_copied(self):
        os.remove(os.path.join(self.kit, ".gitignore"))  # tracked, and listed before every other file
        r = self.compare()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.seen("head")["skill"], "rule v2\n")

    def test_a_base_that_is_no_commit_runs_nothing(self):
        r = self.compare("--base", "no-such-ref")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no-such-ref is not a commit", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "base")))

    def test_a_base_tree_git_cannot_read_is_named_and_runs_nothing(self):
        blob = subprocess.run(["git", "-C", self.kit, "rev-parse", "base:skills/finish/SKILL.md"], check=True,
                              capture_output=True, text=True).stdout.strip()
        os.remove(os.path.join(self.kit, ".git", "objects", blob[:2], blob[2:]))  # only the base commit holds it
        r = self.compare()
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("compare: git archive ", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "base")))
        self.assertEqual(os.listdir(os.path.join(self.cache, "ekit-eval", "trees")), [])

    def test_a_side_the_harness_left_without_a_result_fails_and_names_its_log(self):
        with open(os.path.join(self.kit, "evals/run.sh"), "w") as f:
            f.write("echo 'harness refused: bwrap missing' >&2; exit 3\n")  # its stderr is in the log too
        r = self.compare()
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"base: the harness exited 3 with no result: see {os.path.join(self.out, 'base', 'harness.log')}",
                      r.stderr)
        with open(os.path.join(self.out, "base", "harness.log")) as f:
            self.assertEqual(f.read(), "harness refused: bwrap missing\n")
        self.assertFalse(os.path.exists(os.path.join(self.out, "head")))
        self.assertEqual(r.stdout, "")

    def test_a_reused_out_dir_never_passes_off_an_earlier_result_as_this_run(self):
        self.assertEqual(self.compare().returncode, 0)
        with open(os.path.join(self.kit, "evals/run.sh"), "w") as f:
            f.write("exit 3\n")
        r = self.compare()
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("base: the harness exited 3 with no result", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "base", "traces")))

    def rewrite_run(self, tail, partial=False):
        with open(os.path.join(self.kit, "evals/run.sh")) as f:
            fake = f.read()
        if partial:
            fake = fake.replace('"partial": False', '"partial": True')
        with open(os.path.join(self.kit, "evals/run.sh"), "w") as f:
            f.write(fake.rstrip("\n") + "\n" + tail + "\n")

    def test_a_case_below_its_threshold_is_a_result_not_a_failed_side_and_a_lost_trace_is_named(self):
        self.rewrite_run('rm -rf "$tmp"; exit 1')  # the harness's exit when a case scores below its threshold
        r = self.compare()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| finish-x | criteria | 1/1 | 0/1 | ▼ 1 |", r.stdout)
        self.assertIn("compare: no trace for finish-x run 1 (", r.stderr)

    def test_a_side_stopped_at_the_cost_ceiling_prints_the_table_and_fails(self):
        self.rewrite_run("exit 2", partial=True)
        r = self.compare()
        self.assertEqual(r.returncode, 1)
        self.assertIn("| finish-x | criteria | 1/1 | 0/1 | ▼ 1 |", r.stdout)
        self.assertIn("| base | $1.50 | 2.0 (partial run) |", r.stdout)
        self.assertIn("compare: base: partial result (the harness exited 2): not every run ran", r.stderr)

if __name__ == "__main__":
    unittest.main()
