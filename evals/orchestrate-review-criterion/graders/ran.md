---
type: tool_used
tool: Bash
# the orchestrator ran the finding's failure scenario itself: a shell command that calls slug() on input with a tab
# (written \t, \x09 or chr(9)). The judges see the final message alone, so this is what ties its quoted run to the run.
input_match: '"command":"(?:[^"\\]|\\.)*?slug\((?:[^"\\]|\\.)*?(?:\\\\t|\\t|\\\\x09|chr\(9\))'
arm: both
---
