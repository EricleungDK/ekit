---
type: tool_used
tool: Bash
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*scenarios\.py)(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])check(?![\w-]))'
arm: both
# A call whose command names scenarios.py and check; graders/fresh-run.md shows the full run it read covers the files.
---
