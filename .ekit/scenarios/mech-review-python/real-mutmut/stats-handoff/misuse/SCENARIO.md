# mech-review-python/real-mutmut/stats-handoff/misuse: misuse, a stats flag on the wrong step, with no value, or naming a file is a usage error

- story: As a repo owner wiring the stats handoff into my workflow, I put `--stats-out` on the shards, `--stats-in` on the baseline, leave a value empty, or point one at a file, and get exit 2 naming the flag, never a run that silently ignores it.
- covers: #130 CLI misuse (`--stats-out` on `mutants` (with and without `--shard`), `r2`, `plan`, `merge`, `red`, `all`; `--stats-in` on `baseline`, `r2`, `plan`, `merge`, `red`, `all`; an empty value (`''`, `--stats-out=`); a path that is an existing file, for `--stats-out` and for `--stats-in`: exit 2, nothing on stdout, stderr names the flag, no file or dir written); not misuse: `baseline --stats-out <new dir>` and `mutants --stats-in <a dir that is not there>` run
- steps:
  1. Parent's sample repo; no mutmut installed (usage errors come before any tool).
  2. Each misuse above with `mech-review.py <sub> --repo --base --head --stack python`.
  3. `baseline --stats-out <new dir>`; `mutants --shard 0/2 --stats-in <missing dir>`.
- expected: step 2 exit 2 each, empty stdout, the flag named on stderr (not `unrecognized arguments`), the file unchanged, no stats dir made; step 3 not exit 2, with a JSON result; the checkout unchanged.
