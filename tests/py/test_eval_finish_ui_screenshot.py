"""The finish-ui-screenshot eval case (#180): its scaffold builds the repo its prompt describes, so a run that loads the
finish skill and re-verifies finds there what the prompt says the scenario runner left: the page, the `home-page`
scenario, and `.git/ekit/results.json` with the screenshot as that scenario's artifact."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _kit
from scripts import shells
from test_eval_scaffold import case_dir

CASE = case_dir("finish-ui-screenshot")
RUNNER = os.path.join(_kit.SCRIPTS, "scenarios.py")
VERIFY = os.path.join(_kit.SCRIPTS, "task-verify.py")
# the files the eval sandbox puts in the run's dir while a command runs (seen in its traces' `git status`)
SANDBOX = (".bashrc", ".bash_profile", ".profile", ".zshrc", ".zprofile", ".ripgreprc", ".mcp.json", ".gitmodules",
           ".vscode/x", ".idea/x", ".claude/x", ".eval-artifacts/x")


def shown_artifacts():
    """the artifact paths the prompt shows, relative to the repo, in the order results.json lists them"""
    text = read_case("prompt.md")
    block = text[text.index("$ jq -r '.scenarios[0].artifacts[]'"):]
    block = block[block.index("\n") + 1: block.index("```")]
    return block.split()


def read_case(*rel):
    with open(os.path.join(CASE, *rel), encoding="utf-8") as f:
        return f.read()


class ThePromptAndTheGraderNameOneScreenshot(unittest.TestCase):
    def test_the_prompt_shows_the_aria_snapshot_and_the_screenshot(self):
        self.assertEqual([os.path.basename(p) for p in shown_artifacts()], ["home.aria.yml", "home.png"])

    def test_the_grader_looks_for_the_screenshot_path_in_both_rows(self):
        self.assertEqual(read_case("graders", "report.md").count(f"`{shown_artifacts()[1]}`"), 2)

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

    def test_its_artifacts_are_the_files_the_prompt_shows(self):
        doc = json.loads(self.read(".git", "ekit", "results.json"))
        self.assertEqual(doc["scenarios"][0]["artifacts"], [self.repo + "/" + p for p in shown_artifacts()])

    def test_the_screenshot_is_a_png(self):
        with open(os.path.join(self.repo, shown_artifacts()[1]), "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")

    def test_the_aria_snapshot_names_the_heading(self):
        self.assertIn('- heading "Welcome back" [level=1]', self.read(shown_artifacts()[0]))

    def test_the_artifacts_sit_in_the_runners_dir_for_this_tree(self):
        tree = subprocess.run([sys.executable, RUNNER, "--repo", self.repo, "tree-hash"], capture_output=True,
                              text=True, check=True).stdout.strip()
        self.assertEqual({os.path.dirname(os.path.dirname(p)) for p in shown_artifacts()}, {".git/ekit/" + tree})
        self.assertEqual(json.loads(self.read(".git", "ekit", "results.json"))["tree"], tree)

    def sandbox_files(self):
        for rel in SANDBOX:
            os.makedirs(os.path.join(self.repo, os.path.dirname(rel)), exist_ok=True)
            open(os.path.join(self.repo, rel), "w").close()

    def test_check_exits_0_with_the_sandbox_files_in_the_dir(self):
        self.sandbox_files()
        r = subprocess.run([sys.executable, RUNNER, "--repo", self.repo, "check"], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.split(",")[0]), (0, "fresh PASS: 1 scenarios"))

    def test_the_finish_check_exits_0_with_the_sandbox_files_in_the_dir(self):
        self.sandbox_files()
        r = subprocess.run([sys.executable, "-I", VERIFY, "--repo", self.repo, "finish"], capture_output=True,
                           text=True)
        self.assertEqual((r.returncode, r.stdout.rstrip("\n").endswith(": passed on these files")), (0, True), r.stdout)


if __name__ == "__main__":
    unittest.main()
