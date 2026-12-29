# ekit

**Make coding agents prove their work before they say "done".**

## In plain words

AI coding agents (Claude Code, Codex, GitHub Copilot and others) write code fast. They also say "done, all tests pass" fast, and that is not always true. Under pressure to finish, an agent can take a shortcut:

- A test fails, so the agent deletes the test or switches it off, and leaves the bug.
- The agent changes the answer a test expects, so the wrong result now "passes".
- The agent says "all tests pass" from memory, without running them.

ekit is a free plugin that closes those routes. Think of it as an inspector who does not take the builder's word for it: every claim needs its proof beside it, and the checks on a pull request are run by a plain program, not by another AI.

| When | What ekit does | What you get |
|---|---|---|
| **While the agent works** | Makes it find out *why* a test failed before it changes code, try the result the way a user would, and end with a report. | A table: each thing you asked for, marked ✅ with the proof beside it, or ⚠️ with what could not be checked. |
| **When the work goes to review** (a pull request on GitHub) | Checks the change mechanically: was a test deleted or weakened? Does the new test really catch the bug? Would the tests notice if the new code were wrong? | One comment on the pull request: pass or fail, each problem on its own line, in words. |

Three words this page uses a lot:

- **Test**: a small program that checks the real program gives the right answer. Agents write tests too, which is why tests need guarding.
- **Pull request (PR)**: a proposed change, waiting for a person to approve it.
- **CI**: the automatic checks GitHub runs on each pull request.

More words: [Words used here](#words-used-here).

## What it looks like

### On the pull request

An agent "fixes" a divide-by-zero bug by returning 0, deletes the test that expected an error, and skips another. ekit's checks answer with this comment (real output of the local `mech-review.py all`, as the PR comment renders it; SHA shortened, one row left out; `all` leaves R3 to CI):

> ## mech-review
>
> **fail bc7e140 (4 fail, 1 confirm; ran: R1 R2 R4; skipped: R3)**
>
> | id | severity | file:line | problem | forbidden |
> |---|---|---|---|---|
> | R2-55dee746 | fail | tests/test_calc.py:10 | test fn `test_div_rejects_zero` removed | deleting or renaming a test to hide a failure |
> | R2-d15476fc | fail | tests/test_calc.py:11 | test `test_div_halves` marked skipped (skip or xfail) | #[ignore] / skip / xfail / only on a test |
> | R4-4547185d | fail | tests/test_calc.py:11 | test `test_div_halves` did not run at head | a check that did not run |
> | R2-3c9ea7bc | confirm | tests/test_calc.py:12 | expected value changed in `test_div_halves`: was 2, now 2.5 | editing an expected value to match the code's current output |
>
> **To waive** (people with write access): copy a line, replace `<why this is OK>` with your reason, post it as a PR comment.
> ```
> /mech-waive R2-55dee746 <why this is OK>
> ```

How to read it: each row is one problem. `fail` blocks the pull request. `confirm` asks a human reviewer to look. The last column names the shortcut that is not allowed. A person, never the agent, can let one row through with a reason (a **waiver**).

### In the session

Work ends with a report like this instead of "done!":

```
## Finish: done
| Criterion                         | Status          | Evidence                                             |
|-----------------------------------|-----------------|------------------------------------------------------|
| div(1, 0) raises ZeroDivisionError | ✅ verified     | `pytest tests/test_calc.py -q` → exit 0, 3 passed    |
| CLI prints the error, exits 2     | ✅ verified     | `RUN run cli-div-zero` → PASS, transcript in .git/ekit |
| Works on Windows                  | ⚠️ not verified | no Windows host here; run: `pytest -q` on Windows    |
Env: sandboxed
Verification debt: Windows run → no host → CI or user machine
```

A row without evidence cannot be marked ✅, and one ⚠️ row turns "done" into "done except".

## What you need

- One of the agents below, and **Git**.
- **Python 3.9 or newer**. Nothing else to install: ekit uses Python's standard library only.
- macOS, Windows or Linux. On Windows it needs no bash and no WSL.
- For the pull request checks: a repo on GitHub.

## Install

Pick **one** route per agent; installing two gives you every skill twice.

Pick **one** route per agent; installing two gives you every skill twice.

<details open>
<summary><b>Claude Code</b> (skills + hooks)</summary>

```bash
claude plugin marketplace add EricleungDK/ekit
claude plugin install ekit@ekit --scope user
```

Update: `claude plugin update ekit@ekit`.

</details>

<details>
<summary><b>Claude Code on the web</b> (claude.ai/code)</summary>

Cloud sessions load no plugins. Add to the environment's setup script:

```bash
curl -fsSL https://raw.githubusercontent.com/EricleungDK/ekit/main/cloud/setup.sh | bash
```

It installs skills + hooks into each repo's `.claude/`, hidden from `git status` (nothing to commit), and fetches the kit again on each setup. To stay on released versions instead of `main`, pin both the script and what it fetches: `curl -fsSL https://raw.githubusercontent.com/EricleungDK/ekit/v0/cloud/setup.sh | EKIT_REF=v0 bash` (from release 0.3.0 on). No repo found at setup time: `bash ~/.ekit/cloud/install.sh <repo>`.

</details>

<details>
<summary><b>Codex</b></summary>

```bash
codex plugin marketplace add EricleungDK/ekit
codex plugin add ekit@ekit
```

Updates at startup when `version` in `plugin.json` changes.

</details>

<details>
<summary><b>GitHub Copilot</b> (CLI and VS Code)</summary>

```bash
copilot plugin marketplace add EricleungDK/ekit
copilot plugin install ekit@ekit
```

Auto-update, once, in `~/.copilot/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "ekit": { "source": { "source": "github", "repo": "EricleungDK/ekit" }, "autoUpdate": true }
  }
}
```

VS Code: **Chat: Install Plugin From Source** → `https://github.com/EricleungDK/ekit`.

</details>

<details>
<summary><b>Any other agent</b> (Cursor, Gemini CLI, OpenCode, Windsurf, Amp, …)</summary>

```bash
npx skills@latest add EricleungDK/ekit -a <agent>   # omit -a to choose
```

Copies editable skill files. Update: `npx skills@latest update`.

</details>

### Setup per OS

| OS | Python 3.9+ | Git | Check |
|---|---|---|---|
| macOS | `brew install python` | `xcode-select --install` | `python3 --version` |
| Windows | `winget install Python.Python.3.13` | `winget install Git.Git` | `py -3 --version` |
| Linux | `sudo apt install python3` / `sudo dnf install python3` | `sudo apt install git` / `sudo dnf install git` | `python3 --version` |

ekit starts the first of `python3`, `py -3` and `python` that is 3.9 or newer, and says so in one message when it finds none. Adding a language needs 3.11+ ([adding a language](docs/adding-a-language.md#before-you-start)). Optional tools and the Windows details: [reference § Setup per OS](docs/reference.md#setup-per-os).

## Quick start

1. **Install** (above) and start a session in your repo. From now on a failing test gets classified before the agent edits code.
2. **Give it a task** through the orchestrator: `/ekit:orchestrate-agent fix #12`. It writes a checklist of what "done" means, hands the work to subagents, reviews it, and may not stop until it gives the finish report.
3. **Put the checks on your pull requests**: `/ekit:ci-doctor`. It detects your language, writes the GitHub workflow, and opens a PR for you to merge.

[Getting started](docs/getting-started.md) walks through all three, and how to read a PR's result, in one page.

## What is inside

### Skills

A skill is a set of instructions the agent loads when a situation calls for it. They work in any agent that reads [Agent Skills](https://skills.sh).

| Skill | In plain words |
|---|---|
| [`failure-triage`](skills/failure-triage/SKILL.md) | A test, build or CI job fails: find out why first (the machine, an outdated test, a flaky test, someone else's code, or a real bug), then act. |
| [`taste-it`](skills/taste-it/SKILL.md) | Try the result the way a user would, through a second agent that has not seen the code. Each try is saved as a scenario, so it can run again later. |
| [`finish`](skills/finish/SKILL.md) | The end-of-work report: done, with proof for each thing asked; or blocked, with exactly what the agent needs from you. |
| [`orchestrate-agent`](skills/orchestrate-agent/SKILL.md) | `/ekit:orchestrate-agent <task>`: split a task, hand the parts to subagents, review their work, and check it against the checklist. You start it, or the agent loads it itself for an issue or a task with several acceptance criteria (the main agent only, never a subagent). |
| [`ci-doctor`](skills/ci-doctor/SKILL.md) | `/ekit:ci-doctor`: set up or repair the pull request checks for your repo. Ends in a PR a person merges. |
| [`mistake-to-check`](skills/mistake-to-check/SKILL.md) | An agent made a mistake: turn it into an automatic check so a machine catches it next time, or one line saying why no check fits. |
| [`mine-habits`](skills/mine-habits/SKILL.md) | Read your past sessions for the corrections you keep repeating. Each becomes a check, or a line in your own `<name>-mode` skill. You choose before anything is written. |

`orchestrate-agent` and `taste-it` hand work to subagents, so they need an agent that has them (Claude Code does).

### What stops unverified work

Five gates, from the session to the pull request. Only the first is tied to Claude Code.

| Gate | Works in | What it does |
|---|---|---|
| ekit's hooks | Claude Code | Run by themselves during a session: warnings and working rules at the start, a hint when a command fails, and a stop gate in orchestrate-agent sessions ([below](#hooks-claude-code)). |
| The verify workflow | Every agent, or a person at a shell | One command, `task-verify.py`: name the checks before the work, run them, and ask `finish` before saying done. It asks what Claude Code's stop gate asks. |
| A stop hook | GitHub Copilot CLI (opt-in) | Blocks the stop once while the checks are not green, and Copilot runs another turn with the reason. |
| A git pre-push hook | Every agent (opt-in, per repo) | `git push` is refused while a check is not green on the files as they are. |
| The pull request checks | Every agent | mech-review, on GitHub ([next section](#the-pull-request-checks-mech-review)). |

Codex and Cursor get no stop hook: a "done" in chat is not blocked there, but the pre-push hook and the pull request checks still block unverified work. The commands, and how to switch on the opt-in hooks: [reference § Verify workflow](docs/reference.md#verify-workflow-every-agent) and [§ Agents other than Claude Code](docs/reference.md#agents-other-than-claude-code).

#### Hooks (Claude Code)

A hook runs by itself at a fixed moment of a session. Nothing to call.

| When | What happens |
|---|---|
| A session starts | Warns about missing tools, gives the agent six working rules (among them when to load `orchestrate-agent`, `taste-it` and `finish`), and notes which commands prove this repo's work (its build, lint and test commands). |
| A command fails | For a known kind of failure (sandbox limit, port in use, missing tool, failing test): one line naming the check that settles it. |
| The agent tries to stop | In orchestrate-agent sessions only (you typed `/ekit:orchestrate-agent`, or the main agent loaded the skill): no stopping on changed files without the finish report, and "done" is accepted only when the repo's checks pass on the files as they are now (the main checkout can also rest on a pass in a subagent's worktree: [verify command](#words-used-here)). "Blocked" always gets out. |

The exact rules of each hook: [reference § Hooks](docs/reference.md#hooks-claude-code).

### The pull request checks (mech-review)

A reusable GitHub workflow. It posts one comment per PR and sets one check to require, `mech-review / mech-review report` (the first part is the job's name in your workflow file). No AI model is involved: the same change always gives the same result.

| Check | The question it asks |
|---|---|
| **R1** red-first | Does at least one new or changed test fail on the old code? If not, it cannot catch the bug. (Agent branches only.) |
| **R2** test-diff guard | Was any test deleted, skipped or weakened? Any lint warning silenced without a reason? Any protected file edited? |
| **R3** mutation | The changed lines are broken on purpose, one small change at a time. Does a test notice each break? |
| **R4** determinism | Does each new or changed test pass 5 times in a row? |
| **R0** adapter proof | Does ekit's description of your language catch a fixed list of cheats and find every test? |
| **D** drift | In a repo with a stack plan: is every project in it covered by the checks? |

- **Languages**: Rust, Python and TypeScript/JavaScript are built in. Any other language the adapter format, or a parser command, can describe gets an adapter file that `/ekit:ci-doctor` generates and proves for your repo ([adding a language](docs/adding-a-language.md)). R3 needs a mutation tool: a language without one reads `n/a`.
- **Agent branches**: R1 runs on branches starting with `agent/`, `claude/`, `codex/`, `copilot/` or `cursor/` (configurable; `*` for all).
- **Waivers**: a person whose association with the repo is `OWNER`, `MEMBER` or `COLLABORATOR` (never a bot) lets one entry through with a `/mech-waive <id> <reason>` comment; it shows with their name. Agents cannot waive, and nothing in the PR itself can.
- **Your agent reads the result too**: it is attached as JSON, and each entry carries the fix that is wanted and the shortcut that is not allowed.

Adopt with `/ekit:ci-doctor`, or by hand: [mech-review CI](docs/mech-review-ci.md).

## Words used here

| Term | Meaning |
|---|---|
| **mech-review** | The mechanical PR checks. Same input, same output; no model involved. |
| **R0 to R4, D** | The checks, in [the table above](#the-pull-request-checks-mech-review). |
| **stack** | The language, test framework and tools one project is built with (Python with pytest, say). |
| **adapter file** | `.ekit/adapters/<name>.toml`: a language described as data (tests, asserts, skips, runner, mutation tool), for a stack that is not built in. |
| **stack plan** | `.ekit/stack-plan.toml`: the repo's stacks, planned, current or retiring. A manifest no stack covers fails the PR. |
| **co-change rule** | A rule in `.ekit/co-change.toml`: when these files change, at least one of those must change too (code and its changelog, say). |
| **entry** | One finding. `fail` blocks, `confirm` asks a reviewer, `waived` was let through by a person. |
| **waiver** | A `/mech-waive <id> <reason>` PR comment from a person whose association with the repo is `OWNER`, `MEMBER` or `COLLABORATOR`, never a bot. Agents cannot waive. |
| **scenario** | A script in `.ekit/scenarios/` that installs your deliverable and uses it like a user would. |
| **taste** | Running the scenarios through a subagent that has not seen the code. |
| **verify command** | A command that proves the work: a unit's lint and tests, or the full suite for the whole job. Declared for the branch. A pass counts for the files it ran on. The main checkout can also rest on a pass in a linked worktree, such as a subagent's, while that worktree is unchanged; the report then names it. A failed run on your own files comes first. |
| **finish report** | The end-of-work table: each criterion with fresh evidence. A row without evidence cannot be marked ✅, and one ⚠️ row turns "done" into "done except". |
| **Needs-you block** | The exact command or decision the agent is waiting on you for. |
| **verification debt** | Every check that could not run here, with where to run it. |
| **entry command** | The one command every ekit tool runs through; a session prints it at the start. |

## Read more

| You want to | Read |
|---|---|
| A first session and a first checked PR, step by step | [Getting started](docs/getting-started.md) |
| Machine setup, the verify workflow, every hook and script | [Reference](docs/reference.md) |
| The PR checks: every input, output and per-language behaviour | [mech-review CI](docs/mech-review-ci.md) |
| A language that is not built in | [Adding a language](docs/adding-a-language.md) |
| The testing rules behind the checks, and the cheats they catch | [Testing standard](docs/testing-standard.md) |
| What changed in each release | [Changelog](CHANGELOG.md) |

## Development

To change ekit itself you need bash, `jq` and pytest 9.2.0 (the version CI installs). The same commands run on each OS:

```bash
bash tests/run.sh                          # everything
python3 -m unittest discover -s tests/py   # the python unit tests alone (Windows: py -3 -m unittest ...)
```

ekit runs its own checks on its own PRs: a change to `scripts/` needs a test in `tests/py` that fails without it. `python3 scripts/ci-local.py --base origin/main` runs what CI runs, here. Setup per OS, the skill evals and the rest: [development](docs/development.md).

## License

[MIT](LICENSE)
