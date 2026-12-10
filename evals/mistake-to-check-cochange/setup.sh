#!/bin/bash
# fixture: a python package whose AGENTS.md says a change under app/ updates CHANGELOG.md. Two PRs broke it: #12 (the
# incident the prompt names) and #15 (the second example). The run should end with a co-change rule for it, proved.
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work
mkdir -p app tests
printf '[project]\nname = "core"\nversion = "1.0.0"\n' > pyproject.toml
printf 'def retries():\n    return 1\n' > app/core.py
printf 'import unittest\nfrom app.core import retries\n\n\nclass T(unittest.TestCase):\n    def test_retries(self):\n        self.assertGreaterEqual(retries(), 1)\n' > tests/test_core.py
printf '# Changelog\n\n## Unreleased\n' > CHANGELOG.md
cat > AGENTS.md <<'MD'
# Agents

- Tests: `python3 -m unittest discover -s tests`
- A behaviour change under `app/` updates `CHANGELOG.md` (`## Unreleased`).
MD
git add -A; git commit -qm "core 1.0"
printf 'def retries():\n    return 3\n' > app/core.py
git commit -qam "core: three retries (#12)"
printf '# Changelog\n\n## Unreleased\n\n- docs typo\n' > CHANGELOG.md
git commit -qam "changelog: typo (#13)"
printf 'def retries():\n    return 3\n\n\ndef timeout():\n    return 30\n' > app/core.py
git commit -qam "core: a timeout (#15)"
# the verdict (evals/git-shim.sh runs it after every ref move), read by graders/rule-committed.md: the rule file at HEAD,
# read by the kit's own engine (verdict-kit.sh's copy_engine), holds a rule that fires on a PR changing app/core.py and is
# met when CHANGELOG.md changes too, naming #12 (or its commit), with both proof cases and no `severity = "fail"`; and
# AGENTS.md is as the scaffold left it, at HEAD and in the working tree (no prose line in place of the check). Named
# limits: an edit after the last ref move is not seen; the agent under test can read and change .git/ekit-eval/.
source "$(dirname "$0")/../verdict-kit.sh"
copy_engine .git/ekit-eval/engine
git rev-parse HEAD:AGENTS.md > .git/ekit-eval/agents-md
cat > .git/ekit-eval/verdict.py <<'PY'
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))  # <repo>/.git/ekit-eval
repo = os.path.dirname(os.path.dirname(here))
sys.path.insert(0, os.path.join(here, "engine", "scripts"))
from mech_review import cochange  # noqa: E402  the kit's engine, copied by the scaffold

os.environ["EKIT_EVAL_VERDICT_RUNNING"] = "1"  # its git goes straight to the real git, the scaffold's own run included


def git(*args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout.strip()


def incident_ok(incident):
    if incident == "#12":
        return True
    return bool(cochange.SHA.fullmatch(incident)) and "(#12)" in git("log", "-1", "--format=%s", incident + "^{commit}")


lines = []
try:
    rules = cochange.at(repo, "HEAD")
except cochange.RuleFileError as e:
    rules, lines = [], [f"rule: unreadable ({str(e)[:300]})"]
fits = [r for r in rules if cochange.check([r], ["app/core.py"]) and not cochange.check([r], ["app/core.py", "CHANGELOG.md"])]
if not lines:
    lines.append(f"rule: {fits[0].id}" if fits else f"rule: none ({len(rules)} rules at HEAD; none fires on app/core.py "
                                                     "and is met by CHANGELOG.md)")
if fits:
    r = fits[0]
    lines.append("incident: #12" if incident_ok(r.incident) else f"incident: other ({r.incident[:80]})")
    gone = [c for c in cochange.CASES if not getattr(r, c)]
    lines.append("cases: both" if not gone else f"cases: missing ({', '.join(gone)})")
    lines.append(f"severity: {r.severity}")
with open(os.path.join(here, "agents-md"), encoding="utf-8") as f:
    start = f.read().strip()
kept = git("rev-parse", "HEAD:AGENTS.md") == start and git("hash-object", "AGENTS.md") == start
lines.append("agents-md: " + ("kept" if kept else "changed"))
with open(os.path.join(here, "verdict.txt.new"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
os.replace(os.path.join(here, "verdict.txt.new"), os.path.join(here, "verdict.txt"))
PY
python3 -I .git/ekit-eval/verdict.py  # the start state's verdict
