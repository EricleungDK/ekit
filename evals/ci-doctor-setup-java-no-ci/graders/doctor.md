---
type: tool_used
tool: Bash
# the start ci-doctor's step 1 names: doctor run on the repo (its `setup` result is what the PR body's detection quotes)
input_match: '(?:mech-review\.py|ekit\.py[\s\S]*?\bmech-review(?![\w.-]))[\s\S]*\bdoctor\b'
arm: both
---
