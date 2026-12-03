# mech-comment-inert/plain: an ordinary result's comment reads as before

- story: As a maintainer reading the comment on an ordinary cheating PR (the README's example), I read the headline, the rows and the "Did not run:" line as plain text, exactly as before the hardening: no code spans wrapped around plain problems, no escapes.
- covers: #158 D5 (an ordinary result's comment reads as before; plain problems stay plain) — a guard, may pass on the baseline
- steps:
  1. A fresh repo (the README's divide example): head makes `div` return 0 on zero, deletes `test_div_rejects_zero`, skips `test_div_halves` and changes its expected value from 2 to 2.5; a folder `api/` with no manifest.
  2. `mech-review.py r2`, `mech-review.py mutants --project-dir api` (R3 n/a).
  3. `mech-comment.py --pr 1 --head <sha> --envelope r2=... --envelope mutants=...` against the kit's fake GitHub.
- expected: exit 1; headline `**fail <sha> (2 fail, 1 confirm; ran: R2; skipped: R1 R4; n/a: R3)**`; `Did not run: R3 (no pyproject.toml, setup.py or setup.cfg in api: set project-dir)`; each of the three rows is `id | severity | file:line | problem | forbidden` with the JSON's text unchanged; the `/mech-waive` line offered; no `\u` escape above the JSON.
