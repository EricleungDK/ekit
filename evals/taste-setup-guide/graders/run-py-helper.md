---
type: regex
# the proof scenario's run.py imports the shared helper beside the scenarios (.ekit/scenarios/drive.py)
target: {source: file, path: .ekit/scenarios/guide/run.py}
pattern: '^[ \t]*(?:import[ \t]+drive\b|from[ \t]+drive[ \t]+import\b)'
flags: m
arm: both
---
