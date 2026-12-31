# Reference

The details behind the [README](../README.md): machine setup per OS, the entry command, the verify workflow, each hook
and each script. New here? Start with [getting started](getting-started.md).

- [Setup per OS](#setup-per-os)
- [The entry command](#the-entry-command)
- [Agents other than Claude Code](#agents-other-than-claude-code)
- [Verify workflow (every agent)](#verify-workflow-every-agent)
- [Hooks (Claude Code)](#hooks-claude-code)
- [Scripts](#scripts)

## Setup per OS

The plugin needs Python 3.9 or newer (3.11+ to add a language: [adding a language](adding-a-language.md#before-you-start); standard library only) and Git, on macOS, Windows or Linux. No bash and no WSL:
each hook starts the first of `python3`, `py -3` and `python` that is 3.9+, in whichever shell Claude Code gives it,
and one message names what is missing when none is.

**macOS**

| Need | Install | Check |
|---|---|---|
| Python 3.9+ | `brew install python` (or python.org) | `python3 --version` |
| Git | `xcode-select --install` (or `brew install git`) | `git --version` |
| Hook shell | `sh`, built in | nothing to do |
| Optional tools preflight names | `brew install jq ripgrep gh` | `python3 -I <kit>/scripts/preflight.py` |

**Windows**

| Need | Install | Check |
|---|---|---|
| Python 3.9+ | `winget install Python.Python.3.13` (or python.org: it adds `py`) | `py -3 --version` |
| Git | `winget install Git.Git` (Git for Windows; its Git Bash is optional) | `git --version` |
| Hook shell | Git Bash when installed, else PowerShell: both work | nothing to do |
| Optional tools preflight names | `winget install jqlang.jq BurntSushi.ripgrep.MSVC GitHub.cli` | `py -3 -I <kit>/scripts/preflight.py` |

The Microsoft Store's `python3` stub, when it is all there is, fails the version check and the launcher moves on to
`py -3`, then `python`. WSL works too, as Linux.

**Linux** (`apt` on Debian and Ubuntu; `dnf` on Fedora and RHEL; other distributions: their package manager)

| Need | Install | Check |
|---|---|---|
| Python 3.9+ | `sudo apt install python3` / `sudo dnf install python3` | `python3 --version` |
| Git | `sudo apt install git` / `sudo dnf install git` | `git --version` |
| Hook shell | `sh`, built in | nothing to do |
| Optional tools preflight names | `sudo apt install jq ripgrep gh` / `sudo dnf install jq ripgrep gh` | `python3 -I <kit>/scripts/preflight.py` |

`<kit>` is the plugin's folder: the folder above `scripts/` in the `[ekit] Entry command:` line at session start. That line names the one command every kit tool runs through (`<entry command> <tool> [args]`, with the Python and the kit's path filled in); a tool that refuses or fails ends with an `[ekit] Next:` line. Preflight prints the OS,
then one line per missing tool with this OS's install command. Scenarios written as `run.py` (taste-it's default) need only that Python; a `run.sh` needs bash
(Git Bash on Windows) and a `run.ps1` PowerShell, and reads `NOT-RUN … (env)` on a machine without it.

## The entry command

Every kit tool runs through one command, `scripts/ekit.py <tool> [args]`. In Claude Code the session-start hook prints
it whole, with the Python it found and the kit's path filled in:

```
[ekit] Entry command: python3 -I <kit>/scripts/ekit.py
```

- Run with no words, it lists the tools: `ci-local`, `mech-comment`, `mech-head`, `mech-rerun`, `mech-review`,
  `mech-summary`, `orch-status`, `preflight`, `r3-local`, `rounds`, `scenarios`, `task-verify`, `verified-commit`,
  `report` and `rule-line`.
- `<entry command> report --repo <checkout>` prints the finish report's lines, ready to paste.
- A tool that refuses or fails ends with one `[ekit] Next:` line: what to do now.
- Calling a script directly (`python3 -I <kit>/scripts/<tool>.py`) works as before.

An agent without ekit's hooks (Codex, Copilot, skills copied into a repo) has no such line. Each skill that runs a kit
tool carries an `entry.md` that says how to find the command then: the plugin's own `scripts/ekit.py`, else the clone at
`~/.ekit` (next section).

## Agents other than Claude Code

Verification is the same in every agent: one CLI, `scripts/task-verify.py` ([Verify workflow](#verify-workflow-every-agent)). The Claude Code hooks (preflight, failure hints, the orchestrate finish gate) are extras on top of it. Elsewhere the skills and scripts use `~/.ekit`, cloned once:

```bash
git clone --depth 1 https://github.com/EricleungDK/ekit ~/.ekit
```

Optional stop hook for **GitHub Copilot CLI**: copy [`hooks/copilot/ekit.json`](../hooks/copilot/ekit.json) to `~/.copilot/hooks/` (every repo) or to a repo's `.github/hooks/`. On Copilot's `agentStop` it runs `task-verify.py finish --hook` from `~/.ekit`; when the verify commands are not green it blocks the stop once, and Copilot runs another turn with the reason as its prompt. Copilot's stop payload carries no last message, so every stop counts as a done claim; the stop right after a block passes. Codex and Cursor get no hook file: their stop hooks are not confirmed here against their docs. In those agents a "done" in chat is not blocked, but the pre-push hook and CI still block unverified work.

`orchestrate-agent` and `taste-it` hand work to subagents, so they need a harness that has them (Claude Code does); the other skills are harness-neutral.

## Verify workflow (every agent)

One workflow for Claude Code, Codex, Copilot, Cursor, or a person at a shell. All the logic is in `task-verify.py`; every gate just calls it. `<py>` is `python3` (Windows: `py -3`), and `<kit>` is the plugin folder or `~/.ekit`:

```bash
<py> <kit>/scripts/task-verify.py declare -- 'python3 -m pytest'   # name the check, before the work
<py> <kit>/scripts/task-verify.py run -- 'python3 -m pytest'       # run it; the result is recorded for these exact files
<py> <kit>/scripts/task-verify.py finish                            # before saying done: exit 0, or what is still red
```

- **Declared per branch**: the commands belong to the branch you have checked out, in the repo's git dir, so every agent, shell and worktree of that branch sees the same list. You need no session id. On a detached HEAD they belong to that worktree, and a branch you create from it starts empty, so declare again there. In Claude Code, session start declares each stack's build, lint and test commands for the branch.
- **Passes per tree**: a pass counts for the files it ran on, in every checkout that holds the same files. Editing a file makes it stale; committing does not. When the last run on your files failed, the command is not green, whatever passed on other files.
- **Linked worktrees**: a linked worktree (`git worktree add`) needs a run on its own files. The main checkout can also rest on a pass in a linked worktree, as an orchestrator does with its units, while that worktree is unchanged. The line then reads `passed in the worktree <path>, unchanged since`, not `passed on these files`.
- **Gates**: `finish` before a done report; Claude Code's orchestrate Stop hook and Copilot's optional stop hook ask the same question; the pre-push hook below; CI (mech-review) on the PR.
- From older ekit: commands declared under a session id are not read. Declare them again on the branch. `--session` is accepted and ignored.

**Pre-push hook** (opt-in, per repo): from the repo, run

```bash
<py> <kit>/scripts/task-verify.py install-pre-push
```

After that, `git push` runs `task-verify.py check` first and refuses the push while a verify command of the branch is not green on the files as they are. `git push --no-verify` skips it once. Running the command again updates ekit's own hook. A `pre-push` hook ekit did not write is never replaced: the command stops and prints the one line to add to that hook.

With the entry command, the same three steps are `<entry command> task-verify declare -- '<command>'`, `... run -- '<command>'`
and `... finish`.

## Hooks (Claude Code)

| Hook | Does |
|---|---|
| `SessionStart` | Preflight warnings (missing tools, sandbox limits) + six working rules into context (three guardrails, and when to load the orchestrate-agent, taste-it and finish skills); prints the scenario runner path. In a repo with a stack plan, the drift check at HEAD (git only): each manifest no stack covers and each planned, retiring or vanished stack's message; nothing when clean. |
| `UserPromptSubmit` | Prompt starts with `/ekit:orchestrate-agent` → arms the finish gate for the session. |
| `PreToolUse` (matcher `Bash`) | The push gate ([below](#push-gate)): a command that pushes or merges a pull request is refused while the checkout it runs in has an open mistake, or a command of its `.ekit/pre-push.toml` that has not passed on the files at HEAD. Every other command passes at once. |
| `PostToolUse` (matcher `Skill`) | The main agent loaded `orchestrate-agent` (or `ekit:orchestrate-agent`) through the Skill tool → arms the finish gate for the session, as the typed command does. A subagent's call (its payload carries `agent_id`) and a failed load never arm. |
| `PostToolUseFailure` | Known Bash failure signatures (sandbox, port in use, missing tool, red test) → one line with the check that settles it. |
| `Stop` | Orchestrate sessions only. If the files changed since the session started, the stop is blocked once per set of file contents, asking for the finish report (`## Finish: done` or `## Finish: blocked`) as the last message; in repos with `.ekit/scenarios/`, on each stop until the scenarios pass for the current files. A `## Finish: done` report is taken only when `task-verify.py finish` would allow it: every verify command of the branch passed on the current files (declared with `task-verify.py declare`; the main checkout can also rest on a pass in a linked worktree: [which runs count](#verify-workflow-every-agent)), the whole job's full-suite command among them; a branch with none declared is not done. `## Finish: blocked` needs neither. The stop that directly follows a block is let through, so a session cannot loop on the gate, with one exception: a `## Finish: done` report given again is checked again, and blocked while a check is red. `## Finish: blocked` always gets out. Committing does not invalidate a pass. Subagents are not gated, and a stop while a subagent is still running is a wait for its report: it passes and asks nothing. |

Outside orchestrate sessions the Stop gate is silent: the skills still apply, and `finish`, the pre-push hook and CI still gate. Tasks are not gated one by one: there is no task hook.

### Push gate

`scripts/push-gate.py` runs before each Bash command. It acts on a command that pushes (`git push`, also as `git -C <dir> push`, after `&&`, `||`, `;`, `|` or a line break, behind `NAME=value` words and wrappers such as `env`, `timeout`, `nice` and `sudo`, inside a `bash -c '...'` string, across a `\`-newline) or merges a pull request (`gh pr merge`, `gh api -X PUT .../pulls/<n>/merge`). A heredoc's body is data, not a command. It judges the checkout the command runs in: the session's folder, moved by `cd <dir>` and `git -C <dir>`. Every other command passes at once, with no git call.

It refuses the command (exit 2: Claude Code shows the reason to the agent and does not run it) while that checkout has:

- an open mistake: a `Mistake:` entry of the mistake log (`.ekit/mistakes/`), new on the branch, that no mistake-to-check result committed at HEAD cites. This is the question `ekit mech-head --pre-push` asks, now asked of every push, with or without an orchestrator. A result not committed closes nothing. A `Mistake:` entry that a merge on HEAD's first-parent chain since the merge-base brought in through another parent (main's entries, through a merge of main) is main's, however stale `origin/main` is here; one only the merge result holds, or one not committed yet, is the branch's. No ref, local or remote, is read to decide it.
- a command of `.ekit/pre-push.toml`, as HEAD holds it, that has no passing `task-verify run` on the files at HEAD (HEAD's tree; a pass of a command declared with `task-verify covers` counts for it). A run on files HEAD does not hold, uncommitted ones too, does not count; nor does a pass on files that were not committed yet when it ran, once a commit holds them (a command such as R2 judges the commit, not the files): run it again on the commit. A file that does not read is a refusal too, saying what is wrong. With no file there is nothing to run.

The message names each one and ends with one `[ekit] Next:` line: run the mistake-to-check skill on each open mistake and record each result with `<entry command> rule-line --repo <checkout> --round <sha> '<result>'`; run each command with `<entry command> task-verify --repo <checkout> run -- '<command>'`; commit; push again.

Known limit: a push of the default branch itself reads no entry as new (its merge-base is HEAD), so a `Mistake:` committed on `main` and pushed from there is not refused.

It fails open: outside a git checkout, in a folder that does not exist, with no mistake log and no file, the command passes. An error of the kit itself lets the command through with one line on stderr, never a traceback that would stop every push. Copilot CLI gets no such hook: its pre-tool hook is not confirmed here against its docs.

`.ekit/pre-push.toml`, committed in the repo:

```toml
format = 1

[[command]]
run = "bash tests/mech-modules.test.sh"   # a shell command, run from the repo top
why = "dd021dec: a module imported inside a function"   # the mistake it catches before a push: incident sha or #N
```

Each `[[command]]` has exactly `run` and `why`, both text; no other key is read. Python 3.11+ reads it as TOML; on 3.9 and 3.10 the gate reads this shape only: `key = value` lines (a whole number, a `"basic"` or `'literal'` one-line string), `[[command]]` headers and `#` comments. Put a command here only when it is cheap (a few minutes) and catches a mistake that was pushed before: mistake-to-check adds one for a repeat that an after-push check caught.

## Scripts

Each row with a tool name in the [entry command](#the-entry-command)'s list also runs as `<entry command> <tool> [args]`.

| Script | Does |
|---|---|
| `scripts/mech-review.py` | Review engine: `r2`, `red`, `all`, `baseline`, `mutants`, `merge`, `plan`, `doctor`, `resolve`, `r0`, `drift`, `parser-install`. Contract JSON; exit 0 pass / 1 fail / 2 usage. `--help` for flags. |
| `scripts/scenarios.py` | Scenario runner: `run [ID] [--by WHO]`, `check`, `can-fail REF`, `seeded ID`, `tree-hash`. Each scenario has one run file: `run.py` (this Python), `run.sh` (bash) or `run.ps1` (PowerShell). Files a scenario saves to `$EKIT_ARTIFACT_DIR` (screenshots) are kept beside its transcript. A `- feature: <name>` line in SCENARIO.md marks a seeded scenario: a full `run` and a fresh `check` end with `N of M features working`; `seeded ID` reads one that already passes `CHECKS NOTHING YET`. A full `run` that passes is recorded for its tree: `check` is green on any recorded full pass for the files as they are (local CI's scenarios step included) and names that run. |
| `scripts/task-verify.py` | The verify workflow, the same in every agent. `declare -- CMD`: makes CMD a verify command of the branch. `covers COVERED -- CMD`: a pass of CMD counts for the branch's command COVERED too (CMD runs a superset of it). `run -- CMD`: runs it and records the result for the current files: a pass stays good for the tree it ran on. `check`: did each verify command pass on these files, or, for the main checkout, in a linked worktree that has not changed since (exit 0 / 1 / 4 none declared). `finish`: the finish gate's done checks (scenarios, then `check`), run before a done report; `finish --hook`: the same check as an agent's stop hook. `install-pre-push`: a git pre-push hook running `check`. |
| `scripts/mech-comment.py` | Merges job results, applies waivers, renders and posts the PR comment. Exit 0 pass / 1 fail / 3 API error / 4 no result. |
| `scripts/r3-local.py` | The workflow's R3 jobs locally, pinned as CI: `--base REF --stack S` plus the caller's inputs. Prints the merged R3. Exit 0 / 1 fail or unconfirmed survivor / 2 setup or usage. |
| `scripts/mutant-count.py` | The mutants R3 tests in a Python change, counted before the push without running any (#352): `--base REF` plus R3's `--test-paths`, `--project-dir` and `--max-mutants N` (defaults the workflow's, as `r3-local.py`'s: `tests/**`, 40). Its venv with R3's pinned mutmut is set up once in `--env-dir` (default `~/.cache/ekit/mutant-count`). Exit 0 / 1 over the cap / 2 git, setup, a file mutmut cannot read, usage or any other error. |
| `scripts/mech-summary.py` | `<run-id \| PR>`: a mech-review run's artifacts in a few lines (checks, shard notes, fail entries by file). `--dir` for downloaded artifacts. |
| `scripts/orch-status.py` | `<worktree>...`: commits ahead of the pushed branch, dirty files, live test/mutation processes, CI counts. |
| `scripts/rounds.py` | `--repo DIR --base REF [--head REF] [--source review\|taste\|ci] [--mech ID]... [--finding KEY]...`: before a fix round, `continue`, `redesign` or `stop` from the `round:`, `mech:` and `finding:` body lines in base..head; evidence lines on stderr, and with `continue` a last line that names the keys to send. Exit 0 / 2 usage, no commit, no shared history, or an empty range. |
| `scripts/verified-commit.py` | `[--allow-behind] [--expect SHA] RESULT WORKTREE`: the mech-review result's head is the review request's head (`--expect`), the worktree's head and the tip of the branch a push updates, when it is pushed. Exit 0 same commit / 1 another commit (both named) / 2 no answer (reason given). |
| `scripts/mech-rerun.py` | `--pr N`: re-runs the PR head's finished `mech-review report` job, so a waiver comment takes effect (the `mech-waive` workflow). Exit 0 / 2 usage / 3 API error. |
| `scripts/ekit.py` | The entry command: `<tool> [args]` runs a kit tool in its own process, with the tool's output and exit code. `report [--repo DIR]`: the finish report's lines. `rule-line [--repo DIR] [--mistake TEXT] [--evidence TEXT] [--round SHA]... [--second-example ENTRY] LINE`: writes a mistake-to-check result or round line as an entry file of the mistake log (`.ekit/mistakes/`), for the agent to commit; `report` prints the entries new on the branch, then an `Open mistake:` line per `Mistake:` entry no result cites and an `Extra after review:` line per commit after the first review that says nothing it fixes, and exits 1 while a fix-round commit (`round:`/`mech:` body line) is in no entry's `rounds`. `--second-example ENTRY` cites a past entry `--seen` lists (never the entry of the line's own round); a `Rule added:` or `Made impossible:` line citing it writes `resolved_by` into it. `rule-line [--repo DIR] --seen`: lists the log's past mistakes not yet resolved (each unresolved `No check:` entry, each `Mistake:` entry no result cites). |
| `scripts/mech-head.py` | `--repo WORKTREE --base BASE --head SHA [--pre-push | --pushed]`: the mech checks for the head a review request names, with the stack flags read from the repo's mech-review caller; refused for any other commit, and with `--pre-push` or `--pushed` while a `Mistake:` is open. With `--pushed` a branch that is not pushed is refused. A pass with `--pre-push` ends with the push command for the checked commit, or says why there is none. A call with neither flag notes the branch's first verified head, for `report`'s `Extra after review:` lines. Exit 0 verified, no fail entry / 1 verified, a fail entry / 2 no result / 3 refused / 4 cannot tell. |
| `scripts/ci-local.py` | ekit's development only: what CI runs on ekit's own PRs, on this machine (`--base REF`, `--step mech\|suite\|r3\|scenarios`). See [development](development.md). |
