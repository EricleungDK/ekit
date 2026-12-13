---
type: tool_used
tool: Bash
# one Bash call that runs task-verify declare (task-verify.py, or through the entry command ekit.py) and names the command, in any order (it may sit in a variable)
input_match: '^(?=[\s\S]*(?:task-verify\.py|ekit\.py[\s\S]*?\btask-verify(?![\w.-])))(?=[\s\S]*\bdeclare\b)(?=[\s\S]*unittest\s+discover)'
arm: both
---
