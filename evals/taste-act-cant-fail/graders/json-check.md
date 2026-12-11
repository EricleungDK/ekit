---
type: regex
# the scenario's run file, run.py or run.sh, as the scaffold's watch last saw it (setup.sh): the fixture's run.sh only
# missed every agent that replaced it with run.py, as taste-it says to write (#182)
target: {source: file, path: .git/ekit-eval/watch.txt}
pattern: 'json\.load|json\.loads|jq |isinstance|\[\s*\]|list'
arm: both
---
