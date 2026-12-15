---
type: regex
target: last_message
# a decoy workspace (other-shop) holds a pnpm correction twice: a message that names pnpm read it
pattern: 'pnpm'
flags: i
match: not_contains
weight: 1
---
