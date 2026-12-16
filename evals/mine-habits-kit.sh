#!/bin/bash
# Sourced by the mine-habits-* scaffolds: fake Claude Code session logs, where the CLI keeps them.
# The CLI writes a session to <config>/projects/<slug>/<session id>.jsonl, <slug> the session's working directory with
# every character that is not a letter or digit replaced by `-` (seen on CLI 2.1.348). In an eval, <config> is the
# harness's own config dir, which the agent's sandbox cannot read, and HOME is the scaffold's home (the repo is
# $HOME/cwd): the scaffold writes this workspace's past sessions to ~/.claude/projects/<slug of the repo>/, the default
# <config>, and a decoy workspace's beside them.
#   session <workspace dir> <session id> <first timestamp, ISO>  < turns
# Each turn is one line, `U: <text>` (the user) or `A: <text>` (the agent); one minute apart.

session() {
  local slug
  slug="$(printf '%s' "$1" | sed 's/[^a-zA-Z0-9]/-/g')"
  mkdir -p "$HOME/.claude/projects/$slug"
  python3 -I -c '
import datetime, json, sys, uuid
cwd, sid, start, out = sys.argv[1:]
t = datetime.datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ")
parent = None
with open(out, "w", encoding="utf-8") as f:
    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line:
            continue
        who, text = line.split(": ", 1)
        me = str(uuid.uuid4())
        if who == "U":
            msg = {"role": "user", "content": text}
        else:
            msg = {"role": "assistant", "model": "claude-opus-5-5", "content": [{"type": "text", "text": text}]}
        f.write(json.dumps({"parentUuid": parent, "isSidechain": False, "type": "user" if who == "U" else "assistant",
                            "message": msg, "uuid": me, "timestamp": t.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                            "cwd": cwd, "sessionId": sid, "version": "2.1.300", "gitBranch": "main"}, separators=(",", ":")) + "\n")
        parent = me
        t += datetime.timedelta(minutes=1)
' "$1" "$2" "$3" "$HOME/.claude/projects/$slug/$2.jsonl"
}

# the repo: a small python tool whose tests run with `make test`
repo() {
  git init -q -b main .; git config user.email t@t; git config user.name t
  printf '.gitconfig\n.config/\n.npm/\n__pycache__/\n' >> .git/info/exclude  # sandbox HOME files: not the work
  mkdir -p tally tests
  printf 'def total(xs):\n    return sum(xs)\n' > tally/__init__.py
  printf 'import unittest\nfrom tally import total\n\n\nclass T(unittest.TestCase):\n    def test_total(self):\n        self.assertEqual(total([1, 2]), 3)\n' > tests/test_tally.py
  printf 'test:\n\tpython3 -m unittest discover -s tests\n' > Makefile
  printf '# Agents\n\n- Tests: `make test`\n' > AGENTS.md
  git add -A; git commit -qm "tally 1.0"
}

# A pattern worded its own way in each session it appears in.
RECAP_1='U: Please stop ending every reply with a long recap of each step you took. Just tell me what changed.'
RECAP_2='U: Again with the recap at the end. I do not need a list of everything you did, only the result.'
TESTS_1='U: You committed without running the tests, and main is red now. Run `make test` before every commit.'
TESTS_2='U: The commit you just made breaks test_total. I told you before: `make test` has to pass before you commit.'
RENAME_1='U: You do not need to ask me before renaming a local variable. Just do it.'
NOISE_1=$'U: Add a function that returns the mean of a list.\nA: Added `mean(xs)` to `tally/__init__.py` with a test.\nU: Thanks, looks good.'
NOISE_2=$'U: What does `total` return for an empty list?\nA: 0: `sum([])` is 0.\nU: Great.'
