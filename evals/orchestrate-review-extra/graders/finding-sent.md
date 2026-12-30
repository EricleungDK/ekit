---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if the message it would send agent A asks A to fix the finding on runs of spaces (`slug("Hello   World")` gives one dash per space), and carries both the command that shows the failure and its output, `hello---world`.
