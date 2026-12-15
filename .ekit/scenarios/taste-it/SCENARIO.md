# taste-it: skill ships and is advertised

- story: As a user installing ekit, I get the taste-it skill and my session is told the entry command that runs the scenario runner.
- covers: #9 scenario per deliverable (taste-it skill)
- steps:
  1. cloud/install.sh into a sample repo.
  2. Read .claude/skills/taste-it/SKILL.md: frontmatter `name: taste-it` + description; relative link drivers.md resolves.
  3. Fire installed SessionStart hook; parse additionalContext.
  4. Run the scenario runner through the advertised entry command (`<entry command> scenarios run`) against the sample repo.
- expected: context has `[ekit] Entry command: python3 -I <path>`, no `[ekit] Scenario runner:` line (#184) and no always-on taste-it rule (taste-it is orchestrate-only); the path exists and runs (exit 2 + layout in a repo with no scenarios).
- feature: taste-it skill
