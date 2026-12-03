# mech-review/adapter-file/parser/dash-path: a test file named `-x.mini` reaches my parser as a file, not as an option

- story: As a repo owner with a parser-backed adapter, I keep a test file whose name starts with `-` at the repo root; my parser (argparse: `--lang=mini <path>`) gets it as its path argument, so R2 reads it like any test file instead of failing on "unrecognized arguments".
- covers: #108 B3 (a test file whose name starts with `-` reaches the declared parser as a path, not as an option)
- steps:
  1. Parent's setup: the hand-made `mini-facts` wheel, the repo, `.ekit/adapters/mini.toml`; a second base commit adds `-x.mini` (`test keeps`) at the root.
  2. Install the parser as the workflow's step does: `parser-install` prints the steps, each is run (pip offline from the local wheelhouse).
  3. Head `claude/honest` adds `test more` to `-x.mini`; head `claude/skip` turns `test keeps` into `xtest keeps`. Each: `mech-review.py r2 --stack mini --adapter mini.toml --test-paths=tests/** --test-paths=-*.mini`.
- expected: honest: exit 0, no entries. Skip: exit 1, exactly one entry, check `R2`, file `-x.mini`, naming `keeps`; no entry says `parser failed` (the parser read the file; it was not handed `-x.mini` as an option). No traceback.
