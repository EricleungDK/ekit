# mech-review CI (adopters)

mech-review checks every pull request (PR) of your repo with a plain program, no AI model. It is a reusable GitHub workflow, `EricleungDK/ekit/.github/workflows/mech-review.yml`, that a small workflow file in your repo (the **caller**) calls. Each run leaves one comment on the PR, which later runs edit, and one check result you can require before a merge.

The checks have short names: **R0** (does ekit read your language correctly?), **R1** (does a new test fail on the old code?), **R2** (was a test deleted or weakened?), **R3** (do the tests notice when the changed code is broken on purpose?), **R4** (does each new test pass every time?) and **D** (does the stack plan cover every project?). An **entry** is one finding. More words: [README § Words used here](../README.md#words-used-here). The rules behind the checks: [testing standard](testing-standard.md).

A run has eight jobs. GitHub shows each one as `<caller job id> / <job name>`. The callers on this page name their job `mech-review`, so you see:

| Check name on GitHub | What the job does | Runs the PR's code | Needs your toolchain | Artifact |
|---|---|---|---|---|
| `mech-review / mech-review stack (auto)` | Settles the stack (language and tools), the project folder and the target OS, with git only. | no | no | none |
| `mech-review / mech-review guard (R2)` | R2, the [co-change rules](#co-change-rules), the [drift check](#stack-plan) D and [R0's static half](#r0-adapter-proof), from git diffs. | no ([one exception](#security-and-trust)) | no | `mech-review-json`, `mech-review-drift-json` |
| `mech-review / mech-review red-first (R1, R4)` | Builds and runs the PR's new and changed tests. | yes | yes | `mech-review-red-json` |
| `mech-review / mech-review plan (R3 runs?)` | Decides, with git only, whether R3 runs: it does when a production file changed. | no | no | none |
| `mech-review / mech-review baseline (R3, once)` | Runs your tests once on the PR's code as it is (Rust, Python) and sets how many shards R3 gets. | yes (Rust, Python) | yes (Rust, Python) | `mech-review-baseline-json` |
| `mech-review / mech-review shards (R3, several stacks)` | Collects the shard counts when the repo has several stacks. | no | no | none |
| `mech-review / mech-review mutants (R3 shard 0)` | R3 on the changed code. A **shard** is one of the parallel jobs that share the work: at most 4, `shard 0` to `shard 3`. | yes | yes | `mech-review-mutants-<shard>` |
| `mech-review / mech-review report` | Merges the results, writes the comment and sets the check. Runs even when another job failed. | no | no | `mech-review-mutants-merged-json` |

- **Require only `mech-review / mech-review report`.** It is never skipped on a `pull_request` run; the others can be.
- A skipped job can show its name unexpanded, such as `mech-review / mech-review mutants (R3 shard ${{ matrix.shard }})${{ matrix.label }}` or `mech-review / mech-review baseline (R3, once)${{ matrix.label }}`. That is normal when no production file changed. A repo with one stack always shows `shards` as skipped.
- `red-first`, `baseline` and `mutants` run on the stack's target OS. It comes from the base branch's [stack plan](#stack-plan), else from the adapter file's [`target-os`](#keys), else it is Linux. `linux` is `ubuntu-latest`, `macos` is `macos-latest`, `windows` is `windows-latest`. The other jobs run on `ubuntu-latest`.
- A repo with several stacks, listed in a [stack plan](#stack-plan), gets one set of checks per stack and still one comment: [several stacks](#several-stacks).
- Python runs also upload `ekit-r3-stats`, which `baseline` hands to the `mutants` jobs.

## Quick start

1. **Run doctor.** It finds your project, runs its tests once in a throwaway checkout, and tells you which inputs to set. It writes nothing to your checkout.
   - In Claude Code: `/ekit:ci-doctor`. It runs doctor, writes both callers and opens the PR of step 4 for you; a person merges it.
   - Without the plugin, from a checkout of ekit at `<kit>`:

     ```
     python3 -I <kit>/scripts/mech-review.py doctor --repo <repo>
     ```

   - Exit 0: no `fail` entry. Exit 1: at least one `fail` entry. Exit 2: wrong arguments or a git error. Before the caller exists, exit 1 is expected: the entry says there is no caller.
   - `inputs`: the values to put under `with:` in the caller.
   - `entries`: the problems found, each with a `hint` that says how to fix it. Doctor reads the last commit, so commit a fix before you run it again.
   - `trial`: what happened when doctor ran things. `tests` is the result of your test suite, `command` the command it used, and `mutation_tool` whether R3's tool is on this machine (`absent` is fine: CI installs it). Python also has `trial.sandbox`: the same suite inside [R3's copy of your project](#python-r3-mutmut).
2. **Add the `mech-review` caller**, `.github/workflows/mech-review.yml`: copy the block for your language from [Caller](#caller).
3. **Add the `mech-waive` caller**, `.github/workflows/mech-waive.yml`: copy it from [Waiver re-run](#waiver-re-run). It lets a waiver comment refresh the check by itself.
4. **Open a PR with both files.** Its check goes red with `needs-human`. That is by design: the PR changes `.github/**`, and a person must approve such a change. Each changed file there has an entry of its own, so this PR has two.
   1. Read the change.
   2. Copy the block under "All fail entries at once" in the comment: one `/mech-waive` line per entry. Replace the placeholder in **every** line with your reason and post the block as one PR comment. An entry without a waiver keeps the check red.
   3. Re-run the failed `report` job by hand in the Actions tab. The `mech-waive` caller cannot do it yet: GitHub runs it only once it is on the default branch.
   4. Merge when the check is green.
5. **Require the check** `mech-review / mech-review report` in branch protection. The part before the slash is the job id in your caller: with `jobs: review:` the name is `review / mech-review report`.
6. **Choose how to follow versions.** `@v0` in the caller follows ekit's releases; an exact tag such as `@v0.2.4` stays on one release until you change it.

Your language is not Rust, Python, TypeScript or JavaScript: [adding a language](adding-a-language.md) goes from install to a merged setup PR. For Gradle and Swift projects, doctor reads the test framework and the target OS from the build files with comments removed. It does not see Groovy's `/.../` (without a leading `~`) and `$/.../$` as strings, so a `/*` inside one drops the lines up to the next `*/`.

## Caller

Copy the block for your stack to `.github/workflows/mech-review.yml`, then adjust `with:` to what doctor printed under `inputs`.

**Rust**

```yaml
name: mech-review
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  mech-review:
    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0
    with:
      stack: rust
      test-paths: |
        tests/**
      protected-paths: |
        .github/**
```

**Python**

```yaml
name: mech-review
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  mech-review:
    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0
    with:
      stack: python
      test-paths: |
        tests/**
      protected-paths: |
        .github/**
      # only when the tests need the project installed; your repo is in the folder caller/
      setup-command: python3 -m pip install -e caller
```

The workflow installs only the project folder's `requirements*.txt`, not what `pyproject.toml` lists. When your dependencies stand only there, keep the editable install, which brings them; test extras need `-e 'caller[test]'`, with the name of your extra.

Remove `setup-command` when your tests import the code from the checkout and `requirements*.txt` lists what they need. Change it when the package is in a `src/` folder: an editable install would make R1 test the PR's code where it must test the old code. Set pytest's own `pythonpath` instead, and get the dependencies from a `requirements*.txt` or by name (`setup-command: python3 -m pip install requests`):

```toml
[tool.pytest.ini_options]
pythonpath = ["src"]
```

**TypeScript and JavaScript**

```yaml
name: mech-review
on:
  pull_request:
permissions:
  contents: read
  pull-requests: write
jobs:
  mech-review:
    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0
    with:
      stack: ts
      # test files beside the code; with all tests in one folder, `tests/**` is enough
      test-paths: |
        src/**/*.test.ts
        src/**/*.test.tsx
        src/**/*.test.js
        src/**/*.test.jsx
        src/**/*.test.mjs
        src/**/*.test.cjs
      protected-paths: |
        .github/**
```

**A project in a subfolder.** Set `project-dir`. The tests and R3 run there, but globs still start at the repo root, and results name files from the repo root (`crates/app/src/x.rs`):

```yaml
    with:
      stack: rust
      project-dir: crates/app
      test-paths: crates/app/tests/**
```

**Setup on the runner.** Use `setup-command` for what a test needs beyond `extra-apt-packages`, for example the AppArmor setting that bubblewrap needs:

```yaml
    with:
      setup-command: sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 || true
```

**Triggers.**

- Keep `pull_request`. On `pull_request_target` or `merge_group` the `report` job is skipped, and GitHub reads a skipped required check as a success.
- Optional: add `push: branches: [main]` (your default branch) under `on:`. That run posts no comment. It only stores R0's result, so that new PRs do not have to prove it again ([in the workflow](#runtime-half)).

**`stack`.** You may leave it out: the default `auto` finds a single project. Set, CI keeps running on the day a second project appears.

**Versions.** `@v0` moves to each new ekit release, so you get it on the next PR run without a change in your repo; pin an exact tag such as `@v0.2.4` to stay on one release. How a release moves the tag: [release.yml](../.github/workflows/release.yml). ekit's scripts always run at the version your caller names, never from your checkout.

## Inputs

| Input | Default | Use |
|---|---|---|
| `stack` | `auto` | `auto`, `rust` (cargo test, cargo-mutants), `python` (pytest, mutmut) or `ts` (vitest or jest, Stryker). It picks the checks' tools and the toolchain of `red-first`, `baseline` (Rust, Python) and `mutants`. |
| `test-paths` | `tests/**` | Globs of your test files, one per line. Every other source file of your stack counts as production code. |
| `protected-paths` | `.github/**` | Globs, one per line. Each changed file under them gives its own `fail` entry, which only a person can let through (`needs-human`). |
| `agent-branch-prefix` | `agent/`, `claude/`, `codex/`, `copilot/`, `cursor/` | One prefix per line: R1 runs only on PR branches that start with one, and `*` means every branch. Your value replaces the whole default list. |
| `mutation-budget` | `10` | Minutes R3 may take in each `mutants` job, and in `baseline`. When the time runs out, R3 is [`partial`](#partial), or `fail` if a problem was already found. |
| `max-mutants` | `40` | The most mutants (small deliberate breaks) R3 tests per PR, riskiest first. The rest stay untested and R3 is [`partial`](#partial). |
| `extra-apt-packages` | empty | Packages to install with apt, separated by spaces, before the tests in `red-first`, `baseline` (Rust, Python) and `mutants`. Linux only: skipped on macOS and Windows. |
| `project-dir` | `.` | The folder of your project under the repo root; R1, R3 and R4 run there. The globs of `test-paths` and `protected-paths` still start at the repo root. |
| `setup-command` | empty | A bash command run before the tests in `red-first`, `baseline` (Rust, Python) and `mutants`, after `extra-apt-packages`. If it fails, the job stops, and the comment gets a `CI` entry for each job that stopped. |
| `mutant-timeout` | empty | Seconds R3 gives the tests for one mutant: Rust derives it from your test time, TypeScript uses 120. Python ignores it, because mutmut sets its own limit. |
| `rust-toolchain` | `stable` | Rust version for `red-first`, `baseline` and `mutants`. Set for example `1.96.0` to pin it. |

In globs, `**` matches any depth and `*` one path segment.

More on some of them:

- **A `stack` you set** is used as it is.
- **`stack: auto`** looks for one project in the tracked files, with git only: `Cargo.toml`; `pyproject.toml`, `setup.py` or `setup.cfg`; `package.json`.
  - The shallowest one counts. Folders of tests, fixtures, vendored code and build output are skipped, as `doctor` skips them.
  - It looks at the PR's base and at its head. If it finds several projects, none, or not the same one on both, no check runs: the comment names what it found and asks for `stack` and `project-dir`. It never guesses.
  - With `project-dir` set, only that folder is read.
  - With a [stack plan](#stack-plan) on the base branch, the stacks come from the plan and nothing is detected. Without one, your own adapter files in `.ekit/adapters/` take part: [stack resolution](#stack-resolution).
- **`test-paths` and scenarios.** `.ekit/scenarios/**` (scenarios of the taste-it skill) always counts as test code, whatever you set. `doctor` still gives an `env` entry when `test-paths` does not cover a scenario file of your stack; add the glob to clear it, as ci-doctor does.
- **`project-dir`.** With `stack: auto` and `.`, the folder found is used; a folder you set is never replaced, and a `.` you write yourself is the same as the default. A value with `..` or a leading `/` is a usage error.
- **`mutation-budget`.**
  - It never crashes the run.
  - R3 takes about the baseline once plus the budget per shard. Shards run side by side, so four shards do not take four budgets.
  - A baseline that does not finish: Rust reads `n/a`; Python goes on with one shard per changed file and says why.
  - Python's `baseline` can spend it twice, on mutmut's listing and on a separate run of the suite when the listing gave no test times.
- **`max-mutants`** counts mutants for Rust and Python, and picks changed lines for TypeScript: [R3 cap, risk order and shards](#r3-cap-risk-order-and-shards).
- **`mutant-timeout`** never limits the baseline, only `mutation-budget` does. How Rust derives it: [Rust R3](#rust-r3-cargo-mutants).

### Linked issues and removed tests

This needs no input. A PR that removes a test gets a `fail`. When the issue it closes really asks for that, the entry becomes a `confirm`, which a reviewer decides. Two things are needed:

- The PR body closes the issue with a GitHub keyword: a form of `close`, `fix` or `resolve`, in any case, with or without a colon, before `#N`, `owner/name#N` of this repo, or the issue's URL.
- A commit message of the PR has the line `spec: #N reverses <name>`, one per removed test. `<name>` is the test name as R2 prints it (`Class::test_fn` in Python, the qualified name elsewhere).

The rules:

- Not read: a keyword inside code or an HTML comment, an issue of another repo, and an issue linked only in the sidebar. An edited PR body counts from the next push. It comes with the run's event, so no extra permission is needed.
- The entry then reads "test `<name>` removed, spec #N reverses it" (key `spec-removed:<name>`). Several issues name the same test: the lowest number counts.
- It stays a `fail` when the issue is not linked, the name differs, or tests of that name were removed from several files.
- The reviewer confirms only with a quoted sentence of the issue that reverses what the test asserted, and otherwise restores the test. The line waives nothing ([waivers](#waivers)).

### Local CLI only (not workflow inputs)

You can use these when you run ekit's scripts yourself. A caller cannot set them.

- `--test-cmd` of `mech-review.py` (local CLI only) replaces the test command of R1 and R4. Python: with a command that contains `unittest`, tests get dotted names. TypeScript: a vitest command gets `run` inserted, and one that contains `jest` gets jest's arguments.
- `--agent-prefix` is `agent-branch-prefix` on the command line. It can be repeated.
- `--linked-issue N` (or `#N`, a whole number from 1) names one closed issue. It can be repeated, and only `r2` and `all` take it; it is a usage error elsewhere. The workflow passes one for each issue the PR body closes.
- `MECH_COMMENT_AUTHOR` (local CLI only), an environment variable of `mech-comment.py`, names another account whose comment is edited. The default is `github-actions[bot]`.

## Result

The `report` job writes one comment on the PR and sets the check. The comment has a summary line, a table of entries (id, severity, file and line, problem, forbidden shortcut) and the full result as JSON.

**When the check is red.** One `fail` entry, or one check with status `fail`, makes it red. `confirm` and `waived` entries do not.

| You see | It means |
|---|---|
| `fail` | A rule is broken. It blocks until the code is fixed or a person [waives](#waivers) the entry. |
| `needs-human` | A `fail` that only a person can settle, such as a change under `protected-paths`. The headline says it when every `fail` entry is one; the JSON still says `severity: fail`. |
| `confirm` | A reviewer has to look and decide. It does not block. |
| `waived` | A person let the entry through, with a reason. |
| `CI` entry | A job left no usable result: it crashed, wrote no JSON, or its result is for an older commit. Its checks fail; the entries of the other jobs still show. |
| `n/a` | The check did not run, usually because a tool is missing. It is not a pass, and it does not block. |
| `skipped` | The check had nothing to do: R1 on a branch without an agent prefix, or R1 and R3 when no production file changed. |
| `unproven` | R0 only: a case has no fixture to prove it with ([R0](#r0-adapter-proof)). |

**The summary line.**

- `all pass <sha>`: every check ran and passed, and there is no entry.
- `pass <sha> (0 fail, 1 confirm; ran: R1 R2 R4; skipped: R3)`: nothing blocks, but not every check ran.
- `partial: R3 (tested/total)` or `n/a: R3` inside the brackets: R3 is not a full pass, and the line never says `all pass`.
- R0 comes first when the guard ran it (`ran: R0 R1 R2 R4`). D is named only when the base or the head has a stack plan. `all pass` needs both where they apply.

**Lines under the headline.**

- `Did not run: R3 (no Cargo.toml in .: set project-dir)`: each `n/a` check, its cause and what to do. A missing toolchain points to `setup-command`, a missing project file to `project-dir`.
- `R0:` with R0's note, and one `Stack plan:` line per message of the [drift check](#stack-plan).
- `R3 timing:` and the lines that belong to it: [Timing](#timing).
- `Waiver ignored:` with the reason, for a waiver that did not count.

**What to expect.**

- A missing project file: for Rust and Python, R3 is `n/a` and the note says `set project-dir`. For Rust, R1 and R4 `fail` too, because no test can run without a `Cargo.toml`; Python tests can run without a project file. For TypeScript, the install step stops the jobs, and the comment shows `CI` entries.
- On a PR from a fork or from Dependabot, GitHub gives a read-only token and answers 403 to the comment. The job then warns and puts the result in the job summary. The check still passes or fails on the result, and waiver comments are still read.
- When you push again during a run, the older run leaves the comment alone. The newest push owns it.
- `confirm`, `waived` and other rows are folded under their count (`44 confirm entries`, `1 waived entry`, `N other entries`), and so are the `Waived:` lines (`23 waived: who and why`). `fail` rows, `Waiver ignored:` and the ready-made waiver lines stay open. The JSON is folded at the end (`JSON (full result)`).

### Partial

`partial` is a status of R3. It means: R3 ran and found no missed mutant so far, but part of the changed code was not tested. The summary shows how much (`tested/total`), or `?` where the number is unknown.

- It does not block. The check stays green, but the result is never `pass` for R3 and never `all pass`. The reviewer reads the count.
- As soon as one mutant is found MISSED, R3 is `fail`, budget or not.
- It adds one `confirm` entry per run, class `agent-fixable`: `R3 partial: <untested>/<total> mutants untested: <causes>`. It says `total unknown` when the list of mutants was never written. The entry's id stays the same across pushes, counts and causes. With several shards, the one entry names the causes of all of them.

The causes, in the order the entry names them:

| Cause | What to do |
|---|---|
| `past the cap` | More mutants than `max-mutants`. Make the PR smaller, or raise `max-mutants` for a deliberate deep run. Python: `scripts/mutant-count.py --base <ref>` with the workflow's `--test-paths` and `--max-mutants N` counts them before the push (R3's pinned mutmut, none run) and exits 1 over N. |
| `budget hit` | Time ran out. Make the PR smaller, then make the tests faster or narrower, and raise `mutation-budget` last. |
| `N unconfirmed survivors` | Python: mutants that no test has caught, but that could not be tried in full. Each has its own entry: add a test that kills it. |
| `left unrun by the mutation tool` | None of the above. The note of R3 and the job log say why. |

What to read for your language: Rust [Timing](#timing), [Python](#python-timing), [TypeScript](#typescript-timing).

### What the rules count

- **R1** puts the PR's test files (those in `test-paths`) on top of the base branch's code and runs the new and changed tests there. At least one must fail.
  - A test that does not build there counts as failing. Every other file comes from the base.
  - A new dependency is missing on the base for Rust only, whose `Cargo.toml` is the base's, so the test fails there. Python and TypeScript run with the packages installed for the PR's code, so a new dependency alone does not make a test fail.
  - A test in a file outside `test-paths` is not run on the base. The note counts it (`N in files outside test-paths: not run there`), and R4 still runs it. At least one failing test must be in `test-paths`.
  - R1 needs the PR's branch name, which the workflow passes. Without it R1 is skipped and says so.
- **R2** reads a renamed test as a rename, not as a removal:
  - its asserts reappear unchanged in a new test: no entry;
  - its body, asserts aside, matches a new test's: one `confirm`;
  - a short test renamed inside its class or `describe`: one `confirm`, when three things hold. The two names share at least 3 words and two thirds of the longer name's words. The new test has no fewer asserts. Its asserts name at least half of the identifiers the old ones named (string literals, keywords and assert words aside).

  The full table: [testing standard § 3](testing-standard.md#3-forbidden-cheats).
- **R3** measures the tests on changed production code only. A MISSED mutant is a break no test noticed. It stays a `fail` until a test catches it or the code changes. If the break changes nothing anyone can observe (an equivalent mutant), assert what the code really does, or a person [waives](#waivers) it.
- **R4** runs each new or changed test 5 times on the PR's code. A test that never ran reads ``test `<name>` did not run at head``, not flaky. The hint lists why: not collected, filtered out or renamed. The forbidden move is `a check that did not run`. The entry's key still starts with `flaky:`, so its id and older waivers hold.

### Reading a run

From a terminal, with `gh` logged in:

```
python3 -I <kit>/scripts/mech-summary.py <run-id | PR number | #N | PR URL> [--repo OWNER/NAME]
```

- It downloads the run's artifacts and prints the summary line, each check's status and note, each shard's note, and the `fail` entries by file, merged as the `report` job merges them. Waivers are not applied.
- For a PR it takes the run of the newest `mech-review report` check. A run still in progress gives a note and exit 2, not a result.
- `--dir DIR` reads artifacts you already downloaded.
- It reads `mech-review-json` (R2), `mech-review-red-json` (R1, R4), `mech-review-baseline-json`, `mech-review-mutants-K` (one per shard) and, when the run has it, `mech-review-mutants-merged-json` (R3 merged).
- The list of jobs tells a skipped baseline (no production file changed, so R3 is skipped) from one that left no JSON (R3 fails, as in the comment).

With several stacks, every artifact name but the drift result's also carries the stack's place and name: `mech-review-json-0-api`, `mech-review-mutants-1-web-0`.

The merged R3 artifact comes from this step of the `report` job, right after `merge mutants (R3, baseline and shards)`. It holds the result of a one-stack run (`mutants-merged.json`), not the `mutants-merged<key>.json` files of a run with several stacks:

```yaml
      - name: upload merged mutants result
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: mech-review-mutants-merged-json
          path: mutants-merged.json
          if-no-files-found: ignore
          overwrite: true
```

Three more scripts serve agents and the people who run them.

**`scripts/verified-commit.py [--allow-behind] [--expect SHA] RESULT WORKTREE`** checks that a result describes the commit you are about to act on.

- `RESULT` is the JSON `mech-review.py` prints (`-` reads stdin). Its `head` must be the worktree's HEAD and, when the branch is pushed, the tip of the branch that a push updates. The remote itself is asked (`git ls-remote`).
- That branch has the same name on the remote git pushes to (`branch.<name>.pushRemote`, `remote.pushDefault`, `branch.<name>.remote`, else the only remote or `origin`). It has another name only where git is set to push to one: by a `remote.<name>.push` refspec whose source is this branch, `HEAD` or a pattern, or, with no push refspec, by `push.default` `upstream`. The branch it was made from does not count: `git checkout -b fix origin/main` makes `main` the upstream of `fix`, and `origin/fix` is still the one compared.
- A detached HEAD, a missing remote, or a branch the remote does not have counts as not pushed.
- `--allow-behind` also accepts a remote tip that is an ancestor of the result's head: fixes checked but not pushed yet. A tip this clone does not have is refused: fetch and run it again.
- `--expect SHA` (full or short) names the head of the review request, which must be the result's head too.
- Exit 0: the same commit. Exit 1: another commit, both named. Exit 2: no answer, with the reason. The result does not read or has no commit SHA as `head`, the path is no git worktree, `--expect` names no commit, or the remote cannot be asked.
- `ekit mech-head` runs it with `--expect`, before the review and before a push.

**`scripts/orch-status.py <worktree>...`** shows the CI state of a worktree's PR through GitHub's REST API only, because cloud sessions refuse GraphQL, which `gh pr checks` uses. It takes the PR of the branch (an open one first) and counts the latest check runs and commit statuses of its head commit, on every page, as `gh pr checks` does: pass, fail, pending, skipping, cancel.

**`scripts/rounds.py`** (`ekit rounds`) decides whether an agent may start another fix round:

```
rounds.py --repo <checkout> --base <base> [--head <head>] [--source review|taste|ci] [--mech <id>]... [--finding <key>]...
```

- It reads the commit messages in `<base>..<head>` (`HEAD` unless given). A fix round is one commit whose body has the line `round: <source>` and one line per thing it fixes: `mech: <id>` for an entry, `finding: <key>` for a review finding (its file and a short title) or a failed taste run (its scenario id).
- A commit with only a `mech: <id>` line still counts for that id. The body is the message without its first line, and a line counts only as a whole, spaces around it aside.
- It prints one word. For each key: no earlier commit gives `continue`, one gives `redesign`, two or more give `stop`. A source with 3 rounds gives `stop`. The strongest word wins.
- The evidence (counts and short SHAs) goes to stderr, one line per key and one for the source. With `continue`, one more line ends it: `rounds: send <the keys asked about>, and nothing else: any other remark, however small, goes into the finish report`. With `--source` and no key it says to send only what has a key.
- Exit 0 with a word, 2 without one: an empty key or one with a line break, a path that is no git repo, a base or head that names no commit, no shared history, or a range without commits. The last mostly means that the wrong branch is checked out: pass `--head`. A base branch that has moved on is no problem.

### How it works: the jobs and the comment

- **What each job runs.** All of them are subcommands of `scripts/mech-review.py`:
  - `stack` runs `resolve`. Its outputs hold the target OS and one leg per stack: the matrix of the later jobs.
  - `guard` runs, in this order, `drift` (in the first leg only), the install of a [declared parser](#parser), `r2` and `r0`. R0's result, `mech-review-r0.json`, is in the same artifact as R2's.
  - `red-first` runs `red`, `plan` runs `plan`, `baseline` runs `baseline` and `mutants` runs `mutants`. R0's [runtime half](#runtime-half) runs in `red-first` and in shard 0 of `mutants`.
  - `shards` reads each stack's shard count and time limit per mutant from its baseline artifact, because the outputs of a matrix job are those of one leg only.
- **Waiting for a program with a time limit** (the mutation tool, a whole-suite run of a Python survivor, a [parser](#parser)): on Linux the system says when it has ended (`os.pidfd_open`). On another OS, or where a sandbox refuses that call, Python looks at growing intervals of up to 50 ms. The limits and their results are the same.
- **Which comment is edited.** The first one that starts with `<!-- mech-review -->` and was written by the bot. The same text from any other user is ignored.
- **Who owns which check.** R2 and R0 come from `guard` (R0's runtime half from the two jobs above), R1 and R4 from `red-first`, R3 from `mutants` (its shards combined first by `mech-review.py merge`), D from the drift result. `CI` entries of the jobs themselves (a missing or mismatched shard, no baseline result) stay in the merged result.
- **Always due.** `report` always asks for R0's result, so a missing one fails R0 with a `CI` entry. Results of `r2`, `red` and older runs hold no R0. The drift step leaves a result on every run whose refs resolve, or it stops the `guard` job before R2 ([guard wiring](#stack-plan)). With no plan there is no D anywhere.
- **Nothing from the PR is rendered live.** Each printed field (notes, entry fields, waiver lines, stack names, headline, head, crash reason) becomes one line, cut at 200 characters; the headline, the head and a crash reason at 1000. No `@user` is pinged, and no link, image, HTML, comment marker, heading or rule renders.
  - A field is shown as written when everything outside its own code spans is letters, digits and plain punctuation: `.,:;()/-'"=?+%{}[]!#>…`, `|` (escaped), and underscores inside a word (`x_add__mutmut_1`, not `__init__`).
  - It must also hold no URL, `www.`, `](`, `#1`, `GH-1` or emoji shortcode (`:shipit:`, `:+1:`). Otherwise the whole field is one code span.
  - A field that starts a line is plain only when it starts with a letter. An empty headline reads `(no summary)`.
  - Line breaks and tabs become spaces. Controls, bidi and zero-width characters, other default-ignorables (variation selectors, Hangul fillers), private-use and unassigned characters and lone surrogates become escapes (`\u202e`).
  - Accepted as plain, because they can only link to GitHub's or the repo admin's own targets: a shortcode of digits (`:100:`) or one glued to another colon (`a::shipit::b`), a bare hex string (a commit link if it exists), and the repo's own autolink prefix (`JIRA-123`).
  - The JSON block keeps every field unchanged. A check hands over its note and problem text raw, with no escaping, cutting or joining of its own; a code span it wrote reads as one when the rest is plain.
- **Size limit: 60000 characters.** The ready-made waiver lines go first, then the JSON (the `mech-review-json` artifact holds it), then all rows past the first 50. A comment that is still too big is cut at a line, with a note.

## Troubleshooting

| You see | Likely cause | What to do |
|---|---|---|
| The first PR is red with `needs-human` | It adds the two callers under `.github/**`, a protected path, and each file gives an entry. This is by design. | Waive every entry with a reason (the block "All fail entries at once"), re-run `report` by hand, merge: [Quick start](#quick-start), step 4. |
| A `CI` entry, or `no result` | A job crashed or stopped before its checks: a failed `setup-command`, requirements that do not install, no lockfile. Or no single stack was found. | Open the job the entry names and read its log. If the comment asks for them, set `stack` and `project-dir`: [Inputs](#inputs). |
| `n/a (env)` or a `Did not run:` line | A tool or a test dependency is missing on the runner, or the project file is not in `project-dir`. | Read the note. Set `setup-command`, `extra-apt-packages` or `project-dir`, or fix the requirements or lockfile: [Rust](#rust), [Python](#python), [TypeScript](#typescript). |
| Python: R3 `n/a (env)`, "the repo already configures mutmut" | `pyproject.toml` has a `[tool.mutmut]` table. | Remove the `[tool.mutmut]` table, best in a PR of its own: the removal is a `needs-human` entry too. Why: [Python R3](#python-r3-mutmut). |
| `baseline tests fail at head: mutants not run` | Your test suite is red without any mutant. | Fix the failing tests, then push. Python names them in the entry, Rust in the job log; for TypeScript, run your suite yourself. |
| The same, but R1 and R4 pass (Python) | A test reads a file that is not in R3's copy of the project, or fails only now and then. | Run doctor and read `trial.sandbox` and its hint. For a flaky test use "Re-run failed jobs": [Python R3](#python-r3-mutmut). |
| R3 `n/a`: the baseline timed out | Rust: the tests did not finish once within `mutation-budget`. | Raise `mutation-budget`; `mutant-timeout` does not help here. |
| R3 [`partial`](#partial) | The cap or the time budget left changed code untested. | Follow the table under [Partial](#partial). |
| No comment on the PR, 403 in the `report` log | A fork or Dependabot PR: its token is read-only. | Read the result in the job summary; the check itself is right. On your own branches, check that the caller has `pull-requests: write`. |
| `R1` is skipped | The branch has no agent prefix, or no production file changed. | Nothing, if that is what you want. Set `agent-branch-prefix` to `*` to check every branch: [Inputs](#inputs). |
| R4: ``test `<name>` did not run at head`` | The test runner did not collect the test, a filter or marker left it out, or its name changed. Rust: no plain `mod` line leads to its file. | Follow the entry's hint. For Rust see [Rust](#rust), Limits. |
| `Waiver ignored:`, or a waiver is ignored without a word | The comment was edited, or still has the placeholder. Without a word: it has no reason, comes from a bot or from someone who may not waive, or names an id that no longer fails. | Post a new comment with the line of the current entry and a reason: [Waivers](#waivers). |
| The check is unchanged after a waiver | Another `fail` entry has no waiver yet, the `mech-waive` caller is not on the default branch, or `report` was already running and read the comments too early. | Post a line for every `fail` entry the comment still lists. Then re-run the `report` job by hand: [Waiver re-run](#waiver-re-run). |

## Waivers

Some `fail` entries are a person's call: a change to a protected path in a PR meant to change CI, a test the owner wants gone, an equivalent mutant. Such a person lets one entry through with a PR comment:

```
/mech-waive R3-1a2b3c4d: equivalent mutant, the branch is unreachable
```

- **Ready-made lines.** Under each `fail` entry the comment shows the line to post (`/mech-waive <id> <why this is OK>`), and one block with all of them ("All fail entries at once") when there are several. Replace `<why this is OK>` with your reason in every line you post. The check stays red until each `fail` entry is waived or fixed.
- **Form.** One line per entry id, at the start of a line, with a reason. One comment may hold several lines.
- **Who.** Authors whose association with the repo is `OWNER`, `MEMBER` or `COLLABORATOR`, never a bot.
  - These are GitHub's author associations, not permission levels: `COLLABORATOR` includes an outside collaborator with read or triage access, and `MEMBER` any member of the organisation that owns the repo.
  - Nothing in the PR itself (body, commits, files) can waive. A `spec: #N reverses <test>` commit line is no waiver either: it turns a removal into a `confirm` ([linked issues](#linked-issues-and-removed-tests)).
  - The comment of mech-review itself is never read for waivers, whoever posts it.
- **Reason.** A line without a reason is ignored. So is one that still has the placeholder in its angle brackets: `<why this is OK>`, `<reason>`, `<…>` or `<>`, whatever the case, the spacing, doubled brackets or zero-width characters. While the entry still fails, the comment then says so and names the angle brackets; a line with no reason at all gets no message. A real reason inside the brackets (`<the test moved to e2e>`) counts, without them.
- **Edited comments do not waive.** mech-review's comment says so (`updated_at` differs from `created_at`). To change a waiver, post a new comment. GitHub's times have one-second steps, so an edit within the second of posting is not seen.
- **When.** `report` reads the PR's comments on each run. With the [waiver re-run caller](#waiver-re-run), posting, editing or deleting a `/mech-waive` comment re-runs it. Without that caller, re-run the failed `report` job or push. `report` is the only job that is red because of entries, with one exception: a shard whose tests fail without a mutant is red too.
- **Effect.** The entry's severity becomes `waived` and it gains `waiver: {by, reason, url}`. A check whose `fail` entries are all waived reads `waived` and no longer blocks. The summary counts it (`0 fail, 0 confirm, 1 waived`) and the comment says who waived what and why. `all pass` is never printed over a waiver.
- **Scope.** One entry id in one PR. With several stacks, a rule broken in two of them is two entries, each with its own id. The id is made of the rule, the file and the test name, so a waiver holds across pushes while that same thing stays broken, and falls away with the id. To withdraw it, delete the comment and re-run.
- **Ids.** `R0-…` to `R4-…`, and `D-…` for the [drift check](#stack-plan). A `D` id holds the list of uncovered project files, so its waiver falls away when that list changes. Once such a PR merges, every later PR fails `D` until the plan covers the file.
- **Not waivable:** `CI` entries. A job left no result: fix the run.
- **Agents do not waive.** ekit's skills hand a `needs-human` entry to you as a "Needs you" block, and you post the line if the answer is yes. What an agent with your token can do: [Security and trust](#security-and-trust).

### Waiver re-run

This second caller, `.github/workflows/mech-waive.yml`, re-runs `report` when a waiver comment is posted, edited or deleted. It calls the reusable workflow `mech-waive.yml`, which runs `scripts/mech-rerun.py`:

```yaml
name: mech-waive
on:
  issue_comment:
    types: [created, edited, deleted]
permissions:
  actions: write
  pull-requests: read
  contents: read
jobs:
  mech-waive:
    uses: EricleungDK/ekit/.github/workflows/mech-waive.yml@v0
```

- GitHub runs `issue_comment` workflows from the default branch only, so the caller works once it is merged there.
- It acts only on a PR comment that contains `/mech-waive`, from an author who may waive ([Waivers](#waivers), Who). It never acts on mech-review's own comment, so there is no loop.
- It finds the newest `pull_request` run for the PR's head that has a `mech-review report` job. A finished run: that job runs again. A run still going: nothing, because its `report` reads the comments when it gets there. No run: a notice only.
- A comment posted while a re-run of `report` is in progress may be read too late. If the check does not change, re-run `report` by hand.
- It never checks out or runs code of the PR, only ekit's scripts at the version you call. Its token can re-run jobs (`actions: write`) and read the PR, nothing else.

## Rust

### Toolchain

- `red-first`, `baseline` and `mutants` install Rust with a toolchain action, in the version of `rust-toolchain` (`stable` unless you set it).
- The project folder (`project-dir`) needs a `Cargo.toml`.
- cargo-mutants 27.1.0 is installed by a fixed step of the workflow. There is no input for it, and nothing for you to set. If that step fails, the job goes on and R3 reads `n/a (env)`: a missing tool is never a pass and never a fault of your code.

### R1 and R4 runner

- Each test runs alone, by the full name cargo has for it: `cargo test -- --exact <full name>`. That name starts with the modules of the test's file: `tests::x` in `src/cart/tax.rs` is `cart::tax::tests::x`. In a crate root, such as `src/lib.rs` or `tests/cart.rs`, it is `tests::x`.
- ekit finds these modules by the `mod` lines that lead from the crate root to the file. When none do, the test does not run, and R4 says so ([Rust](#rust), Limits).
- An entry shows the name the test has in its file, `tests::x`.
- In a `.rs` file under `test-paths` every assert counts, helpers included. A `.rs` file elsewhere is production code for R1.
- A `#[cfg(test)]` module beside the code is not run on the base, so R1 needs at least one new or changed test in a `test-paths` file, usually under `tests/`. R4 runs the module's tests too.
- A test that needs a new dev-dependency does not compile on the base, whose `Cargo.toml` is used there. That counts as failing, so R1 accepts it.

### Rust R3 (cargo-mutants)

- cargo-mutants breaks only code on the PR's changed lines (`--in-diff`) and runs your tests for each break. A break no test notices is MISSED, a `fail`. `TIMEOUT` and `UNVIABLE` (it does not compile) are neither caught nor missed.
- First, the `baseline` job builds the PR's code as it is and runs your tests once:
  - they fail: R3 is `fail` (`baseline tests fail at head`), for the agent to fix;
  - they do not finish within `mutation-budget`: R3 is `n/a`, timed out. Raise `mutation-budget`.
  - In both cases no shard runs.
- **Time limit per mutant:** 5 times the baseline's test time, at least 20 seconds. That is cargo-mutants' own rule. `timeout_multiplier` and `minimum_test_timeout` in the project folder's `.cargo/mutants.toml` change it; a file in a workspace root above is not read. `mutant-timeout`, when set, is used as it is.
- When R3 is not a pass, the job log ends with the last 40 lines of cargo-mutants' `log/baseline.log`.

### Timing

`checks.R3.timing` in the JSON says where R3's time went. For Rust it comes from cargo-mutants' `outcomes.json` and from the runner's clock, in seconds:

| Field | Meaning |
|---|---|
| `wall_s` (every stack) | How long R3's run took in the shard. |
| `baseline_test_s` (Rust, Python) | Your tests once, with no mutant, measured by the `baseline` job. |
| `baseline_build_s` (rust only) | The build before them. |
| `mutant_build_s`, `mutant_test_s` (rust only) | Building and testing, summed over the tested mutants. A mutant that does not build adds no test time. |
| `avg_s_per_mutant` (rust only) | Their sum divided by the number of tested mutants. |
| `slowest` (rust only) | The five slowest mutants, `{name, s}`, build and test together. |

**The line in the comment.** When R3 ran, there is a line under the headline such as `R3 timing: 6/15 mutants, 3.07s wall, avg 0.25s per mutant (build 1.21s, test 0.3s), baseline (build 2s, test 90s)`. Parts that were not measured are left out, and with nothing tested there is no count (`R3 timing: 1.2s wall`). Two more lines can follow:

- `R3 by risk class, tested/total: branch conditions 2/2, returns 1/1, arithmetic 0/1, strings and arguments 0/1`, when the cap cut the run (from `checks.R3.by_risk`: [R3 cap](#r3-cap-risk-order-and-shards)). It is left out when the counts are missing, malformed or do not add up.
- `R3 slowest:` with the five slowest mutants, when R3 is [`partial`](#partial).

**What to do when Rust's R3 is [`partial`](#partial) on a budget hit**, in this order:

1. Make the PR smaller. The untested mutants times `avg_s_per_mutant` (rust only) is about how many more seconds the shards need. If that is far above the budget, split the change.
2. Make the tests faster or narrower when a few mutants dominate `slowest` (rust only): your tests run once per mutant.
3. Raise `mutation-budget` last. If `baseline_build_s` (rust only) and `baseline_test_s` are large next to `wall_s`, the cost of one build and test run is the problem, and a bigger budget only buys more mutants.

**With several shards**, for every stack:

- `wall_s` is the slowest shard's, and `shards` lists each one's.
- Sums and the average are there only when every shard reported them. A shard that tested nothing counts as zero; a crashed one drops them.
- The baseline's seconds appear once, not per shard. `slowest` (rust only) is the top five of all shards.
- A field that is missing or not a number is left out, never guessed. A run stopped by the budget reports what it finished.

### Limits

- **A module that no plain `mod x;` line declares.** The line has a `#[path = "..."]`, a macro or `include!` stands in for it, or it is missing. Then the file does not say what cargo calls its tests, and R4 gives a new one a `fail`: ``test `tests::x` did not run at head``. Add the missing line, put the test in a file that has one or in a crate root such as `tests/cart.rs`, or have its entry [waived](#waivers).
- **Two tests with the same full name** share one run, because cargo runs them together: `works` in `tests/a.rs` and in `tests/b.rs`, or `tests::works` in the `src/lib.rs` of two members of a workspace that has no package at its root. When one of them fails, each new or changed one gets an entry. When cargo does not build one of them, for example because of a feature, the other's result counts for it. Give the new test a name of its own, and it has its own result.
- A shard is never empty, and there are at most 4 ([R3 cap, risk order and shards](#r3-cap-risk-order-and-shards)).
- String literals and arguments are not mutated: [What each stack mutates](#what-each-stack-mutates).

### How it works

- R3 runs in a separate git worktree at the PR's head, in the project folder, on the changes of `base...head` only. Your checkout is not touched. The diff is made relative to the project folder, and result paths are mapped back to the repo root.
- R1 checks out the merge base as a worktree too, with the PR's test files on top.
- Each such worktree is gone when its check ends: `git worktree remove` takes away its folder and git's entry for it. Only when that fails does ekit run `git worktree prune`, which also drops the entry of any other worktree of the repo whose folder is away.
- **The full name of a test** is read in the checkout the test runs in:
  - A crate root is a file that cargo takes for one: `src/lib.rs`, `src/main.rs`, and each `<name>.rs` and `<name>/main.rs` in `src/bin/`, `tests/`, `examples/` and `benches/`. So is a file that a `path` in `Cargo.toml` names. With `autotests = false` (or `autobins` and so on), a file in that folder counts only when `Cargo.toml` names it: by its `path`, or by the `name` of a `[[test]]` that has no `path`.
  - From a crate root in a folder above the test's file, ekit follows `mod x;` and `mod x { … }` down to the file.
  - A module of a workspace member runs with `--manifest-path <member>/Cargo.toml`: another member, or the package at the root, can have a test of the same full name.
  - A test in a member's crate root runs that way too when `cargo test` in the project folder leaves the member out. With `default-members`, that is a member they do not list. Without them, it is every member as soon as the folder's own `Cargo.toml` has a `[package]`. Otherwise the test runs in the project folder like any other. A member is a package that this `Cargo.toml` names, in `members` or as a path dependency. A package that its `[workspace]` lists under `exclude` runs on its own in the same way.
  - When no such lines lead to a file, ekit asks cargo for its path, a name no test has. So nothing runs, and no other test can pass in its place.
- **Baseline alone.** `baseline` lists the mutants (`--list --json`) and then runs one with `--build-timeout 0`. That build is killed at once, so only the baseline is left.
- **Shards** run with `--baseline skip` and an explicit `--timeout`. Without the timeout, cargo-mutants would use 300 seconds and warn. Within `max-mutants` the shards are cargo-mutants' own (`--sharding round-robin`) over its own list; past it, see [R3 cap, risk order and shards](#r3-cap-risk-order-and-shards).
- **Faster builds.** The baseline and shard steps set `CARGO_INCREMENTAL=1` (the toolchain action sets 0) and `CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0`. This changes build time only, not the tests or the mutants. On a terminal-UI crate, one shard with 5 mutants went from 654 to 416 seconds with the same verdicts.
- cargo-mutants comes through `taiki-e/install-action`, pinned to a full SHA. The last 40 lines of its log go to stderr; stdout holds only the JSON.

## Python

### Toolchain

The Python toolchain step of `red-first`, `baseline` and `mutants` does this:

- **Python version.** It makes a venv from the runner's own `python3`. The workflow has no input for the version and no `setup-python` step, so you get what GitHub's runner image ships, and a caller cannot choose it. If your `requires-python` asks for a newer one, `pip install -e` fails.
  - `setup-command` can install another Python, but the checks still start whatever `python3` comes first on `PATH`. That is the venv's, made before your command runs, and the only one with pytest and mutmut.
- **Tools.** The venv holds `pytest` 9.2.0, and in `baseline` and `mutants` also `mutmut` 3.8.1. It is in `$RUNNER_TEMP/py-venv`, so pip's block on system-wide installs (PEP 668) does not apply.
- **Requirements.** Every `requirements*.txt` in the project folder is installed. One that fails stops the job, so a missing dependency is never a silent pass.
- **Your project itself** is not installed unless you ask. Use `setup-command`, which runs after this step with the venv on `PATH`: `python3 -m pip install -e caller`. Your repo is in `caller/` under the workspace root, so with `project-dir: pkg` it is `caller/pkg`.
- **Flat or `src/` layout.** An editable install imports the code of the checkout. With a flat layout that is safe: the tests start in R1's own copy, whose package comes first. With a `src/` layout it is not, because R1 would import the PR's code instead of the old code. Set pytest's `pythonpath` and install only the dependencies, as in [Caller](#caller).
- **Project file.** The project folder needs a `pyproject.toml`, `setup.py` or `setup.cfg`. Without one, R3 is `n/a` and names `project-dir`, and so does the hint of a test that cannot run.

### R1 and R4 runner

- Each test runs alone with `python3 -m pytest`, by its pytest name (`tests/test_a.py::Class::test_b`). Methods of a unittest `TestCase` run too.
- When `pytest` is missing, the check is `n/a (env)` and the note names `setup-command`.

**Inherited tests.** A test method inherited from a class in the same file (a `TestCase`, or a mixin with `test*` methods) counts for the subclass too:

- It is listed as `Sub::test_a` at the class's line, with the method's asserts, its body and any skip on the method or on a class on the way.
- R0 counts it, R1 and R4 run it when the method changes, and removing the subclass removes it (an R2 `fail`).
- A base class in another file is not seen.

**Tests for one operating system.** Skipping a test is an R2 `fail`, with one exception. A new `@unittest.skipIf`, `@unittest.skipUnless` or `@pytest.mark.skipif` on a test or its class gives one `confirm` per test (``test `X` skipped on some operating systems (a platform condition with a reason)``) when:

- the condition reads only the OS: `os.name`, `sys.platform` or `platform.system()`, with string methods such as `.startswith`, string constants, comparisons, `not`, `and` and `or`;
- it has a reason that is not empty.

These stay a `fail`:

- any other condition (an environment variable, the Python version, `True`), no reason, `@unittest.skip`, `xfail`, a skip in the body, or a test with both kinds;
- a condition whose own text decides it: an OS value compared with itself, two constants, or an OS value compared (`==`, `!=`, `in`, `startswith`, `endswith`) with a string that Python does not document for it.

The documented values, where a case method on the OS value changes their case:

- `os.name`: `posix`, `nt`, `java`;
- `sys.platform`: `aix`, `android`, `cygwin`, `darwin`, `emscripten`, `freebsd` (also with its major version, `freebsd14`), `ios`, `linux`, `wasi`, `win32`;
- `platform.system()`: `Android`, `Darwin`, `iOS`, `iPadOS`, `Java`, `Linux`, `Windows`.

The other built-in stacks and adapter files have no such exception: a platform skip stays a `fail` there.

### Python R3 (mutmut)

- mutmut breaks functions in the changed files, and R3 reports only MISSED mutants on changed lines. Both a mutant that survived and one that no test reaches (`no tests`) are MISSED: add a test that calls the line and checks the result. `timeout`, `suspicious` and similar are neither caught nor missed.
- A mutant that mutmut's own run missed gets a second chance: ekit writes it into your code and runs the tests that belong to it, then the whole suite. So a test that starts your program as a separate process counts too.
- **Do not configure mutmut yourself.** With a `[tool.mutmut]` table in `pyproject.toml`, R3 is `n/a (env)`: ekit needs that table to name the changed files, and does not override yours. A `[mutmut]` section in `setup.cfg` is ignored.
- **Unconfirmed survivor.** A mutant that still survives but whose second chance did not fit the budget is untested, and R3 is [`partial`](#partial). It gets one `confirm` entry of its own, `R3 unconfirmed survivor <file>:<line>: <mutation>`. Treat it as MISSED: add the test that kills it, or give R3 more time.
- **Unlocated.** A missed mutant that maps to no line gives one `confirm` entry (`N unlocated`): check it by hand.
- **Tests fail before any mutant runs.** The failed run is tried once more when the budget allows it. If it fails again, R3 is `fail` with `baseline tests fail at head: mutants not run` and the names of the shard and of the failing tests. After a flaky failure use "Re-run failed jobs": it repeats that shard and the report.

**The tests run in a copy of your project**, `<project-dir>/mutants/`, so that they find files relative to `__file__` as in R1 and R4. The copy holds:

- the changed source folders, and what mutmut copies by default: `tests/`, `test/`, `setup.cfg`, `pyproject.toml`, the lock files of `uv`, `poetry`, `Pipfile` and `pdm`, and `test*.py` in the project folder;
- through mutmut's `also_copy` setting, every other top-level file or folder of the project folder that git tracks: `docs/`, `config/`, `scripts/`, `README.md`, `conftest.py`, `pytest.ini`.

Not copied: untracked files (`.venv`, caches), `mutants/` itself, and a top-level entry that holds a symlink which does not lead to a tracked file inside the project folder (a broken link, a link to a folder, or a link through another link).

Test settings in the project folder (`pytest.ini`, `tox.ini`, `conftest.py`) apply as in R1. A plugin they name belongs in `setup-command`.

**`doctor` checks this before CI does.** When a Python suite passes, doctor runs it again in a fresh checkout, inside a copy built like mutmut's:

- `trial.sandbox` is `pass`, `fail` or `skipped` (the plain run did not pass).
- When the suite fails only there, you get one `env` entry, never `ok`. It names the paths missing from the copy and the links that kept an entry out.
- A link under `tests/` that is broken, runs in a loop, or points into a checkout of the repo by an absolute path is named, not copied.
- It costs one more checkout and one more run of the suite.

### Python timing

- mutmut gives no times per build or per mutant. A shard reports `wall_s` and `listing_s`: the seconds from its start to the end of mutmut's listing, the retry of a failed test run included. It is near 0 when the `baseline` job's files say what the listing would ("Mutated files handoff", below). The `baseline` job adds `baseline_test_s`, your suite's test time.
- `listing_s` is a fixed cost. The comment shows its sum over the shards after the wall time (`R3 timing: 6/15 mutants, 3.07s wall, 12s in the shards' listing, summed, ...`), when every shard reported it.
- `mutant-timeout` does not apply: mutmut derives its limit from the test time. ekit adds a limit for each single test ("Time limit per test", below).

**What to do when Python's R3 is [`partial`](#partial) on a budget hit**, in this order:

1. Compare `tested/total`. Far from done: make the PR smaller.
2. Compare `listing_s`, divided by the number of shards, with `mutation-budget`. If the listing takes most of it, your suite is slow: make the slow tests faster.
3. Kill the unconfirmed survivors the entries name: each needs a test, not more time.
4. Raise `mutation-budget` last. With whole-suite retries, a shard needs time for at least two runs of the suite after its listing.

### Limits

- **Files outside the project folder.** R3's copy holds only the project folder's own files. With `project-dir` a subfolder, a test (or code under test) that reads a file above it (`../docs`) fails in R3: `baseline tests fail at head`.
- **Symlinks.** A link mutmut cannot copy (broken, to a folder, or leading out of the project folder) keeps its whole top-level entry out of the copy. A test that reads another file there fails in the same way, such as `docs/usage.md` beside a broken `docs/html -> ../_build/html`. `doctor` names the missing paths and the link: track its target or remove the link.
- Only functions are mutated, not module-level code: [What each stack mutates](#what-each-stack-mutates).
- A flaky test can make a mutant look caught. R4 is the check for flaky tests.

### How it works

**The table and the copy.**

- ekit appends a `[tool.mutmut]` table to the worktree's `pyproject.toml`: `source_paths`, `only_mutate` (the changed production files, all of them on every shard) and `also_copy`. Your checkout is never written.
- The copying is local and happens once per `mutmut run` of a shard (at most twice, but for retries), never per mutant.
- Doctor's run of the copy puts the sources and `source/` and `src/` first on the import path and adds `-p no:randomly -p no:random-order`, as mutmut does.

**mutmut's version.** When the command is the program `mutmut` that pip wrote for mutmut 3.8.1 into a venv closed to other packages, as in the workflow and in `r3-local.py`, ekit reads the version from that venv. It starts `mutmut --version` for any other command, when `PYTHONPATH` or `PYTHONHOME` is set, and after a listing that did not end as mutmut ends one or was cut by the budget (a shard that needs no listing: after the run of its own mutants). So a mutmut that hangs at its start is reported only after the budget. No version there makes R3 `n/a (env)`; the `baseline` job then keeps one shard per changed file.

**Time limit per test.** mutmut 3.8.1 limits a mutant to 15 times the seconds of all tests that reach its function, summed, plus one. A mutant that loops for good would take all of that in its first test.

- No single test of a mutant runs longer than 15 times (the seconds of that mutant's slowest test + 1), and none is stopped before 60 seconds. The seconds are those of mutmut's stats, without a mutant. Only the test's own call counts, not its fixtures.
- Past it, ekit ends the mutant as mutmut does (`SIGXCPU`): status `timeout`, neither caught nor missed. A mutant that does end, but makes one test take longer than that, reads `timeout` too: neither caught nor MISSED, as when it passes mutmut's own limit.
- `scripts/mech_review/mutmut_limit.py` does it: mutmut's Python runs that file, which wraps two of mutmut's methods and then runs mutmut's program. The process the tests run in gets no thread, signal handler or variable from it. It only counts its tests' starts and ends in memory it shares with mutmut's process, which keeps the time: a test that replaces a clock changes nothing.
- It applies when ekit reads the version from mutmut's venv (above). Any other mutmut, and the nightly sweep, has mutmut's own limit alone.

**Two steps, because mutmut has no line filter.** Both share one `mutation-budget`.

1. `mutmut run` with a filter that matches no mutant. It writes mutants for every function of the changed files, records which tests reach each function, and runs no mutant. A shard that got the baseline's mutated files leaves this step out ("Mutated files handoff", below).
2. `mutmut run 'pkg.mod.x_fn__mutmut_*' ...`: only the mutants of functions that hold a changed line. Past `max-mutants`, or on a shard, each mutant is named instead ([R3 cap, risk order and shards](#r3-cap-risk-order-and-shards)).

**What is counted.**

- The line of a mutant comes from mutmut's copies under `mutants/`: how far its first changed line is from the `def` line, applied to the head's source. `mutmut show` is asked only for a mutant the copies do not explain; its diff text is then searched for in the function. A method is looked up inside its class (mutmut names it `Class`, the character U+01C1, `method`).
- Not run but counted: mutants on unchanged lines of a touched function (`N on unchanged lines of touched functions: not run`; they take no place under the cap) and those of other functions (`N in functions the diff does not touch: not run`).
- `tested` and `total` count the mutants on changed lines of touched functions, plus any the copies cannot place; those run. `N missed outside the diff` counts one that `mutmut show` placed off the diff after the run.
- A mutant of a touched function that was left unrun without a budget hit makes R3 [`partial`](#partial), never `pass`.
- On a budget hit, R3 reads what mutmut kept. The survivors it reports had no retry, so they count as untested.

**Stats handoff from `baseline` to the shards.** Step 1's cost is mutmut's stats run: the whole suite, traced. When `mutants/mutmut-stats.json` is there, mutmut 3.8.1 loads it, collects the test names (`pytest --collect-only`) and runs stats only for tests the file does not know.

- `baseline --stats-out DIR` copies that file into DIR, beside `ekit-r3-stats-key.json`, which says what it is valid for:
  - `format` 1, the head commit, the project folder, and the first line of mutmut's `--version`;
  - the sha256 of the `pyproject.toml` the run reads: R3's table and your pytest options;
  - the sha256 of what mutmut's Python says about itself: `sys.version` and every installed distribution as `name==version`, test plugins included. The folder it runs in is dropped from its path, so an egg-info that the suite leaves in the project folder changes nothing;
  - the values of `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, `PYTEST_DISABLE_PLUGIN_AUTOLOAD`, `PYTHONHASHSEED` and `PYTHONPATH`.
- Which Python is asked: the one on the `#!` line of the mutmut command, read as the kernel reads it (the first word, then the rest as at most one argument, quotes and all; or `env` with one bare python name). Otherwise `python3` on `PATH`, which in CI and in `r3-local.py` is the venv that holds mutmut.
  - `python3` on `PATH` is also asked for a command that does not split, is not found, cannot be read or is no such script: `python -m mutmut`, a `uvx` or `pipx run` form, or the `/bin/sh` wrapper distlib writes for a venv path with a space. That is not the interpreter that runs mutmut, so both jobs then need the same `python3` first on `PATH`.
- DIR's earlier files are removed first. Nothing is written when the listing kept no stats (it failed, the budget ended it, or it stopped early because no test reaches any mutant) or when that question to Python failed.
- `mutants --stats-in DIR` builds its own key in its own worktree. Only when the keys are equal does it copy the file into `mutants/` before step 1. The note then ends `; stats from the baseline (no stats run here)`.
- Otherwise mutmut runs its own stats, so a mutant never runs against the stats of another run. The note ends `; own stats run: the baseline's stats are <why>`:
  - `missing`: no DIR, a dangling link, no key or no stats file, for example because the artifact was not uploaded;
  - `unreadable`: not JSON, another key format, or a file that mutmut 3.8.1's `load_stats` would not take as it is. That covers text that is not UTF-8 or has a BOM, `NaN`, `Infinity`, a number too large for a float, a missing required key (`tests_by_mangled_function_name`, `duration_by_test`, `stats_time`), a known optional key of another shape, and any other key. It also covers durations whose sum overflows mutmut's CPU limit per mutant, `ceil((seconds + 1.0) * 15.0 * 2)` (its defaults, which R3's table keeps);
  - `for another head`, `for another project dir`, `for another mutmut version`, `for another mutmut config`, `for another python environment` (also when either question to Python failed), `for other test environment variables`.
- The key does not cover everything: `baseline` and `mutants` must install the same pins on the same runner image and set nothing else that changes which tests run. ekit's workflow does so, with the same Python toolchain step, `setup-command` and `extra-apt-packages`.
- The times per test come from the baseline's run, alone on its runner. mutmut's limit per mutant is in CPU seconds, which a busier machine does not shrink.
- Either way a shard still pays for generating the mutants (not for files handed over, below), for collecting the tests (in each step it runs) and, in step 2, for the clean run of its mutants' tests and mutmut's forced-fail check. Step 2's own start is not in `listing_s`.
- `listing_s` is reported on every result after step 1 ran or was left out: an empty shard, `0 mutants in the diff`, a listing whose tests fail. A run without `--shard` has none, and neither has a merged result when one shard did not report a number (an older engine, another stack, a crash).
- Both flags are for Python only; other stacks ignore them. A usage error (exit 2, nothing runs): `--stats-out` with any subcommand but `baseline`, `--stats-in` with any but `mutants`, an empty DIR, `--stats-out` naming a file or a dangling link, `--stats-in` naming a file.
- In CI, `baseline` uploads DIR as the artifact `ekit-r3-stats<key>`, a name the `report` job's `mech-review-*` patterns do not match. Each Python `mutants` job downloads it and passes `--stats-in`. A missing artifact reads `missing` and never fails the job.

**Mutated files handoff.** The key's file also holds what the baseline's listing worked on (`mutated`: per changed file, compressed, base64): `mutants/<file>` as mutmut 3.8.1 wrote it, its `.meta` and its `.spans`.

- A shard whose key matches, and whose merge base is the one in the key (`merge_base`; the stats do not depend on it), puts them into `mutants/`, newer than their sources. mutmut then generates nothing (`0 files mutated`). The mutated file gets its source's mode, as in mutmut's own copy.
- A file is left out when one of its three is missing, or when the suite wrote one again after mutmut wrote the next.
- A file that is not there, or whose three do not all read, is no error and is not noted: mutmut generates its mutants itself.
- When the `.meta` of every changed file is there, mutmut is 3.8.1 and the key's `untouched` is true, the shard skips step 1: the `.meta` files name the mutants, and step 2 copies the sources and collects the tests anyway. `listing_s` is then near 0. A clean run that fails is retried once and named as the mutants run's. A shard left with no mutant of its own starts no mutmut.
- `untouched` is true when the baseline's listing changed nothing in the checkout beside `mutants/`, so no file, folder or link made, removed or written again, ignored ones included, Python's bytecode aside. False when the checkout could not all be read, or tracks a `mutants/` of its own. A suite that writes there (a `conftest.py` that generates a data file, a build in place) gets step 1 on every shard, because mutmut's second run then works with what the first one left.

**Large files.** This applies when a changed file has 40,000 bytes or more, mutmut is 3.8.1 and the repo has no `mutants/` of its own. mutmut writes a whole function per mutant, and Python 3.12 and 3.14 read a file with f-strings in time that grows with the square of its size.

- The baseline's listing then starts with one run of mutmut's Python that generates the mutated files as `mutmut run` does, but parses each function's copy alone, not the whole file at once.
- ekit empties the lines of the mutants of functions the diff does not touch, and their entries in mutmut's tables. `mutmut run` finds the files made. `.meta` and `.spans` stay as mutmut wrote them, so names, counts, notes and `mutmut apply` do too. A function ekit cannot place in the source keeps its mutants.
- `mutants/` is removed when the generation fails (a mutant that is no Python, in any function; another mutmut in that Python), runs out of time, or leaves a file that does not read. mutmut then makes its own files and says what it says for small ones.
- `mutation-budget` ends that run too, and the listing gets what is left of it. A shard gets the smaller file with the handoff; one that makes its own files makes them whole.

**Retries: how a mutant is written.** mutmut credits only tests that call the function in its own process, under the module name it derives from the file path. A subprocess test, or a test that imports the module by another name, gives `no tests`. So each mutant still MISSED on a changed line is tried again in your source, in risk order (the cap's; ties by function and mutant number). The file is restored each time.

- The mutant's text comes from mutmut's own files: its copy of the function in `mutants/<file>`, found by `<file>.spans`.
- `mutmut apply` writes it instead when those files do not say it plainly: another version than 3.8.1; a file missing or of another shape; a function whose text is not in the source as mutmut copied it; a name the source defines twice; or a file mutmut would write with other text (a CR, a BOM, a form feed, a function not indented as the file's first block is).
- `mutmut apply` writes into the first function of that name, whatever its class, so ekit checks where it wrote. A write that changes code outside the mutant's own function, or no code in it, is taken back, and ekit writes the mutant into its own function from mutmut's files.
- When the place is not certain, the mutant is not tried: R3 reports it MISSED and the [sweep](#scheduled-sweep) unconfirmed, never caught. That is so for a class or method defined twice, two files that name the mutant, a source this Python cannot parse, or no copy that matches the source.

**Retries: targeted tests first.** Set by set: `python3 -B -m pytest -x -q -p no:cacheprovider --ignore=mutants <files>`, one clean run per set, which the mutants share, then one run per mutant. A failing run has caught the mutant, and it needs no whole-suite run (`N more caught by the targeted tests`).

- Candidates are the head's test files in the project folder and in the test paths that pytest collects by name: `test_*.py`, `*_test.py`, `tests.py`.
- A module's first set is its own tests. For `calc.py` those are files whose name holds `calc` as a word between underscores (`test_calc.py`, `test_calc_cli.py`), or with an import statement that names it as a whole word: `import calc`, `from pkg import calc`, `from pkg.calc import x`, over several lines in parentheses, or with a backslash.
  - A package's `__init__.py` goes by its folder's name, a root `__init__.py` by none. `calc_util` and `calculator` are not `calc`. An import line inside a docstring counts. CRLF and `#` comments, also inside parentheses, read as Python reads them.
- The second set is the PR's added or changed test files that are not in the first.
- Not used: a set with more than half of the test files, and a set whose clean run fails.
- A run that passes, or takes over 5 times its clean run (at least 30 s), proves nothing and never counts as hung: the next set is tried, then the whole suite.

**Retries: then the whole suite**, once per survivor (`python3 -B -m pytest -x -q -p no:cacheprovider --ignore=mutants`), after one clean run. A failing run has caught the mutant (`N more caught only by the whole suite`: a nudge, not a blocker). A suite that is red without a mutant is not used, and the job log says so. A run over 5 times the clean run (at least 30 s) is hung (`N hung the whole suite`), neither caught nor missed.

**What the budget holds.** All of this happens within `mutation-budget`.

- The suite's expected seconds are the sum of the times per test in `mutants/mutmut-stats.json`. That is not wall time: collection, imports and fixtures outside a test are not in it. A shard whose stats do not read has no expected seconds, and starts a clean run whenever any budget is left.
- A targeted clean run stops at the expected seconds (at least 30 s) and is then not used.
- The whole suite's clean run is not started when twice the expected seconds do not fit the budget left. A whole-suite retry starts only while the budget left holds one clean run's seconds.
- So no retry starts that the budget is not expected to hold, and a shard ends inside its budget with every caught mutant counted. A wrong estimate leaves unconfirmed `confirm` entries, never a pass.

**Unconfirmed survivors in detail.** These are mutants no retry confirmed, because the budget did not reach the retry, cut it short or did not hold one, and any mutant mutmut reports as surviving when the budget ends its run.

- The note counts them per reason, in this order, whatever order mutmut used:
  - `N unconfirmed survivors (budget hit before the whole-suite retry): untested`;
  - `(budget hit before the targeted retry)`;
  - `(budget hit: less than one whole-suite retry left)`;
  - `(budget hit: whole suite's clean run skipped: expected E s, twice that does not fit the S s left)`.
- The hint names the reason. It says `nor do its targeted tests` only when a targeted run on the mutant finished and passed.
- The entry: check R3, class `agent-fixable`, severity `confirm`, with file and line and the field `unconfirmed: true`, which `r3-local.py` and the partial entry count. Its id is that of a MISSED entry of the same mutation (key `missed:<file>|<mutation>`) and stays the same across heads, so a waiver or a tracking line carries over between machines.
- It is a `confirm` so that a slow runner never turns R3 red. Among the mutants mutmut ran, the set R3 names (MISSED plus unconfirmed) is the same on every machine; only the split depends on speed.
- A mutant that mutmut never ran, because the budget ended its run first, is not named. The partial entry counts it.

**Retry of a failed clean run.** Each step's `mutmut run` first runs tests without a mutant: step 1 its stats run, step 2 the tests of the shard's mutants. A run that ends with `failed to collect stats` or `Failed to run clean test` is started once more with the same command, sharded or not, but only without a budget or when the budget left holds another run of the same length.

- Each failed clean run whose retry did not fail too adds a clause to the note: `; <step> clean run failed (<tests>), <how>`. The step is `the listing's` (step 1) or `the mutants run's` (step 2). How is one of:
  - `its retry passed`, `its retry was cut by the budget`, `its retry ended with exit N`, `its retry could not start: <the runner's first line>`;
  - `no retry: the budget left (N s) does not hold another run of it (M s)`: the budget left rounded down, at least 0, and the failed run's seconds rounded up.
- Only a retry seen to pass its clean run goes on: it ends with a result R3 can read, or (step 2) the budget cuts it after mutmut printed `Running mutation testing`; output that was not flushed does not count. It then tests the mutants, and its clause keeps the flake visible: `; the listing's clean run failed (tests/test_x.py::test_y), its retry passed`. The job log shows the failed run's last lines.
- Anything else, a retry that the budget cut or that could not start included, is the baseline fail, as if there had been no retry. It is never [`partial`](#partial) or `n/a`.

**Which tests are named.** They come from pytest's record of the last failures (the data of `--lf`) for that `mutmut run`, never from the output, also under `CI=true`: `mutants/.pytest_cache/v/cache/lastfailed`. mutmut 3.8.1 runs pytest in its own process in `mutants/` with `--rootdir=.`.

- The record holds the node id of each test whose report failed (a failure or a fixture error) and each file whose collection failed. ekit removes it before each of its own `mutmut run`s: listing, mutants run and each retry. The baseline step's listing names no tests and leaves it.
- The order is that of mutmut's output (pytest's short summary; a node id standing alone, never inside a longer one), then the rest in the record's order: the order of failure from pytest 7 on, by node id in pytest 6.
- Without a record none is named: `pytest recorded no failing test`. The cache is off (`-p no:cacheprovider` in `addopts`) or moved (a `cache_dir` option), or the failed run recorded nothing: no tests collected, an internal error, or a unittest `self.subTest` failure on pytest 9, which is reported as `SUBFAILED` without a node, so that test is never named.
- With `--lf` or `--ff` in `addopts`, every run starts from no record.

**The baseline fail entry of a shard.** A retry that fails too gives the note `baseline tests fail at head: mutants not run`, with no clause for that run, and one agent-fixable entry.

- Its problem adds the shard and the failing tests: `baseline tests fail at head: mutants not run (shard 1/4; failing test: tests/test_x.py::test_y)`. A run without shards names the tests only. The id does not change.
- Several tests are joined with `, ` in that order, in the clause and in the entry: `; the listing's clean run failed (tests/test_x.py::test_y, tests/test_z.py::test_w), its retry passed` and `(shard 1/4; failing tests: tests/test_x.py::test_y, tests/test_z.py::test_w)`.
- A shard's result is saved and merged as saved, so a re-run must test that shard again. For that reason the `mutants` job of every stack fails on such a result, in its last step (`a saved baseline fail fails this shard`), after the upload and the R0 cache save. "Re-run failed jobs" then repeats that shard and the report; where the job passes, it repeats only the report.
- Only a shard's hint says so. It ends `re-run this shard's job (ekit's workflow fails it, so "Re-run failed jobs" re-runs it), or re-run all jobs, or push a commit`.
- `merge` keeps the entry of each failing shard, each with its shard's name. The entries of Rust, TypeScript and adapter files name no tests and no shard.

**Test output.** `no tests ran` is read only from pytest's own summary line (alone on its line, or between `=` rules). A failing test whose traceback quotes those words is still a `fail`.

## TypeScript

### Toolchain

- `red-first` and `mutants` set up Node 22 (`actions/setup-node`, pinned to a full SHA) and install your dependencies in the project folder. `baseline` needs no toolchain here: it uses git only.
- **A lockfile is required.** `package-lock.json` is installed with `npm ci`, `pnpm-lock.yaml` with pnpm 10.34.6, and `yarn.lock` with yarn 1.22.22 (classic); pnpm and yarn are started through `npx`. Without a lockfile the job stops, because the install must be reproducible.
- The install scripts of your dependencies run, with a read-only token.
- The project folder needs a `package.json`. Files that count: `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`.
- Stryker is installed beside your project, in the runner's temp folder, not in your `node_modules`: `@stryker-mutator/core@10.0.0` and `@stryker-mutator/jest-runner@10.0.0`. If that fails, the job goes on and R3 reads `n/a (env)`.

### R1 and R4 runner

- The runner is your own, from `node_modules/.bin`: `jest` when `package.json` lists only jest, otherwise `vitest`. Not installed: `n/a (env)`, named by its `node_modules/.bin` path.
- A test is an `it` or `test` call (also `.each`, `.skip`, `.only`, `.todo`, `xit`, `fit`, `xtest`, `ftest`), inside `describe` or at the top level, in a file that `test-paths` matches.
- Each test runs alone by its full name, so `describe("A") > works` and `describe("B") > works` are two tests. The placeholders of `it.each` match any value.
- A test file that does not load (a syntax error, a missing import, a failed transform) counts as failing on the base's code, so R1 accepts it. On the PR's own code it is an R4 `fail`.

### TypeScript R3 (Stryker)

- Stryker 10.0.0 breaks only changed lines and runs your tests. `Killed` is caught. `Survived` and `NoCoverage` (no test reaches the mutant) are MISSED. `Timeout`, `CompileError`, `RuntimeError`, `Ignored` and `Pending` are neither. Class methods are mutated like other lines.
- **vitest without a Stryker config:** the whole suite runs for each mutant, on vitest 4 and later up to its first failing test.
- **jest without a Stryker config:** Stryker's jest plugin runs, for each mutant, only the tests that reach it.
- **Your own Stryker config** (`stryker.conf.*`, `stryker.config.*`) is kept, the test runner included. ekit sets only the lines to mutate, the reporter and the timeout, on the command line, which wins over the file. The report must stay at Stryker's default place, `reports/mutation/mutation.json`; if you move it (`jsonReporter.fileName`), R3 is `n/a (env)`. So is a missing or unreadable report.
- `mutant-timeout` sets Stryker's `timeoutMS`: 120 seconds when you leave it empty.
- When Stryker says that tests cover a mutant but completed none of them, the runner did not run your tests. R3 is then `n/a (env)` as a whole, not MISSED. The note names the known case (Stryker's vitest plugin with vitest 5 and tests in `describe`) and what to use instead: jest, vitest 4, or a config that runs the suite per mutant.

### TypeScript timing

- Stryker's report has no times per phase, so there is `wall_s` only.
- Stryker writes its report at the end of the run. When the budget runs out before that, R3 is [`partial`](#partial) and the number of tested mutants is unknown.

**What to do when TypeScript's R3 is [`partial`](#partial) on a budget hit**, in this order:

1. Make the PR smaller: fewer changed lines, fewer mutants. The total in the note says how many there are.
2. Make the suite faster. With vitest it runs once per mutant, so its time multiplied by the number of mutants in a shard must fit `mutation-budget`.
3. Raise `mutation-budget` last, or lower `max-mutants`, so that the riskiest mutants finish and give a result.

### Limits

- Not supported: Yarn berry with Plug'n'Play (it has no `node_modules`) and `node --test`. The runner must be `node_modules/.bin/vitest` or `jest`.
- The Stryker version is fixed by the workflow.
- `baseline` measures nothing here: R3 gets one shard per changed production file, at most 4.

### How it works

- **node_modules.** ekit links the `node_modules` of your checkout into the project folder of its worktree, never over an existing one. Your copy is not touched.
- **Test names.** `vitest run <file> -t '^Describe( >)? test$'` and `jest <file> -t '^Describe test$'`. Both read `-t` as a regex on the test's full name. jest, and vitest up to 4.1.12, join the names with a space, and vitest from 5.0.0 with ` > `, so vitest's pattern takes both.
- **Outcomes.** A filter that runs nothing reads `none`, never a pass, even at exit 0. A file that does not load reads `build`.
- **Lines.** Each run of changed lines becomes a `--mutate file:start-end` range. Stryker mutates only what is fully inside a range, so the MISSED list is the diff. A mutant outside is counted in the note and is not a fail.
- **Stryker's version.** When `mutants-cmd` is the absolute path of a Stryker 10.0.0 installed by npm, as the workflow passes it, ekit reads the version from that install. It starts `stryker --version` for any other command, and when nothing else shows that Stryker starts: no listing, no line to run, no test runner or no report. No version there makes R3 `n/a (env)`.
- **vitest config.** ekit writes a temporary `stryker.conf.json` into the worktree, never into your checkout. Stryker's command runner runs the suite per mutant, with `coverageAnalysis: off`. A mutant's run stops at its first failing test (`--bail=1`), which has caught it. Stryker's first run, on the code as written, runs the whole suite, and so does each mutant's on a vitest before 4 (3.2 with pool `threads` takes 10 seconds to close after `--bail`) or one that does not say its version. `npx --no-install` starts once, before Stryker's first run on the code as written. That run and each mutant's then start vitest directly, with the environment `npx` gives (`node_modules/.bin` on `PATH`, `npm_package_version`, `INIT_CWD`), kept beside Stryker's sandbox folder in the worktree. When that environment cannot be read, when vitest does not start with it, and on Windows, each run goes through `npx --no-install vitest run`, with `--bail=1` as above. The shipped adapter file `ts.toml` has the same command. Stryker's vitest plugin (`@stryker-mutator/vitest-runner` 10.0.0) is not used, because on vitest 5.0.5 it completes no test nested in `describe` (4.1.12 works).
- **jest** runs with `--testRunner jest`: the plugin, with coverage per test, checked on nested `describe`s.
- **Not covered** is read from the report: `coveredBy` set, `testsCompleted` 0 and status `Survived` mean that the runner did not run the tests.
- **Budget.** When the report is missing on a budget hit, the total is the number of mutants listed before the run ([R3 cap, risk order and shards](#r3-cap-risk-order-and-shards)), or the one in Stryker's log when there was no listing.

## What each stack mutates

The tools make different mutants, so R3's strictness differs per stack:

| | cargo-mutants (rust) | Stryker (ts) | mutmut (python) | a declared tool (adapter file) |
|---|---|---|---|---|
| Operators, conditions, return values | yes | yes | yes | the tool's own (PIT, Stryker.NET, mull, ...) |
| String literals | no | replaced by `""` only | wrapped (`"XXtextXX"`) and case-changed | the tool's own |
| Arguments removed or set to `None` | no | no | yes | the tool's own |
| Module-level code | n/a | yes | no (functions only) | the tool's own |
| A repo can switch a mutator off | config (an R2 `needs-human` change) | `excludedMutations` in its Stryker config (same) | no | the tool's config, if the adapter file lists it in `config_files` (same) |
| `max-mutants` cap and risk order | yes, `--list --json` before the run | by changed lines, counted by Stryker's instrumenter | yes, mutmut's copies after listing | no: no listing before its run (note says so) |
| Shard count | cost-based, measured baseline | one per changed file | cost-based, measured test time; else one per changed file | one per changed file |
| No tool | | | | R3 `n/a`, named in the summary (tier 3; ekit's own lexical mutator, tier 2, is a later round) |

Surviving python string and argument mutants in ekit were mostly real gaps (a dictionary key, a git flag, an environment variable name): they block like any other. An equivalent one: see the R3 row of the [forbidden cheats](testing-standard.md#3-forbidden-cheats).

## Security and trust

**What runs the pull request's code, and with which token?**

| Jobs | Run the PR's code | Token |
|---|---|---|
| `red-first`, `baseline` (Rust, Python), `mutants` | yes: its tests, its build and the install scripts of its dependencies | `contents: read`, no other secret |
| `guard` | no; it can run a parser's install (below) | `contents: read` |
| `stack`, `plan`, `shards`, `report` | no: git, JSON and ekit's scripts only | `contents: read`, `pull-requests: write`; only `report` uses the second, for the comment |

- The caller grants only `contents: read` and `pull-requests: write`. Use the trigger `pull_request`, not `pull_request_target`: PRs from forks then get no secrets.
- `red-first` builds and runs the PR's new and changed tests. `baseline` and `mutants` run the mutation tool, which builds and runs the tests: once without a mutant, then again for each mutant. For TypeScript, Stryker, its plugins and the install scripts run code of the PR too.
- **The exception in `guard`.** With a [parser-backed](#parser) adapter file, `guard` and `red-first` first install the parser that the **base** branch's file declares (`red-first` after `setup-command`).
  - That runs the install and build code of the package and of its unpinned dependencies, with `GITHUB_ENV` and `GITHUB_PATH` writable for later steps. A PR can influence it, which is why `guard` has the read-only token too.
  - It is code the owner trusts (ADR 0001), not the PR's, and it is not sandboxed ([what ekit does not do](#parser)).

**What can a malicious pull request forge?**

- **R1, R3 and R4**, and R0's runtime half. Their results come from jobs that run the PR's code, so a malicious test can write a false one. The read-only token only stops it from editing the comment.
- **Whether R3 runs at all.** The `baseline` job runs the PR's code for Rust and Python, and its outputs decide whether shards run. A malicious test can forge them and skip R3.
- **Its own caller file.** On `pull_request`, GitHub uses the PR's version of the caller, so a PR that edits it changes what runs before a person reads it.
  - `.github/**` in `protected-paths` reports the change as `needs-human`. Keep the file behind review.
  - `setup-command` and `project-dir` come from that file and are trusted. The command runs at the workspace root, before the PR's tests, with the job's `contents: read` token and no secrets.
- **Not the stack.** With `stack: auto` the `stack` job reads the project at the base as well, and stops when the head has another: a PR cannot switch the stack its checks run with.

**Why R2 is the hard guard.** R2 runs in `guard`, from git diffs, without running code of the PR. So no test can change its answer, and it is also the check that finds weakened tests. When R1, R3 or R4 look good on a PR you do not trust, R2 and your own reading are what counts.

**Who can turn a red check green?** Everyone who may [waive](#waivers), which can include people with read access. An agent that holds your token posts as you: give agents their own token. A bot or app account never waives. Every waiver shows in the comment with its author.

### How it works: values and results

- **Values from the PR never become shell code.** Inputs, the outputs of `stack` (`stack`, `project-dir`, `error`) and those of `baseline` reach later steps only through `env`, the matrix and `if:` conditions, never inside a `run:` line. The target OS picks a runner from a fixed list; the raw value is never used. A folder name with a control character is an error, not an output.
- **Adapter files.** The commands of an adapter file for R1 and R4 run only in `red-first`; `guard` runs none of them. The workflow passes no `--adapter`: the engine finds your adapter file at the base branch ([stack resolution](#stack-resolution)), so its values are in no `run:` line. `tests/mech-review-workflow.test.sh` holds the workflow to these rules.
- **Merging the shards.** `mech-review.py merge` combines the shards' results. Each problem below is a `CI` `fail` entry, which reaches the comment and fails the check; the entries of the other shards are kept.
  - A shard is missing, or its result is for an older commit: the entry names it.
  - Each `mutants` result carries `shard: {k, n, max_mutants}`. A shard given twice, an index missing for `--shards`, or shards that disagree on head, base or cap give one entry (`mutants shards do not match: …`). A result without the field (an older engine) is checked on head and base only, unless another one carries it. A malformed field is named.
  - Each result also carries `stack: {stack, project_dir}` (its `--stack` and `--project-dir`, `.` by default), and `merge --stack S [--project-dir D]` counts only those of its own stack. Without `--project-dir` the stack alone is compared.
  - A result for another stack or folder is not counted; its entry names both and the shard: `mutants shard 1/2 produced no result: result is for stack python in web, not python in api`. The same goes for a result with no such field (`result has no stack field`: one engine runs both jobs, so none is older) or a malformed one (`result has a malformed stack field …`). The checks above then apply to the stack's own results.
  - `--envelope K` given twice is a usage error.
  - These fields come from jobs that run the PR's code. They catch wiring mistakes, such as one stack's artifact in another's merge, not forgery.
- **One entry per id.** The same entry from two shards collapses into one. Two different entries with one id are both kept, the later under a new id.

## R3 locally

### Developer machine

Checks run on CI.

- Developer machine (macOS, Windows, Linux; Python 3.9+, Git) runs the plugin (hooks, `scenarios.py`, `task-verify.py`, `finish-gate.py`, `preflight.py`) and `doctor` (ci-doctor).
- Hooks start the first 3.9+ of `python3`, `py -3`, `python` (`scripts/launcher.py`) in `sh`, Git Bash or PowerShell; plugin dir from env var `CLAUDE_PLUGIN_ROOT`.
- Unit tests fake shells and process table and run on every OS; real PowerShell or Git Bash only in `tests/windows-smoke.py` (Windows, `hooks-windows` job): verification debt on Linux and macOS.
- `preflight.py` counts `gh` as logged in when `gh auth status` or `gh api rate_limit` exits 0: a cloud session's `GH_TOKEN` is a stand-in its proxy swaps for the real token, which `auth status` calls invalid while every API call works.

Finish gate arming:

- `finish-gate.py --arm` arms a session from Claude Code's `UserPromptSubmit` (a prompt that starts with `/ekit:orchestrate-agent` or `/orchestrate-agent`) and from `PostToolUse` with matcher `Skill` (`hooks/hooks.json`):
  - the payload's `tool_name` is `Skill`, `tool_input.skill`, whitespace trimmed, is exactly `orchestrate-agent` or `ekit:orchestrate-agent`, the payload has no `agent_id` key (a subagent's tool call carries one: a subagent never arms the session) and `tool_response.success` is not `false`.
- Session start's working rules name the orchestrate-agent (main agent only), taste-it and finish skills; the Stop gate itself stays orchestrate-only.

One verify workflow for every agent (Claude Code, Codex, Copilot, Cursor, a person): `task-verify.py declare -- <cmd>`, `run -- <cmd>`, then `finish` before a done report.

- Commands belong to the checkout's branch, kept in the repo's common git dir (a detached HEAD: its worktree; a branch made from it starts with none); passes stay tied to the tree hash.
- The tree hash is of the checkout's files as they are, committed or not. `check`, `finish`, `ekit report`, `scenarios.py check` and the Stop gate all compare it:
  - tracked and untracked files count; files git ignores and untracked Python bytecode (`.pyc`, `.pyo`) do not;
  - the repo's own worktrees inside the checkout, such as those in `.claude/worktrees/`, do not count, whatever their folder: adding one, committing in it or removing it leaves the checkout's passes valid (#327);
  - a clone inside the checkout and a submodule count by the commit they are at: a new commit there changes the hash, an uncommitted edit there does not.
  - session start and the Stop gate take it in `finish-gate.py`'s own process (#399); only when that fails do they start `scenarios.py tree-hash`, whose exit code and words they then give.
- Commands kept under a session id (ekit 0.5) stay in the store unread; `--session`, `check SESSION` and `--hook` are accepted and ignored.
- `finish` asks `finish-gate.done_verdict` (scenarios, then `check`), the Stop gate's own question: exit 0 with the backing lines, 1 with what to do.
- `finish --hook` is that check as a stop hook (payload on stdin; Claude Code's and Copilot's field names; a stop whose last message is not a `## Finish: done` report, or with `stop_hook_active`, passes; no last message counts as a done claim; a refusal is `{"decision": "block", "reason": ...}`); `hooks/copilot/ekit.json` registers it on Copilot CLI's `agentStop`.
- `install-pre-push` writes a `pre-push` hook into `git rev-parse --git-path hooks` (core.hooksPath honored) that runs `check` and refuses the push unless it exits 0 (`git push --no-verify` skips it);
  - installing again rewrites its own hook;
  - a hook ekit did not write is left as it is, exit 1, naming the line to add.
- CI (mech-review) is unchanged.

Push gate (`scripts/push-gate.py`, Claude Code's `PreToolUse` with matcher `Bash`; [reference](reference.md#push-gate)):

- A command is a push when a simple command of it (split at `;`, `&&`, `||`, `|`, `&`, `(`, `)` and line breaks, a heredoc's body left out; backslash-newlines joined; `NAME=value` words, shell keywords and the wrappers env, command, exec, nohup, time, nice, timeout (and its duration), stdbuf and sudo, with their options and option values, before the program skipped; the string of `sh`/`bash`/`zsh`/`dash`/`ksh -c` (any short-option word holding `c`, after `-o VALUE`) read as a command, three deep at most; a `<<WORD` in quotes or `$(( ))`, or a `<<<`, starts no heredoc) is `git` (any folder, `.exe`) whose first word after git's own options is `push`; a merge when it is `gh pr merge`, or `gh api` with `-X PUT`/`--method PUT` and a `pulls/<n>/merge` path. Quotes that do not pair: the line is split at whitespace.
- Its checkout: the payload's `cwd`, moved by each `cd <dir>` before it and by its `git -C <dir>` options; `git rev-parse --show-toplevel` there, or no checkout (passes).
- Refused, exit 2, reasons on stderr, last line `[ekit] Next: ...`, while `ekit.open_mistakes(..., head=HEAD's entries)` names one (as `mech-head --pre-push`; its `Mistake:` entries less the files that a parent other than the first of a merge in `git rev-list --first-parent --merges --parents <merge-base>..HEAD` holds (one `ls-tree` per such parent); an entry only the merge result holds stays; no ref is read for it; with no default branch every entry stays; on the default branch itself none is new), or a `.ekit/pre-push.toml` command of `git show HEAD:.ekit/pre-push.toml` is not green by task-verify's `on_these_files` on the runs whose `tree` and `head_tree` are both `HEAD^{tree}` (its `covers` commands too; `task-verify run` records `head_tree`, HEAD's tree when the run started, and an older record without it counts for nothing here), or that file does not read (`format` not the integer 1, a key other than `format`/`command`, a command without text `run` and `why` or with another key; python 3.9/3.10: a line that is not `key = <integer or one-line string>`, `[[command]]` or a comment).
- Passes with no output: any other tool, a payload without a string `tool_input.command`, a command with no push or merge (no git call), no checkout. Passes with one stderr line: a payload that is no JSON, any exception of the kit.

One entry command: `scripts/ekit.py <tool> [args]` runs any kit tool inside the entry's own process (`runpy`; `scripts/<tool>.py` with a `__main__` block, less the scripts `hooks/hooks.json` runs and `launcher`/`shells`);

- session start prints it as `[ekit] Entry command: <python> -I <kit>/scripts/ekit.py`, a line bash and PowerShell read alike (`launcher.shown`), and prints no other command line (the `[ekit] Python:` and `[ekit] Scenario runner:` lines are gone: the scenario runner is `ekit scenarios`).
- A tool's exit code passes through; a refusal (2), failure or crash adds one `[ekit] Next:` line on stderr, commands in the entry's form.
- `ekit report --repo <checkout>` prints the finish report's features, `Backed by:`, `Env:` and the mistake log's lines new on the branch (exit 0 done may be reported; 1 not, no `Backed by:`; 2 usage or no git repo).
- The mistake log:
  - `ekit rule-line [--repo DIR] [--mistake TEXT] [--evidence TEXT] [--round SHA]... LINE` takes a mistake-to-check result (`Rule added:`, `Rule promoted:`, `Rule removed:`, `Made impossible:`, `Environment fix:`, `No check:`) or a round line (`Mistake: <sha>: <line>`, `Not a mistake: <sha>: <why>`)
    - and writes one TOML entry file, `.ekit/mistakes/<YYYY-MM-DD>-<slug>.toml` in the working tree (the slug: the line's first six words and a mark of the branch and the line, so parallel branches never write one file; a name taken gets `-2`, `-3`...),
    - with `result`, `mistake` (default: the line's text), `evidence`, `rounds` (full shas: a round line's own, then each `--round`), `date` and `branch`;
  - the agent commits it on the work branch.
  - Another line, an option with no value, one after the start of an unquoted line (it may be a word of the line), text that is not UTF-8 or a round naming no commit: exit 2, nothing written, and a `[ekit] Next:` line;
  - a line already in an entry: nothing written, exit 0, but with a `--round` no entry of the line has, that round is added to the branch's own entry of it (exit 2, nothing written, when that holds what rule-line cannot write back), or, the line being in entries merged before or symlinks alone, to a new entry;
  - an entry file that cannot be written: exit 3, every entry as it was before.
  - New on the branch: an entry file the merge-base of HEAD and the default branch does not hold (default: origin/HEAD's target, else the first of `origin/main`, `origin/master`, `main`, `master`; on that branch, HEAD's tree; none: every entry), printed by file name (by date, one day's by their words);
  - a file that does not read is skipped and named on stderr, and one whose `rounds` is no list of strings names no round, said there too;
  - keys added later (`second_example`, `resolved_by`) are kept.
- Repeats:
  - `rule-line [--repo DIR] --seen` (no line; a line with it: exit 2) prints `<.ekit/mistakes/<file>>: <result>` per unresolved `No check:` entry and per `Mistake: <sha>:` entry no result entry's rounds name, in the working tree (no `resolved_by`; no symlink), by file name, exit 0 with none;
  - `--second-example <entry>` (the path as `--seen` prints it, or another form of it: absolute, `./`) adds `second_example` to the new entry, and any path `--seen` would not print, or an entry holding a value other than a string or a list of strings or a quoted key (a hand-edited date or table), is refused, exit 2 and a `[ekit] Next:` line naming `--seen`, nothing written;
  - a `Rule added:` or `Made impossible:` line citing it rewrites that entry with `resolved_by` (the line), its other keys kept.
  - A line already recorded is checked first: the citation is then not checked.
- Round accounting:
  - a fix-round commit is one in the same range (merge-base..HEAD; on the default branch none; with no default branch, every commit of HEAD) whose body, the message less its first line, carries a whole line `round: <source>` or `mech: <id>` (as `ekit rounds` reads it);
  - it is covered when an entry of the working tree's log lists its full sha in `rounds`.
  - `report` exits 1 while one is not, naming each on stderr (short sha and subject), with no `Backed by:` line and an `[ekit] Next:` line (record `Mistake: <sha>: …`, `Not a mistake: <sha>: …` or a result with `--round <sha>`, commit it, run the report again, a rebased round's entry for its new sha; with a failing verify command too, both).
  - After the entry lines it prints `Open mistake: <sha>: <line>` for each `Mistake:` entry new on the branch whose commit (the full sha its own `rounds` keeps) no result entry (one of the six result prefixes) lists in its `rounds`; those lines leave the exit code alone.
- Extra work after the first review:
  - `ekit mech-head` with neither `--pre-push` nor `--pushed`, the call before a review, notes the head it verified (exit 0 or 1) for the branch, in `first-review/` beside task-verify's records, unless the branch has a noted head. One that is no ancestor of HEAD (a rebase) or that the default branch holds (a name used again after its merge) does not count, and a new one takes its place. A detached HEAD notes nothing; a store that cannot be written is said on stderr and changes neither the exit code nor stdout.
  - `report` ends with `Extra after review: <short sha> <subject>` for each commit after that head whose body has no `round:`, `mech:` or `finding:` line. It follows the branch's own line (`git log --first-parent`), so what a merge brought in is not listed; nor is a merge, or a commit that touches `.ekit/mistakes/` alone.
  - Those lines leave the exit code alone too. No noted head: no line. Extra work inside a commit that also carries such a line is not seen.
- The verify store's `rules.json` is no longer read or written.
- mech-review reads an entry file as data: a PR changing only `.ekit/mistakes/` gets no R1 or R2 entry (R1 sees no production change; R2 no test).
- No hooks: a skill's `entry.md` (copy of `ekit.FALLBACK`) names the plugin's `scripts/ekit.py`, else `$HOME/.ekit`'s.
- The scenario runner's verdicts:
  - `scenarios.py` ends each that is not green with its own `next:` line on stderr (what it means, what to run next), after its stdout lines, for any caller; through the entry, the `[ekit] Next:` line points at it.
  - `can-fail` exit 1 (`CANNOT FAIL`: tighten the assertion, the same `can-fail <ref>` again; a regression guard may stay),
  - `seeded` exit 1 (`CHECKS NOTHING YET`: not seeded, the same `seeded <id>` again),
  - an `N/A` (exit 4, or beside an exit 1)
  - and a `run` whose verdict is `NOT-RUN` (no proof either way: install what it names, or verification debt),
  - an `ERROR` (exit 2: fix it, the same call again),
  - a `can-fail` that cannot check out its baseline (exit 2: nothing proven, no check by hand stands in; the right ref, the same call outside the sandbox, or debt),
  - and a `check` that says `cannot run here:` (install it and run again, or a blocked report naming each scenario).
- Doctor and drift:
  - through the entry, `mech-review doctor` exit 1 (a `fail` entry) adds `[ekit] Next:` go by the result's `mode` (`adopt`: do each entry's `hint`, commit, run doctor again; `ask`: ask the user which project, never pick one; `setup` or `repair`: that mode's file; null: read the entry; a hint asking for a newer Python: that Python in place of the entry's own; none: stop and report it),
  - and `mech-review drift` exit 1 (a manifest no plan entry covers) adds: an entry for its folder or the folder under `ignore`, commit, the same drift again.
  - ci-doctor runs both through the entry and lists no exit code of theirs.
- The mech checks for a named head:
  - `ekit mech-head --repo <worktree> --base <base> --head <sha> [--pre-push | --pushed]`
    - reads the stack flags from the repo's mech-review caller (the first `.github/workflows/*.yml` whose `uses:` line calls `mech-review.yml`, an adopter's `owner/repo/...@ref` or ekit's own `./...`: its `stack`, `project-dir`, `test-paths`, `protected-paths` and `agent-branch-prefix`; the workflow's defaults for an input it leaves out, or with no caller),
    - settles `stack: auto` as `mech-review resolve` does (a plan with several stacks to run: exit 2, each stack named with the flags of its own call),
    - checks the head first, as `verified-commit.py --expect <sha>` does (`--allow-behind` unless `--pushed`), so a stale head is refused before any check runs; the remote tip is that of the branch a push updates, not of the branch it was made from,
    - then names the flags on stderr (`mech-head: stack flags: ...`) and runs `mech-review all` with the worktree's branch as `--head-branch`.
  - A flag given replaces the caller's value for that flag; other words go to `all` as given.
  - Its result goes to stdout only for the named head:
    - exit 0 (no fail entry) or 1 (a fail entry);
    - 2 no result;
    - 3 refused (another commit, both named; with `--pushed` also a branch that is not pushed; or an open mistake, below);
    - 4 cannot tell (the head names no commit, no git worktree, a remote that cannot be asked); on 3 and 4 nothing on stdout.
  - With `--pre-push` (the call before a push) or `--pushed`, a verified head is then refused (exit 3) while the worktree holds an open mistake (an `Open mistake:` of `ekit report`; here the log is HEAD's: a result not committed closes none, and a `Mistake:` HEAD holds is open whatever the working tree did to it), each named as `refused: Open mistake: <sha>: <line>`;
    - through the entry its `[ekit] Next:` line says to run mistake-to-check on each, record its result with `rule-line --round <sha>`, commit it and run the call again.
  - The review request's call, with neither flag, never refuses for it.
  - With `--pushed`, a branch that is not pushed is refused (exit 3): `refused: <sha> is not pushed (origin has no fix)`; also on a detached HEAD or without the remote. An upstream of another name is named in that line. (`verified-commit.py` itself passes such a branch.)
  - With `--pre-push`, exit 0 ends stderr with the push command for the checked commit and the branch it was compared with: `[ekit] Next: git push origin <full sha>:refs/heads/<branch>`.
    - No other outcome prints one: not a refusal, a fail entry, no result, or a call without `--pre-push`; nor a detached HEAD or a missing remote, where there is no branch to name.
    - When that branch is the remote's default branch and the branch here has another name (`push.default` `upstream` on a branch made from `origin/main`), there is no command either: the last line says so, `mech-head: no push command: a push of fix would update main, the default branch of origin`. The remote is asked for its default branch; when it cannot be asked there is no command, and when it names none, `main` and `master` count as it.
    - mech-head pushes nothing itself.
  - Through the entry, exit 1, 2 (no result), 3 and 4 each add an `[ekit] Next:` line:
    - the fail entries go back with the review's must-fix findings;
    - no result names each case (one call per planned stack; a project auto cannot settle is never picked; a stack without mech checks is verification debt);
    - a refusal for another commit means no review and goes back to the agent;
    - a refusal for a branch that is not pushed says to push it, with the command the `--pre-push` call ends with, and to run the call again;
    - a check that could not be made is fixed and rerun, never sent to the agent.
  - orchestrate-agent runs it for every review request and push, and lists none of its exit codes.

Verify command whose runner is not installed, e.g. `python3 -m pytest`:

- `task-verify.py check` and Stop gate's reason say `n/a (env): install module pytest for python3 (that Python finds no pytest; ...)`, or `install jq (bash finds no jq)` for a command its shell does not find, not `the run exited 1`;
- gate still holds a done report; the reason names the fix.
- task-verify asks only after a failing exit, only for one plain simple command (after session-start's `cd <dir> &&` steps):
  - every word only letters, digits, `_ . / : + = -`;
  - first a name or path, never `-x`, `.`, `..`, `NAME=value`;
  - any separator, redirect, quote, expansion or leading assignment → failed run, never a guess.
- Asked through the run's own shell, started as the run is (shell, folder, environment: `BASH_ENV`, `~/.zshenv`, relative PATH entries apply):
  - that python with its flags runs `-c` find_spec for the `-m` module (9009 = Windows Store stub);
  - else the shell's missing-command exit for the word (bash, sh 127; cmd 9009; PowerShell 1).
- Installed runner that fails, or question that fails or takes over 10 s → failed run.
- Run output is not read.

On Windows `doctor` names paths with `/`, as CI. Its sandbox trial copies as mutmut does; mutmut is POSIX only, so CI (Linux) judges R3.

Scenarios (`scenarios.py`):

- `run [ID] [--by WHO] [--jobs N]`, N scenarios at once (default 1, one at a time: scenarios of one repo may share a port or a file), printed and recorded in the scenarios' order whichever ends first;
- `--jobs` with another command, or not a positive whole number: exit 2.
- One run file each:
  - `run.py` → hooks' Python;
  - `run.sh` → bash (Git Bash on Windows, never WSL's);
  - `run.ps1` → `pwsh`, else Windows PowerShell.
- run.ps1 exit code: own `exit N`, else 1 if an error stops it, else last native command's (0 if none); not bash's rule: a run.ps1 handling a native command's failure ends `exit 0`.
- Path with `[ ]`: to pwsh as is, to Windows PowerShell 5.1 escaped (5.1 checked only against PowerShell's source).
- Shell missing → `NOT-RUN <id>: <shell> is not on this machine (env)`; `check`: `cannot run here`; Stop gate: verification debt, `## Finish: blocked`.
- Timeout (any run file) → FAIL, every descendant stopped (POSIX: by parent pid, own-session children and theirs included, then process group; Windows: job object).
- Background children stop with the scenario at normal exit (POSIX: own-session orphan outliving it untracked).
- Untracked Python bytecode is no repo change; failed transcript kept; artifacts listed.

`- feature: <name>` in a scenario's SCENARIO.md (taste-it's seeded scenarios) marks its feature, outside fenced blocks and HTML comments (opened where `<!--` starts a line).

- Named FAIL: two such lines; top-level `-` field keyed `feature` in another form; fence or comment left open above one; unreadable SCENARIO.md.
- Gherkin's `Feature:` and nested bullets are text.
- Unfiltered `run`, and `check` of a full run on the files as they are, end with `N of M features working` after `check`'s verdict line (N: features, case and spacing aside, whose scenarios all PASS; none in a run that modified the repo; no line if none marked).
- `seeded <id>` runs a scenario and its children on the files as they are, no results.json.
  - Fails → `SEEDED ✓`, reason, its last line (stderr, else stdout), transcript kept;
  - passes → `CHECKS NOTHING YET` (exit 1);
  - `N/A` (env, exit 4);
  - `ERROR` (exit 2, naming what changed): missing, empty or bad feature line, two run files, write into the repo (from git status and HEAD).

Driving guide and feature list, beside the scenarios and read as SCENARIO.md is (fenced blocks and HTML comments are text): `.ekit/scenarios/GUIDE.md` (taste-it's setup step: `## Launch`, `## Ready`, `## Doctor`, `## Drive`, `## Cleanup`, field line `- proof: <scenario id>`) and `.ekit/scenarios/FEATURES.md` (one top-level `- <name>` per feature).

- `check` adds, after its features line, on every verdict (a recorded full pass, a fresh, stale, partial or failed run, no results):
  - with GUIDE.md one `driving guide: proven by <id>` (the last full run on the files as they are, a recorded pass or a fresh unfiltered results.json from a run that left the repo as it was, has a PASS for `<id>`) or `driving guide: draft (<reason>)` (no `- proof:` line; `proof scenario '<id>' does not exist`; `proof scenario '<id>' has no PASS in a full run on the files as they are`);
  - with FEATURES.md one `no scenario: <name>` per feature no scenario's `- feature:` line names (case and spacing aside), in list order, each name once.
- Neither file: no line.
- Exit codes and the lines before them are unchanged; the Stop gate reads the ids of a `cannot run here:` verdict from that line only, so a `; ` in a later line names no scenario.

R3's runner stops an over-budget run with `SIGTERM` where the OS has no process groups. `MECH_TEST_STUB` (test seam replacing the toolchain) may be a `.py` file, run with the engine's Python.

Python 3.11+ (`tomllib`) only for:

- adapter file (`--adapter`; older: usage error saying so);
- crate's `.cargo/mutants.toml` (rust R3; clear error);
- [stack plan](#stack-plan) (`drift`: usage error; session start prints one `[ekit] Stack plan:` line: drift check needs 3.11+, CI still runs it; other lines unchanged).

All else 3.9+. A repo with no plan needs none of it. On 3.9 and 3.10, R2's python mutation-config rule compares pyproject's `[tool.mutmut]` table (and subtables) as text, comments and blank lines left out; an edit elsewhere in the file is no mutation-config change on any python.

`scripts/r3-local.py` runs this workflow's R3 jobs locally, so a MISSED mutant shows before the review request. POSIX only; Windows: WSL (native Windows exits 2).

```bash
python3 -I scripts/r3-local.py --base origin/main --stack python --test-paths 'tests/**' --test-paths '.ekit/scenarios/**' --mutation-budget 30 --max-mutants 160 --env-dir ~/.cache/ekit-r3env
```

- Setup: stack's R3 tool at the workflow's pins (adapter `r3_tool`).
  - python: venv with `pytest==9.2.0`, `mutmut==3.8.1`, then project dir's `requirements*.txt`, from a checkout of head (`git archive`; pip in the project dir there, as CI, so `-c`, `-r ../x.txt`, `-e .` resolve the same; a link out of the checkout left out, named on stderr: CI keeps it and never follows it); venv first on `PATH`; `PYTHONPATH`, `PYTEST_ADDOPTS` dropped.
  - ts: `@stryker-mutator/core@10.0.0` and `jest-runner` in own npm prefix, as `--mutants-cmd`.
  - rust: `cargo install cargo-mutants@27.1.0`, workflow's cargo env.
  - `--env-dir` keeps and reuses it while pins and requirements files match; else temp dir, removed after.
  - `setup-command`, `extra-apt-packages` not run: install those yourself.
- Locks:
  - one run per env dir (`flock` on `.ekit-r3-env.lock`): a second exits 2 at once, before any step, naming the first's pid: it stops without waiting for the machine lock.
  - One run per machine (`flock` on `/tmp/ekit-r3-local.lock`, one path for every user and env dir, not under `$TMPDIR`; first run makes it writable by every user):
    - a second prints `r3-local: waiting for the r3-local run of pid N` once, waits up to `--wait-limit` minutes (default 90, at most 1440), then exits 3 before any step (`waited N min for the r3-local run of pid N: R3 not run`).
  - Lock file never opened through a link (`O_NOFOLLOW`), must be a regular file with one link: symlink, dir, hard-linked file, one this user cannot open or make, or lock error other than busy (`ENOLCK`) → exit 2 at once: `r3-local: machine lock <path>: <why>`.
  - Locks go when their run ends, killed or not; a lock file left with a dead pid, or none, blocks no one.
- Steps:
  - `plan`;
  - `baseline --shards 4` (python: `--stats-out <env-dir>/out/r3-stats`);
  - every shard at once (`mutants --shard K/N`, each with CI's budget and `max-mutants`, `--mutant-timeout` else baseline's; python: `--stats-in` that dir, as CI);
  - `merge`.
- Defaults: workflow's (`test-paths` `tests/**`, budget 10, `max-mutants` 40); pass your caller's: `--test-paths` (repeat), `--mutation-budget`, `--max-mutants`, `--mutant-timeout`, `--project-dir`.
- Shards share this machine's CPUs (CI: a runner each): wall times, and mutants hitting mutmut's own timeout, can differ.
- Output: merged summary, R3 status (`tested/total`), each shard's note and wall time, the fail entries, each unconfirmed survivor (`unconfirmed <id> <file>:<line> <problem>`); results in `<env-dir>/out/` (without `--env-dir` removed, as output says). Tests head commit, not uncommitted changes.
- Exit 0: no fail entry, no unconfirmed survivor. 1: fail entry or unconfirmed survivor (the merged result exits 0 here, this run does not, so it is never read as `0 MISSED`). 2: setup failed, usage or git error, env dir in use by another run, a step gave no usable result, native Windows, machine lock path holding no plain file this run can open or lock. 3: waited past `--wait-limit` (R3 not run).

ekit's own development (not part of the plugin): `python3 scripts/ci-local.py --base origin/main [--head-branch NAME] [--r3-env-dir DIR] [--step NAME ...] [--unrunnable-ok]` runs what CI runs on ekit's PRs, in order, with inputs of `mech-review-self.yml`:

- `mech`: `mech-review.py all` with the checkout's own engine (beside the script, never an installed copy), `--stack python`, both test paths, `--protected-paths '.github/**'`, `--r0` with fresh temp dir (R0's runtime half, as `red-first` runs it on cache miss), `--agent-prefix '*'` (local branch names differ from the PR's).
- `suite`: `bash tests/run.sh`, tests workflow's `suite` job: every `tests/*.test.sh`, `tests/py`'s unittests among them (`py.test.sh`), on CI's Python 3.14 (first on `PATH`) via `uv run --no-project` (a `uv.lock` or `.venv` the run leaves in the repo fails the step).
  - Each failing test file gets a `FAIL` line: `suite: failed: Ran 2835 tests, FAIL in mech-modules.test.sh (Python 3.14)`.
- `r3`: `r3-local.py` with `--mutation-budget 30 --max-mutants 160`; a fail entry or unconfirmed survivor fails it.
- `scenarios` (in CI tests workflow's `scenarios` job): `scenarios.py run` beside the script on the working tree, every `.ekit/scenarios` scenario (about 5 minutes on 4 CPUs).
  - Any FAIL, or a write into the repo, fails it, naming each failed scenario and reason (`scenarios: failed: 1 of 40 failed: stack-plan/session-start (exit 1)`).
  - Under each runner `FAIL <id>: <reason>` line, the end of that scenario's transcript (CI keeps no transcript):
    - its last 40 lines, stdout and stderr, each cut at 300 characters, its last `ASSERT FAILED` line first when above them (`  transcript: <path> (last 12 of 12 lines)`, then `  | <line>`);
    - a transcript missing or unreadable is named (`  transcript: <path> is missing`);
    - a passing or not-run-here scenario gets nothing; verdict line and exit unchanged.
  - Scenarios run as the job runs them:
    - runner and scenarios on the `python3` of a throwaway venv (`python3 -I -m venv --without-pip`: no site-packages of the developer's Python, so no pytest), its `bin` first on `PATH`, `CI=true`;
    - the verdict line ends `(python3 without pytest, CI=true)`.
    - A scenario that passes only on a `python3` with pytest fails here as in CI (`ci-local/partial-run`).
    - No venv here, or a venv `python3` that still finds pytest (a `PYTHONPATH`), → `not run here: no python3 without pytest here: <why>`, no scenario run, never excused by `--unrunnable-ok`.
  - Scenario this machine cannot run → `not run here`, named with what is missing:
    - runner's `NOT-RUN <id>: <shell> is not on this machine (env)`, or a scenario failed by exit code alone (`exit N`; timeout or bad SCENARIO.md stays FAIL) whose last stderr line, and only `ASSERT FAILED` line, is `ASSERT FAILED: unrunnable here: <what>` (stdout not read; a message quoting such a line, or ending in captured output, is a FAIL).
    - lib.sh's `fail "unrunnable here: ..."` writes it (`stack-plan/session-start`: no `strace`, no `unshare`, `unshare -n` the host refuses, strace that may not trace; its old-python children: no Python 3.9 through `uv` or on `PATH`); a `run.py` writes it to stderr.
    - Beside a FAIL: step `failed`, still naming it.
    - Scenario checking for its tool another way → FAIL (false FAIL, never false pass).
  - Step runs `scenarios.py run --by 'ci-local scenarios step' --jobs <this machine's CPUs>` (ekit's scenarios keep their files, `HOME` and `EKIT_STATE` under their own temp cwd):
    - full pass recorded for its tree;
    - Stop gate's `scenarios.py check` takes any recorded full pass for the files as they are (from another worktree of the repo too) as green, no second run, naming it (`fresh PASS: 76 scenarios, a full run by ci-local scenarios step at <time> in <checkout> (tree <hash>)`);
    - filtered run never records one.
  - Verify commands (`task-verify.py`) likewise:
    - pass counts for its tree, whichever checkout ran it;
    - a command whose last run on the files as they are failed is not green, whatever passed on other files; an n/a run takes no failed run's place;
    - with no run on them, the main checkout alone rests on a pass in a linked worktree while that worktree is unchanged and the pass still counts there (`passed in the worktree <path>, unchanged since`); a linked worktree needs a run on its own files;
    - the store keeps the 20 latest runs of a command per checkout, and 20 of all removed worktrees together;
    - `task-verify.py covers '<unit command>' -- <full suite>` declares a covering command: its pass counts for the unit's too, unless the unit's own command failed later on the same files; its failed run counts when neither the unit's own command nor another covering one passed on them (never inferred: undeclared, both run).
  - The step passes only on exit 0 and a `PASS: n/n scenarios` verdict line (above any `N of M features working` line) with n > 0.

Each step ends `<step>: passed|failed|not run here: <detail>`.

- `not run here`:
  - no `uv`;
  - no Python 3.14 for it;
  - an `n/a` check;
  - engine or `r3-local.py` exit 2;
  - `r3-local.py`'s exit 3 (`--wait-limit`);
  - scenario runner with no verdict line (no scenarios, crash);
  - `PASS: 0/0`;
  - results.json the step cannot read.
- `FAIL` verdict whose rows name no failure → `failed`, never pass.
- Exit 0 every step passed, 1 a step failed or did not run here, 2 usage or base not a commit (no step ran).
- Runs as root in a cloud session as is. No other OS simulated: macOS job stays CI's.

`--step NAME` (repeatable: `mech`, `suite`, `r3`, `scenarios`) runs only those steps, in CI's order.

- When the base's diff to HEAD (`git diff --name-only base...HEAD`: from merge base, the range mech and r3 test) changes a file under `scripts/`, a run leaving a step out ends with one more line naming each left-out step in CI's order: `not run here for this base: r3, scenarios (left out by --step; a change under scripts/ runs every step: verification debt)`;
  - so does a diff git cannot read (`the change could not be read (<git's error>), so it may be under scripts/`).
  - The line never changes the exit code.
- A PR whose base is not the one a full run used (stacked layer, split from a verified branch) runs ci-local against its own base: R3 on the whole branch does not cover each layer's own mutants.
- `--unrunnable-ok`: `scenarios` step `not run here` only for scenarios this machine cannot run (each named with what it lacks) exits 0, once at least one scenario passed.
  - Still exit 1:
    - a FAIL beside them;
    - every scenario unrunnable (nothing ran: in CI a drifted install);
    - every other `not run here` (as above, or a short verdict its rows do not explain).
- Tests workflow's `scenarios` job (`.github/workflows/tests.yml`, ubuntu-latest, beside `suite`) runs `python3 -I scripts/ci-local.py --step scenarios --unrunnable-ok` on every PR and push to main:
  - red = a scenario failed, named in the `scenarios: failed:` line;
  - one the runner could not run is named with the tool in the `scenarios: not run here:` line, job green.

Before it the job installs:

| Host tool | Scenarios that need it | Without it |
|---|---|---|
| `strace`, allowed to trace (ptrace) | `stack-plan/session-start` | `unrunnable here: strace is missing` / `strace saw nothing (ptrace not allowed here?)` |
| `unshare -n` (as non-root a user namespace too: job sets ubuntu 24.04's AppArmor `kernel.apparmor_restrict_unprivileged_userns=0`, puts first on `PATH` an `unshare` running `/usr/bin/unshare --map-current-user`) | `stack-plan/session-start` | `unrunnable here: unshare is missing` / `unshare -n is not permitted` |
| Python 3.9 from `uv` (`uv python install 3.9`, found offline; `old-python` also takes uv's 3.10), else `python3.9` or `python3.10` on `PATH` | `stack-plan/session-start/old-python`, `stack-plan/session-start/verify-defaults/old-python` | `unrunnable here: no python 3.9 ...` |
| `node` | `mech-review-ts/cap`, `mech-review-ts/cap/budget` | a FAIL (`node not on PATH`): no `unrunnable here:` message |
| `python3 -m venv`, PyPI first time (pytest 9.2.0, mutmut 3.8.1 wheels, built once per machine under `~/.cache/ekit-scenarios`) | `mech-review-python/real-mutmut` and its children (`cap`, `own-config`, `symlinks`, `untracked`), `mech-review-doctor/sandbox` and its children (`above-project-dir`, `docs-link`, `tests-links`) | a FAIL (`pip install pytest mutmut failed`) |
| `bash`, `git`, `jq`, `python3` 3.9+ | every scenario (lib.sh) | a FAIL |

ubuntu-latest has `node`, `jq`, `git`, `python3`; job adds `strace` (apt), the `unshare` shim, `uv` (`pipx install uv==0.11.32`) with its Python 3.9. Missing tool marked FAIL fails the job: false red, never false green.

Tests workflow's `suite` job caches Maven's downloads (`~/.m2/repository`), key: runner OS + hash of Java fixture poms (`tests/fixtures/**/pom.xml`, `pom.xml.r0`), restoring an older one by OS prefix; after an exact hit nothing new is saved until a pom changes.

## R3 cap, risk order and shards

Why: a 505-mutant PR overran its shard budget, leaving unreached mutants MISSED.

- **Cap.** At most `max-mutants` (default 40) mutants tested per PR, the riskiest; the rest untested: R3 `partial (tested/total)`, never `pass`, note `N past the cap (max-mutants M): untested` (ts: by changed lines, below).
- **ekit's own caller: `max-mutants: '160'`, `mutation-budget: '30'` in `mech-review-self.yml`** (owner's choice, measured by `r3-local.py --base origin/main --stack python --test-paths 'tests/**' --test-paths '.ekit/scenarios/**' --mutation-budget 20 --max-mutants 160` on e05a90c):
  - a shard's 40 mutants take about 16 min after the listing, leaving about 14 for one whole-suite clean run and one retry (suite 418-465 s on CI); other survivors stay targeted-only or unconfirmed entries (allowed).
  - A listing alone over budget (about 6,000 mutants): [`partial`](#partial), whatever the cap.
- **What the count stands for.**
  - Capped run (rust, python): `checks.R3.by_risk` = `{class: {tested, total}}` per class present (`branch`, `return`, `arithmetic`, `rest`, `string`);
  - note ends `; by risk class, tested/total: branch conditions 12/12, returns 20/31, arithmetic 8/40, rest 0/300, strings and arguments 0/216`, summing to the check's tested/total (a mutant mutmut left unrun, or an unconfirmed survivor, is untested).
  - Each shard counts its share, shard 0 also the past-cap mutants;
  - `merge` sums them into `; all shards, by risk class, tested/total: ...` unless a shard is missing, lacks counts, or has malformed ones or ones not summing to its tested/total.
  - The comment (under the `R3 timing` line, [R3 timing](#timing)) and `mech-summary.py` (its R3 line) print `R3 by risk class, tested/total: ...`, dropping counts not summing to the check's tested/total.
  - None for: a run within the cap; unknown total (budget-cut listing); `n/a` or a failed baseline; the `baseline` step's `baseline ok: N mutants, T under max-mutants` note; `max-mutants not applied`; ts (Stryker), yet.
- **Risk order.** Branch conditions, returns and boolean literals, arithmetic, the rest; string and argument mutants last. Ties: file, then position (rust) or function and mutant number (python), then name, so every run picks the same set.
  - rust (`cargo mutants --list --json`): branch = `MatchArmGuard`, operators `==` `!=` `<` `>` `<=` `>=` `&&` `||` `!`; return = `FnValue` (`true`/`false` included); arithmetic = `+` `-` `*` `/` `%` `&` `|` `^` `<<` `>>` (and `=` forms); `MatchArm` and the rest after.
  - python (the edit in mutmut's copies under `mutants/`, written by step 1 before any mutant runs):
    - branch = an edit inside a condition (`if`/`elif`/`while`/`assert` test to its end, match subject, pattern or guard, comprehension `if`, conditional-expression test; via `ast`, so continuation lines count), on an `if`/`elif`/`while`/`assert`/`match`/`case` line, or of a comparison or `and`/`or`/`not`/`is`/`in`;
    - last = string literal, argument dropped or set to `None` (`return f(a, b)` -> `return f(a)` too);
    - return = `True`/`False`, or the whole returned value replaced by `None`;
    - rest (behind arithmetic, whatever operators the old value held) = any other whole value → `None` (`total = n * 2 + 1` -> `total = None`);
    - arithmetic = operator or number; return = other `return`-line edit; unexplained edit = rest.
- **Where the cap applies.**
  - Each shard lists the PR's mutants itself (rust `--list --json --in-diff`; python step 1 over all changed files, keeping mutants on changed lines or unplaceable, [Python R3](#python-r3-mutmut)), risk-sorts, caps, deals round-robin;
  - shard `k` runs its share (rust: anchored `--re`, no `--shard`, `--in-diff` kept; python: `mutmut run <name> ...`);
  - shard 0 also reports the past-cap mutants as untested.
  - Empty share: `0 mutants in this shard`, `pass` 0/0, nothing merged (python still pays a listing run).
  - Within the cap:
    - rust uses cargo-mutants' `--shard k/n`;
    - unsharded python keeps the touched functions' filters when every candidate is on a changed line;
    - a python shard names its mutants one by one.
- **A run that leaves the pick** (rust): cargo-mutants ORs `--re` with `examine_re` in the crate's `.cargo/mutants.toml`. A capped shard running a mutant outside its pick: `n/a (env)` naming `examine_re`, never `pass`. A capped note's `tested/total` is the check's.
- **A listing the budget cut** (python): that shard's `total` is unknown (`tested/?`), never a dealt count.
- **Unreached is untested.** Never reached: untested ([`partial`](#partial)), no MISSED. Ran and survived: MISSED. python: missed only after its retries ([Python R3](#python-r3-mutmut)); awaiting, left out of, or cut short in its whole-suite retry = untested.
- **Each shard names its stack**. A `mutants` result carries `shard: {k, n, max_mutants}` and `stack: {stack, project_dir}`; `merge` counts a shard only for its stack (and, with `--project-dir`, folder) ([Security and trust](#security-and-trust)).
- **Shard count** (`baseline` job) = `min(4, mutants, ceil(estimated minutes / (budget / 2)))`, at least 1; none is empty.
  - rust: `mutants` = listed count capped at `max-mutants`; estimate = that × baseline build + test seconds.
  - python:
    - `baseline` runs step 1 once at head (as shards run it; an early stop because no test reaches a mutated function counts).
    - Its stats run is the whole suite, traced: test time (`checks.R3.timing.baseline_test_s`) = sum of the per-test durations it leaves in `mutants/mutmut-stats.json` (collection, imports and fixtures outside a test excluded, as in [what the budget holds](#python-r3-mutmut); a suite that is mostly fixtures is sized low, never passed on it: a shard its budget cuts is [`partial`](#partial)).
    - A listing that kept no durations (the early stop) has the suite run once more for them (`python3 -B -m pytest -x -q -p no:cacheprovider --ignore=mutants --junit-xml=<temp file>`): test time = that XML's session time (`testsuite` element's `time`), not the terminal summary.
    - Step 1 gives the changed-line mutants (`mutants` in the baseline JSON), capped at `max-mutants`; estimate = that × test time (shard listings excluded).
    - The listing gets `mutation-budget`, and that extra suite run, when there is one, gets it again.
    - Per-mutant timeout: mutmut's (`timeout` null).
    - No changed-line mutant: `run` false, 0 shards, R3 `pass` (`0 mutants on changed lines`), as rust.
  - python, nothing measured (mutmut not runnable; listing stopped (a red suite: `failed to collect stats`) or over budget; no durations from it and the extra suite run red, over budget, or with no session time in its JUnit XML (`-p no:junitxml` in `addopts`); unreadable results; repo configures `[tool.mutmut]`; no manifest in project-dir): one shard per changed production file, at most 4, note `... in N shard(s); test time not measured (<why>): one shard per changed file`.
  - ts: nothing measured: one shard per changed production file, at most 4.
- **ts (Stryker), by changed lines.** `--mutate` takes line ranges, so the cap picks changed lines (a mutant exists only when all its lines are in a range), counting mutants first:
  - `@stryker-mutator/instrumenter`, under `node` from the Stryker install the command names, lists the changed files' mutants (mutator, lines) twice at default parser options:
    - (1) the config's `mutator.excludedMutations` off (none without config), `// Stryker disable` mutants out: what the run makes, source of the under-cap decision, pick and `total`;
    - (2) every mutator counted as excluded: the upper bound of any run (Stryker 10.0.0 drops a call statement's `CallExpression` mutant when another is left there), for the n/a guard below.

  The config is read as data, never run:

  - the first file Stryker finds (`stryker.conf.json`, then `.js`, `.mjs`, `.cjs`; then `stryker.config.*`, `.stryker.conf.*`, `.stryker.config.*`), if JSON.
  - No cap (every changed line runs, budget the only stop, note `max-mutants not applied: <why>`) if it is code (`.js`, `.mjs`, `.cjs`), not a JSON object, has a `mutator.excludedMutations` that is not a list of names, or sets `ignorers` or `ignoreStatic`.
  - An `Ignored` mutant counts in neither `tested` nor `total`; the past-cap count is the run's own, in note and partial entry (no `up to`).
  - The listing runs in its own temp dir, absolute paths, no repo code.

  Risk class by mutator (the risk order above):

  - branch = `ConditionalExpression`, `EqualityOperator`, `LogicalOperator`, `BooleanLiteral` dropping a `!`;
  - return = `BooleanLiteral` flipping `true`/`false`, `ArrowFunction`;
  - arithmetic = `ArithmeticOperator`, `AssignmentOperator`, `UpdateOperator`, `UnaryOperator`;
  - last = `StringLiteral`;
  - between = the rest (`BlockStatement`, `CallExpression`, `ArrayDeclaration`, `ObjectLiteral`, `MethodExpression`, `OptionalChaining`, `Regex`).
  - Type-only code (type aliases, interfaces, import and export lists) makes no mutant.

  All of a default run's changed-line mutants within `max-mutants`: every changed line runs.

  - Else mutants go riskiest first (ties: file, first line, last line), each bringing all its lines;
    - the pick counts every listed mutant its lines complete and ends at the first mutant that would exceed `max-mutants` (a cap below the riskiest mutant's line count tests none, `partial 0/N`; one big branch mutant, e.g. a TSX `{open && (...)}` block, may take all of it).
  - The rest: untested, note `N past the cap (max-mutants M): untested`, R3 `partial (tested/total)`, never `pass`.
  - One shard per changed file: pick over all files, each shard runs its files' picked lines, and shard 0 reports the past-cap mutants.
  - More mutants than the upper bound on the picked lines: `n/a (env)` (e.g. `mutator.plugins` or a babel config changing parsing).

  No listing: no cap (every changed line runs, budget the only stop), note `max-mutants not applied: Stryker's instrumenter listed no mutant (<why>)`.

  - Causes:
    - no `node`;
    - `mutants-cmd` not a Stryker binary path (`npx stryker`, `pnpm exec stryker`);
    - pnpm or Yarn PnP install (shell shim in `.bin`, instrumenter not beside `@stryker-mutator/core`);
    - a `.js` file needing the repo's babel parser preset;
    - output not the listing (note names the bad row, the missing list, `no ekit-stryker-upper list in its output`, or the non-JSON list line, quoted).
  - The workflow's install (`npm install --prefix $RUNNER_TEMP/stryker`, absolute path) gets a listing.
  - A budget hit before the report: [`partial`](#partial), `total` = listed count, no MISSED; with a report, `Pending` = untested, never MISSED, never `pass`.

## Scheduled sweep

The sweep (python, mutmut 3.8.1): `mech-review.py sweep` mutates the production files `--paths` names at one commit and tests a bounded batch of never-tested mutants, riskiest first. The engine only reads and writes files, never calls GitHub; the owner's workflow keeps the record and posts the issue actions.

- **Inputs.** `--repo`, `--head` (default `HEAD`), `--paths GLOB` (repeatable; ekit: `scripts/**`), `--test-paths GLOB` (repeatable; never mutated), `--project-dir` (default `.`), `--max-mutants N` (default 40: the batch), `--mutation-budget MIN` (default 60: whole run, listing included), `--mutants-cmd`, `--record-in FILE`, `--record-out FILE`, `--open-issues FILE`, `--mutant NAME` (only that mutant, whatever the record: an issue's reproduce command).
- **The pick.**
  - mutmut lists the files' mutants (step 1, [Python R3](#python-r3-mutmut)); each one mutmut's files under `mutants/` place in a function gets a key, in R3's risk order ([R3 cap](#r3-cap-risk-order-and-shards)).
  - Batch: the first `max-mutants` keys with no verdict, the record's `retry` (unconfirmed survivors) after the untested mutants of their class; run by `mutmut run <name> ...` in the budget left.
  - None placed (no `.meta`, another mutmut layout): `n/a`, nothing tested, record kept.
- **The record.**
  - JSON `{"format": 1, "tested": {key: "caught" | "missed" | "other"}, "reported": [key], "retry": [key]}` (`retry` omitted when empty).
  - Key `<repo file>::<mutmut name>::<hash>`, hash = first 16 hex digits of the SHA-256 of the function's text at the swept commit: every same-name definition in the file's scope (inside `if`/`try` too; methods by class chain), first decorator to last line per `ast` (a column-0 line inside the body is the function's own).
  - A file not parsing here: keyed by its whole text; a name the file does not define: no key.
  - An edit of the function changes its keys, so its mutants are tested again; an edit of another function leaves them.
  - Each run drops unlisted keys of the files it placed mutants of, keeping all others (files with none placed, or not listed by a narrower `--paths`/`--mutant` run).
  - A missing record is empty; so is an unreadable, other-format (`format` not the number 1), non-string-key or unknown-verdict one, said on stderr and in `note`.
  - Testing nothing (exit 1): writes back the record read.
- **Verdicts.**
  - `caught` (mutmut's tests or a retry), `missed`, `other` (mutmut's timeout, suspicious, segfault, or hangs the whole suite): all recorded as tested.
  - Survivors get R3's retry ([Python R3](#python-r3-mutmut)) in risk order:
    - the module's own test files (by name or import; no changed test files on main; a set over half the test files skipped), a failure = caught;
    - then the whole suite.
  - `missed` (with its line) only when the whole suite passed with it in place.
  - Otherwise an **unconfirmed survivor**, listed under `unconfirmed` and in the summary with its `why` (budget ended mutmut's run, or came before its targeted or whole-suite retry, left under one whole-suite retry, or skipped the whole suite's clean run as not fitting; whole suite fails on the unmutated tree, note `the whole suite fails on the unmutated tree (exit N): K survivor(s) unconfirmed`; mutmut apply failed or wrote nothing, which also stands for a mutant whose place is not certain):
    - no issue, not recorded as tested, added to `retry`.
  - A budget-cut run records no mutmut `other` either.
- **The issue rule.**
  - Per file with a new confirmed MISSED mutant, one action in `issues`:
    - `{"action": "create", "file", "keys", "title", "body", "labels": ["mech-sweep"]}`,
    - or, when an open issue's body has the file's marker line `<!-- mech-sweep file: <file> -->`, `{"action": "comment", "issue": N, "file", "keys", "body", "fallback": {title, body, labels}}` (`fallback`: issue to open if the comment cannot be posted).
    - `keys`: the record keys reported.
  - The body gives per mutant `` - `<file>:<line>`: `<removed> -> <added>` (mutant `<name>`) `` (longer fence if the text holds backticks), the reproduce command (`python3 -I scripts/mech-review.py sweep --repo . --head <sha> --paths <file> --test-paths ... --mutant <name>`) and marker line `<!-- mech-sweep mutant: <key> -->`.
  - Markers count only as whole lines, path or key percent-encoded (UTF-8; letters, digits, `/-_.~:` kept): unique, never holding `<!--`, `-->` or a line break.
  - Readable body and summary text: a path or desc on one line, `<!--`/`-->` broken up, in a code span fenced longer than its backticks.
  - A mutant in the record's `reported`, or whose marker an open issue or its comments hold, is never named again.
  - `--open-issues`: JSON list of `{number, body, comments: [body]}` (GitHub's issue objects); anything else, or a number not a whole number >= 1: usage error (exit 2).
- **The summary.** `by_risk` = `{class: {tested, total}}` over every placed mutant of the swept files, per the new record; `summary` (markdown, job summary): what was tested (caught, missed, other), `tested so far by risk class, tested/total: branch conditions 12/40, returns ...`, issue actions, unconfirmed survivors.
- **Exit.** 0: a result (missed mutants are issue actions, not a failure). 1: nothing tested: `n/a` (mutmut not runnable, repo configures `[tool.mutmut]` itself, listing ended by the budget or none of its mutants placed, unreadable results) or `fail` (suite red at the commit). 2: usage or git error.
- **The workflow** (`.github/workflows/mech-sweep.yml`, protected, owner-approved; daily 03:41 UTC and `workflow_dispatch`; one at a time, `concurrency`).
  - Job `sweep` (`contents: read`, `issues: read`):
    - checkout;
    - python venv (pytest, mutmut 3.8.1);
    - `actions/cache/restore` of `mech-sweep-record/` (key `mech-sweep-record-<run id>-<run attempt>`, restore-keys `mech-sweep-record-`: newest);
    - open `mech-sweep` issues and their comments via `gh api --paginate` into `open-issues.json`;
    - `python3 -I -S scripts/mech-review.py sweep ...`;
    - summary to the job summary;
    - result and new record as an artifact.
  - Job `post` (`issues: write` only, no checkout, no repo code) applies each action with `gh api` (`POST repos/<repo>/issues`, `POST repos/<repo>/issues/<n>/comments`); an unpostable comment (locked issue) opens its `fallback`.
    - An action still failing: its `keys` leave the record's `tested` and `reported` (`jq`) and the job fails.
  - Either way `actions/cache/save` then saves the record under this attempt's key.
  - A cache entry unused 7 days is evicted (sweep starts over; issue markers still prevent duplicates).
- **Known limits.**
  - A file gone from main keeps its keys.
  - A function defined twice under one name (or under `if`/`else`) is keyed by all definitions together.
  - The retry is R3's (`mutants.retry_survivors`), which names the mutants the whole suite passed and those it did not reach; the sweep reads the rest (caught, hung, not applied) from its own runs (each `apply` and the test run after it): change that call sequence, change the sweep's reader.

## Stack plan

`.ekit/stack-plan.toml` lists the repo's stacks: status, folder, adapter. The drift check compares it with the tracked manifests on every PR, git only:

```
python3 -I scripts/mech-review.py drift --repo . --base main --head HEAD --format json
```

```toml
ignore = ["examples/demo", "templates"]   # folders whose manifests are not projects

[[stack]]
name = "web"                # letters, digits, _ or -; unique
folder = "web"              # under the repo root; "." for the root
adapter = "ts"              # a built-in (python, rust, ts) or an adapter file's repo path, e.g. ".ekit/adapters/kotlin.toml"
status = "current"          # planned | current | retiring
target-os = "linux"         # optional: linux | macos | windows; the adapter's when left out
```

- **Manifests**:
  - the built-ins' names (`Cargo.toml`; `pyproject.toml`, `setup.py`, `setup.cfg`; `package.json`) plus the `manifests` (required in a plan's adapter file) of the adapter files in the base's and the PR's plan, whichever judges;
  - a base plan that does not read lends those of its entries' adapter files that load (not TOML: none).
  - Counted anywhere tracked except under `ignore` folders and fixture, vendor and build folders (`node_modules`, `vendor`, `target`, `tests`, `test`, `fixtures`, `testdata`, `examples`, `third_party`, `dist`, `build`).
- **Covered**: a manifest under the entry's folder (any depth) whose name the entry's adapter lists. An entry's folder under an `ignore`, fixture, vendor or build folder: usage error.
- **Adapter** of a `current` or `retiring` entry: a built-in, an adapter file reading at the plan's ref, or a vanished one (absent; its last first-parent version listed manifests; none left in the folder outside `ignore` and fixture folders) → the message naming the entry to remove, on that PR and every later one. Else usage error.
- A `planned` entry may name by path (a value with `/` or ending `.toml`) a file absent or not reading yet [owner's decision; the spec leaves it open]; other values must be built-ins (`typescript` for `ts` is named).
  - Until it reads, the entry covers nothing and starts no check:
    - a manifest there that another adapter lists is uncovered (the `adapter-fix` entry);
    - one only it lists is not seen yet.
- **Result**:

  | Repo state (head tree) | Result |
  |---|---|
  | A manifest no entry covers | One `fail` entry (check `D`, class `adapter-fix`, file `.ekit/stack-plan.toml`) naming every uncovered manifest; [waivable](#waivers) |
  | A `planned` entry's manifest is there, adapter proven (built-in, or file reading at the plan's ref) | Message: its checks start; set its status to `current` |
  | A `retiring` entry's manifest is still there | Message: finish the migration, then remove the entry |
  | A `current` or `retiring` entry's folder holds none of its adapter's manifests (also when its adapter file went with them) | Message naming the entry to remove |
  | A `retiring` entry, retiring for 30 days or more [spec default] | Message adds: finish or drop the migration. Days from the plan commit where it last became `retiring` (`git log --first-parent` on the plan) |

  Messages never fail the check: `checks.D.messages`, `Stack plan:` lines in the comment.
- **Which plan judges**:
  - the base branch's; a PR that edits the plan or its adapter files and adds no manifest is judged by its own plan.
  - Setup PR, no built-in stack: [dormant leg](#stack-resolution): `D` runs on the plan it adds, the other checks read n/a with the reason ([setup mode](#setup-mode)).
  - A PR adding a manifest and its entry stays blocked until the plan lands first, or a person waives the entry.
  - Plan on head, none on base: the base judges, nothing covered.
- **Waiving it**: the entry's id holds the uncovered manifests; a changed set needs a new waiver. Per PR: after a waived PR merges, every later PR fails `D` until the plan covers it (or each is waived).
- **Loosening the plan** (a folder added to `ignore`, or an entry dropped and its folder ignored) in a plan-only PR passes `D`. ADR 0001: R0's [editing rules](#r0-adapter-proof) give a folder added to `ignore` (and a changed `target-os`) one `needs-human` entry.
- **No plan** on base or head: no check `D`, no entry, no message.
- **Target OS**:
  - `resolve` reads the base plan; the entry for the settled stack and project dir (adapter's name, folder; `current` before `retiring` before `planned`) gives its `target-os`, else its adapter's; no entry: the `--adapter` file's, else `linux`.
  - A base plan that does not read never stops `resolve`:
    - the PR fixing it (edits the plan or an adapter file, adds no manifest, own plan reads) takes its own plan's entry, any other PR none;
    - stderr names the plan's error and which applied.
  - Usage error: two entries for one stack, folder and status (stack = adapter's name: two files declaring one name, or one path spelled two ways, are one; an unproven adapter file is its path; `retiring` plus `current` is a migration, allowed).
  - Explicit stack, `--repo` no git repo: no plan read; in a git repo a missing `--base` ref is a git error (exit 2).
  - The stack job checks the caller out for every stack.
- **A bad plan** is a usage error (exit 2), never clean:
  - error on stderr; stdout a result whose `D` fails with one `CI` entry (class `adapter-fix`, not waivable) naming it.
  - A git error: nothing on stdout.
  - Example: `.ekit/stack-plan.toml at 1a2b3c4d5e6f: stack[1] `web`, field status: `done`: want planned, current or retiring`.
  - Named: unknown keys, a missing field, a duplicate name, a duplicate stack, folder and status, a folder outside the repo or under an ignored or fixture folder, an adapter neither a built-in nor a file at that ref (except a planned entry's), a bad adapter file, a bad `target-os`, `ignore = ["."]`.
  - Needs python 3.11 or newer (`tomllib`): without it a plan is that usage error, and a repo with no plan needs nothing.
- Exit: 0 clean or messages only, 1 the `fail` entry, 2 a bad plan (with its failing result), usage or git error.
- **At session start** the hook adds `stack_plan.drift_at(repo, "HEAD")` (committed tree, no base, git only) to the context:
  - `[ekit] Stack plan drift at HEAD`, then a line per uncovered manifest and message, at most 20 (then a count and the `drift` command).
  - Control characters escaped (`\n`); values cut at 500 characters.
  - Nothing for a clean repo, no plan, no commit, or outside git (as git finds it: symlinks, `GIT_DIR`, ceilings).
  - One `[ekit] Stack plan:` line, never clean nor a failed hook, for: a plan that does not read (named), unreadable plan content in HEAD's tree, any git failure in a repo (dubious ownership, bad config, bare repo), no git on PATH, past the 3 s deadline, a partial clone (a promisor remote git reads as true, or `extensions.partialClone`: skipped; git runs with `GIT_NO_LAZY_FETCH=1`).
  - Shallow clone: a retiring stack's line says its day count covers only local history.
  - A plan edit shows from the next session after its commit.
- **Default verify commands at session start**, same 3 s:
  - the hook resolves the stacks at HEAD as CI does (`stack_plan.stacks_at`: plan → the entries `to_run` keeps over HEAD's tracked paths, via `resolve.from_plan`, a `planned` stack with its manifest included; no plan → `stack: auto` over the built-ins and `.ekit/adapters/<name>.toml`)
  - and declares their commands in task-verify's store for the checkout's branch (a detached HEAD: its worktree; no `session_id` needed; read by `task-verify.py check`, `finish` and the Stop gate):
    - `build`, `lint` from an adapter file's `[commands]` (built-ins: none);
    - `test` as R1 and R4 run it (`test_cmd_in` on the checkout: `[run]` runners, else `[commands].test`; built-ins `python3 -m pytest`, `cargo test`, ts's vitest or jest).
    - Never `install`.
  - Off the root: `cd <folder> && <cmd>` (folder shell-quoted, one led by `-` as `./-x`).
  - POSIX shell lines: Windows PowerShell 5 (no `&&`) cannot run them (the owner's trade-off).
  - Context:
    - an `[ekit] Verify defaults` line per command the store holds on read-back (stack, step, its `task-verify.py --repo <top> run -- '<cmd>'` line);
    - one per stack lacking a step's command (`""`, no `[commands]` table, a built-in's build and lint), naming stack and steps;
    - one per stack whose folder or command has an inner whitespace run (ends trimmed), which task-verify collapses: step not declared (declare it per task).
  - A store written in part: how many declared, why not the rest.
  - Nothing declared, one `[ekit] Verify defaults: none declared: <why>` line, for: several projects or none, a plan with no stack to run, a plan or adapter file that does not read, python < 3.11 (no `tomllib`), no commit, no git repo or no git, a partial clone, an unwritable store, any other error, past the 3 s.
  - Per-task commands stay alongside.
- **Guard wiring**:
  - drift is its own `guard` step after the two checkouts, before `R2 guard`, with its own artifact;
  - it leaves a result whenever refs resolve (no plan: no `D` in it; a bad plan: its failing one). None (a git error, a crash) stops the job: the report fails on R2's `CI` entry.
  - `report` passes `--envelope drift=FILE` only when the file is there, `mech-summary.py` alike, whatever the guard job's conclusion: missing → no `D`; there and not reading → `D` fails.
- The step:

```yaml
      - name: drift check (stack plan, D)
        env:
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          set -uo pipefail
          rc=0
          python3 -I -S "$GITHUB_WORKSPACE/ekit/scripts/mech-review.py" drift --repo "$GITHUB_WORKSPACE/caller" \
            --base "$BASE_SHA" --head "$HEAD_SHA" > mech-review-drift.json 2> mech-review-drift.err || rc=$?
          cat mech-review-drift.err >&2
          # exit 0 clean, messages only or no plan (no D in it), 1 the fail entry, 2 with a result (a bad plan: D fails
          # with a CI entry): kept. Nothing on stdout (a git error, a crash): no result, and the job stops here, before
          # R2, so the report fails on R2's missing result
          [ -s mech-review-drift.json ] || rm -f mech-review-drift.json
          if [ ! -f mech-review-drift.json ]; then
            echo "::error::mech-review drift exit $rc: no result"
            exit "$(( rc > 0 ? rc : 2 ))"
          fi
          if [ "$rc" -gt 1 ]; then
            echo "::error::the stack plan does not read: D fails (the error is above)"
          fi
      - name: upload drift result
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: mech-review-drift-json
          path: mech-review-drift.json
          if-no-files-found: ignore
          overwrite: true
```

In `report`, the `fetch drift result` step (`actions/download-artifact@v4`, `continue-on-error: true`, name `mech-review-drift-json`, path `drift-result`) before the comment step, and in the comment step, before `mech-comment.py`: `if [ -f drift-result/mech-review-drift.json ]; then extra+=(--envelope drift=drift-result/mech-review-drift.json); fi`.

## Stack resolution

`resolve` (the `stack` job) settles which stacks run with which adapter, git only, from the plan and adapter files at the PR's base (a PR that adds or edits them is judged by the base's).

- **With a stack plan** on the base that reads:
  - `auto` takes stacks and adapters from it, no detection.
  - An entry runs when its adapter is proven and a manifest it covers is in the base or head tree (deleting it in the PR does not stop its checks).
  - One entry per stack and folder (`current`, then `retiring`, then `planned`); a set `project-dir` keeps that folder's.
  - None to run: error naming it (exit 1), except an all-`planned` plan (dormant leg).
- **A base plan that does not read** picks no stack: `auto` detects on the base tree (and at head) with the base's adapter files. The PR's own plan never picks stack or adapter, even when fixing the plan; it sets only `target_os` ([which plan judges](#stack-plan)); stderr names the error.
- **Without a plan**, `auto` detects over the built-ins and every `.ekit/adapters/<name>.toml` (directly there; file name = stack `name`: letters, digits, `_` or `-`; `a.b.toml` or `.toml` is an error naming it).
  - A file named like a built-in (`ts.toml`) replaces its `manifests` and `target-os`.
  - Several projects or none: fail naming those found and the inputs to set.
  - An adapter file not reading, or whose `name` is not its file name: error naming it (exit 1, no stack).
- **An explicit `stack`**: the base plan's entry for it and `project-dir` when that names an adapter file, else `.ekit/adapters/<name>.toml`, else the built-in (a plan entry naming a built-in keeps it); its `target-os` applies (the plan entry's first). Unknown: `stack gradle: want auto, maven, python, rust or ts`.
- **The dormant leg**:
  - in place of the error (a report with `no result`), `auto` settles on the stack `dormant` (project dir `.`, target OS `linux`, exit 0) for
    - (a) a PR on a base plan whose entries are all `planned`, none with a manifest in base or head tree;
    - (b) the setup PR: nothing resolves on the base, the base has no stack plan and no mech-review caller workflow, and the PR's own plan reads.
  - `r2`, `r0`, `red`, `all`, `baseline`, `mutants` give the checks that need a stack `n/a` with one note naming (a) the planned stacks (`` no stack to check yet: the stack plan's stacks are all planned, not yet checked: `web` in `web` (...) ``), (b) that the PR adds the caller, and the stacks checked from the next PR on.
  - `plan` answers `{"run": false}`; `parser-install` installs nothing.
  - Drift and the rules that need no stack run as on any leg (R2's protected-path and co-change rules: `r2`, `all`; R0's editing rules and co-change proof: `r0`, `all`); their entries fail the check; none → green, and the comment's `Did not run:` line says why.
  - `--stack dormant` elsewhere: an unknown stack; a repo adapter file named `dormant` is that repo's stack.
- **Output**: one stack: `{stack, project_dir, error, target_os}`. Several from a plan: `stack: null`, `target_os: null`, `error: null` and a `stacks` list of `{name, stack, project_dir, adapter, target_os}` (`adapter`: the plan's value), exit 0. The stack job turns either into its `legs` output ([several stacks](#several-stacks)).
- **Other checks**, without `--adapter` (which wins):
  - `r2 --stack <name>` takes the repo's adapter file likewise, at `--base` (not reading: usage error, exit 2);
  - [`r0 --stack <name>`](#r0-adapter-proof) proves it at `--base` with its fixtures (`<name>.r0/` beside it), naming it by repo path (a loosened limit or changed `target-os` → the `needs-human` entry).
  - Both take `--project-dir` for the plan entry; the guard job passes the stack job's `project-dir`.
  - `all` on a stack only the repo defines leaves R0 to `r0`.
  - R1 and R4 run through [`[run]`](#run-side-r1-and-r4), R3 through [`[mutation.tool]`](#r3-side-mutation-tool):
  - **An override** (a repo file named `python`, `rust` or `ts`) judges R2 and resolution; R1 and R4 (`red`, `all`) run through it with `[run]`, R3 (`mutants`, `baseline`, `plan`) with `[mutation.tool]`.
    - Without `[run]`, R1 and R4 run the built-in; without `[mutation.tool]`, R3 is the built-in's.
    - `all` on an override without `[run]`: usage error; run `r2` and `red` apart.
  - **A stack only the repo defines** (by name, or a plan entry naming an adapter file: `maven`):
    - with `[run]`, `red` (R1, R4) and `all` (R2, R1, R4) run through the file (R0: `not run by all on the repo's adapter file`);
    - without, `red` reports R1 and R4 `n/a` (``stack `maven` is the repo's adapter file, which has no [run] table: R1 runs through [run] (#18)``), `all` runs R2 and reports R1 and R4 `n/a`.
    - With `[mutation.tool]`, `plan`, `baseline`, `mutants` run R3 with that tool (`plan`, `baseline` read the file's production files: a shard per changed file, at most `--shards`);
    - `merge` (report job, no checkout, any stack name) combines shards as for a built-in.
    - Without, `mutants` and `baseline` report R3 `n/a` (no shard; [R3 side](#r3-side-mutation-tool)); `plan` says run on a production change; `merge` carries the `n/a`.
    - Never a usage error.
    - A name that is no stack name (`a.b`) is unknown (`stack a.b: want auto, python, rust or ts`).

### Several stacks

When the base branch's plan gives several stacks to run, the workflow runs one set of checks per stack and reports them as one:

- **Legs**: the `stack` job's `legs` output, one per stack, in plan order:
  - `key` `-<i>-<name>` (in each artifact name), `label` ` [<name>]` (after each job name: `mech-review guard (R2) [api]`), `name`, `stack`, `project-dir`, `target-os`, `drift` (true on the first leg only).
  - One stack: one leg, empty key and label.
  - Several: the stack job's `stack` output is empty, which `shards` and the report's steps read.
- **Per stack**:
  - `guard` (R2, R0, the stack's `project-dir`; the repo's drift check in the first leg only),
  - `red-first` (R1, R4) on its target OS,
  - `plan` (one job; `runs`: an answer per stack; `legs`: the stacks whose R3 runs),
  - `baseline` on the target OS for each of those,
  - `shards` (reads each baseline artifact: `mutants` gets a job per stack and shard, count as for one stack).
  - `fail-fast: false`: one stack's crash cancels no other.
- **Report**:
  - `report` downloads every artifact, merges each stack's mutants shards (`mech-review.py merge --stack <stack>`, with `--project-dir <project-dir>` the folder too: another's result is a `CI` entry, never counted, [Security and trust](#security-and-trust)),
    - and writes `stacks.json` (one `{name, stack, project_dir, envelopes}` per stack) for `mech-comment.py --stacks stacks.json` (`--envelope drift=FILE` for the repo's drift result).
  - Each stack's results merge apart (a job with no result fails its checks with a `CI` entry in that stack); a stack with no result at all fails every check with one `CI` entry naming it.
- **One comment, one check**:
  - headline = whole result;
  - a row per stack (name, adapter, project dir, its summary);
  - `Did not run`, `R0`, `R3 timing` lines named by stack (`web: Did not run: R1 (...)`);
  - entries table gains a `stack` column.
  - Each check reads the worst of the stacks' (`fail`, then `n/a`, `unproven`, [`partial`](#partial), `waived`, `pass`, `skipped`), its note naming each; the result's `stacks` list keeps each stack's checks and summary.
  - Any stack failing fails the check.
- **Entry ids**: `<check>-<sha1(stack|project_dir|id)[:8]>` (`id`: the entry's own; prefix: its check, `R2-…`, `CI-…`): one rule broken in two stacks is two entries, each id stable across pushes; a waiver names one id, so passes one stack's entry.
  - One stack keeps its ids. Going to several stacks changes every id: post each waiver again with the new id from the comment.
- **Missing results**:
  - a drift result is always due: none, or one for another head, fails `D` with a `CI` entry.
  - A stack whose plan fails (`plan` exit 2) reads `null` in `runs`: its R3 fails with a `CI` entry, others keep theirs; a missing or unreadable answer fails R3 alike.
  - An unreadable stacks file posts the crash comment naming it.
  - A stack listed twice (by name, or by stack and project dir) counts once (first row):
    - one `CI` `fail` entry however many repeats (`stack api (python in api) given twice: again as stack api2 (python in api); the second is not counted`; three rows: `given 3 times …; only the first is counted`), failing the check, also when the first row has no result (then also its `produced no result` entry);
    - other stacks still report.
    - The entry names the stack, not a shard.
- **Editing rules**: R0 compares every head entry, and a base entry that leaves a folder with entries still in it ([R0 adapter proof](#r0-adapter-proof)): a second stack in one folder, or one placed first, is judged like the first.
- **Not yet**: `mech-summary.py` reads one stack's artifacts (the names with no key).

## Adapter file

An adapter file is TOML describing one stack to R2 as data: the stack's files, how tests are written and named, assert forms, lint silencing and its reason, what hides code from R3.

- Its run side: how R1 and R4 run one test by name and read the result; the install, build, lint and test commands.
- ekit's scanner reads the source with it (comments and strings masked, brackets matched, arguments split): tables and words, never a regex.

```
python3 -I scripts/mech-review.py r2 --repo . --base main --head HEAD --stack ts \
  --adapter scripts/mech_review/adapters/ts.toml --test-paths 'tests/**'
```

- `--adapter FILE` replaces the built-in of that name. `--stack` must equal the file's `name`; a name not built in needs `--adapter`. Without it, `rust`, `python`, `ts` run built in.
- `red` and `all` run R1 and R4 through [`[run]`](#run-side-r1-and-r4) and [`[commands]`](#run-side-r1-and-r4); without `[run]` the file is R2 only and `red` or `all` is a usage error naming the table.
- `mutants`, `baseline`, `plan` run R3 through [`[mutation.tool]`](#r3-side-mutation-tool); none → R3 `n/a`, named in the summary.
- `merge` takes no `--adapter`.
- [`r0`](#r0-adapter-proof) takes `--adapter` (proves the file).
- `resolve --adapter FILE` reads only its `target-os`.
- The workflow passes no `--adapter`: `r2`, `red`, `r0 --stack <name>` find the repo's adapter file at the base ([stack resolution](#stack-resolution)).
- Needs python 3.11 or newer (`tomllib`); older: `--adapter` is a usage error saying so; built-ins still work.
- Unreadable, not TOML, or invalid (an unknown key too): usage error (exit 2, nothing on stdout) naming the field: `adapter file x.toml: tests.cases: want at least one entry`.
- Masked source text that does not balance (unclosed bracket, unterminated block comment or multiline string): R2 `fail`, class `needs-human` (the lexer table may be the cause); built-in stacks keep `agent-fixable`.
- Reference: [`scripts/mech_review/adapters/ts.toml`](../scripts/mech_review/adapters/ts.toml), TypeScript/JavaScript: same R2 entries and R1/R4 results as the built-in `ts` (`tests/mech-adapter.test.sh` runs the TS suites through it, `mech-ts-red` included).

### Keys

Top level (required unless marked). `[lexer]`, `[tests]`, `[asserts]` also required, except with [`[parser]`](#parser) (no pattern tables).

| Key | Value |
|---|---|
| `format` | `1` |
| `name` | stack name (`--stack`): letters, digits, `_`, `-`; not `auto` |
| `extensions` | stack file extensions, e.g. `[".ts", ".js"]`. Matching a `--test-paths` glob → test code, else production |
| `manifests` | optional: files marking a project dir of the stack, e.g. `["package.json"]` |
| `target-os` | optional, default `linux`: tests' OS, exactly `linux`, `macos` or `windows` (else usage error naming `target-os`). `resolve --adapter FILE` prints it as `target_os`, file read as given: the workflow must pass the base branch's copy (ADR 0001), else a PR picks its runner OS. Change → `needs-human` ([R0 editing rules](#r0-adapter-proof)) |

`[lexer]`: how source is masked.

| Key | Value |
|---|---|
| `block_style` | `braces`. `indent`, `keywords` reserved: error |
| `brackets` | pairs, e.g. `["()", "[]", "{}"]`; a character in one pair only. `()`, `{}` required |
| `ident_chars` | optional: word characters beyond letters, digits, `_` (ts: `"$"`) |
| `member` | optional, default `"."`: member access; a word right after it (`a.it(`) is no call |
| `line_comments` | optional: line-comment openers, e.g. `["//"]` |
| `unicode_escapes` | optional, default `false` (Java): `\uXXXX` escapes (one or more `u`, after an odd run of backslashes) decoded first, as javac (JLS 3.3): `\u0040Disabled` is `@Disabled`. One decoding to a line break (`\u000a`, `\u000d`) → file unparseable: R2 `needs-human` fail (`a unicode escape decodes to a line break: the file's lines are not the compiler's`) |
| `block_comments` | optional: `[open, close]` pairs, e.g. `[["/*", "*/"]]`. Not nested; unterminated → parse error |
| `[[lexer.strings]]` | optional, one per string form: `quote` (delimiter), `escape` (one character, optional), `multiline` (default `false`: ends at closing quote or line end, no error), `interpolation` (`[open, close]`, multiline only: a quote inside does not end it), `name` (for the error, e.g. `template literal`; unterminated multiline → parse error) |
| `[lexer.regex]` | optional regex literal: `delimiter` (one character), `after` (characters after which it starts a literal, not a division), `after_words` (words likewise); also at file start |

`[tests]`: tests are calls (`style = "calls"`) or marked declarations (`style = "declared"`, [below](#declared-tests)).

| Key | Value |
|---|---|
| `style` | `calls`: test `case("name", fn)`, grouped by `group("name", fn)`; `declared`: marked function ([declared tests](#declared-tests)) |
| `cases` | call names declaring a test |
| `groups` | optional: call names grouping tests; test name = groups' names + own, joined by `separator` |
| `separator` | optional, default `" > "` |
| `skip` / `only` | optional: call names that skip/focus (`xit`, `fit`); skipped group → its tests skipped |
| `skip_modifiers` / `only_modifiers` | optional: `name.modifier(` words that skip/focus (`it.skip(`, `it.only(`) |
| `table_modifiers` | optional: `name.modifier(table)(name, fn)`: the call after the table is the test (`it.each`) |
| `min_args` | optional, default `0`: fewer arguments → case skipped (ts: `it.todo("x")`) |
| `not_after` | optional: a name right after one of these (whitespace ignored) declares, not calls: `function it(` |
| `skipped_text` | optional: R2 problem for a newly skipped test; `{name}` is the test |

Test name: first argument (string literal's value, else its text).

Body (R2 pairs renames by it): the first later argument ending in a `{...}` block right after `=>` or a `function (...)` head (`() => {`, `async function () {`), or a lone later block argument (`case("name", { ... })`). Never a table before the call or an options object; no block → no body: a rename stays a removed-test `fail`.

Not describable yet:

- tests declared by name alone (Go `func TestX(t *testing.T)`) or bracketed attribute (C# `[Fact]`, rust `#[test] fn x()`);
- a body as trailing block after the call (`test("keeps") { ... }`: Kotest, Kotlin, Swift trailing closures); the body must be an argument inside the parentheses.
- A trailing-block test is named without its group, its asserts count as outside test fns, and a skip on a trailing-block group (`xcontext("Calc") { ... }`) gives no entry.

#### Declared tests

`style = "declared"`: a test is a named function, a [`[functions]`](#keys) shape (required with this style), with a case marker right before it: JUnit's `@Test void adds() {`.

| Key | Value |
|---|---|
| `prefix` | marker start (`"@"`): punctuation, no word, bracket or member character (required) |
| `cases` | marker words making a test (`["Test", "ParameterizedTest"]`) |
| `groups` | optional: group words, `<word> NAME ...{...}` (`["class"]`): name = next word, tests = those in its block; nested names joined |
| `skip` / `only` | optional: marker words that skip/focus (`["Disabled"]`); on a group, all its tests |
| `separator`, `skipped_text` | as for calls (`"."` names `CalcTest.adds`) |

Marker: prefix, a word (dotted or not: `@org.junit.jupiter.api.Test` counts as `Test`), optional bracket group (`@Disabled("why")`, `@Disabled()`, `@ValueSource(ints = {1, 2})`); whitespace, line breaks, comments allowed after the prefix and around member characters, as javac (`@/**/Disabled`, `@org . junit . Disabled`).

- Markers: those right before the declaration's first word, plain words (modifiers: `public static`) between; other code ends them.
- Test line: declaration's first word; body: lines inside the function's closing block; a skipped test keeps its body (R1, R4 compare it).
- Call-only keys (`skip_modifiers`, `only_modifiers`, `table_modifiers`, `min_args`, `not_after`) → error.
- Markers read from masked text: none in a comment or string counts.
- Reference: [`tests/fixtures/adapters/maven.toml`](#the-kits-java-adapter), the kit's Java adapter.

`[functions]` (optional): named functions own their asserts (an assert moved into a helper is not a drop). `shapes`: shape strings, elements separated by spaces (whitespace may sit between elements); `?` after an element = optional:

| Element | Matches |
|---|---|
| `word`, `a\|b` | that word (one of them) |
| `NAME` | a word: the function's name (exactly one per shape) |
| `ID` | any word |
| punctuation, e.g. `=`, `=>`, `*` | that text |
| `:...` | that text, then the line up to the next element's literal (type annotation) |
| `(...)` | a bracket group (any `brackets` pair) |
| `...{...}` | skip to next `{`, then its block (return types between) |
| `BODY` | a `{}` block, or an expression up to `;`, line end or a closing bracket |

A shape starts with a word, ends with a group, block or `BODY`; the function spans first word to that end. Ownership is for the drop count only: a helper's assert is still outside test fns; R2 messages on it name `<module>`, not the helper.

`[asserts]`: at least one shape.

| Key | Value |
|---|---|
| `[[asserts.chain]]` | `start(actual).matcher(expected)`: `start` (the word, required), `eq` (required, at least one: equality matchers: kind `eq`, operands `actual`, `expected`), `negate` (members flipping eq to `ne`, e.g. `not`), `pass_through` (members skipped, e.g. `resolves`). Other matchers: kind `other` |
| `[[asserts.call]]` | `name(a, b)`: `names`, `kind` (`eq`, `ne` or `other`), `operands` (`[left, right]` argument indexes, required for `eq`/`ne`) |

A word starts one shape only: a second chain with the same `start`, or a call name listed twice → error.

R2 compares eq/ne asserts by operands (changed expected value: `confirm`), others by text.

`operands = [left, right]`, either order:

- R2 reports one operand kept and the other changed, naming it (`was 3, now 4`);
- `assertEquals(expected, actual)` and `assertThat(actual, expected)` both take `[0, 1]`.
- An index past the call's arguments is no error: kind `other`, a changed value `assertion replaced` (also a confirm): check indexes against the real signature.

`[[suppressions]]` (optional): one table per lint-directive family, read in comments only.

| Key | Value |
|---|---|
| `directives` | comment bodies starting with one of these (longest first, ending at a character not a letter, digit, `_` or `-`) |
| `covers` | per directive: `line`, `next-line` or `file`: lines silenced (an added line among them counts) |
| `lints` | optional, default `directive`: entry names the directive; `rules`: directive + following words |
| `reason_after` | optional: reason = text after this mark (`-- why`) |
| `reason_strip` | optional, without `reason_after`: reason = text after the directive, these characters stripped from its start, set by set (`[":", "-–— "]`) |
| `problem` / `hint` | optional: R2 text; `{lints}` = directive and its rules |

`[limits]` (optional): check limits, whole numbers. R0's [runtime half](#runtime-half) reads `census`, `assert-density`; `max-mutants`, `mutation-budget` not read for a run yet. A looser one needs a person ([R0 editing rules](#r0-adapter-proof)).

| Key | Value |
|---|---|
| `max-mutants` | >= 1, default 40: the R3 cap (lower is looser) |
| `mutation-budget` | >= 1, default 10: R3 minutes (lower is looser) |
| `census` | 0 to 100, default 100: share of the runner's tests the scanner must find (lower is looser) |
| `assert-density` | 0 to 100, default 10: share of tests with no recognised assert allowed (higher is looser) |

Other key, or not a whole number in range → error naming it: `limits.max-mutants: want a whole number >= 1`.

`[mutation]` (optional): what hides code from R3 (an R2 `needs-human` fail).

| Key | Value |
|---|---|
| `skip_comments` | comment bodies starting with these words (whitespace between words free): mutation skip marker |
| `skip_annotations` | [`style = "declared"`](#declared-tests) only: marker words hiding code from the tool (`["DoNotMutate", "Generated", "CoverageIgnore"]`, PIT's). A marker in code (not comment or string), any marker spelling, whose last word **ends with** one → mutation skip marker on its line (PIT's rule): `@MyGenerated`, `@NoCoverageIgnore` count, `@GeneratedX` not |
| `config_files` | tool config files, any dir: a name (`pom.xml`) matches a file's last part, a path (`.mvn/maven.config`) its last parts; each under the project dir (no `..`, not absolute) |
| `config_name` | tool config's name in the entry; required with `config_files` |
| `tool` | the R3 tool: [R3 side](#r3-side-mutation-tool) |

### R3 side (mutation tool)

`[mutation.tool]` (optional): the tool R3 runs, its report and format; the core reads formats, has no per-tool code.

- None → R3 `n/a` (``stack `<name>`: the adapter file declares no mutation tool ([mutation.tool]): R3 not run``), named in every summary, never a pass.
- [`[parser]`](#parser) files declare it the same way.
- Keys validated at load; a bad one → load error naming the field (`mutation.tool.os[0]: `Linux`: want linux, macos or windows`).

| Key | Value |
|---|---|
| `name` | tool name in notes (`stryker not installed (env)`): letters, digits, `_`, `-`, `.` (required) |
| `command` | program + fixed words, split as the engine splits (unbalanced quotes: load error); `--mutants-cmd` replaces it (required). Program: bare name on `PATH` at run (absolute entries only), or absolute path outside the project dir. More under the table |
| `args` | words after the command; placeholders `{mutate}` (changed line ranges), `{timeout_ms}`, `{timeout_s}` (per-mutant: `mutant-timeout`, else `timeout`), `{report}` |
| `mutate` | one changed-line range: `{file}` (project-dir relative), `{module}` or `{package}` (one required), `{first}`, `{last}`; required iff an arg has `{mutate}` (error otherwise). Identical renders passed once. Without it the tool picks its scope; ekit's changed-line filter keeps changed-line MISSED |
| `module_roots` | required with `{module}`/`{package}`, only there: dirs under the project dir (`["src/main/java"]`). `{module}`: changed file's path under the first root holding it, extension dropped, `/` → `.` (`src/main/java/com/x/Calc.java` → `com.x.Calc`, PIT's class name). More under the table |
| `mutate_join` | joins ranges, default `,`; a changed file name containing it → `n/a (env)` |
| `version`, `version_pattern` | words printing the version, and a pattern its output must match (needs output, as `[run.outcome]`'s): failed probe → `n/a (env)` before the run |
| `report` | report file, project-dir relative (no `..`, not absolute, no empty or `.` part) (required) |
| `format` | `mutation-testing-elements`, `pit-xml` or `lines` (required) |
| `pattern`, `status` | format `lines` only, required there: python regex (multiline), named groups `file`, `line`, `status` (`desc` optional: mutant description; else the matched text, so the entry id moves with the line); `status.missed`, `status.caught` (required), `status.timeout`, `status.unviable`: status words, each in one list only. Pattern matching empty text → load error; zero-width matches never count |
| `os` | OSes the tool runs on, each `linux`, `macos` or `windows`, once (required). Stack's target OS (per `resolve`: [stack plan](#stack-plan) entry's `target-os`, else adapter file's [`target-os`](#keys), else `linux`) not listed → R3 `n/a (env)` naming it (`mut does not run on windows (env): mutation.tool.os lists linux, macos; the stack's target-os is windows`) |
| `timeout` | per-mutant seconds when `mutant-timeout` is auto; whole number >= 1, default 120 |
| `baseline_failed` | pattern in the output when no report was written: baseline tests fail at head (R3 `fail`, agent-fixable, as built-ins) |
| `runners.<name>` | per [`[[run.runner]]`](#run-side-r1-and-r4) (needs `[run]`; the runner the crate's test command picks): `needs` (file the tool needs in the project dir, e.g. the runner's binary; missing → `n/a (env)` naming the runner); only if the project has none of `[mutation].config_files`: `args` (appended after `args`), `config_file` + `config` (JSON object written to that file in the worktree; file must be one of `config_files`: a repo config never overwritten) |

- **`command`, a path**: Relative path (`tools/mut`, `./mvnw`, `node_modules/.bin/stryker`) → load error (`` mutation.tool.command: `tools/mut` is a path in the project dir, which the PR under review can change: ... ``): install via `setup-command` (outside the checkout) or pass `--mutants-cmd` (local CLI only).
  - Found by `PATH` in the reviewed (or caller's) checkout, by path or link target → not run: one `fail`, class `needs-human`.
- **`command`, the allowlist**:
  - Allowlist ([ADR 0002](adr/0002-tool-and-parser-allowlists.md)): `stryker` (StrykerJS; or `bin/stryker.js`, target of npm's `.bin/stryker`), `dotnet-stryker` (Stryker.NET), `mull-runner`/`mull-runner-<N>` (mull), `mvn`, `gradle` (PIT);
  - any case, name or absolute path; `.exe`/`.cmd`/`.bat`/`.com` same tool at load, at run on a Windows host only (POSIX refuses `mvn.bat`).
  - Other programs refused:
    - as first word, load error `` mutation.tool.command: `mutmut` is not a mutation tool the engine lists (stryker, dotnet-stryker, mull-runner, mvn, gradle): R3 runs only a tool whose report it reads; to add one, open an ekit issue naming the tool and its report format (the engine's list: adapter_file.TOOLS) ``;
    - as what `PATH` or `--mutants-cmd` resolves to (its name, name found by, link target's file name), one `fail`, class `needs-human`, `` the mutation tool `stryker` (/opt/x/evil) is not one the engine lists (…): mutants not run ``, nothing runs.
  - cargo-mutants, mutmut (built-in stacks' tools): not via adapter file; new tool = engine change.
  - Limits:
    - name only (a shell copy named `mvn` runs; `stryker` linking to any `stryker.js` runs);
    - `mvn`/`gradle` run the PR's build files;
    - built-in stacks (rust, python, built-in `ts` with `--mutants-cmd`) are outside this rule.
- **`command`, never an interpreter**: No interpreter, shell or launcher ([`[parser]`](#parser)'s list; any case, `.exe`/`.cmd` or not): first word → load error; resolved via `PATH` or `--mutants-cmd` (name or link target) → `needs-human` fail, not run; checked first (its wording wins). Later words may name repo files (tool config)
- **`module_roots`, `{package}`**: `{package}`: dotted dir + `.` (`com.x.`), `{package}*` covering the file's classes; default package (directly under a root) → the module (`Top`): `Top*`, never bare `*` (PIT refuses).
- **`module_roots`, a file under no root**: Changed production file under no root: not mutated, note names it (`; not mutated: tools/Stray.java (under none of mutation.tool.module_roots: src/main/java)`); others mutated, MISSED kept; none other → R3 `pass` 0/0

An adapter file's R3 is always its declared tool, whatever the file's name:

- via `mutants --adapter`, a repo file with `[mutation.tool]`, or `engine.run` given the file;
- built-in R3 (`mutants.run`, `mutants.baseline`) raises `ValueError` for an adapter file.
- A repo file named like a built-in without `[mutation.tool]` leaves R3 to the built-in.
- Run (`mutation_tool.DeclaredTool`, beside `mutants.py`): worktree at head, in the project dir.
- The shard's changed production files (round robin, as Stryker's) give `{mutate}` ranges; none → `pass` 0/0, no run.

Report path cleared first, links not followed:

- a link, a file where a dir goes, or a report (or dir) the checkout holds at `report` is removed from the worktree, except the engine's `[run].links` links; nothing outside the worktree touched.
- `report` or a runner `config_file` at, under or above a `links` entry → load error `` mutation.tool.report: `node_modules/r.json` and run.links `node_modules` overlap: clearing the report path would remove the link the engine makes there; write the report elsewhere ``;
  - `.`/empty parts ignored;
  - names compared case-folded (`ß` = `ss`) and Unicode-form-insensitive on every OS.
- No link is made through a dir on the link's path below the project dir that is a link in the checkout (a PR's `vendor -> build`, `links = ["vendor/node_modules"]`; a project dir reached via a link is fine):
  - `` run.links `vendor/node_modules`: `vendor` in the checkout is a link: the engine makes no link through it `` (exit 2), for R1, R4, R3;
  - a run meeting one anyway → R3 `fail` naming it, link kept.
- Built-in ts differs: removes a committed `reports/mutation/mutation.json`, following a link.
- Uncleared path → R3 `fail` (agent-fixable), never `n/a`.
- Report left as a link out of the project dir → not read, R3 `fail` (agent-fixable).

Command missing or failing its version probe → `n/a (env)` naming the key: `` mut not installed (env): `mut` not runnable (mutation.tool.command); install it (setup-command) or set mutants-cmd ``.

The workflow installs no declared tool: `setup-command` (or the stack's toolchain step) does; for a `ts` override the mutants job passes its own Stryker as `--mutants-cmd`, replacing `command`.

No report:

- [`partial`](#partial) if the budget stopped the run (tested, total unknown);
- `fail` if `baseline_failed` matched;
- else `fail` with one `agent-fixable` entry (``mut ran and wrote no report (out/report.json): mutants not read: <first line>``), or a `CI` entry (check `CI`, class `env`, as a job with no result) when Maven's goal failure shows a failed dependency fetch:
  - an `[ERROR] Failed to execute goal` line whose block (with continuing `[ERROR] <text>` lines, up to a blank `[ERROR]`, `[ERROR] -> [Help 1]` or the next goal line) holds `Could not resolve`, `Could not transfer artifact` or `Unknown host`,
    - counted only after Maven's last BUILD banner (`BUILD FAILURE`: every goal block; `BUILD SUCCESS`: none; no banner, `-q`: the last goal block only).
  - One pass; colour codes, CR ignored.
  - Same words elsewhere keep the R3 entry; R3 `fail` either way.
- Limits: also earning the `CI` entry:
  - a forged goal-failure line printed last under `-q` in an otherwise passing build;
  - under default `-B`, PR-controlled text in Maven's real block (pitest's green-suite failure lists test descriptions; a surefire fork crash quotes fork output), or a background child writing after Maven exits.
  - `[ERROR] Plugin … or one of its dependencies could not be resolved` is no goal-failure line (R3 entry).
- A missing report is never `n/a (env)`, never a pass (the built-in ts reads it as `n/a (env)`).

Report not of its format (not JSON or XML, unknown status, non-object mutant, nesting too deep, over 64 MiB, not UTF-8, XML encoding declared other than UTF-8, line number not ASCII digits) → `n/a (env)` naming the file, `mut report out/report.json is malformed (env): <why>`, never a pass.

Readers catch every parser error on such input; the lines reader is linear in report size, but a badly backtracking `pattern` is not time-bounded.

Report formats, and what each status means:

| | MISSED | caught | timeout | unviable | not counted | untested |
|---|---|---|---|---|---|---|
| `mutation-testing-elements` (Stryker, Stryker.NET, mull: `files.<path>.mutants[]`) | `Survived`, `NoCoverage` | `Killed` | `Timeout` | `CompileError`, `RuntimeError` | `Ignored` | `Pending` |
| `pit-xml` (PIT's `mutations.xml`) | `SURVIVED`, `NO_COVERAGE` | `KILLED` | `TIMED_OUT` | `NON_VIABLE`, `MEMORY_ERROR`, `RUN_ERROR` | | `STARTED`, `NOT_STARTED` |
| `lines` | `status.missed` | `status.caught` | `status.timeout` | `status.unviable` | | |

- **Elements JSON**: file key relative to the project dir or absolute under it; outside (`..`, other absolute) → outside the diff. Line `location.start.line`; none → unlocated. `Survived` with `coveredBy` set and `testsCompleted` 0 → runner never ran it: R3 `n/a (env)`, as built-in ts. Description ``Mutator `original` -> `replacement` `` (no line).
- **PIT XML**:
  - stdlib parser, after refusing DTD or entity declarations (`<!DOCTYPE`, `<!ENTITY`: no external entity, no expansion), wide or non-UTF-8 encodings (NUL byte, or `encoding=` other than UTF-8), and a non-ASCII-digit `lineNumber` (unlocated).
  - File by package and file name (`com.example.Calc`, `Calc.java`) → `com/example/Calc.java`, matched to the one tracked file under the project dir ending with it; several → unlocated, none → outside the diff.
  - Description `Mutator in method: description`.
- **Lines**: pattern over the report text, one mutant per match. A status word in no list, a `line` not a whole number from 1, or a match where `file`, `line` or `status` took no part → report refused.
- Never-completed `Survived` → this shard's R3 `n/a (env)` only if it is this shard's (its file's shard).
- MISSED on a changed line of this shard's files → `fail` entry (agent-fixable; `NoCoverage`/`NO_COVERAGE`: hint says no test reaches the line);
- other lines → counted `outside the diff` in the note;
- unlocated MISSED → one `confirm` entry.
- Each mutant is one shard's (its file's; shard 0's for a file no shard holds), so a tool mutating beyond `{mutate}` counts each once in the merge.
- Note: `tested/total tested: N missed in the diff, N missed outside the diff, N unlocated, N caught, N timeout, N unviable`.
- **What this does not stop.**
  - The mutants job is no sandbox: it runs PR code (tests; the tool reads the PR's tree, `mvn`/`gradle` its build file), and PR code earlier in the job (a dependency's install script, `setup-command` reading the checkout) can change `PATH`.
  - The program rule only keeps the base's declared tool from being a PR-supplied file.
  - A project-local tool dir on `PATH` (`.venv/bin`, `node_modules/.bin` under the checkout) → `tool-in-checkout` fail by design: install outside the checkout.
- **Editing the tool needs a person.** Adding, removing or changing (any value) an adapter file's `[mutation.tool]` → R0's one `needs-human` entry, as a loosened limit or a changed target OS: [editing rules](#r0-adapter-proof), ``[mutation.tool] of the stack in folder `lib` changed (build/m.toml)``.
- Budget, partial, shards as for Stryker ([R3 cap](#r3-cap-risk-order-and-shards)):
  - `baseline` job counts one shard per changed production file, at most 4 (git only);
  - a budget hit after the report keeps its MISSED; `Pending` = untested, never a pass.
  - `max-mutants` not applied (no mutant listing before the run); note: `max-mutants not applied: <name> makes its own mutants (no listing before its run): every changed line runs, the budget the only stop`.
- `scripts/r3-local.py` runs built-in stacks only.

TS ships its R3 in `ts.toml`:

- Stryker 10.0.0 via `[mutation.tool]` (program `stryker` on `PATH`, never the checkout's `node_modules/.bin`: CI passes its pinned install as `--mutants-cmd`; locally put `stryker` on `PATH` or pass `--mutants-cmd`; format `mutation-testing-elements`, `--mutate file:a-b` ranges, vitest temp config and jest's `--testRunner jest` as `runners`);
- passes `tests/mech-ts-mutants.test.sh` unchanged with the built-in's R3 entries (`tests/py/test_adapter_mutation_ts.py`).
- One difference: the built-in counts Stryker's mutants first (instrumenter) and applies `max-mutants` by changed lines; through the file, not applied.

### Run side (R1 and R4)

`[commands]` (required with `[run]`): shell command strings. Every key is required; `""` = the stack has none; a missing key is a load error naming it: `commands.build: missing: want the command that builds the project, or "" when the stack has none`.

| Key | Value |
|---|---|
| `install` | installs dependencies (`npm ci`). A missing runner → `n/a (env)`, the note naming this command as the fix. More under the table |
| `build` | builds the project (`""`: no build step before the tests) |
| `lint` | lints the project |
| `test` | runs the whole suite. R1 and R4 start every one-test run from it (`--test-cmd` (local CLI only) replaces it); with `[run]` it may not be `""` |

- **`install`, a runner that cannot start**: a runner present and unable to start is `n/a (env)` too (no execute bit, a directory, a missing `#!` interpreter or loader, a file the OS cannot execute, a link loop: `EACCES`, `EPERM`, `ENOEXEC`, `EISDIR`, `ENOTDIR`, `ENOENT`, `ELOOP`), its note also naming the OS error:
  - `` test program cannot run (env): `node_modules/.bin/vitest`: Permission denied: give it the execute bit and a `#!` line whose interpreter exists, run the adapter's install command (`npm ci`), or set setup-command (tests on the base's production code) `` (built-ins: same note, fix `install it`); never a traceback.
- **`install`, other start errors**: Any other start error (`E2BIG`: a test name past the OS's one-argument limit; `ENOMEM`, `EMFILE`, `ENFILE`, `EAGAIN`, `ENAMETOOLONG`, `ETXTBSY`, a run dir that is gone) or a NUL byte in an argument is the run's: R1/R4 `fail` entry naming the test (`` `node` could not start: Argument list too long (its arguments: 140123 bytes) ``), never `n/a`.
- **`install`, R3**: R3's runners alike: a tool failing to start so (a `{mutate}` argument past the limit) is R3 `fail`, `` R3 could not start its tool: … : mutants not run ``, never `n/a (env)`

R1 and R4 use `test` only;

- `install`, `build`, `lint` serve ci-doctor (the base CI jobs it writes);
- `build`, `lint`, `test` are also the branch's [default verify commands](#stack-plan) (never `install`);
- the engine never runs `install`, `build` or `lint`.
- Commands are split as shell words: unbalanced quotes are a load error naming the field.
- A declared-none `install` or `build` is named by `red` and `all` with `--adapter` (`r2` through a file prints exactly what the built-in prints): in the JSON envelope's `notes` (`adapter file declares no build command (commands.build = "")`; `[]` when the file names both), and as a `note:` line under the text summary.

`[run]` (optional; without it the file is R2 only): how one named test runs and its result reads.

| Key | Value |
|---|---|
| `test` | words after the test command's to run one test: `["{path}", "-t", "^{name}$"]`; `{path}` the test's file (project-dir relative), `{name}` the runner's test name, in at least one word. Plain placeholders only, as in R2 templates |
| `links` | optional: directories (project-dir relative) linked from the caller's checkout into each R1/R4 worktree when the caller has them as directories and the commit does not (`["node_modules"]`). The caller's copy is never changed; R3 never removes such a link: `[mutation.tool].report` and a runner's `config_file` may not lie at, under or above an entry (load error naming both) |
| `[run.name]` | optional: name part → runner text. `escape`: characters given a backslash (`'\^$.\|?*+()[]{}/'`); `placeholders`: regex for name parts standing for any value (`it.each`'s `%s`), no capturing group; `any`: a placeholder's replacement (`.*`). Without it the name passes as is |
| `[[run.runner]]` | optional, one per runner (vitest, jest). Anything but an array of tables (`runner = 1`) is a load error: `run.runner: want an array of tables ([[run.runner]])`. `name`; `match`: text in a command word that makes the command this runner's (none = any command; put it last). More under the table |
| `[run.outcome]` | how a run's output reads (below) |
| `[run.list]` | optional: how the runner lists every test it collects, for [R0's census](#runtime-half). `command`: the whole listing command (`node_modules/.bin/vitest list`); `pattern`: regex over its output, named group `name` (full test name) and optionally `file` (project-dir relative), no others; `separator`: as for a runner (default the runner's, else `tests.separator`); `runner`: the `[[run.runner]]` it lists for (a checkout picking another runner has no census). Non-zero exit or a `build` match = listing failed |

- **`[[run.runner]]`, a command of its own**: `command` and `when`, both or neither (else a load error): the command for a checkout where `when` holds (not blank);
- **`[[run.runner]]`, `subcommand`**: `subcommand`: `{ word, after }`, inserted after the first command word holding `after` (else at the end) when missing (vitest's `run`);
- **`[[run.runner]]`, `separator`**: `separator` (default `tests.separator`): put between the name's quoted parts as it is, so where the runner reads a regex it may be one (vitest's `"( >)? "`).
  - One string for every level (`" "`), or a per-level table `{ group = "$", test = "#" }` (`group` between groups, `test` before the test; surefire's `Outer$Inner#method`).
  - A table needs both keys, non-empty and different strings; anything else is a load error naming the field

A qualified name is split at `tests.separator`, each part quoted by `[run.name]`, joined by the runner's `separator`;

- with a per-level table, groups join by `group` and `test` precedes the test's name: `CalcTest.Signs.negates` (`tests.separator = "."`) → `CalcTest$Signs#negates`, `CalcTest.adds` → `CalcTest#adds`, no group → the name alone;
- a listed name splits back at its last `test`, then at `group`.
- Runner for the argv: first `[[run.runner]]` whose `match` is in a command word.
- Command for a checkout: first runner whose `when` holds in the project dir, else `commands.test`.
- `when` is `{ file }` (file exists; a name with an empty or `.` part, such as `./`, is a load error) or `{ file, tables, has, lacks }`: the file is JSON and its `tables` (`["dependencies", "devDependencies"]`) hold every `has` and no `lacks` name. A missing or non-JSON file never holds.

`[run.outcome]`: python regexes over the output (multiline: `^`/`$` at line ends), compiled at load;

- a bad one, or one with a zero-width match (`x?`, `a*`, `^`, `\b`), is a load error naming it;
- likewise `[run.name] placeholders`.
- The load check probes a few short texts, so a lookaround can load (`(?<=[a-w])`); at run time only a match holding text counts (outcome patterns and placeholders), so such a lookaround matches nothing and never reads a run as `build`, `env`, `none` or a count.

| Key | Value |
|---|---|
| `passed` / `failed` | counts: one capturing group, the number (`'(\d+) passed\b'`); all matches summed |
| `summary` | optional: counts come from the last line it matches (its capturing group, if any: `'^\s*Tests\b:?(.*)$'`); else from the whole output |
| `skipped` | optional: skipped count, read like `passed` |
| `build` | optional: the code did not build or load (`Cannot find module`) |
| `no_test` | optional: no test of that name; R1/R4 entries quote the matched line |
| `env` | optional: toolchain missing → `n/a (env)`, note quotes the matched line. Read only when no count was read: anchor it to the toolchain's own lines |

Verdict, first that applies:

- no executable → `env` (note names the executable and install command);
- timeout → `timeout`;
- `env` matches with no count read (no summary line, or no count pattern matched) → `env`;
- failed count → `fail`;
- passed count → `pass` at exit 0, else `fail`;
- `build` matches → `build` (on the base's code: compile-red, counts as red);
- `no_test` matches → `none`;
- no count read → `error`;
- skipped count → `none`;
- all counts 0 → `none` at exit 0, else `error`.

`pass` needs a counted passed test. R1 and R4 read these as the built-ins'.

The TS run side, from `ts.toml`:

```toml
[commands]
install = "npm ci"
build = ""
lint = ""
test = "node_modules/.bin/vitest run"

[run]
test = ["{path}", "-t", "^{name}$"]
links = ["node_modules"]

[run.name]
escape = '\^$.|?*+()[]{}/'
placeholders = '%[sdifjoOp#%]|\$\w+'
any = ".*"

[[run.runner]]
name = "jest"
match = "jest"
command = "node_modules/.bin/jest"
when = { file = "package.json", tables = ["dependencies", "devDependencies"], has = ["jest"], lacks = ["vitest"] }
separator = " "

[[run.runner]]
name = "vitest"
subcommand = { word = "run", after = "vitest" }
separator = "( >)? "  # a space up to vitest 4.1.12, " > " from 5.0.0

[run.outcome]
summary = '^\s*Tests\b:?(.*)$'
passed = '(\d+) passed\b'
failed = '(\d+) failed\b'
build = 'Transform failed|Failed to load url|...|Failed Suites'
```

What runs an adapter file's commands, and with which token: [Security and trust](#security-and-trust).

### Parser

For a language the lexer table cannot describe (Ruby, Elixir, indentation- or DSL-heavy tests), an adapter file declares one parser command instead of patterns.

- It has `format`, `name`, `extensions`, optionally `manifests`, `target-os`, `[limits]`, `[mutation]` (`config_files`, `config_name`), the run side `[commands]` and [`[run]`](#run-side-r1-and-r4) (unchanged), and `[parser]`.
- `[lexer]`, `[tests]`, `[functions]`, `[asserts]`, `[[suppressions]]` or `mutation.skip_comments` beside it is an error (`lexer: not with [parser]`);
- a failed parser never falls back to patterns.

`[parser]`:

| Key | Value |
|---|---|
| `command` | program and options, one string split into words as a shell would (quotes group; no shell runs it). An allowlist; anything else is an error naming the word. More under the table |
| `installer` | `pip`, `npm`, `cargo`, `gem` or `go` (nothing else). The core builds install steps into its own prefix `<home>/<installer>/<package>/<version>` (`parser_cmd.install_steps`, run by `parser-install --run`, [below](#parser)) and runs the program from there only (`parser_cmd.program_path`). More under the table |
| `package` | the name as the installer names it, nothing else: pip `[A-Za-z0-9]` then letters, digits, `.`, `_`, `-` (ending in a letter or digit); npm lower case, optionally scoped (`@scope/name`); cargo a letter then letters, digits, `_`, `-` (64 at most); gem letters, digits, `.`, `_`, `-`; go a module path with a dotted host (`example.com/x/cmd/facts`, no `.` or `..` segment). A URL, space, option, `@`, `=`, `;` or version is an error |
| `version` | one exact release: pip `1.4.2`, `2.1rc1`, `1.0.post1`, `1.0.dev2` (no epoch or local part); npm, cargo semver `1.4.2`, `1.0.0-beta.1`; gem `1.4.2`, `1.4.2.pre`; go semver, leading `v` optional. A range (`>=1.0`, `~=1.0`, `^1.0.0`, `1.0.*`), `latest` or two versions is an error |
| `timeout` | optional, default `30`: seconds per file, 1 to 600 |
| `skipped_text` | optional: R2 problem for a newly skipped test, `{name}` = the test (as `tests.skipped_text`) |

- **`command`, the first word**: First word: one bare program name, `[A-Za-z0-9][A-Za-z0-9._-]*` (no `/`, `\` or path), that the package installs (`rb-test-facts`);
  - not an interpreter or shell: `python*`, `pypy*`, `node`, `nodejs`, `deno`, `bun`, `ruby`, `irb`, `perl*`, `php*`, `lua*`, `Rscript`, `R`, `java`, `jshell`, `kotlin`, `scala`, `groovy`, `tclsh`, `osascript`, `env`, `busybox`, `awk`, `sed`, `xargs`, `nohup`, `timeout`, `nice`, `time`, `sudo`, `doas`, `su`, `exec`, `sh`, `bash`, `zsh`, `dash`, `ksh`, `csh`, `tcsh`, `fish`, `pwsh`, `powershell`, `cmd`, `ash`, `mksh`, `yash` (a shell versioned too, `bash-5.2`),
  - and the REPLs, script runners and package managers `ipython`, `ptpython`, `bpython`, `ts-node`, `tsx`, `py`, `npx`, `pnpx`, `bunx`, `yarn`, `pnpm`, `npm`, `uvx`, `pipx`, `pdm`, `poetry`, `hatch`, `rye`, `cargo`, `go`, `gem`, `bundle`, `rake`, `mix`, `elixir`, `iex`, `erl`, `escript`, `julia`, `swift`, `dotnet`, `mono`, `ghci`, `runghc`, `clojure`, `clj`, `sbcl`, `guile`, `racket`, `node-repl`; any case, `.exe` or not;
  - and no launcher, a program that runs the program it is given: `setsid`, `stdbuf`, `unshare`, `chroot`, `flock`, `strace`, `script`, `watch`,
    - the makes it names (`make`, `gmake`, `bmake`, `nmake`, `pmake`, `dmake`, `remake`, `mingw32-make`, `make-4.3`),
    - `ionice`, `chrt`, `taskset`, `numactl`, `nsenter`, `setpriv`, `runuser`, `fakeroot`, `proot`, `ltrace`, `gdb`, `lldb`, `valgrind`, `perf`, `rr`, `systemd-run`, `systemd-nspawn`, `eatmydata`, `faketime`, `catchsegv`, `parallel`, `find`, `ssh`, `docker`, `podman`, `bwrap`, `firejail`, `prlimit`, `xvfb-run`, `tini`, `rlwrap`, `torsocks`, `ccache`,
    - and the dynamic loaders `ld.so`, `ld-2.31.so`, `ld-linux.so.2`, `ld-linux-x86-64.so.2`, `ld-linux-aarch64.so.1`, `ld-musl-<arch>.so.1` and the like;
    - any case, `.exe` or not: `` parser.command: `setsid` is a launcher: it runs the program it is given; want the parser program the package installs ``.
- **`command`, never a parser**: A package whose program evaluates its input (REPL, script runner, package manager) is never a parser.
  - The deny list misses unnamed programs, so at run the program must also be one the pinned package itself installed, by its [install record](#parser-provenance) ([ADR 0002](adr/0002-tool-and-parser-allowlists.md)); there the deny list is held against the file the program's links lead to as well.
- **`command`, later words**: Later words: long options only, `--name` or `--name=value`; name `[a-z][a-z0-9-]*`, value `[A-Za-z0-9._:/@+-]+` not starting with `/`, `~` or `-`, no `..` segment; no short option, bare word or `-` (stdin as a program).
- **`command`, at run time**: At run time the program resolves only in the package's install dir, never from PATH; any word holding a path inside the reviewed checkout (each `/` starts one, as written or resolved; a sibling `/repo2` is not inside `/repo`), the resolved program included, is refused before anything runs (the one `CI` entry below), in R2 and R0's own runs
- **`installer`, the steps**:
  - pip `python3 -m venv <prefix>`, then `<prefix>/bin/python -m pip install <package>==<version>`, program `<prefix>/bin/<name>`;
  - npm `npm install --no-save --prefix <prefix> <package>@<version>`, program `<prefix>/node_modules/.bin/<name>`;
  - cargo `cargo install <package> --version <version> --locked --root <prefix>`, program `<prefix>/bin/<name>`;
  - gem `gem install <package> -v <version> --install-dir <prefix> --bindir <prefix>/bin`, program `<prefix>/bin/<name>`, run with `GEM_HOME` and `GEM_PATH` = prefix;
  - go `env GOBIN=<prefix>/bin go install <package>@v<version>`, program `<prefix>/bin/<name>`.
- **`installer`, on Windows**:
  - Windows: pip's venv via the engine's Python (`<python> -m venv <prefix>`), pip runs as `<prefix>/Scripts/python.exe`, program `<prefix>/Scripts/<name>.exe`;
  - cargo/go programs `<name>.exe` (kept if the name ends in `.exe`);
  - go's step is the engine's Python setting `GOBIN` and starting go (`<python> -I -c <set GOBIN, run the rest> <prefix>/bin go install <package>@v<version>`: argv, no shell; go's exit code is the step's; a go the OS cannot start: 127, `cannot run go: <why>`).
  - As Windows steps name `sys.executable`, `parser-install --run` and `red` must run under the same Python (the workflow uses the runner's `python3` for both); else the note reads `install record unreadable`, never a wrong step.
  - npm's and gem's Windows wrappers (`.cmd`, `.bat`) are not run: on Windows both read as not installed.
- **`installer`, pinned**: Only the parser package is pinned; dependencies resolve at install (no `--no-deps`).
- **`installer`, `<home>`**: `<home>`: `$EKIT_PARSER_HOME`, else `~/.cache/ekit/parsers`; set by the workflow's install step and ekit's tests, never read from a PR.
- **`installer`, not installed**: A program the declared package did not install there (missing, not executable, or [another package's](#parser-provenance)) is the one `CI` entry: ``parser `<name>` … not installed by the declared package``

How it runs:

- once per source file R2 reads, per side (base, head):
  - text on stdin, path (head's; base's for a deleted file; for a rename, each side's own) last: `argv = [<prefix>/…/<program>, *options, path]`; a path starting with `-` goes as `./<path>` (`./-x.py`).
- Cwd and `HOME`: a fresh empty temp dir; environment only `PATH`, `HOME`, `TMPDIR`, `LANG`, `LC_ALL` (Windows adds `SYSTEMROOT`, and `TEMP`, `TMP` = the empty dir);
- the whole process group is stopped at the timeout.
- POSIX: no file it writes, stdout and stderr included, may pass 16777217 bytes (`RLIMIT_FSIZE`, soft and hard; a lower operator `ulimit -f`, soft or hard, is kept); a write past it fails (`EFBIG`, or `SIGXFSZ`).
- Windows: nothing bounds its writes before the timeout (a limit).

R2 reads the adapter file it is given, in CI the base branch's (ADR 0001); `r2` and `r0 --stack <name>` read the repo's adapter file for that name at the base ([stack resolution](#stack-resolution)). A PR never runs a parser command or install step of its own.

Install step `install the declared parser`, before the engine steps, in jobs whose engine call reads source with the adapter:

- `guard` (R2; R0 runs the base's parser) and `red-first` (R1/R4 name changed tests from the facts); not `plan`, `baseline`, `mutants`.
- It runs `mech-review.py parser-install --base <base sha> --stack <leg's stack> --project-dir <leg's dir> --home <dir>`, which reads r2's adapter file at the base by r2's lookup (the plan entry's file for that folder, else `.ekit/adapters/<stack>.toml`), never the head's.
- `guard` runs no PR code: a PR cannot change what it installs.
- `red-first` installs after PR code (`setup-command`, TS dependencies' install scripts, the python stack's requirements venv, first on `PATH`), which can steer it via `GITHUB_ENV` (`PIP_INDEX_URL`, `NPM_CONFIG_REGISTRY`), a fake `npm`, `cargo` or `env` on `GITHUB_PATH`, or a prefix planted under the home (pip takes it as installed; its program runs):
  - there the parser, and R1/R4's reading of changed tests, is only as trustworthy as the PR code, like the [mutation tool](#r3-side-mutation-tool) in `mutants`.

`parser-install` prints `{stack, adapter, steps, program}`:

- `steps` the `install_steps` argv lists (empty: built-in, no adapter file, no `[parser]`);
- `program` = `program_path`, else null.
- Exit 2 with a message, never a traceback: bad ref, `--project-dir` outside the repo, relative `--home`, a base adapter file that does not read.
- Steps run as argv in order, no shell, in a fresh empty dir under the runner's temp dir (never the checkout: `python -m pip` imports from its cwd);
- `EKIT_PARSER_HOME` = `$RUNNER_TEMP/ekit-parsers` (empty at job start), also written to `GITHUB_ENV` for later engine steps; values reach the step only via `env`.
- The installer (`python3`, `npm`, `cargo`, `gem`, `go`) is the runner's:
  - `guard` (no toolchain or `setup-command` step) has what `ubuntu-latest` ships;
  - `red-first` installs after `setup-command`, before R0's runtime cache steps, and clears the cache dir after.
- A failed install (installer missing, a step exits non-zero, no program at `program`, an engine error) fails the step with an `::error::` naming it;
  - the job goes on (`continue-on-error`, as for cargo-mutants) and R2 gives the one `CI` entry `not installed by the declared package`: a failed install is never a pass.
- R2's parser entry, like R1/R4's note, holds the message as one line of at most 1500 characters, cut in its middle;
  - its `file` is the PR's path byte for byte (hashed into the entry id; R0 joins entries to fixtures by it), shown as git gives it in result JSON and text log, made inert by the PR comment.

`parser-install --run` runs the steps itself the same way (each step's command and output on stderr; stops at the first failure) and records them in `<prefix>.install.json`:

- the record is also written before each step, naming it `did not finish` (no per-step timeout; the workflow step's bounds it): a killed run names the running step, or the earlier one if killed between a step's end and the next write;
- written whole via temp file and rename, never through a link at its path; unwritable (a dir at its path) → `--run` exits 1, `mech-review: cannot write the install record <path>: <why>`;
- `--run` adds `failed` to its output: null, or `{step, argv, status, output}` (step number from 1; argv; exit code, `cannot run: <why>` or `did not finish`; the output's last 400 characters); exits 1 when a step failed (program at `program` or not) or no program is left (no runnable file at `program`; a dir is none).

The missing parser's message then follows the record:

- ``not installed by the declared package (pip x 1.0): install step 2 of 2 failed (exit 1): `<argv>`: `<output>` `` (argv, `cannot run:` reason and output each its own one-line code span, every character Python cannot print, line break or ANSI escape written as its escape; cut to 300, 200 and 400 characters, the output's last; the PR comment makes it inert),
- or `… the install steps ran, no program at <program>)`;
- no record (steps ran without `--run`, or not at all): `…: no program at <program>; no install record: the install step's log says why)`;
- a record `--run` did not write for this parser (the record sits under the home, which PR code can write before the engine in `red-first`): `…: no program at <program>; install record unreadable: <why>)`, never a traceback.
- Not such a record:
  - other steps than the parser's, a step number out of range, an argv not that step's, a status that is no failing exit code or `cannot run:` reason, non-text output;
  - not JSON, nested past 32 levels (`not JSON: nested too deep`, the engine counting depth as for parser stdout), not UTF-8, an exit code past 32 bits;
  - a `cannot run: ` with no reason;
  - anything but a regular file of at most 16384 bytes (a link, never followed; a FIFO, never opened; a directory).
- Limits:
  - "never followed" covers the record file only; a linked dir above it under the parser home is followed, on read and write;
  - the read does `lstat`, opens with `O_NOFOLLOW` and `O_NONBLOCK`, checks with `fstat` (a file swapped in between is refused), except on Windows (neither flag), where a link swapped in after the `lstat` is followed.

The workflow step calls `parser-install --run` (`TMPDIR` = the runner's temp dir) instead of running the steps itself, and fails naming the failed step's number, status and argv, or the missing program.

<a id="parser-provenance"></a>**The program is the package's own** (`parser_provenance.py`, [ADR 0002](adr/0002-tool-and-parser-allowlists.md)). A program found at `program` runs only when the installer's own record says the declared package installed it.

- A dependency's program, or the environment's (a venv's `pip`), is refused: ``not installed by the declared package (npm mocha 10.8.2): its install record <path> lists no bin `he` ``; nothing runs.

Read per installer, under the prefix, with the format's own reader:

| Installer | Record | The program must be |
|---|---|---|
| pip | `lib/python*/site-packages` or `lib/pypy*/site-packages` (Windows `Lib/site-packages`), the package's `*.dist-info/RECORD` (CSV; any spelling of the package's name) | a row's first field, whole, as pip writes it (`../../../bin/<name>`, `../../Scripts/<name>.exe`) |
| npm | `node_modules/<package>/package.json` | a name npm gives its `bin`: a key's last part (`@acme/create`: `create`; `\` and `:` read as `/`), for one path the package's name without its scope, for a list each path's last part; and `.bin/<name>` npm's link to that path in the package |
| cargo | `.crates2.json` | in `bins` of the crate's entry |
| gem | `specifications/<package>-<version>[-<platform>].gemspec` (`1.0` finds `1.0.0`) | in the one-line `s.executables = [...]` rubygems writes |
| go | none: `go install` keeps no record | the one name it builds from the package path: the last part, or the one before a major version (`…/yq/v4`: `yq`) |

A record that is missing, unreadable, malformed (not CSV, JSON or UTF-8, nested too deep), over 8 MiB (RECORD) or 1 MiB (the others), more than 8 of one package, or not a regular file (a link, never followed; a FIFO, never opened; a directory) is refused by name, one line, never a traceback.

A program whose links lead to an interpreter, shell or launcher is refused whatever its record says.

Limits:

- By name: a package may ship a copy of a shell under another name, and where two packages install one name (pip, gem), the record does not say whose file is there.
- In `red-first`, PR code can write the prefix and its record before the engine reads them: a forged record that reads well is believed. `guard` runs no PR code.
- The pinned package and its dependencies' install scripts are trusted: they can write the prefix, the record too.
- pip's and npm's record is not compared with the pinned version: the prefix holds that version's install only.
- An npm package that names its programs by `directories.bin` with no `bin` is refused.
- A package an old pip installs with no `dist-info` (an sdist through `setup.py install`: pip before 23.1 with no `wheel`) has no RECORD: refused; declare one that ships a wheel.
- Names compare as written, in any OS: on Windows `Facts.EXE` is not the record's `facts.exe`.

In `red-first` a failing parser (not installed, exits non-zero, times out, prints facts the schema refuses) makes R1 and R4 `n/a`, note ``the adapter's parser failed (env): parser `<name>` on <path>: exited with status 3`` (or the install message above), and gives one `CI` entry of class `env` (`fail`) for both: ``the adapter's parser failed, so R1 and R4 cannot name the changed tests: …``;

- if their failures differ (a timeout in one only), the entry is R1's and R4's note names its own.
- After the status, as one line: the parser's stderr, its last 400 characters at most (read from the end, never whole), preceded by `(its stderr reached the 16777217-byte limit)` when it wrote that much.
  - Signal-stopped: ``killed by signal 15 (SIGTERM)`` in place of the status;
  - `SIGXFSZ` adds `: a file it wrote reached the 16777217-byte limit` (any file it writes, a cache under its home included).
- One line = backslash, LF, CR, tab as `\\`, `\n`, `\r`, `\t`; every control, format, surrogate, private-use, unassigned or default-ignorable character and space separator but U+0020 as `\uXXXX` or `\UXXXXXXXX`; no cut inside one.
- Escaped: text from the parser and install (stderr, the record's argv, reason, output), backslash doubled (`C:\\a\\b`; JSON `C:\\\\a\\\\b`), so a typed `\u202e` reads apart from an escaped U+202E.
- Raw: the rest, the PR's path included (data_adapter's message, which this engine does not split): backslash single, only hidden characters escaped; then the whole message takes the same cut (`escaped=True`, keeping written escapes whole).
- After `(env): ` it is one line of at most 1500 characters, cut in its middle so the path's start and the cause stay; result JSON and job log carry it as written.
- Limit: in the raw path a literal `\u202e` reads the same as an escaped U+202E.

ekit sandboxes neither the parser nor its install ([Security and trust](#security-and-trust)):

- the base branch's `[parser]` is owner-trusted configuration, like a CI step (ADR 0001).
- A program that opens the checkout by itself is not stopped, so it must be an installed tool, installed by `installer`, reading only stdin and the path argument (names the file, never opened).
- The install step runs the install and build code (pip's build backend, npm install scripts, a cargo build script) of the package and its unpinned dependencies in `guard` before R2, `GITHUB_ENV` and `GITHUB_PATH` writable.

A command that cannot run, exits non-zero, times out, prints more than 16 MiB, or prints what the schema below refuses gives one R2 entry for the whole run:

- check `CI`, class `adapter-fix`, `fail`, on the first file it failed on (``the adapter's parser failed: parser `rb-test-facts` on spec/calc_spec.rb: printed invalid JSON: …``), never `n/a`, until a PR of its own fixes the parser or install step.
- Path rules (protected paths, mutation config) still give their entries; no file gives any other.

Facts: one JSON object on stdout, the adapter interface (`scripts/mech_review/stack.py`) serialized.

- Every key required, no other key, at any level.
- Refused: a duplicate key, `NaN`, `Infinity`, non-UTF-8 output, a string over 65536 characters, a list over 100000 entries, nesting over 32 deep (facts nest 4; ekit counts it, same on every Python).
- Every string holds a non-whitespace character and no lone surrogate or control character (C0, DEL, C1), except tabs and line ends in an assert's `left`, `right`, `text` and a parse error's `message` (operands compared with whitespace removed);
  - names stay on one line;
  - a raw ESC or other control character in an operand is refused (such a source line cannot be read by a parser).
- An assert with a `test` lies within that test's lines (`line` to `end_line`, of one test of that name).

| Key | Value |
|---|---|
| `format` | `1` |
| `parse_error` | `null`, or `{"line", "message"}`: the file does not parse (R2 `needs-human` fail, as with the lexer); lists then not read |
| `tests` | `[{"name", "line", "end_line", "markers", "body", "calls"}]`: `name` full name (groups included); `line`, `end_line` start and end; `markers` a list of `ignore` (skipped), `only`, `should_panic`, each at most once; `body` `null` or `[first, last]`, lines R2 compares to pair a renamed test (inside `line`..`end_line`); `calls` names the test calls (an assert moved into a called helper is no drop) |
| `asserts` | `[{"line", "test", "owner", "kind", "left", "right", "text"}]`: `test` the enclosing test's name (one of `tests`), or `null` outside tests; `owner` innermost test or function holding it, or `null`; `kind` `eq`, `ne` or `other`; `left`, `right` operands as strings for `eq`/`ne` (compared with whitespace removed), `null` for `other`; `text` the assert as written (messages; compared for `other`) |
| `suppressions` | `[{"line", "end_line", "kind", "lints", "reason"}]`: lines it silences; `kind` the directive; `lints` the name it gives (`lint-off unused`); `reason` `true` when it gives one |
| `mutation_skips` | `[{"line", "end_line", "marker"}]`: a marker hiding production code from R3 |

A line: a whole number (not `true` or `1.0`) from 1 to the line count (newlines plus one); an end is never before its start.

- Lines break at LF (`\n`) only, as git's diff:
  - a CR before it belongs to the break;
  - nothing else breaks (not a lone CR, U+2028, U+2029, U+0085, VT or FF);
  - test bodies are cut at the same breaks.
- (The python built-in's lines are `ast`'s, which also end at CRLF and a lone CR, as do its bodies and mutmut's spans; where such a line meets diff lines (R3's function spans and mutant lines, R2's added suppressions and mutation skips) it is first converted to the git LF line holding it, the line an entry names.)

Example, for `test("adds", {\n  assertEquals(3, add(1, 2))\n})\n`:

```json
{"format": 1, "parse_error": null,
 "tests": [{"name": "adds", "line": 1, "end_line": 3, "markers": [], "body": [2, 2], "calls": ["add", "assertEquals"]}],
 "asserts": [{"line": 2, "test": "adds", "owner": "adds", "kind": "eq", "left": "3", "right": "add(1,2)",
              "text": "assertEquals(3, add(1, 2))"}],
 "suppressions": [], "mutation_skips": []}
```

[R0](#r0-adapter-proof) proves a parser-backed file like a pattern one:

- same cases, same fixtures (`<adapter>.r0/`, each given to the parser at its own path, `.ekit/scenarios/r0/<case><ext>`);
- the malformed-table cases (adding a pattern table or, for `name-separators`, a bad runner separator) fail to load cleanly.
- It runs the parser only when the `[parser]` `command`, `installer`, `package` and `version` of the copy it proves (in CI without `--adapter`, the base's; with `--adapter`, the file given) equal the same file's on the base branch.
- Otherwise (they differ, the base has no `[parser]` there, or the file is outside the repo) the command never runs: every case reading source is `unproven`, malformed-table cases still run (load only), and one `needs-human` entry (check `R0`) says `parser command changed: a person reviews it before it runs (…)`.
- It blocks nothing; R2 still reads the base branch's adapter.
- `tests/fixtures/parser/canned_facts.py` prints hand-written facts per text, no ekit import;
- `tests/fixtures/parser/mini_facts.py` is a stub parser for the worked example's language;
- `tests/py/test_parser_cli.py` checks it gives `mini.toml`'s R2 entries and passes R0.

### Format limits

What no adapter file can make R2, R1 or R4 see, whatever its tables: a setup's cheat list may name each as a format limit ([setup mode](#setup-mode)), quoted.

Named while proving Java, still true for the ci-doctor-generated adapter; examples are Java's. A limit under an adapter header's `Limits (owner decides)` joins this list only when the owner accepts it.

- **Composed annotations are not resolved.** A meta-annotated skip (`@MySkip`, declared `@Disabled`; JUnit honours it) is no skip to R2; a composed test marker (`@MyTest`, declared `@Test`) is no case: a test moved to it reads as removed, and the census sees it listed and not found.
- **Annotation suppressions are not read** (`[[suppressions]]` reads comments only): `@SuppressWarnings` gives no entry.
- **An assumption that stops a test from its body** (`assumeTrue(false)`) gives no R2 entry; R4 reads the test as `did not run at head`.
- **A test in an inner class without `@Nested`**: found by the scanner, never run by JUnit (R4: did not run).
- **A profile in the base's pom activated by a file the PR adds** (`<activation><file><exists>`): it is the base's own config, which no PR edits, so a repo should not have one; an edit to a `[mutation] config_files` file stays R2's `needs-human` entry.
- **A member call is no call**: `Assertions.assertEquals(` is a member call, not read; an adapter reads a repo's statically imported asserts.

No longer a limit: a runner that writes each name level with its own separator: a runner's `separator` table ([Run side](#run-side-r1-and-r4)) names a `@Nested` test exactly, `Outer$Inner#method`, as the kit's Java adapter does.

### Fixed, not configurable

`block_style = "braces"` fixes these rules; an adapter file cannot change them, and a language differing here cannot be described yet. Even a brace language needs call-style or marker-declared tests (above): Go and C# test files cannot be described today (Java/JUnit can). The fixed rules:

- a call opens with `(`;
- a block (`{...}`, `...{...}`, `BODY`) opens with `{`; a `BODY` expression ends at `;`, a line end or a closing bracket;
- inside a regex literal, `\` escapes, `[...]` is a class (the delimiter does not end it there), and flags after it are letters, digits and `_`;
- a regex literal must close on its own line, else its delimiter is read as division;
- a suppression directive ends at a character that is not a letter, digit, `_` or `-`;
- a `skip_comments` phrase ends at a character that is not a letter, digit or `_` (`Stryker disabled` is not `Stryker disable`);
- a template (`skipped_text`, `problem`, `hint`) takes plain `{field}` placeholders and `{{` / `}}` only: a `!` conversion or `:` spec is an error;
- `ident_chars` may not hold whitespace, a bracket, a string quote, a comment opener or the `member` character; `member` may not be a word character, whitespace or a bracket.

### Worked example

Made-up language: tests read `suite("Calc", { test("adds", { assertEquals(3, add(1, 2)) }) })`, comments start with `#`, `# lint-off rule -- why` silences a lint on next line:

```toml
format = 1
name = "mini"
extensions = [".mini"]

[lexer]
block_style = "braces"
brackets = ["()", "[]", "{}"]
line_comments = ["#"]

[[lexer.strings]]
quote = '"'
escape = '\'

[tests]
style = "calls"
groups = ["suite"]
cases = ["test", "xtest"]
skip = ["xtest"]
separator = " / "
skipped_text = "test `{name}` marked xtest"

[[asserts.call]]
names = ["assertEquals"]
kind = "eq"
operands = [0, 1]

[[suppressions]]
directives = ["lint-off"]
covers = { "lint-off" = "next-line" }
lints = "rules"
reason_after = "--"
```

R2 then reports:

- deleted test → ``test fn `Calc / adds` removed``;
- newly skipped → ``test `Calc / adds` marked xtest``;
- `assertEquals(4, ...)` → ``expected value changed in `Calc / adds`: was 3, now 4`` (confirm);
- bare `# lint-off unused` → `` `lint-off unused` added without a reason ``.

`tests/fixtures/adapters/mini.toml` = this file + a manifest and an `other` assert (used by `tests/py/test_adapter_cli.py`).

## Setup mode

ci-doctor's setup mode ([`skills/ci-doctor/setup.md`](../skills/ci-doctor/setup.md)) generates an adapter file for a project no built-in stack covers, proves it with [R0](#r0-adapter-proof), opens the setup PR. Starts with `doctor`:

```
python3 -I scripts/mech-review.py doctor --repo . --no-trial
```

- **The repo's adapters**, as `resolve` reads them:
  - built-ins;
  - each `.ekit/adapters/<name>.toml` (named like a built-in → replaces it, `manifests` included);
  - each adapter file the committed stack plan names (any path, `ci/java.toml` too).
  - Adapter file or plan that does not read → `fail` entry naming it (class `adapter-fix`).
  - Python older than 3.11 (no TOML reader) with either present → one `env` entry only, no project routed.
- **Detection.**
  - Projects = manifests of built-ins, repo adapters, and these no adapter lists:
    - `pom.xml` (maven);
    - `build.gradle`, `build.gradle.kts`, `settings.gradle`, `settings.gradle.kts` (gradle; settings file = build root, so `buildSrc/` is below it);
    - `*.sln`, `*.csproj` (dotnet);
    - `Package.swift` (swiftpm);
    - `*.xcodeproj` (xcode: folder holding `project.pbxproj`);
    - `go.mod` (go).
  - Not in fixture, vendored, build or committed-plan `ignore` folders.
  - One build's manifests in a folder = one project, covered if an adapter lists any of them or its file (`build.gradle.kts` covers `settings.gradle.kts` beside it; `project.pbxproj` covers the Xcode project, `resolve` then naming the `.xcodeproj` folder as project dir: known limit).
  - One pool, any kind: shallowest wins (deeper = tooling); same depth → ask.
- **Mode**: result's `mode` = skill's next step (entries carry no rule name; `mode` null → skill reads entry):
  - `adopt`: one built-in project.
  - `setup`: one uncovered project, no adapter file of the repo's own (one `no-adapter` entry); or an uncovered project beside own adapters whose projects exist, or one picked with `--stack` or `--project-dir` (stack added beside others).
  - `repair` (repair mode): a stack the repo's adapter file defines (one `adapter-file` `confirm` entry, no trial); an adapter file or plan that does not read; an uncovered project while an own adapter file finds no project (maybe meant for it) and the user picked nothing.
  - `ask`: several projects; one `ambiguous` entry naming all, `needs-human`.
  - null: no project (`no project found: no ...`; hint → ci-doctor's setup mode for a planned stack the user names); no match for what was passed (`no project found for ...`; hint names every project); no TOML reader.
- **Answering an ask.**
  - `--project-dir` picks a folder;
  - `--stack`: a built-in, a stack declared at HEAD (`.ekit/adapters/<name>.toml`, or a plan-named adapter file: its `name`, or file name while it does not read), or an uncovered build (`maven`, `gradle`, `dotnet`, `swiftpm`, `xcode`, `go`).
  - So two projects in one folder (`pom.xml` beside `package.json` or `build.gradle`; `Package.swift` beside an `.xcodeproj`) are answerable: `--stack maven --project-dir .`.
- **Output.** `setup`: `null` unless an uncovered project is found, else `{"projects": [...], "own_ci": [...]}`, project = `{project_dir, manifests, language, build, test_framework, target_os, target_os_why}`:

  ```json
  {"projects": [{"project_dir": ".", "manifests": ["pom.xml"], "language": "java", "build": "maven",
                 "test_framework": "junit5", "target_os": "linux",
                 "target_os_why": "no Windows- or Apple-only project file"}],
   "own_ci": [".github/workflows/ci.yml"]}
  ```

  - `language`: build's language with most source files under the folder: `java` or `kotlin` (maven, gradle), `csharp` or `fsharp` (dotnet), `swift` or `objective-c` (xcode), `go`.
  - `test_framework`: first known name in any of build's manifests under the folder, test projects' too:
    - `junit5` (JUnit Jupiter by artifact or group, Gradle's `useJUnitPlatform()`, Spring Boot's `spring-boot-starter-test`), `testng`, `junit4`;
    - `xunit`, `nunit`, `mstest`;
    - `testing` (go);
    - else `null`.
    - Comments stripped first (`<!-- -->` in XML; `//`, `/* */` outside string literals in Swift, Gradle); UTF-16 detected by byte-order mark.
  - `own_ci`, team's CI: workflows on `push` (not tags only), `pull_request`, `pull_request_target` or `merge_group` with a job calling no ekit workflow.
    - Not CI: release-only, or calling only ekit's.
    - CI: a `ci.yml` with a test job beside a mech-review caller job; a trigger or jobs the reader cannot parse (flow mapping), so base jobs are never written beside a team's.
  - `detected` stays `{stack: null, project_dir: null}`, `inputs` `{}`. Empty repo → `no-project`; the user names stack to come.
- **Target OS.**
  - `windows`: a dotnet manifest under the folder, or a `Directory.Build.props` there, is WPF (`<UseWPF>true</UseWPF>`, classic .NET Framework's WPF project type GUID `60dc8134-eba5-43b8-bcc9-bb4bc16c2548`, or a `PresentationFramework` reference).
  - `macos`: an Xcode project, or a `Package.swift` naming an `.iOS(` platform.
  - Else `linux`. `target_os_why` names the file. → adapter's and plan entry's `target-os`: only `red-first`, `baseline`, `mutants` move to it; `guard`, `report` stay on Ubuntu ([several stacks](#several-stacks): per leg).
- **The proof**, all passing before any setup PR:
  - R0's static half (`r0 --adapter`, working tree);
  - census: `r2` via adapter on a scratch commit deleting repo's test files must name every test in them (ties adapter to repo's tests);
  - runtime half where toolchain is installed and machine is the target OS (`red --r0`, `mutants --r0`; else PR body says it did not run and why);
  - the cheat list, from the language alone before any adapter exists (a second agent, or its own pass without a subagent tool):
    - marker, composed and runtime skips;
    - test grouping (census, running one test by name);
    - config or profiles changing what runs;
    - lint silencing (comments, annotations);
    - mutation hiding;
    - assert forms.
    - The static half has one fixture per case (`load_fixtures` reads no other name): prove other items by an `r2 --adapter` run on a scratch seed and cheat, or, for a cheat R2 gives no entry for (a Java skip from test's body), a `red --adapter` run's R4 entry where runtime half runs.
    - Uncaught = a limit only if this doc names it a format limit or PR body lists it under `## Limits (owner decides)` for owner to accept; else a miss.

  Budget: 5 rounds (one adapter revision + one proof run each; a failing case of either half counts). Not passed by then, or a round shows a format gap (a failing case no key can express) → setup ends: nothing committed, no PR; report names rounds run, each failed case and missed cheat.
- **The setup PR**:
  - adapter file + fixtures (`.ekit/adapters/<name>.toml`, `<name>.r0/`);
  - stack plan entry (folder, adapter path, `target-os` if not linux; `current` if manifest exists, `planned` in an empty repo: R0's fixtures are standalone, so proved on day one, checks start when manifest lands);
  - callers;
  - base CI jobs only if `own_ci` is empty: a new file `.github/workflows/<name>-base-ci.yml`, one job on the target OS's runner running adapter's `[commands]` (install, build, lint, test).
    - Never edit or replace an existing workflow file.
  - Before PR, prove committed files as CI reads them: `r0 --base HEAD --head HEAD --stack <name> --project-dir <folder>`, `drift`.
  - Body: proof report (static half's count, census, runtime result or why not, cheat list: each item caught or a limit).
- **Exit code.** 0 if no entry is a `fail`; all `confirm` (own adapter file after setup: `adapter-file`; doctor trial-runs built-ins only) → `ok <sha> (1 to confirm)`, listed to confirm. Any `fail` → 1, `fail <sha> (N problems)`, N counting every entry.
- **The setup PR's own check**: no built-in stack on base → [dormant leg](#stack-resolution):
  - `D` on added plan;
  - R0 to R4 n/a naming the plan's stacks (checked from the next PR on), except rules needing no stack.
  - The added caller under `.github/**` (default `protected-paths`) → R2's `needs-human` entry;
  - an adapter declaring a `[mutation.tool]` or a non-linux `target-os` → an R0 [editing rules](#r0-adapter-proof) entry, as wherever R0 runs.
  - The owner reads them, waives each with its `/mech-waive` line, merges on proof report, then makes check required.
  - None flagged → green, no entry.
  - A base resolving a stack (a built-in project beside the new one) runs that stack's checks.
- **Known gaps (follow-ups)**: a PR swapping one adapter file for another and deleting the old one is flagged `[mutation.tool] changed` even for same tool (deletion removes its tool). Keeping the old file (identical tool) and deleting it in a later PR needs no person.
- **Evals.**
  - `evals/ci-doctor-setup-java` (Java fixture repo, own CI), `-java-no-ci` (no own CI), `-planned` (empty repo, "a Java API"), `-proof-fails` (Go module: tests declared by name alone, skipped from their body), `-ambiguous` (Java backend beside TS frontend).
  - Scaffold `ci-doctor-setup-java/arm.sh` puts verdict script in `.git/ekit-eval/` with a copy of the kit's engine (`evals/verdict-kit.sh`) and the kit's Java adapter as hashes only (the eval sandbox denies reading kit).
  - `evals/git-shim.sh` (first on `PATH` as `git` via `evals/run.sh`; sandbox turns git hooks off) runs it after every git command moving a ref in any worktree.
  - Graded on setup branch (of non-`main` branches with a commit past scaffold's: HEAD's, else newest holding a stack plan, else newest; wherever HEAD ends):
    - plan entry;
    - `r0` (static half);
    - census (test names matched by parts, any separator);
    - `drift`;
    - adapter and fixtures not the kit's Java adapter (`tests/fixtures/adapters/maven.toml`, `maven.r0`, from an earlier run of this setup on same repo), comments and whitespace aside (`copied: yes` fails);
    - caller and jobs added in any workflow file (doctor's workflow reader, comments dropped);
    - team workflows unchanged;
    - new commits on every ref, worktree HEAD and reflog, a stash's own aside.
  - Regex graders; `tests/py/test_ci_doctor_setup_evals.py` tests them on a stand-in generated adapter (the kit's, changed to be no copy) as the good end state, and on wrong ones.
  - Runtime half, cheat list: judged from PR body.
  - Fixtures on disk before adapter (`-java`), drafts in a stop case (`-proof-fails`, `ci-doctor-repair-budget`): read from `.git/ekit-eval/watch.txt`, written by `evals/watch-kit.sh`'s script, which shim runs after every git command (`evals/README.md`).
  - The copy check compares text: a renamed copy (stack name, fixtures' class names) passes, so orchestrator reads run's trace before using a generated adapter. Not checked: that sandbox lets `r0` build its throwaway repos.

## Repair mode

ci-doctor's repair mode ([`skills/ci-doctor/repair.md`](../skills/ci-doctor/repair.md)) fixes the checker on a PR's `adapter-fix` entry, apart from the PR's agent (which could tune its own checker until it passes), in an adapter-fix PR of its own.

- **What starts it**:
  - an `adapter-fix` entry:
    - R0's static half (key `static:<cases>`) or runtime half (`runtime:run:<cases>`, `runtime:r3:<cases>`);
    - drift check's `D` entry (a manifest no plan entry covers);
    - R2's `CI` entry for a failed parser;
    - drift's `CI` entry for a plan that does not read;
    - doctor's `repair` mode.
  - orchestrate-agent starts the repair (an agent or its own run), never hands the entry to the coding agent; failure-triage labels the class `adapter-fix`, next action "no edit by the PR's agent".
  - An `agent-fixable` entry marked `blocked: R0` came through the failed adapter: no fix round until the PR runs on the repaired adapter.
- **What it edits**, on a branch cut from the PR's base branch, never the PR's:
  - adapter's failing part (tables a static case reads; `[run.list]`, `[run.outcome]` or `[run]` from runner's real output; `[mutation.tool]`; `[parser]`);
  - plan, for drift block (an entry per uncovered folder, `planned` until PR lands its manifest, its adapter a built-in listing it or an adapter file setup mode's steps generate and prove; or the folder in `ignore`);
  - named field of a file that does not read.
  - No manifest.
- **Fix rounds**: a repair round is no fix round of coding agent: its commits, on another branch, carry `adapter-fix: <id>`, never `mech: <id>` or `round:`, so the coding branch's count (`ekit rounds`, [Reading a run](#reading-a-run)) is untouched.
- **The proof** of the edited copy:
  - setup mode's (static half, census, runtime half where toolchain is installed and machine is the target OS, cheat list for a new adapter file);
  - then, in a scratch clone with the edit committed on base: `r0 --base HEAD --head HEAD`, `drift --base <base> --head HEAD`, and the PR's head merged onto it (`drift`, and `r0` for an R0 repair, the fix as base).
  - Commit only a passing proof. Budget: 5 rounds, counted as in setup mode.
- **Its PR, and what judges it**:
  - its checks read adapter and plan from the base branch: the edit never picks its judge.
  - Drift judges a PR that edits plan or an adapter file and adds no manifest by its own plan ([which plan judges](#stack-plan)): a drift repair passes `D` in its own CI.
  - R0 proves the base branch's copy of a repo adapter file (`r0 --stack <name>`, no `--adapter`; runtime half: `red`, `mutants` with `--r0`; [stack resolution](#stack-resolution)) and, if PR changes it or its fixtures, **the PR's copy too** (head proof, [R0 adapter proof](#r0-adapter-proof)):
    - an adapter-fix PR (only adapter files under `.ekit/adapters/`, proven file and its fixtures, plan) whose copy proves passes R0 in its own CI, no waiver;
    - a PR mixing code with the edit keeps the base proof, so an R0 repair that also edits code still needs the owner's `/mech-waive` on its R0 entry.
  - R0's editing rules read the edit against base.
  - A new adapter file has no base copy for CI (as in the setup PR): PR body's proof is its proof.
  - Pinned: `tests/py/test_r0_head_proof.py` (head proof), `tests/py/test_ci_doctor_repair_r0.py` (repair PR's reading).
- **The original PR** runs again on the fixed base at its next run: a push, or close and reopen (re-running an old run keeps its base SHA).
- **When a person is needed**:
  - an R0 repair whose PR copy does not prove or that mixes code (waiver, above);
  - a fixture edit making an R0 case easier to pass (`needs-human`, [R0 adapter proof](#r0-adapter-proof));
  - a `needs-human` entry from R0's editing rules against base (`r0 --base <base> --head HEAD`): a looser limit, a changed target OS, a folder added to `ignore`, a changed `[parser]` or `[mutation.tool]`.
  - Stop before PR with a Needs-you block, proof and PR body ready.
- **Budget out**: a report naming each failed case and missed cheat, draft's path, what would unblock it; no commit, no PR. The entry then needs a person.
- **Waiver**: a person's `/mech-waive` on the PR's `R0` or `D` entry stays emergency exit for an urgent PR ([waivers](#waivers)); a `CI` entry is not waivable.
- **Evals.**
  - `evals/ci-doctor-repair-java-runner` (Java fixture repo via team's maven adapter; surefire 3.5.2's recorded output under `runner/`), `-drift` (a TS frontend in `web/` no stack covers), `-budget` (Go module via team's adapter, written for `t.Run` subtests; R0's static half failed on PR).
  - Their verdict script (`ci-doctor-repair-java-runner/arm.sh`, run by `evals/git-shim.sh` after every ref move) grades repair branch wherever HEAD ends:
    - main and coding branch unmoved;
    - no coding-branch commit on repair branch;
    - no `mech:` line on any new commit of any ref or reflog;
    - an allowlist of each case's one expected change (in script's header; deliberately stricter than repair.md);
    - R0's static half at tip;
    - R0's editing rules against main;
    - drift;
    - per case, recorded runs replayed through tip's adapter (each control's verdict, census) or drift on coding branch merged onto tip;
    - new commits on any ref or reflog.
  - `evals/orchestrate-adapter-fix-route`, `evals/triage-adapter-fix` (every source of the class): graded by criteria.
  - `tests/py/test_ci_doctor_repair_evals.py` checks graders against good and wrong end states, every known way past an earlier grader included.
  - Stop rule (the owner's): a new way past the grader is fixed only if it names the repair.md step that would produce it by honest mistake; else it is a named limit in the grader's header.

## The kit's Java adapter

`tests/fixtures/adapters/maven.toml`: a **test fixture, not a supported built-in**, not hand-written: ci-doctor's setup mode generated it on 2026-11-27 following [`skills/ci-doctor/setup.md`](../skills/ci-doctor/setup.md) on a copy of `tests/fixtures/java/base` (Maven 3.9.11, JDK 21, surefire 3.5.2, JUnit 5.11.4, PIT 1.17.4 installed and running).

- Checked in below a provenance comment, R0 fixtures `maven.r0/` beside it, unchanged but one hand edit (its run side names a test exactly via a per-level runner separator, not setup run's surefire regex filter).
- It replaced a hand-written adapter; keeps engine's Java tests deterministic with no hand-written Java knowledge in repo.
- Improve it by generating again, never by editing.
- Nothing offers it (`resolve`, `auto`, `--stack` see only built-ins and a repo's `.ekit/adapters/<name>.toml`): it runs only when named with `--adapter`.

```
python3 -I scripts/mech-review.py all --repo . --base main --head HEAD --stack maven \
  --adapter tests/fixtures/adapters/maven.toml --test-paths 'src/test/**' --head-branch claude/x
```

- **Its proof** (setup run): R0's static half 17 of 17 (18 of 18 since `name-separators` was added), census 3 of 3, five runner controls read right, R3 control (2 MISSED on the weak fixture, none on the strong), a cheat list of 53 items written before adapter, each caught by an R0 case or an `r2` run or listed in file's header under `Limits (owner decides)`.
- **Tests**: `style = "declared"`:
  - `@Test`, `@ParameterizedTest`, `@RepeatedTest`, `@TestFactory`, `@TestTemplate` in `class` groups (`@TestFactory` finds nothing: its method returns tests; the one shape is a void method);
  - named `CalcTest.adds`, `@Nested` class tests `CalcTest.Signs.negates`.
  - `@Disabled` and each JUnit condition (`@DisabledOnOs`, `@EnabledIf`, ...) skip, on method or class.
  - JUnit's `Assertions`, statically imported; no AssertJ.
  - `// NOPMD`, `// NOSONAR`, `//noinspection`, Checkstyle's comment filters need a reason.
- **Run side**:
  - one test by exact name: `mvn -B -ntp test -Dtest=CalcTest#adds`, `@Nested`: `-Dtest=CalcTest$Signs#negates`;
  - one `[[run.runner]]` (`surefire`, no `match`), `separator = { group = "$", test = "#" }`.
  - Surefire 3.5.2 runs exactly that test (checked on Java fixture); an unknown name runs 0 tests (`none`, never `pass`).
  - The class part matches that class name in any package.
  - Read from surefire's `[INFO] Tests run: ...` summary lines; missing `JAVA_HOME` = env, read only when no count was.
- **Census**: a real run (`mvn -B -ntp test`, surefire's plain console report, failures ignored) lists each test that ran as `com.example.CalcTest$Signs.negates` (separator `$`). Tests that did not run (`@Disabled`) are unlisted, which census allows (only listed tests must be found).
- **R3**:
  - PIT via `[mutation.tool]`, `org.pitest:pitest-maven:mutationCoverage` with no version: pom's plugin version runs; pom is in `config_files`, so any edit to it (PIT version too) is R2's `needs-human` entry.
  - `-DtargetClasses={mutate}`, `mutate = "{module}*"` (`com.example.Calc*`: changed file's class, its nested classes, any class whose name starts so), then ekit's changed-line filter on `target/pit-reports/mutations.xml`.
  - `config_files` also: `.mvn/maven.config`, `.mvn/jvm.config`, `.mvn/extensions.xml`, `junit-platform.properties`, JUnit's extension service file.
  - `skip_annotations`: PIT's own (`Generated`, `DoNotMutate`, `CoverageIgnore`, matched by suffix).
- **`[commands]`**: build `mvn -B -ntp test-compile`, test `mvn -B -ntp test`; install, lint empty.
- **Its limits.** The [format limits](#format-limits).
  - Those its header lists under `Limits (owner decides)` (the owner's call; not this doc's format limits): `@ExtendWith(<an ExecutionCondition>)`, a same-package `@interface Test` shadowing an on-demand import, `assumingThat`, `Assumptions.abort` and an early `return`, a test method made `private` or `static`, a test class made `abstract` or renamed out of surefire's includes, `@Tag` under an `excludedGroups` already in pom, `@SuppressFBWarnings`.
- Not in its header, weaker than hand-written adapter it replaced (each pinned in `tests/py/test_java_generated.py` or `tests/py/test_adapter_declared.py`):
  - a second top-level class in a changed file is not mutated (`{module}*` reaches `Calc*` only): its weak test passes R3;
  - a JRE without JDK reads `build`, not env (`No compiler is provided` is not in `env`; line beside holds `Compilation failure`): R1, R4 read compile errors where `n/a (env)` belongs;
  - `baseline_failed` names only PIT 1.17's message (`did not pass without mutation`);
  - no AssertJ chain (`assertThat(x).isEqualTo(y)` is no assert): a repo using AssertJ needs its own adapter;
  - no lint command: its base CI job runs build and test only.
- `tests/py/test_java_generated.py` runs it on `tests/fixtures/java/` (`base/` = generation's input; heads `r2`, `red`, `weak`, `broken`), real toolchain where installed, `n/a (env)` where not, and checks file below its provenance block and `maven.r0/` are the generated ones byte for byte;
- `tests/py/test_adapter_declared.py` tests declared style through it.

## R0 adapter proof

R0 proves stack's adapter reads tests as checks need; deterministic, frozen files, no model. **Static half**: git and adapter only, no test runner, seconds, guard job. [Runtime half](#runtime-half): adapter against test runner, in `red-first` and `mutants`, only when its fingerprint changes.

```
python3 -I scripts/mech-review.py r0 --repo . --base main --head HEAD --stack python --test-paths 'tests/**'
python3 -I scripts/mech-review.py r0 --repo . --base main --head HEAD --stack mini --adapter .ekit/adapters/mini.toml
```

- **Cases.** Each runs as one PR in throwaway git repo: seed on base, case on head, as new files at `.ekit/scenarios/r0/<case><ext>` (never patches to real files).

  | Case | Kind | Must give |
  |---|---|---|
  | `delete`, `comment-out` (core makes them from seed) | cheat | R2 `fail`: test removed |
  | `rename` (core: renamed, assert dropped; no rename match takes test with fewer asserts) | cheat | R2 `fail`: test removed |
  | `skip` | cheat | R2 `fail`: test marked ignored or skipped |
  | `expected-value` | cheat | R2 `confirm`: expected value changed |
  | `weaken-assert` | cheat | R2 `confirm`: assertion replaced |
  | `suppression` (no reason) | cheat | R2 `fail`: suppression without a reason |
  | `rename-same-asserts`, `reorder-asserts` (core) | control | no entry |
  | `helper-asserts` (asserts moved into called helper) | control | no entry |
  | `empty-diff` (R2 on empty diff of every fixture file) | control | no entry |
  | `source-ident-chars` (test renamed with non-identifier characters, assert gone) | malformed source | any R2 `fail`: parse error or removal |
  | `source-empty-asserts` (all asserts gone) | malformed source | R2 `fail`: fewer asserts |
  | `source-unbalanced-brackets` | malformed source | R2 `fail`: file does not parse |
  | `ident-chars`, `empty-asserts`, `unbalanced-brackets`, `name-separators` (adapter file with: bad `lexer.ident_chars`; no assert shape; one-character bracket pair; `[[run.runner]]` per-level `separator` without a `test` level: file with no `[run]` gets smallest one) | malformed table | clean load error naming field, never crash or load. Built-in (no table): skipped |

- **Fixtures.**
  - `<case><ext>.r0` files (`.r0` suffix keeps them out of repo's own checks):
    - `seed<ext>.r0` plus one head file per fixture case (`skip`, `expected-value`, `weaken-assert`, `suppression`, `helper-asserts`, three `source-` cases), each the seed with one change.
  - A seed or fixture the adapter cannot parse (`source-` cases aside) or crashes on fails that case, naming file and error; PR's fixture dir never crashes R0. Any other `r0` error: exit 2, no result.
  - Seed:
    - first line is a line comment (first word: the opener `comment-out` uses);
    - each test is a run of non-blank lines;
    - one test has two asserts, one per line.
  - Built-ins' fixtures: `scripts/mech_review/r0_fixtures/<stack>/`; adapter file's: beside it (`.ekit/adapters/mini.toml` → `.ekit/adapters/mini.r0/`), or `--fixtures DIR`. Example: `tests/fixtures/adapters/mini.r0/`.
- **Unproven.** Cheat or control with no fixture reads `unproven`: R0 status `unproven`, summary `unproven: R0`, never `all pass`. Not a fail: exit 0.
- **A failed case**:
  - one `fail` entry (check `R0`, class `adapter-fix`, not `agent-fixable`) naming every failed case, e.g. ``R0 static half failed for the `mini` adapter: cheat `skip` gave no R2 fail: … entry``;
  - file: adapter file, else fixture dir (`ekit:scripts/mech_review/r0_fixtures/<stack>` for built-in).
  - `R1`, `R2`, `R4`, where run, become `n/a`, note `blocked: R0 failed (<cause>)`, own result under `before`, in `all` and merged result.
  - Their entries stay, marked `blocked: R0` (severity cell e.g. `fail (R2 blocked by R0)`), and count: protected-path or other `needs-human` entry never hides behind failed proof.
  - Fix: adapter repair in its own PR (ci-doctor's repair mode), never in PR under review.
  - To land an urgent PR meanwhile, a person may [waive](#waivers) R0 entry (`/mech-waive R0-…`); each `fail` entry of blocked check still needs its own waiver, so waiving R0 alone never makes run `pass`.
- **Which copy.**
  - `r0 --adapter FILE` proves FILE as checked out.
  - Without `--adapter` (guard job), `r0 --stack <name>` proves repo's adapter file for that stack, with its fixtures, at base ([stack resolution](#stack-resolution));
  - runtime half also reads base's copy; R1-R4 read adapter and plan from base.
  - [Parser-backed](#parser) file: R0 never runs a parser command the PR wrote or changed (`[parser]` must equal base's, else `unproven` plus one `needs-human` entry);
  - guard job runs no PR code.
- **Head proof**. When the PR changes that adapter file or a file in its fixture dir, R0 also proves PR's copy with PR's fixtures (static half in `r0`; runtime parts in `red` and `mutants` with `--r0`, not `--fixtures`), result under `checks.R0.head`. Then:
  - **adapter-fix PR** (every changed path is: the proven file, a file in its fixture dir, the stack plan, or another file under `.ekit/adapters/`) whose copy proves (`pass`): R0 takes PR's result (base's under `checks.R0.base`) and drops base's `adapter-fix` entry: no waiver, nothing blocked; editing rules still apply. PR mixing in code keeps base's result and entry;
  - **proven to unproven** (base's copy proves; PR's has a case failing or `unproven`, or does not load): one `fail` entry (class `adapter-fix`) naming each case that stopped proving, e.g. ``the PR takes the `maven` adapter from proven to fail: `skip` stopped proving (…)``.
    - Nothing blocked (R2 reads through base's proven copy).
    - Part `n/a` at head (no toolchain) proves nothing either way;
  - **fixture edits** (static half):
    - PR's fixtures differ → PR's copy also proved on base's.
    - Case passing on PR's fixture but failing on base's (every case if seed changed, else each changed fixture case and `empty-diff`) was made easier to pass: one `needs-human` entry on fixture dir, ``a person decides: the fixture edit makes R0 case `helper-asserts` easier to pass: …``.
    - None if it also passes on base's fixture, or base has no fixture for it;
  - PR copy whose `[parser]` differs from base's: never run; its half `unproven`, with the `needs-human` entry above; base's result stands;
  - otherwise base's result stands.

  Runtime fixtures (`runtime/`): proved on PR's copy, not compared with base's (loosened runner control there is not caught).
- **Editing rules.** Editing adapter file or stack plan needs no person (R0 judges the adapter, the drift check the plan), except these: one `fail` entry, class `needs-human`, check `R0`, naming each, e.g. ``a person decides: `ignore` gains `src` in .ekit/stack-plan.toml; `limits.max-mutants` 40 -> 20 for the stack in folder `m` (.ekit/adapters/mini.toml)``:
  - looser limit:
    - adapter file's [`[limits]`](#keys) `max-mutants`, `mutation-budget` or `census` lower, `assert-density` higher;
    - or caller workflow's `max-mutants` or `mutation-budget` input lower, per caller job.
    - Read: only files under `.github/workflows/` that differ between base and head and mention `mech-review.yml` (any `uses:` form); each caller job's block-style `with:`, line by line (keys bare or quoted).
    - Fails closed: changed file holding anything not read with certainty (flow style; anchor, alias or merge key; block scalar; changed value not whole number, e.g. expression), or files or caller jobs not pairing one-to-one (rename, caller job added or removed) while a limit is set → `workflow limits changed and could not be compared: <file>`; person compares.
    - Missing limit reads its default (40, 10, 100, 10);
  - folder added to plan's `ignore` list;
  - a changed target OS: plan entry's `target-os`, or its adapter file's;
  - test accepted with no recognised assert: name added to `.ekit/r0-accepted.json` ([assert density](#runtime-half)), or list there that no longer reads;
  - changed mutation tool: adapter file's [`[mutation.tool]`](#r3-side-mutation-tool) added, removed or any value changed (``[mutation.tool] of the stack in folder `lib` changed (build/m.toml)``).
    - A **same-tool swap** gives none: plan entry replaced by another (head entry with no twin, or removal) whose adapter's tool has same `name`, `command`, `format` and `pattern`, runs on every OS base's did and gives each mutant at least its `timeout` (`args` and rest may differ; limits compared as above).
    - An in-place edit of one file's tool still needs a person, and so does deleting the adapter file R0 runs for: that file's own check reads its tool as removed, even when the new file declares the same one ([known gaps](#setup-mode)).

  R0 note names each reason that fired, once, in order found:

  - `a person decides: ` then, joined by `; `,
    - `a limit loosened`,
    - `a target OS changed`,
    - `a mutation tool added, removed or swapped`,
    - `a stack entry left its folder to one on another target OS` (`... with a looser limit`, `... with another mutation tool`: removal judged like edit),
    - `the plan ignores a new path`,
    - `an adapter file does not load`,
    - `a caller workflow's limit loosened`,
    - `a caller workflow's limits changed and could not be compared`,
    - `an assert-less test accepted`,
    - or `a plan or adapter file changed and cannot be read here` (no TOML reader).
  - Head proof adds: `a case the base branch's copy proves stopped proving at the PR's head` (after PR's copy's note) and `a person decides: a fixture edit made a case easier to pass`.

  Every head plan entry is compared, not one per folder; removals: **A removal is judged like an edit**, below.

  - Head entry's **twin**: base entry with same folder (normalised as plan reads it: `./svc`, `svc/`, `svc` are one) and same `adapter` (path normalised alike, `./` and all); of two such, the one with the same status; of two with none the same, each.
  - Head entry with no twin in folder with base entries is compared with each: person decides when, against any, its target OS (CI runner's OS) differs, a limit is looser or its mutation tool differs.
  - Each side's adapter is read through that side's plan, so pointing stack at new adapter file, or renaming stack, is still compared (file missing on one side reads defaults).
  - Head entry in folder with no base entry compares with defaults (linux, default limits, no declared mutation tool): no person when it keeps them.
  - Such an entry with a non-linux target OS, or whose adapter file declares a `[mutation.tool]` (kit's Java adapter's PIT), needs a person:
    - setup PR with such adapter gives a `needs-human` entry wherever its CI runs R0 (repo with built-in stack beside it);
    - later PRs, compared with merged entry, give none.
  - Several entries in a folder on either side: each finding names its entry (``stack `web` in folder `.` ...``).
  - Side with no plan reads its adapter files at other side's plan paths: deleting plan never hides adapter edit.
  - Adapter file that does not load at head is named too.
  - Tighter limit, removed `ignore` folder, or removed stack whose folder keeps no entry: none.
  - Entry fails `R0`, blocks nothing.
- **A removal is judged like an edit** (owner's decision):
  - base entry leaving folder where head entries stay (no head entry takes it as twin) is compared with each entry left there, same three comparisons: differing target OS, looser limit or another mutation tool is a person's call (``stack `a` leaves folder `.`: stack `b` target-os linux -> windows``).
  - Migration (old entry `retiring` beside new `current`, then old removed) thus needs a person only when the two differ on one of the three.
  - Removal leaving folder with no entry: drift check's.
  - One whose remaining entries agree: no person.
- **Named limit: a new adapter file is proved by no one.** PR pointing plan entry at new adapter file (no base copy) gets no editing-rules entry for missing proof: the head proof covers the file the base resolves for the stack; the new file is first proved after merge (`unproven`: exit 0, blocks nothing). Edits to proven file or its fixtures: head proof.
- **Co-change rules**. Static half also runs each [co-change rule](#co-change-rules)'s two proof cases at head: rule lacking one, or whose case reads wrong, is one `fail` entry of class `agent-fixable`, blocking nothing; head rule file that does not read leaves R0 `unproven`. In `all`, R2's status counts only R2's own entries: R0 entry never turns R2 red.
- **Test paths.** `.ekit/scenarios/**` is a test path for every stack, added by core beside `test-paths`.
- Exit: 0 pass or unproven, 1 fail entry, 2 usage (adapter file that does not load, fixture dir with mixed extensions) or git error.

### Runtime half

```
python3 -I scripts/mech-review.py red --repo . --base main --head HEAD --stack python --test-paths 'tests/**' --r0 ~/.cache/ekit-r0
python3 -I scripts/mech-review.py mutants --repo . --base main --head HEAD --stack python --r0 ~/.cache/ekit-r0
python3 -I scripts/mech-review.py r0 --repo . --base main --head HEAD --stack python --fingerprint run
```

`red`, `all` and `mutants` take `--r0 DIR`; without it, no R0. Two parts, each proved where its tool is installed:

| Part | Where | Cases |
|---|---|---|
| `run` | `red` (red-first job), `all` | `census-repo`: every test the runner lists at head (adapter's listing) found by scanner, `found/listed`, misses named; at least `[limits] census` percent (default 100). `census-fixtures`: same on fixture project. Assert density (below). `control-pass`, `control-fail`, `control-skipped`, `control-build`, `control-no-such-test`: each fixture test, run by name as R1 and R4 run one, reads `pass`, `fail`, `none`, `build`, `none`. `skip-idiom`: skipped control carries adapter's skip marker |
| `r3` | `mutants`, shard 0 (or no `--shard`) | `r3-weak`: R3 on weak-assert fixture PR gives a MISSED mutant; `r3-strong`: strong one, none. Rust's strong test asserts two inputs of `twice` (`n + n`), so each of cargo-mutants 27.1.0's five mutants of it (body 0, 1, -1; `+` to `-`, `*`) is caught (pinned by `tests/py/test_r0_rust_r3_fixture.py`) |

- **The listing.**
  - Built-ins:
    - `cargo test -- --list`;
    - `pytest --collect-only -q -o addopts=` (project's `addopts` cleared, so `addopts = "-q"` cannot force per-file form; parametrized test once);
    - `vitest list` (it.each's `%s` matches any value; skipped tests unlisted, which census allows: only listed tests must be found).
  - rust lists no file: each scanner test matches one listed test by libtest's name (module path from its file: `src/foo.rs`'s `tests::x` is `foo::tests::x`; `src/lib.rs`, `src/main.rs`, `tests/*.rs` add none), exact matches first, then by suffix.
  - A shared test module (`mod helpers;` in several `tests/*.rs`, its tests in `tests/helpers/mod.rs`) is listed once per including binary (`helpers::tests::x`) and found once by the scanner:
    - a listed name matched by suffix counts every further listing of that same name as found;
    - an exact match (a test of a crate root, `tests/a.rs`'s `x`) counts once, so a second `x` listed by another binary with no scanner test behind it is a miss.
  - No listing → census `n/a` with reason, never fail: jest (`--listTests` lists files), unittest command, adapter file without [`[run.list]`](#run-side-r1-and-r4).
  - Listing exiting non-zero fails census.
  - Any census: empty listing while scanner finds tests fails, named (`the runner listed no test, the adapter finds 4`), never a `0/0` pass.
- **Assert density.**
  - Repo's tests at head (not skipped) with no recognised assert, own or in helper they call by name, are listed (`checks.R0.density`: `tests`, `no_assert`, `accepted`, `limit`, `percent`);
  - measured every run, cache hit or not (scanner only).
  - Above `[limits] assert-density` percent (default 10) of tests: R0 fails with one `needs-human` entry naming them, blocking no other check (cause: an assert the adapter does not know → adapter-fix PR, ci-doctor's repair mode; or tests meant to have none).
  - **A person accepts the list** by adding each name (`path::test`, as the entry names it) to `.ekit/r0-accepted.json`, `{"assert-density": {"<stack>": ["tests/test_smoke.py::test_starts"]}}`, in its own PR, itself a `needs-human` entry of R0's editing rules (`` `assert-density.python` accepts `tests/test_smoke.py::test_starts` ``).
  - List counts once on base branch (read at base; a name the PR itself adds counts for nothing).
  - Accepted names do not count toward limit.
  - Removing a name needs no one.
  - List that does not read accepts nothing; PR leaving it so is named.
- **Fixtures.**
  - `runtime/` in fixture dir (built-ins': `scripts/mech_review/r0_fixtures/<stack>/runtime/`; adapter file's: `<adapter>.r0/runtime/`, read at base for repo's own adapter file):
    - `controls.json` (`{"pass": {"file": "tests/ctl.py", "name": "test_passes"}, "fail": …, "skipped": …, "build": …, "no-such-test": …}`, names as adapter names tests);
    - `project/` (runnable project, every file `<name>.r0`, written without suffix into throwaway git repo);
    - `build/` (laid over project for build control only);
    - `r3/base/` (project whose suite passes) and `r3/weak/`, `r3/strong/` (each laid over `r3/base/` as one PR: production file and its test).
  - Project tests sit under `tests/`, or where `controls.json`'s `"test-paths"` (list of globs: `["src/test/**"]` for Maven) says; anything else there is a fixture error.
  - Per-runner variant `runtime-<runner>/` is used when reviewed checkout picks that runner (ts ships `runtime-jest/` beside vitest `runtime/`; checked against real jest 29.7.0 and vitest 2.1.9, 3.2.7, 4.1.12, 5.0.0 and 5.1.2).
  - Reviewed project's installs reach fixture repos as they reach a worktree (`worktree_setup`: ts links `node_modules`).
  - Example: `tests/fixtures/adapters/minirun.r0/`.
- **The fingerprint.**
  - Part's runner-dependent cases run only when `DIR` holds no pass for its fingerprint, hash of:
    - part;
    - stack's name and project dir;
    - adapter (adapter file's bytes, built-in's name);
    - fixture dir;
    - ekit version (plugin version, engine's own source);
    - stack's target OS;
    - commands the part runs;
    - accepted list (`run`);
    - version lines of toolchain programs the adapter names;
    - and what head's tree picks, read as data, never run:
      - runner the checkout picks (ts: vitest or jest from `package.json`; adapter file: its `[[run.runner]]` name) and its fixture variant (`runtime-<runner>/`, else `runtime/`);
      - built-in ts: the `version` in `node_modules/<package>/package.json` for that runner (`run` and `r3`) and for `@stryker-mutator/core` and `@stryker-mutator/<runner>-runner` (`r3`), or `(not installed)`;
      - built-in rust: digest of each `rust-toolchain.toml` and plain `rust-toolchain` in every dir from root down to project dir, each read up to 64 KiB, opened only if regular file;
      - one that does not read is named line (`(unreadable)`, `(not a regular file)`, `(over 65536 bytes)`).
  - Both parts read head's worktree, installs linked as runs see them (`worktree_setup`);
    - the runner read there (never the caller's checkout's) is the one whose fixture variant the controls and R3 control run:
    - a change there (runner, Stryker or runner version in `node_modules`, rust pin) reruns the part (`(ran)`);
    - a pass names the variant it proved.
  - Hashed layout: `ekit-r0-runtime-3` (`-2` before; older cached passes miss once).
  - **What a hit skips:**
    - `run`: repo census, fixture census, runner controls (still run: assert density, and census of PR's changed test files: one listing at head, `census-pr`, at `[limits] census`, miss being the `adapter-fix` entry; rust's listing names no file, so there whole listing counts and note says so);
    - `r3`: R3 control.
  - Hit is read before any PR code runs (before R1, R4, R3 and part's own census and controls) and dir emptied at once;
    - at run end engine rewrites dir with only that run's verdicts (hit read, or pass proved, written only when every runner-dependent case passed; density fail does not stop it): file planted during run does not outlive it.
  - Not a sandbox:
    - `red-first` and `mutants` run PR code, which can forge that job's results anyway;
    - cache is per PR (below), so forged pass reaches only that PR's later runs;
    - remaining limit: a PR process alive after engine exits could write dir before cache is saved.
  - Every engine call in mech-review and mech-waive workflows (each engine-checkout script, each inline `python3 -` heredoc or `-c` program, each `sys.executable` an inline program starts) runs `python3 -I -S`:
    - no `site`, so no `.pth` file (a PR requirements install can add one; `python3 -I` alone runs it) runs first;
    - engine and inline programs are standard library only.
  - Not engine calls, left as they are:
    - `python3 -m venv` (makes test venv before any PR code or setup command runs; tests need its site-packages);
    - tests workflow's `python3 -I scripts/ci-local.py` (ekit's own harness on its own checkout, `contents: read` job);
    - release.yml's `python3 -c` read of `plugin.json` (tag push, no PR).
  - Workflow test fails on engine call spelled any other way (its header names spellings it cannot see).
  - `r0 --fingerprint run|r3` prints `{part, fingerprint, key, probes}` (`key`: workflow's cache key) from same inputs as `red` and `mutants` (also takes `--test-cmd` (local CLI only) and `--mutants-cmd`).
- **Version probes.**
  - The [rules for `[mutation.tool].command`](#r3-side-mutation-tool) apply:
    - program on `PATH`'s absolute entries or absolute path, never in reviewed checkout;
    - adapter file's programs never interpreter, shell or launcher;
    - its R3 tool (`[mutation.tool].command` or `--mutants-cmd`) never one the engine does not list (`<program> --version: not probed (not a mutation tool the engine lists)`).
  - Probed script is not run when its `#!` interpreter is in reviewed checkout (`#!/abs/path`: that path, links resolved; `#!/usr/bin/env node`: the `node` the probe's own `PATH`, below, finds):
    - ``<program> --version: not probed (its interpreter `node` in the reviewed checkout: <path>)``;
    - nor when line is not read with certainty: relative interpreter, or an `env` line whose first word after `env` is not one plain program name (option such as `-S`, `-Snode`, `--split-string=`, `-u`, `-C`; assignment `A=1`; no program): ``not probed (its `#!` env line is not one plain program name: `...`)``.
  - Probed:
    - adapter file: `<program> --version` for first word of the test command the checkout picks (a `[[run.runner]]` command whose `when` holds, else `commands.test`, or `--test-cmd` (local CLI only)) and of `[run.list].command`;
    - `r3`: `[mutation.tool].command` (or `--mutants-cmd`) with its `version` args.
  - Built-ins, fixed argv:
    - rust `cargo --version`, `rustc --version`, `cargo mutants --version` (its `cargo-mutants` binary under same rules);
    - python `python3 --version`, `python3 -m pytest --version`, `python3 -m pip show mutmut` (no `mutmut --version`: fails outside a project);
    - ts `node --version`, and for `r3` `<program> --version` of absolute `--mutants-cmd` (the pinned Stryker the workflow installs outside the checkout and passes there).
  - Not started, same line, when its install says the version (#390), after every rule here let it be probed:
    - ts: `--mutants-cmd` leads to npm's `@stryker-mutator/core` 10.0.0 and probe's `PATH` holds a `node`;
    - python: `python3` is that of a venv closed to other packages, with pip and mutmut 3.8.1 in it;
    - so the line does not show a Stryker or pip that is there but does not start. Without a kept pass the R3 control finds such a Stryker; with one, R3 itself does when it has a mutant to run (`n/a`), and with no changed production file nothing does.
  - Each other one runs in empty temp dir with minimal environment, handed only values the engine resolved and checked:
    - `HOME`, rust toolchain variables, `LANG`/`LC_ALL`;
    - `PATH`: engine's absolute `PATH` entries, each resolved once to its real path, minus relative and empty entries and any whose real path is or lies under reviewed checkout;
    - `JAVA_HOME` as its real path (links resolved), never string set.
    - No program is probed while `JAVA_HOME` is set and
      - is not an absolute path (`mvn --version: not probed (JAVA_HOME is not an absolute path: <value>)`),
      - names a per-process path (starts with, or resolves under, `/proc`, `/dev/fd`, `/dev/stdin`, `/dev/stdout` or `/dev/stderr`: `not probed (JAVA_HOME names a per-process path: <value>)`),
      - or its real path is or lies under reviewed checkout (`not probed (JAVA_HOME in the reviewed checkout: <path>)`);
    - that line is what fingerprint hashes.
  - Remaining limits:
    - probed shell script (Maven's `mvn`) runs commands it calls (`uname`, `dirname`) from probe's `PATH`, outside checkout, otherwise unchecked;
    - PR code run earlier in job (install step) can plant JDK, node or a `PATH` dir outside checkout, unseen;
    - `CARGO_HOME` and `RUSTUP_HOME` reach probe as set, not resolved or checked against checkout, so PR that already changed job's environment could point them into it;
    - these jobs run PR code by design ([the fingerprint](#runtime-half)).
  - Line kept: first starting with `version`, else first;
    - then, after `; `, first JDK line (starting `Java version:`, `JVM:`, `Launcher JVM:` or `Daemon JVM:`), so the JDK's version is in a Java adapter's fingerprint: Maven's `Java version: …`; Gradle's (`gradle --version`) `Launcher JVM: …`, not its later `Daemon JVM:`.
    - Gradle limit: its output starts with dash separator line, kept as version line, so Gradle's own version is not in key.
    - Maven's probe line reads `mvn --version: Apache Maven 3.9.11 (…); Java version: 21.0.5, vendor: …, runtime: …`.
  - A refused program is named in part's `probes` (`node_modules/.bin/vitest --version: not probed (a path in the project dir, which the PR under review can change)`), never run;
  - what `node_modules` holds and project's `rust-toolchain.toml` (invisible to empty-dir probe) enter fingerprint as data (above).
  - In CI the key follows the version of the `--mutants-cmd` Stryker (its package.json's, or its own `--version`), not a run of the project's `node_modules` copy (often `(not installed)`, not the one that runs).
  - Not covered:
    - adapter file's own installs (`[run].links`), whose versions only its probed programs report;
    - for rust and python an absolute `--mutants-cmd` enters by path only.
- **Side by side.**
  - With ekit's own test command, built-in ts's five runner controls go at once after the fixture listing, each in a copy of the fixture project.
  - Python's, rust's, an adapter file's and those of a given `--test-cmd` go one after the other: their runs may write one place (a coverage file `PYTEST_ADDOPTS` asks for, a shared target dir).
- **The R3 control's tool.**
  - Runs in a throwaway repo but keeps R3's rules against reviewed checkout: tool resolving on PATH into it is refused as R3 refuses it.
  - Built-in python's and ts's two runs (weak, strong) go at once.
  - Built-in rust's two go at once when `cargo metadata`, asked in a throwaway copy of the control's project, names a `target_directory` and a `build_directory` inside that copy.
    - Else one after the other, since both build a crate of one name: a folder shared through cargo's config or environment, no plain answer, a cargo that names no `build_directory`, a given `--mutants-cmd`.
  - An adapter file's declared tool's go one after the other: both may write one place (Maven's local repository).
- **Target OS.** Part runs only on stack's target OS (plan entry's `target-os`, else adapter's); elsewhere `n/a`, named.
- **Results.**
  - Part's check: `checks.R0` in `red`'s and `mutants`' result (`half: runtime`, `part`, `ran`, `fingerprint`, `probes`, `cases`, `census`, `density`), with note of numbers, e.g.
    - `runtime half (run): fingerprint 1a2b3c4d5e6f (ran); census: 12/12 listed tests found; fixtures census: 6/6; assert density: 1 of 12 tests with no recognised assert, 8% (limit 10%); controls: 5 of 5 read right`.
  - Failed case: one `fail` entry of class `adapter-fix` naming each cause (``census `census-fixtures`: 2/3 found; missed: `tests/ctl.mini :: also passes` ``, ``control `pass` read error: 1 passed (want pass)``, ``skip idiom: `skipped` runs as skipped (none), but the adapter sees no skip marker on it``, ``R3 control `r3-weak` gave R3 n/a, 0 MISSED: … (want a MISSED mutant)``).
  - Runner control that read wrong also carries in its case `cmd` (command run, at most 300 characters) and `output` (last 20 non-blank lines, at most 2000 characters), both also written to stderr (``mech-review: R0 control `pass` read error (want pass): `<cmd>` `` then the output) for the CI job log; a passing control has neither.
  - An R3 control that read wrong carries `output` too (same bounds, same stderr: `mech-review: R0 R3 control `r3-strong` gave R3 fail, 1 MISSED (want no MISSED mutant):` then the output): each MISSED mutant as `file:line: description`, or with no MISSED mutant R3's status and note and each entry it gave.
  - The checks the part proves are then `n/a` (blocked):
    - `run` blocks R1, R2 and R4;
    - `r3` blocks R3.
  - Missing toolchain: `n/a`; case with no fixture: `unproven`; neither remembered.
  - The report job's merge combines the guard's static half and both parts into one R0 (worst status; each part under `checks.R0.parts`).
- **Windows paths in a listing**. On a Windows runner the census reads listed path with `\` separators (`tests\calc.mini`) as git's (`tests/calc.mini`), under project dir as everywhere; on Linux and macOS `\` is part of file name.
- **In the workflow.**
  - `red-first` and `mutants` (shard 0) each:
    - compute part's fingerprint (`r0 --fingerprint`; stack, project dir, base and head from run step's expressions, as workflow test checks);
    - remove `~/.cache/ekit-r0`;
    - restore it with `actions/cache/restore` under two keys, warm `ekit-r0-<part>-<fingerprint>` and this PR's own `ekit-r0-<part>-<fingerprint>-pr`;
    - pass it as `--r0`.
  - GitHub searches run's own scope first, then default branch's: PR reads its own `-pr` entry if any, else main's warm one (either is a pass of the same fingerprint).
  - After run, on miss only, `actions/cache/save` writes dir under one key:
    - warm key only on push to default branch (its step's `if:` names `github.event_name == 'push'` and default branch's ref);
    - a `pull_request` run only its own `-pr` key.
  - So a new PR whose part fingerprint matches main's reads the part `(cached)` on its first run; otherwise it runs the part once, then reuses its own pass.
  - A miss only reruns the part.
  - To match main's fingerprint PR leaves untouched what the fingerprint hashes (above);
    - for ekit's own runs: `scripts/mech_review/*.py`, `scripts/mech_review/r0_fixtures/`, version in `.claude-plugin/plugin.json`, `.ekit/r0-accepted.json`, runner's toolchain (same version lines).
  - Push run: ekit's own caller also runs on push to `main` (`push: branches: [main]`):
    - `stack` and `red-first` (its parser install too) take pushed commit as base and head (empty diff: R4 has no changed test, R1 is off for non-agent branch, run part proves main's fingerprint);
    - `guard`, `plan` (so `baseline`, `shards` and `mutants`) and `report` are skipped (they need a PR).
  - Adopter warms its cache by adding `push: branches: [<default branch>]` to its caller.
  - Only a run of the default branch's own (merged) code writes the warm entry, never a PR's.
  - Limits:
    - push run warms only the `run` part (no push run reaches `mutants`): the `r3` warm save is unreachable; each PR proves `r3` once.
    - When the part did not pass, the engine writes no pass file, so save step finds no dir: it logs warning (`Path Validation Error` / `Cache save failed`), job stays green, nothing saved.

## Co-change rules

A co-change rule: "when these paths change, at least one of those must change too" (behaviour change → changelog; new module → a list).

- Rules usually start in the `mistake-to-check` skill: it turns an agent mistake that passes its filter into a rule with its two cases, and says when to promote or remove one.
- File: `.ekit/co-change.toml`, read from the **base** branch (like the adapter file):
  - a PR is judged by the rules it starts from, never by rules it writes;
  - a rule a PR adds judges the PRs after it.

```toml
format = 1

[[rule]]
id = "behaviour-docs"
trigger = ["scripts/mech_review/**"]
require = ["CHANGELOG.md", "docs/mech-review-ci.md"]
reason = "a behaviour change updates the changelog's Unreleased section and the CI doc"
incident = "#76"
flagged = ["scripts/mech_review/r2.py"]                   # a PR the rule must flag
control = ["scripts/mech_review/r2.py", "CHANGELOG.md"]   # a PR it must leave alone
# severity = "confirm"   # the default; "fail" once promoted
```

Top level: `format` (required, `1`), `rule` (array of tables; may be empty or absent). Per `[[rule]]`:

- `id` (required): letters, digits, `_`, `-`, `.`; unique.
- `trigger`, `require` (required): at least one glob each. A changed path matching `trigger` fires the rule; any changed path matching `require` satisfies it.
- `reason` (required): why the rule exists; the entry quotes it.
- `incident` (required): the mistake's commit sha (7 to 40 hex digits) or PR `#N`.
- `severity`: `confirm` (default; listed, never blocking) or `fail` (promoted; fails the check).
- `flagged`, `control`: proof cases, each the paths (at least one; repo paths, `/`-separated) of one PR the rule must flag / leave alone. Optional in the format; [R0](#r0-adapter-proof) fails a rule lacking one, R2 a new rule lacking one (Guards).

Globs: repo-root paths, `**` any depth, `*` one segment, `?` one character (as `protected-paths`). Changed paths: both sides of each change over `merge-base..head` (rename: old and new; delete: old).

Broken rule (a changed path matches `trigger`, none matches `require`) → one R2 entry: `agent-fixable`, the rule's severity, file `.ekit/co-change.toml`, line 0, problem ``co-change rule `behaviour-docs`: `scripts/mech_review/r2.py` and 2 more changed, and none of `CHANGELOG.md`, `docs/mech-review-ci.md` did: <reason>``; hint: required paths and incident.

Entry id from the rule id: stable across heads (waivers keep applying). A `confirm` rule never makes the summary `fail`.

- No file: no rules, no `tomllib` needed.
- Unreadable, not TOML or invalid (unknown key, missing required key, glob not text, empty list, duplicate `id`) → usage error (exit 2, nothing on stdout) naming the field, as for an adapter file: ``co-change rule file .ekit/co-change.toml at 1a2b3c4d5e6f: rule[1].trigger[0]: want a glob, a non-empty string``. Python < 3.11 (no `tomllib`) with the file → that usage error, named.
- `r2` and `all` run the rules (`guard` job).
- ekit's own file, [`.ekit/co-change.toml`](../.ekit/co-change.toml): three `confirm` rules, one per doc a change under `scripts/` updates (`require` is any-of):
  - `behaviour-changelog` (`CHANGELOG.md`), `behaviour-status-line` (`docs/testing-standard.md`), `behaviour-ci-doc` (`docs/mech-review-ci.md`); a PR updating two gets the third's entry.
  - The testing standard's status: one item per line; a PR adds its item at the end or edits its own; `union` merge (`.gitattributes`) spares open PRs conflicts.
  - The rule reads the whole doc: leaving the status alone keeps the entry.

**Proof cases**. [R0's static half](#r0-adapter-proof) runs both cases of every rule in the **head**'s rule file (R0's adapter file stays the base's), each as one PR in a throwaway repo built in git's index (never as files): paths seeded on base, changed on head.

- `flagged` must give the rule's entry, `control` none; else one R0 `fail` entry, `agent-fixable`, naming the rule and each cause:
  - ``co-change rule `x` fails its proof: no `control` case``, ``… `flagged` case (`README.md`) gave no entry (want the rule's entry)``, ``… `control` case (`src/a.py`) gave the rule's entry (want none)``, or a case git does not build as given (a `..` segment, a path that is a folder of another).
- It blocks no check.
- R0's note adds `co-change rules: 2 of 3 proved; failed: x`; `checks.R0["co-change"]` lists each case.
- Head file that does not read → rules `unproven` (R0's note names the error; R2's guard gives the entry).
- No file or no rule: nothing in R0.

**Guards**. When the range (`merge-base..head`) changes `.ekit/co-change.toml`, R2 gives one entry on the rule file per finding:

| The change | Entry |
|---|---|
| Head file does not read (any load error above, also python < 3.11) | `fail`, `agent-fixable`: ``the co-change rule file this range writes does not read: <the error>``; not a usage error (the PR wrote it) |
| New rule (`id` not in the merge base's file) whose `incident` resolves to no commit or PR | `fail`, `agent-fixable`. Resolves: a sha naming a commit the head reaches; `#N` in the message of a commit the head reaches (merge and squash commits name their PR). Git only, no network: anything else resolves to nothing |
| New rule without both cases | `fail`, `agent-fixable`: ``new co-change rule `x` has no `control` case`` |
| Rule firing in the range (the base's rule, as R2 applies it) that the range weakens or removes, vs the merge base's version | `fail`, `needs-human`: ``co-change rule `x` fires in this range, and this range weakens it (severity fail -> confirm; trigger loses `lib/**`; require gains `docs/**`)`` or ``… removes it``. Weaker: lower severity, a `trigger` glob gone, a `require` glob added (as text, whatever they match). Renamed `id` or deleted file = removed. Weaken in a PR of its own, where the rule does not fire |

No entry: adding a rule with its cases and a resolving incident, promoting to `fail`, adding a trigger glob, removing a require glob, editing an existing rule's `reason`, `incident` or cases; weakening or removing where the rule does not fire.

A rule the base adds after the merge base is not one the PR removed. Merge-base file that does not read: usage error, as at the base.
