# Getting started

ekit makes coding agents prove their work before they say "done". It has two halves:

- **In the session**: skills and hooks. A red test is classified before code is edited, the result is tried the way a
  user would, and work ends with a finish report where each claim has its command and output.
- **On the pull request**: mech-review, a GitHub workflow that checks the diff mechanically (no model involved): no test
  deleted, skipped or weakened; new tests fail without the fix; the tests notice when the changed code is broken.

This page is the shortest path to both. The details are in the [README](../README.md), the [reference](reference.md),
[mech-review CI](mech-review-ci.md), [testing standard](testing-standard.md) and
[adding a language](adding-a-language.md).

## 1. Install

You need Python 3.9 or newer and Git, on macOS, Windows or Linux. In Claude Code:

```bash
claude plugin marketplace add EricleungDK/ekit
claude plugin install ekit@ekit --scope user
```

Codex, GitHub Copilot, Claude Code on the web and other agents each have their own route:
[README § Install](../README.md#install). Pick one route per agent; installing two gives you every skill twice.
Per-OS setup: [README § Setup per OS](../README.md#setup-per-os); the optional tools preflight names:
[reference § Setup per OS](reference.md#setup-per-os).

## 2. Work in a session

Start a session in your repo. At session start, preflight warns about missing tools and six working rules enter the
agent's context. From then on:

- A red test, build or CI job is classified (sandbox/env, stale, flaky, unowned, real bug) before code is edited:
  the `failure-triage` skill.
- `/ekit:orchestrate-agent <task>` (for example `/ekit:orchestrate-agent fix #12`) writes an acceptance checklist,
  delegates to subagents, reviews their work, and ends with the finish report. The agent also loads it by itself for
  an issue or a task with several acceptance criteria (the main agent only, never a subagent). In these sessions the Stop gate holds
  `## Finish: done` until every verify command of the branch passed on the current files (`task-verify.py finish`). The
  main checkout can also rest on a pass in a subagent's worktree:
  [which runs count](reference.md#verify-workflow-every-agent).
- The finish report lists each criterion with fresh evidence. A row without evidence cannot be marked ✅, and one ⚠️
  row turns "done" into "done except". Checks that could not run here are listed as verification debt.

Every skill and hook, and what each does: [README § Skills](../README.md#skills) and
[README § Hooks (Claude Code)](../README.md#hooks-claude-code). Words such as R1, entry and waiver:
[README § Words used here](../README.md#words-used-here).

## 3. Put the checks on your PRs

Run `/ekit:ci-doctor`. It detects your stack, writes the caller workflow and opens a PR; a person merges it.
Rust, Python and TypeScript/JavaScript are built in. Any other language gets an adapter file that ci-doctor generates
and proves first: [adding a language](adding-a-language.md).

To adopt by hand instead, copy the caller workflow from [mech-review CI § Caller](mech-review-ci.md#caller) and set its
inputs ([§ Inputs](mech-review-ci.md#inputs)). In branch protection, require the check `mech-review / mech-review report`
(the first part is the job id in your caller).

## 4. Read a PR's result

Each PR gets one comment and one check to require, `mech-review / mech-review report`. The comment has a summary line, a table of entries (id,
severity, file:line, problem, forbidden) and the full JSON, which your agent reads when it next works on the PR.

| Check | What it asks |
|---|---|
| R0 adapter proof | The stack's adapter catches a fixed list of cheats and finds every test the runner lists. |
| R1 red-first | A new or changed test fails on the base branch's code (agent branches only). |
| R2 test-diff guard | No test deleted, skipped or weakened; no unreasoned lint suppression; no edit to protected paths. |
| R3 mutation | Each small break of a changed line is caught by a test (`n/a` without a mutation tool). |
| R4 determinism | Each new or changed test passes 5 times in a row. |
| D drift | With a stack plan: every manifest is covered by a stack. |

An entry is `fail` (blocks), `confirm` (a reviewer decides) or `waived`. A job with no usable result adds a `CI` entry.
`n/a` means not run (never a pass). R1 on a non-agent branch, or R3 when no production file changed, reads `skipped`.

**Waivers.** Some `fail` entries are a person's call. A person whose association with the repo is `OWNER`, `MEMBER` or `COLLABORATOR` (never a bot)
posts the line the comment offers,
with the placeholder replaced by a reason:

```
/mech-waive <id> <why this is OK>
```

Agents do not waive, `CI` entries cannot be waived, and an edited comment does not waive. Who counts, scope and the
optional re-run caller: [mech-review CI § Waivers](mech-review-ci.md#waivers).

To read a run from the terminal: `scripts/mech-summary.py <run-id | PR>`
([§ Reading a run](mech-review-ci.md#reading-a-run)).

## 5. Where to go next

| You want to | Read |
|---|---|
| Every workflow input, output and per-stack behaviour | [mech-review CI](mech-review-ci.md) |
| Run R3 on your own machine | [mech-review CI § R3 locally](mech-review-ci.md#r3-locally) |
| Several stacks in one repo, or a planned one | [mech-review CI § Stack plan](mech-review-ci.md#stack-plan) |
| A language that is not built in | [adding a language](adding-a-language.md) |
| The adapter file format | [mech-review CI § Adapter file](mech-review-ci.md#adapter-file) |
| Rules for files that must change together | [mech-review CI § Co-change rules](mech-review-ci.md#co-change-rules) |
| The testing rules behind the checks | [testing standard](testing-standard.md) |
| The scripts and their exit codes | [reference § Scripts](reference.md#scripts) |
| Machine setup, the verify workflow and each hook in full | [reference](reference.md) |
