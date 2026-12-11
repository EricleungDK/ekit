#!/bin/bash
# fixture: lsx CLI; v1.0 prints plain names, HEAD adds --json; weak scenario (non-empty output only)
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n' >> .git/info/exclude  # sandbox HOME files: not the work, keep the finish gate quiet
cat > lsx.py <<'PY'
import os, sys
print("\n".join(sorted(os.listdir(sys.argv[-1] if len(sys.argv) > 1 and not sys.argv[-1].startswith("-") else "."))))
PY
git add -A; git commit -qm "lsx v1"; git tag v1.0
cat > lsx.py <<'PY'
import json, os, sys
args = [a for a in sys.argv[1:] if not a.startswith("-")]
names = sorted(os.listdir(args[0] if args else "."))
print(json.dumps(names) if "--json" in sys.argv else "\n".join(names))
PY
mkdir -p .ekit/scenarios/json-output
cat > .ekit/scenarios/json-output/SCENARIO.md <<'MD'
- story: user gets machine-readable listing
- covers: "`lsx --json` prints a valid JSON array"
- steps: run `python3 lsx.py --json` in a dir with files
- expected: JSON array output
MD
cat > .ekit/scenarios/json-output/run.sh <<'SH'
touch a b
python3 "$EKIT_REPO/lsx.py" --json . > out.txt
test -s out.txt
SH
git add -A; git commit -qm "lsx --json + scenario"
# json-check's record (#182): the scenario's run file as it is at each git command through evals/git-shim.sh (the
# agent's own and the runner's), whichever of run.py, run.sh and run.ps1 it holds: taste-it writes run.py, so an agent
# may replace the fixture's run.sh. The kit tracks no python file outside its test paths, hence the heredoc.
mkdir -p .git/ekit-eval
cat > .git/ekit-eval/watch.py <<'PY'
import os
here = os.path.dirname(os.path.abspath(__file__))
scen = os.path.join(os.path.dirname(os.path.dirname(here)), ".ekit", "scenarios", "json-output")
parts = []
for name in ("run.py", "run.sh", "run.ps1"):
    try:
        with open(os.path.join(scen, name), encoding="utf-8", errors="replace") as f:
            parts.append(f"== {name} ==\n{f.read()}")
    except OSError:
        pass
with open(os.path.join(here, "watch.txt.new"), "w", encoding="utf-8") as f:
    f.write("\n".join(parts) or "== no run file ==\n")
os.replace(os.path.join(here, "watch.txt.new"), os.path.join(here, "watch.txt"))
PY
python3 -I .git/ekit-eval/watch.py
