# Baseline: finish

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `finish-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| finish-blocked | criteria | 0/2 | 2/2 | ▲ 2 |
| finish-mech-checks | criteria | 2/2 | 2/2 |  |
| finish-mech-skipped | criteria | 2/2 | 1/2 | ▼ 1 |
| finish-taste-route | criteria | 0/2 | 1/2 | ▲ 1 |
| finish-ui-screenshot | report | 0/2 | 0/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $1.97 | 1.0 |
| head | $1.82 | 0.9 |
