# Driving ekit

How a taster or a scenario author launches ekit as a user gets it, tells it is ready, checks it is worth driving, drives it and cleans up. Each step names its function in `drive.py` (run.py files) and in `lib.sh` (run.sh files). A run.py gets `drive` with:

```python
sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402
```

- proof: guide

## Launch

Work in the runner's fresh temp cwd with an isolated environment: git reads no user config, `EKIT_STATE` and `HOME` are dirs under the cwd (`drive.isolated_env(home=True)`; lib.sh sets them when sourced). Make a sample git repo (`drive.sample_repo`, `mk_repo`) and install the kit into it as a cloud user does, with `cloud/install.sh <sample>` from the tree under test (`drive.install_kit`, `install_kit`). Never install into the source tree or globally. A scenario that tests the engine or the runner as a developer uses them clones the kit instead (`drive.clone_kit`).

## Ready

The install took when `install.sh` exits 0 and prints `ekit installed into <sample>`, `.claude/settings.json` holds the SessionStart, UserPromptSubmit, PostToolUse, PostToolUseFailure and Stop hooks, `.claude/skills/` holds every skill of the kit, and `git status` in the sample shows neither (`drive.ready` lists what is missing; lib.sh's `install_kit` checks the settings file).

## Doctor

Fire the installed SessionStart hook (`drive.hook(sample, "SessionStart", ...)`, `hook SessionStart <session>`). Its context carries the `[ekit] Entry command:` line (`drive.entry_command`) and `[ekit] Preflight (this env):`, one `⚠` line per problem. The instance is not worth driving only when the hook fails or prints `[ekit] no Python 3.9+ found`, the context has no entry command, or the entry command run alone does not list the `scenarios` tool (`drive.doctor` names each). Preflight's `⚠` lines are advice and leave it worth driving: no bare `python` beside python3, git identity advice, a missing jq, rg or gh. A scenario that needs a missing tool is unrunnable here, verification debt, never a pass.

## Drive

Drive the hooks as Claude Code fires them: the installed command run by bash, the event's JSON on stdin, cwd the sample (`drive.hook`; lib.sh's `hook`, `arm` for `/orchestrate-agent`; the agent loading the skill itself is a `PostToolUse` of tool `Skill`, `tool_input.skill` `ekit:orchestrate-agent`). Run kit tools through the entry command copied from the context, `<entry command> <tool> [args]` with the sample as cwd (`drive.ekit`); `<entry command> scenarios run` runs the sample's scenarios. Assert on exit codes, stdout and stderr, the hook's JSON and the files under the sample and `EKIT_STATE`.

## Cleanup

Stop only what you started: a hook or a tool exits by itself, so there is nothing of ekit's to stop; a process the scenario starts in the background it stops in a `finally`, by its own handle. The runner then removes the temp cwd, so cleanup keeps the evidence first: print what each step saw (the transcript keeps stdout and stderr) and copy the files a person checks into `EKIT_ARTIFACT_DIR` (`drive.keep`). When the safe path is a dry-run, observe what it really skips: assert on the files it left alone, never on its own message. Never delete the sample or the state before they are kept.
