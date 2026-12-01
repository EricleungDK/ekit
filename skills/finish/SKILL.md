---
name: finish
description: End-of-work report, done or blocked. Use before saying work is done, before a subagent reports back, and when stopping on a blocker that needs the user.
---

Every outcome ends in one report, with **evidence** per claim. "Done" is a claim the report proves.

Trivial work (no acceptance criteria, no code behaviour changed) gets the light form instead: the `## Finish: done` line, then one line per change with its evidence, plus what stays uncommitted. Steps below apply to everything else.

## 1. Re-verify

At report time, rerun the decisive commands: tests, typecheck, build. Counts and results come from this run, never from memory.

- CLI or app deliverable: install it the way a user gets it, into a throwaway location (a temp venv, `npm pack` plus a local install, `cargo install --root <tmp>`; taste-it's drivers.md has each), then run the command from there. Never install into the user's global environment to verify, and never editable: that runs the source tree. A built binary or `playwright --list` counts as not run.
- The report's `Env:` line is what `<py> -I <kit>/scripts/preflight.py --env` prints, run now as a plain command in the shell the verify commands ran in (`<py>` = the Python named by the `[ekit] Python:` session line (`python3`, `py -3` or `python`: the first that is 3.9+); no such line → `python3`, else `py -3`, else `python`). It names that shell once; a row whose command ran in another shell names its own (`task-verify.py run` prints the shell it used) (`<kit>` = the `scripts/` parent named by the `[ekit] Scenario runner:` session line, else `~/.ekit`). Copy it; never write it from memory or from an earlier report. A command you ran outside the sandbox says so in its own row.
- Mech-review envelope present (PR comment or CLI) → follow [mech.md](mech.md).
- Repo with `.ekit/scenarios/` → follow [scenarios.md](scenarios.md).

Done when: every criterion has a fresh result or a reason it can't run here.

## 2. Close the loop

- GitHub issue in scope: comment with the evidence; close it if the work completes it (`gh issue close <N> --comment ...`), else update it.
- Remove worktrees and branches you created that are merged or abandoned.
- Uncommitted files: commit them if the flow commits, else list them as intentionally uncommitted.
- A fix round in this run that answered the agent's own mistake (green locally but red in CI, a wrong commit, a skipped step), not a bug in the task, and that mistake-to-check has not seen yet: hand it to the mistake-to-check skill before the report. Its rule lines go in the report.

## 3. Report

Pick the branch by what is left:

- Work you can still do (a red command, an agent-fixable mech entry, a fix round not yet used) → neither yet: do it first.
- Everything you can do is done, and what is left is the user's (a 👤 row, a `needs-human` entry, a merge) → **Done**, with the "done except" verdict.
- The work itself cannot go on: a criterion is not met and the next step is not yours to take → **Blocked**.

Keep the `## Finish: done` / `## Finish: blocked` line as written: in an orchestrate session the Stop gate reads it from your last message.

### Done

```
## Finish: done
| Criterion | Status | Evidence |
|---|---|---|
| <criterion> | ✅ verified | `<cmd>` → exit 0, <key output> |
| <criterion> | ⚠️ not verified | <why>; run: `<exact cmd>` |
| <criterion> | 👤 human-only | <what the user checks>; Needs-you block below |
Mech <head sha>: R1 <status> · R2 <status> · R3 <status> · R4 <status>
TDD: <test> red (`<failure line>`) → green (`<cmd>` exit 0)
<the `N of M features working` line `RUN check` printed, as printed>
Backed by: <the lines `RUN check` and `task-verify.py check` printed for the green, as printed>
Env: <the line `preflight.py --env` printed>
Verification debt: <items, or none>
Open: <issues, flakes, follow-ups, confirm entries for reviewer, or none>
<one line per rule added, promoted or removed in the run, as mistake-to-check wrote it>
```

Scenario row evidence: `RUN run <id>` → `PASS <id>`, `<results.json / transcript path>`, `RUN check` exit 0. A scenario with `artifacts` in results.json (screenshots): add their paths to the row.

Backed by: a green check may rest on a run you did not start in this round: a pass is recorded per tree, so a full scenario run (yours, or local CI's scenarios step) or a verify command's pass on these same files counts, and so does a pass of a command declared to cover another (`task-verify.py covers`). Copy the lines that name the run behind each green, as printed, never from memory: `RUN check` exit 0 prints `fresh PASS: N scenarios, a full run by <who> at <time> in <checkout> (tree <hash>)`; `task-verify.py --repo <checkout> check <session>` exit 0 prints one line per verify command, `passed on these files` or `covered by <command>, which passed on these files`. A ✅ row whose evidence is a scenario or verify command names that run in its Evidence cell too.

Features line: copy the `N of M features working` line `RUN check` printed, as printed ([scenarios.md](scenarios.md)); never count by hand. `RUN check` printed none → leave the line out. A seeding task (taste-it §7) is done with none of its seeded features working: scenarios.md says when.

Rule lines: copy each `Rule added:`, `Rule promoted:` and `Rule removed:` line the mistake-to-check skill gave in the run, one per rule, as written: the owner overrules a rule from that line. No rule changed in the run → leave them out.

Each 👤 row gets a Needs-you block (same shape as in Blocked; Run/Expect become the exact steps and expected result, Why = what the check protects). Verdict stays "done except the rows marked ⚠️/👤".

Each unresolved `needs-human` mech entry gets one too, with `Decide:` in place of `Run:`. Such an entry means not done.

Any ⚠️ row means the report says "done except the rows marked ⚠️", never plain "done".

### Blocked

The same blocker 3×, a mech id at its 3rd fix round (failure-triage, mech.md rounds; an `adapter-fix` entry counts no fix round: ci-doctor's repair has its own budget), a denied command, a missing credential or quota: stop retrying, and mark the goal **blocked**, not complete.

```
## Finish: blocked
Blocker: <what failed, 3× evidence, or mech id + its fix rounds>
Needs you:
  Run: ! <exact command>
  Expect: <output that means it worked>
  Then: <reply "done" / paste the output here>
  Why: <what it unblocks>
Done so far: <criteria table, as above>
<the `N of M features working` line `RUN check` printed, as printed>
Verification debt: <blocked cmd → reason → where to rerun>
<one line per rule added, promoted or removed in the run, as mistake-to-check wrote it>
```

A denied command keeps its exact form in the Needs-you block; the user decides. A command that prompts for a password (`sudo`, interactive logins) goes under "Run in your own terminal:" instead of `!`. The blocked report's verdict is "blocked" throughout; the done branch's "done except" wording stays out of it.

## Verification debt

Every check you could not run: `<cmd> → <reason> → <where to rerun: unsandboxed / CI / user machine>`. Gather it during the work (failure-triage feeds it); it all lands here.
