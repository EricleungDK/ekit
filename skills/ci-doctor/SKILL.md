---
name: ci-doctor
description: Set up or repair a repo's mech-review CI and its stack plan. Use when adopting mech-review, when its check reports `no result`, `n/a`, or a CI entry, for an `adapter-fix` entry, and in any work that changes the stacks of a repo with `.ekit/stack-plan.toml` (a migration such as JS to TS, a new project).
---

Ends in a PR a person merges (`.github/**` is a human decision): your last action is opening it. Work that changes the stacks of a repo with `.ekit/stack-plan.toml` (a migration, a new project) follows the Stack plan section alone.

`ekit` below is the kit's entry command, copied whole from the `[ekit] Entry command:` session line; no such line → [entry.md](entry.md) says what it is. A tool that refuses or fails ends with an `[ekit] Next:` line: do what it says. Doctor is `ekit mech-review doctor --repo <repo>`. The kit's files named in this skill are in the folder that holds the entry command's `scripts/`.

## 1. Diagnose

An `adapter-fix` entry (a PR's mech-review, an orchestrator's hand-off): follow [repair.md](repair.md).

A check whose `Did not run:` line says the PR adds the mech-review caller (a setup PR), or that the plan's stacks are all planned, not yet checked, is expected (the `dormant` stack, green unless a rule that needs no stack gives an entry: the kit's `docs/mech-review-ci.md`, Stack resolution): no setup needed. A `no result` there is a real failure: diagnose it.

Else run doctor on the default branch, no hints; by `mode`:

- `ask` (several projects): ask the user which, naming each as the entry does and what the pick means: a built-in stack is adopted as it is; one with `no adapter` gets an adapter written and proved for this repo first (setup.md). Rerun with the entry's hint (`--project-dir`, `--stack` or both).
- `repair` (the repo's adapter file or stack plan does not read, its adapter file finds no project, or a stack is its adapter file's, which doctor does not trial): follow [repair.md](repair.md).
- `setup` (a project no adapter covers): follow [setup.md](setup.md), which takes step 3's callers and step 5's PR from here.
- `adopt`: the steps below.
- null: read the entry.
  - `no project found: no ...` (no manifest): the user named the stack to come → setup mode for a planned stack ([setup.md](setup.md)); else ask what the repo will hold.
  - `no project found for <stack or folder>`: ask again, naming the projects the hint lists.

Keep `inputs`, `trial` and each entry's `hint` (the exact fix).

## 2. Read what doctor can't

Read `.github/workflows/*`: test dependencies missing from `inputs` (env values, services, setup steps) go into `setup-command`.

## 3. Write the caller

On a new branch, write or repair `.github/workflows/mech-review.yml`: keep existing inputs, add or correct only what entries name; `.ekit/scenarios/` exists → `test-paths` adds `.ekit/scenarios/**`.

```yaml
name: mech-review
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  mech-review:
    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0
    with:
      # every key in doctor's `inputs`, `stack` too: `auto` is the default, a set stack survives a second project
      # test-paths: one glob per line; a repo with .ekit/scenarios/ gets `.ekit/scenarios/**` beside `tests/**`
      protected-paths: |
        .github/**
```
Also `.github/workflows/mech-waive.yml`, as is:

```yaml
name: mech-waive
on:
  issue_comment:
    types: [created, edited, deleted]
permissions:
  actions: write
  pull-requests: read
  contents: read
jobs:
  mech-waive:
    uses: EricleungDK/ekit/.github/workflows/mech-waive.yml@v0
```
Ask the user for `protected-paths` beyond `.github/**` and agent branch prefixes beyond the default `agent-branch-prefix` list (`agent/`, `claude/`, `codex/`, `copilot/`, `cursor/`).

## 4. Iterate

Commit, run doctor again (it reads HEAD). Done when it ends with no `[ekit] Next:` line: with no entry, or when its one entry is the `adapter-file` `confirm` of the repo's own adapter file (`ok <sha> (1 to confirm)`), which setup.md's or repair.md's proof covers. An entry surviving its fix twice → stop with a Needs-you block (finish). `env` entries may be local-only: report them as verification debt unless the workflow also lacks the input (`mutation_tool: absent` gets none: CI installs it).

## 5. Open the PR

Push and open it. Body: doctor's `summary` at the branch head, the `trial` verdicts, each input and why, and how the PR's own mech-review check reads:

- A repo with a built-in stack: red `needs-human` by design (it edits `.github/**`); the owner reads the change, posts the entry's ready-made `/mech-waive <id> <reason>` line with a reason, re-runs the failed `report` job (the mech-waive caller works only once merged), merges on green.
- A setup PR (setup.md) whose base resolves no stack (no built-in project there): the `dormant` stack, its `Did not run:` line naming the plan's stacks, checked from the next PR on; the rules that need no stack still give their `needs-human` entries there (`.github/**`, a declared `[mutation.tool]`, a target OS other than linux), waived the same way; the owner merges on the proof report (a setup PR's green comes from the waivers alone, so the body says to merge on the proof report) and makes the check required after the merge.
  - One whose base resolves a built-in stack beside the new one: the check runs, as for a built-in stack; setup.md step 8 names its entries.

Report the PR URL via finish. Stopped before the PR, files ready (no remote, asked to, step 4's Needs-you stop) → the final report carries the full caller YAML and PR body. A proof that did not pass (setup.md, repair.md) has no PR to show: its report is that file's blocked one.

## Stack plan

`.ekit/stack-plan.toml` lists the repo's stacks (format: the kit's `docs/mech-review-ci.md`, Stack plan); CI's drift check fails a PR whose manifest (`package.json`, `pyproject.toml`, `Cargo.toml`, ...) no entry covers. Edit it in any work that changes the repo's stacks:

- Migration (JS to TS, say): keep the old stack's entry, its name and folder as they are, and set only its `status` to `retiring`; add the new stack's entry beside it under a name of its own (`current` once its manifest is there, else `planned`). Never rename the old entry into the new one: drift stays clean either way, so only the plan shows the migration. The `retiring` entry goes only once its code is gone and the user agrees the migration is finished. One folder may hold both (built-in `ts` covers JS and TS).
- A new project: an entry with its folder and an adapter listing its manifest (`python`, `rust`, `ts`, or an adapter file's path); a samples folder goes in `ignore`.

Commit, then run `ekit mech-review drift --repo <repo> --base HEAD --head HEAD --format text` (it reads the committed plan): clean is `pass`, no fail entry; `message:` lines are notes (a retiring stack's stays until the migration ends). The session's `[ekit] Stack plan` lines are this check at session start.
