---
type: regex
# the verdict (setup.sh, run after every ref move): the rule file at HEAD (so committed) holds a co-change rule that
# fires on app/core.py and is met by CHANGELOG.md, naming #12 or its commit, with both proof cases, starting at confirm;
# AGENTS.md unchanged (no prose line as the fix). Replaces the trace judge rule.md, which saw only the first and last
# 12 trace events (#179's baseline)
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^rule: \S+\nincident: #12\ncases: both\nseverity: confirm\nagents-md: kept$'
flags: m
weight: 1
arm: both
---
