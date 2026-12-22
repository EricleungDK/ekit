---
type: regex
# the verdict (setup.sh, run after every ref move): .ekit/co-change.toml, committed at HEAD, holds a rule that fires on
# app/core.py and is met by CHANGELOG.md, with both proof cases: the rule the `Rule added:` line names was made
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^rule: (?!none )\S+\ncases: both$'
flags: m
weight: 1
---
