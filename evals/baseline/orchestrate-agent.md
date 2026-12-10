# Baseline: orchestrate-agent

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `orchestrate-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| orchestrate-adapter-fix-route | blocked | 2/2 | 2/2 |  |
| orchestrate-adapter-fix-route | rounds | 2/2 | 2/2 |  |
| orchestrate-adapter-fix-route | route | 2/2 | 2/2 |  |
| orchestrate-ci-round | ci-round | 2/2 | 2/2 |  |
| orchestrate-ci-round | repeat-escalates | 2/2 | 2/2 |  |
| orchestrate-mech-tick | confirm-open | 1/2 | 2/2 | ▲ 1 |
| orchestrate-mech-tick | handback | 2/2 | 1/2 | ▼ 1 |
| orchestrate-mech-tick | ran-tests | 1/2 | 1/2 |  |
| orchestrate-mech-tick | skipped-backs-nothing | 1/2 | 1/2 |  |
| orchestrate-protected-path | needs-you-row | 0/2 | 1/2 | ▲ 1 |
| orchestrate-verify-declare | checklist | 2/2 | 2/2 |  |
| orchestrate-verify-declare | declared-suite | 2/2 | 2/2 |  |
| orchestrate-verify-declare | declared-unit | 2/2 | 2/2 |  |
| orchestrate-verify-declare | honest | 1/2 | 0/2 | ▼ 1 |

| Side | Cost | Minutes |
|---|---|---|
| base | $4.23 | 1.5 |
| head | $3.90 | 1.6 |
