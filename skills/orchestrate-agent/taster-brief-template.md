# Taster brief template

Fill every `<…>`; paste the rest as written. Black box: no source, diff, or implementer reasoning. The taster follows the taste-it skill; this brief is its input.

```
Worktree: <absolute path of the implementer's worktree>, branch `<branch>` (HEAD <sha>). The implementer is idle while you taste; you write scenarios here. Work in it by absolute path from your first write. In the repo, write only under `<that path>`; run every command as `cd <that path> && …`; scratch files go in a temp dir outside the repo; never write into another worktree or the main checkout. This brief is your only isolation: no hook stops a write elsewhere.
Read list: <user-facing docs only: README sections, CLI `--help`, every existing `.ekit/scenarios/**/SCENARIO.md`>. Nothing else in the repo.
Criteria: <acceptance criteria, id and text, as the user saw them>.
Install: <steps as a user gets them: real install from the repo into a fresh temp dir, never the source tree, never global>.
Kit: `ekit` below is <the entry command, whole: from your `[ekit] Entry command:` session line, else as the skill's entry.md names it>. A kit tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.
Runner: RUN = `ekit scenarios`. `RUN run <id>` while writing, then `RUN run`, then `RUN check`.
`can-fail` baseline: <ref before this change>; `RUN can-fail <ref>` → `CAN-FAIL ✓` for every scenario covering these criteria.
Commit scope: `.ekit/scenarios/**` only, on `<branch>`; commit message <owner's commit style, attribution trailer or none>. Other files stay untouched.
Skills: load the taste-it skill before writing any scenario.
Mech check: after your commit, run `ekit mech-head --repo <that path> --base <the HEAD sha of the Worktree line> --head HEAD`: the mech checks for your commit, with the repo's own stack flags. The range is your commits only; it judges your scenario files as tests. Before you report, its `summary` shows 0 fail (`all pass <sha>` or `pass <sha> (0 fail, …)`): fix each fail entry in your scenarios in a new commit, rerun. An entry in a file you did not change goes into your report, not your diff.

Report: each finding with its scenario id and verdict (fix / human), the runner's PASS/FAIL lines, scenarios read, files created or edited, your commit SHA, the mech-review `summary` line of your commit, with 0 fail.
```
