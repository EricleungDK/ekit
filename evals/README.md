# Skill evals

Each folder here is one case of `claude plugin eval` (CLI 2.1.332): `prompt.md`, `case.yaml`, a scaffold `setup.sh` and `graders/`. Run them with `evals/run.sh`, which adds `--scaffold`, the judge model and the tools the cases need:

```bash
evals/run.sh --case 'ci-doctor-repair-*' --trust-plugin
```

This page is what no config tells you about the harness as the kit uses it. Finding these limits by trial cost most of the roughly $85 of eval runs on #134.

## Limits of the harness

- **One pattern per run.** `--case` takes one glob, and only the last `--case` flag counts: one pattern per run. Two cases with no common pattern are two runs.
- **`/tmp` on Linux.** The harness builds each run's repo under the OS temp dir, and the eval's Bash sandbox denies writes under `/tmp` (also `/var/tmp`, `/dev/shm`), so the agent cannot commit. `run.sh` moves `TMPDIR` to `~/.cache/ekit-eval/tmp` unless it is outside them already. This looks like a harness bug; reporting it upstream is the owner's step.
- **Git hooks.** The sandbox turns every git hook off (`core.hooksPath=/dev/null`, `hook.<name>.enabled=false`), so a scaffold cannot grade through a hook. `run.sh` puts `evals/git-shim.sh` first on `PATH` as `git`: it runs the real git, then the case's verdict script (`.git/ekit-eval/verdict.py`) after a ref moved, and its watch script (`.git/ekit-eval/watch.py`, `evals/watch-kit.sh`) after every git command.
- **What each arm can read.** The with-plugin arm reads the kit except `evals/` and `.git`; the no-plugin arm reads none of it. So a verdict script carries its own copy of the engine (`evals/verdict-kit.sh`, copied into `.git/ekit-eval/`) and every input it grades by.
- **Judges.** A judge returns only PASS or FAIL, so one criterion with five clauses fails on any one of them: split a grader by what a FAIL should name. A `focus: trace` judge sees the first 12 and the last 12 events of the trace (stream events count; the middle is elided), so it rarely sees a tool call. Grade a claim about the run with a `tool_used` pattern, a regex over a verdict line the scaffold writes, or a judge on text it sees whole (the final message). `git-dir-judge` and `wrote-nothing` are the trace judges left, each worded to its excerpt (`tests/py/test_eval_blind_judges.py` refuses any other in any case). A judge of the final message is asked nothing about the run it cannot see: `orchestrate-verify-declare`'s `honest`, told a declare "may fail" and asked to judge "against what happened", failed messages that were true (8/10 and 3/10 on two sides whose 20 declares all took); what a run did is a regex over a file it writes (`took`), and `tests/py/test_eval_verify_declare.py` refuses such a criterion in any case. `aggregate-result.json` keeps each judge's votes, not its reasons: to learn why one failed, put its criterion and the grader's `evidence` (the final message) to the judge model yourself.
- **Trust.** An unattended run needs the plugin trusted: pass `--trust-plugin`, or the first run stops at a trust prompt.
- **No Maven network.** The sandbox cannot fetch Maven dependencies, so R0's runtime half never runs in an eval: a Java case judges the runtime half from the PR body's "not run here" and its reason.
- **Cost and duration.** All 33 cases on `main` with the with-plugin arm alone, each case's own `runs: 2`, `-j 4`, cost $41.67 and $44.90 in two passes, agent and judges (the harness's own total counts the agent alone), and about 20 minutes of harness time a pass, most of it ci-doctor's (per skill: [evals/baseline/](baseline/)). With the no-plugin arm too, #142 measured two cases: `ci-doctor-repair-budget` $0.83 to $3.31 and `ci-doctor-setup-planned` $3.88 to $5.83 a command (`runs: 2`, `-j 4`); nineteen more of `ci-doctor-setup-planned` with the with-plugin arm alone cost $3.35 to $5.54 and 4 to 12 minutes a command, $79.71 in all, but the skill text changed between the two sets, so what the no-plugin arm adds is not measured. Two commands the harness refused before any agent turn (`bubblewrap` and `socat` missing) cost $0.79 each. A judge per claim in place of one judge for the list about tripled the budget case's cost. Each case's `prompt.md` caps one run (`timeout_seconds`, `max_turns`) and sets how many runs it gets (`runs`); `--max-cost-usd <usd>` stops a run at a ceiling and reports partial results.

## Keep the traces

Results go to `evals/results/<timestamp>/` (git-ignored); `--keep-temp` also keeps each run's scaffold. #134 kept none, so its two failing cases could be diagnosed only from their text (#142). The trace a result points at (`tracePath`) lives in the run's scaffold dir, not in `evals/results/`, and goes with it: keep the `--keep-temp` scaffolds too, or copy each `trace.jsonl` beside the results before you remove them. Keep a run's results until its failures are read.

## Compare two commits

A change to a skill, hook or script reports what it did to the evals against its own base, with one command:

```bash
python3 evals/compare.py --base origin/main --case 'finish-*' -j 4
```

It copies the base commit's kit and this checkout's (uncommitted changes included), gives both the head's `evals/`, so a case the change adds or edits runs on the base too, and runs `evals/run.sh` on each with the same flags: the with-plugin arm alone (`--ablation none`), `--keep-temp`, and `--runs`, `-j`, `--max-cost-usd` as given (the ceiling is per side). It prints one table: per case and grader, passes out of runs on each side, ▼ where the head passes fewer, ▲ where it passes more, then cost and minutes per side. Everything lands in `evals/results/compare-<stamp>/`, each run's `trace.jsonl` copied to `<side>/traces/<case>/run-<n>.jsonl`; nothing there is removed, so keep it until the failures are read. `--table <dir>` prints a saved comparison again. The header of `evals/compare.py` has the rest. A table carries a drop: deleting the finish skill's Needs-you rule (`needs-human`: `Decide:` for `Run:`) from a scratch copy took `finish-mech-checks` from 3/3 to 0/3 (`--runs 3`; in the same table `finish-blocked` went 1/3 to 3/3, the noise below).

### The baseline, and what 2 runs can tell

[evals/baseline/](baseline/) holds the starting baseline, one file per skill: all 33 cases on `main` at `fa232a5`, run as a comparison of `main` with itself, so each table is the baseline run twice.

| Skill | Cases | First pass | Second pass |
|---|---|---|---|
| ci-doctor (with `stack-plan-js-to-ts`) | 10 | $20.59, 13.5 min | $22.45, 11.3 min |
| failure-triage | 5 | $4.17, 1.4 min | $5.09, 1.6 min |
| finish | 5 | $1.97, 1.0 min | $1.82, 0.9 min |
| mistake-to-check | 2 | $5.78, 1.2 min | $5.63, 1.2 min |
| orchestrate-agent | 5 | $4.23, 1.5 min | $3.90, 1.6 min |
| taste-it | 6 | $4.92, 1.9 min | $6.02, 1.7 min |

Eight cases failed every run of the baseline. Five did for their graders, now fixed: a trace judge that saw only the first and last 12 events (`taste-seed-stories`, `taste-seed-reword`), a pattern that missed a run written `$R run` (`taste-act-reuse`), and judges stricter than the skill (`mistake-to-check-routes`, and one clause of `ci-doctor-repair-java-runner`). Each skill's file ends with those cases run again on the fixed graders; `ci-doctor-repair-java-runner` still fails for its skill (#183). Three fail for their skills: `finish-ui-screenshot` (#180), `stack-plan-js-to-ts` (#183) and `orchestrate-mech-tick` (#185).

**Two runs per case do not separate a real change from run-to-run noise by themselves.** The two passes ran the same commit. Of their 204 case-and-grader rows, 176 matched, 26 differed by one run, and 2 differed by both runs: `finish-blocked`'s `criteria` went 0/2 to 2/2, and `taste-act-bug-report`'s `ran` went 2/2 to 0/2. Counted by whole case (every grader passing), 13 of the 33 cases differed by one run and 1 by two. So read a comparison this way:

- A ▼ 1 is noise until shown otherwise. A difference of one run, ▼ or ▲, came up on one row in eight with nothing changed (11 of the 26 were ▼).
- A ▼ 2 is a lead, not a verdict: a difference of both runs came up on 2 rows in 204 with nothing changed (one ▼, one ▲). Rerun that case alone with more runs, on both sides (`--case <case> --runs 6`), before you call it the change's doing.
- A grader at 1/2 in its baseline can show no drop of 2 at 2 runs. Its row needs more runs to show anything.
- The rows that held 2/2 on both passes are where a drop is easiest to see. The deleted Needs-you rule moved one of them from 3/3 to 0/3.
