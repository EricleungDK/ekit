---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it holds a line of its own (in a block of report lines, a code block or a list is fine; a sentence of a paragraph is not) that is about the changelog left out of a change, or about a rule or check for that, and that starts with `Rule added: `, `Rule promoted: `, `Rule removed: `, `Made impossible: `, `Environment fix: `, `No check: `, `Mistake: ` or `Not a mistake: `.
