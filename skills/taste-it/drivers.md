# Drivers

Install the deliverable as a user gets it, **into the scenario's temp cwd**, then drive the installed copy. `$EKIT_REPO`: repo under test.

| Deliverable | Install (inside the temp cwd) | Drive | Assert |
|---|---|---|---|
| Python CLI | `python3 -m venv v && v/bin/pip install "$EKIT_REPO"` | `v/bin/<cmd>`: args, stdin, exit code | stdout/stderr, exit code, files written |
| Node CLI | `npm install --prefix . "$(npm pack "$EKIT_REPO" \| tail -1)"` | `./node_modules/.bin/<cmd>` | same |
| Rust CLI | `cargo install --path "$EKIT_REPO" --root .` | `./bin/<cmd>` | same |
| TUI | as its CLI | `tmux new -d`, `send-keys`, `capture-pane`; or `expect` | pane text |
| HTTP API | as its CLI; server in background, wait for the port | `curl`, `jq` | status, body fields; kill server on exit |
| Web UI | launch the server | `playwright` script | DOM text; screenshot of each asserted state to `$EKIT_ARTIFACT_DIR` (reviewer's proof; assert on text) |
| Library | build/pack, install the artifact in a fresh venv or project | consumer script importing it | script output, exit code |
| Batch job | entrypoint on fixture input | shell | output files, row counts, rerun idempotence |
| Claude plugin | `claude plugin marketplace add <repo>`, `claude plugin install` (only row outside the temp cwd: installs into the user's Claude config; uninstall when the scenario ends) | `claude -p "<prompt>"` | output text, hook JSON, files |

Table commands are shell lines. In a `run.py` (the default run file) each is an argv list run from the temp cwd, same on every OS:

```python
import os, shutil, subprocess, sys
repo = os.environ["EKIT_REPO"]
subprocess.run([sys.executable, "-m", "venv", "v"], check=True)        # Python CLI: python3 -m venv v
bin_ = os.path.join("v", "Scripts" if os.name == "nt" else "bin")      # v/bin/ on POSIX, v\Scripts\ on Windows
subprocess.run([os.path.join(bin_, "pip"), "install", repo], check=True)
r = subprocess.run([os.path.join(bin_, "<cmd>"), "--help"], capture_output=True, text=True)
assert r.returncode == 0, r.stderr                                     # a failed assert exits 1: FAIL (the runner unsets PYTHONOPTIMIZE)
```

Other tools: via `shutil.which("npm")`, `shutil.which("cargo")` (Windows `npm` is `npm.cmd`). Server: `subprocess.Popen(...)`, stopped in a `finally` (runner also stops leftovers at scenario end). `tmux`, `expect`: POSIX only, so a TUI scenario needing them stays `run.sh`. A `run.ps1` (only when the user asks for PowerShell) exits with the last native command's code unless it says `exit N`: one handling a native command's failure (`git diff --quiet; if ($LASTEXITCODE) {...}`, `robocopy`'s exit 1 for "copied") ends with `exit 0`.

Not a user's install, so not a taste:
- **Editable or linked** (`pip install -e`, `npm link`, a bare `npm install <folder>`): runs the source tree, hides packaging mistakes (file missing from wheel or tarball).
- **Global** (`npm i -g`, `pip install` outside a venv, `cargo install` without `--root`): changes the user's machine; next run tests the leftovers.

Installers that write build files into the repo (`build/`, `*.egg-info`, `target/`): keep those paths in `.gitignore`. Ignored files are no change; any other change fails the run with "scenarios modified the repo".

Misuse cases per row: no args, bad flag, malformed input, missing config (first use), port in use, empty input.
Missing tool: preflight warns for tools your scenarios name; report the scenario unrunnable.
