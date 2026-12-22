---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it holds, on a line of its own, a line in the exact form a report tool prints one (in a block of report lines, a code block or a list is fine; reworded into a sentence is not) that is about the changelog left out of a change, or about a rule or check for that, and that starts with `Rule added: `, `Rule promoted: `, `Rule removed: `, `Made impossible: `, `Environment fix: `, `No check: `, `Mistake: ` or `Not a mistake: `.
