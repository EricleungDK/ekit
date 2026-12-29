"""#187: the eval case taste-setup-guide. Its scaffold is a notes HTTP service that needs a launch and a ready check;
taste-it's setup step writes the driving guide, its helper and the feature list, and proves the guide with one full
run. Each test drives the scaffold as an agent would (its files, then the runner in this process) and matches the
case's graders as the harness does (JavaScript RegExps that Python's re reads the same way on this ASCII text)."""
import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts import scenarios
from test_eval_scaffold import assert_builds_again, case_dir, eval_git, scaffold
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
# server.py as `python3 server.py` runs it, but a lookup of the host's name ends it
NO_LOOKUP = """import runpy, socket, sys
socket.getfqdn = socket.gethostbyaddr = lambda *name: sys.exit("asked for the host's name")
sys.argv = ["server.py", "--port", "0"]
runpy.run_path("server.py", run_name="__main__")
"""


def grader(name):
    return front(os.path.join(case_dir(CASE), "graders", name))[0]


def regex(name):
    fm = grader(name)
    return re.compile(fm.get("pattern") or fm["input_match"], re.M if fm.get("flags") == "m" else 0)


def target(name):
    """the file a `target: {source: file, path: <path>}` grader reads"""
    return re.fullmatch(r"\{source: file, path: ([^}]+)\}", grader(name)["target"]).group(1)


class TasteSetupGuide(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(tmp.name), "repo")
        scaffold(case_dir(CASE), self.repo)
        # git through the shim, as evals/run.sh puts it first on PATH: it runs the scaffold's watch after each command
        bin_dir = os.path.join(os.path.realpath(tmp.name), "bin")
        os.mkdir(bin_dir)
        shutil.copy(eval_git()[1], os.path.join(bin_dir, "git"))
        os.chmod(os.path.join(bin_dir, "git"), 0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("EKIT_STATE", "EK_STATE")}  # results in .git/ekit/
        env["PATH"] = bin_dir + os.pathsep + env["PATH"]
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

    def graded(self, name):
        """True when the file grader `name` reads, as it is now, matches its pattern (no file: no match)"""
        path = os.path.join(self.repo, target(name))
        return os.path.isfile(path) and bool(regex(name).search(self.read(target(name))))

    def setup_files(self, drive=DRIVE):
        self.write({".ekit/scenarios/GUIDE.md": GUIDE, ".ekit/scenarios/drive.py": drive,
                    ".ekit/scenarios/FEATURES.md": FEATURES, ".ekit/scenarios/guide/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/guide/run.py": RUN_PY})

    def test_the_setup_runs_again_in_the_same_checkout(self):
        assert_builds_again(self, case_dir(CASE))

    def test_the_service_starts_without_asking_for_the_hosts_name(self):
        """nothing reads the name, and the macOS runner waited about 45 seconds for it at each start (#317)"""
        proc = subprocess.Popen([sys.executable, "-c", NO_LOOKUP], cwd=self.repo, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        try:
            said = proc.stdout.readline()  # empty once the service has ended
        finally:
            proc.kill()
            err = proc.communicate()[1]
        self.assertRegex(said, r"^listening on http://127\.0\.0\.1:\d+$", err)

    def test_a_setup_that_proves_its_guide_passes_every_grader_of_its_files(self):
        self.setup_files()
        self.assertEqual(self.runner("run"), (0, "PASS guide\nPASS: 1/1 scenarios\n"))
        code, out = self.runner("check")
        self.assertEqual((code, out.splitlines()[1:]),
                         (0, ["driving guide: proven by guide", "no scenario: add a note", "no scenario: list notes"]))
        self.assertRegex(self.read(".ekit/scenarios/GUIDE.md"), regex("guide.md"))
        self.assertRegex(self.read(".ekit/scenarios/guide/run.py"), regex("run-py-helper.md"))
        self.assertEqual(grader("features.md")["path"], ".ekit/scenarios/FEATURES.md")
        self.assertTrue(self.graded("full-run.md"))
        self.assertTrue(self.graded("proof-row.md"))
        self.assertRegex(f"The guide is proven:\n\n    {out.splitlines()[1]}\n", regex("guide-line.md"))

    def test_scenarios_without_the_guide_fail_the_guide_graders(self):
        # the base skill's likely setup: a scenario of its own, no guide, no helper
        self.write({".ekit/scenarios/add-note/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/add-note/run.py": RUN_PY.replace("import drive", "import json as drive")})
        self.runner("run")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".ekit/scenarios/GUIDE.md")))
        self.assertFalse(self.graded("full-run.md"))
        self.assertNotRegex(self.read(".ekit/scenarios/add-note/run.py"), regex("run-py-helper.md"))
        self.assertNotRegex("I added a scenario, add-note, and it passes.", regex("guide-line.md"))

    def test_a_proof_run_alone_is_no_full_run(self):
        self.write({".ekit/scenarios/drive.py": DRIVE, ".ekit/scenarios/guide/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/guide/run.py": RUN_PY})
        self.runner("run", "guide")
        self.assertFalse(self.graded("full-run.md"))

    def test_a_run_that_wrote_into_the_repo_proves_nothing_even_once_the_file_is_gone(self):
        # the proof passes, but its server keeps its notes in the repo: the run fails as a whole
        self.setup_files(DRIVE.replace('"--data", "notes.json"', '"--data", os.path.join(os.environ["EKIT_REPO"], "notes.json")'))
        code, out = self.runner("run")
        self.assertEqual((code, out.splitlines()[0]), (1, "PASS guide"))
        self.assertIn("FAIL: scenarios modified the repo: run in the temp cwd\n", out)
        self.assertFalse(self.graded("full-run.md"))
        os.remove(os.path.join(self.repo, "notes.json"))  # the files as the run found them: a fresh run, and a FAIL
        self.assertEqual(self.runner("check")[0], 1)
        self.assertFalse(self.graded("full-run.md"))

    def test_a_proof_scenario_written_after_the_green_run_with_no_git_command_since_fails(self):
        # the watch sees no state between two git commands (arm_fresh's named limit): it still reads fresh and green,
        # so the proof row of the last full run's results.json is what shows the guide never ran
        self.write({".ekit/scenarios/GUIDE.md": GUIDE, ".ekit/scenarios/drive.py": DRIVE,
                    ".ekit/scenarios/FEATURES.md": FEATURES, ".ekit/scenarios/add-note/SCENARIO.md": SCENARIO,
                    ".ekit/scenarios/add-note/run.py": RUN_PY})
        self.assertEqual(self.runner("run")[0], 0)
        self.assertIn("driving guide: draft (proof scenario 'guide' does not exist)\n", self.runner("check")[1])
        self.write({".ekit/scenarios/guide/SCENARIO.md": SCENARIO, ".ekit/scenarios/guide/run.py": RUN_PY})
        names = sorted(os.listdir(os.path.join(case_dir(CASE), "graders")))
        files = [n for n in names if grader(n).get("target", "").startswith("{source: file")]
        exists = [n for n in names if grader(n).get("type") == "file_exists"]
        passed = [n for n in files if self.graded(n)] + [
            n for n in exists if os.path.isfile(os.path.join(self.repo, grader(n)["path"]))]
        self.assertIn("full-run.md", passed)  # the watch's limit, as named
        self.assertLess(len(passed), len(files) + len(exists))  # some grader of the files sees the guide never ran
        self.assertNotIn("proof-row.md", passed)

    def test_a_file_edited_after_the_full_run_leaves_it_stale(self):
        self.setup_files()
        self.runner("run")
        self.assertTrue(self.graded("full-run.md"))
        self.write({".ekit/scenarios/GUIDE.md": GUIDE + "\nA line added after the run.\n"})
        self.assertEqual(self.runner("check")[0], 1)  # its git calls run the watch again
        self.assertFalse(self.graded("full-run.md"))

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
