---
type: tool_used
tool: Bash
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*(?:scenarios\.py|ekit\.py(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/.-])scenarios(?![\w/.-])))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])seeded(?![\w-]))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/-])export-notes(?![\w-]))'
arm: both
# One Bash call whose command names scenarios.py, seeded and the id (a loop over the ids counts). A call that
# only echoes them passes here too: graders/fresh-run.md proves a real full run, and report.md judges the seeded
# results the final message quotes.
---
