# gate: Stop hook allows only on fresh PASS plus the finish report

- story: As a user with the kit installed, in a session started with /orchestrate-agent, or in one where the main agent loaded the orchestrate-agent skill itself, Claude cannot stop on unverified work in a repo with scenarios, and can once scenarios are green.
- covers: #9 scenario per deliverable (Stop gate); the gate allows the stop after a fresh PASS and the finish report; a commit keeps the PASS fresh; the main agent loading the orchestrate-agent skill (Skill tool) arms the gate, a subagent loading it does not; subagent stops are not gated; a stop while a subagent still runs is a wait, not gated
- steps:
  1. Sample repo with passing scenario `ok`; cloud/install.sh; fire the installed SessionStart hook (records baseline).
  2. Edit without /orchestrate-agent -> Stop allows (gate is orchestrate-only); revert; fire the installed UserPromptSubmit hook with `/orchestrate-agent` (arms the gate).
  2b. Stop hook, no work done -> allow (no output).
  3. Edit a file; Stop hook -> block ("Scenarios not green"), naming the runner.
  3b. Same Stop with a running subagent in `background_tasks` -> allow (a wait); with the list empty -> block again.
  4. stop_hook_active=true -> allow (loop guard).
  5. Run the runner -> PASS; Stop hook with no finish report -> block, asking for `## Finish: done`.
  6. Edit, run -> PASS; Stop hook whose last message is the finish report -> block (no verify command declared, naming `task-verify.py`).
  6b. Declare a verify command for the branch (no session id) and run it green with `scripts/task-verify.py`; the same Stop -> allow (no output).
  7. Commit the reported tree; Stop hook -> allow (the PASS and the report still fit the tree).
  7b. The agent loads the skill itself: new sessions `main1` and `sub1` (SessionStart each); fire the installed PostToolUse hook (matcher `Skill`) with the main agent's payload for `ekit:orchestrate-agent` in `main1`, and the same payload with `agent_id` (a subagent's) in `sub1`; both silent. Edit a file; Stop `main1` -> block (armed); Stop `sub1` -> allow (unarmed).
  8. The installed settings register no SubagentStop gate.
- expected: block JSON `{"decision":"block"...}` only in steps 3, 3b (empty list), 5, 6 and 7b (`main1`).
- children: stale-after-edit, failing-scenario
- feature: finish gate
