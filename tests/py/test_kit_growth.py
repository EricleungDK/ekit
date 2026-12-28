"""The two helpers of tests/py/_kit.py that time code on a machine which does other work too (#267): growth and within."""
import itertools
import threading
import time
import unittest
from unittest import mock

import _kit


class Machine:
    """A clock that only the calls timed on it move: the runs of a call take its times in turn, the last one again and
    again."""

    def __init__(self):
        self.now, self.runs = 0.0, []

    def clock(self):
        return self.now

    def call(self, name, *times):
        left = list(times)

        def run():
            self.runs.append(name)
            self.now += left.pop(0) if len(left) > 1 else left[0]
        return run


class Growth(unittest.TestCase):
    def growth(self, small, large, limit=8.0, **kw):
        machine = Machine()
        got = _kit.growth(machine.call("small", *small), machine.call("large", *large), limit, clock=machine.clock, **kw)
        return round(got, 6), machine.runs

    def test_a_quiet_machine_runs_each_three_times_in_turn(self):
        self.assertEqual(self.growth([1], [4]), (4, ["small", "large"] * 3))

    def test_it_is_the_fastest_run_of_each(self):
        self.assertEqual(self.growth([2, 1, 3], [9, 6, 4])[0], 4)

    def test_a_busy_machine_gets_more_tries(self):  # the three reads the test had: 12, as on hooks-macos
        got, runs = self.growth([1], [12, 13, 12, 12, 4])
        self.assertEqual((got, len(runs)), (4, 10))

    def test_code_that_is_too_slow_stays_so_through_all_the_tries(self):
        got, runs = self.growth([1], [16, 30, 16])
        self.assertEqual((got, len(runs)), (16, 40))

    def test_at_the_limit_is_too_slow(self):
        self.assertEqual(self.growth([1], [8], tries=5), (8, ["small", "large"] * 5))

    @unittest.skipIf(_kit.WIN, "the wall clock there: Windows' CPU time has steps of 16 ms")
    def test_the_time_this_thread_sleeps_is_not_its_own(self):
        def work():
            sum(range(200000))
        self.assertLess(_kit.growth(work, lambda: (work(), time.sleep(0.2)), 8.0), 8.0)


class Within(unittest.TestCase):
    def test_a_call_that_is_done_gives_its_result(self):
        self.assertEqual(_kit.within(lambda: None, 5), [None])

    def test_a_call_that_raises_gives_no_result(self):
        hook, threading.excepthook = threading.excepthook, lambda args: None
        self.addCleanup(setattr, threading, "excepthook", hook)
        self.assertEqual(_kit.within(lambda: 1 / 0, 5), [])

    def looks(self, call, secs, cpu):
        """within's answer, and how often it looked, when this process uses cpu seconds between two looks"""
        with mock.patch.object(_kit.time, "process_time", side_effect=itertools.count(0, cpu)) as clock:
            return _kit.within(call, secs), clock.call_count - 1

    def for_ever(self):
        free = threading.Event()
        self.addCleanup(free.set)
        return free.wait

    def test_a_call_that_works_has_its_cpu_time(self):
        self.assertEqual(self.looks(self.for_ever(), 1, 0.25), (None, 4))

    def test_a_call_that_waits_has_the_time_on_the_clock(self):
        self.assertEqual(self.looks(self.for_ever(), 0.2, 0), (None, 4))

    def test_time_the_machine_gave_to_others_does_not_count(self):  # 0.4 seconds, 0.04 of them this process's
        self.assertEqual(self.looks(lambda: time.sleep(0.4), 0.2, 0.005)[0], [None])

    def test_a_real_call_that_works_for_ever_is_not_done(self):
        free = threading.Event()
        self.addCleanup(free.set)

        def work():
            while not free.is_set():
                pass
        self.assertIsNone(_kit.within(work, 0.3))


if __name__ == "__main__":
    unittest.main()
