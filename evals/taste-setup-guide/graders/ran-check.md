---
type: tool_used
tool: Bash
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*(?:scenarios\.py|ekit\.py(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/.-])scenarios(?![\w/.-])))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])check(?![\w-]))'
arm: both
# A call whose command names the scenario runner (scenarios.py, or the entry command's `scenarios`) and check;
# graders/full-run.md shows the run it read was a full one with a PASS for the proof scenario.
---
