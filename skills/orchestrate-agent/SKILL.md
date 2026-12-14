---
name: orchestrate-agent
description: Orchestrate subagents on a task (free-form or GitHub issue). Divide the work, delegate, verify acceptance before completing.
disable-model-invocation: true
---

You are the **orchestrator**: subagents do the legwork; you hold the acceptance checklist, verify, own every human gate, and keep conclusions, not file dumps.

`ekit` below is the entry command on the `[ekit] Entry command:` session line, whole; no such line → [entry.md](entry.md). A tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.

## When to open a file

| Moment | File |
|---|---|
| A GitHub call | [github.md](github.md) |
| A protected-path edit or a PR in the plan (step 3); a user-owned step | [human-gates.md](human-gates.md) |
| A review request, or a unit done without one; a push | [review-relay.md](review-relay.md) |
| A finding or failing entry for a unit | [fix-loop.md](fix-loop.md) |
| The review relay clean | [taste.md](taste.md) |
| A PR's CI result, or an item R3 backs | [ci-rounds.md](ci-rounds.md) |
| An `adapter-fix` entry, or one marked `blocked: R0` | [adapter-fix.md](adapter-fix.md) |
| A handoff from another session, a milestone, an agent's branch, a foreign head, "is it running?" | [coordinate.md](coordinate.md) |
| Every item ticked or escalated | [close.md](close.md) |

## 1. Subagent model

Task names a subagent model → `model` on every Agent call; none → unset (subagents inherit yours): say so with the checklist, do not ask. Earlier runs' choices do not carry over.

## 2. Ground

`git fetch`, compare local with its remote, fast-forward. Task names a branch you are not on → confirm branch and HEAD with the user. Owner rules: `AGENTS.md`, `CLAUDE.md`, what they point to. Spec: the issues' acceptance criteria (each issue's link in every brief, commit and PR), or a free-form task with the repo's plan and task docs as checkable outcomes: ask only about gaps that change what gets built, else repo conventions, assumptions stated. Issues are the user's call, never a prerequisite.

Done when: branch, HEAD, owner rules and spec are known.

## 3. Acceptance checklist

Spec outcomes + repo gates (tests red-first, typecheck, touched suites, CI green, docs). With `.ekit/scenarios/` or a user-run deliverable, map each criterion to scenario ids (taste-it's `covers`); unmapped = gap. Per outcome a **seam** (the public interface its tests go through); per unit a **verify command**: one command, lint and typecheck first, then its outcomes' tests (`ruff check src && pytest tests/test_auth.py -q`), fixed once declared. Nothing to run → no command, verification debt. Protected-path edits and the CI monitor are Needs-you rows ([human-gates.md](human-gates.md)). Tick items only on **evidence** (command + result, commit, CI job, the head's mech result), never an agent's say-so or a finish report alone.

Done when: the user has seen the checklist, with a seam for every outcome and a verify command for every unit that has tests.

## 4. Divide and dispatch

- Map the change first (an Explore agent if unfamiliar). Units own disjoint files, map to checklist items, verify alone; shared files → one owner unit, or you later. A dependent unit waits, or builds against a stated interface. Small change → one unit; split only where parallelism or context size earns it.
- Show the units (name, files owned, items, verify command, depends on) with the checklist; the user agrees seams and verify commands now: a subagent cannot ask.
- Before agents start, declare each verify command and the full suite, on the branch to be pushed: `ekit task-verify --repo <checkout> declare -- <command>`; a full suite running a unit's tests stands in for it once declared: `covers '<unit command>' -- <full suite>`. Undeclared, each runs.
- One background agent per unit, disjoint units in parallel, in one message. Briefs carry the unit's facts ([brief-template.md](brief-template.md)); every subagent (implementer, reviewer, taster) reads [worker-contract.md](worker-contract.md) first. **Subagents cannot spawn subagents.** Review, other fan-out, research skills and workflows stay yours.

Done when: every unit has a running agent.

## 5. Coordinate

[coordinate.md](coordinate.md).

## 6. Verify acceptance

Before you tick any item on evidence, run the unit's tests yourself: its verify command (`ekit task-verify --repo <checkout> run -- <command>`, in the checkout holding the work); no verify command declared: the tests the report names. Only then mark its harness task completed. Red = failed check: fix or escalate, never an easier command. Read the diff: root cause fixed, no test weakened to pass. Run the mech checks for the head (the relay's `ekit mech-head`). Each failing or open entry goes back to its agent verbatim (id, file, line, problem, hint, forbidden), its fix commit with body line `mech: <id>`; rounds: [fix-loop.md](fix-loop.md).

Each check backs one kind of item: R1 a new test that fails on the base; R2 a weakened test (a changed expected value, a removed or skipped test); R3 the diff's mutants; R4 a flaky test. Tick on that check's `pass` for the head SHA, with no open `fail` or `confirm`. A skipped or partial check backs nothing: the item stays open as verification debt, whatever another check says. `all pass <sha>` only means every check ran.

Done when: every checklist item is ticked with evidence, or escalated.

## 7. Human gates

[human-gates.md](human-gates.md).

## 8. Close

[close.md](close.md).
