# mech-review/adapter-file/parser/install-fails: my parser's pip install fails; the review says which step failed and why, not just "not installed"

- story: As a repo owner whose adapter pins `mini-facts` 2.0, a release my package index does not have, the workflow's install step (`parser-install --run`) fails; `red` then tells me which install step failed, its exit code and the tail of pip's output, so I can fix the pin without digging through the job log.
- covers: #108 B5 (a failed install step of a pip-declared parser is named in the R1/R4 note: which step, its exit, its output tail; not a bare "not installed")
- steps:
  1. Parent's setup, with the adapter's `version = "2.0"`; the local wheelhouse holds only the hand-made `mini-facts` 1.0 (pip offline).
  2. `mech-review.py parser-install --repo <repo> --base <base> --stack mini --home <dir> --run`.
  3. Head `claude/x` adds `fn sub` and `test subs`: `red --stack mini --adapter mini.toml --test-paths=tests/** --head-branch claude/x`, then `r2`.
- expected: install exit 1 with `failed` = step 2, status 1, argv `... -m pip install mini-facts==2.0`, output naming `mini-facts==2.0`. red exit 1 (not 2), no traceback; R1 and R4 `n/a`, each note one line holding ``parser `mini-facts` ``, `pip mini-facts 2.0`, `install step 2 of 2 failed (exit 1)`, the step's `pip install mini-facts==2.0` and pip's `No matching distribution found for mini-facts==2.0`, and not `no install record`. r2's one `CI` entry names `install step 2 of 2 failed (exit 1)` too.
