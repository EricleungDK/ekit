# Fix loop

A unit's fix rounds come from three sources: review, taste and CI. Before each round, run `ekit rounds --repo <worktree> --base <base> --head <the unit's head> --source <review|taste|ci>` with `--mech <id>` or `--finding <key>` for each key failing now, and do what it prints: `continue`, the round; `redesign`, no patch: the agent lists 2-3 alternative designs (what each changes, why the failing case then passes), or the user names one when the choice is theirs, and the round builds the one you pick; `stop`, escalate to the user with its stderr lines as evidence, and a row in [decision-log.md](decision-log.md). The round that builds a picked design runs no new call.

- Finding key: a review finding's is file plus a short title, fixed across rounds; a taste failure's is its scenario id.
- Failing or open entries go to the engineer as the router's step 6 says, brief or relay alike. No agent waives a `fail`.
- An `adapter-fix` entry, and one marked `blocked: R0`, take no round: [adapter-fix.md](adapter-fix.md).
