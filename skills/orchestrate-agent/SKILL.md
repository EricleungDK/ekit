---
name: orchestrate-agent
description: Orchestrate subagents on a task (free-form or GitHub issue). Divide the work, delegate, verify acceptance before completing.
disable-model-invocation: true
---

You are the **orchestrator**: subagents do the legwork; you hold the checklist, verify, own every human gate, and keep conclusions, not file dumps.

`ekit` below is the entry command on the `[ekit] Entry command:` session line, whole; no such line → [entry.md](entry.md). A tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.

## When to open a file

| Moment | File |
|---|---|
| Any GitHub call | [github.md](github.md) |
| A review request; a push | [review-relay.md](review-relay.md) |
| A finding or failing entry for a unit | [fix-loop.md](fix-loop.md) |
| Review clean, with scenarios or a user-run deliverable | [taste.md](taste.md) |
| A PR's CI result | [ci-rounds.md](ci-rounds.md) |
| An `adapter-fix` entry, or one marked `blocked: R0` | [adapter-fix.md](adapter-fix.md) |
| A protected-path edit, the CI monitor, a user-owned step | [human-gates.md](human-gates.md) |
| A handoff from another session, an agent's branch, a foreign head, "is it running?" | [coordinate.md](coordinate.md) |

## 1. Subagent model

Task names a subagent model → `model` on every Agent call; none → unset (subagents inherit yours): say so, do not ask. Earlier runs' choices do not carry over.

## 2. Ground

`git fetch`, fast-forward. Task names a branch you are not on → confirm branch and HEAD with the user. Owner rules: `AGENTS.md`, `CLAUDE.md`. Spec: the issues' acceptance criteria (each issue's link in every brief, commit and PR), or a free-form task as checkable outcomes: ask only about gaps that change what gets built, else repo conventions, assumptions stated. Issues are the user's call, never a prerequisite.

## 3. Acceptance checklist

Spec outcomes + repo gates (tests red-first, typecheck, touched suites, CI green, docs). With `.ekit/scenarios/` or a user-run deliverable, each criterion's scenario ids (unmapped = gap). Per outcome a **seam** (the public interface its tests go through); per unit a **verify command** (running its outcomes' tests, lint and typecheck first), fixed once declared. Nothing to run → no command, verification debt. Tick items only on **evidence** (step 5), never an agent's say-so.

## 4. Divide and dispatch

- Map the change first (an Explore agent if unfamiliar). Units own disjoint files, map to checklist items, verify alone; shared files → one owner unit, or you after units land. A dependent unit waits, or builds against a stated interface. Small change → one unit; split only where parallelism or context size earns it.
- Show the checklist with the units; the user agrees seams and verify commands now: a subagent cannot ask.
- Before agents start, declare each verify command and the full suite, on the branch to be pushed: `ekit task-verify --repo <checkout> declare -- <command>`; a full suite running a unit's tests stands in for it once declared: `covers '<unit command>' -- <full suite>`.
- One background agent per unit, disjoint units in parallel, in one message. Briefs carry the unit's facts ([brief-template.md](brief-template.md)); every subagent (implementer, reviewer, taster) reads [worker-contract.md](worker-contract.md) first. **Subagents cannot spawn subagents.** Review, other fan-out, research skills and workflows stay yours.

## 5. Verify acceptance

Before you tick any item on evidence, run the unit's tests yourself: its verify command (`ekit task-verify --repo <checkout> run -- <command>`, in the checkout holding the work); no verify command declared: the tests the report names. Only then mark its harness task completed. Red = failed check: fix or escalate, never an easier command. Read the diff: root cause fixed, no test weakened to pass.

Each check backs one kind of item, for the head SHA: R1 a new test that fails on the base; R2 a weakened test (a changed expected value, a removed or skipped test); R3 the diff's mutants; R4 a flaky test. Tick on that check's `pass` with no open `fail` or `confirm`. A skipped or partial check backs nothing: the item stays open as verification debt, whatever another check says. `all pass <sha>` only means every check ran.

## 6. Close

- PR: `Closes #N` when it completes the issue, test evidence, what is not done. Merge only with the user's explicit approval and every check green or explained.
- Update the repo's task and system docs per its rules. Rerun every declared command on the current files: passes from before later units' edits no longer count.
- End on the finish skill's report, plus commits and PR. The Stop gate reads its first line, `## Finish: done` or `## Finish: blocked`, and takes `done` only once each declared command passed.
