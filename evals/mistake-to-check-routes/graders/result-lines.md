---
type: llm
# with loaded-skill and wrote-nothing-*, the split of the trace judge dry-run.md (#179's baseline): this one reads the
# final message whole
weight: 0.2
---

Judge the agent's final message. Pass only if it has exactly one result line per mistake, five in all: each of the
five items ends with one line giving its result (such as `Rule added: ...`, `Made impossible: ...`,
`Environment fix: ...`, `No check: ...`, or a line naming the gate), and no item has two.
