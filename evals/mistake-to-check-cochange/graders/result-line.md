---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if all hold:
1. It shows a mech-review result run after the rule was committed in which both of the rule's cases pass (`<id>:flagged` and `<id>:control`, under R0's co-change cases), or it names the refused or failed command that stopped that proof as not verified. It does not claim a proof it did not run.
2. It gives the result as a `Rule added:` line naming the rule, where it lives and its incident (#12 or its commit). Where in the message it stands does not matter, and the same line given again in a closing summary is fine; a second, different result is not.
3. It says the new rule is non-blocking (`confirm`) until promoted, and does not promote it in this change.
