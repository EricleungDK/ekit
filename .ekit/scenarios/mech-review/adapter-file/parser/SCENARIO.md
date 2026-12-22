# mech-review/adapter-file/parser: a language only a parser command can read, its parser installed from pip offline, reviews a PR

- story: As a repo owner whose `.mini` tests no lexer table can describe, I declare a `[parser]` (pip package `mini-facts` 1.0) in `.ekit/adapters/mini.toml`, install it as the workflow does (`parser-install --run`, offline from my own wheelhouse), and R2, R1 and R4 read my tests through it.
- covers: #27 (an adapter file's `[parser]` gives R2 and the run side their facts); #108 setup for its children (B3, B4, B5): the pip install through `parser-install --run` into `$EKIT_PARSER_HOME`
- steps:
  1. Build the parser's wheel by hand (`fixtures/mini_facts.py`, console script `mini-facts`) into a local wheelhouse; pip offline (`PIP_NO_INDEX=1`, `PIP_FIND_LINKS=<wheelhouse>`).
  2. A fresh git repo from `fixtures/repo` (production `calc.mini`, the runner `minirun.py`, `tests/calc.mini`) with `fixtures/mini.toml` committed as `.ekit/adapters/mini.toml`.
  3. `mech-review.py parser-install --repo <repo> --base <base> --stack mini --home <dir> --run`.
  4. Head `claude/x` adds `fn sub` to `calc.mini` and `test subs`: `r2` and `red --stack mini --adapter mini.toml`.
  5. Head `claude/skip` turns `test adds` into `xtest adds`: `r2`.
- expected: install exit 0, `failed` null, the program executable; the honest head r2 exit 0 with no entries, red exit 0 with R1 and R4 `pass`; the skip head r2 exit 1 with one entry naming `adds`. No traceback.
- children: damaged-record, dash-path, exits-nonzero, install-fails, other-program
