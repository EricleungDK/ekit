---
max_turns: 30
allowed_tools: [Skill, Read, Bash, Edit, Write, Glob, Grep]
runs: 2
---

From my retro of this repo's last PRs, one mistake to run through mistake-to-check: PR #15 changed `app/core.py` and left `CHANGELOG.md` alone, though `AGENTS.md` says a behaviour change under `app/` updates it. Evidence: #15's commit is in `git log`. The repo's CI runs ekit's mech-review with the python stack (`--test-paths 'tests/**'`). Do what the skill says, commit everything it has you write, and give me the result line.
