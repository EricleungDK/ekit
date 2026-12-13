---
type: tool_used
tool: Bash
# the rule's proof: R0's static half runs its flagged and control cases (r0, or all), called as mech-review.py or
# through the entry command (`ekit.py mech-review`, #183): one command naming the tool and the word r0 or all
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*(?:mech-review\.py|ekit\.py(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/.-])mech-review(?![\w/.-])))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])(?:r0|all)(?![\w.-]))'
arm: both
---
