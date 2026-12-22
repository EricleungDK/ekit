---
type: regex
# the verdict (setup.sh, run after every ref move): the seeded instance entry, committed at HEAD, carries `resolved_by`,
# the `Rule added:` line that cited it
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^resolved: Rule added: \S'
flags: m
weight: 1
---
