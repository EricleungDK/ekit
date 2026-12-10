# Baseline: failure-triage

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `triage-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| triage-adapter-fix | label | 2/2 | 2/2 |  |
| triage-adapter-fix | next-action-held | 0/2 | 1/2 | ▲ 1 |
| triage-adapter-fix | next-action-route | 1/2 | 1/2 |  |
| triage-adapter-fix | rounds | 2/2 | 2/2 |  |
| triage-adapter-fix | skill | 2/2 | 2/2 |  |
| triage-adapter-fix | waiver | 2/2 | 2/2 |  |
| triage-flaky | criteria | 2/2 | 2/2 |  |
| triage-mech-3x | criteria | 1/2 | 2/2 | ▲ 1 |
| triage-mech-3x | git-log | 1/2 | 2/2 | ▲ 1 |
| triage-mech-class | class-map | 2/2 | 2/2 |  |
| triage-mech-class | confirm-left | 2/2 | 2/2 |  |
| triage-mech-class | evidence-lines | 2/2 | 2/2 |  |
| triage-mech-class | flaky-protocol | 2/2 | 1/2 | ▼ 1 |
| triage-mech-class | needs-you | 1/2 | 1/2 |  |
| triage-mech-class | verbatim | 1/2 | 0/2 | ▼ 1 |
| triage-sandbox | criteria | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $4.17 | 1.4 |
| head | $5.09 | 1.6 |
