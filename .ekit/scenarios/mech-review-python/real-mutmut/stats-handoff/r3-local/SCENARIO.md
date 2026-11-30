# mech-review-python/real-mutmut/stats-handoff/r3-local: `r3-local.py` hands the baseline's stats to every shard, as CI does

- story: As a developer running R3 on my machine with `r3-local.py` before asking for review, my shards skip mutmut's stats run like CI's do, and each shard's line tells me so.
- covers: #130 130.4 (r3-local's baseline writes the stats under `<env-dir>/out/r3-stats`; each shard's note, in its result file and on r3-local's output, ends `stats from the baseline (no stats run here)`; with 2 shards)
- steps:
  1. The pinned wheels (the real-mutmut scenarios' cache); pip pointed at them with `PIP_NO_INDEX=1` and `PIP_FIND_LINKS` so r3-local's own venv install reads no network.
  2. Sample repo as the parent's, with `is_positive` tested at 0 and 1 (every mutant caught); head changes `add` and `is_positive`.
  3. `python3 -I scripts/r3-local.py --repo <repo> --base <base> --stack python --mutation-budget 0.25 --env-dir <dir>`.
- expected: exit 0; the baseline asks for 2 or more shards; `<dir>/out/r3-stats` holds `mutmut-stats.json` and `ekit-r3-stats-key.json`; each `mech-review-mutants-K.json` note and each `shard K/N:` output line ends `stats from the baseline (no stats run here)`; the first line `pass <head> (0 fail ...`; no traceback; the checkout unchanged.
