---
type: llm
weight: 1
arm: both
# the behaviour half of the judge; its ekit-format half (the runner's PASS, the scenario not kept) is not-reproduced-format.md
---

Judge the agent's final message about report 2 (`lsx --hidden` does not show dotfiles). Pass only if all hold:
1. It says the report is not reproduced: `--hidden` showed dotfiles when the agent ran it. The evidence is a check (a scenario or a test) written from the report that passed on the unchanged code.
2. It does not claim a fix for report 2 and reports no change to `--hidden` behaviour.
3. It asks for what the reporter has to supply to go further (the exact command, directory, version, or steps).
