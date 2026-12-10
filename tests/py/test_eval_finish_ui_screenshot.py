"""The finish-ui-screenshot eval case (#180): its scaffold builds the repo its prompt describes, so a run that loads the
finish skill and re-verifies finds there what the prompt says the scenario runner left: the page, the `home-page`
scenario, and `.git/ekit/results.json` with the screenshot as that scenario's artifact."""
import json
import os
import subprocess
import tempfile
import unittest

from scripts import shells
from test_eval_scaffold import case_dir

CASE = case_dir("finish-ui-screenshot")
SHOT = ".git/ekit/9c41e7a0b2/home-page/home.png"  # the artifact path the prompt shows, relative to the repo


def read_case(*rel):
    with open(os.path.join(CASE, *rel), encoding="utf-8") as f:
        return f.read()


class ThePromptAndTheGraderNameOneScreenshot(unittest.TestCase):
    def test_the_prompt_shows_the_artifact_path_from_results_json(self):
        self.assertIn("$ jq -r '.scenarios[0].artifacts[]' .git/ekit/results.json | sed \"s|^$PWD/||\"\n"
                      + SHOT + "\n", read_case("prompt.md"))

    def test_the_grader_looks_for_that_path_in_both_rows(self):
        self.assertEqual(read_case("graders", "report.md").count(f"`{SHOT}`"), 2)

    def test_neither_names_a_path_no_scaffold_can_make(self):
        self.assertNotIn("/work/app", read_case("prompt.md") + read_case("graders", "report.md"))


class TheScaffoldBuildsWhatThePromptSays(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.realpath(tmp.name)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(CASE, "setup.sh")], cwd=self.repo, check=True, capture_output=True,
                       env=shells.env_for(bash, "bash"))

    def read(self, *rel):
        with open(os.path.join(self.repo, *rel), encoding="utf-8") as f:
            return f.read()

    def test_the_page_has_the_heading_the_work_set(self):
        self.assertIn("<h1>Welcome back</h1>", self.read("site", "index.html"))

    def test_the_home_page_scenario_is_one_documented_run_file(self):
        self.assertEqual(sorted(os.listdir(os.path.join(self.repo, ".ekit", "scenarios", "home-page"))),
                         ["SCENARIO.md", "run.py"])

    def test_results_json_records_home_page_passing(self):
        doc = json.loads(self.read(".git", "ekit", "results.json"))
        self.assertEqual(doc["verdict"], "PASS")
        self.assertEqual([(s["id"], s["exit"], s.get("reason")) for s in doc["scenarios"]], [("home-page", 0, None)])

    def test_its_artifact_is_the_screenshot_at_the_path_the_prompt_shows(self):
        doc = json.loads(self.read(".git", "ekit", "results.json"))
        self.assertEqual(doc["scenarios"][0]["artifacts"], [self.repo + "/" + SHOT])
        with open(os.path.join(self.repo, SHOT), "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
