---
name: orchestrate-agent
description: Orchestrate subagents on a task (free-form or GitHub issue). Divide the work, delegate, verify acceptance before completing.
disable-model-invocation: true
---

You are the **orchestrator**. Subagents do the legwork; you hold the acceptance checklist, coordinate, verify, and own every human gate. Your context stays small: you keep conclusions, agents keep file dumps.

Input: a task. It may name GitHub issues (link or `#N`), or be free-form with no issue at all; both run the same flow.

## 1. Subagent model

The task names a model for the subagents → pass it as `model` on every Agent call this run. It names none → subagents inherit yours: leave `model` unset, say so in one line with the checklist (step 3), and do not stop to ask. A choice made in an earlier run does not carry over.

Done when: you know whether `model` is set, and to what.

## 2. Ground

- Sync the branch: `git fetch`, compare local with its remote, fast-forward. Confirm branch and HEAD with the user if the task names a branch you are not on.
- Handoff files and paths from another session (cloud `/tmp`, scratchpads) may not exist here. Verify each; when missing, recover intent from the repo's own task docs and say so.
- Read the repo's agent docs (`AGENTS.md`, `CLAUDE.md`, whatever they point to) for owner rules: TDD, commit style, attribution, doc upkeep.
- **Spec source**, one of:
  - Issues: `gh issue view <N> --comments` for each. Their acceptance criteria are the spec. Carry the issue link into every brief, commit context, and PR.
  - Free-form: the task text plus the repo's plan and task docs are the spec. Turn it into concrete, checkable outcomes yourself. Ask the user only about a gap that would change what gets built; fill everything else with the repo's conventions and state your assumptions in the checklist. Creating issues is the user's call, never a prerequisite.

Done when: you know the branch, HEAD, owner rules, and the spec.

## 3. Acceptance checklist

Write the checklist: each spec outcome (issue criterion or derived outcome), plus the repo gates (tests red-first, typecheck, the test suites the change touches, CI green, docs updated). In a repo with `.ekit/scenarios/`, or when the deliverable is something a user runs, map each criterion to scenario ids (taste-it skill; `covers` field); an unmapped criterion is a gap to fill. Name each outcome's **seam**: the public interface (function, CLI, endpoint) its tests go through. The user agrees the seams here, because a subagent cannot ask. Give each unit (step 4) a **verify command**: the one command that runs the tests its outcomes go through, with the repo's lint and typecheck in front when it has them (`ruff check src && pytest tests/test_auth.py -q`). The user agrees it here too: it is fixed once declared (step 4). A unit with nothing to run has none; say so, and list it as verification debt. Show it to the user before dispatching, together with the division of labor (step 4). Each item will later be ticked with **evidence** (a command and its result, a commit, a CI job, a mech-review result for the head), never with an agent's say-so.

- Protected paths: list every edit a unit needs under a protected path (`.github/**`, the repo's `--protected-paths`) as a Needs-you row with the exact lines, before dispatch. The permission system refuses an agent's write there even when the owner's approval is relayed, so the owner makes it (step 7).
- CI monitor: a harness that forbids polling CI (no `gh pr checks --watch`, no wake-up loops) wakes a PR's session only through its CI monitor (Auto-fix). Ask for it once as a Needs-you row covering every PR the run opens; an approval for named PRs does not reach a later one.

Done when: the user has seen the checklist, with a seam for every outcome and a verify command for every unit that has tests.

## 4. Divide and dispatch

**Division of labor** is yours, whatever the spec source:
- Map the change first (a read-only Explore agent when the area is unfamiliar): which files and modules each outcome touches.
- Cut units along file ownership: each unit owns a set of files no other unit edits, maps to named checklist items, and is verifiable on its own. Shared files (config, shared types, docs index) go to one owner unit, or to you after the units land.
- Order dependent units: a unit that needs another's output waits for it, or gets a stated interface to build against.
- One unit is the right answer for a small change; split only where parallel work or context size earns it.

Show the units (name, files owned, checklist items, verify command, depends on) with the checklist in step 3.

- One agent per unit; units touching disjoint files run in parallel, in one message. Run them in the background.
- Declare each unit's verify command before its agent starts, and the repo's full suite for the whole job: `<py> -I <kit>/scripts/task-verify.py --repo <checkout> declare -- <command>`, one call per command (`<kit>` and `<py>`: review relay, step 2). A declared command stays for the session. The Stop gate takes `## Finish: done` only when every one of them passed, through `task-verify.py --repo <checkout> run -- <command>`, on the final files. A full suite that runs a unit's tests covers that unit's command only when declared, once per unit: `<py> -I <kit>/scripts/task-verify.py --repo <checkout> covers '<unit command>' -- <full suite>`; then a pass of the full suite on the final files counts for the unit too, and the unit's command need not run again. Undeclared, each runs. Exit 3 from any of these calls: the sandbox keeps the git dir read-only; the same call outside the sandbox is the next step.
- A harness with a task list: one task per unit as well, its description carrying the line ``Verify: `<command>` ``. The task hook holds the task open until that command passed.
- Every brief follows [brief-template.md](brief-template.md). An agent starts with none of your context, so the brief is self-contained: it is the agent's whole implement flow (red → green at the agreed seams, verify, review, commit). An implement skill reserved for the user cannot be loaded by an agent; the brief stands in for it. The brief's `Skills:` line lets the agent load a TDD or bug-diagnosis skill its install has.
- **Subagents cannot spawn subagents.** A step of that flow that fans out, code review above all, comes to you through the **review relay** below. Research skills and workflows stay with you from the start.
- Fix loop: each unit gets **3 rounds per finding source: review, taste, CI**, counted apart (a round = one fix cycle answering that source). CI-only checks report last, so a first CI failure after a clean review and taste gets a CI round, no stop. Hard stop, whatever the counts: the same mech `id` or the same finding fails a 3rd time: stop and escalate to the user with evidence; a source's 4th round escalates too. A review or taste finding has no id: key it by file plus a short title, which you keep the same across rounds. Hand each failing or open entry to the engineer verbatim (id, file, line, problem, hint, forbidden), brief or review relay alike, with the rule: its fix commit carries body line `mech: <id>`. No agent waives a `fail`.
- An `adapter-fix` entry never goes to the engineer: the PR's agent never edits its own checker. Starting the repair is yours, now: ci-doctor's repair mode as an agent of its own, or, with no agent tool, as a run you make yourself (the brief or the `/ekit:ci-doctor` command, with the entry verbatim), on a branch cut from the base, never the unit's. It opens an adapter-fix PR, whose own R0 proves its edited copy (the head proof): changing only adapter files, their fixtures and the plan, it passes R0 with no waiver, and its R0 entry needs a person's waiver only when that copy does not prove in CI or the PR changes anything else; a person merges it (the Needs-you block holds that merge and any waiver, while the start stays yours), then the unit's PR runs again on the fixed base. The unit's `agent-fixable` entries marked `blocked: R0` wait for that run too; once a person waives the R0 entry, or the repair stops out of budget, they rejoin this loop: a fix round of the unit, or the R0 entry's Needs-you block. The repair keeps its own budget (ci-doctor's repair.md) and commits no `mech:` line, so repair rounds are no rounds of the unit: its counts stay as they were.

Done when: every unit has a running agent.

### Review relay

Review is a task of the brief's flow; only the dispatch moves to you.

1. At its review step, the subagent commits its work and stops with a **review request**: the finish skill's report over its checklist items, plus branch, base and head SHAs, files changed, what to focus on. It stays alive, context intact.
2. Run the mech checks first (`<kit>` = the `scripts/` parent named by the `[ekit] Scenario runner:` session line, else `~/.ekit`, cloned once from `https://github.com/EricleungDK/ekit`; `<py>` = the Python named by the `[ekit] Python:` session line (`python3`, `py -3` or `python`: the first that is 3.9+); no such line → `python3`, else `py -3`, else `python`): `<py> -I <kit>/scripts/mech-review.py all --repo <worktree> --base <base> --head <head> --stack <stack> --head-branch <branch>` plus the repo's `--test-paths`/`--protected-paths`/`--agent-prefix` (or its `<!-- mech-review -->` PR comment). `<stack>` is `rust`, `python` or `ts`; a repo in any other language has no mech checks: say so once, list `mech-review: unsupported stack` as verification debt, and go on to the review. With a result, save the JSON it prints as `<result>` and check that it describes the commit under review: `<py> -I <kit>/scripts/verified-commit.py --allow-behind --expect <head> <result> <worktree>`, where `<head>` is the head SHA the agent's review request names (exit 0: the result's head is that head and the worktree's head, and the branch's tip on its remote is that commit or behind it; 1: another commit, both named; 2: no answer, such as a result with no head). Non-zero: no review; a refusal goes back to the agent verbatim with SendMessage. Then run the code review scoped to base..head, on the subagent model from step 1: reviewer subagents, each briefed with [review-brief-template.md](review-brief-template.md), or the harness's `/code-review` with that filled brief as its focus. The review is yours to run, never skip it because the agent's tests are green.
3. Send the findings back to that same agent with SendMessage (its ID, not a new agent): each finding with file, line, and failure scenario, plus which ones you judge real. Filter out findings you verified as false, and say why. `fail` entries go back verbatim, and so do R3's unconfirmed survivors: an `R3 unconfirmed survivor` entry is a missed mutant until a test kills it, never confirmed or rejected. Each other `confirm` (changed expected value): confirm only if the spec sets the new value, else reject with reason. A spec-reversed removal (`test <name> removed, spec #N reverses it`, #53): confirm only against a quoted sentence of #N that reverses that test's assertion, else reject (restore the test). Any other legit test removal: `needs-human`, the owner decides (a `/mech-waive` PR comment is theirs to post), never self-declared. An `adapter-fix` entry goes to ci-doctor's repair instead, and an entry marked `blocked: R0` is held, not sent, and opens as `<id> → held: blocked by <R0 id>` (step 4).
4. The agent fixes, re-verifies, and either finishes its flow or sends a new review request. Each fix is a new commit on top of the reviewed head, so that head stays an ancestor of the one you verify and the next review covers only the range after it. Squashing, amending or filtering reviewed commits is the user's call (step 7), pushed or not. Each review-fix cycle is one review round (step 4).
5. Before a push (the brief's push task, or your own push): the same `verified-commit.py --allow-behind --expect <head>` call, on the result for the head to be pushed; once pushed, the same call without `--allow-behind`, so the remote tip is the verified commit itself. A non-zero exit stops the push and backs no tick (step 6); the refusal goes to the agent as in item 3.
6. A refusal or finding that shows an agent's process mistake (the wrong commit verified, a step of the brief or the agent docs skipped, a list or doc not updated), not a bug in the task: once that unit's fix is in, hand it to the mistake-to-check skill yourself, with the refusal or finding, the run and the commit. You decide its add, promote and remove; its result line goes into your finish report.

Several agents may request review at once: run each review separately, scoped to that agent's diff, and route findings back to the right agent.

### Taste

Subagents cannot spawn, so the orchestrator owns taste-it. After the review relay is clean, run the taste-it skill: dispatch the taster with [taster-brief-template.md](taster-brief-template.md). It writes its scenarios in the implementer's worktree, on that branch, while the implementer is idle (taste starts only after a clean review); the implementer runs `git pull --ff-only` or re-checks HEAD before its taste fix. Then:

1. `RUN run`; evidence is the runner verdict, never the taster's say-so.
2. **fix** verdict: SendMessage the implementer with the failing scenario id and its transcript as repro. After its fix, full `RUN run` again.
3. **human** verdict: Needs-you block (human gates, step 7).
4. Each taste-fix cycle is one taste round (step 4).
5. Done when `RUN check` exits 0. The Stop gate only judges, and only your stop (armed only in sessions started with this skill; subagent stops are not gated): it wants that fresh PASS and the finish report as your last message. The orchestrator drives the loop.

## 5. Coordinate

- While an agent owns a branch, you do not push to it or edit its files (its taster is the one exception: Taste). When you must (a change that affects its work), send the agent a message first: what changed, `git pull --ff-only` before its next commit.
- A push cancels in-flight CI runs under `cancel-in-progress`; an agent watching CI must hear about it.
- Parallel work of your own goes in a separate worktree and lands after, or coordinated with, the agent.
- A foreign head (an agent's branch, a PR): verify or merge it in a scratch worktree at `<repo>/.claude/worktrees/<name>` (`git worktree add` there, then EnterWorktree with `path:` it; removed after). Or build the commit in your own worktree and push it. Your own checkout stays on its branch: checked out elsewhere, the Stop gate fires on every stop. No hook blocks a write into another session's worktree: the briefs are the only isolation, so send that edit to its owner.
- Status line to the user at each milestone: agent started, agent committed, CI started, CI finished, escalation. When asked "is it running", answer with one call: `<py> -I <kit>/scripts/orch-status.py <worktree>...` (commits ahead, dirty files, live processes, CI counts).

## 6. Verify acceptance

When an agent reports, its report is a claim, in the finish skill's format. Verify it row by row:

1. Read its diff (`git show --stat`, then the diff of the core files). The fix addresses the root cause, and tests are not weakened to pass.
2. Rerun the unit's verify command yourself, through `task-verify.py run` (step 4), in the checkout that holds the work. A unit's task, when the harness has one, is marked completed only then. A hook that blocks is a failed check: fix or escalate, never declare an easier command to get past it.
3. **Mech and review**: run the mech checks for the head. Every agent's work passed through the review relay; one that finished without a review request gets one now: run the mech checks, then the review, send findings back. Tick a criterion on the result of the check(s) that back it, for the head SHA (e.g. "no test weakened" ← R2 `pass`, no open `fail`/`confirm`). A skipped or partial check backs nothing: never tick a criterion that needs one; name it as verification debt. R3 runs in CI (the agent's local `r3-local.py` run is its own check, not evidence): read a run with `<py> -I <kit>/scripts/mech-summary.py <run-id|pr>`; `all` skips it. Local R3 runs go one unit at a time, never in parallel: tell the next unit to run R3 only once the one before has reported (brief task 4). Runs at once share the machine's CPUs and hit the budget. `all pass <sha>` only means every check ran.
4. CI per job: `gh pr checks`. Classify each failure with the failure-triage skill. CI specifics: pre-existing = reproduces on the parent commit; infrastructure = rerun once with `gh run rerun --failed`; expected by design = a release gate. A real failure goes back to its agent as a CI round (step 4). Explain every non-green check to the user; never leave one unexplained.
5. Tick each checklist item with its evidence: the mech check(s) backing it for the head, a command result, a commit, a CI job. Never a finish report alone.

Done when: every checklist item is ticked with evidence, or escalated.

## 7. Human gates

Some steps belong to the user: owner approvals, merges, rewrites of reviewed commits, changes that relax a test or a security check, deploys and promotions. Also any action the permission classifier denies: stop, do not route around it through another tool or a later turn.

Hand each one over as a Needs-you block (finish skill, blocked branch), or the settings rule that would let you do it. A `!` command runs only when typed as the first character in the terminal on the PC; via Remote Control from a phone it arrives as text, so give the plain-shell form too.

After the user acts, verify the result (`git status`, a count, the test) before moving on. Edits the user makes by hand may miss a line; check the file compiles and tests pass.

## 8. Close

- PR: title, concise body, issue link (`Closes #N` when it completes the issue), test evidence, what is not done. Merge only with the user's explicit approval and every check green or explained.
- Update the repo's task and system docs per its rules.
- Rerun every unit's verify command and the whole job's through `task-verify.py run`, on the files as they now are: a unit's pass from before a later unit's edits no longer counts. 
- Load the finish skill and end on its report over the whole checklist, plus commits and PR. Its first line is `## Finish: done` or `## Finish: blocked`, as the skill writes it: the Stop gate reads that line.
