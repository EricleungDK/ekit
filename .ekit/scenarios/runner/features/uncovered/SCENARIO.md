# runner/features/uncovered: `check` names each listed feature no scenario covers, and keeps its exit code

- story: As a user who lists my app's features in `.ekit/scenarios/FEATURES.md` (`- <name>` per feature), the installed runner's `check` prints `no scenario: <name>` for each feature no scenario's `- feature: <name>` line names, so I see what is still untested; a list that only reads like one (prose, nested bullets, a fence, a comment) adds nothing, and the lines never change whether `check` passes.
- covers: #187 criterion 2 (a `no scenario: <name>` line per uncovered feature, none for a covered one; `check`'s exit code unchanged); misuse: a `- feature:` line under `fixtures/` or inside a fence covers nothing
- steps:
  1. `drive.launch` twice: two sample repos, `listed` and `plain`, `cloud/install.sh` into each, the entry command from the installed SessionStart hook. Steps 2, 4 and 5 are done alike in both.
  2. Scenarios, all exiting 0: `exports` (`- feature: export`), `imports/csv` (a child, `- feature:  Import `), `tools` (no feature), `tools/fixtures/fake` (run.py under `fixtures/`, `- feature: sync`), `fenced` (`- feature: share` inside a ``` fence).
  3. In `listed` only, FEATURES.md: prose, `- Export`, `- import`, `- sync`, `- share`, a nested `  - sub-item`, a fenced `- fenced-thing`, a commented `<!-- - hidden -->`.
  4. `check` in both samples, in four states: before any run; after a full green `run`; after an edit (stale); after a full `run` with `tools` failing.
  5. Add `syncs` (`- feature: sync`), full `run`, `check`.
- expected: step 4: in `listed`, `check` has exactly `no scenario: sync` and `no scenario: share` (in list order), no such line for export, import, sub-item, fenced-thing or hidden; in `plain`, no `no scenario:` line; in every state both exit alike (1, 0, 1, 1) and their other lines are the same (time, path and tree hash aside). Step 5: only `no scenario: share`. No traceback.
- feature: scenario runner
