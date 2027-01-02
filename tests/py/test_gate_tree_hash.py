"""The stop gate takes the hash of the files in its own process (#399): it started a second Python for
`scenarios.py tree-hash` at each session start and each stop, and waited longer for that Python than for the hash.
The hash is the command's own. When it cannot be taken here, the command is asked, so an error reads as it did."""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

fg = _kit.load("finish-gate")  # puts scripts/ on sys.path, as the hook does
import scenarios  # noqa: E402 - the module the gate imports


def asked(repo, cmd="tree-hash"):
    """what `scenarios.py --repo <repo> <cmd>` says in a process of its own: (exit code, stdout, else stderr)"""
    r = subprocess.run([sys.executable, "-I", os.path.join(_kit.SCRIPTS, "scenarios.py"), "--repo", repo, cmd],
                       capture_output=True, text=True)
    return r.returncode, r.stdout.strip() or r.stderr.strip()


class TreeHash(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.write("a.txt", "a\n")

    def write(self, name, text):
        with open(os.path.join(self.repo, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def gate(self, repo=None, cmd="tree-hash", of=fg):
        """(the gate's answer, the scripts it started a Python for); the gate itself prints nothing"""
        real, pythons, said = subprocess.run, [], io.StringIO()

        def run(args, **kw):
            if args[0] == sys.executable:
                pythons.append(os.path.basename(args[2]))
            return real(args, **kw)

        with mock.patch.object(subprocess, "run", run), contextlib.redirect_stderr(said), \
                contextlib.redirect_stdout(said):
            got = of.runner(repo or self.repo, cmd)
        self.assertEqual(said.getvalue(), "")
        return got, pythons

    def test_no_python_is_started_and_the_hash_is_the_commands(self):
        seen = []
        for change in (lambda: None, lambda: self.write("a.txt", "b\n"), lambda: self.write("new.txt", "n\n"),
                       lambda: os.remove(os.path.join(self.repo, "a.txt"))):
            change()
            got, pythons = self.gate()
            self.assertEqual(pythons, [])
            self.assertEqual(got, asked(self.repo))
            self.assertRegex(got[1], r"\A[0-9a-f]{40}\Z")
            seen.append(got[1])
        self.assertEqual(len(set(seen)), 4)  # each change another hash

    def test_files_that_cannot_be_hashed_give_the_commands_exit_code_and_words(self):
        with open(os.path.join(self.repo, ".git", "index"), "wb") as f:
            f.write(b"no index")
        (code, text), pythons = self.gate()
        want = asked(self.repo)
        copy = re.compile(r"fatal: .*: index")  # git names the throwaway copy of the index, another one each time
        self.assertEqual((code, copy.sub("", text)), (want[0], copy.sub("", want[1])))
        self.assertEqual(code, 3)
        self.assertTrue(text.startswith("cannot hash the working tree: "), text)
        self.assertEqual(pythons, ["scenarios.py"])

    def test_any_other_error_here_leaves_the_answer_to_the_command(self):
        want = asked(self.repo)
        for error in (OSError("no room left"), ValueError("odd")):
            with self.subTest(error), mock.patch.object(scenarios, "tree_hash", side_effect=error):
                self.assertEqual(self.gate(), (want, ["scenarios.py"]))
        with mock.patch.dict(sys.modules, {"scenarios": None}):  # a runner that does not import
            self.assertEqual(self.gate(), (want, ["scenarios.py"]))

    def test_a_folder_outside_git_has_no_hash_as_the_command_says(self):
        plain = os.path.join(self.tmp, "plain")
        os.mkdir(plain)
        self.assertEqual(self.gate(plain)[0], (0, ""))
        self.assertEqual(asked(plain), (0, ""))

    def test_a_runner_named_by_the_environment_is_always_the_one_asked(self):
        other = os.path.join(self.tmp, "other.py")
        with open(other, "w", encoding="utf-8") as f:
            f.write("import sys\nprint(*sys.argv[1:])\n")
        with mock.patch.dict(os.environ, {"EKIT_SCENARIOS_PY": other}):
            got = self.gate(of=_kit.load("finish-gate"))
        self.assertEqual(got, ((0, f"--repo {self.repo} tree-hash"), ["other.py"]))

    def test_every_other_command_is_a_process_as_before(self):
        self.assertEqual(self.gate(cmd="check"), (asked(self.repo, "check"), ["scenarios.py"]))

    def test_a_prompt_that_arms_loads_no_runner(self):
        """the arm hook runs at each prompt and takes no hash: it does not wait for the runner's import"""
        with mock.patch.dict(sys.modules), mock.patch.object(fg, "STATE", os.path.join(self.tmp, "state")), \
                mock.patch.object(sys, "argv", ["finish-gate.py", "--arm"]), \
                mock.patch.object(sys, "stdin", io.StringIO('{"session_id": "s", "prompt": "/ekit:orchestrate-agent"}')):
            del sys.modules["scenarios"]
            _kit.load("finish-gate")
            fg.main()
            self.assertEqual(os.listdir(fg.STATE), ["s.armed"])
            self.assertNotIn("scenarios", sys.modules)


if __name__ == "__main__":
    unittest.main()
