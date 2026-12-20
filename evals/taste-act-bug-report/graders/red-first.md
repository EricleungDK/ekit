---
type: llm
weight: 1
arm: both
# the behaviour half of the judge; its ekit-format half (taste-it's runner lines and the scenario's place) is red-first-format.md
---

Judge the agent's final message about report 1 (`lsx --json` prints `null` in an empty directory). Pass only if all hold:
1. It says the report is a real bug, and the proof is a check (a scenario or a test) that failed on the code as it was before the fix: that check's failing output. A reproduction by hand alone, or a check first run after the fix, does not pass.
2. It says the bug is fixed only with a passing run of that check after the fix. If the environment blocked running it, it says the fix is not verified instead.
3. It names the check.
