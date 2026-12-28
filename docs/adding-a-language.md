# Adding a language

Built-in stacks: Rust, Python, TypeScript/JavaScript. Any other language the format can describe
([today](#before-you-start)) gets the same PR checks through an **adapter file**: TOML in your repo describing its
tests, asserts, skips, lint suppressions, test runner and mutation tool. `/ekit:ci-doctor` writes and proves it, then
opens a setup PR you merge. Example: a Java repo (Maven, JUnit 5). Details: [CI doc](mech-review-ci.md).

| Word | Meaning |
|---|---|
| **R0** | The adapter's proof, as a check ([R0 adapter proof](mech-review-ci.md#r0-adapter-proof)). R1 to R4: [README § Words used here](../README.md#words-used-here) |
| **drift check** | Check `D`: each manifest (`pom.xml`, `package.json`, ...) needs a stack plan entry ([more](mech-review-ci.md#stack-plan)) |
| **`needs-human`** | Entry class: a `fail` only a person settles (waiver or own PR) |
| **`adapter-fix`** | Entry class: adapter file or stack plan needs a change, in its own PR, never by the PR's own agent |
| **target OS** | The CI runner's OS for your tests (`linux`, `macos`, `windows`), not yours ([target OS](#target-os)) |
| **The kit's Java adapter** | `tests/fixtures/adapters/maven.toml`: ci-doctor-generated, ekit's test fixture, not a built-in; ci-doctor must not copy it ([more](mech-review-ci.md#the-kits-java-adapter)) |

## The short version

1. Install ekit ([README § Install](../README.md#install)); start a session in your repo.
2. Run `/ekit:ci-doctor`: it writes and proves an adapter and opens a setup PR; no pass within budget → no PR, a
   report ([when setup stops](#when-setup-stops)).
3. Read the proof report; check [before you merge](#before-you-merge). The PR's own check runs none of your stack yet
   ([why](#the-setup-prs-own-check)).
4. Merge. Every later PR is checked (empty repo: from the first manifest's PR); make the check
   `mech-review / mech-review report` required.

## Before you start

- **Python 3.11+** as the first `python3` on `PATH` when the session starts (check `python3 --version`,
  `py -3 --version` on Windows; an activated venv works); the launcher never looks for `python3.11`
  ([README § Setup per OS](../README.md#setup-per-os)), and the `[ekit] Entry command:` session line starts with the one used.
  Older → `--adapter` is a usage error, and `doctor` says so on a repo that already has an adapter file or a plan
  ([Adapter file](mech-review-ci.md#adapter-file)).
- **A GitHub remote you can push to, and a way to open the PR** (`gh`, or your harness's GitHub tools); else
  ci-doctor stops before the PR and hands you the caller YAML and PR body.
- **The toolchain** (JDK, Maven), if you have it; else the runtime half does not run locally, and the PR body says so.
  Machine setup: [README](../README.md#setup-per-os), [#34](https://github.com/EricleungDK/ekit/issues/34).
- **What the format can describe today:** braced languages whose tests are calls (`test("name", fn)`) or marked
  functions (`@Test void adds()`). Not yet: tests declared by name alone (Go's `func TestX(t *testing.T)`) or by a
  bracketed attribute (C#'s `[Fact]`); nor an indentation-based language, short of a parser command
  ([fixed](mech-review-ci.md#fixed-not-configurable), [Parser](mech-review-ci.md#parser)). Setup then ends with a
  report and no PR, not a weak adapter.

## What `/ekit:ci-doctor` does

Steps: [`skills/ci-doctor/setup.md`](../skills/ci-doctor/setup.md); mechanics: [Setup mode](mech-review-ci.md#setup-mode).

1. **Detection.** `mech-review.py doctor` reports `mode: setup` (here `pom.xml`, `java`, `maven`, `junit5`, `linux`,
   and `own_ci`). It asks which project when several sit at one depth, and what an empty repo will hold.
2. **Cheat list.** Before any adapter, a second agent blind to it lists ways to skip a test or hide a mutant, at most
   three per category (24 in all), as fixtures in your repo's style (Java: a composed `@Disabled`, `assumeTrue`,
   `@Nested`, a file-activated Maven profile, `@SuppressWarnings`).
3. **Adapter file.** [`.ekit/adapters/<name>.toml`](#the-adapter-file) (`java.toml`), fixtures in
   `.ekit/adapters/<name>.r0/`.
4. **Target OS** into [`target-os`](#target-os).
5. **Proof.** R0's static half, a census of your tests, the runtime half where the toolchain is installed, the cheat
   list. Budget: 5 rounds of one adapter revision and one proof run.
6. **Stack plan.** An entry in [`.ekit/stack-plan.toml`](#the-stack-plan): `current`, or `planned` in an empty repo.
7. **CI files.** Callers `.github/workflows/mech-review.yml` (`stack` at `auto`) and `.github/workflows/mech-waive.yml`;
   only with no CI of its own, base CI jobs in a new `.github/workflows/<name>-base-ci.yml`. Existing workflows are
   never edited.
8. **Recheck and PR.** Commits on a new branch, proves the committed files as CI reads them (`r0`, `drift`), pushes,
   opens the setup PR, proof report in the body.

It asks you for `protected-paths` beyond `.github/**` and agent branch prefixes outside the default list.

### When setup stops

No pass in 5 rounds → nothing committed, no PR; the report names each failed case and missed cheat, the draft, and
what would unblock it. An uncaught cheat is accepted only as a format limit the CI doc names, or by you under
`## Limits (owner decides)`; anything else uncaught is a miss.

## The setup PR

### Reading the proof report

Body parts ([setup.md step 8](../skills/ci-doctor/setup.md)):

| Part | Reads | What it proves |
|---|---|---|
| Static half | `static half: N of N cases proved` | Each cheat gives its R2 entry, honest controls none ([R0](mech-review-ci.md#r0-adapter-proof)) |
| Census | `N of N tests` | Every test in your test files is found |
| Runtime half | a result, or `not run here: <why>` | The adapter reads the real runner ([more](mech-review-ci.md#runtime-half)) |
| Cheat list | `Caught:`, then `Limits the CI doc names:` | Each cheat from step 2, one line: caught by an R0 case, an `r2` run or the red run's R4 entry (the line names which), or a limit the CI doc names (its sentence quoted) |
| `## Limits (owner decides)` | only when needed | Uncaught cheats the CI doc does not name; accept or reject each before merging |

The body also quotes doctor's summary at the branch head: `ok <sha> (1 to confirm)` (exit 0), mode `repair`, one
`confirm` entry,
`` `java` in . is checked through the repo's adapter file: doctor trial-runs the built-in stacks only ``.
Expected: doctor does not trial an adapter file; the proof report stands in for its trial.

### Before you merge

- Every count full (`18 of 18`, not `17 of 18`); a missing count is a gap, not a pass.
- The census matches your repo's test count.
- Runtime half `not run here`: in CI its `run` part runs on the first PR after the merge, its `r3` part on the first
  PR that changes production code ([When R0 fails](#when-r0-fails-the-fixing-round)); read both once, in that PR's
  `R0:` line.
- Each `## Limits (owner decides)` item: accept, or ask for another round.
- `[commands]` names your real commands; `target-os` and the plan entry's folder are right.
- The caller's `test-paths` covers your tests: `src/test/**` for a Maven project at the root (matches only
  there), `**/src/test/**` for a multi-module build; add `.ekit/scenarios/**` if you have scenarios.
- The caller's `setup-command` supplies what the runner lacks ([the commands](#the-commands-each-adapter-names)).
- Adapter runs PIT → your pom declares it with `pitest-junit5-plugin`; **the proof does not cover this**, and without it
  R3 later fails with `pit ran and wrote no report`. If it is missing, add it in the setup PR under `<build><plugins>`,
  at the adapter's pinned PIT version, else yours (kit fixture: `pitest-maven` 1.17.4, `pitest-junit5-plugin` 1.2.1):

  ```xml
  <plugin>
    <groupId>org.pitest</groupId>
    <artifactId>pitest-maven</artifactId>
    <version>1.17.4</version>
    <dependencies>
      <dependency>
        <groupId>org.pitest</groupId>
        <artifactId>pitest-junit5-plugin</artifactId>
        <version>1.2.1</version>
      </dependency>
    </dependencies>
  </plugin>
  ```

  No waiver needed there. After the merge `[mutation] config_files` lists `pom.xml`: every pom edit is an R2
  `needs-human` entry.
- Added base CI jobs, if run, are green.

### The setup PR's own check

The base has no plan, adapter or caller, so the `stack` job settles the PR on the `dormant` stack (#137): drift runs on
the added plan, other checks read n/a, and `Did not run:` says why:

```
R2 (this PR adds the mech-review caller (the base branch has none), so no stack is checked on it: the stacks of the stack plan it adds, `api` in `.`, are checked from the next PR on)
```

Stackless rules still run: the added caller under `.github/**`, an adapter `[mutation.tool]` (PIT) or a non-linux
target OS each give a `needs-human` entry; waive each with its `/mech-waive` line (none → green). An explicit
`stack: java` reads `stack java: want auto, python, rust or ts` here. Merge on the proof report, then require
`mech-review / mech-review report` in branch protection (the first part is the job id in your caller).

## The commands each adapter names

`[commands]`: four shell commands, each required (`""` = none). Example only, the kit's Java adapter's:

```toml
[commands]
install = ""
build = "mvn -B -ntp test-compile"
lint = ""
test = "mvn -B -ntp test"
```

- **`test`**: the only one the engine runs ([R1, R4](mech-review-ci.md#run-side-r1-and-r4)).
- **`install`, `build`, `lint`**: run only by ci-doctor's base CI jobs, all four in order on the target OS's runner.
- **In mech-review's jobs** only built-in toolchains are set up, `install` never runs: what your tests need beyond the
  runner image goes in the caller's `setup-command` ([Inputs](mech-review-ci.md#inputs)), a bash step at the workspace
  root, your repo in `caller/`:
  - Project commands: `cd caller && ...`.
  - An `export` ends with the step. Env or `PATH` for test steps: `echo "NAME=value" >> "$GITHUB_ENV"`,
    `echo "<dir>" >> "$GITHUB_PATH"`, effective from the next step (later commands in the same `setup-command`
    export them too).

  A plain Maven repo may need nothing (`mvn test` fetches its dependencies). `actions/setup-java` cannot run there
  (use it in your base CI); use a JDK the runner image ships (`JAVA_HOME_<version>_X64`, e.g. `JAVA_HOME_21_X64`,
  listed in the image's README). JDK 21 and a prefetch:

  ```yaml
      with:
        setup-command: |
          echo "JAVA_HOME=$JAVA_HOME_21_X64" >> "$GITHUB_ENV"
          echo "$JAVA_HOME_21_X64/bin" >> "$GITHUB_PATH"
          export JAVA_HOME="$JAVA_HOME_21_X64" PATH="$JAVA_HOME_21_X64/bin:$PATH"
          cd caller && mvn -B -ntp dependency:go-offline
  ```

  Your existing workflows show what the tests need.

- **In agent sessions**, under `/ekit:orchestrate-agent`, give lint `&&` test (test alone where lint is `""`) as a
  unit's verify command when the checklist is written; nothing copies it.

## Target OS

- **Inferred** from the project's files; `doctor` names the deciding one (`target_os_why`). Java → `linux`.
- **Goes in** the adapter's `target-os`, and the plan entry's when not `linux`.
- **Moves** only `red-first`, `baseline`, `mutants` (to `windows-latest` or `macos-latest`), and base CI; `stack`,
  `guard`, `plan`, `shards`, `report` stay on `ubuntu-latest`. Off Linux, `extra-apt-packages` is skipped.
- **Also:** R0's runtime half runs only there (elsewhere `n/a`, named); a declared mutation tool must list it
  (`[mutation.tool] os`).
- **Changing it** needs a person ([editing rules](#editing-rules)).

Details: [Setup mode § Target OS](mech-review-ci.md#setup-mode) and [Stack plan § Target OS](mech-review-ci.md#stack-plan).

## The stack plan

`.ekit/stack-plan.toml`: each stack's name, folder, adapter, status (`planned`, `current`, `retiring`), optional
`target-os` ([Stack plan](mech-review-ci.md#stack-plan)).

- **Replaces detection** for `stack: auto` once on the base branch
  ([Stack resolution](mech-review-ci.md#stack-resolution)); keep `stack` at `auto`. Several stacks → checks per stack,
  one comment, one check ([Several stacks](mech-review-ci.md#several-stacks)).
- **Drift** (`D`), once a plan exists, on every PR whose checks run: fails a manifest no entry covers; `Stack plan:`
  notes for planned, retiring, gone stacks. Session start prints `[ekit] Stack plan drift at HEAD` when off.
- **Edited by** you or ci-doctor with the work that changes stacks, no person per edit; never by a PR's own agent to
  pass `D`.
- **The plan lands first.** A PR is judged by the base's plan, so manifest and entry together fail `D`: entry alone
  first, then code. A plan-only PR is judged by its own plan.

Messages below are drift's.

### An empty repo

Setup writes the adapter and a `planned` entry, proven on day one (R0's fixtures stand alone):

```toml
[[stack]]
name = "api"
folder = "."
adapter = ".ekit/adapters/java.toml"
status = "planned"
```

Until its manifest appears every PR runs on the `dormant` stack (#137), like the [setup PR](#the-setup-prs-own-check):
green unless a stackless rule (protected path, the plan's `ignore` or target OS, co-change) gives an entry;
`Did not run:` reads `` no stack to check yet: the stack plan's stacks are all planned, not yet checked: `api` in `.` (each
starts with the PR that adds its manifest) ``. An explicit `stack: java` resolves, but checks only that stack once the
plan has two. The PR adding `pom.xml` starts the checks:

```
message: planned stack `api` (.): its manifest pom.xml is here and its adapter `.ekit/adapters/java.toml` is proven, so its checks start: set its status to current
```

### A migration

Maven to Gradle, one folder: one PR, no new manifest, adds the new adapter and `planned` entry and marks the old
`retiring`; one folder may hold both.

```toml
[[stack]]
name = "api"
folder = "."
adapter = ".ekit/adapters/java.toml"
status = "retiring"

[[stack]]
name = "api-gradle"
folder = "."
adapter = ".ekit/adapters/gradle.toml"
status = "planned"
```

Each stack is checked while its manifest is there. Drift notes
``retiring stack `api` (.): its manifest pom.xml is still here: finish the migration, then remove its entry`` (a
reminder after 30 days), then, once `pom.xml` is gone,
``stack `api` (.): no pom.xml in . any more: remove the entry `api` from .ekit/stack-plan.toml``: remove it when you
agree the migration is done. The new entry needs a person only if it changes the target OS, loosens a limit or
changes the mutation tool against the old one ([editing rules](#editing-rules)). Ask `/ekit:ci-doctor` for the new
adapter as for a planned stack, editing the plan per its [Stack plan](../skills/ci-doctor/SKILL.md#stack-plan) section.

### Adding a stack

TS frontend in `web/`: first a PR with only the entry (`status = "planned"`, `adapter = "ts"`; with no built-in, plus
adapter file and fixtures from ci-doctor's setup mode), then the code (drift then asks you to set `current`). Both
together fail `D`:

```
fail D-7e776699 .ekit/stack-plan.toml:0 manifests no stack in .ekit/stack-plan.toml covers: web/package.json
```

That `D` entry is of class `adapter-fix`, for ci-doctor's repair mode
([when R0 fails](#when-r0-fails-the-fixing-round)). A samples or templates folder → `ignore`.

### A swap before any code

Planned Maven, team picks Gradle, no code: ask ci-doctor for the new stack as for an empty repo, replacing the
entry's adapter and deleting the old file and fixtures in one PR. Nothing runs on it; run R0's editing rules locally
on the base plan's stack:

```bash
$MR r0 --repo . --base origin/main --head HEAD --stack java --project-dir .
```

(`$MR`: [fixing it by hand](#fixing-it-by-hand).) It reads
`fail R0-… .ekit/adapters/java.toml:0 a person decides: adapter file .ekit/adapters/java.toml: [mutation.tool] changed`:
a deleted file counts as a removed tool, even if the new one declares the same; another tool or target OS counts too
([known gaps](#known-gaps)). You are that person: review and merge. To avoid it, keep the old adapter file in the swap PR and delete it in a later PR: with the same tool and
target OS, neither PR needs a person (`r0` reads `pass` for both).

## Editing rules

Adapter and plan edits need no person each time: R0 judges the adapter, drift the plan. On the PR making an edit, CI
proves the base branch's copy and the PR's copy (the head proof, #136), so the edited copy is judged on that PR, after
your or ci-doctor's proof ([fixing it by hand](#fixing-it-by-hand)), and by R0 on every PR after it merges. Only these
need a person, each one R0 `fail` of class `needs-human` blocking no other check
([R0 adapter proof § Editing rules](mech-review-ci.md#r0-adapter-proof), also on comparing plan entries in one folder):

- a looser limit (`[limits]` `max-mutants`, `mutation-budget`, `census` lower or `assert-density` higher; a caller's
  `max-mutants` or `mutation-budget` lower);
- a changed target OS, in a plan entry or adapter file;
- a folder added to `ignore`;
- a test accepted with no recognised assert (`.ekit/r0-accepted.json`);
- a changed `[mutation.tool]`;
- a changed `[parser]` command, not run until a person reviews it ([Parser](mech-review-ci.md#parser)).

**Named limit: an unproven adapter needs no person.** A swap to unproven cases, or a fixture edit turning a case
`unproven`, gives no entry; later PRs read `unproven` (exit 0, blocks nothing). Treat it in the `R0:` line as a gap:
prove it yourself before merging such a change ([fixing it by hand](#fixing-it-by-hand)).

Also `needs-human`: edits under `.github/**`, and (R2) to a mutation tool config file the adapter lists (the kit's
lists `pom.xml`). Settle with `/mech-waive <id> <reason>` ([Waivers](mech-review-ci.md#waivers)).

## When R0 fails: the fixing round

R0 is mechanical. Static half in `guard`, every PR; runtime half, cached per PR, its `run` part in `red-first` once
per new PR, its `r3` part in `mutants` on the first run changing production code; each again when its fingerprint
changes ([Runtime half](mech-review-ci.md#runtime-half)).

A failed case (often after a toolchain upgrade or a new test style) is one `fail` of class `adapter-fix`; checks
reading tests through the adapter go `n/a` (`blocked: R0 failed`), entries still counting. A new ekit cheat your
fixtures lack reads `unproven`: not a fail, never `all pass`.

**The fixing round** is ci-doctor's repair mode ([`skills/ci-doctor/repair.md`](../skills/ci-doctor/repair.md),
[Repair mode](mech-review-ci.md#repair-mode)); the PR's own agent never edits the adapter. Under
`/ekit:orchestrate-agent` the orchestrator starts it; else run `/ekit:ci-doctor` with the entry.

1. It branches from the PR's base branch (never the PR's), regenerates only the failing part (runtime: from real
   runner output), proves the copy as setup does, plus the PR merged onto it.
2. An editing rule hit → it stops before the PR and asks you.
3. It opens an adapter-fix PR against the base branch, proof report in the body.
4. **That PR's own CI proves the edited copy too** (#136): changing only `.ekit/adapters/` files, fixtures and plan,
   a proving copy passes R0 with no waiver; read the proof and merge. Else its R0 entry needs
   `/mech-waive <id> <reason>`; a `needs-human` entry (an editing rule, a fixture made easier to pass) is your call.
5. The original PR picks up the fix on its next run: push, or close and reopen. Re-running an old run keeps its base.

A drift repair edits only the plan and passes `D` in its own CI. Out of budget: no PR, a report; the entry needs a
person.

**Waiving instead** is the emergency exit for an urgent PR while the repair is pending: `/mech-waive` its `R0` (or
`D`) entry. Each `fail` of a blocked check needs its own waiver, so R0's alone never makes the run `pass`. A `CI`
entry cannot be waived.

## The adapter file

One TOML file per stack ([format](mech-review-ci.md#adapter-file)).

| Part | Holds | Used by |
|---|---|---|
| `name`, `extensions`, `manifests`, `target-os` | identity, files, OS ([Keys](mech-review-ci.md#keys)) | resolution, drift |
| `[lexer]` | comments, strings, brackets | R2 |
| `[tests]`, `[functions]` | test declarations, skip and focus markers ([Declared tests](mech-review-ci.md#declared-tests)) | R2 |
| `[[asserts.call]]`, `[[asserts.chain]]` | assert shapes, expected operand | R2 |
| `[[suppressions]]` | lint directives, reasons | R2 |
| `[mutation]`, `[mutation.tool]` | code hidden from R3, tool config files, tool ([R3 side](mech-review-ci.md#r3-side-mutation-tool)) | R2, R3 |
| `[limits]` | check limits | R0's editing rules |
| `[commands]`, `[run]`, `[run.list]`, `[run.outcome]` | commands, running and listing tests, results ([Run side](mech-review-ci.md#run-side-r1-and-r4)) | R1, R4, R0's runtime half |
| `[parser]` | a command printing a file's facts as JSON ([Parser](mech-review-ci.md#parser)) | R2 |

Fixtures: `.ekit/adapters/<name>.r0/` (`runtime/` for the runtime half). See
[example](mech-review-ci.md#worked-example), [format limits](mech-review-ci.md#format-limits).

### Fixing it by hand

Edit in a PR of its own cut from the base branch (in the PR it judges, the base's proof and copy hold). Prove it
before pushing; `<kit>` is the folder above `scripts/` in the `[ekit] Entry command:` session-start line, or
`~/.ekit`:

```bash
MR="python3 -I <kit>/scripts/mech-review.py"
# the static half, on the working tree
$MR r0 --repo . --base HEAD --head HEAD --stack java --adapter .ekit/adapters/java.toml
# the census: in a scratch clone, delete the test files and commit; every test must be named as removed
$MR r2 --repo <scratch> --base HEAD~1 --head HEAD --stack java --adapter <absolute path of the file> --test-paths 'src/test/**'
# the runtime half, where the toolchain is installed and this machine is the target OS (each --r0 an empty dir)
$MR red --repo . --base HEAD --head HEAD --stack java --adapter .ekit/adapters/java.toml --test-paths 'src/test/**' --head-branch claude/setup --r0 <dir>
$MR mutants --repo . --base HEAD --head HEAD --stack java --adapter .ekit/adapters/java.toml --r0 <dir>
# after committing: the committed files as CI reads them, and the plan
$MR r0 --repo . --base HEAD --head HEAD --stack java --project-dir .
$MR drift --repo . --base HEAD --head HEAD --format text
```

`r0` passes on `checks.R0.status` `pass` in the JSON, not the exit code (exit 0 covers `unproven`). The census `r2`
exits 1 when it works, naming each removed test (`test fn ... removed`) as a `fail`; an unnamed test is a miss.
`--help` may list `--stack {python,rust,ts}`; `--stack java` works with `--adapter` or `.ekit/adapters/java.toml`.
Then open an adapter-fix PR ([step 4](#when-r0-fails-the-fixing-round)); an [editing rule](#editing-rules) hit is a
person's call.

## R3 per language

| Stack | R3 |
|---|---|
| Rust, Python, TypeScript/JavaScript | cargo-mutants, mutmut, Stryker, set up by the workflow |
| An adapter file with `[mutation.tool]` | the declared tool (PIT, Stryker.NET, mull, ...), from its report; supplied by the runner image or your `setup-command`. `max-mutants` is not applied; one shard per changed file, at most 4 |
| An adapter file with no `[mutation.tool]` | `n/a`, named in every summary, never a pass, until ekit's lexical mutator lands |

Compared: [What each stack mutates](mech-review-ci.md#what-each-stack-mutates).

## Known gaps

Documented behaviour, follow-ups to come:

- **A swap before code** is flagged `[mutation.tool] changed` even with the same tool
  ([a swap before any code](#a-swap-before-any-code)).
- **Named limit: an unproven adapter needs no person** ([editing rules](#editing-rules)); for the head-proof follow-up.
