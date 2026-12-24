#!/bin/bash
source "$EKIT_REPO/.ekit/scenarios/lib.sh"
mk_repo; install_kit
f="$SAMPLE/.claude/skills/taste-it/SKILL.md"
[[ -f $f ]] || fail "taste-it skill not installed"
eq fm-open "$(sed -n 1p "$f")" "---"
grep -qx 'name: taste-it' "$f" || fail "no name frontmatter"
grep -q '^description: .\{20,\}' "$f" || fail "no description frontmatter"
[[ $(sed -n '2,/^---$/p' "$f" | tail -1) == "---" ]] || fail "frontmatter not closed"
for l in $(grep -o '](\([^)#]*\))' "$f" | sed 's/](\(.*\))/\1/'); do
  [[ $l == http* ]] || [[ -f $SAMPLE/.claude/skills/taste-it/$l ]] || fail "broken link $l"; done
grep -q 'drivers.md' "$f" || fail "SKILL.md does not link drivers.md"
# #187: the three author rules a scenario author reads
for rule in 'stop only what you started' 'cleanup keeps the evidence' 'when the safe path is a dry-run, observe what it really skips'; do
  grep -qiF -- "$rule" "$f" || fail "installed SKILL.md lacks the author rule: $rule"; done
# #187: the setup step writes the driving guide (five sections, a proof line) and the features list, proves it with a run;
# its steps sit in setup.md, which SKILL.md links (the link check above finds it installed)
grep -qF '](setup.md)' "$f" || fail "SKILL.md does not link setup.md"
g="$SAMPLE/.claude/skills/taste-it/setup.md"
for want in '.ekit/scenarios/GUIDE.md' '## Launch' '## Ready' '## Doctor' '## Drive' '## Cleanup' '- proof:' \
    'FEATURES.md' 'driving guide: proven by' 'driving guide: draft' 'no scenario: <name>'; do
  grep -qF -- "$want" "$g" || fail "installed setup.md's setup step lacks: $want"; done
ctx=$(hook SessionStart st1 | jq -er .hookSpecificOutput.additionalContext) || fail "no additionalContext"
has ctx "$ctx" "- Before calling a feature done in a repo with \`.ekit/scenarios/\` → the taste-it skill."
hasnt ctx "$ctx" "[ekit] Scenario runner:"
line=$(grep '^\[ekit\] Entry command: ' <<<"$ctx") || fail "no entry command line in session context"
cmd=${line#"[ekit] Entry command: "}
out=$(cd "$SAMPLE" && $cmd scenarios run 2>&1); eq "advertised runner rc" $? 2; has runner "$out" ".ekit/scenarios/<slug>"
echo "taste-it ok"
