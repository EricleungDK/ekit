---
name: failure-triage
description: Classify a red test, check, or CI job before editing code to fix it. Use when a test, build, or CI job fails, mech-review reports a failing check, or the user pastes a failure and asks for cause or plan.
---

A red is a claim about the code only once ruled in. Classify each failure (one class, with **evidence**) before any code edit. Loaded once per session: classify later failures against it, without re-invoking.

`ekit` below is the kit's entry command, copied whole from the `[ekit] Entry command:` session line; no such line → [entry.md](entry.md) says what it is.

## Mech-review JSON present

Mech-review JSON (PR comment `<!-- mech-review -->` or CLI output) → follow [mech.md](mech.md): classify from its entries, not logs. No JSON → the classes below.

## Classes

In order; the first that fits wins.

1. **sandbox/env**: EPERM, EROFS, "Operation not permitted", read-only `.git`, listen EPERM, docker.sock, DNS resolve failure, missing tool.
   → Code and config untouched; rerun the same command once outside the sandbox (Claude Code: Bash with `dangerouslyDisableSandbox: true`, which asks the user; Codex: request escalation). Passes → record "passed only unsandboxed"; fails the same way → not this class, go on down the list. Rerun denied or impossible → **verification debt** (finish skill). Missing tool → do what `ekit preflight` prints for it (its fallback, or the install line); a tool it does not name → install it, else verification debt.
2. **stale**: test expects old text or an old seam; a stale server holds the port; local main behind origin; CI SHA ≠ HEAD; task docs outdated → follow [stale.md](stale.md).
3. **flaky**: passes and fails on the same code → follow [flaky.md](flaky.md).
4. **unowned**: failure in files outside your write scope or changed by someone else (`git status` / `git diff --stat` vs what you touched) → report it with file and error; keep your diff in scope.
5. **real bug**: none of the above → reproduce it in a failing test, fix red→green (TDD; a hard one: a diagnosis loop first: reproduce, narrow, name the cause). A user would hit the symptom through the installed deliverable and no scenario covers it → before the fix, also hand it to the taste-it skill (Bug from use): symptom only (user steps, seen, expected), no cause or diff.

## An agent's mistake

A red from what an agent did, not the code (green locally, red in CI; wrong commit verified; agent-docs step skipped; list or doc not updated): once classified and fixed, after the class's own next action, hand it to the mistake-to-check skill: the mistake in one line, the failing run, the commit. Its result line (a rule, an environment fix, or `No check:`) goes into the finish report.

## Evidence

One line per failure, carried into the finish report:

`<test/check> → <class>: <evidence: command, exit code, decisive output line>`

One green run proves nothing for a flaky or env class; the class's own procedure decides.
