# AGENTS.md

ekit: a Claude Code plugin (skills, hooks) plus the mech-review engine that checks PRs mechanically. Python 3.9+, standard library only; shell tests.

## Where things are

- Engine: `scripts/mech_review/`, entry `scripts/mech-review.py`. Start at the docstring of `stack.py`: the adapter interface every stack implements.
- A stack as data (adapter files): `adapter_file.py`, `data_adapter.py`, `scan.py`, `adapters/ts.toml`. Format: `docs/mech-review-ci.md` § Adapter file.
- R2: `r2.py`. R1 and R4: `red.py`. R3 (mutation): `mutants.py`.
- Skills: `skills/<name>/SKILL.md`. Hooks: `hooks/hooks.json`, which runs `scripts/*.py`.
- Tests: `tests/*.test.sh` (the CLI on fixture repos) and `tests/py/` (unittest). Scenarios: `.ekit/scenarios/` (taste-it skill).
- Test rules and the cheats the checks catch: `docs/testing-standard.md`. CI inputs and per-stack behaviour: `docs/mech-review-ci.md`.

## Run

`README.md` § Development has the commands. On Windows run them in WSL: the suites need LF files, symlinks and `jq`.

## What no config tells you

- ekit's own PRs run mech-review with the python stack: a change under `scripts/` needs a test in `tests/py/` that fails on the base.
- Python tests of the engine call `cli.main(argv)` in-process, as `tests/py/test_adapter_cli.py` does. R3's mutmut sees only in-process calls; a subprocess-only test leaves every changed line MISSED.
- Once per change under `scripts/`, before the final review request (not after each fix round), run what CI runs (commit first; POSIX or WSL; needs `uv`): `python3 scripts/ci-local.py --base origin/main`. It runs the mech checks with this checkout's engine, the tests workflow's suite (`bash tests/run.sh`: the shell suites, and the unittest suite on CI's Python 3.14), R3 with ekit's caller inputs, and every `.ekit/scenarios` scenario (which CI runs as the tests workflow's `scenarios` job), and exits 0 only when all four passed. The whole run takes about 50 minutes on 4 CPUs: run it in the background with a 2-hour limit. After a failed or interrupted step, rerun that step alone with `--step <name>`; every step still passes on the final commit. A MISSED or an unconfirmed survivor on a changed line is fixed before review; a step `not run here` is verification debt in your report.
- A PR whose base is not the branch the full run used (a stacked layer, a split) runs `ci-local.py --base <its own base>` in full, R3 included: R3 on the whole branch does not cover each PR's own mutants.
- A change to the engine (`scripts/mech_review/`, `scripts/mech-review.py`, `scripts/r3-local.py`) also runs `python3 tests/samples.py` (4 minutes; Linux with cargo and npm). Exit 1: this checkout's engine reports something else on a sample pull request (`DIFFERENT`), or gets a Rust setup wrong that `--base`'s engine had right (`worse`): fix a `worse`, and say in the PR why a `DIFFERENT` is meant.
- `bash tests/run.sh` runs every test the default verify command `python3 -m pytest` runs. Once per branch, `ekit task-verify --repo . covers 'python3 -m pytest' -- 'bash tests/run.sh'` (`ekit`: the entry command); then `ekit task-verify --repo . run -- 'bash tests/run.sh'` backs both.
- `.github/**` is a protected path: the owner makes that edit and waives its entry. Plan it as the owner's step.
- A behaviour change (a change under `scripts/`) updates `CHANGELOG.md` (`## Unreleased`), the status list of `docs/testing-standard.md` (its own item: one line, added at the end of the list), and `docs/mech-review-ci.md`: one rule per doc in `.ekit/co-change.toml`, and mech-review lists each one a PR breaks as an R2 entry.
