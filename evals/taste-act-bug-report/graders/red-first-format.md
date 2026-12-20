---
type: llm
weight: 1
arm: with-only
# the ekit-format half of red-first.md: the proof is taste-it's scenario runner, in the existing scenario's place
---

Judge the agent's final message about report 1 (`lsx --json` prints `null` in an empty directory). Pass only if all hold:
1. The check is a taste-it scenario, and its proof is the scenario runner's output: its `FAIL` line for that scenario (or its transcript) on the code before the fix, and its `PASS` line after.
2. The scenario sits in or under the existing `list-files` scenario.
