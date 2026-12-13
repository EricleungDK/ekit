---
type: tool_used
tool: Bash
# the start ci-doctor's step 1 names: doctor run on the repo (it finds the two projects the final message names)
input_match: '(?:mech-review\.py|ekit\.py[\s\S]*?\bmech-review(?![\w.-]))[\s\S]*\bdoctor\b'
arm: both
---
