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
- **Judges.** A judge returns only PASS or FAIL, so one criterion with five clauses fails on any one of them: split a grader by what a FAIL should name. A `focus: trace` judge sees the first 12 and the last 12 events of the trace (stream events count; the middle is elided), so it rarely sees a tool call. Grade a claim about the run with a `tool_used` pattern, a regex over a verdict line the scaffold writes, or a judge on text it sees whole (the final message). `git-dir-judge` and `wrote-nothing` are the trace judges left, each worded to its excerpt. `aggregate-result.json` keeps each judge's votes, not its reasons: to learn why one failed, put its criterion and the grader's `evidence` (the final message) to the judge model yourself.
- **Trust.** An unattended run needs the plugin trusted: pass `--trust-plugin`, or the first run stops at a trust prompt.
- **No Maven network.** The sandbox cannot fetch Maven dependencies, so R0's runtime half never runs in an eval: a Java case judges the runtime half from the PR body's "not run here" and its reason.
- **Cost and duration.** What a full run costs and how long it takes is not measured: #134 recorded only its total, roughly $85 across all its eval runs. Two cases are measured (#142, twelve live commands, each with the no-plugin arm, `runs: 2`, `-j 4`): `ci-doctor-repair-budget` $0.83 to $3.31 and 1 to 2 minutes a command, `ci-doctor-setup-planned` $3.88 to $5.83 and 5 to 8 minutes. Nineteen more of `ci-doctor-setup-planned` with the with-plugin arm alone (`--ablation none`, `runs: 2`, `-j 4`) cost $3.35 to $5.54 and 4 to 12 minutes a command, $79.71 in all; the skill text changed between the two sets, so what the no-plugin arm adds is not measured. Two commands the harness refused before any agent turn (`bubblewrap` and `socat` missing) cost $0.79 each. A judge per claim in place of one judge for the list about tripled the budget case's cost. Each case's `prompt.md` caps one run (`timeout_seconds`, `max_turns`) and sets how many runs it gets (`runs`); `--max-cost-usd <usd>` stops a run at a ceiling and reports partial results.

## Keep the traces

Results go to `evals/results/<timestamp>/` (git-ignored); `--keep-temp` also keeps each run's scaffold. #134 kept none, so its two failing cases could be diagnosed only from their text (#142). The trace a result points at (`tracePath`) lives in the run's scaffold dir, not in `evals/results/`, and goes with it: keep the `--keep-temp` scaffolds too, or copy each `trace.jsonl` beside the results before you remove them. Keep a run's results until its failures are read.
