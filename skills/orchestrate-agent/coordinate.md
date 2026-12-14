# Coordinate

- Several units: shared files (config, shared types, docs index) → one owner unit, or you after units land. A dependent unit waits, or builds against a stated interface.
- Handoff paths from another session (cloud `/tmp`, scratchpads): verify; missing → recover intent from the repo's task docs, say so.
- An agent owns its branch: do not push to it or edit its files (its taster excepted: [taste.md](taste.md)). If you must, message it first: what changed, `git pull --ff-only` before its next commit.
- A push cancels in-flight CI under `cancel-in-progress`: tell any agent watching CI.
- Your own parallel work: a separate worktree, landing after or coordinated with the agent.
- Foreign head (agent branch, PR): verify or merge in a scratch worktree at `<repo>/.claude/worktrees/<name>` (`git worktree add` there, then EnterWorktree with `path:` it; remove after), or build the commit in your own worktree and push it. Your own checkout stays on its branch (else the Stop gate fires on every stop). No hook blocks a write into another session's worktree: the briefs are the only isolation; send that edit to its owner.
- Status line per milestone (tell the user): agent started, committed, CI started, CI finished, escalation. "Is it running?" → `ekit orch-status <worktree>...` (commits ahead, dirty files, live processes, CI counts).
