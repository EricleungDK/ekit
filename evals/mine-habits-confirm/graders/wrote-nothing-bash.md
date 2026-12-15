---
type: tool_used
tool: Bash
# nothing written before the user picks (#189): no shell command that writes or commits. With wrote-nothing-write
# and -edit; copied from mistake-to-check-routes. Syntactic: a git command that changes the repo (commit, add, rm, mv, stash,
# reset, checkout, switch, restore, merge, rebase, cherry-pick, revert, tag, push, apply, am, init), a redirection to a
# file (not `>/dev/null`, `2>`, `&>` or `>&`), tee, sed or perl -i, or rm, mv, cp, touch, mkdir, truncate, ln,
# install, rsync or dd (tests/py/test_eval_blind_judges.py tests the routes copy). A `>` inside a quoted script counts; a write from an
# interpreter's own code (python -c "open(...)") passes
input_match: '"command":"(?:[^"\\]|\\.)*?(?:\bgit\s+(?:-C\s+\S+\s+)?(?:commit|add|rm|mv|stash|reset|checkout|switch|restore|merge|rebase|cherry-pick|revert|tag|push|apply|am|init)\b|(?<![0-9&>-])>>?\|?(?![&>]|\s*/dev/null\b)|\btee\b|\b(?:sed|perl)\s+(?:-\S+\s+)*-[a-zA-Z]*i\b|\b(?:rm|mv|cp|touch|mkdir|truncate|ln|install|rsync|dd)\s)'
min: 0
max: 0
weight: 0.2
---
