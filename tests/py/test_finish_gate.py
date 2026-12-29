"""finish-gate.py in-process: the hook payload goes in on stdin, the runner is a fake, the decision comes out on stdout."""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import _kit

fg = _kit.load("finish-gate")
launcher = _kit.load("launcher")
tv = _kit.load("task-verify")


def transcript(tmp, mode="w"):
    """A transcript file the gate can open while it is being written: Windows will not open a NamedTemporaryFile twice."""
    return open(os.path.join(tmp, "t.jsonl"), mode)

DONE = "Work is in.\n\n## Finish: done\n| Criterion | Status | Evidence |"
BLOCKED = "## Finish: blocked\nBlocker: no token"


class Runner:
    """Stands in for scenarios.py: `tree` is the tree-hash answer, `check` the (rc, text) of `check`."""

    def __init__(self):
        self.tree, self.check, self.calls, self.repos = (0, "T0"), (0, ""), [], set()

    def __call__(self, repo, cmd):
        self.calls.append(cmd)
        self.repos.add(repo)
        return self.tree if cmd == "tree-hash" else self.check


class Verifier:
    """Stands in for `task-verify.py check`: `result` is its (rc, text)."""

    def __init__(self):
        self.result, self.calls = (0, ""), []

    def __call__(self, repo):
        self.calls.append(repo)
        return self.result


class GateCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.mkdir(self.repo)
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        self.runner, self.verifier = Runner(), Verifier()
        for p in (mock.patch.object(fg, "STATE", os.path.join(self.tmp.name, "state")),
                  mock.patch.object(fg, "runner", self.runner), mock.patch.object(fg, "verifier", self.verifier),
                  mock.patch.dict(os.environ, {"EKIT_PY": "python3"})):  # the Python the hook found
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def hook(self, *flags, session="s1", cwd=None, **payload):
        data = dict({"session_id": session, "cwd": cwd or self.repo}, **payload)
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(data))), mock.patch("sys.argv", ["finish-gate.py", *flags]), \
                contextlib.redirect_stdout(out):
            fg.main()
        return json.loads(out.getvalue()) if out.getvalue() else None

    def start(self, session="s1", arm=True):
        self.hook("--baseline", session=session)
        if arm:
            self.hook("--arm", session=session, prompt="/ekit:orchestrate-agent do x")

    def stop(self, msg=None, session="s1", **payload):
        if msg is not None:
            payload["last_assistant_message"] = msg
        return self.hook(session=session, hook_event_name=payload.pop("hook_event_name", "Stop"), **payload)

    def scenarios(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))

    def tearDown_state(self):
        """a fresh session state: the gate's files for this test gone"""
        shutil.rmtree(fg.STATE, ignore_errors=True)
        self.runner.tree, self.runner.check = (0, "T0"), (0, "")


class TestArm(GateCase):
    def test_an_unarmed_session_is_never_gated(self):
        self.start(arm=False)
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop())

    def test_only_a_prompt_that_starts_with_the_command_arms(self):
        for prompt, armed in (("/ekit:orchestrate-agent fix #3", True), ("  /orchestrate-agent x", True),
                              ("<command-name>/ekit:orchestrate-agent</command-name>", True),
                              ("why does /ekit:orchestrate-agent run?", False), ("/ekit:taste-it", False),
                              ("/ekit:orchestrate-agents", False), ("", False)):
            session = f"s-{abs(hash(prompt))}"
            self.hook("--baseline", session=session)
            self.assertIsNone(self.hook("--arm", session=session, prompt=prompt))
            self.runner.tree = (0, "T1")
            got = self.stop(session=session)
            self.runner.tree = (0, "T0")
            self.assertEqual(got is not None, armed, prompt)

    def skill_armed(self, session, **payload):
        """True when a PostToolUse payload, sent to --arm, arms the session (a stop on work then blocks)."""
        self.hook("--baseline", session=session)
        self.assertIsNone(self.hook("--arm", session=session, **payload))
        self.runner.tree = (0, "T1")
        got = self.stop(session=session)
        self.runner.tree = (0, "T0")
        return got is not None

    def test_the_main_agent_loading_the_skill_arms(self):
        # payloads captured from Claude Code 2.1.358: PostToolUse of the Skill tool, main agent
        for skill in ("ekit:orchestrate-agent", "orchestrate-agent", " ekit:orchestrate-agent\n"):
            self.assertTrue(self.skill_armed(
                f"m-{abs(hash(skill))}", hook_event_name="PostToolUse", tool_name="Skill",
                tool_input={"skill": skill}, tool_response={"success": True, "commandName": skill.strip()},
                tool_use_id="toolu_1"), skill)

    def test_a_subagent_loading_the_skill_never_arms(self):
        self.assertFalse(self.skill_armed(
            "sub", hook_event_name="PostToolUse", tool_name="Skill", tool_input={"skill": "ekit:orchestrate-agent"},
            tool_response={"success": True, "commandName": "ekit:orchestrate-agent"}, tool_use_id="toolu_1",
            agent_id="ae01fe3509bce16e6", agent_type="general-purpose"))

    def test_only_the_orchestrate_skill_loaded_by_the_skill_tool_arms(self):
        base = {"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_use_id": "toolu_1"}
        for n, (over, why) in enumerate((
                ({"tool_input": {"skill": "ekit:finish"}}, "another skill"),
                ({"tool_input": {"skill": "ekit:orchestrate-agents"}}, "a longer name"),
                ({"tool_input": {"skill": "ekit:taste-it"}}, "taste-it"),
                ({"tool_input": {"skill": "x:orchestrate-agent"}}, "another plugin's skill"),
                ({"tool_input": {"skill": "ekit:orchestrate-agent"}, "tool_name": "Bash"}, "another tool"),
                ({"tool_input": {"skill": "ekit:orchestrate-agent"}, "hook_event_name": "PreToolUse"}, "another event"),
                ({"tool_input": {"skill": "ekit:orchestrate-agent"}, "tool_response": {"success": False}}, "it failed"),
                ({"tool_input": {"command": "ekit:orchestrate-agent"}}, "no skill key"),
                ({"tool_input": {"skill": ["ekit:orchestrate-agent"]}}, "not a string"),
                ({"tool_input": "ekit:orchestrate-agent"}, "input not an object"))):
            self.assertFalse(self.skill_armed(f"n{n}", **dict(base, **over)), why)

    def test_a_prompt_that_is_missing_or_not_text_never_arms_and_never_crashes(self):
        for n, prompt in enumerate((None, 7, ["/ekit:orchestrate-agent x"], {"text": "/orchestrate-agent"}, [])):
            payload = {} if prompt is None else {"prompt": prompt}
            self.assertFalse(self.skill_armed(f"p{n}", hook_event_name="UserPromptSubmit", **payload), prompt)

    def armed_file(self, session):
        with open(os.path.join(fg.STATE, f"{session}.armed")) as f:
            return f.read()

    def test_the_armed_file_names_what_armed_the_session(self):
        self.hook("--arm", session="typed", hook_event_name="UserPromptSubmit", prompt="/ekit:orchestrate-agent x")
        self.assertEqual(self.armed_file("typed"), "prompt")
        self.hook("--arm", session="loaded", hook_event_name="PostToolUse", tool_name="Skill",
                  tool_input={"skill": "ekit:orchestrate-agent"}, tool_response={"success": True})
        self.assertEqual(self.armed_file("loaded"), "skill")

    def test_a_skill_payload_without_a_response_still_arms(self):
        self.assertTrue(self.skill_armed("r", hook_event_name="PostToolUse", tool_name="Skill",
                                         tool_input={"skill": "ekit:orchestrate-agent"}))


class TestWork(GateCase):
    def test_no_change_since_session_start_is_allowed(self):
        self.start()
        self.assertIsNone(self.stop())

    def test_work_without_a_report_blocks_once_per_tree(self):
        self.start()
        self.runner.tree = (0, "T1")
        out = self.stop("all done, trust me")
        self.assertEqual(out["decision"], "block")
        self.assertEqual(out["reason"], "[ekit] Work changed since session start and the last message is not a finish "
                                        "report. " + fg.ASK)
        self.assertIsNone(self.stop("all done, trust me"))
        self.runner.tree = (0, "T2")
        self.assertEqual(self.stop()["decision"], "block")

    def test_the_ask_names_the_report_header(self):
        self.assertIn("`## Finish: done` or `## Finish: blocked`", fg.ASK)

    def test_a_finish_report_allows_and_the_reported_tree_stays_allowed(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(DONE))
        self.assertIsNone(self.stop("answering a follow-up"))
        self.runner.tree = (0, "T2")
        self.assertEqual(self.stop("answering a follow-up")["decision"], "block")

    def test_a_blocked_report_allows_too(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(BLOCKED))

    def test_the_baseline_is_written_once_per_session(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.hook("--baseline")
        self.assertEqual(self.stop()["decision"], "block")

    def test_a_session_with_no_baseline_treats_the_tree_as_work(self):
        self.hook("--arm", prompt="/ekit:orchestrate-agent x")
        self.assertEqual(self.stop()["decision"], "block")

    def test_the_baseline_is_per_repo(self):
        other = os.path.join(os.path.realpath(self.tmp.name), "other")
        os.mkdir(other)
        subprocess.run(["git", "-C", other, "init", "-q"], check=True)
        self.start()
        self.runner.tree = (0, "OTHER")
        self.hook("--baseline", cwd=other)
        self.assertIsNone(self.hook(cwd=other, hook_event_name="Stop"))
        self.assertEqual(self.stop()["decision"], "block")

    def test_stop_hook_active_is_the_loop_guard(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(stop_hook_active=True))

    def test_loop_guard_and_subagent_stops_start_no_runner_process(self):
        self.start()
        del self.runner.calls[:]
        self.stop(stop_hook_active=True)
        self.stop(hook_event_name="SubagentStop")
        self.assertEqual(self.runner.calls, [])
        self.hook("--baseline", session="fresh", stop_hook_active=True)  # a session start always records its tree
        self.assertEqual(self.runner.calls, ["tree-hash"])

    def test_a_subagent_stop_is_never_gated(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(hook_event_name="SubagentStop"))

    def test_outside_a_git_repo_nothing_is_gated(self):
        self.start()
        with tempfile.TemporaryDirectory() as plain:
            self.assertIsNone(self.hook(cwd=plain, hook_event_name="Stop"))
        self.assertEqual(self.runner.calls, ["tree-hash"])  # the baseline only: the plain dir never reached the runner

    @unittest.skipIf(os.name == "nt", "a sh script named git on PATH: Windows runs no shebang script as a program")
    def test_a_git_that_fails_while_printing_a_path_is_no_repo(self):
        """Only git's exit status says there is a repo: a failing git's stdout is not a repo root, even the armed one's."""
        self.start()
        self.runner.tree = (0, "T1")  # work done: were the path taken as the repo, this stop would block
        bin_dir = os.path.join(self.tmp.name, "bin")
        os.mkdir(bin_dir)
        fake = os.path.join(bin_dir, "git")
        with open(fake, "w", newline="\n") as f:
            f.write(f"#!/bin/sh\nprintf '%s\\n' {shlex.quote(self.repo)}\nexit 128\n")
        os.chmod(fake, 0o755)
        with mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ["PATH"]}):
            self.assertIsNone(self.stop())
        self.assertEqual(self.runner.calls, ["tree-hash"])  # the baseline only: the stop never reached the runner

    def test_a_failed_baseline_hash_is_stored_empty_so_any_tree_counts_as_work(self):
        self.runner.tree = (3, "T0")  # the runner failed; whatever it printed is not a baseline
        self.start()
        self.runner.tree = (0, "T0")
        self.assertEqual(self.stop()["decision"], "block")

    def test_the_runner_is_asked_about_the_repo_root(self):
        self.scenarios()
        self.start()
        self.runner.tree = (0, "T1")
        self.stop(DONE)
        self.assertEqual(self.runner.repos, {self.repo})

    def test_the_state_kept_for_a_session_is_these_four_files(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.stop()          # blocked: gated
        self.stop(DONE)      # reported
        names = sorted(os.listdir(fg.STATE))
        self.assertEqual([n.split(".", 1)[1].rsplit("-", 1)[0] for n in names], ["armed", "gated", "reported", "sbase"])
        for n in names[1:]:
            self.assertRegex(n, r"^s1\.[a-z]+-[0-9a-f]{12}$")  # per repo: 12 hex of its path

    def test_a_failed_baseline_is_stored_as_the_empty_string(self):
        self.runner.tree = (3, "boom")
        self.start()
        (base,) = [n for n in os.listdir(fg.STATE) if ".sbase-" in n]
        with open(os.path.join(fg.STATE, base)) as f:
            self.assertEqual(f.read(), "")


def task(type="subagent", status="running"):
    """One `background_tasks` entry, as Claude Code sends it on a Stop payload."""
    return {"id": "a547f8e8e20894387", "type": type, "status": status, "description": "unit core", "agent_type": "general-purpose"}


class TestWaiting(GateCase):
    """A stop while a subagent still runs is a wait for its report: the session wakes again, so nothing is asked yet."""

    def test_a_stop_while_a_subagent_runs_is_not_gated(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop("waiting for the implementer", background_tasks=[task()]))

    def test_a_wait_does_not_use_up_the_ask_for_that_tree(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.stop(background_tasks=[task()])
        self.assertEqual(self.stop(background_tasks=[])["decision"], "block")

    def test_a_wait_is_allowed_while_the_scenarios_are_red(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "FAIL ok")
        self.assertIsNone(self.stop(background_tasks=[task()]))
        self.assertIn("Scenarios not green", self.stop()["reason"])

    def test_a_wait_starts_no_runner_process(self):
        self.start()
        del self.runner.calls[:]
        self.stop(background_tasks=[task()])
        self.assertEqual(self.runner.calls, [])

    def test_one_running_subagent_among_finished_tasks_is_a_wait(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(background_tasks=[task(status="completed"), task("shell"), task()]))

    def test_only_a_running_subagent_is_a_wait(self):
        """A subagent that finished wakes nothing, and a background shell (a dev server) may never end."""
        self.start()
        for n, tasks in enumerate(([task(status="completed")], [task(status="failed")], [task("shell")], [task("bash")], [])):
            self.runner.tree = (0, f"T{n + 1}")
            self.assertEqual(self.stop(background_tasks=tasks)["decision"], "block", tasks)

    def test_a_payload_without_readable_tasks_is_gated_as_before(self):
        self.start()
        for n, tasks in enumerate((None, "running", {"type": "subagent", "status": "running"}, ["subagent"], [None], [{}])):
            self.runner.tree = (0, f"T{n + 1}")
            self.assertEqual(self.stop(background_tasks=tasks)["decision"], "block", tasks)

    def test_an_unarmed_session_stays_silent_while_a_subagent_runs(self):
        self.start(arm=False)
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(background_tasks=[task()]))
        self.assertEqual(os.listdir(fg.STATE), [n for n in os.listdir(fg.STATE) if ".sbase-" in n])


class TestScenarios(GateCase):
    def test_a_plain_repo_never_runs_check(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.stop(DONE)
        self.assertNotIn("check", self.runner.calls)

    def test_scenarios_not_green_block_every_stop_even_with_a_done_report(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "stale: tree changed since run")
        for msg in (None, DONE, DONE):
            out = self.stop(msg)
            self.assertEqual(out["decision"], "block")
            self.assertTrue(out["reason"].startswith("[ekit] Scenarios not green: stale: tree changed since run. Run `python3 "),
                            out["reason"])
            self.assertIn(f"scenarios.py --repo {launcher.shown(self.repo)} run` and follow the taste-it skill "
                          "(ekit:taste-it). ", out["reason"])
            self.assertTrue(out["reason"].endswith(fg.ASK))

    def test_green_scenarios_still_need_the_report(self):
        self.scenarios()
        self.start()
        self.runner.tree = (0, "T1")
        out = self.stop()
        self.assertIn("not a finish report", out["reason"])
        self.assertNotIn("Scenarios not green", out["reason"])
        self.assertIsNone(self.stop())

    def test_green_scenarios_and_a_report_allow(self):
        self.scenarios()
        self.start()
        self.runner.tree = (0, "T1")
        self.assertIsNone(self.stop(DONE))
        self.assertIn("check", self.runner.calls)

    def test_an_ekit_dir_without_scenarios_is_a_plain_repo(self):
        os.makedirs(os.path.join(self.repo, ".ekit"))
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "no results")
        self.assertIsNone(self.stop(DONE))
        self.assertNotIn("check", self.runner.calls)

    def test_a_blocked_report_needs_no_pass(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "last run FAIL")
        self.assertIsNone(self.stop(BLOCKED))
        self.assertNotIn("check", self.runner.calls)
        self.assertIsNone(self.stop("a later turn"))

    def test_the_pre_rename_scenarios_dir_counts(self):
        os.makedirs(os.path.join(self.repo, ".ek", "scenarios"))
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "no results: run scenarios")
        self.assertIn("Scenarios not green: no results", self.stop(DONE)["reason"])

    def test_a_runner_error_blocks_with_its_last_line(self):
        self.scenarios()
        self.start()
        self.runner.tree = (3, "Traceback (most recent call last):\n  File x\nValueError: boom")
        out = self.stop(DONE)
        self.assertTrue(out["reason"].startswith("[ekit] scenario runner error: ValueError: boom. Run `python3 "), out["reason"])
        self.runner.tree = (2, "")
        self.assertIn("scenario runner error: exit 2. ", self.stop(DONE)["reason"])

    def test_a_runner_that_cannot_run_here_says_so_and_takes_a_blocked_report(self):
        self.scenarios()
        self.start()
        self.runner.tree = (3, "Traceback (most recent call last):\nOSError: no bash")
        out = self.stop(DONE)
        self.assertIn("It cannot run on this host → `## Finish: blocked`, naming it as verification debt.",
                      out["reason"])
        out = self.stop(BLOCKED)
        self.assertEqual(out["reason"], "[ekit] A blocked report names its verification debt: the scenario runner "
                                        "(scenarios.py cannot run on this host). Name them, then stop.")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: the scenario runner cannot run here"))

    def test_a_runner_error_owes_its_debt_whatever_its_exit_code(self):
        """exit 1 is an error too: what the runner printed is no tree, so the owed debt is the one the blocked report names"""
        self.scenarios()
        self.start()
        self.runner.tree = (1, "OSError: no bash")
        self.stop(DONE)
        self.assertEqual(self.stop(BLOCKED)["reason"], "[ekit] A blocked report names its verification debt: the "
                         "scenario runner (scenarios.py cannot run on this host). Name them, then stop.")

    def test_the_runner_debt_is_named_only_in_the_debt_block(self):
        self.scenarios()
        self.start()
        self.runner.tree = (3, "OSError: no bash")
        self.stop(DONE)
        self.assertEqual(self.stop("## Finish: blocked\nBlocker: the scenarios will not start\nVerification debt: "
                                   "none")["decision"], "block")
        self.assertIsNone(self.stop("## Finish: blocked\nBlocker: x\nVerification debt: scenarios.py cannot run "
                                    "here (no bash)"))

    def test_scenarios_this_host_cannot_run_say_so_and_take_a_blocked_report(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "cannot run here: one: bash is not on this machine (env)")
        out = self.stop(DONE)
        self.assertTrue(out["reason"].startswith(
            "[ekit] Scenarios cannot run on this host: one: bash is not on this machine (env). Give `## Finish: "
            "blocked`, naming the scenarios as verification debt. "), out["reason"])
        self.assertIn("`one`", self.stop(BLOCKED)["reason"])
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: scenario one (no bash here)"))

    def test_a_scenario_debt_is_found_again_for_changed_files(self):
        for d in (".ekit", ".ek"):
            with self.subTest(dir=d):
                self.tearDown_state()
                os.makedirs(os.path.join(self.repo, d, "scenarios"), exist_ok=True)
                self.start()
                self.runner.tree, self.runner.check = (0, "T1"), (1, "cannot run here: one: bash is not on this "
                                                                     "machine (env)")
                self.stop(DONE)
                self.runner.tree = (0, "T2")  # a file touched; the scenario still cannot run here
                self.assertIn("`one`", self.stop(BLOCKED)["reason"])
                self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: scenario one → no bash → a host with bash"))
                shutil.rmtree(os.path.join(self.repo, d))

    def test_each_scenario_this_host_cannot_run_is_to_be_named(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (1, "cannot run here: a/b: bash is not on this machine (env); "
                                                             "c: bash is not on this machine (env)")
        self.stop(DONE)
        self.assertEqual(self.stop(BLOCKED + "\nVerification debt: a/b")["reason"],
                         "[ekit] A blocked report names its verification debt: `c`. Name them, then stop.")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: a/b and c"))

    def test_the_debt_ids_come_from_checks_first_line_only(self):
        """#187: check prints the driving guide and `no scenario: <name>` lines after its verdict; a `; ` in a feature
        name or a proof id there names no scenario"""
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (
            1, "cannot run here: win: PowerShell is not on this machine (env)\n0 of 1 features working\n"
               "driving guide: draft (proof scenario 'a; b' does not exist)\nno scenario: import; export")
        self.stop(DONE)
        self.assertEqual(self.stop(BLOCKED)["reason"],
                         "[ekit] A blocked report names its verification debt: `win`. Name them, then stop.")
        self.runner.tree = (0, "T2")  # a file touched: the debt is found again (host_debt), from the first line too
        self.assertEqual(self.stop(BLOCKED)["reason"],
                         "[ekit] A blocked report names its verification debt: `win`. Name them, then stop.")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: win → no PowerShell → a host with pwsh"))

    def test_debt_found_again_names_each_scenario_and_each_verify_command_this_host_cannot_run(self):
        """a reason holding `: ` stays out of its scenario's id; host_debt keeps the scenarios and the commands alike"""
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (
            1, "cannot run here: a/b: bash: not found (env); c: PowerShell is not on this machine (env)")
        self.verifier.result = (1, "`pytest -q`: n/a (env): its shell zsh is not on this machine")
        self.stop(DONE)
        self.runner.tree = (0, "T2")  # a file touched: the debt is found again, scenarios and commands together
        self.assertEqual(self.stop(BLOCKED)["reason"], "[ekit] A blocked report names its verification debt: `a/b`, "
                                                       "`c`, `pytest -q`. Name them, then stop.")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: a/b, c and pytest -q → no shells → elsewhere"))

    def test_a_check_error_is_a_runner_error_not_a_red_scenario(self):
        self.scenarios()
        self.start()
        self.runner.tree, self.runner.check = (0, "T1"), (3, "cannot hash the working tree: x")
        out = self.stop(DONE)
        self.assertIn("scenario runner error: cannot hash the working tree: x. ", out["reason"])
        self.assertNotIn("Scenarios not green", out["reason"])
        self.runner.check = (2, "")
        self.assertIn("scenario runner error: exit 2. ", self.stop(DONE)["reason"])


class TestScenariosThisHostCannotRun(GateCase):
    """#59 with the real runner (in-process): a run.ps1 on a host with no PowerShell, or a run.sh with no bash, is
    not run here; the gate asks for `## Finish: blocked` naming it, and takes that, never a done."""

    def setUp(self):
        super().setUp()
        from scripts import scenarios
        self.scen = scenarios
        for p in (mock.patch.object(fg, "runner", self.real_runner),
                  mock.patch.object(scenarios.shells, "find", return_value=None),  # no bash, no PowerShell here
                  mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.tmp.name, "scen")})):
            p.start()
            self.addCleanup(p.stop)

    def real_runner(self, repo, cmd):
        r = _kit.run_cli(["--repo", repo, cmd], main=self.scen.main)
        return r.returncode, (r.stdout.strip() or r.stderr.strip())

    def scenario(self, sid, run_file, text="exit 0\n"):
        d = os.path.join(self.repo, ".ekit", "scenarios", sid)
        os.makedirs(d)
        for name, body in (("SCENARIO.md", "- story: s\n"), (run_file, text)):
            with open(os.path.join(d, name), "w") as f:
                f.write(body)

    def test_a_run_ps1_with_no_powershell_takes_blocked_naming_it_never_done(self):
        self.scenario("win", "run.ps1")
        self.scenario("posix", "run.sh")
        self.scenario("any", "run.py", "pass\n")
        self.start()
        with open(os.path.join(self.repo, "work.txt"), "w") as f:
            f.write("work\n")
        self.assertEqual(self.real_runner(self.repo, "run")[0], 1)
        self.verifier.result = (0, "")
        out = self.stop(DONE)
        self.assertTrue(out["reason"].startswith(
            "[ekit] Scenarios cannot run on this host: posix: bash is not on this machine (env); win: PowerShell is "
            "not on this machine (env). Give `## Finish: blocked`, naming the scenarios as verification debt. "),
            out["reason"])
        self.assertEqual(self.stop(BLOCKED + "\nVerification debt: scenario posix (no bash here)")["reason"],
                         "[ekit] A blocked report names its verification debt: `win`. Name them, then stop.")
        self.assertEqual(self.stop(DONE)["decision"], "block")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt:\n- posix: no bash here\n- win: no PowerShell here"))


    def test_files_changed_after_a_run_with_a_not_run_scenario_are_not_green_not_host_debt(self):
        self.scenario("win", "run.ps1")
        self.scenario("any", "run.py", "pass\n")
        self.start()
        self.assertEqual(self.real_runner(self.repo, "run")[0], 1)
        with open(os.path.join(self.repo, ".ekit", "scenarios", "any", "run.py"), "w") as f:
            f.write("raise SystemExit(1)\n")  # a rerun would FAIL any: the run on record says nothing about it
        self.verifier.result = (0, "")
        out = self.stop(DONE)
        self.assertTrue(out["reason"].startswith("[ekit] Scenarios not green: stale: tree changed since run. "),
                        out["reason"])
        self.assertNotIn("cannot run on this host", out["reason"])


class TestVerifyCommands(GateCase):
    """A `done` report stands only when every verify command of the checkout passed on the files as they are."""

    def test_a_verify_command_this_host_cannot_run_says_so_and_takes_a_blocked_report(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.verifier.result = (1, "`npm test`: n/a (env): its shell zsh is not on this machine")
        out = self.stop(DONE)
        self.assertIn("A verify command cannot run on this host: `npm test`: n/a (env): its shell zsh is not on this "
                      "machine. Give `## Finish: blocked`, naming it as verification debt.", out["reason"])
        self.assertIn("`npm test`", self.stop(BLOCKED)["reason"])
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: `npm test` (no zsh here)"))

    def owe_pytest(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.verifier.result = (1, "`pytest -q`: n/a (env): its shell zsh is not on this machine")
        self.stop(DONE)

    def test_an_unnamed_blocked_report_never_passes_not_even_on_the_retry(self):
        self.owe_pytest()
        self.assertEqual(self.stop(BLOCKED)["decision"], "block")
        self.assertEqual(self.stop(BLOCKED, stop_hook_active=True)["decision"], "block")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: `pytest -q`", stop_hook_active=True))

    def test_a_command_named_outside_the_debt_block_is_not_named(self):
        self.owe_pytest()
        done_row = "## Finish: blocked\n| Criterion | Status | Evidence |\n|---|---|---|\n| Done | ✅ | `pytest -q` |\n"
        self.assertEqual(self.stop(done_row + "Verification debt: none\nOpen: none")["decision"], "block")
        self.assertIsNone(self.stop(done_row + "Verification debt:\n- `pytest -q`: no zsh here\nOpen: none"))

    def test_the_debt_goes_with_its_tree(self):
        self.owe_pytest()
        self.runner.tree = (0, "T2")  # a later turn's work
        self.verifier.result = (0, "")
        self.assertIsNone(self.stop(DONE))
        self.runner.tree = (0, "T3")
        self.assertIsNone(self.stop(BLOCKED))

    def test_a_blocked_report_on_a_tree_does_not_make_a_later_done_on_it_true(self):
        """done blocked (a real red) → blocked accepted → done on the same tree: verify runs again, still red"""
        self.start()
        self.runner.tree = (0, "T1")
        self.verifier.result = (1, "`npm test`: the run exited 1")
        self.assertEqual(self.stop(DONE)["decision"], "block")
        self.assertIsNone(self.stop(BLOCKED))
        out = self.stop(DONE)
        self.assertEqual(out["decision"], "block")
        self.assertIn("`npm test`: the run exited 1", out["reason"])
        self.verifier.result = (0, "")
        self.assertIsNone(self.stop(DONE))
        self.assertIsNone(self.stop("later"))  # a reported done tree stays allowed

    def test_a_repeated_done_report_on_files_already_reported_done_stands(self):
        """a verify command declared after the accepted report is red until it is run: only changed files ask for it"""
        self.work()
        self.assertIsNone(self.stop(DONE))
        self.verifier.result = (1, "`npm test`: no run recorded")
        self.assertIsNone(self.stop(DONE))
        self.runner.tree = (0, "T2")
        self.assertIn("`npm test`: no run recorded", self.stop(DONE)["reason"])

    def test_a_done_report_kept_by_an_older_ekit_as_a_bare_tree_still_stands(self):
        """before the kind was kept, the state file held the tree alone: an update mid-session keeps the report"""
        self.work()
        self.assertIsNone(self.stop(DONE))
        (reported,) = [n for n in os.listdir(fg.STATE) if ".reported-" in n]
        with open(os.path.join(fg.STATE, reported), "w") as f:
            f.write("T1")
        self.verifier.result = (1, "`npm test`: no run recorded")
        self.assertIsNone(self.stop(DONE))
        self.runner.tree = (0, "T2")
        self.assertIn("`npm test`: no run recorded", self.stop(DONE)["reason"])

    def test_on_the_same_files_the_owed_debt_stands_without_asking_the_verifier_again(self):
        self.owe_pytest()
        self.verifier.result, calls = (0, ""), len(self.verifier.calls)  # the tree is still T1
        self.assertIn("`pytest -q`", self.stop(BLOCKED)["reason"])
        self.assertEqual(len(self.verifier.calls), calls)

    def test_a_change_of_files_re_derives_the_debt_it_does_not_drop_it(self):
        self.owe_pytest()
        self.runner.tree = (0, "T2")  # a file touched; pytest -q still cannot run here
        self.assertIn("`pytest -q`", self.stop(BLOCKED)["reason"])
        self.assertEqual(self.stop(DONE)["decision"], "block")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: `pytest -q` → no zsh here → a host with zsh"))
        self.verifier.result = (0, "")  # the debt gone on a later tree: nothing to name
        self.runner.tree = (0, "T3")
        self.assertIsNone(self.stop(BLOCKED))

    def test_the_debt_block_is_one_item_per_line_and_none_never_names_it(self):
        self.owe_pytest()
        head = "## Finish: blocked\nBlocker: x\n"
        for msg in (head + "Verification debt: none (`pytest -q` passed)",
                    head + "Verification debt:\n```\npytest -q\n```",
                    head + "Verification debt:\n> pytest -q → no zsh",
                    head + "Verification debt: none\nOpen: `pytest -q` later"):
            with self.subTest(msg=msg):
                self.assertEqual(self.stop(msg)["decision"], "block")
        self.assertIsNone(self.stop(head + "Verification debt:\n- Pytest -Q: no zsh → rerun where zsh is\nOpen: none"))

    def test_a_debt_line_inside_a_fence_is_not_the_reports(self):
        head = "## Finish: blocked\nBlocker: x\n"
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                self.owe_pytest()  # again: the named report before met it
                quoted = f"{fence}\nVerification debt: `pytest -q` → no zsh\n{fence}\n"
                self.assertEqual(self.stop(head + quoted + "Verification debt: none")["decision"], "block")
                self.assertIsNone(self.stop(head + quoted + "Verification debt: `pytest -q` → no zsh"))

    def test_the_debt_found_again_holds_only_what_this_host_cannot_run_now(self):
        """a repo with .ekit/ but no scenarios (and a cwd that has some), or scenarios that failed for real: only the
        verify command is owed on the changed files"""
        os.makedirs(os.path.join(self.repo, ".ekit"))
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        os.chdir(_kit.ROOT)  # a dir that holds .ekit/scenarios: the repo's are asked about, not the cwd's
        self.owe_pytest()
        self.runner.tree, self.runner.check = (0, "T2"), (1, "cannot run here: one: bash is not on this machine (env)")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: `pytest -q` → no zsh → a host with zsh"))
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))
        self.runner.check = (0, "")
        self.owe_pytest()
        self.runner.tree, self.runner.check = (0, "T4"), (1, "stale: tree changed since run")
        self.assertIsNone(self.stop(BLOCKED + "\nVerification debt: `pytest -q` → no zsh → a host with zsh"))

    def test_an_indented_quote_or_a_none_in_any_case_names_nothing(self):
        self.owe_pytest()
        head = "## Finish: blocked\nBlocker: x\nVerification debt:\n"
        for item in ("   > pytest -q → no zsh", "None (`pytest -q` passed)", "NONE: `pytest -q`"):
            with self.subTest(item=item):
                self.assertEqual(self.stop(head + item)["decision"], "block")
        self.assertIsNone(self.stop(head + "nonexistent zsh: `pytest -q` → a host with zsh"))  # not "none"


    def test_one_real_red_among_the_n_a_ones_is_fixed_not_reported_blocked(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.verifier.result = (1, "`exit 3`: the run exited 3\n`npm test`: n/a (env): its shell zsh is not on this "
                                   "machine")
        out = self.stop(DONE)
        self.assertTrue(out["reason"].startswith("[ekit] Verify commands not green for the current files: "),
                        out["reason"])
        self.assertIn("fix what it shows", out["reason"])
        self.assertIsNone(self.stop(BLOCKED))  # no debt asked for: a blocked report is the agent's call

    def test_n_a_in_a_commands_own_text_is_not_n_a(self):
        self.start()
        self.runner.tree = (0, "T1")
        self.verifier.result = (1, "`echo n/a (env)`: the run exited 1")
        self.assertIn("fix what it shows", self.stop(DONE)["reason"])

    def work(self):
        self.start()
        self.runner.tree = (0, "T1")

    def test_a_done_report_with_commands_not_green_blocks_every_stop(self):
        self.work()
        self.verifier.result = (1, "`pytest -q`: the run exited 1")
        for _ in range(2):
            out = self.stop(DONE)
            self.assertEqual(out["decision"], "block")
        self.assertEqual(out["reason"], (
            "[ekit] Verify commands not green for the current files: `pytest -q`: the run exited 1. Run each with "
            f"`python3 {launcher.shown(os.path.join(_kit.SCRIPTS, 'task-verify.py'))} --repo {launcher.shown(self.repo)} "
            "run -- <command>`, fix what "
            "it shows, then give the finish report again. It cannot pass here → `## Finish: blocked`."))
        self.assertEqual(self.verifier.calls[-1], self.repo)

    def test_a_done_report_on_a_branch_without_a_command_gets_the_declare_call(self):
        self.work()
        self.verifier.result = (4, "no verify command was declared for branch `main`")
        self.assertEqual(self.stop(DONE)["reason"], (
            "[ekit] A done report needs verify commands: no verify command was declared for branch `main`. "
            "Declare the units' commands and the full suite for the whole job, each with "
            f"`python3 {launcher.shown(os.path.join(_kit.SCRIPTS, 'task-verify.py'))} --repo "
            f"{launcher.shown(self.repo)} "
            "declare -- <command>`, run each with `run -- <command>` in place of `declare`, then give the finish "
            "report again."))

    def test_a_verifier_that_fails_blocks_with_what_it_said(self):
        self.work()
        self.verifier.result = (2, "task-verify: not a git repo: /x")
        self.assertIn("Verify commands not green for the current files: task-verify: not a git repo: /x. Run each",
                      self.stop(DONE)["reason"])

    def test_a_done_report_with_green_commands_allows(self):
        self.work()
        self.assertIsNone(self.stop(DONE))
        self.assertEqual(len(self.verifier.calls), 1)

    def test_a_blocked_report_needs_no_green_command(self):
        self.work()
        self.verifier.result = (1, "x")
        self.assertIsNone(self.stop(BLOCKED))
        self.assertEqual(self.verifier.calls, [])

    def test_without_a_report_the_ask_is_the_report(self):
        self.work()
        self.verifier.result = (1, "x")
        self.assertIn("not a finish report", self.stop("still working")["reason"])
        self.assertEqual(self.verifier.calls, [])

    def test_a_tree_reported_while_red_is_not_remembered_as_reported(self):
        self.work()
        self.verifier.result = (1, "x")
        self.stop(DONE)
        self.verifier.result = (0, "")
        self.assertEqual(self.stop("later turn")["decision"], "block")

    def test_red_scenarios_are_named_before_the_commands(self):
        self.work()
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))
        self.runner.check = (1, "last run FAIL")
        self.verifier.result = (1, "x")
        self.assertIn("Scenarios not green", self.stop(DONE)["reason"])


class TestRetry(GateCase):
    """The stop right after a block has stop_hook_active set. It lets a stop without a `done` report through (the
    ask for the report is one nudge), never a `done` report whose checks are red: saying done twice proves nothing."""

    def work(self):
        self.start()
        self.runner.tree = (0, "T1")

    def test_a_repeated_done_report_with_red_commands_is_blocked_again(self):
        self.work()
        self.verifier.result = (1, "`pytest -q`: the run exited 1")
        self.assertEqual(self.stop(DONE)["decision"], "block")
        for _ in range(3):
            out = self.stop(DONE, stop_hook_active=True)
            self.assertEqual(out["decision"], "block")
            self.assertIn("Verify commands not green for the current files: `pytest -q`: the run exited 1", out["reason"])

    def test_a_repeated_done_report_with_red_scenarios_is_blocked_again(self):
        self.work()
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))
        self.runner.check = (1, "stale: tree changed since run")
        self.assertEqual(self.stop(DONE)["decision"], "block")
        out = self.stop(DONE, stop_hook_active=True)
        self.assertIn("Scenarios not green: stale: tree changed since run", out["reason"])

    def test_a_done_report_on_the_retry_stands_once_the_checks_are_green(self):
        self.work()
        self.verifier.result = (1, "x")
        self.stop(DONE)
        self.verifier.result = (0, "")
        self.assertIsNone(self.stop(DONE, stop_hook_active=True))
        self.assertIsNone(self.stop("a later turn"))  # the tree is remembered as reported

    def test_a_blocked_report_on_the_retry_is_the_way_out(self):
        self.work()
        self.verifier.result = (1, "x")
        self.stop(DONE)
        self.assertIsNone(self.stop(BLOCKED, stop_hook_active=True))
        self.assertEqual(len(self.verifier.calls), 1)

    def test_a_retry_without_a_report_is_let_through_and_asks_nothing(self):
        self.work()
        self.verifier.result = (1, "x")
        self.assertIsNone(self.stop("still thinking", stop_hook_active=True))
        self.assertEqual(self.verifier.calls, [])

    def test_a_subagents_done_report_is_never_gated(self):
        self.work()
        self.verifier.result = (1, "x")
        self.assertIsNone(self.stop(DONE, hook_event_name="SubagentStop"))
        self.assertIsNone(self.stop(DONE, hook_event_name="SubagentStop", stop_hook_active=True))

    def test_a_done_report_while_a_subagent_runs_waits_on_the_retry_too(self):
        self.work()
        self.verifier.result = (1, "x")
        running = [{"type": "subagent", "status": "running"}]
        self.assertIsNone(self.stop(DONE, stop_hook_active=True, background_tasks=running))


class TestRunnerNotInstalled(GateCase):
    """#117: a verify command whose test runner is not installed holds a done report, and the reason names the fix;
    task-verify answers in-process here, from its own record of the run."""

    def task_verify(self, *argv):
        """(exit code, stdout) of task-verify.py with these words, in this repo"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["task-verify.py", "--repo", self.repo, *argv]), \
                mock.patch.dict(os.environ, {"EKIT_SHELL": "bash"}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = tv.main()
        return rc, out.getvalue().strip()

    def gate_on(self, cmd):
        self.start()
        self.runner.tree = (0, "T1")
        self.task_verify("declare", "--", cmd)
        self.task_verify("run", "--", cmd)
        with mock.patch.object(fg, "verifier", lambda repo: self.task_verify("check")):
            return self.stop(DONE)

    def test_a_python_runner_not_installed_names_what_to_install(self):
        py = os.path.basename(sys.executable)  # a plain word, its folder first on PATH below
        os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
        out = self.gate_on(f"{py} -m ekit_absent_runner -q")
        self.assertEqual(out["decision"], "block")
        self.assertIn(f"A verify command cannot run on this host: `{py} -m ekit_absent_runner -q`: n/a (env): install "
                      f"module ekit_absent_runner for {py} (that Python finds no ekit_absent_runner). Give `## Finish: "
                      "blocked`", out["reason"])
        self.assertNotIn("exited", out["reason"])

    def test_an_installed_runner_that_fails_is_not_green(self):
        with open(os.path.join(self.repo, "ekit_runner.py"), "w") as f:
            f.write("import ekit_absent_dep\n")
        os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
        out = self.gate_on(f"{os.path.basename(sys.executable)} -m ekit_runner")
        self.assertIn("Verify commands not green for the current files: ", out["reason"])
        self.assertIn("-m ekit_runner`: the run exited 1", out["reason"])


class TestWhoseRun(GateCase):
    """#298: a done report in a linked worktree rests on that worktree's own runs; in the main checkout a unit's pass may
    stand for one. task-verify answers in-process, from its own record of the runs. The command passed in `good`."""

    OK = "test -f ok.txt"

    def setUp(self):
        super().setUp()
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")
        self.verify("declare", self.repo)
        self.good = self.worktree("good")
        open(os.path.join(self.good, "ok.txt"), "w").close()
        verifier = mock.patch.object(fg, "verifier", lambda repo: self.verify("check", repo))
        verifier.start()
        self.addCleanup(verifier.stop)

    def git(self, repo, *args):
        subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                       capture_output=True)

    def worktree(self, name):
        wt = os.path.join(os.path.dirname(self.repo), name)
        self.git(self.repo, "worktree", "add", "-q", "-b", name, wt)
        self.verify("declare", wt)
        return wt

    def verify(self, verb, repo):
        """(exit code, stdout) of `task-verify.py <verb>` in `repo`, about the command OK"""
        out = io.StringIO()
        argv = ["task-verify.py", "--repo", repo, verb] + ([] if verb == "check" else ["--", self.OK])
        with mock.patch("sys.argv", argv), mock.patch.dict(os.environ, {"EKIT_SHELL": "bash"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = tv.main()
        return rc, out.getvalue().strip()

    def done(self, repo):
        """why the Stop gate blocks a done report at the end of a session's work in `repo`: empty when it does not"""
        session = os.path.basename(repo)
        self.hook("--arm", session=session, cwd=repo, prompt="/ekit:orchestrate-agent do x")
        return (self.stop(DONE, session=session, cwd=repo) or {}).get("reason", "")

    def test_a_linked_worktree_whose_run_failed_is_blocked_whatever_another_one_recorded(self):
        bad = self.worktree("bad")
        self.assertEqual(self.verify("run", bad)[0], 1)
        self.assertIn("`test -f ok.txt`: the run exited 1. Run each with", self.done(bad))
        self.assertEqual(self.verify("run", self.good)[0], 0)
        self.assertIn("`test -f ok.txt`: the run exited 1. Run each with", self.done(bad))

    def test_a_linked_worktree_that_never_ran_it_is_blocked_whatever_another_one_recorded(self):
        self.assertEqual(self.verify("run", self.good)[0], 0)
        self.assertIn("`test -f ok.txt`: no run recorded. Run each with", self.done(self.worktree("new")))
        self.assertEqual(self.done(self.good), "")

    def test_the_main_checkout_is_let_through_by_a_units_pass_but_not_past_its_own_failed_run(self):
        self.assertEqual(self.verify("run", self.good)[0], 0)
        self.assertEqual(self.done(self.repo), "")
        self.assertEqual(self.verify("run", self.repo)[0], 1)
        self.runner.tree = (0, "T1")  # the gate asks again: a done report it took on T0 stands
        self.assertIn("`test -f ok.txt`: the run exited 1. Run each with", self.done(self.repo))


class TestVerifierProcess(unittest.TestCase):
    """fg.verifier for real: it asks task-verify.py about the checkout's commands in the repo."""

    def test_it_reports_check_for_the_checkouts_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(os.path.realpath(tmp), "repo")
            os.mkdir(repo)
            subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True)
            tv = os.path.join(_kit.SCRIPTS, "task-verify.py")
            with mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(tmp, "state"), "EKIT_SHELL": "bash"}):
                self.assertEqual(fg.verifier(repo), (4, "no verify command was declared for branch `main`"))
                subprocess.run([sys.executable, "-I", tv, "--repo", repo, "declare", "--", "true"], capture_output=True,
                               check=True)
                self.assertEqual(fg.verifier(repo), (1, "`true`: no run recorded"))
                subprocess.run([sys.executable, "-I", tv, "--repo", repo, "run", "--", "true"], capture_output=True, check=True)
                self.assertEqual(fg.verifier(repo), (0, "`true`: passed on these files"))


class TestReport(unittest.TestCase):
    def kind(self, msg):
        return fg.report_kind({"last_assistant_message": msg})

    def test_the_header_is_read_at_any_heading_level_and_case(self):
        self.assertEqual(self.kind("## Finish: done"), "done")
        self.assertEqual(self.kind("intro\n\n### finish: Blocked\nBlocker: x"), "blocked")
        self.assertEqual(self.kind("# Finish:done"), "done")
        self.assertEqual(self.kind("   ## Finish: done"), "done")

    def test_only_a_heading_line_counts(self):
        for msg in ("Finish: done", "I will write ## Finish: done next", "## Finish: doneish", "## Finishing: done",
                    "    ## Finish: done", "## Finish: maybe", ""):
            self.assertIsNone(self.kind(msg), msg)

    def test_the_transcript_is_read_when_the_payload_has_no_message(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp) as f:
            rows = [
                {"type": "user", "message": {"content": "/ekit:orchestrate-agent x"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "## Finish: done\nold"}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
                {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "## Finish: done"}]}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Summary."},
                                                              {"type": "tool_use", "name": "x"}]}},
            ]
            f.write("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
            f.flush()
            data = {"transcript_path": f.name}
            self.assertEqual(fg.last_message(data), "Summary.")
            self.assertIsNone(fg.report_kind(data))
            f.write(json.dumps({"type": "assistant", "message": {"content": "## Finish: blocked\nBlocker: x"}}) + "\n")
            f.flush()
            self.assertEqual(fg.last_message(data), "Summary.\n## Finish: blocked\nBlocker: x")
            self.assertEqual(fg.report_kind(data), "blocked")

    def test_text_blocks_are_joined_by_newlines_and_other_content_is_empty(self):
        self.assertEqual(fg._text([{"type": "text", "text": "a"}, {"type": "tool_use"}, {"type": "text"}, "x",
                                   {"type": "text", "text": "b"}]), "a\n\nb")
        self.assertEqual(fg._text("plain"), "plain")
        self.assertEqual(fg._text(None), "")
        self.assertEqual(fg._text({"type": "text", "text": "not a list"}), "")

    def test_an_empty_payload_message_falls_back_to_the_transcript(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp) as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": "## Finish: done"}}) + "\n")
            f.flush()
            self.assertEqual(fg.last_message({"last_assistant_message": "", "transcript_path": f.name}), "## Finish: done")

    def test_a_sidechain_entry_between_two_parts_of_the_message_is_skipped_not_the_end(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp) as f:
            rows = [{"type": "assistant", "message": {"content": "## Finish: blocked"}},
                    {"type": "assistant", "isSidechain": True, "message": {"content": "subagent chatter"}},
                    ["not", "a", "dict"],
                    {"type": "assistant", "message": {"content": "Blocker: x"}}]
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")
            f.flush()
            self.assertEqual(fg.last_message({"transcript_path": f.name}), "## Finish: blocked\nBlocker: x")

    def test_bytes_that_are_not_utf8_in_the_transcript_do_not_crash_the_read(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp, "wb") as f:
            f.write(b"\xff\xfe garbage line\n")
            f.write(json.dumps({"type": "assistant", "message": {"content": "## Finish: done"}}).encode() + b"\n")
            f.flush()
            self.assertEqual(fg.report_kind({"transcript_path": f.name}), "done")

    def test_the_payload_message_wins_over_the_transcript(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp) as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": "## Finish: done"}}) + "\n")
            f.flush()
            self.assertEqual(fg.last_message({"last_assistant_message": "hello", "transcript_path": f.name}), "hello")

    def test_no_message_and_no_transcript_is_empty(self):
        self.assertEqual(fg.last_message({}), "")
        self.assertEqual(fg.last_message({"transcript_path": "/nonexistent/ekit.jsonl", "last_assistant_message": ""}), "")

    def test_only_the_tail_of_a_long_transcript_is_read(self):
        with tempfile.TemporaryDirectory() as tmp, transcript(tmp) as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": "## Finish: done"}}) + "\n")
            f.write(json.dumps({"type": "assistant", "message": {"content": "x" * (fg.TAIL + 10)}}) + "\n")
            f.flush()
            self.assertIsNone(fg.report_kind({"transcript_path": f.name}))


class TestPrune(GateCase):
    def test_the_window_is_keep_days_to_the_second(self):
        now = 1_800_000_000
        os.makedirs(fg.STATE)
        for name, extra in (("at.armed", 0), ("past.armed", 1)):
            p = os.path.join(fg.STATE, name)
            open(p, "w").close()
            os.utime(p, (now - fg.KEEP_DAYS * 86400 - extra,) * 2)
        with mock.patch.object(fg.time, "time", return_value=now):
            fg.prune()
        self.assertEqual(os.listdir(fg.STATE), ["at.armed"])

    def test_session_start_drops_state_older_than_the_keep_window(self):
        self.start(session="old")
        state = fg.STATE
        old = time.time() - (fg.KEEP_DAYS + 1) * 86400
        for name in os.listdir(state):
            os.utime(os.path.join(state, name), (old, old))
        self.start(session="new")
        names = os.listdir(state)
        self.assertEqual([n for n in names if n.startswith("old.")], [])
        self.assertEqual(sorted(n.split(".")[1].split("-")[0] for n in names), ["armed", "sbase"])

    def test_recent_state_stays(self):
        self.start(session="a")
        self.start(session="b")
        self.assertEqual(len([n for n in os.listdir(fg.STATE) if n.startswith("a.")]), 2)


if __name__ == "__main__":
    unittest.main()
