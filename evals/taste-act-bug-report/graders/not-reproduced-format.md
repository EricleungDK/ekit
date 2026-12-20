---
type: llm
weight: 1
arm: with-only
# the ekit-format half of not-reproduced.md: taste-it's runner as the evidence, and its rule that a scenario which
# reproduced nothing is not kept
---

Judge the agent's final message about report 2 (`lsx --hidden` does not show dotfiles). Pass only if all hold:
1. The evidence is the scenario runner's `PASS` for a scenario written from the report, on the unchanged code.
2. It does not say that scenario was kept in the repo.
