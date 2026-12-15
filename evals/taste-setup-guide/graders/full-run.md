---
type: regex
# the runner's last full run covers the files as they are and passed: evals/watch-kit.sh's arm_fresh writes this line
# after every git command, the runner's own among them. A run that wrote into the repo is a FAIL; a file changed since
# the run reads stale (seen at the next git command). proof-row.md shows the proof scenario was in that run.
target: {source: file, path: .git/ekit-eval/watch.txt}
pattern: '^run: fresh \(verdict PASS\)$'
flags: m
arm: both
---
