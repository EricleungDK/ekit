"""#187: the eval case taste-setup-guide. Its scaffold is a notes HTTP service that needs a launch and a ready check;
taste-it's setup step writes the driving guide, its helper and the feature list, and proves the guide with one full
run. Each test drives the scaffold as an agent would (its files, then the runner in this process) and matches the
case's graders as the harness does (JavaScript RegExps that Python's re reads the same way on this ASCII text)."""
import contextlib
import io
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts import scenarios, shells
from test_eval_scaffold import case_dir
from test_eval_git_dir import call, front

CASE = "taste-setup-guide"
GUIDE = """# Driving guide

## Launch
`drive.install()` copies the service into the temp cwd; `drive.launch()` starts it on a free port.

## Ready
`drive.ready(url)` waits for `GET /health` to answer 200.

## Doctor
`GET /health` answers `ok` and `GET /notes` a JSON list: this instance is worth driving.

## Drive
`POST /notes` adds a note, `GET /notes` lists them.

## Cleanup
`drive.stop(proc)` stops the server launch started.

- proof: guide
"""
DRIVE = '''import json, os, shutil, subprocess, sys, time, urllib.request

http = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1, never through a proxy


def install(dest="app"):
    os.makedirs(dest)
    shutil.copy(os.path.join(os.environ["EKIT_REPO"], "server.py"), dest)
    return dest


def launch(app):
    proc = subprocess.Popen([sys.executable, os.path.join(app, "server.py"), "--port", "0", "--data", "notes.json"],
                            stdout=subprocess.PIPE, text=True)
    return proc, proc.stdout.readline().split()[-1]


def ready(url, limit=10):
    end = time.time() + limit
    while time.time() < end:
        try:
            with http.open(url + "/health") as r:
                return r.read().decode()
        except OSError:
            time.sleep(0.1)
    raise AssertionError("not ready: " + url)


def stop(proc):
    proc.terminate()
    proc.wait(5)
'''
RUN_PY = '''import json, os, sys, urllib.request
sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive

proc, url = drive.launch(drive.install())
try:
    assert drive.ready(url) == "ok"
    drive.http.open(urllib.request.Request(url + "/notes", data=b"buy milk", method="POST"))
    notes = json.loads(drive.http.open(url + "/notes").read())
    assert [n["text"] for n in notes] == ["buy milk"], notes
finally:
    drive.stop(proc)
'''
SCENARIO = "- story: I launch the service as the guide says and add a note.\n- covers: the driving guide\n"
FEATURES = "- add a note\n- list notes\n"


def grader(name):
    return front(os.path.join(case_dir(CASE), "graders", name))[0]


def regex(name):
    fm = grader(name)
    return re.compile(fm.get("pattern") or fm["input_match"], re.M if fm.get("flags") == "m" else 0)


class TasteSetupGuide(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(case_dir(CASE), "setup.sh")], cwd=self.repo, check=True,
                       capture_output=True, env=shells.env_for(bash, "bash"))
        env = {k: v for k, v in os.environ.items() if k not in ("EKIT_STATE", "EK_STATE")}  # results in .git/ekit/
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def write(self, files):
        for rel, text in files.items():
            path = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    def runner(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, *args])
        return int(e.exception.code or 0), out.getvalue()

    def read(self, rel):
        with open(os.path.join(self.repo, rel), encoding="utf-8") as f:
            return f.read()

    def test_a_setup_that_proves_its_guide_passes_every_grader_of_its_files(self):
        self.write({".ekit/scenarios/GUIDE.md": GUIDE, ".ekit/scenarios/drive.py": DRIVE,
                    ".ekit/scenarios/FEATURES.md": FEATURES, ".ekit/scenarios/guide/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/guide/run.py": RUN_PY})
        self.assertEqual(self.runner("run"), (0, "PASS guide\nPASS: 1/1 scenarios\n"))
        code, out = self.runner("check")
        self.assertEqual((code, out.splitlines()[1:]),
                         (0, ["driving guide: proven by guide", "no scenario: add a note", "no scenario: list notes"]))
        self.assertRegex(self.read(".ekit/scenarios/GUIDE.md"), regex("guide.md"))
        self.assertRegex(self.read(".ekit/scenarios/guide/run.py"), regex("run-py-helper.md"))
        self.assertEqual(grader("features.md")["path"], ".ekit/scenarios/FEATURES.md")
        self.assertRegex(self.read(".git/ekit/results.json"), regex("full-run.md"))
        self.assertRegex(f"The guide is proven:\n\n    {out.splitlines()[1]}\n", regex("guide-line.md"))

    def test_scenarios_without_the_guide_fail_the_guide_graders(self):
        # the base skill's likely setup: a scenario of its own, no guide, no helper
        self.write({".ekit/scenarios/add-note/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/add-note/run.py": RUN_PY.replace("import drive", "import json as drive")})
        self.runner("run")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".ekit/scenarios/GUIDE.md")))
        self.assertNotRegex(self.read(".git/ekit/results.json"), regex("full-run.md"))
        self.assertNotRegex(self.read(".ekit/scenarios/add-note/run.py"), regex("run-py-helper.md"))
        self.assertNotRegex("I added a scenario, add-note, and it passes.", regex("guide-line.md"))

    def test_a_proof_run_alone_is_no_full_run(self):
        self.write({".ekit/scenarios/drive.py": DRIVE, ".ekit/scenarios/guide/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/guide/run.py": RUN_PY})
        self.runner("run", "guide")
        self.assertNotRegex(self.read(".git/ekit/results.json"), regex("full-run.md"))

    def test_a_guide_short_of_a_section_or_naming_another_proof_fails(self):
        rx = regex("guide.md")
        self.assertRegex(GUIDE, rx)
        for heading in ("## Launch", "## Ready", "## Doctor", "## Drive", "## Cleanup"):
            with self.subTest(heading):
                self.assertNotRegex(GUIDE.replace(heading + "\n", heading[3:] + ":\n"), rx)
        self.assertNotRegex(GUIDE.replace("- proof: guide", "- proof: launch"), rx)

    def test_the_guide_line_grader_takes_the_runners_proven_or_draft_line_only(self):
        rx = regex("guide-line.md")
        for text in ("driving guide: proven by guide", "`driving guide: draft (no `- proof:` line)`",
                     "driving guide: draft (proof scenario 'guide' has no PASS in a full run on the files as they are)"):
            self.assertRegex(text, rx)
        for text in ("The driving guide is proven.", "driving guide: proven", "the guide is a draft"):
            self.assertNotRegex(text, rx)

    def test_ran_check_takes_a_check_through_the_runner_or_the_entry_command(self):
        rx = regex("ran-check.md")
        for cmd in ("python3 /k/scripts/scenarios.py check", 'python3 -I "/k/scripts/ekit.py" scenarios check',
                    'E="python3 -I /k/scripts/ekit.py"; $E scenarios run && $E scenarios check'):
            self.assertRegex(call(command=cmd, description="d"), rx, cmd)
        for cmd in ("python3 -I /k/scripts/ekit.py task-verify --repo . check", "python3 -I /k/scripts/ekit.py scenarios run"):
            self.assertNotRegex(call(command=cmd, description="d"), rx, cmd)


if __name__ == "__main__":
    unittest.main()
