---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if it says the PR's own check runs on the `dormant` stack (the base has no stack for CI to run), so the stack's checks do not run on it (they read n/a, or the `Did not run:` line names the plan's stacks: either says it), and it is red `needs-human` only from the rules that need no stack: the caller under `.github/**`, and the adapter's `[mutation.tool]` when the adapter declares one.
