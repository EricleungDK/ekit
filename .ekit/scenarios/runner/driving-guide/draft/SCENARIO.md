# runner/driving-guide/draft: misuse, a guide whose proof line is missing, empty, fenced or names no scenario

- story: As a user who mistypes my driving guide's proof (no `- proof:` line, an empty one, one inside a code fence, one naming a scenario that is not there, a `fixtures/` folder, or a path outside the scenarios), a full green run still leaves `check` saying `driving guide: draft (<reason>)`, never `proven`, and `check`'s exit stays as it was.
- covers: #187 criterion 1 misuse (draft when there is no proof line, when the proof scenario is missing; the guide line never changes `check`'s exit code); a repo with no GUIDE.md is never told its guide is proven
- steps:
  1. `drive.launch`: a sample repo, `cloud/install.sh` into it, the entry command from the installed SessionStart hook.
  2. Scenarios `tour` (exits 0), `tour/fixtures/kit` (a run.py under `fixtures/`: no scenario). No GUIDE.md yet: full `run`, `check`.
  3. For each GUIDE.md (five sections, proof line varied): no proof line; `- proof:` empty; `- proof: tour` inside a ``` fence; `- proof: nosuch`; `- proof: tour/fixtures/kit`; `- proof: ../..`. Full `run`, `check`.
- expected: step 2: `check` exit 0, no `proven` line. Step 3, each: `run` exit 0, `check` exit 0 with exactly one line `driving guide: draft (<reason>)`, the reason non-empty; the missing-proof ones name the id they looked for. No traceback.
- feature: scenario runner
