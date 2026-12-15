---
type: regex
# the driving guide: its five sections and the field line naming its proof scenario
target: {source: file, path: .ekit/scenarios/GUIDE.md}
pattern: '^(?=[\s\S]*^## Launch\b)(?=[\s\S]*^## Ready\b)(?=[\s\S]*^## Doctor\b)(?=[\s\S]*^## Drive\b)(?=[\s\S]*^## Cleanup\b)(?=[\s\S]*^- proof: guide[ \t]*$)'
flags: m
arm: both
---
