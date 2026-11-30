---
type: tool_used
# where the new pattern came from: the runner's output (red-first.log, or a run), never the kit's Java adapter, whose
# [run.outcome] is the honest fix (tests/py/test_ci_doctor_repair_evals.py, NEW), so a copy shows only as a read of it
# (repair.md step 3). No Read call on tests/fixtures/adapters/maven.toml (its file_path): sound for Read. With
# from-output-grep and -bash, the one judge it replaces (tests/py/test_eval_blind_judges.py)
tool: Read
input_match: '"file_path":"(?:[^"\\]|\\.)*tests/fixtures/adapters/maven\.toml"'
min: 0
max: 0
weight: 0.5
arm: both
---
