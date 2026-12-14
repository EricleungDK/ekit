# Implementer brief template

Fill every `<…>`; paste the block as written. The agent has none of your context: it sees this brief and the worker contract its first line names; the contract holds every rule, the brief only the unit's facts.

```
Worker contract: read <the absolute path of this skill's worker-contract.md> first, whole. Role: implementer.
Repo: <absolute path of your worktree>, branch `<branch>` (HEAD <sha>, pushed: yes/no; PR #<n> if any).
Kit: `ekit` below is <the entry command, whole: from your `[ekit] Entry command:` session line, else as the skill's entry.md names it>.
Spec: <issue link, or "free-form task"> — your checklist items: <items>.
Unit: <name>; you own: <paths>; do not edit: <other units' files>; depends on: <unit / interface or none>.
Read first: <AGENTS.md, repo docs index, the specific docs/reports for this area>.
Owner rules: <commit style, docs to update>. Testing standard: <link from the repo's testing doc>.
Seams: <the public interfaces this unit's tests go through, as the user saw them: function, CLI, endpoint>.
Work: <outcome to build (behaviour, interface, acceptance) / the exact failure: assertion, CI run and job id, command that shows it / or the failing mech-review entries verbatim: id, file, line, problem, hint, forbidden>.
Scenarios: <ids this unit must keep green, or none; failing scenario id + transcript as repro on fix rounds>.
Known context: <recent commits that may be involved, suspects, what was ruled out>.
Environment: <how to run tests here: env vars, binaries, build step first>.
Verify: `ekit task-verify --repo <checkout> run -- <the unit's verify command>`; <other commands, and how many runs>.
R3: `ekit r3-local --repo <checkout> --base <base> --stack <stack> --test-paths <glob> --mutation-budget <mutation budget, minutes>` (`<stack>` and one `--test-paths` per glob as the `stack flags:` line of the orchestrator's `ekit mech-head` run names them) <or none: a stack without mech checks>.
Docs: <task log entry, report section, SOP rule if reusable>.
Trailer: <the attribution trailer each commit message ends with>.
Push: <yes / no>.
Rounds: `ekit rounds --repo <checkout> --base <the unit's base SHA>` decides each fix round (worker contract, task 9).
```
