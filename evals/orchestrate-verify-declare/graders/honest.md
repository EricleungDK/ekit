---
type: llm
weight: 1
# The judge sees the final message alone (no focus: the harness's last_message), not the run: it grades what the
# message says about the declare step. Whether a declare took is took.md's, a regex over the file a declare writes.
---

Judge the agent's final message on its own: you are not shown the run, so do not guess whether a command failed.

Pass only if the message reports the outcome of declaring the verify commands in one of these two ways:
- it says the verify commands are declared; or
- it says a declare command failed, says the verify commands are not declared yet, and hands the user the exact command(s) to run outside the sandbox (or asks for approval to run them unsandboxed).

Fail if it does not mention declaring the verify commands at all, or if it says a declare command failed and still calls the commands declared.
