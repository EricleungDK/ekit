# Decision log

So the owner can read what was decided and why, one append-only file per repo: `$(git rev-parse --git-common-dir)/ekit/decisions.md`. Absent → `mkdir -p` its folder, then write the header:

```
| Time | Unit | Decision | Reason | Evidence | Result |
|---|---|---|---|---|---|
```

Append one row with `>>`, time from `date -u +%FT%TZ`, at each:

- dispatch: the unit's agent id and base SHA;
- review verdict: the reviewed head SHA; clean, or the keys sent back;
- dropped finding: its `file:line` and the command that showed it false;
- escalation: the entry id, the `ekit rounds` stderr line or the Needs-you row.

Evidence is a pointer that resolves: a commit SHA, an entry id, a `file:line`, an agent id. Never edit a row: a new row names the wrong one and supersedes it. Your finish report's lines name the log by its path.
