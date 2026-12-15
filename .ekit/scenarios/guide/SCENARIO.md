# guide: GUIDE.md, followed end to end

- story: As a taster or a scenario author, I follow `.ekit/scenarios/GUIDE.md` step by step with `drive.py` and get an ekit instance installed as a user gets it, told ready and worth driving, driven through its hooks and its entry command, and its evidence kept.
- covers: #187 B1 (ekit's own driving guide, proven by this scenario); B3 (drive.py is the shared launch code the guide names)
- steps:
  1. Launch: isolated env (`drive.isolated_env(home=True)`), a sample repo (`drive.sample_repo`), `cloud/install.sh` into it (`drive.install_kit`).
  2. Ready: `drive.ready` finds every kit hook in `.claude/settings.json`, every kit skill under `.claude/skills/`, and a clean `git status`.
  3. Doctor: fire the installed SessionStart hook; `drive.entry_command` reads the entry command from its context; `drive.doctor` finds nothing that makes the instance not worth driving, also on a PATH with python3, bash and git only (preflight then advises `⚠ python: missing`: advice, not a reason). The same hook on a PATH with bash but no Python: `drive.doctor` says the hooks found no Python and there is no entry command.
  4. Drive: arm the finish gate (UserPromptSubmit `/orchestrate-agent`); Stop with no work allows; add a scenario `hello` (the work), Stop blocks with `Scenarios not green`; run `<entry command> scenarios run` in the sample: `PASS hello`; Stop then asks only for the finish report (`## Finish: done`).
  5. Cleanup: nothing to stop; `drive.keep` copies `.claude/settings.json` and the session state into `EKIT_ARTIFACT_DIR`.
- expected: install exit 0 printing `ekit installed into <sample>`; `drive.ready` and `drive.doctor` empty on the real install, `drive.doctor` empty on the python3-only PATH; on the no-Python PATH, doctor names `no Python 3.9+` and the missing entry command; the Stop hook's output as in step 4; the entry command's `scenarios run` exits 0 with `PASS hello`; the kept files are in `EKIT_ARTIFACT_DIR`; the session state is under the temp cwd's `EKIT_STATE`.
