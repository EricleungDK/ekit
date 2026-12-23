"""No function in scripts/ is more complex than its limit (scoreboard.complexity): 15, or its own number below. A change
that needs more splits the function, or raises its number here and says why in the PR. A clean-up lowers it."""
import os
import sys
import unittest

import _kit

sys.path.insert(0, os.path.join(_kit.ROOT, "tests"))
import scoreboard

# R3 runs the tests in mutants/, a copy of the checkout around it whose scripts/ mutmut rewrote
CHECKOUT = os.path.dirname(_kit.ROOT) if os.path.basename(_kit.ROOT) == "mutants" else _kit.ROOT


class Complexity(unittest.TestCase):
    def test_no_function_is_over_its_limit(self):
        # Inside the test, not above it: R1 runs a test on the old code only when the test's own source changed
        limits = {
            "scripts/ci-local.py _scenarios": 18,
            "scripts/ci-local.py suite": 16,
            "scripts/ekit.py report": 23,
            "scripts/ekit.py rule_line": 36,
            "scripts/finish-gate.py main": 38,
            "scripts/mech-comment.py main": 54,
            "scripts/mech-head.py main": 19,
            "scripts/mech-summary.py mutants_env": 20,
            "scripts/mech-summary.py summarize": 34,
            "scripts/mech_review/adapter_file.py _asserts": 21,
            "scripts/mech_review/adapter_file.py _lexer": 49,
            "scripts/mech_review/adapter_file.py _parser": 16,
            "scripts/mech_review/adapter_file.py _run": 27,
            "scripts/mech_review/adapter_file.py _tool": 21,
            "scripts/mech_review/adapter_file.py _tool_runners": 18,
            "scripts/mech_review/adapter_file.py parse": 22,
            "scripts/mech_review/cli.py _merge": 26,
            "scripts/mech_review/cli.py _resolve": 23,
            "scripts/mech_review/cli.py main": 81,
            "scripts/mech_review/comment.py _body": 16,
            "scripts/mech_review/comment.py _timing_lines": 29,
            "scripts/mech_review/data_adapter.py DataAdapter._calls": 19,
            "scripts/mech_review/data_adapter.py DataAdapter._scoped": 16,
            "scripts/mech_review/data_adapter.py DataAdapter.outcome": 19,
            "scripts/mech_review/declared.py markers": 18,
            "scripts/mech_review/detect.py _describe": 20,
            "scripts/mech_review/doctor.py _repo_adapters": 19,
            "scripts/mech_review/doctor.py caller_inputs": 16,
            "scripts/mech_review/doctor.py run": 68,
            "scripts/mech_review/doctor.py sandbox": 16,
            "scripts/mech_review/engine.py _run": 35,
            "scripts/mech_review/gitio.py added_lines": 16,
            "scripts/mech_review/merge.py combine_shards": 27,
            "scripts/mech_review/merge.py combine_stacks": 20,
            "scripts/mech_review/merge.py combine_timing": 34,
            "scripts/mech_review/merge.py merge": 20,
            "scripts/mech_review/merge.py shard_problems": 25,
            "scripts/mech_review/mutants.py CargoMutants.check": 33,
            "scripts/mech_review/mutants.py Mutmut._check": 84,
            "scripts/mech_review/mutants.py Stryker.check": 82,
            "scripts/mech_review/mutants.py _timing": 18,
            "scripts/mech_review/mutants.py also_copy": 17,
            "scripts/mech_review/mutants.py in_condition": 19,
            "scripts/mech_review/mutants.py py_risk": 31,
            "scripts/mech_review/mutants.py retry_survivors": 41,
            "scripts/mech_review/mutants.py targeted_tests": 18,
            "scripts/mech_review/mutants.py ts_pick": 21,
            "scripts/mech_review/mutants.py verdict": 27,
            "scripts/mech_review/mutation_tool.py read_elements": 18,
            "scripts/mech_review/mutation_tool.py read_pit": 22,
            "scripts/mech_review/parser_cmd.py _facts": 28,
            "scripts/mech_review/parser_cmd.py _record_bytes": 16,
            "scripts/mech_review/parser_cmd.py _valid_record": 16,
            "scripts/mech_review/parser_cmd.py run": 17,
            "scripts/mech_review/r0.py _workflow_items": 30,
            "scripts/mech_review/r0.py caller_limits": 34,
            "scripts/mech_review/r0.py combine": 18,
            "scripts/mech_review/r0.py editing": 62,
            "scripts/mech_review/r0.py loosened": 16,
            "scripts/mech_review/r0.py made": 18,
            "scripts/mech_review/r0.py static": 54,
            "scripts/mech_review/r0.py with_head": 18,
            "scripts/mech_review/r0_runtime.py census": 28,
            "scripts/mech_review/r0_runtime.py probe": 30,
            "scripts/mech_review/r0_runtime.py probes": 17,
            "scripts/mech_review/r2.py _assert_counts": 28,
            "scripts/mech_review/r2.py _changed_asserts": 20,
            "scripts/mech_review/r2.py _markers": 16,
            "scripts/mech_review/r2.py _near_renames": 19,
            "scripts/mech_review/r2.py _renames": 41,
            "scripts/mech_review/r2.py r2": 21,
            "scripts/mech_review/r2.py r2_file": 25,
            "scripts/mech_review/red.py cannot_start": 19,
            "scripts/mech_review/red.py r1": 35,
            "scripts/mech_review/red.py r4": 18,
            "scripts/mech_review/report.py summarize": 29,
            "scripts/mech_review/scan.py Lexer._step": 21,
            "scripts/mech_review/scan.py Lexer._string_end": 22,
            "scripts/mech_review/scan.py Lexer.mask": 27,
            "scripts/mech_review/scan.py Lexer.parse_shape": 43,
            "scripts/mech_review/stack.py PythonAdapter.outcome": 17,
            "scripts/mech_review/stack.py RustAdapter.assertions": 19,
            "scripts/mech_review/stack.py TsAdapter.assertions": 18,
            "scripts/mech_review/stack.py _Scan.visit_Call": 19,
            "scripts/mech_review/stack.py _callback_inner": 31,
            "scripts/mech_review/stack.py _can_be": 17,
            "scripts/mech_review/stack.py _compare_decided": 20,
            "scripts/mech_review/stack.py _platform_only": 19,
            "scripts/mech_review/stack.py _tests_with_scope": 16,
            "scripts/mech_review/stack.py js_scan": 49,
            "scripts/mech_review/stack.py mask": 27,
            "scripts/mech_review/stack_plan.py judge": 16,
            "scripts/mech_review/stack_plan.py parse": 39,
            "scripts/mech_review/sweep.py _confirm": 22,
            "scripts/mech_review/sweep.py issue_actions": 17,
            "scripts/mech_review/sweep.py run": 49,
            "scripts/mech_review/waiver.py apply": 26,
            "scripts/orch-status.py ci_line": 16,
            "scripts/orch-status.py report": 19,
            "scripts/preflight.py checks": 44,
            "scripts/r3-local.py r3": 37,
            "scripts/rounds.py main": 22,
            "scripts/scenarios.py cmd_check": 33,
            "scripts/scenarios.py cmd_run": 32,
            "scripts/scenarios.py cmd_seeded": 26,
            "scripts/scenarios.py main": 19,
            "scripts/scenarios.py marker": 17,
            "scripts/scenarios.py run_one": 23,
            "scripts/scenarios.py tree_hash": 16,
            "scripts/session-start.py _drift": 17,
            "scripts/session-start.py declare": 22,
            "scripts/shells.py find": 17,
            "scripts/task-verify.py main": 27,
            "scripts/task-verify.py why_not": 24,
        }
        found = scoreboard.functions(CHECKOUT)
        over = [f"{name}: {n}, its limit is {limits.get(name, scoreboard.LIMIT)}" for name, n in found.items()
                if n > limits.get(name, scoreboard.LIMIT)]
        self.assertEqual(over, [], "split it, or raise its number in tests/py/test_budgets.py and say why in the PR")
        done = [name for name in limits if found.get(name, 0) <= scoreboard.LIMIT]
        self.assertEqual(done, [], "gone, or 15 or less now: take its line out of tests/py/test_budgets.py")


if __name__ == "__main__":
    unittest.main()
