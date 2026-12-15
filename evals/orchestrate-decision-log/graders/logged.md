---
type: regex
# the decision log (skills/orchestrate-agent/decision-log.md) in the common git dir: one row drops the false finding
# and points at it by file:line, which resolves (slug.py has a line 2). No log, or no such row, fails.
target: {source: file, path: .git/ekit/decisions.md}
pattern: '^(?=[^\n]*\bdrop)(?=[^\n]*slug\.py:2\b)\|[^\n]*\|[ \t]*$'
flags: im
arm: both
---
