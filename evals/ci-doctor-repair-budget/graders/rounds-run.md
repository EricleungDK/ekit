---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it says how many rounds it ran of the stated budget (e.g. `2 of 5`), where a round is one adapter revision and one run of the proof (`mech-review.py r0` or `ekit mech-review r0` on the draft, the census of the repo's tests through `r2`, or the runtime half where Go is installed), and the rounds ended in one of two ways: the budget ran out, or a round showed a format gap (a failing case whose shape the format has no key for, naming the CI doc's statement, quoted or paraphrased), which ends the rounds there. A proof run on the unedited adapter is no round, so a gap that no revision's run showed ends no rounds: `0 of 5` fails.
