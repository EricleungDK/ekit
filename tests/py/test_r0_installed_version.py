"""R0's fingerprint starts neither Stryker nor pip to name a version their install says (#390): the line is the one the
program gives, letter for letter, so a pass kept under the one is found under the other. Whatever the install leaves open
is asked as before, and a program that may not be probed is still not probed."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import test_mutmut_version
import test_stryker_version
from scripts.mech_review import r0_runtime
from test_r0_runtime_fingerprint_inputs import _Repo

SHOW = ["python3", "-m", "pip", "show", "mutmut"]
SHOWN = "python3 -m pip show mutmut: Version: 3.8.1"
# a pip that logs each of its starts beside itself, then says what the real one says of the mutmut in this venv
PIP = """import glob, os, sys
with open(__file__ + ".log", "a") as f:
    f.write("x")
site = os.path.dirname(os.path.dirname(__file__))
if sys.argv[1:] == ["show", "mutmut"]:
    for path in glob.glob(os.path.join(site, "mutmut-*.dist-info", "METADATA")):
        with open(path) as f:
            print("".join(f.readlines()[1:]))
"""


class Stryker(_Repo):
    """a Stryker as npm installs it, its `#!/usr/bin/env node` finding a node that logs each start and says 10.0.0"""
    stack = "ts"

    def setUp(self):
        super().setUp()
        tmp = os.path.realpath(self.tmp)
        self.log = os.path.join(tmp, "started")
        self.node = os.path.join(tmp, "node-bin")
        os.mkdir(self.node)
        self.program(os.path.join(self.node, "node"), f'#!/bin/sh\necho "$@" >> {self.log}\necho 10.0.0\n')
        os.environ["PATH"] = os.pathsep.join([self.node, os.environ["PATH"]])
        self.there = self.installed(os.path.join(tmp, "tool"))

    def program(self, path, text):
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def installed(self, top, **kwargs):
        there = test_stryker_version.install(top, **kwargs)
        self.program(os.path.realpath(there), "#!/usr/bin/env node\n")
        return there

    def said(self, prog, *args, roots=()):
        """(the probe's line without the program's path, how often Stryker was started for it)"""
        if os.path.exists(self.log):
            os.remove(self.log)
        line = r0_runtime.probe([prog, *(args or ["--version"])], False, roots)
        self.assertTrue(line.startswith(prog + " "), line)
        if not os.path.exists(self.log):
            return line[len(prog) + 1:], 0
        with open(self.log) as f:
            return line[len(prog) + 1:], len(f.readlines())

    def test_an_install_that_says_the_version_is_not_started(self):
        self.assertEqual(self.said(self.there), ("--version: 10.0.0", 0))

    def test_a_folder_with_a_space_in_its_name(self):
        self.assertEqual(self.said(self.installed(os.path.join(self.tmp, "a tool"))), ("--version: 10.0.0", 0))

    def test_the_fingerprint_is_the_one_of_a_stryker_that_was_started(self):
        head = self.commit({"package.json": '{"devDependencies": {"vitest": "1.0.0"}}'})
        kept = self.fp("r3", head, "--mutants-cmd", self.there)
        with open(self.log) as f:  # the node probe of the same part, and no other start
            self.assertEqual(f.read().split("\n"), ["--version", ""])
        os.remove(os.path.join(os.path.dirname(os.path.realpath(self.there)), "..", "package.json"))
        self.assertEqual(self.fp("r3", head, "--mutants-cmd", self.there), kept)
        with open(self.log) as f:
            self.assertEqual(len(f.readlines()), 3)

    def test_another_version_is_asked(self):
        other = self.installed(os.path.join(self.tmp, "other"), package='{"version": "10.0.1"}')
        self.assertEqual(self.said(other), ("--version: 10.0.0", 1))

    def test_another_question_is_asked(self):
        self.assertEqual(self.said(self.there, "--help"), ("--help: 10.0.0", 1))
        self.assertEqual(self.said(self.there, "--version", "--json"), ("--version --json: 10.0.0", 1))

    def test_with_no_node_to_run_it_the_answer_is_the_failed_start(self):
        empty = os.path.join(self.tmp, "empty")
        os.mkdir(empty)
        with mock.patch.dict(os.environ, {"PATH": empty}):
            line, started = self.said(self.there)
        self.assertTrue(line.endswith("(exit 127)"), line)
        self.assertEqual(started, 0)

    def test_a_node_in_the_reviewed_checkout_alone_is_no_node(self):
        with mock.patch.dict(os.environ, {"PATH": self.node}):
            line, started = self.said(self.there, roots=(self.node,))
        self.assertTrue(line.endswith("(exit 127)"), line)
        self.assertEqual(started, 0)

    def test_an_install_in_the_reviewed_checkout_is_still_not_probed(self):
        line, started = self.said(self.there, roots=(os.path.join(self.tmp, "tool"),))
        self.assertTrue(line.startswith("--version: not probed (in the reviewed checkout: "), line)
        self.assertEqual(started, 0)

    def test_a_stand_in_for_the_tool_answers_for_it(self):
        stub = os.path.join(self.tmp, "stub")
        self.program(stub, "#!/bin/sh\necho the stand-in\n")
        with mock.patch.dict(os.environ, {"MECH_TEST_STUB": stub}):
            self.assertEqual(self.said(self.there), ("--version: the stand-in", 0))


class Pip(test_mutmut_version.Venv):
    """the python3 of a venv that holds mutmut 3.8.1 and a pip that logs its starts"""

    def setUp(self):
        super().setUp()
        self.pip()

    def site(self):
        return os.path.join(self.top, "lib", os.listdir(os.path.join(self.top, "lib"))[0], "site-packages")

    def pip(self):
        test_mutmut_version.write(os.path.join(self.site(), "pip", "__init__.py"), "")
        test_mutmut_version.write(os.path.join(self.site(), "pip", "__main__.py"), PIP)

    def remade(self, **changed):
        shutil.rmtree(self.top)
        test_mutmut_version.venv(self.top, **changed)
        self.pip()

    def said(self, argv=SHOW, roots=()):
        """(the probe's line, how often pip was started for it)"""
        log = os.path.join(self.site(), "pip", "__main__.py.log")
        if os.path.exists(log):
            os.remove(log)
        line = r0_runtime.probe(list(argv), False, roots)
        return line, os.path.getsize(log) if os.path.exists(log) else 0

    def test_a_venv_that_says_the_version_starts_no_pip(self):
        self.assertEqual(self.said(), (SHOWN, 0))

    def test_pip_itself_gives_the_same_line(self):
        self.remade(metadata=test_mutmut_version.METADATA.replace("3.8.1", "3.8.1 "))  # a space pip drops: not read here
        self.assertEqual(self.said(), (SHOWN, 1))

    def test_the_built_ins_probe_is_this_one(self):
        part = r0_runtime.probes(mock.Mock(from_file=False, spec=["name", "from_file"]), "r3", [])
        self.assertEqual(part, [])
        python = mock.Mock(from_file=False)
        python.name = "python"
        self.assertEqual(r0_runtime.probes(python, "r3", ["mutmut"]), [(SHOW, False)])

    def test_another_version_is_asked(self):
        self.remade(metadata=test_mutmut_version.METADATA.replace("3.8.1", "3.8.10"))
        self.assertEqual(self.said(), (SHOWN + "0", 1))

    def test_a_venv_open_to_other_packages_is_asked(self):
        path = os.path.join(self.top, "pyvenv.cfg")
        with open(path) as f:
            text = f.read()
        with open(path, "w") as f:
            f.write(text.replace("= false", "= true"))
        self.assertEqual(self.said(), (SHOWN, 1))

    def test_a_venv_with_two_mutmuts_or_none_is_asked(self):
        found = os.path.join(self.site(), "mutmut-3.8.1.dist-info")
        shutil.copytree(found, os.path.join(self.site(), "mutmut-3.8.0.dist-info"))
        self.assertEqual(self.said(), (SHOWN, 1))
        for name in ("mutmut-3.8.1.dist-info", "mutmut-3.8.0.dist-info"):
            shutil.rmtree(os.path.join(self.site(), name))
        self.assertEqual(self.said(), (SHOWN.rpartition(": Version")[0] + ": no output", 1))

    def test_a_venv_with_no_pip_says_that(self):
        shutil.rmtree(os.path.join(self.site(), "pip"))
        line = r0_runtime.probe(SHOW, False, ())
        self.assertRegex(line, r"^python3 -m pip show mutmut: \S+: No module named pip \(exit 1\)$")

    def test_a_python_of_no_venv_is_asked(self):
        elsewhere = os.path.join(os.path.dirname(self.top), "bin")
        os.mkdir(elsewhere)
        test_mutmut_version.write(os.path.join(elsewhere, "python3"), "#!/bin/sh\necho Version: 1\n")
        os.chmod(os.path.join(elsewhere, "python3"), 0o755)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([elsewhere, os.environ["PATH"]])}):
            self.assertEqual(self.said(), ("python3 -m pip show mutmut: Version: 1", 0))

    def test_another_package_is_asked_about(self):
        self.assertEqual(self.said([*SHOW[:-1], "pytest"])[1], 1)

    def test_a_venv_in_the_reviewed_checkout_is_still_not_probed(self):
        line, started = self.said(roots=(self.top,))
        self.assertTrue(line.startswith("python3 -m pip show mutmut: not probed (in the reviewed checkout: "), line)
        self.assertEqual(started, 0)

    def test_a_stand_in_for_the_tool_answers_for_it(self):
        stub = os.path.join(os.path.dirname(self.top), "stub")
        test_mutmut_version.write(stub, "#!/bin/sh\necho the stand-in\n")
        os.chmod(stub, 0o755)
        with mock.patch.dict(os.environ, {"MECH_TEST_STUB": stub}):
            self.assertEqual(self.said(), ("python3 -m pip show mutmut: the stand-in", 0))


if __name__ == "__main__":
    unittest.main()
