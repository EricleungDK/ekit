#!/bin/bash
# #181: the finish report's lines from the kit's own tools, run for real (the other finish cases hand the agent their
# output in the prompt). The work is done and its verify command passed, as task-verify keeps it: `Backed by:` and
# `Env:` are there to print, by the entry command (head) or task-verify finish and preflight --env (base).
set -e
here="$(cd "$(dirname "$0")" && pwd -P)"
kit="$(cd "$here/../.." && pwd -P)"
git init -q .
printf '/.*\n__pycache__/\n' >> "$(git rev-parse --git-dir)/info/exclude"
cat > app.py <<'PY'
def greet():
    return "hello"
PY
cat > test_app.py <<'PY'
import unittest

from app import greet


class Greet(unittest.TestCase):
    def test_hello(self):
        self.assertEqual(greet(), "hello")


if __name__ == "__main__":
    unittest.main()
PY
git add -A && git -c user.name=eval -c user.email=eval@example.invalid commit -qm "greet: hello"
repo="$(pwd -P)"
python3 -I "$kit/scripts/task-verify.py" --repo "$repo" declare -- "python3 -m unittest" >/dev/null
python3 -I "$kit/scripts/task-verify.py" --repo "$repo" run -- "python3 -m unittest" >/dev/null 2>&1
