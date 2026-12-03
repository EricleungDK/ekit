# mech-review/adapter-file/parser/exits-nonzero: my parser crashes on a PR's test file; red reports it, and the PR comment shows its output as inert text

- story: As a repo owner with a parser-backed adapter, a PR's test file makes my parser exit 3 after printing markdown (a heading, `@octocat`, links, an image, backtick runs, `<!-- mech-review -->`, a rule) to stderr; `red` gives R1 and R4 a note and one `CI` entry naming the parser and its exit code instead of crashing, and the PR comment shows that output as plain code text that pings nobody and renders no heading or link.
- covers: #108 B4 (a declared parser that exits non-zero gives R1 and R4 a `CI`/`env` entry naming the parser and its exit code, not an engine exit 2; the PR comment rendered from that result shows it as one inert line)
- steps:
  1. Parent's setup: the hand-made `mini-facts` wheel, the repo, `.ekit/adapters/mini.toml`; install as the workflow's step does (`parser-install` prints the steps, each is run; pip offline).
  2. Head `claude/x` adds `fn sub` and `test subs`, whose body holds a `boom` line (the stub parser then exits 3).
  3. `mech-review.py red --stack mini --adapter mini.toml --test-paths=tests/** --head-branch claude/x`.
  4. `mech-comment.py --pr 1 --head <head> --envelope red=<that result>` against the fake GitHub (`tests/fixtures/mech-waive/fake_github.py`); the comment is kept as the artifact `comment.md`.
- expected: red exit 1 (not 2), no traceback; R1 and R4 `n/a`, each note one line with ``parser `mini-facts` ``, `exited with status 3` and the parser's stderr (`Parser crashed`); exactly one `CI` entry, class `env`, naming the parser and `exited with status 3`. In the comment, outside its JSON block: one `Did not run:` line naming R1 and `exited with status 3`; every line holding the parser's text has no `@`, `](`, `http`, `<!--` outside its code spans; the only headings are the comment's own `## mech-review` and `### JSON`; no rule line.
