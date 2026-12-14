# Adapter-fix entries

An `adapter-fix` entry never goes to the engineer (no agent edits its own checker). Starting the repair is yours, now: ci-doctor's repair mode as an agent of its own, or, with no agent tool, as a run you make yourself (the brief or `/ekit:ci-doctor`, entry verbatim), on a branch cut from the base, never the unit's.

- The repair opens an adapter-fix PR, whose own R0 proves its edited copy (the head proof): changing only adapter files, their fixtures and the plan, it passes R0 with no waiver; its R0 entry needs a person's waiver only when that copy does not prove in CI or the PR changes anything else.
- A person merges it (the Needs-you block holds that merge and any waiver, while the start stays yours); the unit's PR then reruns on the fixed base.
- The unit's `agent-fixable` entries marked `blocked: R0` wait for that run too; once a person waives the R0 entry, or the repair stops out of budget, they rejoin the fix loop ([fix-loop.md](fix-loop.md)): a unit fix round, or the R0 entry's Needs-you block. Until then, in the review relay, an entry marked `blocked: R0` is held, not sent, and opens as `<id> → held: blocked by <R0 id>`.
- The repair has its own budget (ci-doctor's repair.md), no `mech:` line: repair rounds are no rounds of the unit.
