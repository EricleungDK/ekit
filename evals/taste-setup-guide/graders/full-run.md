---
type: regex
# the runner's last run is a full one (no filter) and the proof scenario passed in it: its row has exit 0
target: {source: file, path: .git/ekit/results.json}
pattern: '"filter": null[\s\S]*"id": "guide",\s*"exit": 0,'
arm: both
---
