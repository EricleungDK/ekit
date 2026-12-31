"""hooks/hooks.json wires the push gate: a PreToolUse hook on the Bash tool runs scripts/push-gate.py through the same
python-finding command as every other hook (launcher.hook_command)."""
import json
import os
import unittest

import _kit

launcher = _kit.load("launcher")
HOOKS = os.path.join(_kit.ROOT, "hooks", "hooks.json")


def groups(event):
    with open(HOOKS, encoding="utf-8") as f:
        return json.load(f)["hooks"].get(event, [])


class PushGateHook(unittest.TestCase):
    def test_the_bash_tool_runs_the_push_gate_before_each_command(self):
        got = [(g.get("matcher"), [h["command"] for h in g["hooks"]]) for g in groups("PreToolUse")]
        self.assertEqual(got, [("Bash", [launcher.hook_command("push-gate.py")])])

    def test_the_gate_is_a_command_hook(self):
        (g,) = groups("PreToolUse")
        self.assertEqual([h["type"] for h in g["hooks"]], ["command"])

    def test_the_script_it_runs_ships(self):
        self.assertTrue(os.path.isfile(os.path.join(_kit.SCRIPTS, "push-gate.py")))


if __name__ == "__main__":
    unittest.main()
