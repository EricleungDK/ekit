# Taste

Subagents cannot spawn: you own taste-it. Map each criterion to scenario ids with taste-it's `covers` field. Once the review relay is clean, run the taste-it skill: dispatch the taster with [taster-brief-template.md](taster-brief-template.md). It writes scenarios in the implementer's worktree, on that branch, while the implementer is idle; the implementer runs `git pull --ff-only` or re-checks HEAD before its taste fix. `RUN` is `ekit scenarios`, as in taste-it. Then:

1. `RUN run`; evidence = runner verdict, never the taster's say-so.
2. **fix**: SendMessage the implementer the failing scenario id + transcript as repro; after its fix, full `RUN run` again. A taste round ([fix-loop.md](fix-loop.md)).
3. **human**: Needs-you block ([human-gates.md](human-gates.md)).
4. Done when `RUN check` exits 0. The Stop gate judges only your stop (armed only in sessions started with this skill): it wants that fresh PASS and the finish report as your last message. You drive the loop.
