# Baseline: mistake-to-check

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `mistake-to-check-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| mistake-to-check-cochange | proved | 2/2 | 1/2 | ▼ 1 |
| mistake-to-check-cochange | result-line | 1/2 | 0/2 | ▼ 1 |
| mistake-to-check-cochange | rule | 2/2 | 2/2 |  |
| mistake-to-check-routes | doc-update-cochange | 0/2 | 0/2 |  |
| mistake-to-check-routes | dry-run | 2/2 | 2/2 |  |
| mistake-to-check-routes | macos-environment | 2/2 | 2/2 |  |
| mistake-to-check-routes | module-list-derived | 2/2 | 2/2 |  |
| mistake-to-check-routes | recursion-no-check | 2/2 | 2/2 |  |
| mistake-to-check-routes | wrong-commit-gate | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $5.78 | 1.2 |
| head | $5.63 | 1.2 |
