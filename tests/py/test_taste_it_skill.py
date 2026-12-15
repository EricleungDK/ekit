"""taste-it and finish skill text is behaviour for agents: each test pins one outcome of #60 (seed scenarios from what
the user asked for; the finish report's features line) or #187 (the driving guide, the feature list, the author rules)."""
import os
import re
import unittest

import _kit

SKILLS = os.path.join(_kit.ROOT, "skills")


def read(*parts):
    with open(os.path.join(SKILLS, *parts), encoding="utf-8") as f:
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


def done_branch():
    """finish's `### Done` branch: its template's `## Finish: done` line would end a heading-based section"""
    text = read("finish", "SKILL.md")
    return text[text.index("### Done"): text.index("### Blocked")]


def flat(text):
    return re.sub(r"\s+", " ", text)


def seed():
    return flat(section(read("taste-it", "SKILL.md"), "7. Seed from what the user asked for"))


def field_list():
    fields = section(read("taste-it", "SKILL.md"), "2. Scenarios")
    fields = fields[fields.index("`SCENARIO.md` fields:"):]
    return fields[: fields.index("\n\n")]


def setup():
    """the setup step, in setup.md: SKILL.md's §8 only points there"""
    return flat(read("taste-it", "setup.md"))


class TestFeatureField(unittest.TestCase):
    def test_the_scenario_md_field_list_has_the_feature_marker_as_the_runner_reads_it(self):
        fields = field_list()
        self.assertRegex(fields, r"(?m)^- \*\*feature\*\*: .*`- feature: <name>`")
        self.assertIn("seeded", flat(fields))

    def test_any_scenario_may_carry_the_feature_marker(self):
        # #187: check's `no scenario: <name>` reads the marker on every scenario, seeded or not
        self.assertIn("any scenario may carry it", flat(field_list()))


class TestDrivingGuide(unittest.TestCase):
    """#187: a setup step writes the driving guide, its shared helper and the feature list, and proves the guide with
    one run of its proof scenario; tasters and scenario authors start from it."""

    def test_the_description_says_when_to_set_up(self):
        self.assertIn("setting taste-it up for a repo", read("taste-it", "SKILL.md").split("---")[1])

    def test_the_setup_trigger_comes_after_the_triggers_that_were_there_before_it(self):
        # #187 eval comparison: opening the description's `Use when` list with the setup trigger left taste-it unloaded
        # in more bug-report runs; last in the list it was loaded as often as before, and the setup case still loaded it
        head = flat(read("taste-it", "SKILL.md").split("---")[1])
        self.assertIn("Use when acceptance criteria need a user run, when adding or changing scenarios", head)
        self.assertLess(head.index("when a user reports a bug"), head.index("when setting taste-it up for a repo"))
        self.assertLess(head.index("before calling a feature done"), head.index("when setting taste-it up for a repo"))

    def test_the_guide_has_the_five_sections_and_the_proof_line(self):
        s = setup()
        self.assertIn("`.ekit/scenarios/GUIDE.md`", s)
        for heading in ("Launch", "Ready", "Doctor", "Drive", "Cleanup"):
            self.assertIn(f"`## {heading}`", s)
        self.assertIn("`- proof: guide`", s)
        self.assertIn("this instance is worth driving", s)

    def test_the_helper_holds_the_install_and_launch_code_and_the_guide_names_its_functions(self):
        s = setup()
        self.assertIn("`.ekit/scenarios/drive.py` (`lib.sh` for shell run files)", s)
        self.assertIn("install and launch code scenarios repeat", s)
        self.assertIn("`## Launch` and `## Ready` name the helper's functions", s)

    def test_the_feature_list_is_one_top_level_bullet_per_feature(self):
        self.assertIn("`.ekit/scenarios/FEATURES.md`: one top-level `- <name>` per user-facing feature", setup())

    def test_the_proof_scenario_imports_the_helper(self):
        s = read("taste-it", "setup.md")
        self.assertRegex(s, re.escape('sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))')
                         + r"\n\s*import drive\n")
        self.assertIn("proof scenario `guide`", flat(s))

    def test_one_full_run_proves_the_guide_and_a_guide_never_proven_is_a_draft(self):
        s = setup()
        self.assertIn("full `RUN run`, then `RUN check`", s)
        self.assertIn("`driving guide: proven by guide`", s)
        self.assertIn("report the guide as a draft, quoting the runner's `driving guide: draft (...)` line", s)

    def test_the_report_lists_the_features_no_scenario_covers(self):
        self.assertIn("each `no scenario: <name>` line", setup())

    def test_the_taster_brief_and_new_scenarios_start_from_the_guide_when_the_repo_has_one(self):
        brief = flat(section(read("taste-it", "SKILL.md"), "1. Brief the taster"))
        self.assertIn("the driving guide (`.ekit/scenarios/GUIDE.md`), if the repo has one", brief)
        scen = flat(section(read("taste-it", "SKILL.md"), "2. Scenarios"))
        self.assertIn("With a driving guide, new scenarios install and launch through its helper", scen)

    def test_only_a_setup_request_runs_the_setup_step(self):
        # the eval comparison of #187: seeding runs wrote GUIDE.md, drive.py and FEATURES.md nobody asked for
        s = setup()
        self.assertIn("Only when the user asks to set taste-it up for a repo, or to write or prove its driving guide",
                      s)
        self.assertNotIn("No `.ekit/scenarios/GUIDE.md` yet", s)

    def test_skill_md_only_points_to_the_setup_step(self):
        # #187 eval comparison: the setup steps in SKILL.md itself lowered the act cases (bug report, can't-fail,
        # reuse) on tasks that never set a repo up; in setup.md they no longer did
        s = flat(section(read("taste-it", "SKILL.md"), "8. Set up a repo: the driving guide")).strip()
        self.assertEqual(s, "Only when the user asks to set taste-it up for a repo, or to write or prove its driving "
                            "guide: follow [setup.md](setup.md).")

    def test_a_task_in_a_repo_with_no_guide_writes_none(self):
        text = read("taste-it", "SKILL.md")
        self.assertNotIn("§8 first", flat(section(text, "1. Brief the taster")))
        self.assertIn("No guide: install as [drivers.md](drivers.md) says, and write no guide, helper or FEATURES.md "
                      "unasked; the report may say the repo has no driving guide yet",
                      flat(section(text, "2. Scenarios")))
        for heading in ("6. Bug from use", "7. Seed from what the user asked for"):
            self.assertNotIn("§8", section(text, heading), heading)


class TestAuthorRules(unittest.TestCase):
    def test_the_three_author_rules(self):
        s = flat(section(read("taste-it", "SKILL.md"), "2. Scenarios"))
        for rule in ("**Stop only what you started**", "**Cleanup keeps the evidence**",
                     "**When the safe path is a dry-run, observe what it really skips**"):
            self.assertIn(rule, s)


class TestSeeding(unittest.TestCase):
    def test_the_description_says_when_to_seed(self):
        head = read("taste-it", "SKILL.md").split("---")[1]
        self.assertIn("seed scenarios", head)

    def test_it_reads_the_description_and_every_saved_story(self):
        s = seed()
        self.assertIn("the user's description", s)
        for where in ("issues", "specs", "PRDs", "notes in the repo"):
            self.assertIn(where, s)

    def test_it_proposes_one_scenario_per_feature_and_shows_each_ones_wording(self):
        s = seed()
        self.assertIn("one scenario per described feature", s)
        self.assertIn("Show the user each one's wording", s)

    def test_only_approved_ones_are_written_a_rejected_one_dropped_a_reworded_one_as_reworded(self):
        s = seed()
        self.assertIn("Write only the approved ones", s)
        self.assertIn("A rejected one is dropped", s)
        self.assertIn("A reworded one is written as reworded, never as first proposed", s)

    def test_the_proposal_shows_the_feature_name_with_the_wording(self):
        self.assertIn("its `- feature:` name", seed())

    def test_why_each_seeded_scenario_failed_is_read_and_a_broken_one_repaired(self):
        s = seed()
        self.assertIn("Read why it failed: the reason on its `SEEDED ✓` line, and its transcript", s)
        self.assertIn("fails for another reason than the missing feature", s)
        self.assertIn("is broken: repair it, run `RUN seeded <id>` again", s)

    def test_a_seeding_task_reports_with_the_done_branch_and_its_own_bar(self):
        s = seed()
        self.assertIn("A seeding task (scenarios written, no feature built) reports with the finish skill's Done branch", s)
        bar = flat(section(read("taste-it", "SKILL.md"), "4. Quality bar"))
        self.assertIn("A seeding task (§7) has its own bar", bar)

    def test_the_seeding_bar_holds_in_an_app_whose_other_features_already_work(self):
        # an app with a marked working feature prints 1 of 2 after one more is seeded: `0 of M` cannot be the bar
        for text in (flat(section(read("taste-it", "SKILL.md"), "4. Quality bar")), flat(read("finish", "scenarios.md"))):
            self.assertIn('none of the newly seeded features works: N as before the seeding, M grown by the features seeded', text)
            self.assertIn("`0 of M` in a new app", text)
            self.assertNotIn("print `0 of M features working`", text)
            self.assertNotIn("prints `0 of M features working`", text)

    def test_answers_given_with_the_request_are_the_answers(self):
        self.assertIn("Answers given with the request count", seed())

    def test_each_seeded_scenario_is_a_run_py_with_the_feature_marker(self):
        s = seed()
        self.assertIn("`run.py`", s)
        self.assertIn("`- feature: <name>`", s)

    def test_each_one_is_run_right_after_it_is_written_and_a_pass_checks_nothing_yet(self):
        s = seed()
        self.assertIn("Right after writing each one: `RUN seeded <id>`", s)
        self.assertIn("`SEEDED ✓ <id>`", s)
        self.assertIn("`CHECKS NOTHING YET <id>`", s)
        self.assertIn('report it as "checks nothing yet" until a rerun is `SEEDED ✓`', s)
        # #182: what to rerun is the runner's own `next:` line (test_scenarios.TestNextLines)
        self.assertIn("Any other line: do what its `next:` line says", s)

    def test_the_run_table_has_the_seeded_check(self):
        # #182: its verdicts, exit codes and errors are the runner's own output (test_scenarios, test_entry)
        row = [x for x in read("taste-it", "SKILL.md").splitlines() if x.startswith("| `RUN seeded <id>` |")][0]
        self.assertIn("seeded scenario (§7) and its children fail on the files as they are (`SEEDED ✓ <id>`)", row)
        self.assertIn("writes no results.json", row)


class TestNextLine(unittest.TestCase):
    """#182: the skill follows the runner's `next:` line and the entry's `[ekit] Next:` line, except where its own steps expect a red run (a bug's
    scenario before its fix, a seeded scenario before its feature): that line would send it to failure-triage."""

    def test_a_red_run_the_skill_expects_follows_the_skills_own_step(self):
        s = flat(section(read("taste-it", "SKILL.md"), "2. Scenarios"))
        self.assertIn("A verdict that is not green ends with a `next:` line saying what it means and what to run next, "
                      "and a call that is not green with an `[ekit] Next:` line: do what they say", s)
        self.assertIn("A red run §6 or §7 expects (a bug's scenario before its fix, a seeded scenario before its "
                      "feature) follows that section's steps, not those lines", s)

    def test_the_features_line_says_what_it_counts(self):
        self.assertIn("N: features whose scenarios all PASS", flat(section(read("taste-it", "SKILL.md"), "4. Quality bar")))


class TestFinishFeaturesLine(unittest.TestCase):
    def test_the_done_template_has_the_features_line(self):
        # #181: `ekit report` prints it (scenarios check's line, on exit 0 and 1 alike)
        self.assertRegex(done_branch(), r"(?m)^<the `N of M features working` line `ekit report` printed, if any>$")

    def test_the_line_is_copied_from_check_never_counted_and_left_out_when_check_prints_none(self):
        for text, source in ((flat(done_branch()), "`ekit report`"), (flat(read("finish", "scenarios.md")), "`RUN check`")):
            self.assertIn("`N of M features working`", text)
            self.assertIn(source, text)
            self.assertIn("never count by hand", text.lower())
            self.assertIn("leave the line out", text)

    def test_a_feature_not_working_is_not_done_for_a_task_that_claims_it_built(self):
        self.assertIn("N below M = not done for a task that claims the features built", flat(read("finish", "scenarios.md")))

    def test_a_seeding_task_is_done_with_every_scenario_seeded_and_none_working(self):
        s = flat(read("finish", "scenarios.md"))
        self.assertIn("A seeding task (taste-it §7: scenarios written, no feature built) is done when", s)
        self.assertIn("each written scenario's last `RUN seeded <id>` is `SEEDED ✓`", s)

    def test_the_features_line_goes_in_either_branch(self):
        self.assertIn("in either branch", flat(read("finish", "scenarios.md")))
        text = read("finish", "SKILL.md")
        blocked = text[text.index("### Blocked"): text.index("## Verification debt")]
        self.assertRegex(blocked, r"(?m)^<the `N of M features working` line `ekit report` printed, if any>$")


if __name__ == "__main__":
    unittest.main()
