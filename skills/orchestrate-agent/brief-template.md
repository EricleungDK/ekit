# Subagent brief template

Fill every `<…>`; paste the rest as written. The agent sees only this brief.

```
Repo: <absolute path of your worktree>, branch `<branch>` (HEAD <sha>, pushed: yes/no; PR #<n> if any). Work in it by absolute path from your first write. In the repo, write only under `<absolute path of your worktree>`; run every command as `cd <absolute path of your worktree> && …`; scratch files go in a temp dir outside the repo; never write into another worktree or the main checkout. This brief is your only isolation: no hook stops a write elsewhere.
Spec: <issue link, or "free-form task"> — your checklist items: <items>.
Unit: <name>; you own: <paths>; do not edit: <other units' files>; depends on: <unit / interface or none>.
Read first: <AGENTS.md, repo docs index, the specific docs/reports for this area>.
Owner rules: <commit style, attribution trailer text, docs to update>. Testing standard: <link from the repo's testing doc>.
Seams: <the public interfaces this unit's tests go through, as the user saw them: function, CLI, endpoint>. Tests observe behaviour there, expected values from the spec.
Kit: `ekit` below is <the entry command, whole: from your `[ekit] Entry command:` session line, else as the skill's entry.md names it>. A kit tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.
Skills: load a listed TDD skill before task 1, a bug-diagnosis skill when a failure's cause is unknown (names vary); where one asks the user, this brief answers. None → these tasks are the whole flow.

Work: <outcome to build (behaviour, interface, acceptance) / the exact failure: assertion, CI run and job id, command that shows it / or the failing mech-review entries verbatim: id, file, line, problem, hint, forbidden>.
Scenarios: <ids this unit must keep green, or none; failing scenario id + transcript as repro on fix rounds>.
Known context: <recent commits that may be involved, suspects, what was ruled out>.
Environment: <how to run tests here: env vars, binaries, build step first>.

Tasks:
1. Build: red → green in slices: one failing test at a seam, then only the code passing it; per slice, typecheck and run that test file; full suite once at the end. R1 needs a new or changed test failing on the base's code; tests pinning existing behaviour are guards, allowed beside it.
   Fix: reproduce, capture the actual error; classify with the failure-triage skill; new vs pre-existing: check the parent commit in a temp worktree (remove after; flaky: failure-triage's flaky protocol); fix the root cause red first (test-only fix only if the test is wrong).
2. Stay in your files; a change needed elsewhere goes in your report, not your diff.
3. Guards and checks stay at full strength. Forbidden: delete, skip or weaken a test; change an expected value to match output; suppress a lint without reason; edit protected paths; pass a test before the fix. Full table: testing standard §3. No waivers.
4. Verify: <the unit's verify command, as `ekit task-verify --repo <checkout> run -- <command>` with the checkout and the command filled in; other commands, and how many runs>. Then R3 as CI runs it, once per unit, when the orchestrator says the review is clean, not after each fix round; commit first: it tests the head commit. `ekit r3-local --repo <checkout> --base <base> --stack <stack> --test-paths <glob> --mutation-budget <mutation budget, minutes>` (`<stack>` and one `--test-paths` per glob as the `stack flags:` line of the orchestrator's `ekit mech-head` run names them), POSIX only (WSL on Windows). One unit at a time on a machine: run it only when the orchestrator says so. It queues behind another run; exit 3, waited past `--wait-limit` for another run, is R3 not run, never a pass. CI budget, shards in parallel; a MISSED on a changed line is fixed with a killing test in a new commit, and that commit is your final review request; an unconfirmed survivor is fixed the same way (`ekit r3-local` exits 1 on either). <Stack without mech checks: drop this sentence.>
5. Docs: <task log entry, report section, SOP rule if reusable>.
6. Commit on <branch>. Each fix (review finding, mech entry, R1 fail) is a new commit on top; reported commits stay as they are. A mech-entry fix carries body line `mech: <id>` (the 3-strike stop counts per id). Commit message ends with:
   <attribution trailer>
7. Review: the orchestrator runs the mech checks, then your review (you cannot spawn agents). Stop and send your report (task 10) as a REVIEW REQUEST. Wait; findings arrive by message. Fix the real ones red-first, each in a new commit, re-verify, report again.
8. Push: <yes after review passes and the R3 run of task 4: open the PR, then turn on its CI monitor (Auto-fix), approved at plan time; a failure wakes you: fix it as a CI round / no>.
9. Fix rounds: 3 per source (review, taste, CI), counted apart; left: <review n, taste n, CI n>. The same mech `id` or the same finding (key: file plus a short title, as the orchestrator names it) failing a 3rd time: stop and report, whatever is left. Failing a 2nd time: no patch; your report gives 2-3 alternative designs (what each changes, why the failing case then passes), and the next round builds the one the orchestrator picks.
10. Report: load the finish skill; every report (review request, after a fix round, blocked) is its report, done or blocked branch, a row per checklist item you own, plus branch, base SHA, head SHA, files changed, focus areas, commits; for a fix, the error, its cause, new vs pre-existing. The issue and the PR stay with the orchestrator.

Do not merge. A step that spawns agents, here or in a loaded skill: hand it to the orchestrator like review.
```
