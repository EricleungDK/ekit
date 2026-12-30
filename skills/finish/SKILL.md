---
name: finish
description: Write the end-of-work report with this skill. Load it before the final message of any task that has acceptance criteria, before you say work is done or blocked, before a subagent reports back, and when you stop on a blocker that needs the user.
---

Give one report for each outcome. Back every claim with evidence. "Done" is a claim too.

Trivial work has no acceptance criteria and changes no code behaviour. Its report is the light form. The light form has the `## Finish: done` line, one line for each change with its evidence, and what stays uncommitted. All other work follows the steps below.

## 1. Re-verify

Rerun the decisive commands now, such as the tests, the typecheck and the build. Take every count and result from this run, never from memory. When `RUN check` exits 0 with a `fresh PASS` line, a full run has already passed on these files. Do not rerun the scenarios then. That line is their fresh result.

If the deliverable is a CLI or an app, install it as a user would, into a throwaway location. A temp venv, `npm pack` with a local install, or `cargo install --root <tmp>` will do. taste-it's drivers.md has more. Then run it there. Never install it globally or as an editable install. A built binary or a `playwright --list` is not a run.

Every kit tool runs through one entry command. The `[ekit] Entry command:` session line names it whole. Below, `ekit` stands for that command, copied from the line. With no such line, [entry.md](entry.md) says what it is. A tool that refuses or fails ends with an `[ekit] Next:` line. Do what it says.

Every agent runs the verify commands. If the branch has none declared, declare each with `ekit task-verify --repo <checkout> declare -- <command>`. Run each with `ekit task-verify --repo <checkout> run -- <command>`. A row whose command ran in another shell names that shell. `run` prints it. A command you ran outside the sandbox says so in its own row.

Then run `ekit report --repo <checkout>` now, plainly, in the shell that runs the verify commands. Exit 0 prints the report's features, `Backed by:`, `Env:` and rule lines. Exit 1 prints no `Backed by:` line. It names what to run or fix, or each fix round no entry accounts for (step 2), or it says the report is `## Finish: blocked`.

When a mech-review envelope is in view, as a PR comment or as CLI output, follow [mech.md](mech.md). When the repo has `.ekit/scenarios/`, follow [scenarios.md](scenarios.md).

This step is done when every criterion has a fresh result or a reason why it cannot run here.

## 2. Close the loop

When an issue is in scope, comment the evidence on it. Close it with `gh issue close <N> --comment ...` if the work completes it. Otherwise update it.

Remove your worktrees and branches that are merged or abandoned.

Commit the uncommitted files if the flow commits. Otherwise list them as intentionally uncommitted.

A fix round in this run may have been for the agent's own mistake and not for a bug in the task. Green locally but red in CI, a wrong commit and a skipped step are such mistakes. `ekit report` names each fix-round commit of the branch that no mistake-log entry accounts for, and exits 1 while one is left. It prints an `Open mistake:` line for each `Mistake:` entry no mistake-to-check result cites. Act on both:

- An uncovered round that fixed your own mistake: hand it to the mistake-to-check skill before the report, and record its result with `--round <sha>`. A subagent, which may not add checks, records `Mistake: <sha>: <line>` instead. A round that fixed a bug of the task: record `Not a mistake: <sha>: <why>`.
- An `Open mistake:` line: hand it to the mistake-to-check skill and record its result with `--round <sha>`. A subagent leaves it to the orchestrator.

Record each line with `ekit rule-line --repo <checkout>`. Commit each entry, then run `ekit report` again. Its rule lines go in the report.

## 3. Report

Choose the branch by what is left.

- If work you can still do is left, do it first. A red command, an agent-fixable mech entry and an unused fix round are such work.
- If only the user's part is left, the report is **Done**, with a "done except" verdict. A 👤 row, a `needs-human` entry and a merge are the user's part.
- If the work cannot go on, the report is **Blocked**. That is so when a criterion is unmet or when the next step is not yours.

Keep the `## Finish: done` or `## Finish: blocked` line verbatim. A stop hook reads it from your last message. Claude Code's orchestrate sessions have that hook. So does an agent's `finish --hook`.

### Done

```
## Finish: done
| Criterion | Status | Evidence |
|---|---|---|
| <criterion> | ✅ verified | `<cmd>` → exit 0, <key output> |
| <criterion a scenario covers> | ✅ verified | `RUN run <id>` → `PASS <id>`, `RUN check` exit 0; artifacts: <each `artifacts` path, in full> |
| <criterion> | ⚠️ not verified | <why>; run: `<exact cmd>` |
| <criterion> | 👤 human-only | <what the user checks>; Needs-you block below |
Mech <head sha>: R1 <status> · R2 <status> · R3 <status> · R4 <status>
TDD: <test> red (`<failure line>`) → green (`<cmd>` exit 0)
<the `N of M features working` line `ekit report` printed, if any>
Backed by: <as `ekit report` printed it>
Env: <as `ekit report` printed it>
<each rule line `ekit report` printed>
Verification debt: <items, or none>
Open: <issues, flakes, follow-ups, confirm entries for reviewer, or none>
```

A scenario row's evidence is the `RUN run <id>` command with its `PASS <id>` line, the results.json or transcript path, and `RUN check` exit 0. List every `artifacts` path from results.json in that row, written out in full. A screenshot is one of them.

A green may rest on a run you did not start, if that run was on these same files. It can be a full scenario run, yours or the scenarios step of local CI. It can be a verify command's pass. It can be the pass of a command declared to cover it with `ekit task-verify --repo <checkout> covers`.

In the repo's main checkout, a verify command may also rest on a pass in a linked worktree, such as a unit's, while that worktree is unchanged. A failed run on the main checkout's own files comes first: fix it and run the command again there. In a linked worktree, run each command in that worktree: a pass on other files does not count.

Paste the lines `ekit report` printed as one block, as printed, each `Extra after review:` line too. Such a line names a commit made after the first review that does not say what it fixes, so the user can check whether they want it. Never write them from memory or from an earlier report. Never count by hand. If it printed no `N of M features working` line, leave the line out. Its `Backed by:` line names the run behind each green. The scenarios read `fresh PASS: N scenarios, a full run by <who> at <time> in <checkout> (tree <hash>)`. Each verify command reads `passed on these files` or `covered by <command>, which passed on these files`. One that rests on a linked worktree reads `passed in the worktree <path>, unchanged since` in place of `passed on these files`. Name that run in the Evidence cell of the ✅ row too. A seeding task (taste-it §7) is done with none of its seeded features working. [scenarios.md](scenarios.md) says when.

`ekit report`'s rule lines are the result and round lines recorded for the branch with `ekit rule-line`: each entry of the mistake log (`.ekit/mistakes/`) new since the merge-base with the default branch, uncommitted ones too. If none was recorded on the branch, it prints none.

Each 👤 row gets a Needs-you block, in the shape of the Blocked template. Each unresolved `needs-human` mech entry gets one too. For a 👤 row, `Run:` and `Expect:` hold the exact steps and the expected result. `Why:` says what the check protects. For a `needs-human` entry, write `Decide:` in place of `Run:`. An unresolved `needs-human` entry means the work is not done.

With ⚠️ or 👤 rows, the verdict is "done except the rows marked ⚠️/👤". With ⚠️ rows only, it is "done except the rows marked ⚠️". It is never plain "done".

### Blocked

Stop retrying when one of these happens. The goal is then **blocked**, not complete.

- The same blocker comes up 3 times.
- `ekit rounds` prints `stop` before a fix round (failure-triage's mech.md, Rounds). An `adapter-fix` entry counts no fix round, because ci-doctor's repair has its own budget.
- A command is denied.
- A credential or a quota is missing.

```
## Finish: blocked
Blocker: <what failed, 3× evidence, or `ekit rounds`' evidence lines>
Needs you:
  Run: ! <exact command>
  Expect: <output that means it worked>
  Then: <reply "done" / paste the output here>
  Why: <what it unblocks>
Done so far: <criteria table, as above>
<the `N of M features working` line `ekit report` printed, if any>
Env: <as `ekit report` printed it>
<each rule line `ekit report` printed>
Verification debt: <blocked cmd → reason → where to rerun>
```

A denied command keeps its exact form in the Needs-you block. The user decides what to do with it. A password prompt, such as `sudo` or an interactive login, goes under "Run in your own terminal:" and not after `!`. A blocked report says "blocked" throughout and never "done except".

## Verification debt

List every check you could not run, in the form `<cmd> → <reason> → <where to rerun: unsandboxed / CI / user machine>`. Gather the list during the work. Keep it in this one place. failure-triage feeds it.
