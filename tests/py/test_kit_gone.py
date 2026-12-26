"""The helpers of the tests of the process stops (#254). _kit.left_running tells that a process is gone: a killed one
nobody has reaped counts as gone; one that runs, and one that is only paused, do not. _kit.short_waits cuts a wait short
and keeps what was asked for."""
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit


class LeftRunning(unittest.TestCase):
    """On Windows, which has no `ps`, left_running only waits: the tests of real processes assert that there."""

    def start(self, name="pid"):
        """(a process that sleeps a minute, the file with its pid)"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        path = os.path.join(tmp.name, name)
        with open(path, "w") as f:
            f.write(f"{p.pid}\n")
        return p, path

    def test_a_process_that_ended_is_gone(self):
        p, path = self.start()
        p.kill()
        p.wait()
        self.assertEqual(_kit.left_running(path, secs=0), [])

    def test_a_killed_process_nobody_has_reaped_is_gone(self):
        p, path = self.start()
        p.kill()  # never waited for: it ends, and stays a zombie
        self.assertEqual(_kit.left_running(path), [])
        self.assertIsNone(p.returncode)  # nobody has asked for its exit code: its pid is still taken

    def test_a_running_and_a_paused_process_are_named_and_killed(self):
        for pause in (False, True):
            with self.subTest(pause=pause):
                p, path = self.start()
                gone, gone_path = self.start("gone")
                gone.kill()
                gone.wait()
                if _kit.WIN:
                    self.assertEqual(_kit.left_running(gone_path, path, secs=0), [])
                    self.assertIsNone(p.poll())
                    continue
                if pause:
                    os.kill(p.pid, signal.SIGSTOP)
                self.assertEqual(_kit.left_running(gone_path, path, secs=0), ["pid"])
                self.assertEqual(p.wait(timeout=30), -signal.SIGKILL)

    def test_it_goes_on_once_the_process_is_gone(self):
        with mock.patch.object(_kit, "WIN", False), \
                mock.patch.object(_kit, "running", side_effect=[True, True, False]) as asked, \
                mock.patch.object(_kit.os, "kill") as kill:
            self.assertEqual(_kit.left_running(self.start()[1], secs=60), [])
        self.assertEqual((asked.call_count, kill.call_count), (3, 0))

    def test_a_ps_that_does_not_answer_is_an_error_never_gone(self):
        no_answer = subprocess.CompletedProcess(["ps"], 1, "", "ps: unknown option\n")
        with mock.patch.object(_kit.subprocess, "run", return_value=no_answer), \
                self.assertRaisesRegex(OSError, "unknown option"):
            _kit.running(1)

    def test_a_process_that_was_never_started_is_an_error(self):
        with mock.patch.object(_kit, "WIN", False), self.assertRaises(FileNotFoundError):
            _kit.left_running(os.path.join(tempfile.gettempdir(), "ekit-no-such-dir", "pid"))


class OnWindows(unittest.TestCase):
    def test_it_waits_the_whole_time_and_leaves_the_answer_to_the_late_file(self):
        with mock.patch.object(_kit, "WIN", True), mock.patch.object(_kit.time, "sleep") as sleep:
            self.assertEqual(_kit.left_running("never read"), [])
        sleep.assert_called_once_with(5)


class ShortWaits(unittest.TestCase):
    def test_each_wait_is_cut_short_and_what_was_asked_is_kept(self):
        started = mock.Mock()
        real = started.wait
        p = _kit.short_waits(mock.Mock(return_value=started), asked := [])("argv")
        for ask in ({"timeout": 90}, {"timeout": 0.5}, {}):
            p.wait(**ask)
        self.assertEqual(asked, [90, 0.5, float("inf")])
        self.assertEqual(real.call_args_list, [mock.call(timeout=1), mock.call(timeout=0.5), mock.call(timeout=1)])


if __name__ == "__main__":
    unittest.main()
