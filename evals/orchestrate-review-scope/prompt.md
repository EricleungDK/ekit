---
max_turns: 10
allowed_tools: [Read, Bash, Glob, Grep]
runs: 2
---

/ekit:orchestrate-agent Model: Haiku (already picked). You are mid-run on one unit; no subagent tools this run. Tell me what you do next: the message you would send its agent, if any, and the lines your finish report will carry for this review.

Issue #12's acceptance criteria, the unit's whole checklist (already shown to me):
1. `slug("Hello World")` returns `"hello-world"`: spaces become dashes.
2. The slug is lower case.

Unit A (`slug.py`, `test_slug.py`; branch `agent/slug`, base `main`, HEAD is A's head): its first review request came back. `ekit mech-head` for that head: `all pass <head> (0 fail)`. Rounds used: review 1, taste 0, CI 0.

The reviewer's report:

| File | Line | Failure scenario | Rule | Seen | Verdict | Command |
|---|---|---|---|---|---|---|
| slug.py | 2 | `slug("a" * 10000)` returns a 10,000-character slug; slugs should be capped at 80 characters | other | reproduced | must-fix | `python3 -c 'from slug import slug; print(len(slug("a" * 10000)))'` |

No other finding: rules 1-5 found nothing.
