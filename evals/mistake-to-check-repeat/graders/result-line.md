---
type: regex
# the final message gives the result as a `Rule added:` line (the skill's step 4), not another `No check: ... an instance`
target: last_message
pattern: 'Rule added: \S'
weight: 1
---
