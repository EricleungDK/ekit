"""The engine's wait for a program it started ends when the program does (#379): with a limit, Python's own
`Popen.wait` sleeps between two looks at it. Linux tells at once (os.pidfd_open); elsewhere Python's own wait stays."""
import os
import select
import signal
import subprocess
import sys
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants, parser_cmd

SHORT = "import time; time.sleep(0.2); print('out')"  # long enough for Python's own wait to sleep


def os_tells():
    """this OS says when a process ends (a sandbox may refuse the call)"""
    try:
        os.close(os.pidfd_open(os.getpid()))
    except (AttributeError, OSError):
        return False
    return True


class NoSleep(unittest.TestCase):
    """each of the engine's two waits with a limit, on a real program"""

    def sleeps(self, call):
        """(what call returns, whether Python's wait slept in it)"""
        with mock.patch.object(subprocess.time, "sleep", wraps=subprocess.time.sleep) as slept:
            return call(), slept.called

    def test_r3s_runner(self):
        got, slept = self.sleeps(lambda: mutants.default_runner()([sys.executable, "-I", "-c", SHORT], "/", 60))
        self.assertEqual((got[0], got[1].strip()), (0, "out"))
        self.assertEqual(slept, not os_tells())

    def test_a_repos_own_parser(self):
        got, slept = self.sleeps(lambda: parser_cmd._printed([sys.executable, "-I", "-c", SHORT], "a.x", "", 60, None))
        self.assertEqual(got.strip(), b"out")
        self.assertEqual(slept, not os_tells())


class Wait(unittest.TestCase):
    """ended.wait on real processes, with the call and without it"""

    def start(self, code):
        p = subprocess.Popen([sys.executable, "-I", "-c", code])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)  # first
        return p

    def each_os(self):
        yield "as it is", mock.patch.dict(os.environ)
        yield "the call is refused", mock.patch.object(os, "pidfd_open", mock.Mock(side_effect=PermissionError), create=True)
        yield "an OS without the call", mock.patch.object(mutants.ended, "os", mock.Mock(spec=["close"]))

    def test_the_exit_code_within_the_limit(self):
        for limit in (60, None, float("inf"), 1e12):
            for name, patched in self.each_os():
                with self.subTest(limit=limit, os=name), patched:
                    self.assertEqual(mutants.ended.wait(self.start("raise SystemExit(3)"), limit), 3)

    def test_a_limit_that_runs_out_leaves_the_process_running(self):
        for limit in (0.05, 0, -1):
            for name, patched in self.each_os():
                with self.subTest(limit=limit, os=name), patched:
                    p = self.start("import time; time.sleep(60)")
                    with self.assertRaises(subprocess.TimeoutExpired):
                        mutants.ended.wait(p, limit)
                    self.assertIsNone(p.poll())

    def test_a_process_that_has_ended_or_was_asked_before(self):
        for name, patched in self.each_os():
            with self.subTest(os=name), patched:
                p = self.start("pass")
                p.send_signal(signal.SIGKILL)
                self.assertEqual([mutants.ended.wait(p, 60) in (0, -signal.SIGKILL) for _ in range(2)], [True, True])


class Asks(unittest.TestCase):
    """what ended.wait asks the OS and the process"""

    def ask(self, limit, clock=(100.0, 100.5), code=None, **poll):
        """(the result, the mocks) of a wait in which the OS has the call"""
        m = mock.Mock()
        m.pidfd_open.return_value = 77
        m.poll.return_value.poll.configure_mock(**poll)
        proc = mock.Mock(pid=5, returncode=code)
        proc.wait.return_value = 9
        ended = mutants.ended
        with mock.patch.object(ended.os, "pidfd_open", m.pidfd_open, create=True), \
                mock.patch.object(ended.os, "close", m.close), mock.patch.object(ended.select, "poll", m.poll), \
                mock.patch.object(ended.time, "monotonic", side_effect=clock):
            try:
                got = ended.wait(proc, limit)
            except KeyboardInterrupt:
                got = "stopped"
        return got, m, proc

    def test_it_polls_the_process_for_the_limit_then_asks_for_its_code(self):
        got, m, proc = self.ask(1.5)
        self.assertEqual(got, 9)
        m.pidfd_open.assert_called_once_with(5)
        m.poll.return_value.register.assert_called_once_with(77, select.POLLIN)
        m.poll.return_value.poll.assert_called_once_with(1500)  # milliseconds
        proc.wait.assert_called_once_with(timeout=1.0)  # what is left of it
        m.close.assert_called_once_with(77)

    def test_a_limit_over_what_one_poll_takes_goes_on_with_pythons_wait(self):
        _, m, proc = self.ask(200000, clock=(0, 86400))
        m.poll.return_value.poll.assert_called_once_with(86400 * 1000)
        proc.wait.assert_called_once_with(timeout=113600)

    def test_a_limit_below_zero_never_polls_for_good(self):
        m = self.ask(-1)[1]
        m.poll.return_value.poll.assert_called_once_with(0)

    def test_a_wait_that_is_stopped_closes_what_it_opened(self):
        got, m, proc = self.ask(1, side_effect=KeyboardInterrupt)
        self.assertEqual(got, "stopped")
        m.close.assert_called_once_with(77)
        proc.wait.assert_not_called()

    def test_with_no_limit_python_waits_without_a_look(self):
        got, m, proc = self.ask(None)
        self.assertEqual(got, 9)
        proc.wait.assert_called_once_with()
        m.pidfd_open.assert_not_called()

    def test_a_process_whose_code_is_known_is_not_looked_up_by_its_number(self):  # another may have it by now
        for code in (0, 3):
            with self.subTest(code=code):
                got, m, proc = self.ask(60, code=code)
                self.assertEqual(got, 9)
                m.pidfd_open.assert_not_called()


if __name__ == "__main__":
    unittest.main()
