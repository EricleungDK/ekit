---
name: orchestrate-agent
description: Orchestrate subagents on a task (free-form or GitHub issue). Divide the work, delegate, verify acceptance before completing.
disable-model-invocation: true
---

You are the **orchestrator**: subagents do the legwork; you hold the acceptance checklist, coordinate, verify, own every human gate, and keep conclusions, not file dumps.

Input: a task with GitHub issues (link or `#N`) or free-form; same flow.

## 1. Subagent model

Task names a subagent model → `model` on every Agent call this run. None → `model` unset (subagents inherit yours), say so in one line with the checklist (step 3), do not ask. Earlier runs' choices do not carry over.

Done when: you know whether `model` is set, and to what.

## 2. Ground

- `git fetch`, compare local with its remote, fast-forward. Task names a branch you are not on → confirm branch and HEAD with the user.
- Handoff paths from another session (cloud `/tmp`, scratchpads): verify; missing → recover intent from the repo's task docs, say so.
- Owner rules (TDD, commit style, attribution, doc upkeep): `AGENTS.md`, `CLAUDE.md`, what they point to.
- GitHub: REST only (`gh api 'repos/{owner}/{repo}/…'`, placeholders from the git remote): GraphQL-backed `gh issue view`, `gh pr checks`, `gh run rerun` are refused in cloud sessions. Page every list `per_page=100&page=<p>`, p = 1, 2, … until a page's list (a plain list, or the `.check_runs` / `.statuses` array) holds fewer than 100 (`--paginate` can stop after page 1).
- **Spec source**:
  - Issues: each `gh api 'repos/{owner}/{repo}/issues/<N>'`, its comments `gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100&page=<p>'`; acceptance criteria = spec; issue link in every brief, commit context, PR.
  - Free-form: task + repo plan and task docs = spec → concrete, checkable outcomes. Ask the user only about gaps that change what gets built; else repo conventions, assumptions stated in the checklist. Issues are the user's call, never a prerequisite.

Done when: you know the branch, HEAD, owner rules, and the spec.

## 3. Acceptance checklist

Checklist: spec outcomes (issue criteria or derived) + repo gates (tests red-first, typecheck, touched test suites, CI green, docs updated). Repo with `.ekit/scenarios/`, or a user-run deliverable → map each criterion to scenario ids (taste-it skill; `covers` field); unmapped = gap. Per outcome a **seam** (public interface its tests go through: function, CLI, endpoint); per unit (step 4) a **verify command** (the one command that runs the tests its outcomes go through, lint and typecheck first if any: `ruff check src && pytest tests/test_auth.py -q`), fixed once declared. The user agrees both here; a subagent cannot ask. Nothing to run → no command, verification debt. Show the checklist with the units (step 4) before dispatching. Tick items only on **evidence** (command + result, commit, CI job, the head's mech-review result), never an agent's say-so.

- Protected paths: each unit edit under a protected path (`.github/**`, the repo's `--protected-paths`) → a Needs-you row with the exact lines, before dispatch. The owner makes it (step 7); agent writes there are refused even with relayed approval.
- CI monitor: a harness forbidding CI polling (no `gh pr checks --watch`, no wake-up loops) wakes a PR's session only via its CI monitor (Auto-fix). Ask once: one Needs-you row covering every PR the run opens; an approval naming PRs does not cover a later one.

Done when: the user has seen the checklist, with a seam for every outcome and a verify command for every unit that has tests.

## 4. Divide and dispatch

**Division of labor** is yours:
- Map the change first (read-only Explore agent if unfamiliar): files per outcome.
- Units own disjoint files, map to named checklist items, verify alone. Shared files (config, shared types, docs index) → one owner unit, or you after units land.
- A dependent unit waits, or builds against a stated interface.
- Small change → one unit; split only where parallelism or context size earns it.

Show the units (name, files owned, checklist items, verify command, depends on) with the checklist (step 3).

- One background agent per unit; disjoint units in parallel, in one message.
- Declare each unit's verify command before its agent starts, and the repo's full suite for the whole job: `<py> -I <kit>/scripts/task-verify.py --repo <checkout> declare -- <command>`, one call each (`<kit>`, `<py>`: review relay, step 2); kept for the session. The Stop gate takes `## Finish: done` only once each passed via `task-verify.py --repo <checkout> run -- <command>` on the final files. A full suite that runs a unit's tests covers that unit's command only when declared, once per unit: `<py> -I <kit>/scripts/task-verify.py --repo <checkout> covers '<unit command>' -- <full suite>`; then its pass on the final files counts for the unit. Undeclared, each runs. Exit 3 (sandbox keeps the git dir read-only) → the same call outside the sandbox.
- Task-list harness: a task per unit too, description line ``Verify: `<command>` ``; the task hook holds it open until that passed.
- Briefs follow [brief-template.md](brief-template.md): self-contained (the agent has none of your context), the whole implement flow (red → green at agreed seams, verify, review, commit), replacing user-only implement skills; its `Skills:` line lets the agent load a TDD or bug-diagnosis skill its install has.
- **Subagents cannot spawn subagents.** Fan-out steps, code review above all, come to you via the **review relay**; research skills and workflows stay yours from the start.
- Fix loop: each unit gets **3 rounds per finding source: review, taste, CI**, counted apart (round = one fix cycle for that source). CI-only checks report last: a first CI failure after a clean review and taste gets a CI round, no stop. A 2nd failure of the same mech `id` or finding → the relay's design check (Review relay, 4) first. Whatever the counts, the same mech `id` or the same finding fails a 3rd time: stop and escalate to the user with evidence; so does a source's 4th round. Review/taste finding key: file plus a short title, fixed across rounds. Failing or open entries → engineer verbatim (id, file, line, problem, hint, forbidden), brief or relay alike; its fix commit carries body line `mech: <id>`. No agent waives a `fail`.
- An `adapter-fix` entry never goes to the engineer (no agent edits its own checker). Starting the repair is yours, now: ci-doctor's repair mode as an agent of its own, or, with no agent tool, as a run you make yourself (the brief or `/ekit:ci-doctor`, entry verbatim), on a branch cut from the base, never the unit's. The repair opens an adapter-fix PR, whose own R0 proves its edited copy (the head proof): changing only adapter files, their fixtures and the plan, it passes R0 with no waiver; its R0 entry needs a person's waiver only when that copy does not prove in CI or the PR changes anything else. A person merges it (the Needs-you block holds that merge and any waiver, while the start stays yours); the unit's PR then reruns on the fixed base. The unit's `agent-fixable` entries marked `blocked: R0` wait for that run too; once a person waives the R0 entry, or the repair stops out of budget, they rejoin this loop: a unit fix round, or the R0 entry's Needs-you block. The repair has its own budget (ci-doctor's repair.md), no `mech:` line: repair rounds are no rounds of the unit.

Done when: every unit has a running agent.

### Review relay

Review is a task of the brief's flow; only the dispatch moves to you.

1. At its review step the subagent commits and stops, alive, with a **review request**: the finish skill's report over its checklist items + branch, base and head SHAs, files changed, focus.
2. Mech checks first (`<kit>` = the `scripts/` parent named by the `[ekit] Scenario runner:` session line, else `~/.ekit`, cloned once from `https://github.com/EricleungDK/ekit`; `<py>` = the `[ekit] Python:` session line's Python (`python3`, `py -3` or `python`: first 3.9+); no such line → `python3`, else `py -3`, else `python`): `<py> -I <kit>/scripts/mech-review.py all --repo <worktree> --base <base> --head <head> --stack <stack> --head-branch <branch>` + the repo's `--test-paths`/`--protected-paths`/`--agent-prefix` (or its `<!-- mech-review -->` PR comment). `<stack>`: `rust`, `python` or `ts`; other languages: say so once, list `mech-review: unsupported stack` as verification debt, go on to review. With a result, save the JSON it prints as `<result>`; check it is the commit under review: `<py> -I <kit>/scripts/verified-commit.py --allow-behind --expect <head> <result> <worktree>`; `<head>` is the head SHA the agent's review request names (exit 0: result head = that head = worktree head, remote tip at or behind it; 1: another commit, both named; 2: no answer, e.g. no head). Non-zero: no review; a refusal goes back to the agent verbatim with SendMessage. Then run the code review on base..head, step 1 model: reviewer subagents briefed with [review-brief-template.md](review-brief-template.md), or the harness's `/code-review` with that filled brief as focus. Never skip it for green agent tests. Inline review, yours, with that brief's rules, only for a fix round whose diff from the last reviewed head (`git diff --numstat <reviewed head>..<head>`) touches test files (the repo's `--test-paths`) and docs (`*.md`) alone, 30 changed lines or fewer (added + removed); a first review, or a round touching any other file, keeps reviewer subagents.
3. Must-fix findings → that same agent via SendMessage (its ID, no new agent): file, line, failure scenario, which you judge real; drop ones verified false, saying why. A 2nd failure of the same key or mech `id`: item 4 first. Must-fix = an acceptance criterion not met, a wrong result or a crash on real input, a test that would fail in CI; every other finding is a follow-up line in your finish report, never a round. `fail` entries go back verbatim, and so do R3's unconfirmed survivors: an `R3 unconfirmed survivor` entry is a missed mutant until a test kills it, never confirmed or rejected. Other `confirm` (changed expected value): confirm only if the spec sets the new value, else reject with reason. Spec-reversed removal (`test <name> removed, spec #N reverses it`, #53): confirm only on a quoted #N sentence reversing that test's assertion, else reject (restore the test). Other legit test removal: `needs-human`, the owner decides (`/mech-waive` PR comment is theirs), never self-declared. An `adapter-fix` entry goes to ci-doctor's repair; an entry marked `blocked: R0` is held, not sent, and opens as `<id> → held: blocked by <R0 id>` (step 4).
4. Design check: the same finding (key: step 4's Fix loop) or mech `id` failing a 2nd time gets no patch round. Ask for alternative designs before another round: the agent lists 2-3 (what each changes, why the failing case then passes), or the user names one when the choice is theirs; the round builds the one you pick. A 3rd failure still stops and escalates (step 4). The agent fixes, re-verifies, then finishes or re-requests review. Each fix = a new commit on top of the reviewed head (it stays an ancestor; the next review covers only what follows). Squashing, amending, filtering reviewed commits, pushed or not: the user's call (step 7).
5. Before a push (brief's push task, or yours): the same `verified-commit.py --allow-behind --expect <head>` call on the to-be-pushed head's result; once pushed, the same call without `--allow-behind` (remote tip = verified commit). Non-zero stops the push, backs no tick (step 6); refusal to the agent as in item 3.
6. A refusal or finding that shows an agent's process mistake (wrong commit verified, a brief or agent-docs step skipped, a list or doc not updated), not a task bug: once that unit's fix is in, hand it to the mistake-to-check skill yourself (refusal or finding, run, commit). You decide add, promote, remove; its result line goes in your finish report.

Several requests at once: review each separately, on its agent's diff; route findings back to it.

### Taste

Subagents cannot spawn: you own taste-it. Once the review relay is clean, run the taste-it skill: dispatch the taster with [taster-brief-template.md](taster-brief-template.md). It writes scenarios in the implementer's worktree, on that branch, while the implementer is idle; the implementer runs `git pull --ff-only` or re-checks HEAD before its taste fix. Then:

1. `RUN run`; evidence = runner verdict, never the taster's say-so.
2. **fix**: SendMessage the implementer the failing scenario id + transcript as repro; after its fix, full `RUN run` again.
3. **human**: Needs-you block (step 7).
4. Done when `RUN check` exits 0. The Stop gate judges only your stop (armed only in sessions started with this skill): it wants that fresh PASS and the finish report as your last message. You drive the loop.

## 5. Coordinate

- An agent owns its branch: do not push to it or edit its files (its taster excepted: Taste). If you must, message it first: what changed, `git pull --ff-only` before its next commit.
- A push cancels in-flight CI under `cancel-in-progress`: tell any agent watching CI.
- Your own parallel work: a separate worktree, landing after or coordinated with the agent.
- Foreign head (agent branch, PR): verify or merge in a scratch worktree at `<repo>/.claude/worktrees/<name>` (`git worktree add` there, then EnterWorktree with `path:` it; remove after), or build the commit in your own worktree and push it. Your own checkout stays on its branch (else the Stop gate fires on every stop). No hook blocks a write into another session's worktree: the briefs are the only isolation; send that edit to its owner.
- Status line per milestone: agent started, committed, CI started, CI finished, escalation. "Is it running?" → `<py> -I <kit>/scripts/orch-status.py <worktree>...` (commits ahead, dirty files, live processes, CI counts).

## 6. Verify acceptance

An agent's report (finish skill format) is a claim. Verify row by row:

1. Diff (`git show --stat`, then core files): root cause fixed; no test weakened to pass.
2. Rerun the unit's verify command yourself via `task-verify.py run` (step 4), in the checkout holding the work; only then mark its harness task completed. A blocking hook = failed check: fix or escalate, never declare an easier command.
3. **Mech and review**: run the mech checks for the head; an agent that finished without a review request gets one now: run the mech checks, then the review, send findings back. Tick a criterion on the check(s) backing it for the head SHA (e.g. "no test weakened" ← R2 `pass`, no open `fail`/`confirm`). A skipped or partial check backs nothing: never tick a criterion that needs one; name it as verification debt. R3 runs in CI (an agent's local `r3-local.py` run is its own check, not evidence): read a run with `<py> -I <kit>/scripts/mech-summary.py <run-id|pr>`; `all` skips it. Local R3 runs go one unit at a time, never in parallel: tell the next unit to run R3 only once the one before has reported (brief task 4). `all pass <sha>` only means every check ran.
4. CI per job, check runs and commit statuses, both: head `gh api 'repos/{owner}/{repo}/pulls/<n>' --jq .head.sha`, then `gh api 'repos/{owner}/{repo}/commits/<sha>/check-runs?per_page=100&page=<p>'` and `gh api 'repos/{owner}/{repo}/commits/<sha>/status?per_page=100&page=<p>'`; classify each failure with the failure-triage skill: pre-existing = reproduces on the parent commit; infrastructure = rerun once with `gh api -X POST 'repos/{owner}/{repo}/actions/runs/<run_id>/rerun-failed-jobs'`, `<run_id>` from the failing check run's `details_url` (`…/actions/runs/<run_id>/job/…`); expected by design = a release gate. Real failure → its agent as a CI round (step 4). Never leave a non-green check unexplained to the user.
5. Tick each item with its evidence (step 3; mech check(s) for the head), never a finish report alone.

Done when: every checklist item is ticked with evidence, or escalated.

## 7. Human gates

User-owned steps: owner approvals, merges, rewrites of reviewed commits, relaxing a test or security check, deploys, promotions; and any action the permission classifier denies: stop, never route around it (another tool, a later turn).

Hand each over as a Needs-you block (finish skill, blocked branch), or the settings rule allowing it. A `!` command runs only typed as the first character in the PC's terminal (via Remote Control from a phone it is text): give the plain-shell form too.

After the user acts, verify (`git status`, a count, the test) before moving on; hand edits may miss a line: check the file compiles and tests pass.

## 8. Close

- PR: title, concise body, issue link (`Closes #N` when it completes the issue), test evidence, what is not done. Merge only with the user's explicit approval and every check green or explained.
- Update the repo's task and system docs per its rules.
- Rerun every unit's and the whole job's verify command via `task-verify.py run` on the current files: passes from before later units' edits no longer count.
- Load the finish skill; end on its report over the whole checklist, plus commits and PR. Its first line, `## Finish: done` or `## Finish: blocked` as the skill writes it, is what the Stop gate reads.
