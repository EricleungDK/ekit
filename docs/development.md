# Development

For people changing ekit itself. Using ekit needs none of this: see the [README](../README.md).

The suites are bash (`tests/*.test.sh`) plus Python unittest (`tests/py`), so contributors also need bash and `jq`,
and pytest 9.2.0, the version CI installs: session start declares `python3 -m pytest` as a verify command of the branch, and the
Stop gate holds `done` until it passes (without pytest it reads `n/a (env): install module pytest for python3`).
CI installs pytest into a venv; so do the rows below, since a Python from apt or brew refuses a plain `pip install`
(externally managed). Activate the venv in the shell Claude Code starts from, so `python3` there is the venv's.
The same commands run on each OS:

```bash
bash tests/run.sh                          # everything
python3 -m unittest discover -s tests/py   # the python unit tests alone (Windows: py -3 -m unittest ...)
```

| OS | Setup | Notes |
|---|---|---|
| macOS | `brew install python jq`, then `python3 -m venv ~/.venvs/ekit && ~/.venvs/ekit/bin/pip install pytest==9.2.0` and `source ~/.venvs/ekit/bin/activate` | stock bash 3.2 is enough; no `sha1sum` or `timeout` needed |
| Windows | `winget install Git.Git Python.Python.3.13 jqlang.jq`, then run the suites in Git Bash. The default verify command runs `python3`, which python.org's Python does not install (it adds `python` and `py`): where `python3` is only the Microsoft Store stub, task-verify reads it `n/a (env): install Python`. Install pytest into the Python that `python3 -m pytest --version` reaches in Git Bash: `python3 -m pip install pytest==9.2.0` (a Windows Python is not externally managed) | Developer Mode (Settings → System → For developers) for the symlink tests: without it they skip, naming the refusal |
| Linux | `sudo apt install python3 python3-venv jq git` (Debian, Ubuntu) / `sudo dnf install python3 jq git` (Fedora, RHEL), then `python3 -m venv ~/.venvs/ekit && ~/.venvs/ekit/bin/pip install pytest==9.2.0` and `source ~/.venvs/ekit/bin/activate` | nothing else |

A fresh clone has LF files on every OS (`.gitattributes`). WSL is an alternative on Windows: clone inside WSL and run
the suites there as on Linux. The Python suite runs natively on Windows too (`py -3 -m unittest discover -s tests/py`),
in PowerShell or Git Bash. `python tests/windows-smoke.py` (run by `tests/run.sh` on Windows) checks ekit in the real shells of a Windows machine
(every hook in plain PowerShell with no Git Bash on PATH, verify commands in their own shells, a scenario timeout);
the unit tests fake those shells and run on every OS.

ekit runs its own checks on its own PRs (`.github/workflows/mech-review-self.yml`, python stack): a change to `scripts/` needs a test in `tests/py` that fails without it. `python3 scripts/ci-local.py --base origin/main` runs those checks here (needs `uv`; POSIX or WSL): see [the CI doc](mech-review-ci.md#developer-machine).

What this process costs, and whether a change to it is safe:

```bash
python3 tests/scoreboard.py   # the suite, the local gate, a user's wait, CI and complexity: baseline, now, target, and where the cost is (needs gh)
python3 tests/replay.py       # origin/main's engine against this checkout's on the last 20 merged PRs, about a minute; exit 1 on any difference
python3 tests/samples.py      # the same two engines on a small repo in Python, Rust and TypeScript: a user's wait, and exit 1 when a finding differs; then on 32 Rust setups: exit 1 when one got worse (4 minutes; Linux with cargo and npm, and nothing else running)
```

`replay.py` is for a change that must not alter what the engine says, such as a clean-up. It runs `mech-review.py all` on the python stack, so it says nothing about a change to R3, another stack, merge, comment, doctor, sweep or a hook: break your change on purpose, and if `replay.py` still exits 0, it does not reach it. `samples.py` does run R3 and all three languages, on one pull request each; `--stack python` runs one of them. Its seconds are what a new pull request waits for in a user's repo, with nothing cached. Not in them: the start of each CI job, its checkouts and its installs, and the comment. With Rust among the stacks, `samples.py` also puts the 32 pull requests of `tests/rust_setups.py` through both engines, on the real cargo. They are ways to lay out a Rust repo (modules, test crates, binaries, workspaces, features, `project-dir` and the test command), and each holds its right answer. It names the setups that are `worse` (right before, wrong now: exit 1), `better`, and `known` (wrong with both engines: no failure). A setup that gives no answer, as without cargo, makes it exit 2, unless something else already makes it exit 1. They cover R4, whether each new or changed test ran and passed, and R1 in the 13 whose test fails on the base. They do not cover R2, R3, adapter files, a crate with dependencies from crates.io, or a layout that is not in the file. After a fix for a layout, add it there.

`tests/py/test_budgets.py` holds each function in `scripts/` to a complexity of 15, or to its own number there: over it, split the function, or raise its number and say why in the PR. A clean-up lowers the number, which is also its red test for R1. `.ekit/loop/log.tsv` holds the baseline; each improvement adds a row.

Skill evals (kit dev only):

```bash
evals/run.sh                     # all cases; options go to `claude plugin eval`, e.g. --case 'triage-*' -j 4
python3 evals/compare.py --base origin/main --case 'finish-*' -j 4   # the same cases on the base's kit and this one: one table
```

A change to a skill reports its `evals/compare.py` table against its own base; the starting baseline and what a difference between 2 runs means are in [evals/README.md](../evals/README.md#compare-two-commits).

On Linux the eval sandbox needs `bubblewrap` + `socat` and no symlinks inside `~/.docker`, and it denies writes under `/tmp`, where the harness makes each run's repo: `evals/run.sh` points `TMPDIR` at `~/.cache/ekit-eval/tmp` unless yours is outside `/tmp` already. The sandbox turns git hooks off (seen on Linux; macOS not checked), so on every OS `evals/run.sh` puts `evals/git-shim.sh` first on `PATH` as `git`: it runs a case's verdict script after each ref move. On macOS `evals/run.sh` puts the real `git` first on `PATH`: the `/usr/bin/git` shim cannot run inside the sandbox. On both, the sandbox blocks writes under `.git/worktrees`, where the scenario runner and mech-review's trial make their scratch worktrees: graders for those cases check the commands run and what the agent says about them, not a runner PASS. `.git/ekit` stays writable, so verify commands are declared and recorded as in a real session.

Changes per release: [CHANGELOG.md](../CHANGELOG.md).
