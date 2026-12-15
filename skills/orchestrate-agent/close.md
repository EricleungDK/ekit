# Close

- PR: title, concise body, issue link (`Closes #N` when it completes the issue), test evidence, what is not done. Merge only with the user's explicit approval and every check green or explained.
- Update the repo's task and system docs per its rules.
- Rerun every unit's and the whole job's verify command via `ekit task-verify --repo <checkout> run -- <command>` on the current files: passes from before later units' edits no longer count. The Stop gate takes `## Finish: done` only once each passed.
- Load the finish skill; end on its report over the whole checklist, plus commits and PR. The report links the decision log by its path ([decision-log.md](decision-log.md)). The Stop gate reads its first line, `## Finish: done` or `## Finish: blocked`.
