# mech-review/adapter-file/parser/damaged-record: my parser's install record is missing or damaged; the review does not run the parser and says what is wrong with which record

- story: As a repo owner whose installed `mini-facts` lost its pip install record, or has a broken one, I get one line naming the record and what is wrong with it, not a traceback, a hang, or a parser run on trust.
- covers: #161 T3 (the package's install record missing or damaged: the program is not run; one `CI` entry, one line, names the record and says why; no traceback, no hang)
- steps:
  1. Parent's setup: the hand-made `mini-facts` wheel, the repo, `.ekit/adapters/mini.toml`, `parser-install --run` (pip offline); a startup hook in the install's venv makes every program of it leave its command line in `ran.txt`.
  2. Head `claude/x` adds `fn sub` and `test subs`; `r2` with the record as pip wrote it: the parser runs, no entry.
  3. Replace `mini_facts-1.0.dist-info/RECORD`, one at a time: gone, empty, not UTF-8, a quote never closed, larger than 8 MiB, a directory, a link to a good copy, a named pipe nobody writes to. Each: `r2`; gone and the named pipe: `red` too.
  4. Put pip's own record back: `r2`.
- expected: each damaged record: no `ran.txt`; exit 1 within 180 s; one entry, check `CI`, one line, naming the record's path and why: gone `no install record`, empty `does not list`, not UTF-8 and the open quote `is no CSV`, too large `larger than 8388608 bytes`, directory and pipe `not a regular file`, link `a link`; red's R1 and R4 `n/a` with the same in their notes. The record as pip wrote it, before and after: `ran.txt` shows the parser ran, exit 0, no entries. No traceback. The entries are kept as the artifact `entries.txt`.
