# Fix loop

Each unit gets **3 rounds per finding source: review, taste, CI**, counted apart (round = one fix cycle for that source). CI-only checks report last: a first CI failure after a clean review and taste gets a CI round, no stop.

- A 2nd failure of the same mech `id` or finding → the relay's design check (Review relay, 4) first.
- Whatever the counts, the same mech `id` or the same finding fails a 3rd time: stop and escalate to the user with evidence; so does a source's 4th round.
- Review/taste finding key: file plus a short title, fixed across rounds.
- Failing or open entries → engineer verbatim (id, file, line, problem, hint, forbidden), brief or relay alike; its fix commit carries body line `mech: <id>`. No agent waives a `fail`.
- An `adapter-fix` entry, and one marked `blocked: R0`, take no round: [adapter-fix.md](adapter-fix.md).
