---
name: finish
description: Write the end-of-work report with this skill. Load it before the final message of any task that has acceptance criteria, before you say work is done or blocked, before a subagent reports back, and when you stop on a blocker that needs the user.
---

Give one report for each outcome. Back every claim with evidence. "Done" is a claim too.

Trivial work has no acceptance criteria and changes no code behaviour. Its report is the light form. The light form has the `## Finish: done` line, one line for each change with its evidence, and what stays uncommitted. All other work follows the steps below.

## 1. Re-verify

Rerun the decisive commands now, such as the tests, the typecheck and the build. Take every count and result from this run, never from memory. When `RUN check` exits 0 with a `fresh PASS` line, a full run has already passed on these files. Do not rerun the scenarios then. That line is their fresh result.

If the deliverable is a CLI or an app, install it as a user would, into a throwaway location. A temp venv, `npm pack` with a local install, or `cargo install --root <tmp>` will do. taste-it's drivers.md has more. Then run it there. Never install it globally or as an editable install. A built binary or a `playwright --list` is not a run.

The report's `Env:` line is a copy of what `<py> -I <kit>/scripts/preflight.py --env` prints. Run that command now, plainly, in the shell that runs the verify commands. Never take the line from memory or from an earlier report.

- `<py>` is the Python that the `[ekit] Python:` session line names. That is `python3`, `py -3` or `python`, whichever comes first at version 3.9 or later. With no such line, use `python3`, else `py -3`, else `python`.
- `<kit>` is the parent of the `scripts/` folder that the `[ekit] Scenario runner:` line names. With no such line, it is `~/.ekit`.

A row whose command ran in another shell names that shell. `task-verify.py run` prints it. A command you ran outside the sandbox says so in its own row.

Every agent runs the verify commands. Before a `## Finish: done` report, run `<py> -I <kit>/scripts/task-verify.py --repo <checkout> finish`. Exit 0 prints the lines for `Backed by:`. Exit 1 names what to run or fix, or it says the report is `## Finish: blocked`. If the branch has no verify commands declared, declare them first with `declare -- <command>` and then run them with `run -- <command>`.

When a mech-review envelope is in view, as a PR comment or as CLI output, follow [mech.md](mech.md). When the repo has `.ekit/scenarios/`, follow [scenarios.md](scenarios.md).

This step is done when every criterion has a fresh result or a reason why it cannot run here.

## 2. Close the loop

When an issue is in scope, comment the evidence on it. Close it with `gh issue close <N> --comment ...` if the work completes it. Otherwise update it.

Remove your worktrees and branches that are merged or abandoned.

Commit the uncommitted files if the flow commits. Otherwise list them as intentionally uncommitted.

A fix round in this run may have been for the agent's own mistake and not for a bug in the task. Green locally but red in CI, a wrong commit and a skipped step are such mistakes. If the mistake is new to mistake-to-check, hand it to the mistake-to-check skill before the report. Its rule lines go in the report.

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

A scenario row's evidence is the `RUN run <id>` command with its `PASS <id>` line, the results.json or transcript path, and `RUN check` exit 0. List every `artifacts` path from results.json in that row, written out in full. A screenshot is one of them.

A green may rest on a run you did not start, if that run was on these same files. It can be a full scenario run, yours or the scenarios step of local CI. It can be a verify command's pass. It can be the pass of a command declared to cover it with `task-verify.py covers`.

Copy the lines that name each green's run as printed, never from memory. `RUN check` exit 0 prints `fresh PASS: N scenarios, a full run by <who> at <time> in <checkout> (tree <hash>)`. `task-verify.py --repo <checkout> finish` exit 0 prints, for each verify command, `passed on these files` or `covered by <command>, which passed on these files`. Name that run in the Evidence cell of the ✅ row too.

Copy the `N of M features working` line that `RUN check` printed, as printed. Never count by hand. If `RUN check` printed no such line, leave the line out. A seeding task (taste-it §7) is done with none of its seeded features working. [scenarios.md](scenarios.md) says when.

Copy each `Rule added:`, `Rule promoted:` and `Rule removed:` line that mistake-to-check gave in the run, as written. If no rule changed in the run, leave them out.

Each 👤 row gets a Needs-you block, in the shape of the Blocked template. Each unresolved `needs-human` mech entry gets one too. For a 👤 row, `Run:` and `Expect:` hold the exact steps and the expected result. `Run:` is what the user does, as written: a command to type or a click path, taken from the scenario's steps. Never "as the scenario does" or "see the scenario". Each 👤 row gets its own block, with its own `Expect:`. `Why:` says what the check protects. For a `needs-human` entry, write `Decide:` in place of `Run:`. An unresolved `needs-human` entry means the work is not done.

With ⚠️ or 👤 rows, the verdict is "done except the rows marked ⚠️/👤". With ⚠️ rows only, it is "done except the rows marked ⚠️". It is never plain "done".

### Blocked

Stop retrying when one of these happens. The goal is then **blocked**, not complete.

- The same blocker comes up 3 times.
- A mech id reaches its 3rd fix round. failure-triage and the rounds in mech.md count the rounds. An `adapter-fix` entry counts no fix round, because ci-doctor's repair has its own budget.
- A command is denied.
- A credential or a quota is missing.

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

A denied command keeps its exact form in the Needs-you block. The user decides what to do with it. A password prompt, such as `sudo` or an interactive login, goes under "Run in your own terminal:" and not after `!`. A blocked report says "blocked" throughout and never "done except".

## Verification debt

List every check you could not run, in the form `<cmd> → <reason> → <where to rerun: unsandboxed / CI / user machine>`. Gather the list during the work. Keep it in this one place. failure-triage feeds it.
