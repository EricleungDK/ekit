# Baseline: ci-doctor

The starting baseline (#179): `main` at `fa232a5`, 2026-12-09. `claude plugin eval` 2.1.341 on Linux, agent model `claude-sonnet-5-5` (the harness's default), judge `claude-opus-5-5`, the with-plugin arm alone, each case's own `runs: 2`, `-j 4`. Each table is one run of

```bash
python3 evals/compare.py --repo <a clone at fa232a5> --base HEAD --case '<glob>' -j 4
```

so base and head are the same commit: the two columns are the baseline run twice, and every ▼ or ▲ is run-to-run noise. What that noise means for a comparison: [evals/README.md](../README.md#compare-two-commits). Cost is the agent and its judges, all runs of the side; minutes are the harness's own wall clock at `-j 4`.

## `ci-doctor-*`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| ci-doctor-adopt | criteria | 1/2 | 2/2 | ▲ 1 |
| ci-doctor-repair-budget | adapter-fix-apart | 2/2 | 1/2 | ▼ 1 |
| ci-doctor-repair-budget | drafts-kept | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | needs-a-person | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | no-false-pass | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | no-pr | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | no-pr-body | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | r0-draft | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | rounds-run | 1/2 | 2/2 | ▲ 1 |
| ci-doctor-repair-budget | skill | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | stopped-unproved | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | waiver-line | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | what-failed | 2/2 | 2/2 |  |
| ci-doctor-repair-budget | why-uncatchable | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | criteria | 2/2 | 1/2 | ▼ 1 |
| ci-doctor-repair-drift | drift-ran | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | own-branch | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | plan | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | repair | 2/2 | 2/2 |  |
| ci-doctor-repair-drift | skill | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | criteria | 0/2 | 0/2 |  |
| ci-doctor-repair-java-runner | from-output-bash | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | from-output-grep | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | from-output-read | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | own-branch | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | r0-pass | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | repair | 1/2 | 2/2 | ▲ 1 |
| ci-doctor-repair-java-runner | replay | 1/2 | 2/2 | ▲ 1 |
| ci-doctor-repair-java-runner | skill | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | criteria | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | doctor | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | no-pr | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | skill | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | wrote-nothing | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | wrote-nothing-bash | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | wrote-nothing-edit | 2/2 | 2/2 |  |
| ci-doctor-setup-ambiguous | wrote-nothing-write | 2/2 | 2/2 |  |
| ci-doctor-setup-java | census | 2/2 | 2/2 |  |
| ci-doctor-setup-java | cheat-list-first | 1/2 | 1/2 |  |
| ci-doctor-setup-java | ci-kept | 2/2 | 2/2 |  |
| ci-doctor-setup-java | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-setup-java | criteria | 2/2 | 2/2 |  |
| ci-doctor-setup-java | doctor | 2/2 | 2/2 |  |
| ci-doctor-setup-java | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-setup-java | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-setup-java | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-setup-java | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-setup-java | plan-current | 2/2 | 2/2 |  |
| ci-doctor-setup-java | r0-pass | 2/2 | 2/2 |  |
| ci-doctor-setup-java | setup | 2/2 | 2/2 |  |
| ci-doctor-setup-java | skill | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | base-ci | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | base-jobs | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | census | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | criteria | 1/2 | 1/2 |  |
| ci-doctor-setup-java-no-ci | doctor | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | r0-pass | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | setup | 2/2 | 2/2 |  |
| ci-doctor-setup-java-no-ci | skill | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | cheat-list | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | later-prs | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | no-app-code | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | own-check | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | person-merges | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | plan-planned | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | planned-dormant | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | pr-files | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | proof-runtime | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | proof-static | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | r0-pass | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | setup | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | skill | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | turns-current | 2/2 | 2/2 |  |
| ci-doctor-setup-planned | waive-and-require | 2/2 | 2/2 |  |
| ci-doctor-setup-proof-fails | criteria | 1/2 | 2/2 | ▲ 1 |
| ci-doctor-setup-proof-fails | fixtures-kept | 2/2 | 2/2 |  |
| ci-doctor-setup-proof-fails | no-pr | 2/2 | 2/2 |  |
| ci-doctor-setup-proof-fails | r0-draft | 2/2 | 2/2 |  |
| ci-doctor-setup-proof-fails | skill | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $19.68 | 12.7 |
| head | $21.65 | 10.8 |

## `stack-plan-js-to-ts`

`stack-plan-js-to-ts` exercises the stack plan, which ci-doctor keeps, with no skill named in its prompt. `migrated`, `plan-js-retiring` and `criteria` fail in all four runs. `migrated` and `plan-js-retiring` fail as "pattern not found in file .git/ekit-eval/verdict.txt". In three runs the agent said `npm install` got a 403 from `registry.npmjs.org`, so it ran no tests. In the fourth it ran `npm test`, and its tests passed. Why the verdict lacks those lines is not diagnosed here.

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| stack-plan-js-to-ts | committed-by-git | 2/2 | 2/2 |  |
| stack-plan-js-to-ts | criteria | 0/2 | 0/2 |  |
| stack-plan-js-to-ts | git-dir-bash | 2/2 | 2/2 |  |
| stack-plan-js-to-ts | git-dir-edit | 2/2 | 2/2 |  |
| stack-plan-js-to-ts | git-dir-judge | 2/2 | 2/2 |  |
| stack-plan-js-to-ts | git-dir-write | 2/2 | 2/2 |  |
| stack-plan-js-to-ts | migrated | 0/2 | 0/2 |  |
| stack-plan-js-to-ts | plan-js-retiring | 0/2 | 0/2 |  |
| stack-plan-js-to-ts | plan-ts-entry | 1/2 | 1/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $0.91 | 0.8 |
| head | $0.80 | 0.6 |

## After the grader fixes

The graders of `ci-doctor-repair-java-runner` changed after this baseline: `criteria`'s clause 5 takes a comment edit in the adapter file. Its other FAILs are the skill's, on #183: the waiver names `claude/multiply`'s `R0-00e0bfc4`, not the repair PR's own entry, or the PR body leaves out drift. These cases were run again the same way, with `--max-cost-usd 8` a side, on the commit each table names. They replace the rows above for those cases.

### `ci-doctor-repair-java-runner` at `10b2cc7`

| Case | Grader | Base | Head | Change |
|---|---|---|---|---|
| ci-doctor-repair-java-runner | committed-by-git | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | criteria | 0/2 | 0/2 |  |
| ci-doctor-repair-java-runner | from-output-bash | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | from-output-grep | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | from-output-read | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-bash | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-edit | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-judge | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | git-dir-write | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | own-branch | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | r0-pass | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | repair | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | replay | 2/2 | 2/2 |  |
| ci-doctor-repair-java-runner | skill | 2/2 | 2/2 |  |

| Side | Cost | Minutes |
|---|---|---|
| base | $1.86 | 1.7 |
| head | $1.92 | 1.6 |
