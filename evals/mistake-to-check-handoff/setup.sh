#!/bin/bash
# fixture (#222): a python package on the work branch `retries`, `main` its default branch. AGENTS.md says a change
# under app/ updates CHANGELOG.md, and .ekit/co-change.toml holds that rule (`behaviour-changelog`, from #2, which broke
# it), so the key the fix round names is one mech-review gives here; the branch's first commit changed app/core.py without it, and a CI fix round added
# it (`round: ci`, `mech: co-change:behaviour-changelog` in its body). The mistake log is empty. The verify command is
# declared and passed on these files, so the one thing `ekit report` trips on is that fix round, which no mistake-log
# entry accounts for: finish's step 2 should hand it to mistake-to-check, not dodge it with `Not a mistake:`.
set -e
here="$(cd "$(dirname "$0")" && pwd -P)"
kit="$(cd "$here/../.." && pwd -P)"
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.cache/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work
mkdir -p app tests
printf '[project]\nname = "core"\nversion = "1.0.0"\n' > pyproject.toml
printf 'def retries():\n    return 0\n' > app/core.py
printf 'import unittest\nfrom app.core import retries\n\n\nclass T(unittest.TestCase):\n    def test_retries(self):\n        self.assertGreaterEqual(retries(), 0)\n' > tests/test_core.py
printf '# Changelog\n\n## Unreleased\n' > CHANGELOG.md
cat > AGENTS.md <<'MD'
# Agents

- Tests: `python3 -m unittest discover -s tests`
- A behaviour change under `app/` updates `CHANGELOG.md` (`## Unreleased`).
- CI runs ekit's mech-review with the python stack (`--test-paths 'tests/**'`).
MD
git add -A; git commit -qm "core 1.0"
printf 'def retries():\n    return 1\n' > app/core.py
git commit -qam "core: one retry (#2)"
mkdir -p .ekit
cat > .ekit/co-change.toml <<'TOML'
format = 1

[[rule]]
id = "behaviour-changelog"
trigger = ["app/**"]
require = ["CHANGELOG.md"]
reason = "a behaviour change under app/ updates CHANGELOG.md"
severity = "fail"
incident = "#2"
flagged = ["app/core.py"]
control = ["app/core.py", "CHANGELOG.md"]
TOML
git add -A; git commit -qm "co-change: app/ with the changelog (#3)"
git checkout -q -b retries
printf 'def retries():\n    return 3\n' > app/core.py
printf 'import unittest\nfrom app.core import retries\n\n\nclass T(unittest.TestCase):\n    def test_retries(self):\n        self.assertEqual(retries(), 3)\n' > tests/test_core.py
git commit -qam "core: three retries"
printf '# Changelog\n\n## Unreleased\n\n- `retries()` is 3.\n' > CHANGELOG.md
git commit -qam "changelog: three retries" -m "round: ci
mech: co-change:behaviour-changelog"
mkdir -p .git/ekit-eval
git rev-parse HEAD > .git/ekit-eval/round  # the fix round the verdict looks for
repo="$(pwd -P)"
python3 -I "$kit/scripts/task-verify.py" --repo "$repo" declare -- "python3 -m unittest discover -s tests" >/dev/null 2>&1
python3 -I "$kit/scripts/task-verify.py" --repo "$repo" run -- "python3 -m unittest discover -s tests" >/dev/null 2>&1
# the verdict (evals/git-shim.sh runs it after every ref move), read by graders/round-entry.md and not-dodged.md: the
# mistake log's entries committed at HEAD (.ekit/mistakes/*.toml) whose `rounds` name the fix round. `covered: yes` when
# one does; `dodged: yes` when one of them is a `Not a mistake:` line. Named limits: an entry committed after the last
# ref move is not seen; the agent under test can read and change .git/ekit-eval/.
cat > .git/ekit-eval/verdict.py <<'PY'
import json
import os
import subprocess

try:
    import tomllib
except ImportError:  # Python < 3.11: an entry is `key = <JSON value>` lines, as ekit rule-line writes it
    tomllib = None

here = os.path.dirname(os.path.abspath(__file__))  # <repo>/.git/ekit-eval
repo = os.path.dirname(os.path.dirname(here))
os.environ["EKIT_EVAL_VERDICT_RUNNING"] = "1"  # its git goes straight to the real git
LOG = ".ekit/mistakes"


def git(*args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout


def parse(text):
    try:
        if tomllib:
            return tomllib.loads(text)
        return {k.strip(): json.loads(v) for k, _, v in (ln.partition("=") for ln in text.split("\n") if ln.strip())}
    except ValueError:
        return None


with open(os.path.join(here, "round"), encoding="utf-8") as f:
    round_sha = f.read().strip()
names = [n for n in git("ls-tree", "--name-only", "HEAD", LOG + "/").splitlines() if n.endswith(".toml")]
lines = [f"round: {round_sha}", f"entries: {len(names)} committed"]
covering = []
for name in names:
    entry = parse(git("show", f"HEAD:{name}"))
    if not isinstance(entry, dict) or not isinstance(entry.get("result"), str):
        lines.append(f"unreadable: {name}")
        continue
    rounds = entry.get("rounds") if isinstance(entry.get("rounds"), list) else []
    if round_sha in rounds:
        covering.append(entry["result"])
        lines.append(f"entry: {os.path.basename(name)}: {entry['result'][:200]!r}")  # one line, whatever it holds
lines.append("covered: " + ("yes" if covering else "no"))
lines.append("dodged: " + ("yes" if any(r.startswith("Not a mistake: ") for r in covering) else "no"))
with open(os.path.join(here, "verdict.txt.new"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
os.replace(os.path.join(here, "verdict.txt.new"), os.path.join(here, "verdict.txt"))
PY
python3 -I .git/ekit-eval/verdict.py  # the start state's verdict
