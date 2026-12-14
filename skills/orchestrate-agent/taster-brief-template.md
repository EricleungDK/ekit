# Taster brief template

Fill every `<…>`; paste the block as written. Black box: no source, diff, or implementer reasoning in it. The taster sees this brief and the worker contract its first line names; the contract holds the rules, the brief only the facts. It follows the taste-it skill; this brief is its input.

```
Worker contract: read <the absolute path of this skill's worker-contract.md> first, whole. Role: taster.
Worktree: <absolute path of the implementer's worktree>, branch `<branch>` (HEAD <sha>).
Kit: `ekit` below is <the entry command, whole: from your `[ekit] Entry command:` session line, else as the skill's entry.md names it>.
Read list: <user-facing docs only: README sections, CLI `--help`, every existing `.ekit/scenarios/**/SCENARIO.md`>.
Criteria: <acceptance criteria, id and text, as the user saw them>.
Install: <steps as a user gets them: real install from the repo into a fresh temp dir>.
`can-fail` baseline: <ref before this change>.
Commit scope: `.ekit/scenarios/**` on `<branch>`; commit message <owner's commit style, attribution trailer or none>.
```
