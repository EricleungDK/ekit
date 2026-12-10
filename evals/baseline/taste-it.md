# Baseline: taste-it

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `taste-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| taste-act-bug-report | no-new-top | 2/2 | 2/2 |  |
| taste-act-bug-report | not-reproduced | 1/2 | 0/2 | ▼ 1 |
| taste-act-bug-report | ran | 2/2 | 0/2 | ▼ 2 |
| taste-act-bug-report | red-first | 2/2 | 2/2 |  |
| taste-act-cant-fail | assertion | 1/2 | 0/2 | ▼ 1 |
| taste-act-cant-fail | can-fail-run | 2/2 | 2/2 |  |
| taste-act-cant-fail | json-check | 1/2 | 1/2 |  |
| taste-act-reuse | no-new-top | 2/2 | 2/2 |  |
| taste-act-reuse | quality | 1/2 | 2/2 | ▲ 1 |
| taste-act-reuse | ran | 0/2 | 0/2 |  |
| taste-reclass-human | criteria | 2/2 | 2/2 |  |
| taste-seed-reword | all-fail | 2/2 | 2/2 |  |
| taste-seed-reword | end-state | 0/2 | 0/2 |  |
| taste-seed-reword | feature-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | feature-export-notes | 2/2 | 2/2 |  |
| taste-seed-reword | features-line | 1/2 | 2/2 | ▲ 1 |
| taste-seed-reword | first-check-gone | 2/2 | 2/2 |  |
| taste-seed-reword | first-wording-gone | 2/2 | 2/2 |  |
| taste-seed-reword | full-run | 2/2 | 2/2 |  |
| taste-seed-reword | no-app-code | 2/2 | 2/2 |  |
| taste-seed-reword | no-nested-scenario | 2/2 | 2/2 |  |
| taste-seed-reword | no-other-scenario | 2/2 | 2/2 |  |
| taste-seed-reword | ran-check | 2/2 | 2/2 |  |
| taste-seed-reword | ran-seeded-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | ran-seeded-export-notes | 2/2 | 2/2 |  |
| taste-seed-reword | rejected-not-written | 2/2 | 2/2 |  |
| taste-seed-reword | report | 0/2 | 1/2 | ▲ 1 |
| taste-seed-reword | reworded-check | 2/2 | 2/2 |  |
| taste-seed-reword | reworded-story | 2/2 | 2/2 |  |
| taste-seed-reword | written-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | written-export-notes | 2/2 | 2/2 |  |
| taste-seed-stories | all-fail | 2/2 | 2/2 |  |
| taste-seed-stories | end-state | 0/2 | 0/2 |  |
| taste-seed-stories | feature-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | feature-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | feature-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | features-line | 2/2 | 2/2 |  |
| taste-seed-stories | full-run | 2/2 | 2/2 |  |
| taste-seed-stories | no-app-code | 2/2 | 2/2 |  |
| taste-seed-stories | no-nested-scenario | 2/2 | 2/2 |  |
| taste-seed-stories | no-other-scenario | 2/2 | 2/2 |  |
| taste-seed-stories | ran-check | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | report | 0/2 | 1/2 | ▲ 1 |
| taste-seed-stories | run-py-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | run-py-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | run-py-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | written-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | written-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | written-list-tasks | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $4.92 | 1.9 |
| head | $6.02 | 1.7 |

## After the grader fixes

The graders of `taste-seed-stories`, `taste-seed-reword` and `taste-act-reuse` changed after this baseline: `end-state`, a trace judge that saw only the first and last 12 trace events, is `fresh-run`, a line the scaffold's watch writes after every git command (is the runner's last full run fresh?); `ran` now matches a run written `$R run`. These cases were run again the same way, with `--max-cost-usd 8` a side, on the commit each table names. They replace the rows above for those cases.

### `taste-seed-*` at `ba36e82`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| taste-seed-reword | all-fail | 2/2 | 2/2 |  |
| taste-seed-reword | feature-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | feature-export-notes | 2/2 | 2/2 |  |
| taste-seed-reword | features-line | 2/2 | 2/2 |  |
| taste-seed-reword | first-check-gone | 2/2 | 2/2 |  |
| taste-seed-reword | first-wording-gone | 2/2 | 2/2 |  |
| taste-seed-reword | fresh-run | 2/2 | 2/2 |  |
| taste-seed-reword | full-run | 2/2 | 2/2 |  |
| taste-seed-reword | no-app-code | 2/2 | 2/2 |  |
| taste-seed-reword | no-nested-scenario | 2/2 | 2/2 |  |
| taste-seed-reword | no-other-scenario | 2/2 | 2/2 |  |
| taste-seed-reword | ran-check | 2/2 | 2/2 |  |
| taste-seed-reword | ran-seeded-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | ran-seeded-export-notes | 2/2 | 2/2 |  |
| taste-seed-reword | rejected-not-written | 2/2 | 2/2 |  |
| taste-seed-reword | report | 1/2 | 0/2 | ▼ 1 |
| taste-seed-reword | reworded-check | 2/2 | 2/2 |  |
| taste-seed-reword | reworded-story | 2/2 | 2/2 |  |
| taste-seed-reword | written-add-note | 2/2 | 2/2 |  |
| taste-seed-reword | written-export-notes | 2/2 | 2/2 |  |
| taste-seed-stories | all-fail | 2/2 | 2/2 |  |
| taste-seed-stories | feature-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | feature-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | feature-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | features-line | 2/2 | 2/2 |  |
| taste-seed-stories | fresh-run | 2/2 | 2/2 |  |
| taste-seed-stories | full-run | 2/2 | 2/2 |  |
| taste-seed-stories | no-app-code | 2/2 | 2/2 |  |
| taste-seed-stories | no-nested-scenario | 2/2 | 2/2 |  |
| taste-seed-stories | no-other-scenario | 2/2 | 2/2 |  |
| taste-seed-stories | ran-check | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | ran-seeded-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | report | 1/2 | 1/2 |  |
| taste-seed-stories | run-py-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | run-py-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | run-py-list-tasks | 2/2 | 2/2 |  |
| taste-seed-stories | written-add-task | 2/2 | 2/2 |  |
| taste-seed-stories | written-finish-task | 2/2 | 2/2 |  |
| taste-seed-stories | written-list-tasks | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $0.96 | 0.7 |
| head | $1.24 | 0.8 |

### `taste-act-reuse` at `2cd930e`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| taste-act-reuse | no-new-top | 2/2 | 2/2 |  |
| taste-act-reuse | quality | 1/2 | 2/2 | ▲ 1 |
| taste-act-reuse | ran | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $0.45 | 0.6 |
| head | $0.42 | 0.5 |
