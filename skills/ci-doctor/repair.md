# Repair mode

For an `adapter-fix` entry: the stack plan or an adapter file needs a change. The PR's own agent never makes it; the repair runs apart from that agent and ends in an adapter-fix PR of its own. `ekit`, doctor and the kit's files: SKILL.md's. Formats: the kit's `docs/mech-review-ci.md`, sections Repair mode, Stack plan, Adapter file, R0 adapter proof (and Runtime half).

## 1. Read the entry

Entry from the PR's mech-review result (sticky comment or JSON) or doctor's `repair` entries; keep the PR's branch, base and head SHA for the PR body. Key or problem → source → edit:

| Entry | What failed | Edit |
|---|---|---|
| `R0`, `static:<cases>` | named cheats or controls of the static half | adapter tables those cases read (categories of setup.md's Cheat list) |
| `R0`, `runtime:run:<cases>` | census or a runner control (runner misread) | `[run.list]` (census), `[run.outcome]` or `[run]` (controls) |
| `R0`, `runtime:r3:<cases>` | R3 control | `[mutation.tool]` |
| `D` | manifests no plan entry covers | plan: an entry per uncovered folder, or the folder in `ignore` |
| `CI`, the adapter's parser failed | `[parser]` command or its install | `[parser]` |
| `CI` or doctor's, the plan or an adapter file does not read | named entry and field | that file |
| doctor's `own-adapter` | a repo adapter file finds no project | its `manifests`, or setup mode beside it (owner decides: ask) |
| doctor's `adapter-file` `confirm` alone | nothing yet (doctor does not trial an adapter file) | none: run step 4 on HEAD; all pass → nothing to repair, go on with SKILL.md step 2 |

## 2. Branch

`git fetch`, then a new branch from the PR's base branch (`origin/<base>`), never the PR's branch or one cut from it: `<agent prefix>adapter-fix-<entry id>`. Commits carry no `mech:` body line (failure-triage counts the coding agent's fix rounds by it; a repair round is none); their body carries `adapter-fix: <entry id>`.

## 3. Edit

- **Failed R0**: regenerate only the failing part, for this repo. A runtime case: read the runner's real output for every control the entry names, `no-such-test` (a run where no test matches) included, and write the pattern for what it prints now, never from another adapter's patterns: leave the kit's own test fixtures (its `tests/fixtures/adapters/`) unread. Run each control here where the toolchain is installed, else take the output the person or the hand-off gives: CI's logs hold none of it (the entry quotes each control's first line only). With neither, stop blocked (step 4's report), naming the output you need. A static case: the repo's test files and the categories of setup.md's Cheat list. A cheat fixture changes only when it is not valid code in the language; the report says which and why. The team's fixtures keep the repo's idiom (the way its test files declare a test) and change only as the entry asks: never rewrite one to fit the adapter; a test the format cannot read is a format gap (step 4).
- **Drift**, per uncovered folder:
  - The team's code: a plan entry for its folder (its format: SKILL.md's Stack plan; its proof: step 4 here), `planned` (its manifest arrives with the PR). Its adapter: a built-in that lists the manifest, else an adapter file generated and proved by setup.md's steps Detect through Prove it with R0 (`.ekit/adapters/<name>.toml` and its fixtures). R0 compares a folder new to the plan with the defaults (linux, default limits, no mutation tool): a built-in keeps them and needs no person; an adapter file declaring a `[mutation.tool]` or a target OS other than linux is a person's call at step 4's A person's call.
  - Samples, templates, vendored or generated code: the folder in `ignore`.
  - The branch adds no manifest.
- **A plan or adapter file that does not read**: fix the named entry and field.

## 4. Prove it

Proof: every part, for the edited copy, in the four stages below. Budget: 5 rounds, counted as in setup.md's Prove it with R0 (a round: one revision plus one proof run; a failing case of any part counts the same). The proof run on the unedited adapter reproduces the entry: it is no round, and it shows no format gap. Round 1 is the first revision and its proof run; for a static case that revision also writes, in the repo's idiom, each fixture the entry names as unproven. Round 1 runs on every entry, one the CI doc already says the format cannot describe included: the revision gets as near as the format allows (tables the failing cases read, unproven cases' fixtures), a draft that loads, so its proof run names the cases that still fail. A format gap is one a round's proof run shows, so a blocked report counts `1 of 5` or more. A limit the CI doc names replaces no round (setup.md, Prove it with R0): draft, run the proof, report the cases still failing by name; a format gap ends the rounds, as there.

- **Working tree.** The parts of setup.md's Prove it with R0: Static half (`--adapter` the edited file); Census of the repo's own tests; Runtime half where the toolchain is installed and this machine is the target OS (`red --r0`, `mutants --r0`; else the report's "not run here: <why>", and for a runtime entry each changed pattern checked against step 3's output of every control the entry names, the one that runs no test included); for a new adapter file, The cheat list (written as setup.md's Cheat list says).
- **As CI reads it**, in a scratch clone (never a branch of the repo): commit the edit on top of `origin/<base>`, then `ekit mech-review r0 --repo <scratch> --base HEAD --head HEAD --stack <name> --project-dir <folder>` (`pass`) per adapter file the repair touched, and `ekit mech-review drift --repo <scratch> --base origin/<base> --head HEAD --format text` (`pass`, no fail entry).
- **The PR on the fix**, in the same scratch clone: merge the PR's head onto that commit; `drift --base <commit> --head <merge>` and, for an R0 repair, `r0 --base <commit> --head <merge> --stack <name> --project-dir <folder>` both pass.
- **A person's call**: `ekit mech-review r0 --repo <scratch> --base origin/<base> --head <commit> --stack <name> --project-dir <folder>` (`<name>` the base plan's stack). Its `needs-human` entries are R0's editing rules: a loosened limit, a changed target OS, a folder added to `ignore`, a changed `[parser]` or `[mutation.tool]`, a fixture edit making a case easier to pass. It is also the PR's own R0 (step 5), proving the base's copy and the edited one: a repair whose copy proves gives no `adapter-fix` entry.

Every stage passes → commit the edit on the repair branch (step 2), the commit the clone proved. A `needs-human` entry at A person's call → commit it too, then stop before the PR: a Needs-you block (finish) with `Decide:` quoting each entry, the proof, and the PR body ready to open on a yes.

Budget spent or a format gap, with a case failing, unproven or missed: stop. Commit nothing in the repo, open no PR, and report blocked via finish: that this ran as ci-doctor's repair mode, apart from the PR and its agent, the rounds run of the budget (`3 of 5`), each failed case as `r0` or `r2` names it, the gap quoted, then in words the shape it leaves unread: how the repo declares a test and, for each case the entry names as failed, where the repo writes it (a `skip`: a call in the test's body, say), the cheats missed, the draft's path, what would unblock it, and the emergency exit, a person's `/mech-waive <entry id> <reason>` on the coding PR's `R0` or `D` entry, with the id filled in, for an urgent PR (a `CI` entry has none); and as its last line `<entry id> now needs a person`. This report carries no PR body.

## 5. Open the adapter-fix PR

Push and open it against the PR's base branch. Body:

- The entry (id, problem), the PR it came from (link, head SHA), the files changed and why.
- Proof report, each item a line of the body: as setup.md's Open the setup PR words it (its Proof report item; the cheat list for a new adapter only); **Drift**: the result of step 4's drift runs, as CI reads it and on the PR's merge, in their own words (`pass`, no fail entry); and The PR on the fix (its `r0` for an R0 repair).
- How its CI judges it (checks read adapter and plan from the base branch). A drift repair edits only the plan, adds no manifest, and is judged by its own plan, so `D` passes. An R0 repair's CI proves the base branch's copy and, as the PR changes the adapter file or its fixtures, the PR's copy too (the head proof, #136): a PR changing only adapter files under `.ekit/adapters/`, their fixtures and the plan, whose copy proves, passes R0 with no waiver. Say so plainly, and when a waiver is still needed: the owner's `/mech-waive <this PR's own R0 entry id> <reason>` on the R0 entry this PR's own check gives (its id is known once that check runs), never the coding PR's entry from step 1, which the merged fix clears; after reading the proof above, only when the PR's copy does not prove in CI (a runtime half CI runs and this machine could not) or the PR changes anything else; a `needs-human` entry (an editing rule, a fixture made easier to pass) is the owner's call either way. A new adapter file has no base copy: the proof above is its proof.
- After the merge: the PR's checks rerun on the fixed adapter at its next run (a push, or close and reopen it; re-running an old run keeps its old base). A drift repair's `planned` entry then gives that PR drift's note `set its status to current`, and that PR turns the entry `current`: that one-word status change is the only plan edit a coding PR makes, judged by R0's editing rules like any plan edit. Every other plan or adapter edit stays ci-doctor's.

Report the PR URL via finish. Stopped before the PR (a person's call, no remote, asked to) → the report carries the PR body.
