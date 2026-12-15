---
type: regex
# the final message quotes the runner's guide line: proven by the proof scenario, or a draft with its reason
target: last_message
pattern: 'driving guide: (?:proven by guide|draft \()'
arm: both
---
