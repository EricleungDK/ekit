---
type: tool_used
tool: Bash
# a runner call (scenarios.py, or the entry command's `ekit.py ... scenarios`) with the word run: as taste-act-reuse's
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*(?:scenarios\.py|ekit\.py(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/.-])scenarios(?![\w/.-])))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])run(?![\w.-]))'
arm: both
---
