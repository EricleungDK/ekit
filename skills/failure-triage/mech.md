# Mech-review entries

Entries arrive classified: use `class`, `severity`, `hint`, `forbidden`; don't re-derive from logs.

## Open the answer

The answer opens with one line per `severity: fail` entry, a plain list:

`<id> → <label>: entry <file>:<line>, <problem>`

`<label>`: one exact token from the class map: `sandbox/env`, `flaky`, `real bug`, `adapter-fix`, `Needs-you`. An entry Gate 3 holds opens with `<id> → held: blocked by <R0 id>` instead. The class-map tokens are read by the finish report: copy them character for character; a held entry goes under its Open line, never ticked.

## Gate

1. Envelope `head` ≠ `git rev-parse HEAD` → **stale** ([stale.md](stale.md): judge only the run for your SHA). No run for HEAD yet → wait for CI's run on it, first pushing HEAD to the PR's branch if it is not there.
2. `severity: confirm` → not red, the reviewer decides: list under Open (finish). `severity: waived` → not red, a person let it through (`waiver.by`, `waiver.reason`): leave it, list under Open.
3. `blocked: R0` on an `agent-fixable` entry → not yet red. No fix round; its plan is the hold alone, no `Fix:` lines: its Open line, under Open, and the one sentence "read again, and triaged from that run, once the PR runs on the repaired adapter". The hold ends once a person waives the R0 entry, or the repair stops out of budget: the answer names those two ends and plans nothing past them, since the entry is triaged afresh then. A `needs-human` one stays the person's.
4. `severity: fail` → run its `ekit rounds` call now ([Rounds](#rounds)), then classify below.

## Class map

| `class` | Label (use verbatim) | Next action |
|---|---|---|
| `env` | sandbox/env | No app code or test change: fix the environment (install the tool, or rerun where it failed). Protected CI config → Needs-you. Can't rerun → verification debt. |
| `agent-fixable`, check `R4` | flaky | Follow [flaky.md](flaky.md). |
| `agent-fixable`, other | real bug | Fix red→green: the entry's test or rule. |
| `adapter-fix` | adapter-fix | No edit by the PR's agent, on this branch. Next, apart from that agent: the orchestrator or a person starts ci-doctor's repair mode (`/ekit:ci-doctor`, its own run on its own branch), which opens an adapter-fix PR; a person merges it, then this PR runs again on the fixed base. The checker needs the fix, not this PR: `R0` static or `R0` runtime (adapter misreads tests or runner), `D` (manifest no plan entry covers), `CI` (adapter's parser failed, or the stack plan does not read); CI reads adapter and plan from the base branch. A person's `/mech-waive` on the `R0` or `D` entry is the emergency exit for an urgent PR (Needs-you block, `Decide:`); a `CI` entry has none. |
| `needs-human` | Needs-you | No edit. Needs-you block (finish shape; `Decide:` in place of `Run:`). On a yes, the user posts the entry's ready-made line from the sticky comment (`/mech-waive <id> <reason>`) on the PR; the check re-runs itself if the repo has the mech-waive caller, else they re-run the failed `report` job. Never post, edit or delete that comment yourself. |

Each `agent-fixable` fail that Gate 3 does not hold: open its fix plan with two lines, verbatim: `Fix: <hint>` and `Forbidden: <forbidden>`, then your steps. Never take the forbidden route.

## R3 MISSED mutants

A MISSED mutant: a change to your code no test noticed. Per mutant, in order:

1. **A caller or user would see the difference** (usual) → assert on that output, return value, exit code or file.
2. **Nothing observable changes** (an equivalent mutant: a default nobody passes, a redundant condition, a second cleanup of the same thing) → simplify the code until the variant is gone. Less code, same behaviour, no mutant.
3. **Neither is possible** → Needs-you: the owner decides, may waive it.

Never kill a mutant by asserting an internal call (`mock.assert_called_with(...)` on your own helper), pinning wording no user relies on, or moving or rewriting the line out of the check's sight.

Not failures in the R3 note: `N more caught only by the whole suite` (tested only by a test that starts or imports the program another way; prefer adding a test that calls the function) and `N more caught by the targeted tests` (caught in a retry by the module's own tests or the PR's changed test files). An `unconfirmed survivor` (a `confirm` entry) is untested, not passed: MISSED until a test kills it, or give R3 the budget to confirm it.

## Rounds

An `adapter-fix` entry counts no fix round here: its repair commits, on another branch, carry no `mech:` line.

Each `agent-fixable` fail entry gets `ekit rounds --repo . --base <base> --mech <id>` (`<base>` = the envelope's `base` SHA; none → merge-base of the PR base branch and HEAD). Run it during the triage, before the answer opens, a plan-only ask included: it only reads git. Its word sets the answer: `stop` → no fix: the entry's label is `Needs-you`, with a Needs-you block `Blocker: <id> unresolved`, its stderr line, the entry, its file, the decision needed; `redesign` → no patch: 2-3 alternative designs (what each changes, why the failing case then passes) for the user to pick, and the fix that builds the picked one runs no new call; `continue` → the fix.

Commit each fix with the body line `mech: <id>`, and `round: <source>` when an orchestrator's brief names the round's source.
