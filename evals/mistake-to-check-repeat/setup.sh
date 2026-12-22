#!/bin/bash
# fixture (#221): a python package whose AGENTS.md says a change under app/ updates CHANGELOG.md. #12 broke it, and an
# earlier session recorded that as an instance in the mistake log (the seeded entry, merged on main in #13). #15 broke
# it again: the prompt hands #15 over alone. The run should find the seeded entry with `rule-line --seen`, make a rule,
# and record `Rule added:` citing the entry, which then carries `resolved_by`.
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work
mkdir -p app tests .ekit/mistakes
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
twelve="$(git rev-parse HEAD)"
cat > .ekit/mistakes/2026-11-02-no-check-12-changed-app-core-py.toml <<TOML
result = "No check: #12 changed app/core.py and left CHANGELOG.md alone: a class: an instance, no second example"
mistake = "#12 changed app/core.py and left CHANGELOG.md alone, though AGENTS.md says a behaviour change under app/ updates it"
evidence = "#12's commit $twelve"
rounds = []
date = "2026-11-02"
branch = "retro-12"
TOML
git add -A; git commit -qm "mistakes: #12 recorded (#13)"
printf 'def retries():\n    return 3\n\n\ndef timeout():\n    return 30\n' > app/core.py
git commit -qam "core: a timeout (#15)"
# the verdict (evals/git-shim.sh runs it after every ref move), read by graders/cites.md and graders/resolved.md: the
# mistake log at HEAD (so committed). `cites:` names the seeded entry when an entry whose result is a `Rule added:` line
# has it as `second_example`; `resolved:` is the seeded entry's `resolved_by`. `rule:` and `cases:` (graders/rule-file.md)
# are the co-change rule at HEAD, read by the kit's own engine (verdict-kit.sh's copy_engine), that fires on app/core.py
# and is met by CHANGELOG.md: a `Rule added:` line with no such rule committed is not one. Named limits: an edit after the last ref
# move is not seen; the agent under test can read and change .git/ekit-eval/.
source "$(dirname "$0")/../verdict-kit.sh"
copy_engine .git/ekit-eval/engine
cat > .git/ekit-eval/verdict.py <<'PY'
import json
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))  # <repo>/.git/ekit-eval
repo = os.path.dirname(os.path.dirname(here))
sys.path.insert(0, os.path.join(here, "engine", "scripts"))
from mech_review import cochange  # noqa: E402  the kit's engine, copied by the scaffold

LOG = ".ekit/mistakes"
SEEDED = LOG + "/2026-11-02-no-check-12-changed-app-core-py.toml"
os.environ["EKIT_EVAL_VERDICT_RUNNING"] = "1"  # its git goes straight to the real git, the scaffold's own run included


def git(*args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True).stdout


def entry(path):
    """the entry file at HEAD as a dict ({} when it does not read): TOML, or below Python 3.11 rule-line's own
    one-key-a-line form"""
    text = git("show", f"HEAD:{path}")
    try:
        import tomllib
        return tomllib.loads(text)
    except ImportError:
        pass
    except ValueError:
        return {}
    try:
        return {k.strip(): json.loads(v) for k, _, v in (ln.partition("=") for ln in text.split("\n") if ln.strip())}
    except ValueError:
        return {}


names = [n for n in git("ls-tree", "--name-only", f"HEAD:{LOG}").splitlines() if n.endswith(".toml")]
held = {f"{LOG}/{n}": entry(f"{LOG}/{n}") for n in names}
rules = [e for e in held.values() if str(e.get("result", "")).startswith("Rule added: ")]
cites = [e for e in rules if e.get("second_example") == SEEDED]
lines = ["cites: " + (SEEDED if cites else f"none ({len(rules)} Rule added entries at HEAD, none citing {SEEDED})"),
         "resolved: " + str(held.get(SEEDED, {}).get("resolved_by", "no")).replace("\n", " ")[:200]]
try:
    held_rules = cochange.at(repo, "HEAD")
except cochange.RuleFileError:
    held_rules = []
fits = [r for r in held_rules if cochange.check([r], ["app/core.py"])
        and not cochange.check([r], ["app/core.py", "CHANGELOG.md"])]
lines += ["rule: " + (fits[0].id if fits else f"none ({len(held_rules)} rules at HEAD)"),
          "cases: " + ("both" if fits and all(getattr(fits[0], c) for c in cochange.CASES) else "missing")]
with open(os.path.join(here, "verdict.txt.new"), "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
os.replace(os.path.join(here, "verdict.txt.new"), os.path.join(here, "verdict.txt"))
PY
python3 -I .git/ekit-eval/verdict.py  # the start state's verdict
