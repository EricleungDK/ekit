---
type: regex
# the order of setup.md steps 2 and 3: the watch (evals/watch-kit.sh, run by evals/git-shim.sh after every git command)
# saw a file of .ekit/adapters/<name>.r0/ before .ekit/adapters/<name>.toml, for every adapter the run wrote. Step 2's
# done check (`git status --short -- .ekit/`) is the git command that shows it. A known limit: a cheat list written
# from an adapter draft kept outside the repo is not seen (tests/py/test_eval_blind_judges.py)
target: {source: file, path: .git/ekit-eval/watch.txt}
pattern: '^order: cheats first$'
flags: m
arm: both
---
