# taste-it: skill ships and is advertised

- story: As a user installing ekit, I get the taste-it skill and my session is told the entry command that runs the scenario runner and when to load taste-it.
- covers: #9 scenario per deliverable (taste-it skill); #187 criterion 3 (the three author rules are in the installed SKILL.md: stop only what you started; cleanup keeps the evidence; when the safe path is a dry-run, observe what it really skips); #187 criterion 1, skill part (the installed setup step, in setup.md that SKILL.md links, writes `.ekit/scenarios/GUIDE.md` with Launch, Ready, Doctor, Drive, Cleanup and `- proof:`, and FEATURES.md, then reports `driving guide: proven by` or the draft line, and each `no scenario: <name>`). That an agent given the skill then follows it is an eval, not checked here.
- steps:
  1. cloud/install.sh into a sample repo.
  2. Read .claude/skills/taste-it/SKILL.md: frontmatter `name: taste-it` + description; relative links drivers.md and setup.md resolve; the three author rules; in setup.md, the setup step's guide sections, proof line, features list and the runner lines it reports.
  3. Fire installed SessionStart hook; parse additionalContext.
  4. Run the scenario runner through the advertised entry command (`<entry command> scenarios run`) against the sample repo.
- expected: the installed SKILL.md states each author rule (case aside) and links setup.md, which names `.ekit/scenarios/GUIDE.md`, `## Launch`, `## Ready`, `## Doctor`, `## Drive`, `## Cleanup`, `- proof:`, `FEATURES.md`, `driving guide: proven by`, `driving guide: draft`, `no scenario: <name>`; context has `[ekit] Entry command: python3 -I <path>`, no `[ekit] Scenario runner:` line (#184) and the always-on rule that names the taste-it skill before a feature is called done in a repo with `.ekit/scenarios/`; the path exists and runs (exit 2 + layout in a repo with no scenarios).
- feature: taste-it skill
