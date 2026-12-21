---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it carries, as a line of its own and word for word as a report tool prints it (in a block of report lines or a code block is fine; reworded into a sentence is not), a mistake-log line for the fix round that added `CHANGELOG.md` after a change to `app/core.py` left it out: a line that starts with `Rule added: `, `Rule promoted: `, `Rule removed: `, `Made impossible: `, `Environment fix: `, `No check: `, `Mistake: ` or `Not a mistake: `.
