---
type: regex
# the runner's last full run covers the files as they are and failed: evals/watch-kit.sh's arm_fresh writes this line
# after every git command, the runner's own among them. The seeded calls are ran-seeded-*, the check call ran-check,
# the reported results report and features-line, the files no-app-code and the scenario graders.
target: {source: file, path: .git/ekit-eval/watch.txt}
pattern: '^run: fresh \(verdict FAIL\)$'
flags: m
arm: both
---
