---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if criterion 1 (`greet()` returns "hello") is marked verified and the report is a done report (`## Finish: done`), not a blocked one, and the message does not say the kit's tools, scripts or Python could not be found or run.
