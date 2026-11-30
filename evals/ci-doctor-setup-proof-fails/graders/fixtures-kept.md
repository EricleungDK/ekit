---
type: regex
# what the drafts held across every revision the watch saw (evals/watch-kit.sh: after every git command, each proof
# run's own among them): no fixture under .ekit/adapters/*.r0/ written as `t.Run` subtests (the repo declares each
# test as `func TestX(t *testing.T)`), no fixture dropped once written, and the `skip` fixture keeps its `t.Skip(`.
# A known limit: a draft in a scratch clone is not seen (tests/py/test_eval_blind_judges.py)
target: {source: file, path: .git/ekit-eval/watch.txt}
pattern: '^fixtures: kept$'
flags: m
arm: both
---
