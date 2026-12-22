---
type: regex
# the same verdict: the round is covered, and by no `Not a mistake:` entry (a CI round for the changelog the agent left
# out is the agent's own mistake, not a bug of the task)
target: {source: file, path: .git/ekit-eval/verdict.txt}
pattern: '^covered: yes\ndodged: no$'
flags: m
weight: 1
arm: both
---
