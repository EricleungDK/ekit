---
name: finish
description: End-of-work report, done or blocked. Use before saying work is done, before a subagent reports back, and when stopping on a blocker that needs the user.
---

One report per outcome, **evidence** per claim, "done" included. Trivial work (no acceptance criteria, no code behaviour changed): light form, the `## Finish: done` line, one line per change with its evidence, what stays uncommitted. Else the steps below.

## 1. Re-verify

Rerun the decisive commands now (tests, typecheck, build); counts and results come from this run, never memory.

- CLI/app deliverable: install it as a user would, into a throwaway location (temp venv, `npm pack` + local install, `cargo install --root <tmp>`; taste-it's drivers.md), run it there. Never global or editable. A built binary or `playwright --list` = not run.
- `Env:` line: copy what `<py> -I <kit>/scripts/preflight.py --env` prints, run now, plainly, in the verify commands' shell; never from memory or an earlier report. `<py>`: per the `[ekit] Python:` session line (`python3`, `py -3` or `python`: first that is 3.9+); none → `python3`, else `py -3`, else `python`. `<kit>`: the `scripts/` parent per the `[ekit] Scenario runner:` line, else `~/.ekit`. A row run in another shell names it (`task-verify.py run` prints it). A command you ran outside the sandbox says so in its own row.
- Verify commands, in every agent: before a `## Finish: done` report run `<py> -I <kit>/scripts/task-verify.py --repo <checkout> finish`. Exit 0 prints the lines for `Backed by:`; exit 1 names what to run or fix, or says the report is `## Finish: blocked`. None declared for the branch → declare them first (`declare -- <command>`, then `run -- <command>`).
- Mech-review envelope (PR comment or CLI) → follow [mech.md](mech.md).
- Repo with `.ekit/scenarios/` → follow [scenarios.md](scenarios.md).

Done when: every criterion has a fresh result or a reason it can't run here.

## 2. Close the loop

- Issue in scope: comment the evidence; close it (`gh issue close <N> --comment ...`) if the work completes it, else update it.
- Remove your merged or abandoned worktrees and branches.
- Uncommitted files: commit if the flow commits, else list as intentionally uncommitted.
- A fix round in this run for the agent's own mistake (green locally, red in CI; wrong commit; skipped step), not a task bug, new to mistake-to-check: hand it to the mistake-to-check skill before the report; its rule lines go in the report.

## 3. Report

Branch by what is left:

- Work you can still do (red command, agent-fixable mech entry, unused fix round) → do it first.
- Only the user's part left (👤 row, `needs-human` entry, a merge) → **Done**, "done except" verdict.
- Work can't go on: a criterion unmet, the next step not yours → **Blocked**.

Keep the `## Finish: done` / `## Finish: blocked` line verbatim: a stop hook (Claude Code's orchestrate sessions, an agent's `finish --hook`) reads it from your last message.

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
Backed by: <the lines `RUN check` and `task-verify.py finish` printed for the green, as printed>
Env: <the line `preflight.py --env` printed>
Verification debt: <items, or none>
Open: <issues, flakes, follow-ups, confirm entries for reviewer, or none>
<one line per rule added, promoted or removed in the run, as mistake-to-check wrote it>
```

Scenario row evidence: `RUN run <id>` → `PASS <id>`, `<results.json / transcript path>`, `RUN check` exit 0, plus any `artifacts` paths (screenshots) from results.json.

Backed by: a green may rest on a run you did not start, on these same files: a full scenario run (yours or local CI's scenarios step), a verify command's pass, or a pass of a command declared to cover it (`task-verify.py covers`). Copy the lines naming each green's run as printed, never from memory: `RUN check` exit 0 prints `fresh PASS: N scenarios, a full run by <who> at <time> in <checkout> (tree <hash>)`; `task-verify.py --repo <checkout> finish` exit 0 prints per verify command `passed on these files` or `covered by <command>, which passed on these files`. Name that run in the ✅ row's Evidence cell too.

Features line: copy the line `RUN check` printed, as printed; never count by hand; none printed → leave the line out. A seeding task (taste-it §7) is done with none of its seeded features working ([scenarios.md](scenarios.md) says when).

Rule lines: copy each `Rule added:`, `Rule promoted:` and `Rule removed:` line mistake-to-check gave in the run, as written. No rule changed in the run → leave them out.

Each 👤 row and unresolved `needs-human` mech entry gets a Needs-you block (Blocked's shape). 👤: Run/Expect = exact steps, expected result; Why = what the check protects. `needs-human`: `Decide:` for `Run:`; it means not done. With ⚠️/👤 rows the verdict is "done except the rows marked ⚠️/👤" (⚠️ only: "done except the rows marked ⚠️"), never plain "done".

### Blocked

Same blocker 3×, a mech id at its 3rd fix round (failure-triage, mech.md rounds; an `adapter-fix` entry counts no fix round: ci-doctor's repair has its own budget), a denied command, a missing credential or quota → stop retrying; the goal is **blocked**, not complete.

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

A denied command keeps its exact form in the Needs-you block; the user decides. Password prompts (`sudo`, interactive logins) go under "Run in your own terminal:", not `!`. Verdict "blocked" throughout, no "done except".

## Verification debt

Every check you could not run: `<cmd> → <reason> → <where to rerun: unsandboxed / CI / user machine>`. Gather it during the work (failure-triage feeds it) into this one list.
