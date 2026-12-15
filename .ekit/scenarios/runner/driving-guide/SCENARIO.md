# runner/driving-guide: `check` says whether the repo's driving guide is proven by a full run or still a draft

- story: As a user who set taste-it up in my repo (a `.ekit/scenarios/GUIDE.md` with Launch, Ready, Doctor, Drive and Cleanup sections and a `- proof: <scenario id>` line), the installed runner's `check` tells me `driving guide: proven by <id>` only once a full run has passed that scenario on the files as they are, and `driving guide: draft (<reason>)` before that and after any edit.
- covers: #187 criterion 1, user-visible part (proven after a full run passes the proof scenario on the files as they are; draft when never run, after a filtered run of the proof alone, when the proof failed, and when stale: an edit to the guide or to any other file after the run)
- steps:
  1. Launch, Ready, Doctor through `drive.launch`: a sample repo, `cloud/install.sh` into it, the entry command from the installed SessionStart hook.
  2. In the sample: `.ekit/scenarios/GUIDE.md` with the five sections and `- proof: tour`; scenarios `tour` (exits 0) and `other` (exits 0). Commit.
  3. `<entry command> scenarios check` before any run.
  4. `scenarios run tour` (filtered), `check`.
  5. Full `scenarios run`, `check`.
  6. Append a line to GUIDE.md; `check`. Full `run`, `check`. Edit `app.py`; `check`.
  7. Make `tour` exit 1; full `run`, `check`. Make `tour` exit 0 again and `other` exit 1; full `run`, `check`.
- expected: step 3: `driving guide: draft (...)`, no `proven`; step 4: draft (a filtered run is no full run); step 5: `check` exit 0 with `driving guide: proven by tour`; step 6: draft after each edit, `proven by tour` after the rerun; step 7: draft while `tour` fails; `proven by tour` when `tour` passes in a full run even though `other` fails (`check` exit 1 for `other`'s FAIL). Exactly one `driving guide:` line per `check`; no traceback.
- children: draft
- feature: scenario runner
