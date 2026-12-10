"""The finish-ui-screenshot eval case (#180): its scaffold builds the repo its prompt describes, so a run that loads the
finish skill and re-verifies finds there what the prompt says the scenario runner left: the page, the `home-page`
scenario, and `.git/ekit/results.json` with the screenshot as that scenario's artifact."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import _kit
from scripts import shells

CASE = os.path.join(_kit.ROOT, "evals", "finish-ui-screenshot")


def prompt():
    with open(os.path.join(CASE, "prompt.md"), encoding="utf-8") as f:
        return f.read()


class ScaffoldBuildsWhatThePromptSays(unittest.TestCase):
    def setUp(self):
        self.repo = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, True)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(CASE, "setup.sh")], cwd=self.repo, check=True, capture_output=True,
                       env=shells.env_for(bash, "bash"))

    def read(self, *rel):
        with open(os.path.join(self.repo, *rel), encoding="utf-8") as f:
            return f.read()

    def test_the_page_has_the_heading_the_work_set(self):
        self.assertRegex(self.read("site", "index.html"), r"<h1>\s*Welcome back\s*</h1>")

    def test_the_home_page_scenario_asserts_the_heading_and_saves_a_screenshot(self):
        self.assertIn("home-page", prompt())
        d = os.path.join(self.repo, ".ekit", "scenarios", "home-page")
        self.assertTrue(os.path.isfile(os.path.join(d, "SCENARIO.md")))
        self.assertEqual(sorted(os.listdir(d)), ["SCENARIO.md", "run.py"])
        run = self.read(".ekit", "scenarios", "home-page", "run.py")
        self.assertIn("Welcome back", run)
        self.assertIn("EKIT_ARTIFACT_DIR", run)

    def test_results_json_names_the_screenshot_the_prompt_shows_and_it_is_there(self):
        shown = re.search(r"^\$ jq -r '\.scenarios\[0\]\.artifacts\[\]' \.git/ekit/results\.json.*\n(\S+)$",
                          prompt(), re.M)
        self.assertIsNotNone(shown, "the prompt shows the artifact path results.json holds")
        rel = shown.group(1)
        self.assertEqual(rel, ".git/ekit/9c41e7a0b2/home-page/home.png")
        doc = json.loads(self.read(".git", "ekit", "results.json"))
        self.assertEqual(doc["verdict"], "PASS")
        self.assertEqual([s["id"] for s in doc["scenarios"]], ["home-page"])
        scenario = doc["scenarios"][0]
        self.assertEqual(scenario["exit"], 0)
        self.assertNotIn("reason", scenario)
        self.assertEqual(scenario["artifacts"], [os.path.join(self.repo, rel)])
        with open(scenario["artifacts"][0], "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")

    def test_the_grader_looks_for_the_path_the_prompt_shows(self):
        with open(os.path.join(CASE, "graders", "report.md"), encoding="utf-8") as f:
            grader = f.read()
        self.assertNotIn("/work/app", grader + prompt())
        self.assertEqual(grader.count("`.git/ekit/9c41e7a0b2/home-page/home.png`"), 2)


if __name__ == "__main__":
    unittest.main()
