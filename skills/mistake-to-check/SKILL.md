---
name: mistake-to-check
description: Turn one agent mistake into a mechanical check, or one line saying why none. Use when an agent mistake should become a check (failure-triage, the review relay and finish hand each one over; so can retro and mine-habits), and to promote or remove a rule it made.
---

One **mistake** in, one result out: the **change** that makes a machine catch it next time (something that runs, not an agent-docs rule), or one `No check:` line saying why none.

`ekit` below is the kit's entry command, copied whole from the `[ekit] Entry command:` session line; no such line → [entry.md](entry.md) says what it is. A tool that refuses or fails ends with an `[ekit] Next:` line: do what it says.

## Input

- **The mistake**, one line: what the agent did, and the rule or expectation it broke.
- **Its evidence**: the failing run (CI run, check entry, transcript) and the commit or PR carrying the mistake. Find missing parts with `git log`, `gh`. The incident a rule names may be the fix commit's sha on the work branch, or `#N` once a PR exists: a mistake caught before any PR still gets its check.

**From ekit's own skills**: failure-triage, the orchestrator's review relay and finish each hand over an agent's mistake they meet (the agent self-invokes). No retro run is needed.

**From `retro`** (optional): The owner's `retro` skill (outside this kit) finds a run's mistakes and hands them here one at a time: mistake line, evidence, a second example when known. Run once per mistake; give retro back that mistake's result line (step 4).

**From `mine-habits`**: a correction the user made in two or more time slices of past sessions, one a machine can decide. Its sessions are the evidence and the second example.

## 1. Filter

Answer each yes, writing the answer down, or stop at the first no with `No check: <mistake>: <the question>: <why>`.

1. **Decidable**: a machine says yes or no from files, the diff or an exit code, with no judgment.
2. **A class**: first run `ekit rule-line --repo <checkout> --seen`: it lists the mistake log's past mistakes not yet resolved (each `No check:` entry, whatever stopped it, and each `Mistake:` round line no result cites), those merged to the default branch too. One of the same mistake, by your judgment, is the second example: the mistake goes on to step 2's routes, and its result cites that entry (step 4). The entry of this mistake's own round (its `Mistake:` line) is not its second example. None: name a second, different example of the same mistake (another PR, file, run). None → an **instance**: the test that fixed it guards it.
3. **Visible at check time**: what the check reads (diff, repo at head, a command's exit code) shows the mistake when it runs. Shows only on another machine (local ≠ CI, an OS the local run lacks) → step 2's environment row.
4. **Worth its upkeep**: a repeat (CI round trips, owner's time) costs more than the check (false positives, two cases, edits as code moves). A repeat from question 2 that an existing check caught only after the push (a CI job, R2/R3/R4 in CI, review): yes, its round trips are the cost; the change moves that check before the push (step 2, **Before the push**).

## 2. Remove the possibility, then route

First make the mistake impossible, so no rule is needed: derive the list from the directory instead of keeping it by hand (#82), generate the file, one command in place of a recipe. If that works, it is the change: route no further.

**Before the push**: a repeat (question 2) that an existing check catches only after the push (CI, review). That check is the rule: add its command to the repo's `.ekit/pre-push.toml` (`format = 1` once, at the top of a new file); the push gate refuses a push until each command has a passing `ekit task-verify run` on the files at HEAD.

```toml
[[command]]
run = "<the check's command, run from the repo top>"
why = "<the mistake it catches before a push: incident sha or #N>"
```

Red-first: in a scratch worktree at the incident's head (`git worktree add <tmp> <incident>`), `ekit task-verify --repo <tmp> run -- '<the command>'` exits non-zero, so the gate refuses that push; at the fix it passes. Result: `Rule added: <id> (.ekit/pre-push.toml), from <incident>`. A check that cannot run before the push (CI's machine or secrets, the owner's review) → `No check: <mistake>: worth its upkeep: <why it cannot move before the push>`.

Else route by what the mistake is about:

| The mistake is about | Where the check lives |
|---|---|
| The code (a banned call, an assumption about the developer machine's OS) | The stack's own linter, as a configured rule |
| The diff (one path changed, another should have) | A co-change rule with its two proof cases |
| The process (wrong commit verified, pushed before review) | One of ekit's gates or command exit codes, with a red-first test |
| The environment (local differs from CI) | No rule: an environment fix |

### The code: a linter rule

Configure the stack's linter: ruff (`[tool.ruff.lint.flake8-tidy-imports.banned-api]`, or select the rule), ESLint (`no-restricted-syntax`, `no-restricted-imports`), clippy (`disallowed-methods` in `clippy.toml`). A comment beside the setting names the incident (sha or `#N`). Two cases in the repo's suite: a snippet the linter must flag, one it must pass. The rule starts at the linter's warning level where CI shows warnings without failing; promoted → error. Every code rule goes to the linter (ekit has no pattern engine).

### The diff: a co-change rule

Add one `[[rule]]` to `.ekit/co-change.toml` (`format = 1` once, at the top of a new file):

```toml
[[rule]]
id = "<what must change together>"
trigger = ["<glob of the path that changed>"]
require = ["<glob of a path that should have changed with it>"]
reason = "<the rule, as the agent docs state it>"
incident = "<the mistake's commit or its fix commit (sha, on the work branch too), or #N of the PR>"
flagged = ["<a path the incident changed>"]
control = ["<a path the incident changed>", "<a path require matches>"]
```

Leave `severity` out: a new rule is `confirm` (listed, never blocking). Commit, then prove it (`<base>`: commit before the rule's; `<stack>`: the repo's, `python`, `rust` or `ts`): `ekit mech-review r0 --repo . --base <base> --head HEAD --stack <stack>` shows `<id>:flagged` and `<id>:control` as `pass` under `checks.R0["co-change"]`; `ekit mech-review r2 --repo . --base <base> --head HEAD --stack <stack>` (plus `--test-paths` as the repo's CI does) gives no entry on `.ekit/co-change.toml` (incident resolves, both cases present). A case reading wrong → fix the globs or the case until both pass.

### The process: a gate

The check is one of ekit's gates: a hook, or a script whose exit code a skill step stops on. E.g. wrong commit verified → `scripts/verified-commit.py` (#81) exits 1 when a mech-review result's head is not the worktree's head or pushed tip; `ekit mech-head` runs it for the orchestrate-agent review relay, before review and before a push. In ekit's repo, red-first: a `tests/py/` test calling it in-process, failing on the base; then the code; then the skill step running it. Other repos: the gate belongs to ekit, so the change is an issue on `EricleungDK/ekit` with the mistake, its evidence and the exit code that would have caught it.

### The environment: no rule

The failure lives in a machine, invisible to diff rules. The change is the environment fix: the one command running what CI runs (`scripts/ci-local.py` for ekit's own work), a setup script, a pinned tool version, or a CI job on the missing OS (ekit's `hooks-macos`). Fix already exists → `No check: <mistake>: environment: <the fix that covers it>`; for a repeat, only when that fix runs before every push: one the agent can skip (`ci-local.py`) goes into `.ekit/pre-push.toml` (**Before the push**).

## 3. Life of a rule

The orchestrator adds, promotes and removes rules on its own: no owner approval per rule, no cap on their number. Each is a line in the finish report.

- **Add**: steps 1 and 2; starts at `confirm` (or the linter's warning).
- **Promote**: when the rule has fired on real PRs and every firing was the mistake, set `severity = "fail"` (or the linter's error); name those PRs in the commit message.
- **Remove a misfiring rule**: a misfire is an entry on a PR that did not make the mistake. Remove a rule that keeps misfiring, or narrow its `trigger` to leave the misfired paths out; name the misfired PRs in the commit message.
- **Neither in the PR where the rule fires.** Promotion and removal each go in a PR of their own, where the rule does not fire. Rules are read at the base, so the firing PR is judged by the rule as it was; R2 fails a weakening or removal of a rule that fires in the same range (`needs-human`). The firing PR fixes the mistake, or for a misfire names the removal PR; a `fail` that misfires holds it until the removal lands on the base.

## 4. Result

One result per mistake: its change and its proof (linter's two cases, co-change rule's R0 and R2 runs, gate's red-first test), committed on the work branch in commits of their own (a promotion or a removal: in a PR of its own, step 3), plus one line for the caller, retro and the finish report:

- `Rule added: <id> (<where it lives>), from <incident>`
- `Rule promoted: <id> to fail, after <the PRs it fired on>`
- `Rule removed: <id>, misfired on <the PRs>`
- `Made impossible: <mistake>: <the change>`
- `Environment fix: <mistake>: <the change>`
- `No check: <mistake>: <the question or route that stopped it>: <why>`

Record every result line, each of the six, with `ekit rule-line --repo <checkout> '<the line>'`, `<checkout>` the work whose finish report carries it; add `--evidence '<the failing run>'`, a `--round <sha>` for each fix-round commit it covers, and `--second-example <the path --seen printed>` when question 2 matched a past entry (a `No check:` line for it names why the check cannot move before the push); a `Rule added:` or `Made impossible:` line writes `resolved_by` into that entry: commit both files. It writes one entry file under `.ekit/mistakes/` (the mistake log); commit that file on the work branch. `ekit report --repo <checkout>` prints every entry new on the branch.

## Worked examples (the #74–#77 run)

| Mistake | Result |
|---|---|
| A test relied on `RecursionError` at deep nesting | `No check`: an instance |
| A report verified one commit and a later one was pushed | Process: the `verified-commit.py` gate (#81) |
| A new engine module was left out of the layering test's list | Made impossible: the list is derived from the package directory (#82) |
| A behaviour change left the changelog and the two docs alone | Diff: the co-change rules `behaviour-changelog`, `behaviour-status-line` and `behaviour-ci-doc`, one per doc (#86) |
| Tests failed on macOS only | Environment: no rule; macOS CI (`hooks-macos`) is the check |
