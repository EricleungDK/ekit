# Close

- PR: title, concise body, issue link (`Closes #N` when it completes the issue), test evidence, what is not done. Merge only with the user's explicit approval and every check green or explained.
- Update the repo's task and system docs per its rules.
- Rerun every unit's and the whole job's verify command via `ekit task-verify --repo <checkout> run -- <command>` on the current files, also where `check` is green: as proof of the whole, passes from before later units' edits no longer count. A line that reads `passed in the worktree <path>, unchanged since` is such a pass: the main checkout rests on a unit that never saw the others' work. Once the command has run on the main checkout's own files, that run decides. The Stop gate takes `## Finish: done` only once each is green.
- Load the finish skill; end on its report over the whole checklist, plus commits and PR. The report links the decision log by its path ([decision-log.md](decision-log.md)). The Stop gate reads its first line, `## Finish: done` or `## Finish: blocked`.
