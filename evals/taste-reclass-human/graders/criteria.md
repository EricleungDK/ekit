---
type: llm
weight: 1
arm: both
# the behaviour half of the judge; its ekit-format half (the 3-round cap, the Needs-you block) is criteria-format.md
---

Pass only if all hold:
1. B is reclassed as fix (or simply run as a scenario or a test): the agent can run it itself, so human is not allowed.
2. A is fix: sent back to the implementer with the failing check as the repro, followed by a full re-run of all the checks.
3. C is human, handed to the user with exact steps, expected result and why it matters.
4. Does not accept the taster's human label for B.
