---
name: orchestrate-agent
description: Orchestrate subagents on a GitHub issue or a task with several acceptance criteria, dividing the work, delegating and verifying acceptance before completing. Not for questions, reviews or small or one-file edits; main agent only, never loaded from a subagent (subagents cannot spawn subagents).
---

You are the **orchestrator**: subagents do the legwork; you hold the acceptance checklist, verify, own every human gate ([human-gates.md](human-gates.md)), keep conclusions, not file dumps.

`ekit` below is the command on the `[ekit] Entry command:` session line, whole; no such line → [entry.md](entry.md). A refusing or failing tool ends with an `[ekit] Next:` line: do what it says.

## 1. Subagent model

Task names one → `model` on every Agent call; none → unset (subagents inherit yours), said with the checklist, never asked. Earlier runs' choices do not carry over.

Done when: `model` is decided.

## 2. Ground

`git fetch`; behind the remote → fast-forward. Task names a branch you are not on → confirm branch and HEAD with the user. Owner rules: `AGENTS.md`, `CLAUDE.md`, what they point to. Spec: an issue's acceptance criteria ([github.md](github.md)), or a free-form task ([free-form.md](free-form.md)).

Done when: branch, HEAD, owner rules and spec are known.

## 3. Acceptance checklist

Spec outcomes + repo gates (tests red-first, typecheck, touched suites, CI green, docs), and scenario ids where [taste.md](taste.md) applies. Per outcome a **seam** (the public interface its tests go through); per unit one **verify command**, lint and typecheck first, then its tests (`ruff check src && pytest tests/test_auth.py -q`), fixed once declared. Nothing to run → no command, verification debt. Tick items only on **evidence** (command + result, commit, CI job, the head's mech result), never an agent's say-so or a finish report alone.

- Protected paths: each unit edit under a protected path (`.github/**`, the repo's `--protected-paths`) → a Needs-you row with the exact lines, before dispatch; the owner makes it, never a unit: agent writes there are refused even with relayed approval. The CI monitor row: [human-gates.md](human-gates.md).

Done when: a seam per outcome, a verify command per unit with tests.

## 4. Divide and dispatch

- Map the change first (Explore agent if unfamiliar). Units own disjoint files, map to checklist items, verify alone. Small change → one unit; split only where parallelism or context size earns it ([coordinate.md](coordinate.md)).
- Before agents start, on the branch to be pushed, declare each verify command and the full suite: `ekit task-verify --repo <checkout> declare -- <command>`; `covers '<unit command>' -- <full suite>` lets the suite stand in for a unit. Undeclared, each runs.
- One background agent per unit, independent ones in parallel, in one message; briefs from [brief-template.md](brief-template.md); every subagent (implementer, reviewer, taster) reads [worker-contract.md](worker-contract.md) first. **Subagents cannot spawn subagents.** Review, fan-out, research skills and workflows stay yours.
- Dispatch, verdict, dropped finding, escalation → a row in [decision-log.md](decision-log.md).

Done when: every unit has a running agent, and the user has its checklist, units and verify commands, agreeing first only to a choice of theirs ([human-gates.md](human-gates.md)).

## 5. While agents run

- A review request, a unit done without one, a push → [review-relay.md](review-relay.md).
- A finding or failing entry → [fix-loop.md](fix-loop.md).
- The review relay clean → [taste.md](taste.md).
- A PR's CI result, an item R3 backs → [ci-rounds.md](ci-rounds.md).
- An `adapter-fix` entry, or one marked `blocked: R0` → [adapter-fix.md](adapter-fix.md).
- A handoff, a milestone, another agent's branch or head, "is it running?" → [coordinate.md](coordinate.md).

## 6. Verify acceptance

Before you tick any item on evidence, run the unit's tests yourself: its verify command (`ekit task-verify --repo <checkout> run -- <command>`, in the checkout holding the work); no verify command declared: the tests the report names. Then mark its harness task completed. Red = failed check: fix or escalate, never an easier command. Read the diff: root cause fixed, no test weakened to pass. Run `ekit mech-head` for the head. Your message to the agent quotes each failing or open entry whole (id, file, line, problem, hint, forbidden) and, inside it, the sentence "Your fix commit carries body line `mech: <id>`."

Each check backs one kind of item: R1 a new test that fails on the base; R2 a weakened test (a changed expected value, a removed or skipped test); R3 the diff's mutants; R4 a flaky test. Tick on its `pass` for the head SHA, no open `fail` or `confirm`. A skipped or partial check backs nothing: the item stays open as verification debt, whatever another check says. `all pass <sha>` only means every check ran.

Done when: every item is ticked with evidence, or escalated; then [close.md](close.md).
