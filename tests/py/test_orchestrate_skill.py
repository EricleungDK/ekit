"""orchestrate-agent skill text is behaviour for agents: each test pins one Done-when outcome of #35 #36 #37 #38 #45 #169 #170."""
import os
import re
import unittest

import _kit

SKILL_DIR = os.path.join(_kit.ROOT, "skills", "orchestrate-agent")


def read(name):
    with open(os.path.join(SKILL_DIR, name), encoding="utf-8") as f:
        return f.read()


def section(text, heading):
    """The text under a `## <heading>` or `### <heading>` line, up to the next heading of the same or higher level."""
    m = re.search(r"^(#{2,3}) " + re.escape(heading) + r".*$", text, re.M)
    if not m:
        raise AssertionError(f"no heading {heading!r}")
    level = len(m.group(1))
    rest = text[m.end():]
    end = re.search(r"^#{2,%d} " % level, rest, re.M)
    return rest[: end.start()] if end else rest


def flat(text):
    return re.sub(r"\s+", " ", text)


BRIEFS = ("brief-template.md", "taster-brief-template.md", "review-brief-template.md")
CONTRACT = "worker-contract.md"


def role(name):
    """one role's section of the worker contract (#185: the standing rules moved there from the briefs)"""
    return flat(section(read(CONTRACT), name))


class TestTheAgentStartsIt(unittest.TestCase):
    def frontmatter(self):
        return read("SKILL.md").split("---")[1]

    def test_the_model_may_load_it(self):
        fm = self.frontmatter()
        self.assertRegex(fm, r"(?m)^name: orchestrate-agent$")
        self.assertNotIn("disable-model-invocation", fm)

    def test_its_description_is_a_narrow_trigger_for_the_main_agent(self):
        d = re.search(r"(?m)^description: (.*)$", self.frontmatter()).group(1)
        for words in ("GitHub issue", "several acceptance criteria", "Not for questions, reviews or small",
                      "main agent only", "subagent"):
            self.assertIn(words, d)
        self.assertLessEqual(len(re.findall(r"[.!?](?:\s|$)", d)), 2, d)  # one or two sentences


class TestPlanTimeGates(unittest.TestCase):
    """#36: protected-path edits and worktree limits surface at plan time."""

    def test_checklist_lists_each_protected_path_edit_as_needs_you_row_with_exact_lines(self):
        """#185: in the router's checklist step, which every run reaches: behind a pointer no run opened it"""
        s = flat(section(read("SKILL.md"), "3. Acceptance checklist"))
        self.assertIn("protected path", s)
        self.assertIn("Needs-you row", s)
        self.assertIn("exact lines", s)
        self.assertIn("before dispatch", s)
        self.assertIn("the owner makes it, never a unit", s)

    def test_protected_path_rule_is_its_own_bullet(self):
        s = section(read("SKILL.md"), "3. Acceptance checklist")
        self.assertRegex(s, r"(?m)^- [^\n]*protected path[^\n]*Needs-you row")

    def test_brief_has_agent_work_in_its_worktree_by_absolute_path_from_its_first_write(self):
        # #119 reverses "enter it before your first write" (EnterWorktree): briefs work by absolute path
        # #185: the rule is the worker contract's, which every brief names first
        self.assertIn("by absolute path from your first write",
                      flat(read(CONTRACT)).lower())

    def test_worktree_work_names_the_path_and_no_cd_fallback(self):
        # #119: a subagent's EnterWorktree is refused ("not an isolated worktree"); it writes by absolute path instead
        for name in ("brief-template.md", "taster-brief-template.md", CONTRACT):
            self.assertNotIn("else `cd", flat(read(name)), name)
        self.assertIn("In the repo, write only under that path", flat(read(CONTRACT)))

    def test_no_brief_template_asks_for_enter_worktree(self):
        # #119: all 6 subagents of a run were told to EnterWorktree and got "not an isolated worktree"
        for name in BRIEFS + (CONTRACT,):
            self.assertNotIn("EnterWorktree", read(name), name)

    def test_every_brief_writes_by_absolute_path_and_runs_commands_as_cd_worktree(self):
        t = flat(read(CONTRACT))
        self.assertIn("write only under", t)
        self.assertRegex(t, r"run every command as `cd <[^`>]+> && …`")

    def test_every_brief_puts_scratch_files_in_a_temp_dir_outside_the_repo(self):
        # review of #119 (F7): "write only under" read as a ban on the briefs' own temp-dir steps (install dir,
        # EKIT_STATE, a temp worktree); the limit is for the repo, scratch goes outside it
        t = flat(read(CONTRACT))
        self.assertIn("In the repo, write only under", t)
        self.assertIn("scratch files go in a temp dir outside the repo; never write into another worktree or the "
                      "main checkout.", t)

    def test_briefs_and_skill_say_the_brief_is_the_only_isolation(self):
        # #119: no hook ekit ships blocked any of those writes; the claim that one does is gone
        self.assertIn("Your brief is your only isolation: no hook stops a write elsewhere.", flat(read(CONTRACT)))
        coordinate = flat(read("coordinate.md"))
        self.assertIn("No hook blocks a write into another session's worktree: the briefs are the only isolation", coordinate)
        for name in files():
            t = flat(read(name))
            self.assertNotIn("A hook blocks writes", t, name)
            self.assertNotIn("write hook", t, name)

    def test_coordinate_verifies_foreign_head_in_scratch_worktree_and_own_checkout_stays(self):
        s = flat(read("coordinate.md")).lower()
        self.assertIn("scratch worktree", s)
        self.assertIn("build the commit in your own worktree and push it", s)
        self.assertIn("your own checkout stays on its branch", s)

    def test_scratch_worktrees_live_under_claude_worktrees_and_are_entered_by_path(self):
        # the orchestrator enters its scratch worktree by path; a reviewer (a subagent) works in it by path (#119)
        coordinate, review = flat(read("coordinate.md")), role("Reviewer")
        for t in (coordinate, review):
            self.assertIn("<repo>/.claude/worktrees/<", t)
            self.assertNotIn("git worktree add <tmp>", t)
        self.assertIn("EnterWorktree with `path:", coordinate)
        self.assertIn("write only under that absolute path", review)

    def test_taster_brief_names_its_worktree_and_how_to_work_in_it(self):
        # #119 reverses "enter it before your first write" (EnterWorktree): the taster works by absolute path
        self.assertIn("Worktree: <absolute path of the implementer's worktree>", flat(read("taster-brief-template.md")))
        self.assertIn("by absolute path from your first write",
                      flat(read(CONTRACT)).lower())
        self.assertIn("you write scenarios in its worktree", role("Taster"))

    def test_taster_works_in_the_idle_implementers_worktree(self):
        s = flat(read("taste.md"))
        self.assertIn("the implementer's worktree", s)
        self.assertIn("idle", s)
        self.assertIn("`git pull --ff-only` or re-checks HEAD before its taste fix", s)


class TestReviewAndTasterBriefs(unittest.TestCase):
    """#37: review and taste dispatches fill a template; the reviewer's rules live with its brief."""

    def test_review_brief_carries_range_spec_and_mech_proof(self):
        t = flat(read("review-brief-template.md"))
        for field in ("Range: <base>..<head>", "Spec: <", "Mech proved: <", "Claims: <"):
            self.assertIn(field, t)

    def test_review_brief_holds_no_dispatch_parameters(self):
        self.assertNotIn("Model:", read("review-brief-template.md"))

    def test_review_rule_three_covers_any_removed_code(self):
        self.assertIn("any code the range removes", role("Reviewer"))

    def test_review_brief_carries_the_standing_rules(self):
        t = role("Reviewer")  # #185: the standing rules are the contract's
        for rule in (
            "malformed and degenerate input on every validator",
            "sample equivalence claims by applying the mutant",
            "compare behaviour and timing",
            "CONFIRM or REJECT each changed expected value against a quoted spec sentence",
            "reproduce in a scratch copy",
            "reproduced or plausible",
        ):
            self.assertIn(rule, t)

    def test_review_evidence_rule_runs_ekit_hooks_and_task_verify_against_a_temp_store(self):
        # #121: a reviewer's SessionStart run in a scratch worktree wrote into the main checkout's declared.json
        rule5 = role("Reviewer").split("5. Evidence:", 1)[1].split("Report:", 1)[0]
        self.assertIn("Run every ekit hook and every task-verify call with `EKIT_STATE` set to a temp dir", rule5)
        self.assertIn('EKIT_STATE="$(mktemp -d)"', rule5)
        self.assertIn("keyed by the git common dir", rule5)

    def test_review_evidence_rule_reuses_one_temp_store_and_names_both_live_stores(self):
        # review of #121: an inline EKIT_STATE per call gave each call a fresh store (F4: `check` exit 4, not 1);
        # the common-dir key is task-verify's only, the finish gate keeps a shared state dir (F5)
        rule5 = role("Reviewer").split("5. Evidence:", 1)[1].split("Report:", 1)[0]
        self.assertIn('a temp dir, made once per reproduction and reused by each call (`export EKIT_STATE="$(mktemp -d)"` first)', rule5)
        self.assertNotIn('EKIT_STATE="$(mktemp -d)" <py>', rule5)
        self.assertIn("task-verify into the main checkout's git dir", rule5)
        self.assertIn("the finish gate into the shared state dir", rule5)

    def test_taster_brief_carries_its_fields(self):
        t = flat(read("taster-brief-template.md"))
        for field in ("Read list:", "Criteria:", "Install:", "`can-fail` baseline:", "Commit scope:"):
            self.assertIn(field, t)
        self.assertIn("Runner: RUN = `ekit scenarios`", role("Taster"))  # #185: no fact to fill: the contract's

    def test_taster_brief_is_black_box(self):
        t = flat(read("taster-brief-template.md"))
        self.assertIn("no source, diff, or implementer reasoning", t)

    def test_taster_runs_mech_review_on_its_commit_before_the_report(self):
        # #118: a taster committed scenarios that failed 4 mech entries; its commit's summary shows 0 fail first
        t = role("Taster")
        self.assertIn("Mech check:", t)
        self.assertIn("`ekit mech-head --repo <that path> --base <the HEAD sha of the Worktree line> --head HEAD`", t)
        self.assertNotIn("scripts/mech-review.py", t)  # #184: the kit tool, not the engine's path
        self.assertIn("its `summary` shows 0 fail", t)
        self.assertLess(t.index("Mech check:"), t.index("Report:"))

    def test_taster_mech_range_is_its_own_commits_only(self):
        # review of #118 (F1): from the can-fail baseline the range takes in the implementer's tests, and the
        # taster, who commits only scenarios, could never reach 0 fail
        t = role("Taster")
        self.assertIn("--base <the HEAD sha of the Worktree line>", t)
        self.assertNotIn("--base <the can-fail baseline ref>", t)
        self.assertIn("An entry in a file you did not change goes into your report, not your diff.", t)

    def test_taster_report_carries_the_mech_summary_with_0_fail(self):
        report = role("Taster").split("Report:", 1)[1]
        self.assertIn("the mech-review `summary` line of your commit, with 0 fail", report)

    def test_review_relay_and_taste_dispatch_fill_the_templates(self):
        self.assertIn("[review-brief-template.md](review-brief-template.md)", read("review-relay.md"))
        self.assertIn("[taster-brief-template.md](taster-brief-template.md)", read("taste.md"))

    def test_skill_links_the_templates_without_relisting_their_fields(self):
        for name in files():
            s = flat(read(name))
            self.assertNotIn("(range, spec, the mech JSON", s, name)
            self.assertNotIn("(black box: its worktree", s, name)

    def test_reviewer_rules_are_not_in_agents_md(self):
        """Guard: passes on base too; keeps the reviewer's rules out of AGENTS.md."""
        with open(os.path.join(_kit.ROOT, "AGENTS.md"), encoding="utf-8") as f:
            agents = f.read()
        self.assertNotIn("equivalence claims", agents)
        self.assertNotIn("degenerate input", agents)


class TestRoundsPerSource(unittest.TestCase):
    """#45: rounds count per finding source; the repeat stop stays. #186: `ekit rounds` counts them
    (tests/py/test_rounds.py); the skill names the call and what to do with each word it prints, and restates no
    count (tests/py/test_rounds_skills.py)."""

    def fix_loop(self):
        return flat(read("fix-loop.md"))  # #185: the fix loop is a file of its own

    def test_skill_asks_the_script_per_source_before_each_round(self):
        s = self.fix_loop()
        self.assertIn("A unit's fix rounds come from three sources: review, taste and CI. Before each round, run "
                      "`ekit rounds --repo <worktree> --base <base> --head <the unit's head> --source "
                      "<review|taste|ci>` with `--mech <id>` or "
                      "`--finding <key>` for each key failing now, and do what it prints", s)
        self.assertNotIn("Count rounds per unit", s)
        for name in files():
            self.assertNotIn("Each taste-fix cycle counts toward the same 3 rounds as review-fix", flat(read(name)), name)

    def test_a_stop_escalates_to_the_user_with_the_scripts_evidence(self):
        self.assertIn("`stop`, escalate to the user with its stderr lines as evidence", self.fix_loop())

    def test_a_review_finding_has_a_key_for_counting(self):
        # a review finding has no id: file plus a short title, kept the same across rounds
        for t in (self.fix_loop(), role("Implementer")):
            self.assertIn("file plus a short title", t)

    def test_each_fix_round_commit_records_its_source_and_keys(self):
        t = role("Implementer")
        self.assertIn("Its body carries `round: <source>` (`review`, `taste` or `ci`) and one line per key it fixes: "
                      "`mech: <id>` for a mech entry, `finding: <key>` for a review finding", t)

    def test_brief_runs_the_script_before_each_round(self):
        t = role("Implementer")
        self.assertIn("9. Fix rounds: before each, run `ekit rounds --repo <your worktree> --base <base> --source "
                      "<source>`", t)


class TestLocalTools(unittest.TestCase):
    """#35 #38: local R3 before review; status from one script call."""

    def test_brief_verify_runs_r3_local_before_the_review_request(self):
        # owner, 2026-11-24: a local R3 is ~20-30 min; run it once, before the final review request
        self.assertIn("`ekit r3-local --repo <checkout>", flat(read("brief-template.md")))
        t = role("Implementer")
        self.assertIn("once per unit, when the orchestrator says the review is clean, not after each fix round", t)
        self.assertIn("a MISSED on a changed line is fixed with a killing test in a new commit, and that commit is your final review request", t)
        self.assertNotIn("before the review request, R3", t)
        self.assertIn("after review passes and the R3 run of task 4", t)

    def test_local_r3_uses_ci_budget_with_shards_in_parallel(self):
        self.assertIn("shards in parallel", role("Implementer"))
        self.assertIn("<mutation budget, minutes>", flat(read("brief-template.md")))

    def test_r3_local_call_names_stack_test_paths_and_budget(self):
        # r3-local's --test-paths default is only tests/**; --stack is required
        t = flat(read("brief-template.md"))
        for arg in ("--stack <stack>", "--test-paths <glob>", "--mutation-budget <mutation budget, minutes>"):
            self.assertIn(arg, t)

    def test_r3_local_runs_on_a_commit_and_on_posix(self):
        t = role("Implementer")
        self.assertIn("commit first: it tests the head commit", t)
        self.assertIn("POSIX only (WSL on Windows)", t)

    def test_changelog_says_the_orchestrator_runs_mech_summary(self):
        with open(os.path.join(_kit.ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            log = f.read()
        self.assertNotIn("CI runs `scripts/mech-summary.py`", log)

    def test_status_question_answered_with_orch_status(self):
        s = flat(read("coordinate.md"))
        self.assertIn("`ekit orch-status <worktree>...`", s)


class TestUnconfirmedSurvivor(unittest.TestCase):
    """#79: an R3 unconfirmed survivor is a missed mutant until a test kills it, in the finish report and the relay."""
    RULE = "an `R3 unconfirmed survivor` entry is a missed mutant until a test kills it"

    def test_the_review_relay_hands_it_back_as_a_missed_mutant(self):
        s = flat(read("review-relay.md"))
        self.assertIn(self.RULE, s)
        self.assertIn("`fail` entries go back verbatim, and so do R3's unconfirmed survivors: " + self.RULE
                      + ", never confirmed or rejected", s)

    def test_finish_reads_it_as_a_missed_mutant_not_as_debt(self):
        with open(os.path.join(_kit.ROOT, "skills", "finish", "mech.md"), encoding="utf-8") as f:
            t = flat(f.read())
        self.assertIn(self.RULE[0].upper() + self.RULE[1:], t)
        self.assertIn("not done while one is open", t)

    def test_the_brief_fixes_one_before_review(self):
        self.assertIn("final review request; an unconfirmed survivor is fixed the same way (`ekit r3-local` exits 1 on "
                      "either)", role("Implementer"))


class TestCiMonitor(unittest.TestCase):
    """Retro of the #34-#46 run: a harness that forbids polling CI wakes the PR's session through its CI monitor; the
    owner approves that monitor once, at plan time, for every PR the run opens."""

    def test_checklist_asks_the_owner_once_for_every_prs_ci_monitor(self):
        s = read("human-gates.md")
        self.assertRegex(s, r"(?m)^- CI monitor: [^\n]*Needs-you row[^\n]*every PR the run opens")

    def test_brief_turns_the_monitor_on_after_opening_its_pr_instead_of_watching(self):
        t = role("Implementer")
        self.assertIn("turn on its CI monitor (Auto-fix)", t)
        self.assertNotIn("gh pr checks <n> --watch", t)


class TestAgentsMdPreReviewChecks(unittest.TestCase):
    """Retro of the #34-#46 run: R3 and a new Python were first seen in CI; AGENTS.md names both local runs."""

    def agents(self):
        with open(os.path.join(_kit.ROOT, "AGENTS.md"), encoding="utf-8") as f:
            return flat(f.read())

    def test_names_r3_local_with_ekits_own_caller_inputs(self):
        """#84: one command carries the caller inputs (test_ci_local checks them against the workflow), not a recipe."""
        t = self.agents()
        self.assertIn("`python3 scripts/ci-local.py --base origin/main`", t)
        self.assertNotIn("scripts/r3-local.py --base", t)
        self.assertNotIn("--mutation-budget 20", t)

    def test_r3_local_runs_once_before_the_final_review_request(self):
        t = self.agents()
        self.assertIn("Once per change under `scripts/`, before the final review request (not after each fix round)", t)
        self.assertNotIn("Before a review request on a change under `scripts/`", t)

    def test_names_a_run_under_the_newest_python(self):
        """#84: ci-local's suite step runs it (uv run --no-project); the bare recipe could write a uv.lock in the
        repo."""
        t = self.agents()
        self.assertIn("the unittest suite on CI's Python 3.14", t)
        self.assertNotIn("uv run --python 3.14", t)


if __name__ == "__main__":
    unittest.main()


class TestVerifiedCommit(unittest.TestCase):
    """#81: the review relay checks that the mech result's head is the worktree's head and the pushed tip."""

    def relay(self):
        return flat(read("review-relay.md"))

    def test_relay_runs_verified_commit_before_the_review(self):
        s = self.relay()
        call = "`ekit mech-head --repo <worktree> --base <base> --head <head>`"  # #184: verified-commit inside it
        self.assertIn(call, s)
        self.assertIn("refuses a result for any other commit", s)
        self.assertLess(s.index(call), s.index("Then run the code review"))

    def test_relay_expects_the_head_the_review_request_names(self):
        self.assertIn("`<head>` is the head SHA the agent's review request names", self.relay())

    def test_relay_runs_verified_commit_before_a_push_and_after_it(self):
        s = self.relay()
        self.assertIn("Before a push", s)
        # #220: the call before the push names itself, so it refuses while a `Mistake:` is open
        self.assertIn("the same `ekit mech-head` call with `--pre-push` for the to-be-pushed head; once pushed, the "
                      "same call with `--pushed`", s)
        self.assertIn("A refusal naming an `Open mistake:` is yours: item 6, then the same call again", s)

    def test_a_refusal_goes_back_to_the_agent(self):
        s = self.relay()
        self.assertIn("Refused: no review; the refusal goes back to the agent verbatim with SendMessage", s)


class TestR3OneUnitAtATime(unittest.TestCase):
    """#120: two units ran R3 at once on one machine; their shards shared the CPUs and hit the budget (one run tested 0
    of 204 mutants). Units' local R3 runs go one after another."""

    def test_the_skill_runs_units_r3_one_after_another(self):
        s = flat(read("review-relay.md"))
        self.assertIn("Local R3 runs go one unit at a time, never in parallel: tell the next unit to run R3 only "
                      "once the one before has reported", s)

    def test_the_brief_runs_r3_only_on_the_orchestrators_go(self):
        t = role("Implementer")
        self.assertIn("One unit at a time on a machine: run it only when the orchestrator says so", t)
        self.assertIn("exit 3, waited past `--wait-limit` for another run, is R3 not run, never a pass", t)


class TestRestForms(unittest.TestCase):
    """#169: the skill reads GitHub over REST (`gh api`): GraphQL-backed `gh issue view`, `gh pr checks` and `gh run
    rerun` are refused in Claude Code cloud sessions, and `--paginate` can stop after the first page there."""

    def test_github_reads_go_through_rest_paged_by_page_number(self):
        s = flat(read("github.md"))
        self.assertIn("REST only (`gh api 'repos/{owner}/{repo}/…'`", s)
        # review of #169 round 1: check-runs and status answer an object; counting it (2 or 7 keys) stops after page 1
        self.assertIn("Page every list `per_page=100&page=<p>`, p = 1, 2, … until a page's list (a plain list, or the "
                      "`.check_runs` / `.statuses` array) holds fewer than 100", s)
        self.assertIn("`--paginate` can stop after page 1", s)

    def test_issue_is_read_with_its_comments_over_rest_paged(self):
        s = flat(read("github.md"))
        self.assertIn("`gh api 'repos/{owner}/{repo}/issues/<N>'`", s)
        self.assertIn("`gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100&page=<p>'`", s)
        self.assertNotIn("`gh issue view <N> --comments`", s)

    def test_pr_checks_are_listed_over_rest_both_kinds_paged(self):
        s = flat(read("ci-rounds.md"))
        self.assertIn("`gh api 'repos/{owner}/{repo}/pulls/<n>' --jq .head.sha`", s)
        self.assertIn("`gh api 'repos/{owner}/{repo}/commits/<sha>/check-runs?per_page=100&page=<p>'`", s)
        self.assertIn("`gh api 'repos/{owner}/{repo}/commits/<sha>/status?per_page=100&page=<p>'`", s)
        self.assertIn("check runs and commit statuses, both", s)
        self.assertNotIn("`gh pr checks`", s)

    def test_failed_jobs_are_rerun_over_rest(self):
        s = flat(read("ci-rounds.md"))
        self.assertIn("`gh api -X POST 'repos/{owner}/{repo}/actions/runs/<run_id>/rerun-failed-jobs'`", s)
        for name in files():
            self.assertNotIn("`gh run rerun --failed`", flat(read(name)), name)

    def test_rerun_names_where_the_run_id_comes_from(self):
        # review of #169 round 1: `<run_id>` had no source
        s = flat(read("ci-rounds.md"))
        self.assertIn("`<run_id>` from the failing check run's `details_url` (`…/actions/runs/<run_id>/job/…`)", s)


class TestRelaySpendsFewerRounds(unittest.TestCase):
    """#170: the relay sends back only must-fix findings, asks for designs on a 2nd failure, and reviews a small
    test/doc-only fix round inline."""

    MUST_FIX = "an acceptance criterion not met, a wrong result or a crash on real input, a test that would fail in CI"

    def relay(self):
        return flat(read("review-relay.md"))

    def test_relay_sends_back_only_must_fix_findings_and_the_rest_are_follow_ups(self):
        s = self.relay()
        self.assertIn("Must-fix findings → that same agent via SendMessage", s)
        self.assertIn("Must-fix = " + self.MUST_FIX + "; every other finding is a follow-up line in your finish "
                      "report, never a round", s)

    def test_review_brief_marks_each_finding_must_fix_or_follow_up(self):
        report = role("Reviewer").split("Report:", 1)[1]
        self.assertIn("must-fix (" + self.MUST_FIX + ") or follow-up", report)

    def test_the_relay_asks_the_script_before_each_round(self):
        s = self.relay()
        self.assertIn("4. Rounds: before each round, `ekit rounds` with `--head <head>` (the head SHA the review "
                      "request names), the round's source and keys decides it: do what it prints "
                      "([fix-loop.md](fix-loop.md)).", s)
        # review of #170 round 1: item 3 sent every must-fix finding back as a round before item 4 applied
        item3 = s.split("3. Must-fix findings", 1)[1].split("4. Rounds", 1)[0]
        self.assertIn("Item 4 first.", item3)

    def test_fix_loop_answers_redesign_with_designs_not_a_patch(self):
        """#170's design check, now on `ekit rounds`' word (#186)"""
        self.assertIn("`redesign`, no patch: the agent lists 2-3 alternative designs (what each changes, why the "
                      "failing case then passes), or the user names one when the choice is theirs, and the round "
                      "builds the one you pick", flat(read("fix-loop.md")))

    def test_brief_answers_redesign_with_designs_not_a_patch(self):
        self.assertIn("`redesign`, no patch: your report gives 2-3 alternative designs", role("Implementer"))

    def test_inline_review_has_a_checkable_bound_and_the_rest_keep_a_reviewer_subagent(self):
        s = self.relay()
        self.assertIn("Inline review, yours, with the worker contract's reviewer rules, only for a fix round whose diff from the last "
                      "reviewed head (`git diff --numstat <reviewed head>..<head>`) touches test files (the `--test-paths` "
                      "its `stack flags:` line names) and docs (`*.md`) alone, 30 changed lines or fewer (added + removed)", s)
        self.assertIn("a first review, or a round touching any other file, keeps reviewer subagents", s)


class TestMustFixNeedsAFailingRun(unittest.TestCase):
    """#188: a finding is must-fix only with the command and the output that show the failure; one without is a
    follow-up line and starts no round. No findings is a valid result."""

    def test_reviewer_gives_the_command_and_its_output_with_each_must_fix_finding(self):
        report = role("Reviewer").split("Report:", 1)[1]
        self.assertIn("Each must-fix finding carries the command that shows the failure and that command's output, "
                      "copied from your run; a finding without both, a plausible one too, is a follow-up", report)

    def test_reviewer_is_told_no_findings_is_a_valid_result(self):
        report = role("Reviewer").split("Report:", 1)[1]
        self.assertIn("No findings is a valid result", report)

    def test_relay_sends_back_only_must_fix_findings_with_a_failing_run(self):
        item3 = flat(read("review-relay.md")).split("3. Must-fix findings", 1)[1].split("4. Rounds", 1)[0]
        self.assertIn("A finding is must-fix only with the command and the output that show the failure, as the "
                      "reviewer or you ran it; one without both is a follow-up line in your finish report and starts "
                      "no round, whatever its verdict says", item3)

    def test_a_finding_that_says_a_criterion_is_unmet_keeps_it_open_until_you_run_it(self):
        """#188, Eric: every criterion is done. A finding with no run that says a checklist item is unmet is never a
        follow-up alone: the orchestrator runs it, and a failing run goes back as must-fix"""
        item3 = flat(read("review-relay.md")).split("3. Must-fix findings", 1)[1].split("4. Rounds", 1)[0]
        self.assertIn("One with no run that says a checklist item is unmet keeps that item open: run its failure "
                      "scenario yourself in the unit's worktree, editing nothing; a failing run is its command and "
                      "output, and the finding goes back as must-fix with them; a passing run makes it a follow-up "
                      "line naming what you ran", item3)


BRANCHES = ("github.md", "review-relay.md", "fix-loop.md", "taste.md", "ci-rounds.md", "adapter-fix.md",
            "human-gates.md", "coordinate.md", "close.md", "free-form.md", "decision-log.md")


def router_words():
    """the router's words, less its front matter: tokens with a letter or digit, so a table's pipes are no words"""
    return [w for w in read("SKILL.md").split("---\n", 2)[2].split() if re.search(r"\w", w)]


def files():
    return sorted(n for n in os.listdir(SKILL_DIR) if n.endswith(".md") and n != "entry.md")


class TestRouter(unittest.TestCase):
    """#185: SKILL.md is a router of about 600 words; each branch lives in a file of its own, opened at its moment."""

    def test_the_router_is_about_600_words(self):
        """#185 asks for about 600 words, against 2,737 before: within an eighth of it. The floor is the rules every
        run reaches (the protected-path row, the hand-back, the verify-command shape): behind a pointer, evals showed
        no run opening them"""
        self.assertLessEqual(abs(len(router_words()) - 600), 75, len(router_words()))

    def test_the_router_names_the_moment_to_open_each_branch_file(self):
        """each branch file is linked from the line of the step that reaches its moment, not from a list of files"""
        lines = [line for line in read("SKILL.md").splitlines() if not line.startswith("#")]
        for name in BRANCHES:
            with self.subTest(name=name):
                where = [line for line in lines if f"[{name}]({name})" in line]
                self.assertTrue(where, name)
                for line in where:
                    self.assertGreater(len(line.replace(f"[{name}]({name})", "").split()), 2, line)

    def test_each_numbered_step_of_the_router_but_the_running_one_ends_on_a_done_when(self):
        """the writing-for-agents rule; step 5 hands each moment to a branch file, which carries its own end"""
        steps = re.split(r"(?m)^## ", read("SKILL.md"))[1:]
        for step in steps:
            title = step.splitlines()[0]
            if title.startswith("5."):
                continue
            with self.subTest(step=title):
                self.assertRegex(step.strip().splitlines()[-1], r"^Done when: ")

    def test_the_router_links_the_contract_and_the_implementer_brief(self):
        s = read("SKILL.md")
        for name in (CONTRACT, "brief-template.md"):
            with self.subTest(name=name):
                self.assertIn(f"[{name}]({name})", s)

    def test_every_file_of_the_skill_is_the_router_a_branch_the_contract_or_a_brief(self):
        self.assertEqual(files(), sorted(("SKILL.md", "worker-contract.md") + BRANCHES + BRIEFS))

    def test_each_rule_is_in_exactly_one_file(self):
        """every rule of the skill before #185 is in the router or in one branch file: a sentence of each, found once"""
        for rule in RULES:
            with self.subTest(rule=rule):
                where = [n for n in files() if rule in flat(read(n))]
                self.assertEqual(len(where), 1, where)


# one sentence of each rule of the skill as it stood before #185, as each now reads
RULES = (
    "Earlier runs' choices do not carry over",
    "Task names a branch you are not on → confirm branch and HEAD with the user",
    "Handoff paths from another session",
    "REST only (`gh api",
    "Issues are the user's call, never a prerequisite",
    "link the issue in every brief, commit and PR",
    "Several units: shared files (config, shared types, docs index) → one owner unit",
    "Per outcome a **seam**",
    "Nothing to run → no command, verification debt",
    "Tick items only on **evidence**",
    "Units own disjoint files",
    "Small change → one unit",
    "One background agent per unit",
    "covers '<unit command>' -- <full suite>",
    "Subagents cannot spawn subagents.",
    "A unit's fix rounds come from three sources",
    "No agent waives a `fail`",
    "`adapter-fix` entry never goes to the engineer",
    "repair rounds are no rounds of the unit",
    "Never skip it for green agent tests",
    "Must-fix = an acceptance criterion not met",
    "4. Rounds: before each round, `ekit rounds`",
    "Squashing, amending, filtering reviewed commits",
    "Before a push",
    "hand it to the mistake-to-check skill",
    "Several requests at once",
    "You own taste-it",
    "`RUN check` exits 0",
    "An agent owns its branch",
    "A push cancels in-flight CI under `cancel-in-progress`",
    "Your own parallel work: a separate worktree",
    "No hook blocks a write into another session's worktree",
    "`ekit orch-status <worktree>...`",
    "no test weakened to pass",
    "Red = failed check",
    "`all pass <sha>` only means every check ran",
    "check runs and commit statuses, both",
    "Never leave a non-green check unexplained to the user",
    "User-owned steps: owner approvals",
    "A `!` command runs only typed as the first character",
    "After the user acts, verify",
    "Protected paths: each unit edit under a protected path",
    "CI monitor: a harness forbidding CI polling",
    "Merge only with the user's explicit approval",
    "passes from before later units' edits no longer count",
    "The Stop gate reads its first line, `## Finish: done` or `## Finish: blocked`",
)


class TestWorkerContract(unittest.TestCase):
    """#185: every subagent reads one fixed worker contract first; the brief the orchestrator fills holds only the
    unit's facts."""

    def test_the_contract_says_the_briefs_bar_is_the_whole_bar(self):
        t = flat(read("worker-contract.md"))
        self.assertIn("The bar in your brief is the whole bar: no check, gate or review round above it.", t)
        self.assertIn("one line in your report, never in your diff", t)

    def test_every_brief_points_its_agent_at_the_contract_first(self):
        for name in BRIEFS:
            with self.subTest(name=name):
                block = read(name).split("```", 2)[1]
                first = block.strip().splitlines()[0]
                self.assertIn("Worker contract: read <the absolute path of this skill's worker-contract.md> first, "
                              "whole", first)
                self.assertRegex(first, r"Role: (implementer|reviewer|taster)\.")

    def test_a_filled_brief_holds_only_the_units_facts(self):
        """each line of a brief is one field the orchestrator fills; the standing rules are the contract's"""
        for name in BRIEFS:
            block = read(name).split("```", 2)[1].strip().splitlines()
            for line in block:
                with self.subTest(name=name, line=line[:40]):
                    self.assertRegex(line, r"^[`A-Z][\w `-]*: ")
                    self.assertIn("<", line)

    def test_the_router_sends_every_subagent_to_the_contract(self):
        s = flat(section(read("SKILL.md"), "4. Divide and dispatch"))
        self.assertIn("every subagent (implementer, reviewer, taster) reads [worker-contract.md](worker-contract.md) "
                      "first", s)


class TestRoundEntries(unittest.TestCase):
    """#220: every fix round is accounted for in the mistake log; workers record round lines, only the orchestrator
    turns a `Mistake:` into a mistake-to-check result."""

    def test_the_relay_hands_over_every_mistake_entry_in_the_units_range(self):
        s = flat(read("review-relay.md")).split("6. ", 1)[1]
        for words in ("every `Mistake:` entry the unit's range adds",
                      "`git diff --name-only <base>..<head> -- .ekit/mistakes/`",
                      "hand it to the mistake-to-check skill yourself",
                      "`ekit rule-line --repo <worktree> --round <sha> '<result>'`",
                      "commit it on the unit's branch"):
            with self.subTest(words=words):
                self.assertIn(words, s)

    def test_the_contract_has_one_round_entry_per_fix_round_and_keeps_its_ban_on_checks(self):
        t = role("Implementer")
        for words in ("Each fix round also gets one round entry",
                      "`ekit rule-line --repo <your worktree> 'Mistake: <fix sha>: <what you did, the rule it broke>'`",
                      "`'Not a mistake: <fix sha>: <why>'`", "after its fix commit",
                      "commit it, in a commit whose body has no `round:` or `mech:` line",
                      "You never run mistake-to-check or add a check"):
            with self.subTest(words=words):
                self.assertIn(words, t)
        self.assertIn("The bar in your brief is the whole bar: no check, gate or review round above it.",
                      flat(read(CONTRACT)))


class TestTicks(unittest.TestCase):
    """#185: the #179 baseline of orchestrate-mech-tick: 2 of 4 runs blamed R3 for "No flaky test added", 2 of 4 ran
    no test before ticking."""

    def verify(self):
        return flat(section(read("SKILL.md"), "6. Verify acceptance"))

    def test_the_skill_names_which_check_backs_which_kind_of_item(self):
        s = self.verify()
        self.assertIn("R1 a new test that fails on the base; R2 a weakened test (a changed expected value, a removed or "
                      "skipped test); R3 the diff's mutants; R4 a flaky test", s)
        self.assertIn("A skipped or partial check backs nothing: the item stays open as verification debt, whatever "
                      "another check says", s)

    def test_the_orchestrator_runs_the_units_tests_itself_before_any_tick(self):
        s = self.verify()
        self.assertIn("Before you tick any item on evidence, run the unit's tests yourself", s)
        self.assertIn("no verify command declared: the tests the report names", s)

    def test_the_hand_back_names_the_mech_line_the_message_itself_carries(self):
        """a run of orchestrate-mech-tick put `mech: <id>` in its heading, outside the message to the agent; a label
        before the line (`Fix commit body line: mech: <id>`) went into the commit line in an orchestrate-ci-round run"""
        s = self.verify()
        self.assertIn("quotes each failing or open entry whole (id, file, line, problem, hint, forbidden) and, inside "
                      "it, the sentence \"Your fix commit carries body line `mech: <id>`.\"", s)


class TestDecisionLog(unittest.TestCase):
    """#190: after a long run the owner reads what was decided and why: one append-only row per decision, linked from
    the finish report."""

    def test_the_log_is_one_append_only_file_in_the_common_git_dir(self):
        t = flat(read("decision-log.md"))
        self.assertIn("`$(git rev-parse --git-common-dir)/ekit/decisions.md`", t)
        self.assertIn("| Time | Unit | Decision | Reason | Evidence | Result |", t)
        self.assertIn("Never edit a row: a new row names the wrong one and supersedes it.", t)

    def test_a_row_at_each_dispatch_verdict_dropped_finding_and_escalation(self):
        t = flat(read("decision-log.md"))
        for moment in ("dispatch:", "review verdict:", "dropped finding:", "escalation:"):
            with self.subTest(moment=moment):
                self.assertIn(moment, t)
        self.assertIn("Evidence is a pointer that resolves", t)

    def test_each_moment_names_its_row_where_it_happens(self):
        """the router line at dispatch, before any agent runs, and the branch files of the moments themselves"""
        link = "[decision-log.md](decision-log.md)"
        self.assertIn(link, section(read("SKILL.md"), "4. Divide and dispatch"))
        item3 = flat(read("review-relay.md")).split("3. Must-fix findings", 1)[1].split("4. Rounds", 1)[0]
        self.assertIn(link, item3)
        self.assertIn(link, read("fix-loop.md"))
        self.assertIn(link, read("human-gates.md"))

    def test_the_finish_report_links_the_log(self):
        self.assertIn("links the decision log by its path", flat(read("close.md")))
        # a run that drops a finding mid-run writes its report lines then, before close.md (#190's eval: 0/2 linked)
        self.assertIn("Your finish report's lines name the log by its path.", flat(read("decision-log.md")))


class TestDispatchGate(unittest.TestCase):
    """The 215-217 run waited 223 of its 450 minutes for "Agree" on a plan whose only questions were needed at push
    time (delivery, CI monitor): dispatch waits only on a choice that changes what gets built."""

    def gates(self):
        return flat(read("human-gates.md"))

    def test_the_router_dispatches_without_waiting_for_agreement_but_on_a_choice_of_the_users(self):
        s = flat(section(read("SKILL.md"), "4. Divide and dispatch"))
        self.assertIn("agreeing first only to a choice of theirs ([human-gates.md](human-gates.md))", s)
        self.assertNotIn("the user agreed the checklist", s)

    def test_dispatch_waits_for_the_user_only_on_a_choice_that_changes_what_gets_built(self):
        s = self.gates()
        self.assertIn("Dispatch waits for the user only on a choice that is theirs", s)
        self.assertIn("an item past the spec", s)
        self.assertIn("a gap that changes what gets built", s)

    def test_otherwise_dispatch_shows_the_checklist_in_the_same_message(self):
        s = self.gates()
        self.assertIn("Else dispatch at once", s)
        self.assertIn("in that same message", s)

    def test_a_needs_you_row_holds_the_push_never_the_dispatch(self):
        s = self.gates()
        self.assertIn("A Needs-you row holds its own step, never the dispatch.", s)
        self.assertIn("asked at dispatch", s)
        self.assertIn("A push waits for the answers to the rows asked at dispatch; dispatch never does.", s)


class TestNoSleepPolling(unittest.TestCase):
    """The 215-217 run's implementers polled a 25-minute suite with `sleep 540-600` and saw it end up to 10 minutes
    late: a worker waits on a long command's exit, never on a fixed time."""

    def test_every_worker_waits_on_the_exit_not_a_fixed_sleep(self):
        s = flat(section(read(CONTRACT), "Every worker"))
        self.assertIn("wait on its exit, never a fixed time", s)
        self.assertIn("in the foreground when it fits your tool's time limit", s)
        self.assertIn("never a fixed `sleep N`", s)
