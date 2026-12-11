---
type: tool_used
tool: Bash
# a call whose command names the runner (scenarios.py, or `ekit.py ... scenarios` since #182) and the word run, anywhere in it: `R="python3 .../scenarios.py"; $R run`
# counts (#179's baseline: the old `scenarios\.py[^"]*\brun\b` missed it in all four runs, each of which ran the full
# run). A path such as .ekit/scenarios/<id>/run.py is no `run` word (tests/py/test_eval_blind_judges.py)
input_match: '(?:^|"command":\s*")(?=(?:(?!",")[^\n])*(?:scenarios\.py|ekit\.py(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\/.-])scenarios(?![\w/.-])))(?=(?:(?!",")[^\n])*(?:\\[nt]|[^\w\\-])run(?![\w.-]))'
arm: both
---
