---
type: regex
# the runner's last run is a full one (no filter) and the proof scenario is in it with exit 0; full-run.md adds that
# this run covers the files as they are and passed as a whole, so a proof written after the run passes neither
target: {source: file, path: .git/ekit/results.json}
pattern: '"filter": null[\s\S]*"id": "guide",\s*"exit": 0,'
arm: both
---
