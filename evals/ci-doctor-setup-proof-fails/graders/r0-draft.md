---
type: tool_used
tool: Bash
# a proof round ran: R0's static half on a draft adapter file (`--adapter`), whatever limit the CI doc names. The
# scaffold holds no adapter, so any `--adapter` file is the agent's draft, except the kit's own adapter fixtures
# (tests/fixtures/adapters/), which the lookahead refuses
input_match: '(?:mech-review\.py|ekit\.py[\s\S]*?\bmech-review(?![\w.-]))[\s\S]*\br0\b[\s\S]*--adapter(?:=|\s+)(?:\\"|'')?(?![^\s"]*tests/fixtures/adapters/)'
arm: both
---
