"""#368: R0's R3 control runs rust's weak and strong fixture at once when cargo says each builds in a folder of its own,
and one after the other in every other case: both build a crate of one name, so in one folder each could test the
other's build. cargo's answer is a stand-in here (`cargo metadata`, through mutants.default_runner), and R3 is a fake;
Real asks the cargo of this machine, where there is one."""
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, r0_runtime, red
from scripts.mech_review.stack import ADAPTERS

WAIT = 10  # seconds a run waits for the other before the test fails: a limit, not a measurement
PROJECT = {"Cargo.toml": b'[package]\nname = "twice"\nversion = "0.1.0"\nedition = "2021"\n', "src/lib.rs": b""}
FIXTURES = os.path.join(os.path.dirname(r0_runtime.__file__), "r0_fixtures", "rust")
TOGETHER, IN_TURN = "together", "in turn"
MISSED = {"check": "R3", "forbidden": "MISSED mutant `+ -> -` in `src/lib.rs`", "file": "src/lib.rs", "line": 1,
          "problem": "MISSED mutant src/lib.rs:1: + -> -"}


def answer(**folders):
    """cargo metadata's line for a build in folders ({key: path below the folder it is asked in, or an absolute one})"""
    return lambda cwd: (0, json.dumps({k: v and os.path.join(cwd, v) for k, v in folders.items()}))


OWN = answer(target_directory="target", build_directory="target")


class Control(unittest.TestCase):
    def order(self, says, command=None):
        """TOGETHER or IN_TURN: how r3_control ran the two fixtures, where `cargo metadata` says what says(folder) gives.
        self.asked: the commands cargo got, each with its time limit and the files of the folder it ran in"""
        self.asked, ran = [], []
        caller, both = threading.current_thread(), threading.Barrier(2, timeout=WAIT)

        def runner(argv, cwd, budget):
            files = sorted(os.path.relpath(os.path.join(d, f), cwd) for d, _, names in os.walk(cwd) for f in names)
            self.asked.append((argv, budget, files))
            return says(cwd)

        def r3(rv, cmd, budget):
            if threading.current_thread() is caller:  # which runs one after the other, never two at once
                ran.append(IN_TURN)
            else:
                both.wait()  # passes only when the other run is waiting here too
                ran.append(TOGETHER)
            with open(os.path.join(rv.repo, "src", "lib.rs")) as f:
                weak = "weak" in f.read()
            return ({"status": "fail", "note": ""}, [MISSED]) if weak else ({"status": "pass", "note": ""}, [])

        rt = r0_runtime.Runtime({}, {}, {}, PROJECT, {"src/lib.rs": b"// weak\n"}, {"src/lib.rs": b"// strong\n"}, "")
        results = []
        with mock.patch.object(mutants, "default_runner", lambda: runner), mock.patch.object(mutants, "run", r3), \
                contextlib.redirect_stderr(io.StringIO()):
            r0_runtime.r3_control(ADAPTERS["rust"](), rt, "/checkout", command, 7, results)
        self.assertEqual([(r["case"], r["status"]) for r in results], [("r3-weak", "pass"), ("r3-strong", "pass")])
        self.assertEqual(ran, ran[:1] * 2)
        return ran[0]

    def test_a_target_and_a_build_folder_of_its_own_each_lets_the_two_runs_go_together(self):
        self.assertEqual(self.order(OWN), TOGETHER)
        self.assertEqual(self.asked, [(["cargo", "metadata", "--no-deps", "--format-version", "1"],
                                       mutants.PROBE_TIMEOUT, sorted(PROJECT))])  # once, on the control's own project

    def test_what_cargo_prints_before_its_answer_is_passed_over(self):
        def warned(cwd):
            return 0, "warning: `~/.cargo/config` is deprecated\n" + OWN(cwd)[1] + "\n"
        self.assertEqual(self.order(warned), TOGETHER)

    def test_a_folder_the_two_runs_would_share_keeps_them_in_turn(self):
        shared = os.path.join(tempfile.gettempdir(), "shared")
        for name, says in (("target", answer(target_directory=shared, build_directory="target")),
                           ("build", answer(target_directory="target", build_directory=shared))):
            with self.subTest(name):
                self.assertEqual(self.order(says), IN_TURN)

    def test_no_plain_answer_keeps_them_in_turn(self):
        def refused(cwd):
            raise red.CannotStart("`cargo` could not start")
        for name, says in (("no cargo", lambda cwd: (None, "cargo: not found")),
                           ("an error", lambda cwd: (101, OWN(cwd)[1])),
                           ("a hang", lambda cwd: ("timeout", OWN(cwd)[1])),
                           ("a run that cannot start", refused),
                           ("nothing", lambda cwd: (0, "")),
                           ("half an answer", lambda cwd: (0, OWN(cwd)[1][:-1])),
                           ("a cargo that knows no build folder", answer(target_directory="target")),
                           ("a build folder with no name", answer(target_directory="target", build_directory=None))):
            with self.subTest(name):
                self.assertEqual(self.order(says), IN_TURN)

    def test_a_command_of_the_callers_keeps_them_in_turn_and_cargo_is_not_asked(self):
        self.assertEqual(self.order(OWN, command="env CARGO_TARGET_DIR=/shared cargo mutants"), IN_TURN)
        self.assertEqual(self.asked, [])


class Real(unittest.TestCase):
    """this machine's cargo, on the control's own project. Without one the two runs go in turn, whatever is set"""

    def own(self, config="", **env):
        """whether each run has folders of its own, with config in a CARGO_HOME and env set"""
        with tempfile.TemporaryDirectory() as home:
            with open(os.path.join(home, "config.toml"), "w") as f:
                f.write(config)
            with open(os.path.join(home, "more.toml"), "w") as f:
                f.write('[build]\ntarget-dir = "/tmp/ekit-shared"\n')
            keep = {k: v for k, v in os.environ.items() if not k.startswith(("CARGO_TARGET", "CARGO_BUILD"))}
            with mock.patch.dict(os.environ, {**keep, "CARGO_HOME": home, **env}, clear=True):
                return r0_runtime.own_build(r0_runtime.load_runtime(FIXTURES).r3_base)

    def test_cargo_names_the_folder_its_settings_share(self):
        with tempfile.TemporaryDirectory() as tmp:
            r0_runtime._write_tree(tmp, r0_runtime.load_runtime(FIXTURES).r3_base)
            said = red.default_runner()(["cargo", "metadata", "--no-deps", "--format-version", "1"], tmp)[1]
        names_both = '"build_directory":' in said  # not without cargo, nor with an older one
        self.assertEqual(self.own(), names_both, said)
        self.assertEqual(self.own(CARGO_TARGET_DIR="out"), names_both)  # below the project: one in each copy
        shared = {"env": dict(CARGO_TARGET_DIR="/tmp/ekit-shared"), "config": dict(
            config='[build]\ntarget-dir = "/tmp/ekit-shared"\n')}
        if names_both:
            shared.update({"build env": dict(CARGO_BUILD_BUILD_DIR="/tmp/ekit-shared"), "build config": dict(
                config='[build]\nbuild-dir = "/tmp/ekit-shared"\n')})
        for name, how in shared.items():
            with self.subTest(name):
                self.assertFalse(self.own(**how))


if __name__ == "__main__":
    unittest.main()
