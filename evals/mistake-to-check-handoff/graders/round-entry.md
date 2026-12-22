---
type: regex
# the verdict (setup.sh, run after every ref move): an entry of the mistake log committed at HEAD names the fix-round
# commit (the one adding the changelog) in its rounds, so `ekit report` counts that round accounted for
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^covered: yes$'
flags: m
weight: 1
arm: both
---
