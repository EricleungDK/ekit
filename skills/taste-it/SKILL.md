---
name: taste-it
description: Verify a deliverable by using it as a real user, via black-box scenarios in .ekit/scenarios/. Use when setting taste-it up for a repo, when acceptance criteria need a user run, when adding or changing scenarios, when a scenario fails, when a user reports a bug or the agent finds one in use, when a new app's features are described (seed scenarios before the code), or before calling a feature done in a repo with .ekit/scenarios/. Not /code-review (that reads code; this uses the result).
---

Tests green ≠ "works": a **taster** (subagent, never the implementer) uses the deliverable as a real user; **scenarios** make that run repeatable. Separate gate from /code-review: review asks "is the code right", taste asks "does it work in use".

## 1. Brief the taster

Black-box brief: only acceptance criteria + the driving guide (`.ekit/scenarios/GUIDE.md`), if the repo has one, + install/launch steps as a user gets them; no source, diff, implementer reasoning. Taster:
- **Real install** from the repo into the temp dir ([drivers.md](drivers.md)); never the source tree (editable), never global.
- **Fresh temp dir** every run.
- **Act as a user**: ordinary tools only.
- **Break it**: misuse, bad input, first use with no config.
- Writes/updates scenarios; reports each finding with its scenario id.

## 2. Scenarios

Runner: every kit tool runs through one entry command, named whole on the `[ekit] Entry command:` session line; no such line → [entry.md](entry.md) says what it is. Below, `ekit` stands for that command, copied from the line, and `RUN` for `ekit scenarios`. Its output says what happened. A verdict that is not green ends with a `next:` line saying what it means and what to run next, and a call that is not green with an `[ekit] Next:` line: do what they say. A red run §6 or §7 expects (a bug's scenario before its fix, a seeded scenario before its feature) follows that section's steps, not those lines.

Layout, committed in the repo:

```
.ekit/scenarios/<use-case>/SCENARIO.md
                        /run.py        # real install + drive + assert; exit 0 = pass
                        /fixtures/
.ekit/scenarios/<use-case>/<child>/...   # branch
```

`SCENARIO.md` fields:
- **story**: user story, one line
- **covers**: acceptance criteria ids/text
- **steps**: what the user does
- **expected**: observable result
- **feature**: user-facing feature it proves, `- feature: <name>` (a FEATURES.md name, if any); any scenario may carry it, every seeded one (§7) does; shared by that feature's scenarios

Write the run file as `run.py` (hooks' Python, any OS). Write `run.sh` (bash; Git Bash on Windows) or `run.ps1` (`pwsh`, else Windows PowerShell) only when the user asks for that shell; existing ones still run where their shell exists. One run file per folder. `run.ps1` exit: its `exit N`, else 1 on a stopping error, else last native command's code; one handling a native command's failure ends `exit 0`. Scenario authors: write to the temp cwd only (a write into `EKIT_REPO` fails the run), and put files for a person (screenshots first) in `EKIT_ARTIFACT_DIR`. With a driving guide, new scenarios install and launch through its helper; code a second scenario would repeat goes into the helper. No guide: install as [drivers.md](drivers.md) says, and write no guide, helper or FEATURES.md unasked; the report may say the repo has no driving guide yet. Three rules:
- **Stop only what you started**: stop the process by the handle your launch returned, never by name or port.
- **Cleanup keeps the evidence**: logs and output go to `EKIT_ARTIFACT_DIR` before teardown removes them.
- **When the safe path is a dry-run, observe what it really skips**: assert the action did not happen (file still there, nothing sent), not only what it prints.

Runner:
- nothing under `fixtures/` is a scenario, even with its own run file
- cwd: fresh temp dir; env `EKIT_REPO`, `EKIT_SCENARIO_DIR`, `EKIT_ARTIFACT_DIR`, `EKIT_PARENT_DIR` (child reuses parent's setup, fixtures)
- sets `PYTHONDONTWRITEBYTECODE=1` (a bytecode-caching test must unset it: `unset`, `os.environ.pop`); drops caller's `PYTHONOPTIMIZE`, `PYTHONSAFEPATH`, `PYTHONINSPECT`
- files for a person, screenshots first → `EKIT_ARTIFACT_DIR`: kept beside the transcript, listed under `artifacts` in results.json

### Reuse before write

Read every existing `SCENARIO.md` first. Then, in order:
1. Use case covered → reuse: add criterion to **covers**, extend **steps**.
2. Behaviour changed → update that scenario.
3. Feature built on a use case → **branch**: child folder under it.
4. Only a new use case → new top-level scenario.

Before writing, name scenarios read and files to create/edit.

## 3. Run

| Command | Use |
|---|---|
| `RUN run` | all; records a full pass for the files as they are |
| `RUN run <id>` | one + children (fix loop); never backs a green |
| `RUN check` | is there a fresh full PASS for the files as they are (the Stop gate's question) |
| `RUN can-fail <baseline-ref>` | does each scenario fail at the baseline (`CAN-FAIL ✓ <id>`) |
| `RUN seeded <id>` | does a seeded scenario (§7) and its children fail on the files as they are (`SEEDED ✓ <id>`); writes no results.json |
| `RUN tree-hash` | current tree hash |

Evidence = runner's `PASS`/`FAIL` lines + results.json (`<git dir>/ekit/`, transcripts beside; each scenario's last failed transcript kept in `failed/` until its next failure), never taster's say-so. Any file edit stales a PASS; committing the tested tree doesn't (hash = tree content). Stop gate wants a **fresh PASS**. Missing driver tool (preflight warns) → unrunnable: verification debt (finish skill), not skipped.

## 4. Quality bar

Done when all hold:
- every acceptance criterion in ≥1 scenario's **covers**
- ≥1 misuse or failure scenario for the change
- every scenario covering this change's criteria `CAN-FAIL ✓` at baseline; one covering only pre-existing behaviour may stay `CANNOT FAIL` (regression guard)
- `RUN run` exit 0, then `RUN check` exit 0

A seeding task (§7) has its own bar (its scenarios fail by design). Done when: every approved proposal written, each one's last `RUN seeded <id>` `SEEDED ✓`, and after a full `RUN run`, `RUN check`'s features line (`N of M features working`; N: features whose scenarios all PASS) shows none of the newly seeded features works: N as before the seeding, M grown by the features seeded (`0 of M` in a new app).

## 5. Verdicts

One per finding:
- **fix**: agent can repair. To implementer with failing scenario id + transcript (repro); then re-run the **full** set. Before each such round, run `ekit rounds --repo <checkout> --base <base> --source taste --finding <scenario id>` and do what it prints; `stop` → **human** with each round's transcript.
- **human**: only when nothing the agent reaches (CI included) can run the check, or it needs human judgement (taste, visual, real account). Runnable check → never human: reclass fix, run it. Each = Needs-you block (finish skill): exact steps, expected result, why it matters, scenario's screenshot paths from results.json if any; criterion row 👤 human-only.

## 6. Bug from use

User reports a bug, agent finds one in use, or failure-triage hands one over. The scenario decides if it is real: run it **before any fix edit**.

1. Sort: user sees symptom via installed deliverable → scenario; internal only → unit test, no scenario; needs real account or human judgement → **human**.
2. Taster writes the scenario from the symptom alone (user did, saw, expected); no cause or diff in its brief. "Reuse before write" applies.
3. `RUN run <id>` on unfixed code:
   - `FAIL` on the reported symptom → real: **fix**, transcript = repro
   - `FAIL` otherwise → broken scenario: repair, rerun
   - `PASS` → not reproduced: no code change; undo what was written for it, report the run, ask the reporter for the missing step (exact command, input, version)
4. After the fix: full `RUN run`, `RUN check`, then `RUN can-fail <baseline-ref>` (baseline = commit before the fix) → `CAN-FAIL ✓ <id>` for the bug's scenario.

Report each bug: scenario id + runner lines (`FAIL` before fix, `PASS` after); never a reproduction by hand.

## 7. Seed from what the user asked for

New app, or features described before their code: seed user-level scenarios first.

1. Read the user's description, every saved user story (issues, specs, PRDs, notes in the repo), existing `SCENARIO.md` files ("Reuse before write").
2. Propose one scenario per described feature: id, its `- feature:` name, `story`/`covers`/`steps`/`expected` lines. Show the user each one's wording: each approved, rejected or reworded. Answers given with the request count: apply, never re-ask.
3. Write only the approved ones. A rejected one is dropped: no folder, no file. A reworded one is written as reworded, never as first proposed. Unanswered → nothing written.
4. Each: a `run.py` (shell only if the user asks) installing and driving the feature as a user, asserting the expected result; `- feature: <name>` in its `SCENARIO.md`.
5. Right after writing each one: `RUN seeded <id>`.
   - `SEEDED ✓ <id>`. Read why it failed: the reason on its `SEEDED ✓` line, and its transcript. If it fails for another reason than the missing feature (syntax error, wrong path, broken fixture) it is broken: repair it, run `RUN seeded <id>` again. Seeded once it fails on the missing feature.
   - `CHECKS NOTHING YET <id>`: report it as "checks nothing yet" until a rerun is `SEEDED ✓`.
   - Any other line: do what its `next:` line says.
6. Full `RUN run`, then `RUN check`. A seeding task (scenarios written, no feature built) reports with the finish skill's Done branch, by the §4 seeding bar: each proposal (written as proposed, as reworded, or rejected: not written), each written one's `RUN seeded` line, the `N of M features working` line `RUN check` printed.

Seeded scenarios stay red until their feature works; `RUN run` and `RUN check` count them in `N of M features working`.

## 8. Set up a repo: the driving guide

Only when the user asks to set taste-it up for a repo, or to write or prove its driving guide. Write beside the scenarios:

1. **Helper** `.ekit/scenarios/drive.py` (`lib.sh` for shell run files): the install and launch code scenarios repeat, as functions: real install into the temp cwd ([drivers.md](drivers.md)), launch, wait until ready, stop what launch started.
2. **Guide** `.ekit/scenarios/GUIDE.md`: `## Launch`, `## Ready`, `## Doctor` (how to tell this instance is worth driving: version, config, health), `## Drive` (what a user does with it), `## Cleanup`, then the field line `- proof: guide`. `## Launch` and `## Ready` name the helper's functions.
3. **Features** `.ekit/scenarios/FEATURES.md`: one top-level `- <name>` per user-facing feature, the name alone.
4. **Proof**: the proof scenario `guide`, SCENARIO.md + run.py that follows the guide end to end through the helper (launch, ready, doctor, one drive step, cleanup). Its run.py imports the helper:
   ```python
   import os, sys
   sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
   import drive
   ```
5. **Prove** it: full `RUN run`, then `RUN check`. `FAIL guide`: fix guide, helper or scenario; run both again.

Report the guide line `RUN check` printed: `driving guide: proven by guide` is the proof; otherwise report the guide as a draft, quoting the runner's `driving guide: draft (...)` line. Also each `no scenario: <name>` line: features no scenario's `- feature:` covers yet.
