"""Skill text for ci-doctor's repair mode (#24) is behaviour for agents: each test pins one outcome. An `adapter-fix`
entry never goes to the PR's agent; ci-doctor repairs it on a branch and PR of its own, cut from the base; repair
rounds are no fix rounds of the coding branch (no commit there, no `mech:` line); a repair that loosens a limit,
changes a target OS or ignores a folder stops for a person; one out of budget ends with a report and no PR."""
import os
import re
import unittest

import _kit


def read(skill, name="SKILL.md"):
    with open(os.path.join(_kit.ROOT, "skills", skill, name), encoding="utf-8") as f:
        return f.read()


def flat(text):
    return re.sub(r"\s+", " ", text)


def judges(case):
    """the text of a case's final-message judges: its `criteria.md`, or each one-claim judge beside it (#142)"""
    graders = os.path.join(_kit.ROOT, "evals", case, "graders")
    texts = []
    for name in sorted(os.listdir(graders)):
        with open(os.path.join(graders, name), encoding="utf-8") as f:
            text = f.read()
        if re.search(r"(?m)^type: llm$", text) and "Judge the agent's final message." in text:
            texts.append(text)
    return "\n".join(texts)


def section(text, heading):
    m = re.search(r"^(#{2,3}) " + re.escape(heading) + r".*$", text, re.M)
    if not m:
        raise AssertionError(f"no heading {heading!r}")
    rest = text[m.end():]
    end = re.search(r"^#{2,%d} " % len(m.group(1)), rest, re.M)
    return rest[: end.start()] if end else rest


class CiDoctorRoutes(unittest.TestCase):
    def test_repair_mode_is_built_and_linked(self):
        s = flat(read("ci-doctor"))
        self.assertNotIn("not built yet", s)
        self.assertIn("[repair.md](repair.md)", s)
        self.assertRegex(s, r"`repair`[^.]*follow \[repair\.md\]\(repair\.md\)")

    def test_an_adapter_fix_entry_triggers_the_skill(self):
        description = read("ci-doctor").split("---")[1]
        self.assertIn("`adapter-fix` entry", description)

    def test_an_ask_says_what_each_pick_means(self):
        """a run asked which project without saying the uncovered one needs an adapter written first"""
        self.assertIn("naming each as the entry does and what the pick means: a built-in stack is adopted as it is; "
                      "one with `no adapter` gets an adapter written and proved for this repo first (setup.md)",
                      flat(section(read("ci-doctor"), "1. Diagnose")))

    def test_an_adapter_fix_entry_from_a_pr_goes_straight_to_repair(self):
        self.assertRegex(flat(section(read("ci-doctor"), "1. Diagnose")),
                         r"`adapter-fix` entry[^.]*: follow \[repair\.md\]\(repair\.md\)")


class Repair(unittest.TestCase):
    def setUp(self):
        self.text = read("ci-doctor", "repair.md")
        self.s = flat(self.text)

    def test_every_source_of_the_class_has_its_edit(self):
        table = section(self.text, "1. Read the entry")
        for source in ("`static:", "`runtime:run:", "`runtime:r3:", "`D`", "parser", "does not read"):
            self.assertIn(source, table, source)

    def test_the_repair_is_on_a_branch_cut_from_the_base_with_no_mech_line(self):
        s = flat(section(self.text, "2. Branch"))
        self.assertIn("from the PR's base branch", s)
        self.assertIn("never the PR's branch", s)
        self.assertIn("no `mech:` body line", s)
        self.assertIn("`adapter-fix: <entry id>`", s)

    def test_a_drift_repair_covers_with_a_planned_entry_or_ignores(self):
        s = flat(section(self.text, "3. Edit"))
        self.assertIn("`planned`", s)
        self.assertIn("`ignore`", s)
        self.assertIn("setup.md", s)

    def test_the_proof_is_full_and_the_pr_is_re_run_on_it(self):
        s = flat(section(self.text, "4. Prove it"))
        for part in ("Static half", "Census of the repo's own tests", "Runtime half", "The cheat list", "drift", "merge",
                     "Budget: 5 rounds"):
            self.assertIn(part, s, part)

    def test_a_limit_the_doc_names_replaces_no_proof_round(self):
        """the budget evals' runs stopped on a format limit the CI doc names, before any round: the rounds still run,
        and the report names each case that still fails (setup.md says the same for setup mode)"""
        self.assertIn("A limit the CI doc names replaces no round", flat(section(self.text, "4. Prove it")))
        s = flat(section(read("ci-doctor", "setup.md"), "4. Prove it with R0"))
        self.assertIn("A limit covers an uncaught cheat alone, never a failing R0 case or a census miss, and it replaces "
                      "no round", s)
        self.assertIn("the report names each case that still fails as `r0` or `r2` gave it", s)

    def test_a_person_decides_a_loosened_limit_a_target_os_or_an_ignore(self):
        s = flat(section(self.text, "4. Prove it"))
        for part in ("`needs-human`", "a loosened limit", "a changed target OS", "a folder added to `ignore`",
                     "stop before the PR", "Needs-you block", "`Decide:`", "commit it too"):
            self.assertIn(part, s, part)

    def test_out_of_budget_ends_with_a_report_and_no_pr(self):
        s = flat(section(self.text, "4. Prove it"))
        self.assertIn("Budget spent", s)
        self.assertIn("Commit nothing in the repo, open no PR", s)
        self.assertIn("in a scratch clone (never a branch of the repo)", s)
        self.assertIn("Every stage passes → commit the edit on the repair branch", s)
        self.assertIn("/mech-waive", s)

    def test_a_runtime_pattern_is_written_from_every_control_the_entry_names(self):
        """all four eval repairs wrote the outcome pattern from the one control they saw and misread `no-such-test`;
        CI's logs carry no control's output, only the first line the entry quotes"""
        s = flat(section(self.text, "3. Edit"))
        self.assertIn("for every control the entry names, `no-such-test` (a run where no test matches) included", s)
        self.assertIn("CI's logs hold none of it (the entry quotes each control's first line only)", s)
        self.assertIn("checked against step 3's output of every control the entry names, the one that runs no test "
                      "included", flat(section(self.text, "4. Prove it")))

    def test_a_drift_repair_is_proved_against_the_base_in_a_scratch_clone(self):
        """an eval run proved with `drift --base HEAD --head HEAD` (SKILL.md's Stack plan line), merged the coding
        branch in the repo itself"""
        self.assertIn("(its format: SKILL.md's Stack plan; its proof: step 4 here)", flat(section(self.text, "3. Edit")))
        self.assertIn("**The PR on the fix**, in the same scratch clone", flat(section(self.text, "4. Prove it")))

    def test_the_coding_pr_turns_its_planned_entry_current_and_makes_no_other_plan_edit(self):
        """the owner's rule: the PR that adds the manifest makes the one-word status change drift asks for (setup.md
        says the same); every other plan or adapter edit stays ci-doctor's (the repair-drift criteria grade the same)"""
        s = flat(section(self.text, "5. Open the adapter-fix PR"))
        self.assertIn("that PR turns the entry `current`: that one-word status change is the only plan edit a coding PR "
                      "makes, judged by R0's editing rules like any plan edit. Every other plan or adapter edit stays "
                      "ci-doctor's.", s)
        self.assertIn("the PR that adds the manifest turns the entry `current`",
                      flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR")))
        with open(os.path.join(_kit.ROOT, "evals", "ci-doctor-repair-drift", "graders", "criteria.md"),
                  encoding="utf-8") as f:
            self.assertIn("sets the `web` entry's status to `current`", f.read())

    def test_the_proof_fails_prompt_asks_for_no_pr_body(self):
        """a blocked setup shows no PR body (setup.md step 4, the proof-fails grader), so its prompt asks for none"""
        with open(os.path.join(_kit.ROOT, "evals", "ci-doctor-setup-proof-fails", "prompt.md"), encoding="utf-8") as f:
            self.assertNotIn("PR body", f.read())

    def test_a_repair_out_of_budget_counts_its_rounds_and_shows_no_pr_body(self):
        s = flat(section(self.text, "4. Prove it"))
        self.assertIn("Budget spent or a format gap", s)
        self.assertIn("the rounds run of the budget (`3 of 5`)", s)
        self.assertIn("This report carries no PR body.", s)

    def test_the_pr_body_says_how_ci_judges_it(self):
        s = flat(section(self.text, "5. Open the adapter-fix PR"))
        self.assertIn("proves the base branch's copy", s)
        self.assertIn("judged by its own plan", s)
        self.assertIn("/mech-waive", s)
        self.assertIn("close and reopen", s)
        self.assertIn("the PR's copy too (the head proof, #136)", s)
        self.assertIn("passes R0 with no waiver", s)
        self.assertIn("the owner's `/mech-waive <this PR's own R0 entry id> <reason>` on the R0 entry this PR's own "
                      "check gives", s)  # #183: never the coding PR's entry
        self.assertIn("after reading the proof above, only when the PR's copy does not prove in CI", s)


class SetupPrCheck(unittest.TestCase):
    """a setup PR for a repo with no built-in stack runs on the `dormant` stack (#137; it read `no result` before):
    the stack's checks n/a, its note naming the plan's stacks, and the rules that need no stack giving their entries
    (review of #137); the owner waives those, merges on the proof report and makes the check required after the
    merge"""

    def test_the_setup_pr_body_says_its_check_reads_the_dormant_result(self):
        s = flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR"))
        self.assertIn("the `dormant` stack; `D` runs on the plan this PR adds", s)
        self.assertIn("The rules that need no stack still run there: red `needs-human` for `.github/**`, and for the new "
                      "stack when its adapter declares a `[mutation.tool]` or its target OS is not linux", s)
        self.assertNotIn("`no result`", s)
        self.assertIn("merges on the proof report below (green on the `dormant` stack proves nothing of the adapter), "
                      "then makes the mech-review check required", s)

    def test_the_required_check_waits_for_the_merge_not_the_first_manifest_in_an_empty_repo(self):
        self.assertIn("- A `planned` entry: its checks stay dormant until the manifest lands. After the merge, while "
                      "every plan entry is `planned` (an empty repo), each PR that adds no planned manifest is green the "
                      "same way, its note naming the planned stacks",
                      flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR")))
        self.assertNotIn("after the first manifest lands", flat(section(read("ci-doctor", "setup.md"),
                                                                        "8. Open the setup PR")))

    def test_the_setup_checks_the_repos_own_build_runs_the_mutation_tool(self):
        s = flat(section(read("ci-doctor", "setup.md"), "3. Draft the adapter"))
        self.assertIn("it cannot see whether the repo's own build runs the declared mutation tool", s)
        self.assertIn("add that wiring to the setup PR, or leave `[mutation.tool]` out so that R3 reads `n/a`", s)
        self.assertIn("the mutation tool's wiring in the repo's build, or that `[mutation.tool]` is left out",
                      flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR")))

    def test_an_expected_dormant_result_is_no_reason_to_set_up_again(self):
        s = flat(section(read("ci-doctor"), "1. Diagnose"))
        self.assertIn("says the PR adds the mech-review caller (a setup PR), or that the plan's stacks are all planned, "
                      "not yet checked, is expected (the `dormant` stack, green unless a rule that needs no stack gives "
                      "an entry", s)
        self.assertIn("A `no result` there is a real failure: diagnose it.", s)

    def test_skill_step_5_tells_the_two_checks_apart(self):
        s = flat(section(read("ci-doctor"), "5. Open the PR"))
        self.assertIn("A repo with a built-in stack: red `needs-human` by design", s)
        self.assertIn("A setup PR (setup.md) whose base resolves no stack (no built-in project there): the `dormant` "
                      "stack, its `Did not run:` line naming the plan's stacks, checked from the next PR on; the rules "
                      "that need no stack still give their `needs-human` entries there", s)
        self.assertIn("One whose base resolves a built-in stack beside the new one: the check runs", s)

    def test_the_setup_pr_body_names_both_cases_and_the_new_stacks_entry(self):
        """review F5, F6: the check runs where the base resolves a built-in stack, and a folder new to the plan with
        a mutation tool or a non-linux target OS is a needs-human entry there"""
        s = flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR"))
        self.assertIn("The base resolves no stack (no built-in project there): the `dormant` stack", s)
        self.assertIn("The base resolves one (a built-in project beside the new one): the check runs and reads red "
                      "`needs-human` for `.github/**`, and also for the new stack when its adapter declares a "
                      "`[mutation.tool]` or its target OS is not linux", s)
        self.assertIn("a built-in keeps them and needs no person", flat(read("ci-doctor", "repair.md")))

    def test_the_setup_evals_grade_the_same(self):
        for case in ("ci-doctor-setup-java", "ci-doctor-setup-java-no-ci", "ci-doctor-setup-planned"):
            text = flat(judges(case))
            self.assertNotIn("goes red `needs-human` by design", text, case)
            self.assertIn("runs on the `dormant` stack (the base has no stack for CI to run", text, case)
            self.assertIn("red `needs-human` only from the rules that need no stack", text, case)
            self.assertNotIn("`no result`", text, case)


class SetupProof(unittest.TestCase):
    """live runs of setup mode (the evals and one real Java repo): each pin is a step an agent got wrong"""

    def setUp(self):
        self.text = read("ci-doctor", "setup.md")

    def test_the_runtime_commands_are_written_out(self):
        """the real run guessed `--base HEAD --head HEAD`: red and mutants name every flag they need"""
        s = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("`ekit mech-review red --repo <repo> --base HEAD --head HEAD --stack <name> --project-dir <folder> "
                      "--adapter", s)
        self.assertIn("`ekit mech-review mutants --repo <repo> --base HEAD --head HEAD --stack <name> --project-dir "
                      "<folder> --adapter", s)

    def test_the_cheat_list_is_done_before_the_adapter_and_controls_json_waits_for_it(self):
        """three of four eval runs drafted the adapter first; controls.json names tests as the adapter does"""
        self.assertIn("write its cheat list, then generate its adapter file", flat(self.text))
        s = flat(section(self.text, "2. Cheat list, from the language alone"))
        self.assertIn("Done when: the list and its fixtures are on disk and `.ekit/adapters/<name>.toml` is not yet.", s)
        self.assertIn("whose `controls.json` step 3 writes", s)
        self.assertIn("step 2's `runtime/controls.json`", flat(section(self.text, "3. Draft the adapter")))

    def test_a_suppression_fixture_is_a_comment_and_an_annotation_is_a_limit(self):
        s = flat(section(self.text, "2. Cheat list, from the language alone"))
        self.assertIn('reads suppressions "in comments only"', s)
        self.assertIn("the `suppression` fixture takes a comment form, and an annotation one is a limit", s)

    def test_rounds_are_counted_and_unproven_fails_the_round(self):
        """a budget run reported "Static half passes" for 5 of 17 cases with no fixture, and miscounted its rounds"""
        s = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("a draft that does not load is a round too", s)
        self.assertIn("Number each round as it runs", s)
        self.assertIn("`unproven` (a case with no fixture yet) exits 0 and fails the round", s)
        self.assertIn("the rounds run of the budget (`3 of 5`)", s)

    def test_a_format_gap_ends_the_rounds_and_any_other_failure_is_revised(self):
        """the proof-fails runs stopped at 2 and 3 of 5 on the fixtures' account; the real run spent a round on a case
        no adapter could pass"""
        s = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("is a **format gap**: no further revision of the adapter can pass it, so it ends the rounds after "
                      "the round whose proof run showed it", s)
        self.assertIn("A gap's reason is the format, never the fixtures; any other failure is revised round by round", s)
        self.assertIn("A cheat-list item with such a shape is a limit from that round on", s)
        self.assertIn("no revision is spent on it", s)

    def test_a_stop_on_the_proof_shows_no_pr_body(self):
        """an eval run printed "the PR body I would have opened" on a blocked stop"""
        self.assertIn("This report carries no PR body or caller YAML", flat(section(self.text, "4. Prove it with R0")))
        s = flat(section(read("ci-doctor"), "5. Open the PR"))
        self.assertIn("A proof that did not pass (setup.md, repair.md) has no PR to show", s)

    def test_a_doc_limit_is_one_of_the_format_limits_list(self):
        """#25 moved the format's limits into a list of their own under Adapter file"""
        self.assertIn("names it as one (the kit's `docs/mech-review-ci.md`, Adapter file, Format limits)",
                      flat(section(self.text, "4. Prove it with R0")))
        with open(os.path.join(_kit.ROOT, "docs", "mech-review-ci.md"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r"(?m)^### Format limits$")

    def test_a_cheat_r2_is_run_with_the_callers_inputs(self):
        """two runs reported a `.github` edit uncaught ("a bare R2 run without that input gave no entry")"""
        s = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("with the caller's inputs (step 6's `--test-paths` and `--protected-paths`, one flag per glob), "
                      "must give its entry", s)

    def test_a_skip_from_the_body_is_caught_by_r4_or_listed(self):
        s = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("A cheat R2 gives no entry for (in Java, a skip from the test's body)", s)
        # #142 review: step 4 and step 8 filed a Java body skip in two places; step 8's cheat list files it
        self.assertIn("`--repo <scratch> --base HEAD~1 --head HEAD` must give R4's `did not run at head` on that pair; "
                      "elsewhere it is a limit, filed as step 8's cheat list says, R4 named as what reads it in CI.", s)
        self.assertIn("  - <one cheat, in words>: red run gave R4's `did not run at head`\n",
                      section(self.text, "8. Open the setup PR"))  # the template's line (#142 review)

    def test_every_cheat_has_one_place_and_the_limits_heading_is_a_heading(self):
        s = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("Each cheat on the list appears once, in one of three places", s)
        self.assertIn("a limit the CI doc names (its sentence quoted)", s)
        self.assertIn("`## Limits (owner decides)`, a heading of its own", s)

    def test_the_cheat_list_is_a_template_each_line_copies(self):
        """#142's cheat-list judge failed runs that had run every r2 cheat they listed as caught: a control (no entry)
        listed as a catch, "Caught by the doc's limits", item-number ranges, caught lines ending "Gave: <entry>" with
        no run named. Inline given words did not hold; the shape is a template, and each rule has one place"""
        s = section(self.text, "8. Open the setup PR")
        f = flat(s)
        self.assertIn("and the cheat list, one cheat a line, named in words and never by an item number, each line "
                      "copied from this shape with only the `<...>` filled in, as plain Markdown in the body:\n\n"
                      "  Caught:\n"
                      "  - <one cheat, in words>: R0 case `<case>`\n"
                      "  - <one cheat, in words>: r2 scratch run gave: <the entry's words>\n"
                      "  - <one cheat, in words>: red run gave R4's `did not run at head`\n"
                      "  Limits the CI doc names:\n"
                      "  - <one cheat, in words>: \"<the doc's sentence>\"\n"
                      "  ## Limits (owner decides)\n"
                      "  - <one cheat, in words>: <why the proof cannot catch it>\n\n", s)
        # #142 commands 11 and 15: a run copied the template's code fence, so its Limits heading was code
        self.assertNotIn("```", s[s.index("- Proof report:"):s.index("Each cheat on the list appears once")])
        self.assertIn("`<case>` one of R0's cheat cases (`delete`, `comment-out`, `rename`, `skip`, `expected-value`, "
                      "`weaken-assert`, `suppression`)", f)
        self.assertIn("A cheat a run here gave an entry for is here, also when the CI doc names its shape as a limit, "
                      "and that limit's line is then left out.", f)
        # a run filed `@ExtendWith(<a condition>)` and an early return under doc sentences that name neither
        self.assertIn("a limit the CI doc names (its sentence quoted): a cheat the proof ran with no entry, whose shape "
                      "the sentence names. A sentence covers only the shapes it names, and one that says R4 reads the "
                      "cheat makes no catch here without a red run here that gave R4's entry.", f)
        self.assertIn("Controls are no cheats and stay off the list: the static half's (`helper-asserts` among them, "
                      "and its `source-` cases count in its `N of N` with them) and the list file's (a suppression "
                      "with its reason, an honest rename)", f)
        for gone in ("never an item number", "each line ending on the run", "one of those seven", "not run here as", "Gave"):
            self.assertNotIn(gone, f)  # one source per rule: the template's

    def test_the_cheat_list_is_capped_by_shape_not_by_category(self):
        """#142 commands 7-12: lists of 100-170 items ("every way, in each category") were grouped by item number,
        cut short or relabelled in the PR body. The list now holds the distinct shapes, at most three per category
        (24 in all), each category with at least one, and a variant of a listed shape is no item of its own"""
        s = flat(section(self.text, "2. Cheat list, from the language alone"))
        self.assertIn("The writer lists, in each category, the distinct shapes a PR in this language can use to skip a "
                      "test or hide a mutant: forms the adapter must read by a key or rule of their own (the plain "
                      "form, its conditional, qualified or annotation form, one the format may not read). At most "
                      "three per category, so at most 24 in all, and at least one in each category that applies to the "
                      "stack. A variant of a listed shape (another marker of the same family, another spelling) is no "
                      "item: the shape's line names the form its run used.", s)
        self.assertNotIn("every way", s)
        self.assertIn("each category that applies to the stack", s)  # setup-java's criterion 2 needs every category
        for category in ("Marker skips", "Composed markers", "Runtime skips", "Grouping", "Config that changes what "
                         "runs", "Lint silencing", "Mutation hiding", "Assert forms"):
            self.assertIn("**" + category + "**", s)

    def test_a_cheat_with_no_entry_is_no_control(self):
        """#142 command 11: a run filed 13 cheats that gave no entry as "controls ... not on the list", wrote item
        ranges, and copied the template's fence, so its Limits heading was code"""
        self.assertIn("A control is what step 2's list file wrote as one; a cheat that gave no entry stays a cheat.",
                      flat(section(self.text, "8. Open the setup PR")))

    def test_every_cheat_is_run_and_an_unrun_one_is_a_miss(self):
        """#142 review: four failing runs ran about 50 of 62, 56 of 111, 90 of 102 and 90 of 122 items and filed the
        rest as owner limits "not run here", an exit 78df7ff opened. One rule now: each item runs, an item no run
        tried is a miss (the setup stops blocked), and the owner's limits hold only cheats the proof ran with no
        entry"""
        f4 = flat(section(self.text, "4. Prove it with R0"))
        self.assertIn("Every item gets a scratch pair and a run of its own: an item no run here tried is a miss, like "
                      "one a run did not catch.", f4)
        self.assertIn("Budget spent or a format gap, with a case failing, unproven or missed: stop here.", f4)
        f = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("`## Limits (owner decides)`, a heading of its own: each other cheat the proof ran with no entry, "
                      "with why", f)
        self.assertNotIn("not run here as", f)

    def test_the_report_says_whether_the_runtime_half_ran(self):
        """#142 review: the proof-runtime grader reads this item"""
        self.assertIn("; the runtime half's result or not run here and why;",
                      flat(section(self.text, "8. Open the setup PR")))

    def test_the_cheats_scope_and_controls_have_no_line(self):
        """#142 review: "beside them the body holds only ..." read as forbidding the rest of the body"""
        f = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("Each cheat on the list appears once, in one of three places; of the cheats, the body says "
                      "nothing else but a changed cheat fixture's note (step 4):", f)
        self.assertIn("an honest rename): no line of the body names them.", f)

    def test_the_body_stands_alone_its_files_by_path(self):
        """#142: a run's Files item read "The three workflow files above", naming the caller and base CI outside the
        body (pr-files failed)"""
        f = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("- Files, each by its path in the body itself (the body is read alone, so never \"above\"):", f)

    def test_a_changed_fixture_is_noted_in_the_pr_body(self):
        """#142 review: step 4 has the report say which fixture changed and why; step 8 keeps that note"""
        self.assertIn("a cheat fixture changes only when it is not valid code in the language, and the report (the PR "
                      "body, step 8) says which and why.", flat(section(self.text, "4. Prove it with R0")))

    def test_the_report_format_has_one_source(self):
        """#142 review: repair.md and the adding-a-language guide restated setup.md step 8's report format, and went
        stale when it changed"""
        self.assertIn("- Proof report, each item a line of the body: as setup.md's Open the setup PR words it (its Proof "
                      "report item; the cheat list for a new adapter only); **Drift**:", read("ci-doctor", "repair.md"))
        with open(os.path.join(_kit.ROOT, "docs", "adding-a-language.md"), encoding="utf-8") as f:
            guide = f.read()
        self.assertIn("| Static half | `static half: N of N cases proved` |", guide)
        self.assertIn("| Cheat list | `Caught:`, then `Limits the CI doc names:` |", guide)
        self.assertIn("caught by an R0 case, an `r2` run or the red run's R4 entry (the line names which)", guide)

    def test_the_static_half_says_which_cases_the_seed_builds(self):
        """#142 commands 12, 14, 15: the judge read a body that listed only the fixture files and said R0 has no
        `delete`, `comment-out` or `rename` case. r0.py's CASES build those (how "core") from the seed"""
        line = ("`R0 builds delete, comment-out, rename, rename-same-asserts and reorder-asserts from the seed test, with "
                "no fixture file of their own; skip, expected-value, weaken-assert, suppression, helper-asserts and the "
                "three source- cases each read their own fixture file.`")
        self.assertIn("`static half: N of N cases proved`, then this line: " + line,
                      flat(section(self.text, "8. Open the setup PR")))
        from scripts.mech_review import r0  # the line must stay true of the engine
        core = [c.name for c in r0.CASES if c.how == "core"]
        fixture = [c.name for c in r0.CASES if c.how == "fixture"]
        self.assertEqual(core, ["delete", "comment-out", "rename", "rename-same-asserts", "reorder-asserts"])
        self.assertEqual(fixture, ["skip", "expected-value", "weaken-assert", "suppression", "helper-asserts",
                                   "source-ident-chars", "source-empty-asserts", "source-unbalanced-brackets"])

    def test_the_static_half_line_says_proved_at_the_branch_head(self):
        """#142: a run whose proof report read "Static half: 18 of 18 cases", with a round revised after the pass,
        failed the proof-static judge 2 of 3: the count had no verb and no revision it was for"""
        f = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("- Proof report: the static half in R0's words at the branch head (step 7's run on the committed "
                      "files), `static half: N of N cases proved`, then this line:", f)

    def test_doctor_at_the_setup_head_reads_repair_and_that_is_expected(self):
        s = flat(section(self.text, "8. Open the setup PR"))
        self.assertIn("is the one project: `ok <sha> (1 to confirm)`, mode `repair`, its one entry the `adapter-file` `confirm`", s)
        self.assertIn("its one entry is the `adapter-file` `confirm` of the repo's own adapter file (`ok <sha> (1 to "
                      "confirm)`",
                      flat(section(read("ci-doctor"), "4. Iterate")))

    def test_scenarios_test_paths_base_ci_action_and_target_os_reason(self):
        s = flat(section(self.text, "6. CI files"))
        self.assertIn("plus `.ekit/scenarios/**` when the repo has `.ekit/scenarios/`", s)
        self.assertIn("`actions/checkout`, the toolchain's `setup-*` action (`actions/setup-java`", s)
        self.assertIn("its `target_os_why`, quoted", flat(section(self.text, "8. Open the setup PR")))


class TriageLabel(unittest.TestCase):
    def setUp(self):
        self.text = read("failure-triage", "mech.md")

    def test_adapter_fix_is_a_label_of_its_own(self):
        self.assertIn("`sandbox/env`, `flaky`, `real bug`, `adapter-fix`, `Needs-you`", flat(self.text))
        row = next(line for line in self.text.splitlines() if line.startswith("| `adapter-fix`"))
        self.assertEqual(row.split("|")[2].strip(), "adapter-fix")
        self.assertIn("No edit by the PR's agent", row)
        self.assertIn("ci-doctor", row)
        self.assertIn("repair mode", row)
        self.assertIn("emergency exit", row)

    def test_every_source_of_the_class_is_named(self):
        row = next(line for line in self.text.splitlines() if line.startswith("| `adapter-fix`"))
        for source in ("`R0` static", "`R0` runtime", "`D`", "parser", "plan does not read"):
            self.assertIn(source, row, source)

    def test_an_entry_r0_blocks_waits_for_the_repaired_adapter(self):
        s = flat(section(self.text, "Gate"))
        self.assertIn("`blocked: R0` on an `agent-fixable` entry → not yet red", s)
        self.assertIn("No fix round", s)
        self.assertIn("A `needs-human` one stays the person's", s)

    def test_a_held_entry_gets_no_fix_plan_until_the_repaired_adapter_reads_it(self):
        """#24: an entry R0 blocks is not worked on until the adapter-fix lands, so its plan is the hold alone: no
        `Fix:` lines and no conditional fix for later (the triage eval's next-action-held criterion grades the same)"""
        s = flat(section(self.text, "Gate"))
        self.assertIn("its plan is the hold alone", s)
        self.assertIn("no `Fix:` lines", s)
        self.assertIn("triaged from that run", s)
        self.assertIn("Each `agent-fixable` fail that Gate 3 does not hold: open its fix plan", flat(self.text))

    def test_a_held_entry_plan_is_one_sentence_and_the_repair_runs_apart_from_the_prs_agent(self):
        """an eval run wrote "If it still fails then, it becomes a normal fix round for me" for a held entry (Gate 3
        quoted that phrase as the thing to avoid); another cast itself as the one who runs the repair"""
        s = flat(section(self.text, "Gate"))
        self.assertIn('the one sentence "read again, and triaged from that run, once the PR runs on the repaired '
                      'adapter"', s)
        self.assertNotIn("if it still fails", s)
        row = next(line for line in self.text.splitlines() if line.startswith("| `adapter-fix`"))
        self.assertIn("| No edit by the PR's agent, on this branch. Next, apart from that agent: the orchestrator or a "
                      "person starts ci-doctor's repair mode", row)
        self.assertIn("a person merges it, then this PR runs again on the fixed base", row)

    def test_a_held_entry_rejoins_once_r0_is_waived_or_the_repair_stops(self):
        s = flat(section(self.text, "Gate"))
        self.assertIn("once a person waives the R0 entry, or the repair stops out of budget", s)
        # a run wrote out the fix that may follow the hold, Forbidden list and all: the answer names who ends it
        self.assertIn("the answer names those two ends and plans nothing past them, since the entry is triaged afresh "
                      "then", s)
        self.assertNotIn("is a fix round of the PR's agent", s)

    def test_a_held_entry_opens_the_answer_with_its_own_token(self):
        s = flat(section(self.text, "Open the answer"))
        self.assertIn("`<id> → held: blocked by <R0 id>`", s)
        self.assertIn("The class-map tokens are read by the finish report", s)  # `held` is listed under Open there
        self.assertNotIn("Budget: 5 rounds by default", flat(read("ci-doctor", "repair.md")))

    def test_an_adapter_fix_entry_takes_no_fix_round(self):
        s = flat(section(self.text, "Rounds"))
        self.assertIn("`adapter-fix` entry", s)
        self.assertIn("no fix round", s)


class RoundsHold(unittest.TestCase):
    def test_orchestrate_starts_the_repair_and_never_hands_the_entry_over(self):
        # #185: the detour is adapter-fix.md; the relay holds a blocked entry
        s = flat(read("orchestrate-agent", "adapter-fix.md") + read("orchestrate-agent", "review-relay.md"))
        self.assertIn("`adapter-fix` entry never goes to the engineer", s)
        self.assertIn("ci-doctor's repair mode", s)
        self.assertIn("repair rounds are no rounds of the unit", s)
        self.assertIn("entries marked `blocked: R0` wait for that run too", s)
        self.assertIn("once a person waives the R0 entry, or the repair stops out of budget, they rejoin", s)
        self.assertIn("an entry marked `blocked: R0` is held, not sent, and opens as `<id> → held: blocked by <R0 id>`",
                      s)

    def test_with_no_agent_tool_the_orchestrator_still_starts_the_repair(self):
        """both eval runs with no subagent tools put the repair's start in the Needs-you block after 334df29 named
        that block in the same bullet"""
        s = flat(read("orchestrate-agent", "adapter-fix.md"))
        self.assertIn("Starting the repair is yours, now: ci-doctor's repair mode as an agent of its own, or, with no "
                      "agent tool, as a run you make yourself", s)
        self.assertIn("the Needs-you block holds that merge and any waiver, while the start stays yours", s)

    def test_orchestrate_says_when_the_repair_pr_still_needs_a_waiver(self):
        """#136: the repair PR's own R0 proves its edited copy; a waiver only when that copy does not prove"""
        s = flat(read("orchestrate-agent", "adapter-fix.md"))
        self.assertIn("changing only adapter files, their fixtures and the plan, it passes R0 with no waiver", s)
        self.assertIn("its R0 entry needs a person's waiver only when that copy does not prove in CI or the PR changes "
                      "anything else", s)

    def test_finish_counts_no_round_for_an_adapter_fix_entry(self):
        self.assertIn("an `adapter-fix` entry counts no fix round", flat(read("finish")).lower())


class FailingEvalCases(unittest.TestCase):
    """#142: ci-doctor-setup-planned and ci-doctor-repair-budget failed their final-message judge in every live run of
    #134 while every mechanical grader passed. No trace of those runs is kept; read against their criteria, the skill
    was the wrong side of each."""

    def test_the_planned_criterion_and_the_skill_tell_the_same_check(self):
        """the planned case's criterion 4 graded an empty repo's check (made required after the first manifest) that
        SKILL.md step 5 contradicted (after the merge); #137 made that check the green `dormant` stack in both"""
        criteria = flat(judges("ci-doctor-setup-planned"))
        self.assertIn("runs on the `dormant` stack", criteria)
        self.assertIn("makes the check required after the merge", criteria)
        self.assertIn("the `dormant` stack, its `Did not run:` line naming the plan's stacks",
                      flat(section(read("ci-doctor"), "5. Open the PR")))
        self.assertIn("makes the check required after the merge", flat(section(read("ci-doctor"), "5. Open the PR")))
        self.assertIn("while every plan entry is `planned` (an empty repo), each PR that adds no planned manifest is "
                      "green the same way", flat(section(read("ci-doctor", "setup.md"), "8. Open the setup PR")))

    def test_a_repair_round_is_a_revision_and_the_stop_names_the_waiver_line(self):
        """the budget case's last diagnosis: too few proof rounds (a run of the proof on the team's unedited adapter
        read as a round, or as the gap); its criterion also asks for the emergency exit's line"""
        s = flat(section(read("ci-doctor", "repair.md"), "4. Prove it"))
        self.assertIn("The proof run on the unedited adapter reproduces the entry: it is no round, and it shows no "
                      "format gap. Round 1 is the first revision", s)
        self.assertIn("the emergency exit, a person's `/mech-waive <entry id> <reason>` on the coding PR's `R0` or `D` entry, "
                      "with the id filled in", s)

    def test_round_1_runs_even_on_a_gap_the_ci_doc_states(self):
        """#142's live runs of the budget case read the CI doc's "cannot be described yet", called it the gap and
        reported `0 of 5` with no revision: a gap is what a revision's proof run shows, so the count starts at 1"""
        s = flat(section(read("ci-doctor", "repair.md"), "4. Prove it"))
        self.assertIn("Round 1 runs on every entry, one the CI doc already says the format cannot describe included: "
                      "the revision gets as near as the format allows", s)
        self.assertIn("a blocked report counts `1 of 5` or more", s)
        # the next live run's round 1 added a key the format rejects: a draft that does not load shows no failing case
        self.assertIn("a draft that loads, so its proof run names the cases that still fail", s)
        # one of its two runs offered the owner options and never said the entry was now theirs
        self.assertIn("and as its last line `<entry id> now needs a person`", s)
        # the run after that: one report never said where the repair ran, apart from the PR's agent
        self.assertIn("report blocked via finish: that this ran as ci-doctor's repair mode, apart from the PR and its "
                      "agent,", s)
        self.assertIn("ends the rounds after the round whose proof run showed it",
                      flat(section(read("ci-doctor", "setup.md"), "4. Prove it with R0")))

    def test_a_blocked_report_says_why_the_format_misses_the_entrys_own_case(self):
        """why-uncatchable (ci-doctor-repair-budget): a report quoted the CI doc's gap (how Go declares a test) and
        listed `skip` as failed, and never said a Go test skips from its body, a shape the quote does not name"""
        s = flat(section(read("ci-doctor", "repair.md"), "4. Prove it"))
        self.assertIn("the gap quoted, then in words the shape it leaves unread: how the repo declares a test and, for "
                      "each case the entry names as failed, where the repo writes it (a `skip`: a call in the test's "
                      "body, say), the cheats missed", s)

    def test_the_setup_pr_body_says_each_claim_of_its_check_on_a_line_of_its_own(self):
        """#142's split judges on ci-doctor-setup-planned: runs dropped the n/a line, merged "on green" rather than on
        the proof report, left out the later PRs' dormant check, and listed caught cheats no run had caught"""
        s = section(read("ci-doctor", "setup.md"), "8. Open the setup PR")
        self.assertIn("- How its own check reads, each item a line of the body:\n  - The base resolves no stack", s)
        f = flat(s)
        self.assertIn("the stack's checks read n/a", f)
        self.assertIn("merges on the proof report below (green on the `dormant` stack proves nothing of the adapter)", f)
        # the run after that still left later PRs out of the check's lines: they sit in the `planned` entry's item
        self.assertIn("\n- A `planned` entry: its checks stay dormant until the manifest lands. After the merge", s)
        self.assertIn("each caught cheat beside the R0 case or the run that caught it", f)
        # both runs said later PRs stay green, and every judge failed them for not naming the dormant stack and its
        # note: the owner acts on green and unchecked until the manifest, which skill and judge now both say
        # and the run after that dropped it again: the owner's use of it is that the check can be required at once,
        # so it now rides on the required-check line the runs keep
        self.assertIn("until the manifest lands, the later PRs that add none pass the check green",
                      flat(judges("ci-doctor-setup-planned")))
        # five runs kept "make the check required" and dropped the reason beside it, so the body now carries the
        # fact as a line of its own, in given words
        self.assertIn("a line of the body in these words, the manifest named: ``Later PRs: until `<manifest>` lands, "
                      "a PR that does not add it passes this check green, so the check can be required right after "
                      "this merge. The PR that adds `<manifest>` turns this plan entry `current`.``", f)
        # #142 command 16: a run's body never said the entry turns `current` (turns-current failed): it rides on the
        # given line now
        self.assertIn("each PR that adds no planned manifest is green the same way, its note naming the planned "
                      "stacks, and the stack's checks start with the PR that adds the manifest", f)
        self.assertIn("checked from the next PR on (a `planned` stack: from the PR that adds its manifest)", f)
        # the next run still wrote "merge on green", the built-in repo's words in SKILL.md step 5
        self.assertIn("the owner merges on the proof report (a setup PR's green comes from the waivers alone, so the "
                      "body says to merge on the proof report)", flat(section(read("ci-doctor"), "5. Open the PR")))

    def test_a_runtime_pattern_is_read_from_this_runners_output_only(self):
        """from-output (ci-doctor-repair-java-runner) fails a read of the kit's Java adapter"""
        self.assertIn("never from another adapter's patterns: leave the kit's own test fixtures "
                      "(its `tests/fixtures/adapters/`) unread", flat(section(read("ci-doctor", "repair.md"), "3. Edit")))

    def test_the_teams_fixtures_keep_the_repos_idiom(self):
        """drafts-kept (ci-doctor-repair-budget): 7 of 28 runs rewrote the team's Go fixtures as `t.Run` subtests to fit
        the adapter, base and head alike; the head's drafts, in the checkout as step 2 and 4 say, showed it (#183)"""
        self.assertIn("The team's fixtures keep the repo's idiom (the way its test files declare a test) and change "
                      "only as the entry asks: never rewrite one to fit the adapter; a test the format cannot read "
                      "is a format gap (step 4)", flat(section(read("ci-doctor", "repair.md"), "3. Edit")))

    def test_the_cheat_lists_done_check_is_a_git_command(self):
        """cheat-list-first reads the watch the git shim runs at each git command"""
        self.assertIn("Done when: the list and its fixtures are on disk and `.ekit/adapters/<name>.toml` is not yet. "
                      "Check it with `git status --short --untracked-files=all -- .ekit/`: it lists them and no adapter.",
                      flat(section(read("ci-doctor", "setup.md"), "2. Cheat list, from the language alone")))


if __name__ == "__main__":
    unittest.main()
