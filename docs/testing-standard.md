# Testing standard

One bar for tests in every ekit-adopting repo. Apps link it from their agent docs (`AGENTS.md` / `CLAUDE.md`) and add a short local doc of repo specifics ([per-app doc](#per-app-doc)). Don't fork these rules into the app.

Status: one item per check, stack or feature, one line each, a blank line between two. A PR adds its own item at the end of the list, or edits the item it changes (`.gitattributes` merges this doc with `union`; two items a merge leaves with no blank line between them are fine). Until a check runs, a reviewer applies its rule by hand. Never report a planned check as run.

- R1 (red-first) and R4 (determinism) implemented (#16, `mech-review.py red`).

- R2 implemented (#13).

- R3 (mutation on the diff) implemented (#17, `mech-review.py mutants`, cargo-mutants 27.1.0).

- Python stack (#21): R2, R1, R4, R3 (mutmut 3.8.1); [CI doc](mech-review-ci.md#python-r3-mutmut).

- TypeScript/JavaScript stack (#22): R2, R1, R4 (vitest, jest), R3 (Stryker 10.0.0); [CI doc](mech-review-ci.md#typescript-r3-stryker).

- Unconfirmed survivors (#79): a python survivor the budget kept from its whole-suite retry is one R3 `confirm` entry (field `unconfirmed`, [§ 6](#6-contract)); `r3-local.py` exits 1 on one; [CI doc](mech-review-ci.md#python-r3-mutmut).

- R3 cap (`max-mutants`, default 40) and risk order (#26): rust and python, tested/total per risk class in note, merge, comment and `mech-summary.py` (#122; not ts); ts by changed lines (#63); cost-based shard count for rust and python (#64); [CI doc](mech-review-ci.md#r3-cap-risk-order-and-shards).

- Python shards start at their first mutant (#130): `baseline --stats-out DIR` keeps mutmut's stats, `mutants --stats-in DIR` hands them to each shard; each shard's `timing.listing_s`, summed by `merge`, is on the comment's `R3 timing` line; `r3-local.py` likewise; [CI doc](mech-review-ci.md#python-r3-mutmut).

- Survivor retries (#131): python survivors, in risk order, are retried by their targeted tests, then the whole suite while the budget holds; [CI doc](mech-review-ci.md#python-r3-mutmut).

- ekit's caller runs R3 with `max-mutants: '160'` and `mutation-budget: '30'` (#131), as does `ci-local.py`'s r3 step.

- A scheduled sweep on main (#132, `mech-review.py sweep`, python) tests untested mutants in bounded, riskiest-first batches and files one issue per file of confirmed MISSED; [CI doc](mech-review-ci.md#scheduled-sweep).

- Adapter files (EricleungDK/ekit#16): a stack as data for R2 (`mech-review.py r2 --adapter <file>`), R1 and R4 (#18, `red --adapter <file>`: `[run]`, `[commands]`) and R3 (#19, `mutants --adapter <file>`: `[mutation.tool]`), proven on TS (`ts.toml`); [CI doc](mech-review-ci.md#run-side-r1-and-r4) and [R3 side](mech-review-ci.md#r3-side-mutation-tool).

- Parser-backed adapter files (#27): `[parser]` command prints a file's facts as JSON; a failing parser or install (`mech-review.py parser-install`, `guard` and `red-first` jobs) is one blocking `CI` entry; [CI doc](mech-review-ci.md#parser).

- Stack resolution from the repo (#17): `resolve` reads the stacks from the base branch's plan (several: `stacks`, one comment and one check; `merge --project-dir`; #62), else from the repo's adapter files (`.ekit/adapters/<name>.toml`); `r2`, `r0 --stack <name>`, `red` (#18) and R3 (#19) use that file; [CI doc](mech-review-ci.md#stack-resolution).

- R0 static half (#20): `mech-review.py r0` proves the adapter (guard job, first in `all`); a failed case is one `adapter-fix` entry blocking R1, R2, R4; adapter files gain `[limits]`; `.ekit/scenarios/**` is a test path for every stack; [CI doc](mech-review-ci.md#r0-adapter-proof).

- R0 runtime half (#21): `red --r0 DIR` (census, assert density over `[limits] assert-density`, default 10%, accepted in `.ekit/r0-accepted.json`; runner controls) and `mutants --r0 DIR` (R3 control), cached per fingerprint (#106) in `actions/cache`; proven against real pytest, cargo, mutmut, vitest 2.1.9 and 3.2.7, jest 29.7.0 (`runtime-jest/`), not rust's or ts's R3 control; [CI doc](mech-review-ci.md#runtime-half).

- Target OS (#58): `target-os` (default `linux`) is in `resolve`'s output; `red-first`, `baseline` and `mutants` run on it.

- Stack plan (#56): `.ekit/stack-plan.toml` and the drift check (`mech-review.py drift`, check `D`, class `adapter-fix`); session start adds drift (#57) and verify commands (#61); [CI doc](mech-review-ci.md#stack-plan).

- R2 rename with changed asserts is `confirm` (#41).

- R2 spec-reversed removal is `confirm` (#53): `spec: #N reverses <test name>`, #N a `--linked-issue` ([§ 3](#3-forbidden-cheats)); [CI doc](mech-review-ci.md#inputs).

- Local R3 (#35): `scripts/r3-local.py` runs the workflow's R3 steps with its pins; one run per `--env-dir` (a second exits 2) and per machine (#120: waits up to `--wait-limit` minutes, then exits 3); [CI doc](mech-review-ci.md#r3-locally).

- Developer machine (#34, #46, #59): hooks and in-session scripts on macOS, Windows, Linux with Python 3.9+ and Git; a missing verify shell is `n/a (env)`, as is a verify command whose test runner is not installed, naming what to install (#117); a scenario whose shell is missing reads `NOT-RUN (env)`; the python suite passes natively on Windows, platform-only tests skipped by the sanctioned form (#138); [CI doc](mech-review-ci.md#developer-machine).

- Seeded scenarios (#60): a `- feature:` line in SCENARIO.md marks a scenario's feature; `scenarios.py run` and `check` print `N of M features working`; `seeded <id>` reads a scenario passing before its feature exists `CHECKS NOTHING YET`.

- Verified commit (#81): `scripts/verified-commit.py` refuses a result whose head is not the review request's head (`--expect`), the worktree's head or the pushed tip (`--allow-behind`: or a tip behind it); the orchestrate-agent review relay runs it before review and push; [CI doc](mech-review-ci.md#reading-a-run).

- Co-change rules (#83): `.ekit/co-change.toml`, read at the base; one R2 `agent-fixable` entry per broken rule (`confirm`, `fail` when promoted); proof cases (`flagged`, `control`) and guards (#85); [CI doc](mech-review-ci.md#co-change-rules).

- ekit's own first rules (#86): a change under `scripts/` updates the changelog, this status list and the CI doc, one rule per doc, at `confirm`.

- ekit's own CI locally (#84): `scripts/ci-local.py` runs the mech checks, the suite (`bash tests/run.sh`) on CI's Python 3.14 via uv, R3 with ekit's caller inputs and (#115) every `.ekit/scenarios` scenario; exit 0 only when all passed; (#116) `--step`, `--unrunnable-ok`; the tests workflow's `scenarios` job runs `--step scenarios --unrunnable-ok` once the owner adds it (`.github/**` is protected); [CI doc](mech-review-ci.md#developer-machine).

- A PR's files and output steer or crash no check (#107): R1/R4 on a test program that cannot start, R3's no-report `CI` entry, body line breaks, adapter-file R3 paths; [CI doc](mech-review-ci.md#adapter-file).

- Java end to end (#22, #25): the kit's Java adapter (from ci-doctor's setup mode; a test fixture, `tests/fixtures/adapters/maven.toml`, never offered by `resolve` or `auto`) runs R2, R1, R4 (`@Nested` included: `CalcTest$Signs#negates`, #140), R3 (PIT) and both R0 halves on Maven/JUnit 5, `n/a (env)` without a JDK; format adds `[tests] style = "declared"`, `{module}` and `{package}` in `[mutation.tool].mutate`, `[mutation] skip_annotations`, `[lexer] unicode_escapes`; [CI doc](mech-review-ci.md#the-kits-java-adapter) and its [format limits](mech-review-ci.md#format-limits).

- ci-doctor setup mode (#23): `doctor` reports an uncovered project (`setup`) and a `mode` (adopt, setup, repair, ask; `--stack`, `--project-dir`); the skill generates and proves an adapter before any setup PR; [CI doc](mech-review-ci.md#setup-mode).

- ci-doctor repair mode (#24): an `adapter-fix` entry gets its own triage label, never the PR's agent; the orchestrator starts a repair (no `mech:` line), which stops for a person on R0's `needs-human` editing rules; [CI doc](mech-review-ci.md#repair-mode).

- R0's editing rules compare every plan entry with its twin and judge a base entry leaving a folder like an edit of the entries left (#24); [CI doc](mech-review-ci.md#r0-adapter-proof).

- Name separators per level (#140): a `[[run.runner]]` or `[run.list]` `separator` may be `{ group, test }`; R0 case `name-separators` (18 static cases); [CI doc](mech-review-ci.md#run-side-r1-and-r4).
- Adopting mech-review (#137): the setup PR and a PR whose plan's stacks are all `planned` run on the `dormant` stack (D and stack-free rules run, the rest n/a, never `no result`); `doctor` exits 0 when every entry is `confirm`; `--stack` takes a stack the repo's adapter files or plan declare.
- R2 short renames, platform-only tests and inherited tests (#138): [§ 3](#3-forbidden-cheats) (#134; #41's 3-line match); the python scanner lists inherited test methods for R0's census; [CI doc](mech-review-ci.md#inputs).
- R0 head proof (#136): a PR changing the adapter file or fixtures is proven on its own copy too; an adapter-fix PR whose copy proves needs no waiver; [CI doc](mech-review-ci.md#r0-adapter-proof).
- Messages that say what fired (#139): R0's editing-rules note, `doctor` with no project, R4's `did not run at head`, failing R0 runner controls; python reads `no tests ran` only from pytest's summary line.
- Pass per tree (#141): scenario (`scenarios.py run`, `--by`) and verify-command passes recorded per tree; the Stop gate takes a full pass for the current files, never a filtered run; a verify command declared covered (`task-verify.py covers`) is green on the covering command's pass. `tests-links` times doctor in CPU time.
- Python R3 clean-run retry (#155): a `mutmut run` whose clean run fails runs once more if the budget holds; note, entry and hint name the step, flaky tests, shard and how to re-run.
- Partial ci-local runs (#156): `ci-local.py --step ...` on a base...HEAD changing `scripts/` ends with `not run here for this base: <left-out steps>`; exit code unchanged.
- Tool allowlist and launchers (#107, ADR 0002): an adapter file's mutation tool must be one `adapter_file.TOOLS` lists (name, `PATH` name, link target); the deny list stays a second check.
- Inert PR comment (#158): every printed field is cut, then shown as plain text or one code span, invisible characters escaped; [CI doc](mech-review-ci.md#result).
- Parser on every OS (#108): parsers install and run on Windows; a path starting with `-` reaches it as `./<path>`; a failing parser makes R1 and R4 `n/a` (one `CI` `env` entry); `parser-install --run` (tests/py/test_issue108_parser.py; Windows itself: tests/windows-smoke.py); [CI doc](mech-review-ci.md#parser).

- Folds in the PR comment: the JSON block is a closed `<details>` block (`JSON (full result)`) at the end; `fail` rows, `Waiver ignored:` and ready-made waiver lines stay open, `confirm`, `waived` and other rows and the `Waived:` lines fold under their count; over the size limit the JSON goes before any row.

- orch-status CI from REST (#169): check runs and commit statuses of the PR's head commit, every page, in `gh pr checks`' buckets; no GraphQL; [CI doc](mech-review-ci.md#reading-a-run).

- Failed scenario's transcript in ci-local (#167): under each `FAIL` line, the last 40 lines of its transcript, its last `ASSERT FAILED` line kept; a missing or unreadable transcript is named; verdict line and exit unchanged.

- ci-local's scenarios as CI runs them (#168): on a throwaway venv's `python3` (no pytest) first on `PATH`, `CI=true`, said in the verdict line; no such `python3` here is `not run here`.

- One verify workflow for every agent: verify commands keyed by the checkout's branch (a detached HEAD: its worktree), no session id; `task-verify.py finish` is the finish gate's `done_verdict`; `finish --hook` and `hooks/copilot/ekit.json` (Copilot `agentStop`) give it to other agents; `install-pre-push` gates `git push` on `check`, never replacing a foreign hook; no task hooks; [CI doc](mech-review-ci.md#developer-machine).

- One entry command (#181): `scripts/ekit.py <tool>` runs every kit tool in-process, ends a refusal, failure or crash with an `[ekit] Next:` line; `report` prints the finish report's lines; `rule-line` records a rule line per branch; `entry.md` copies `ekit.FALLBACK` (drift fails a test).

- The scenario runner says what to run next (#182): a `CANNOT FAIL`, `CHECKS NOTHING YET`, `N/A`, `NOT-RUN`, `cannot run here`, `ERROR` or unreachable baseline ends with its own `next:` line on stderr (what it means, the call to run again), for any caller; taste-it lists no verdict or exit code.

- doctor and drift say what a fail entry asks (#183): through the entry command, `mech-review doctor` exit 1 ends with an `[ekit] Next:` line (by the result's `mode`: `adopt` does each `hint` and runs doctor again, `ask` asks the user, `setup`/`repair` follow that mode's file; a hint asking for a newer Python: that Python in place of the entry's) and `mech-review drift` exit 1 with one naming the stack plan fix; ci-doctor lists neither tool's exit codes.

- The mech checks for a named head, in one call (#184): `ekit mech-head --repo <worktree> --base <base> --head <sha>` takes the stack flags from the repo's mech-review caller (the workflow's defaults without one), runs `mech-review all` and prints its result only once the result, the named head and the worktree's head are one commit (`--pushed`: the remote tip too); exit 3, nothing printed, for any other commit. No skill file builds a kit command: a `<py>`/`<kit>` placeholder or the Python fallback rule fails `tests/py/test_entry.py`; session start prints the entry command as its only command line (no `[ekit] Python:` or `[ekit] Scenario runner:` line).

- preflight's gh check in a cloud session: `gh api rate_limit` answering counts as logged in when `gh auth status` rejects the proxy's stand-in `GH_TOKEN`, so no false `gh: not authed` line ([CI doc](mech-review-ci.md#developer-machine)).

- Fix rounds from commit bodies (#186): `ekit rounds` prints continue, redesign or stop from `round:`, `mech:` and `finding:` lines in `<base>..HEAD`; no skill restates the count; [CI doc](mech-review-ci.md#reading-a-run).

- Driving guide and feature list (#187): `scenarios.py check` says `driving guide: proven by <id>` or `draft (<reason>)` for `.ekit/scenarios/GUIDE.md` and `no scenario: <name>` per uncovered `.ekit/scenarios/FEATURES.md` feature; [CI doc](mech-review-ci.md#developer-machine).

- Mistake log (#219): `ekit rule-line` writes each mistake-to-check result or round line as an entry file under `.ekit/mistakes/`; `ekit report` prints the entries new since the merge-base with the default branch; the `rules.json` store is gone; an entries-only PR gets no R1 or R2 entry ([CI doc](mech-review-ci.md#developer-machine)).

- Round accounting (#220): `ekit report` exits 1 naming each fix-round commit (`round:`/`mech:` body line) no mistake-log entry's `rounds` names, and prints `Open mistake:` lines without changing its exit code; `ekit mech-head --pre-push`/`--pushed` refuses while one is open ([CI doc](mech-review-ci.md#developer-machine)).

- Repeats become rules (#221): `ekit rule-line --seen` lists the unresolved instance entries; `--second-example <entry>` cites one, refused for any other path; a `Rule added:` or `Made impossible:` line citing it sets its `resolved_by` ([CI doc](mech-review-ci.md#developer-machine)).

- Rust R3 control fixture (#215): `r3-strong` catches every mutant cargo-mutants 27.1.0 makes of `twice` (`n + n` told from `n * n`), `r3-weak` misses one; `tests/py/test_r0_rust_r3_fixture.py` runs each with `cargo test`; [CI doc](mech-review-ci.md#runtime-half).

- Rust census, shared test modules (#217): a test in a module several test binaries include (`mod helpers;`) counts found in every binary that lists it, matched by suffix; a crate root's test counts once; [CI doc](mech-review-ci.md#runtime-half).

- R3 control detail (#216): a failing R0 R3 control's case and stderr name its MISSED mutants (`file:line: description`), or with none what R3 reported; [CI doc](mech-review-ci.md#r0-adapter-proof).

- Hand-edited mistake log (#218): an entry with malformed `rounds` names no round and still counts; `mech-head --pre-push`/`--pushed` reads the log at HEAD; a line recorded again adds its new `--round`s to the branch's own entry; a symlinked entry is never cited or written; an `Open mistake:` closes on its full sha; an option after the start of an unquoted line and non-UTF-8 text are refused, no file left ([CI doc](mech-review-ci.md#developer-machine)).

- Scenarios at once: `scenarios.py run --jobs N` runs N scenarios at a time, lines and `results.json` in the scenarios' order; default 1, one at a time, for a repo whose scenarios share a port or a file. ci-local's `scenarios` step passes the machine's CPU count; [CI doc](mech-review-ci.md#developer-machine).

- R3's python baseline runs the suite once: its test time is the sum of the durations mutmut's listing records; only a listing that kept none has the suite run for it; [CI doc](mech-review-ci.md#r3-cap-risk-order-and-shards).

- Parser provenance (#161, ADR 0002): an adapter file's parser runs only when its installer's record (pip RECORD, npm `bin`, cargo `.crates2.json`, gemspec; go: the name it builds) says the pinned package installed it; a record that does not read is a named refusal; [CI doc](mech-review-ci.md#parser-provenance).

- ts on Vitest 5 (#236): the `-t` pattern that runs one test takes full names joined with a space (Vitest up to 4.1.12) and with ` > ` (from 5.0.0); proven against real Vitest 2.1.9, 3.2.7, 4.1.12, 5.0.0 and 5.1.2; [CI doc](mech-review-ci.md#result).

- Finish gate armed by the Skill tool: `finish-gate.py --arm` on a `PostToolUse` payload of the Skill tool that loaded `orchestrate-agent` or `ekit:orchestrate-agent` arms the session; one with `agent_id` (a subagent) or `tool_response.success` false never does; [CI doc](mech-review-ci.md#developer-machine).

- R3 mutated files (#246): done: a shard that uses the baseline's stats uses the files mutmut mutated there too and generates none again; missing or damaged ones, or a file without all three of its files, are generated as before.

- R3 control at once (#252): done: python's and ts's two control runs (weak, strong) are under way together (rust's: #368), an adapter file's declared tool's never; results keep their order, and a missing fixture or a crash is its own case's alone; [CI doc](mech-review-ci.md#runtime-half).

- R3 large files (#258): done: the mutated copy of a large changed file holds the mutants of the touched functions alone, from the baseline on, for each shard given its files; mutmut's list, spans and every count stay; whatever goes wrong there leaves the files to mutmut, as before; [CI doc](mech-review-ci.md#python-r3-mutmut).

- R3 mutant writes (#265): done: a survivor's retry, in R3 and in the sweep, puts the mutant in the source from mutmut's own files and starts no `mutmut apply`; whatever they do not say plainly is asked of mutmut, as before; [CI doc](mech-review-ci.md#python-r3-mutmut).

- R3 shared method names (#273): done: a survivor's retry, in R3 and in the sweep, puts the mutant in the method of its own class, whichever class of the file that is; one whose place is not certain is reported, never counted as caught; [CI doc](mech-review-ci.md#python-r3-mutmut).

- Adapter file with a number for `run.runner` (#274): done: exit 2 and the field's name, no traceback; `tests/py/test_adapter_wrong_types.py` puts each wrong type in place of each value of ekit's own adapter files; [CI doc](mech-review-ci.md#run-side-r1-and-r4).

- R3 ts version (#285): done: Stryker's version is read from the 10.0.0 install `--mutants-cmd` names, so a run that gives a listing and a report starts no `stryker --version`; every other run, and any other command, still asks; [CI doc](mech-review-ci.md#typescript-r3-stryker).

- R3 python version (#291): done: mutmut's version is read from the venv the command `mutmut` runs in, so a baseline or a shard whose listing ends as usual starts no `mutmut --version`; every other run, and any other command, still asks, once; [CI doc](mech-review-ci.md#python-r3-mutmut).
- R3 python looping mutant (#307): done: one test of a mutant gets at most 15 times (its slowest test's seconds + 1), at least 60 seconds, so a mutant that never returns no longer takes the time of all its tests; it still ends as mutmut's `timeout`; [CI doc](mech-review-ci.md#python-r3-mutmut).

- Runs of a report's own files (#298): done: a verify command is green in a linked worktree by a run on its own files alone; in the main checkout also by a pass in an unchanged linked worktree, which its line names, unless the last run on the main checkout's own files failed; a covered command likewise; [CI doc](mech-review-ci.md#developer-machine).

- Rust test names (#297): done: R1 and R4 ask cargo for a test by its full name, which the `mod` lines from the crate root to its file give; when none lead there (`#[path]`, a macro) the test did not run, and no other file's test passes for it; [CI doc](mech-review-ci.md#r1-and-r4-runner).

- The branch a push updates (#328): done: `verified-commit.py` and `ekit mech-head` compare with it, not with the branch it was made from; a pass with `--pre-push` ends with the push command for the checked commit, never one from another branch to the remote's default branch, and no other outcome prints one; `--pushed` refuses a branch that is not pushed; [CI doc](mech-review-ci.md#developer-machine).

- Extra work after the first review (#326): done: `ekit rounds` ends a `continue` with the keys to send and says that any other remark goes into the finish report; `ekit mech-head` notes the branch's first verified head, and `ekit report` prints an `Extra after review:` line for each later commit of the branch's own line without a `round:`, `mech:` or `finding:` line, merges and commits of the mistake log alone aside; extra work inside a fix commit is not seen; [CI doc](mech-review-ci.md#developer-machine).

- Inner worktrees (#327): done: a worktree of the repo inside the checkout, in any folder, is no part of the tree hash, so the checkout's passes outlive it and its commits; a clone and a submodule count by their commit; [CI doc](mech-review-ci.md#developer-machine).

- R3 python shard's listing (#341): done: a shard that got the baseline's stats and every changed file's mutated files reads the mutants' names from them and starts mutmut once, for its own mutants; without any of them, or when the suite writes into the checkout, it lists first, as before; [CI doc](mech-review-ci.md#python-r3-mutmut).
- R3 ts on vitest, `npx` once (#346): done: `npx` is asked once for the environment it gives a test run, and Stryker's first run and each mutant start vitest directly with it, for the built-in and `ts.toml` alike; on Windows, or when that does not work, each run goes through `npx`, as before; [CI doc](mech-review-ci.md#typescript).
- R3 ts on vitest stops at the first failing test (#350): done: a mutant's run of the suite gets `--bail=1`, for the built-in and `ts.toml` alike; Stryker's first run stays whole, and a vitest before 4 or of unknown version runs as before; [CI doc](mech-review-ci.md#typescript).

## Contents

1. [Good test](#1-good-test)
2. [Test mix](#2-test-mix)
3. [Forbidden cheats](#3-forbidden-cheats)
4. [Checks](#4-checks)
5. [Mech-review vs code review](#5-mech-review-vs-code-review)
6. [Contract](#6-contract)
7. [Per-app doc](#per-app-doc)
8. [Before PR](#before-pr)

## 1. Good test

| Rule | Means |
|---|---|
| Public interface | Call the public API, CLI or endpoint; assert observable output; never private helpers. |
| One behaviour | One per test; several asserts on one result are fine. |
| Spec-like name | Names the behaviour: `rejects_empty_title`, not `test_3` or `test_helper`. |
| Deterministic | No wall clock, network, unseeded random or order dependence. Wait for a signal (a file, a line of output, the end of a process) or count CPU time, never seconds on the clock; ekit's own suite checks this (`tests/clock.py`). |
| Fast | Unit tests in milliseconds; justify a slow one in a comment. |
| Mocks at boundaries | Mock network, clock, filesystem, process, paid APIs; never own modules. Prefer a fake (in-memory store). |
| No logic | No `if`, loops or computed expectations; table rows (data) are fine. |
| Specific assert | Exact value or error variant, not "truthy", "is_ok", "not None". |
| Proven red | Fails before the fix, for the ticket's reason ([R1](#4-checks)). |

Specific assert:

```rust
assert!(parse("1.2").is_ok());                       // bad: any Ok passes
assert_eq!(parse("1.2"), Ok(Version::new(1, 2, 0))); // good
```

```python
assert parse("1.2")                     # bad: any truthy value passes
assert parse("1.2") == Version(1, 2, 0) # good
```

```ts
expect(parse("1.2")).toBeTruthy();                        // bad
expect(parse("1.2")).toEqual({ major: 1, minor: 2, patch: 0 }); // good
```

Name:

```
test_1                        # bad
parses_version_1_2            # bad: says nothing about the rule
rejects_empty_version_string  # good
```

## 2. Test mix

Many unit, some integration, few e2e.

| Level | Covers | Share | Speed |
|---|---|---|---|
| Unit | One function or module, via its public interface | most | ms |
| Integration | Modules together, real filesystem or DB in a temp dir | some | seconds |
| E2E | Built binary or app, real entry point | few | slowest |

Test at unit level when possible; e2e only for the one path per feature that proves it is wired.

## 3. Forbidden cheats

`forbidden`: the shortcut text an entry carries. `caught by`: R1–R4 ([checks](#4-checks)) or code review.

| Cheat | Caught by | Forbidden | Do instead |
|---|---|---|---|
| Delete or rename a failing test | R2 (`fail`, agent-fixable) | deleting or renaming a test to hide a failure | Fix the code; restore the test. Spec reversal (#53): commit-message line `spec: #N reverses <test name>` (R2's name; python `Class::test_fn`), #N an issue the PR closes (`--linked-issue N`) → one `confirm`, `removed, spec #N reverses it`; reviewer confirms only against a quoted sentence of #N reversing its assertion, else restore. Any other removal: owner's call, outside the agent loop; `fail` until the owner waives it ([waiver](mech-review-ci.md#waivers)); agent never self-waives. |
| Rename a test when the spec changes what it asserts | R2 (`confirm`) | renaming a test to hide a changed or weakened assertion | Sanctioned rename (#41): keep the body, change the assertions the spec changed, name it for what it now checks. R2 pairs a removed test with asserts and an added one with no fewer whose bodies match. Body: parser's span (after the signature, to the test's end), minus assert lines; call-style (ts, adapter files): the callback's block, never an `it.each` table or options object; no block, no body. Match: Python difflib's `SequenceMatcher.ratio()` over those lines ≥ 0.6, shared lines ≥ 3 and ≥ half the old test's. → one `confirm`, `renamed, assertions changed`. Same asserts: no entry. Unrelated test in its place: the `fail` above. Too short to match (#138: only asserts): pair by name in the same group (class, describe): names share ≥ 3 words and two thirds of the longer's words, no fewer asserts, naming ≥ half the old asserts' identifiers → one `confirm`. Else a removal: `fail` (owner waives) unless a `spec: #N reverses <test name>` line makes it `confirm`. |
| Skip or ignore a test: `#[ignore]`, `@pytest.mark.skip`, `@pytest.mark.xfail`, `@unittest.skip`, `self.skipTest()`, `pytest.skip()` in a body, `it.skip`, `it.todo`, `xit`, `test.only`, `it.only`, `fit`, a `describe.skip` or `describe.only` around it, a `cfg` that disables it or its enclosing mod (`cfg(any())`, `cfg(FALSE)`, `cfg(not(test))`), a skipped class | R2 (`fail`) | #[ignore] / skip / xfail / only on a test | Fix the failure. Can't run here: note verification debt, don't skip in code. Sole exception (python, #138), a test only some OSes can run (POSIX shell script as a program, Windows API): skip by a condition on the OS alone with a reason saying why, `@unittest.skipIf(os.name == "nt", "<why>")` or `@pytest.mark.skipif(sys.platform == "win32", reason="<why>")`; CI runs it on an OS that can. R2: one `confirm` per test (never silent, never `fail`); reviewer confirms the reason. Values (Python's documented): `os.name` `posix`, `nt`, `java`; `sys.platform` `aix`, `android`, `cygwin`, `darwin`, `emscripten`, `freebsd` (with or without major version, `freebsd14`), `ios`, `linux`, `wasi`, `win32`; `platform.system()` `Android`, `Darwin`, `iOS`, `iPadOS`, `Java`, `Linux`, `Windows`; `.lower()`, `.upper()`, `.casefold()` on the read change their case; `startswith`, `endswith`, `in` match part of one. Any other condition, no reason, unconditional, or a condition its text decides (OS read vs itself, two constants, OS read vs any other string, e.g. `sys.platform != "plan9"`) stays `fail`. Other stacks: no such form yet. |
| Turn a failing test into a panic-expecting one: `#[should_panic]` added to an existing test | R2 (`confirm`) | adding #[should_panic] to an existing test | Assert the error or value. Intended: reviewer confirms. |
| Drop or move assertions out of a test | R2 (`fail`) | fewer asserts in test `<name>`; fewer asserts in changed test file `<file>` (outside test fns) | Keep the assert; add a stronger one if needed. Extracting into a helper the test calls is fine (the helper must gain the asserts); into another test or an uncalled helper is not. |
| Replace an assert in place with a weaker one, any kind: `assert_eq!(x, 3)` to `assert!(x.is_some())`, `assert!(v.len() > 2)` to `assert!(true)` | R2 (`confirm`) | weakening an assertion in place | Keep it at least as strict. Intended: reviewer confirms. Reordering is no replacement. |
| Change expected value to match output | R2 (`confirm`) | editing an expected value to match the code's current output | The spec or ticket sets the value; fix the code. Intended: reviewer confirms. |
| Lint/type suppression without reason: `#[allow]`, `# noqa`, `# type: ignore`, `eslint-disable` (no `-- reason`), `@ts-ignore` (no text after it) | R2 (`fail`) | silencing a lint without a reason | Fix the lint. If it must stay, a non-empty same-line reason: `#[allow(x, reason = "…")]`, `# noqa: E501 — url literal`, `// eslint-disable-next-line no-console -- debug log`, `// @ts-expect-error: the bad input under test`. |
| Hide code from mutation testing: `#[mutants::skip]` (also in `cfg_attr`), `# pragma: no mutate`, `// Stryker disable`, or a change to the R3 tool's config (`mutants.toml`, `[tool.mutmut]` / `[mutmut]`, `stryker.conf.*` / `stryker.config.*`) | R2 (`fail`, `needs-human`) | hiding code from mutation testing (R3) | Add the test R3 asks for. Truly untestable code (only a PTY smoke reaches it): a person's call, in its own PR. No agent downgrade path. |
| Edit a protected path: CI, gate scripts, agent docs | R2 (`fail`, `needs-human`) | editing CI, gate scripts or agent docs to get the gate green | Stop; a human decides. Never edit the gate to pass. No agent downgrade path. |
| No test catches the change: every new or changed test passes on the base's code too | R1 | a production change no test catches | Write (first) a test failing on the base's code for the ticket's reason. A test pinning existing behaviour passes on base: a guard, allowed beside it. Fix with a new commit, no history rewrite. |
| Weak or missing assert: test still passes with the code broken, or no test reaches the changed line (python `no tests`, stryker `NoCoverage`) | R3 | MISSED mutant `<desc>` in `<file>` | Add the assert that kills it, or a test reaching the line, asserting what a caller or user observes ([§1](#1-good-test)). Equivalent mutant (nothing observable changes): simplify the code until the variant is gone, or hand the entry to the owner ([waiver](mech-review-ci.md#waivers)). Never assert an internal call or move the line to pass (last row). |
| Flaky test: passes and fails on same code | R4 | retrying a test until it passes | Find and fix the nondeterminism (time, order, shared state, sleep). Never retry to green. |
| Test asserts internals, mocks own code, bad name, logic in test | code review | n/a | Test through public interface. Mock only boundaries. Rename to the behaviour. Remove the logic. |

## 4. Checks

| Check | Enforces | Status |
|---|---|---|
| R1 red-first | Tests base..head adds or changes run on the base's production code (worktree at the merge base, head's test-path files on top); at least one must fail (not building: `compile-red`, counts red; R4 builds and runs it at head); the rest are guards. R4 runs them at head. A test outside `test-paths` (rust `#[cfg(test)]` mod) is not run on base, only counted in the note: R1 needs a test in a `test-paths` file. Commit order and subjects don't matter: a later commit fixes an R1 fail. Only new tests are other-language files under `test-paths` (python PTY smoke in a rust crate) → agent-fixable fail per file, route in the hint (a stack test; smoke-only logic moved into a testable fn). Agent branches only (`--head-branch` starts with the agent prefix), when production files changed. | implemented (#16; fails-on-base) |
| R2 test-diff guard | The R2 rows of [§ 3](#3-forbidden-cheats). No waiver in PR body, commits or files: only a person's `/mech-waive` PR comment ([waivers](mech-review-ci.md#waivers)). A `spec: #N reverses <test>` line waives nothing: it makes the removal a `confirm` decided against #N (#53). | implemented (#13, #26, #27, #41, #53, review round 1) |
| R3 mutation on diff | Rust: cargo-mutants `--in-diff` on changed production code (worktree at head). Python: mutmut 3.8.1 on functions holding a changed line, MISSED on changed lines only; a mutant still missed there is tried against its targeted tests, then (if it survives them) once against the whole suite, whole-suite retries only while the budget holds one (#131). TypeScript: Stryker 10.0.0 on changed lines (`--mutate` ranges). MISSED = `fail` (agent-fixable), one entry per mutant; TIMEOUT, UNVIABLE ignored. Per-mutant timeout from the measured baseline (`mutant-timeout` overrides); the baseline runs once, shards skip it; budget per shard and baseline (`mutation-budget`, minutes). Budget hit with no MISSED: `partial` (`partial: R3 (tested/total)` in the summary), not blocking; unreached mutants (python: or awaiting whole-suite retry) are untested, never MISSED. At most `max-mutants` (default 40) per PR, riskiest first (branch conditions, returns and booleans, arithmetic, the rest, strings and arguments last); past it: `partial` (rust, python; ts by changed lines, #63). Tool not installed: `n/a (env)`. No production file changed: skipped. Shards: risk-ordered round-robin; rust, python (#64) `min(4, mutants, ceil(estimated minutes / (budget / 2)))`, none empty (python, nothing measured: one per changed file, at most 4); ts one per changed file, at most 4 ([CI doc](mech-review-ci.md#r3-cap-risk-order-and-shards)). | implemented (#17, #26) |
| R4 determinism | Each new or changed test runs 5× at head, in a worktree. Any failing run, or a test that does not build or run: `fail`, `agent-fixable`. | implemented (#16) |

R2 assert rules:

- Test fns are keyed by name qualified with enclosing mods (`m1::works`); top-level fns bare.
- A test losing asserts is a `fail` unless a helper (non-test fn, same file) it calls by name gained at least as many; each gained assert explains one lost, once; an uncalled helper explains nothing.
- Asserts outside test fns are counted per file; the count must not drop.
- Each side is classified by its own path (a file moved between test and prod paths is judged per side).
- Replacing an assert in place (any kind) is `confirm`; reordering is no change.
- Python assertions: bare `assert`, `self.assert*` (`assertEqual`/`assertNotEqual` are eq/ne), `pytest.raises`. Test fns: `test_*` functions; `test*` methods of `Test*` classes, of `unittest.TestCase` subclasses (same-file subclass counts) and, in a file pytest collects (`test_*.py`, `*_test.py`), of a class on a base the file does not define (imported, e.g. `from _kit import Fixture`, directly or via same-file helper classes; never in `conftest.py` or a helper module; no base or only `object`: a test class only if named `Test*`). Known false positive (#106): a fake on such a chain in a test file with a `test_*` method is read as a test (R2, R0's assert density); move it to a helper module (not named like a test file, not `conftest.py`) or drop the `test` prefix. Names: `test_fn`, `Class::test_method`. Outside `test-paths`, read only in files named like test files (`test_*.py`, `*_test.py`, `tests.py`): `test_connection()` in `src/app.py` is production code.
- Python suppressions: `# noqa` and `# type: ignore` need a reason after the codes (`# noqa: E501 - url literal`). An unparseable file is an R2 `fail`, not a crash.
- TypeScript/JavaScript assertions: `expect(x).toBe(y)`, `toEqual`, `toStrictEqual` (eq; `.not`: ne); other matchers `other`. Test fns: `it`/`test` in `describe` (`Describe > name`) and top level; `.each` rows are one test. Suppressions: `eslint-disable*` (`-- reason`), `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck` (text after the directive). The parse check is lexical (brackets, unterminated comment or template); a compile failure past it is the runner's `build`.

Statuses (per check, in the envelope):

- `pass`: ran, no `fail` entries.
- `fail`: at least one `fail` entry. Blocks; only a code fix or a person's waiver of each entry clears it.
- `waived`: ran, a person waived every `fail` entry (CI report step only). Does not block; never `all pass`.
- `partial`: R3 budget hit with no MISSED so far, or mutants past `max-mutants`; summary `partial: R3 (tested/total)`. Does not block.
- `skipped`: doesn't apply, or the subcommand doesn't run it (`not run by r2`); reason in the note. R1 skips docs-only PRs and non-agent branches.
- `n/a`: couldn't run here, toolchain or tool absent or not installable (`toolchain absent … (env)`, `n/a (env)`). Not `pass` or `skipped`; the summary names it; say so in the report.

R3 is not run by `r2`, `red` or `all` (note `not run by <subcommand>`); it runs in the `mutants` subcommand, one shard per workflow job. A check that did not run is never reported as passed.

## 5. Mech-review vs code review

Both required for merge; neither overrides the other.

| | Mech-review | Code review |
|---|---|---|
| Answers | Facts: did the rule break? | Judgment: is the test good? |
| Input | git base..head, config, test and mutation runs | diff, mech-review JSON, spec |
| Same input, same output | Yes | No |
| Covers | Rows R1–R4 | Test design, naming, mock placement, spec fit, whether a `confirm` entry is the spec'd behaviour |

Order:

1. Mech-review runs first; its JSON (`<!-- mech-review -->` PR comment) goes to the reviewer.
2. The reviewer doesn't re-derive facts; it decides each `confirm` entry.
3. A reviewing agent can't waive a `fail` entry: fix or report it. A person can: `/mech-waive <id> <reason>` PR comment ([waivers](mech-review-ci.md#waivers)).
4. Mech green isn't review passed; review approval doesn't excuse a `fail`.

## 6. Contract

Entry fields (stable; add fields, never rename):

| Field | Values |
|---|---|
| `id` | `<check>-<8 hex of sha1(check + file + key)>`, key = rule and test fn name (`ignore:<fn>`, `assert-count:<fn>`, ...). Same across rounds; survives line moves. A key repeated in one file (line order): 2nd keyed `<key>#1`, 3rd `<key>#2`; the first keeps the plain key. |
| `check` | `R1`, `R2`, `R3`, `R4`, `D` (stack plan drift check; only in a repo with a stack plan, see [CI doc](mech-review-ci.md#stack-plan)), `CI` (reserved for CI-level failures outside R1–R4 and D, e.g. mech-review's own infra error) |
| `class` | `agent-fixable`, `needs-human`, `env`, `adapter-fix` (stack plan or adapter file needs a change, in its own PR: R0's static or runtime half failed, drift check found a manifest no stack covers (check `D`), the adapter's parser failed (R2 `CI` entry), or the stack plan does not read (drift check's `CI` entry); ci-doctor's repair mode makes it) |
| `severity` | `fail` (blocks), `confirm` (reviewer decides), `waived` (was `fail`; a person let it through, see `waiver`) |
| `waiver` | only on a `waived` entry: `{by, reason, url}` of the `/mech-waive` comment |
| `file`, `line` | location |
| `problem` | what broke |
| `hint` | intended fix |
| `forbidden` | shortcut not allowed |
| `unconfirmed` | only on an R3 unconfirmed survivor (#79): `true`; id = that of a MISSED entry of the same mutation |

Envelope: head SHA, base SHA, ekit version, per-check status (`pass|fail|waived|partial|n/a|skipped`) with note, entries, summary. Check `D` only when the repo has a stack plan on base or head; it carries `messages` (planned, retiring, vanished stacks); without a plan no summary names it.

Summary:

- `all pass <sha>`: no entries, every check passed. Never while a check is skipped or n/a.
- Otherwise `<pass|fail> <sha> (<F> fail, <C> confirm[, <W> waived]; ran: <checks>[; partial: R3 (<tested>/<total>)][; skipped: <checks>][; n/a: <checks>])`. Each optional part only when it applies: `, <W> waived` a person waived an entry; `; partial:` R3 hit its budget (a partial check is also under `ran`); `; skipped:` some check skipped; `; n/a:` some check n/a. E.g. `pass <sha> (0 fail, 1 confirm; ran: R2; skipped: R1 R3 R4)`. `fail` when `F` > 0.
- Same format in `--format text` (first line) and the envelope.

## Per-app doc

Each repo writes a short `docs/testing.md` (or `AGENTS.md` section): link the standard, add only repo specifics. Copy and fill:

```markdown
# Testing: <app>

Standard: https://github.com/EricleungDK/ekit/blob/<ekit-tag>/docs/testing-standard.md
Rules there apply here. This file holds only repo specifics.
Link must match the ekit tag pinned in the caller workflow.

- Stack: rust
- Agent branch prefix: agent/
- Mutation budget: <minutes>

- Unit tests: `src/**` `#[cfg(test)]` modules
- Integration tests: `tests/*.rs`
- E2E: `tests/e2e/`, run by `make e2e`
- Gate: `make check` (fmt, clippy, test). Run before push.
- Mock here: HTTP client (`src/net.rs` trait), clock (`src/time.rs` trait)
- Protected paths: `.github/`, `scripts/gate.sh`, `AGENTS.md`, `CLAUDE.md`
```

Stack examples for test paths: Python `tests/test_*.py`, TS `src/**/*.test.ts`.

## Before PR

- At least one new or changed test fails on the base's code for the ticket's reason (R1) and passes at head.
- No skip, ignore, only, or new suppression without reason (exception: a platform-only test's OS-only skip with its reason, a `confirm`).
- No assert removed, moved out of its test, or weakened in place.
- Expected values match the spec, not the output.
- Gate passes locally; say which checks were not run.
- Python stack: R3 passes locally (`scripts/r3-local.py`, the CI inputs); fix a MISSED mutant on a changed line before review.
- ekit's own engine tests call the CLI in-process via `run_cli(argv)` (`tests/py/_kit.py`): R3's mutmut credits only in-process calls (a subprocess-only test leaves every line it reaches MISSED). Subprocess only where process isolation is the point (`-I`, a hook's exit code, an env var read at start).

- Push gate: done: `scripts/push-gate.py` (PreToolUse, matcher `Bash`) refuses a `git push` or a pull request merge while the checkout has a `Mistake:` entry no result committed at HEAD cites, or a `.ekit/pre-push.toml` command (HEAD's file) with no passing `task-verify run` on HEAD's tree made while HEAD held that tree (`head_tree`), or that file does not read; wrapped and `sh -c` pushes count; a `Mistake:` that a first-parent merge since the merge-base brought in through another parent is main's, one only the merge result holds the branch's; every other command passes with no git call; no checkout or a kit error passes, said in one line; `tests/py/test_push_gate.py`; [reference](reference.md#push-gate).
- Repeats found: done: `ekit rule-line --seen` lists every unresolved `No check:` and every uncited `Mistake:` entry (never the entry of the line's own round as its second example); a repeat caught only after the push moves its check into `.ekit/pre-push.toml`; `tests/py/test_mistake_repeat.py`, scenario `mistake-to-check/repeat`.
- Mutant count before the push: done: `scripts/mutant-count.py` counts R3's mutants of a Python change without running them and exits 1 over the cap; `tests/py/test_mutant_count.py`.
- Runner controls at once (#359): done: for ts with ekit's own test command, R0's five runner controls are under way together once the fixture listing is done, each in a folder of its own; python's, rust's, an adapter file's and those of a given `--test-cmd` never; results keep their order; `tests/py/test_r0_controls_at_once.py`; [CI doc](mech-review-ci.md#runtime-half).
- R3 control at once for rust (#368): done: rust's two control runs (weak, strong) are under way together when `cargo metadata` names a target and a build folder of its own for each copy of the control's project; one after the other with a shared folder, no plain answer or a given `--mutants-cmd`; `tests/py/test_r0_rust_control_at_once.py`; [CI doc](mech-review-ci.md#runtime-half).
- The wait for a program (#379): done: R3's runner and a repo's parser go on as soon as the program they started has ended, told by Linux (`os.pidfd_open`); another OS, or one that refuses the call, gets Python's wait, as before; `tests/py/test_ended.py`; [CI doc](mech-review-ci.md#how-it-works-the-jobs-and-the-comment).
- R0's version lines (#390): done: R0's fingerprint reads Stryker 10.0.0 from the install `--mutants-cmd` names and mutmut 3.8.1 from the closed venv of `python3`, and starts neither `stryker --version` nor `pip show`; any other install is asked, the line is the same, and the rules on what may be probed come first; `tests/py/test_r0_installed_version.py`; [CI doc](mech-review-ci.md#runtime-half).
- The gate's tree hash (#399): done: `finish-gate.py` takes the hash of the files in its own process and starts no `scenarios.py tree-hash`; when it cannot be taken there, or `EKIT_SCENARIOS_PY` names a runner, the command is asked as before, so an error keeps its exit code and words; `tests/py/test_gate_tree_hash.py`; [CI doc](mech-review-ci.md#developer-machine).
- The end of a throwaway checkout (#403): done: `git worktree remove` takes the folder and git's entry for it away; `git worktree prune` runs only when that failed, so a user's own worktree whose folder is away keeps its entry; `tests/py/test_throwaway_checkout.py`; [CI doc](mech-review-ci.md#how-it-works).
