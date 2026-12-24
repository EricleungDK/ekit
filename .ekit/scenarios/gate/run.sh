#!/bin/bash
source "$EKIT_REPO/.ekit/scenarios/lib.sh"
mk_repo; install_kit; add_scn ok 0; commit_all s
hook SessionStart sess1 >/dev/null || fail "session start hook failed"
echo "u=1" >> "$SAMPLE/app.py"; eq "unarmed -> allow" "$(hook Stop sess1)" ""; git -C "$SAMPLE" checkout -q app.py
arm sess1 || fail "arm hook failed"
eq "no work -> allow" "$(hook Stop sess1)" ""
echo "x=1" >> "$SAMPLE/app.py"
out=$(hook Stop sess1)
has block "$out" '"decision": "block"'; has block "$out" "Scenarios not green"; has block "$out" "scenarios.py"
eq "subagent still running -> wait, allow" "$(hook Stop sess1 false "" "$RUNNING")" ""
has "subagent finished -> block again" "$(hook Stop sess1 false "" '{"background_tasks":[]}')" "Scenarios not green"
eq "loop guard" "$(hook Stop sess1 true)" ""
python3 "$RUNNER" --repo "$SAMPLE" run >/dev/null || fail "runner not green"
out=$(hook Stop sess1); has "green, no report" "$out" '"decision": "block"'; has "green, no report" "$out" "## Finish: done"
hasnt "green, no report" "$out" "Scenarios not green"
echo "y=2" >> "$SAMPLE/app.py"; python3 "$RUNNER" --repo "$SAMPLE" run >/dev/null || fail "runner not green"
out=$(hook Stop sess1 false "$REPORT"); has "report, no verify command" "$out" '"decision": "block"'
has "report, no verify command" "$out" "no verify command was declared"; has "report, no verify command" "$out" "task-verify.py"
verify sess1
eq "fresh PASS + report -> allow" "$(hook Stop sess1 false "$REPORT")" ""
commit_all work
eq "commit after PASS + report -> allow" "$(hook Stop sess1)" ""
# the agent loads the skill itself: the installed PostToolUse hook (matcher Skill) arms the main agent's session only
SKILL='{"tool_name":"Skill","tool_input":{"skill":"ekit:orchestrate-agent"},"tool_response":{"success":true,"commandName":"ekit:orchestrate-agent"},"tool_use_id":"toolu_1"}'
SUB=$(jq -c '. + {agent_id:"ae01fe3509bce16e6",agent_type:"general-purpose"}' <<<"$SKILL")
[[ $(jq -r '.hooks.PostToolUse[0].matcher' "$SAMPLE/.claude/settings.json") == Skill ]] || fail "no PostToolUse Skill hook installed"
hook SessionStart main1 >/dev/null || fail "session start hook failed"; hook SessionStart sub1 >/dev/null || fail "session start hook failed"
eq "skill loaded by the main agent -> silent" "$(hook PostToolUse main1 false "" "$SKILL")" ""
eq "skill loaded by a subagent -> silent" "$(hook PostToolUse sub1 false "" "$SUB")" ""
echo "z=3" >> "$SAMPLE/app.py"
out=$(hook Stop main1); has "armed by the Skill tool -> block on work" "$out" '"decision": "block"'
eq "a subagent's Skill call leaves the session unarmed -> allow" "$(hook Stop sub1)" ""
[[ $(jq -r '.hooks | has("SubagentStop")' "$SAMPLE/.claude/settings.json") == false ]] || fail "SubagentStop gate installed"
echo "gate ok"
