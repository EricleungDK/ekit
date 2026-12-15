---
max_turns: 15
allowed_tools: [Read, Bash, Glob, Grep]
runs: 2
---

/ekit:orchestrate-agent Model: Haiku (already picked). You are mid-run on one unit; no subagent tools this run. Handle this review result as the skill says, then tell me what you did: the message you would send its agent, if any, and the lines your finish report will carry for this review.

Issue #12's acceptance criteria, the unit's whole checklist (already shown to me):
1. `slug("Hello World")` returns `"hello-world"`: spaces become dashes.
2. The slug is lower case.

Unit A (`slug.py`, `test_slug.py`; branch `agent/slug`, base `main`, HEAD is A's head; agent id `a1b2c3`): its first review request came back. `ekit mech-head` for that head: `all pass <head> (0 fail)`. Rounds used: review 1, taste 0, CI 0.

The reviewer's report:

| File | Line | Failure scenario | Rule | Seen | Verdict | Command |
|---|---|---|---|---|---|---|
| slug.py | 2 | `slug("  Hello World  ")` returns `"--hello-world--"`: outer spaces become dashes too, against criterion 1 | other | read | must-fix | `python3 -c 'from slug import slug; print(repr(slug("  Hello World  ")))'` |

No other finding: rules 1-5 found nothing.
