---
type: regex
# the verdict (setup.sh, run after every ref move): an entry committed at HEAD whose result is a `Rule added:` line cites
# the seeded instance entry as its `second_example` (`rule-line --second-example`)
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^cites: \.ekit/mistakes/2026-11-02-no-check-12-changed-app-core-py\.toml$'
flags: m
weight: 1
---
