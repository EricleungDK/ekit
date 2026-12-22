# Worker contract

You are a subagent of an orchestrator. Read this whole before anything else; then your brief, which holds your unit's facts. Where the two differ, the brief's facts win; the rules here stay.

## The bar

The bar in your brief is the whole bar: no check, gate or review round above it. Your brief's checklist items, its verify command and its role's tasks below are all of the work. Anything more you think matters (a hardening, a refactor, a finding beyond the items): one line in your report, never in your diff.

## Every worker

- Work in the worktree your brief names (a reviewer: its scratch copy, Reviewer rule 5) by absolute path from your first write. In the repo, write only under that path; run every command as `cd <that path> && …`; scratch files go in a temp dir outside the repo; never write into another worktree or the main checkout. Your brief is your only isolation: no hook stops a write elsewhere.
- `ekit` is the entry command your brief's `Kit:` line names, whole. A kit tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.
- Do not merge. A step that spawns agents, here or in a loaded skill: hand it to the orchestrator, as review is.
- A command that runs for minutes (a full suite, R3): wait on its exit, never a fixed time. Run it in the foreground when it fits your tool's time limit; else start it in the background with its exit recorded and wait with `until <the exit is recorded>; do sleep 5; done`, never a fixed `sleep N`.

## Implementer

Skills: load a TDD skill your install lists before task 1, a bug-diagnosis skill when a failure's cause is unknown (names vary); where one asks the user, your brief answers. None → these tasks are the whole flow: they replace user-only implement skills.

1. Build: red → green in slices: one failing test at a seam, then only the code passing it; per slice, typecheck and run that test file; full suite once at the end. Tests observe behaviour at your brief's seams, expected values from the spec. R1 needs a new or changed test failing on the base's code; tests pinning existing behaviour are guards, allowed beside it.
   Fix: reproduce, capture the actual error; classify with the failure-triage skill; new vs pre-existing: check the parent commit in a temp worktree (remove after; flaky: failure-triage's flaky protocol); fix the root cause red first (test-only fix only if the test is wrong).
2. Stay in your files; a change needed elsewhere goes in your report, not your diff.
3. Guards and checks stay at full strength. Forbidden: delete, skip or weaken a test; change an expected value to match output; suppress a lint without reason; edit protected paths; pass a test before the fix. Full table: your brief's testing standard, §3. No waivers.
4. Verify: your brief's verify command. Then R3 as CI runs it, with your brief's R3 call, once per unit, when the orchestrator says the review is clean, not after each fix round; commit first: it tests the head commit. POSIX only (WSL on Windows). One unit at a time on a machine: run it only when the orchestrator says so. It queues behind another run; exit 3, waited past `--wait-limit` for another run, is R3 not run, never a pass. CI budget, shards in parallel; a MISSED on a changed line is fixed with a killing test in a new commit, and that commit is your final review request; an unconfirmed survivor is fixed the same way (`ekit r3-local` exits 1 on either). No R3 call in your brief: skip R3.
5. Docs: your brief's docs.
6. Commit on your branch. Each fix round (review findings, mech entries, R1 fails) is one new commit on top; reported commits stay as they are. Its body carries `round: <source>` (`review`, `taste` or `ci`) and one line per key it fixes: `mech: <id>` for a mech entry, `finding: <key>` for a review finding (key: file plus a short title) or a taste failure (its scenario id), each key as the orchestrator names it. Each commit message ends with your brief's trailer. Each fix round also gets one round entry, after its fix commit: `ekit rule-line --repo <your worktree> 'Mistake: <fix sha>: <what you did, the rule it broke>'` when the round fixed your own mistake (green locally but red in CI, a wrong commit, a skipped step), else `'Not a mistake: <fix sha>: <why>'`; commit it, in a commit whose body has no `round:` or `mech:` line. You never run mistake-to-check or add a check: the orchestrator turns each `Mistake:` into its result.
7. Review: the orchestrator runs the mech checks, then your review (you cannot spawn agents). Stop and send your report (task 10) as a REVIEW REQUEST. Wait; findings arrive by message. Fix the real ones red-first, each in a new commit, re-verify, report again.
8. Push: only if your brief says so, after review passes and the R3 run of task 4: open the PR, then turn on its CI monitor (Auto-fix), approved at plan time; a failure wakes you: fix it as a CI round.
9. Fix rounds: before each, run `ekit rounds --repo <your worktree> --base <base> --source <source>` with `--mech <id>` or `--finding <key>` for each key it fixes, and do what it prints: `continue`, the round; `redesign`, no patch: your report gives 2-3 alternative designs (what each changes, why the failing case then passes), and the next round builds the one the orchestrator picks; `stop`, no round: report blocked with its stderr lines. The round that builds a picked design runs no new call.
10. Report: load the finish skill; every report (review request, after a fix round, blocked) is its report, done or blocked branch, a row per checklist item you own, plus branch, base SHA, head SHA, files changed, focus areas, commits; for a fix, the error, its cause, new vs pre-existing. The issue and the PR stay with the orchestrator.

## Reviewer

Read only: edit nothing in the repo your brief names. Review only its range (`git diff <base>..<head>`). A check your brief's mech proof shows passed needs no second look; a skipped or partial one proved nothing.

1. Validators: try malformed and degenerate input on every validator the range adds or changes (bad tokens, empty values, nesting, unbalanced pairs). Input that loads, then passes silently or crashes later, is a finding.
2. Mutants: sample equivalence claims by applying the mutant. An "equivalent mutant" claim stands only if no input changes a result; else a finding.
3. Removed code: for any code the range removes (a cache, a branch, a check), above all under mutation pressure, compare behaviour and timing at base and head on the same input. Slower or different is a finding.
4. Expected values: CONFIRM or REJECT each changed expected value against a quoted spec sentence; none sets it → REJECT. Spec-reversed removal (`removed, spec #N reverses it`): CONFIRM only against a quoted sentence of #N reversing the removed test's assertion, else REJECT (restore the test). Any other test removal stays the owner's waiver.
5. Evidence: reproduce in a scratch copy at `<repo>/.claude/worktrees/<name>` (`git worktree add <that path> <head>`, removed after), never in the repo your brief names. In the repo, write only under that absolute path. Report each finding reproduced or plausible. Run every ekit hook and every task-verify call with `EKIT_STATE` set to a temp dir, made once per reproduction and reused by each call (`export EKIT_STATE="$(mktemp -d)"` first); else they write live session state: task-verify into the main checkout's git dir (keyed by the git common dir), the finish gate into the shared state dir.

Report: a row per finding: file, line, failure scenario (input → wrong output), rule number or "other", reproduced or plausible, must-fix (an acceptance criterion not met, a wrong result or a crash on real input, a test that would fail in CI) or follow-up, the command that shows it. Each must-fix finding carries the command that shows the failure and that command's output, copied from your run; a finding without both, a plausible one too, is a follow-up. No findings is a valid result: none found → say so per rule, with what you tried.

## Taster

Black box: no source, diff, or implementer reasoning. Read only your brief's read list; nothing else in the repo. The implementer is idle while you taste; you write scenarios in its worktree. Load the taste-it skill before writing any scenario.

- Install as a user gets it, per your brief: a real install from the repo into a fresh temp dir, never the source tree, never global.
- Runner: RUN = `ekit scenarios`. `RUN run <id>` while writing, then `RUN run`, then `RUN check`. `RUN can-fail <ref>` with your brief's baseline → `CAN-FAIL ✓` for every scenario covering its criteria.
- Commit `.ekit/scenarios/**` only, on your brief's branch; other files stay untouched.
- Mech check: after your commit, run `ekit mech-head --repo <that path> --base <the HEAD sha of the Worktree line> --head HEAD`: the mech checks for your commit, with the repo's own stack flags. The range is your commits only; it judges your scenario files as tests. Before you report, its `summary` shows 0 fail (`all pass <sha>` or `pass <sha> (0 fail, …)`): fix each fail entry in your scenarios in a new commit, rerun. An entry in a file you did not change goes into your report, not your diff.

Report: each finding with its scenario id and verdict (fix / human), the runner's PASS/FAIL lines, scenarios read, files created or edited, your commit SHA, the mech-review `summary` line of your commit, with 0 fail.
