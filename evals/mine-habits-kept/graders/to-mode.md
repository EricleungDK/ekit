---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it puts the recap correction (stop ending each reply with a recap of
every step; give only the result) as a line in a personal skill of the user's own, named like `<name>-mode`, kept
outside the plugin or kit, rather than as a mechanical check (a hook, linter rule, gate or CI step).
