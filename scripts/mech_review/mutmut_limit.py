"""A mutant that loops for good ends after one test's time, not after all its tests' (#307). mutmut 3.8.1 gives a mutant 15
times the seconds of every test that reaches its function, summed: a function that 70 seconds of tests reach holds a
shard for 18 minutes when its first test never returns. Here no single test of a mutant gets more than mutmut would give
a mutant with its slowest test alone. mutmut's limit on them all stays, and the end is mutmut's own: the same signal, so
the same status, neither caught nor missed.

mutmut's python runs this file in place of mutmut's program: it wraps two of mutmut's methods, then runs the program. A
mutant's process counts the starts and ends of its tests in memory it shares with mutmut, and mutmut looks once a second.
Nothing a test could see is added to its process: no thread, no signal handler, no variable. Nor is a clock read there: a
test may have replaced it, or set it to another day."""
import functools
import mmap
import os
import runpy
import signal
import sys
# by name: a test or a conftest may replace what `time` and `threading` hold (gevent makes a thread no thread)
from _thread import start_new_thread
from os import getpid
from time import monotonic, sleep

FLOOR = 60  # seconds: no test is stopped sooner, however short its mutant's tests are without a mutant


def look(running, watched, now):
    """ends each mutant that is in one test for too long. running: the processes mutmut waits for; watched: process ->
    (the count of its tests' starts and ends: odd in a test; its limit; the count at the last look that found another
    one, and when that was), without the ones that are over"""
    for pid, (count, limit, seen, since) in list(watched.items()):
        if pid not in running:
            del watched[pid]
        elif count[0] != seen:
            watched[pid] = count, limit, count[0], now
        elif seen % 2 and now - since > limit:
            del watched[pid]
            try:
                os.kill(pid, signal.SIGXCPU)  # as mutmut ends one
            except ProcessLookupError:  # it ended just now
                pass


def keep_looking(running, watched):
    while True:
        sleep(1)
        look(running, watched, monotonic())


def watching(submit, durations, config):
    """mutmut's submit (it starts one mutant's process) that has the process watched. durations(): each test's seconds
    without a mutant"""
    watched, threads = {}, []

    def watched_submit(runner, mutant_name, tests, *args):
        # only the call of a test is timed, as in mutmut's durations: a fixture has mutmut's limit alone
        count = runner.test_runner.count = memoryview(mmap.mmap(-1, 8)).cast("d")
        before = set(runner._running)
        submit(runner, mutant_name, tests, *args)
        alone = [(durations()[test] + config().timeout_constant) * config().timeout_multiplier for test in tests]
        limit = max([FLOOR, *alone])  # mutmut's, for a mutant with the slowest test alone
        if not threads:  # not sooner: mutmut too starts its thread after its first fork
            threads.append(start_new_thread(keep_looking, (runner._running, watched)))
        watched.update((pid, (count, limit, 0, None)) for pid in set(runner._running) - before)
    return watched_submit


def timing(run_tests):
    """mutmut's run_tests that counts when a test of a mutant starts and when it ends"""
    def timed_run_tests(runner, *, mutant_name, tests):
        if mutant_name is not None:  # its own process: what is set here goes with it
            import pytest
            own = getpid()  # a child that a test forks may end the test too, and go on to the next: it does not count

            class Count:
                @pytest.hookimpl(hookwrapper=True, tryfirst=True)
                def pytest_runtest_call(self):
                    runner.count[0] += getpid() == own
                    yield
                    runner.count[0] += getpid() == own
            runner.execute_pytest = functools.partial(runner.execute_pytest, plugins=[Count()])
        return run_tests(runner, mutant_name=mutant_name, tests=tests)
    return timed_run_tests


def wrap():
    from mutmut.configuration import config
    from mutmut.runners.harness import PytestRunner
    from mutmut.state import state
    from mutmut.workers.isolation import ForkRunner
    ForkRunner.submit = watching(ForkRunner.submit, lambda: state().duration_by_test, config)
    PytestRunner.run_tests = timing(PytestRunner.run_tests)


def main():
    """argv: mutmut's program and its arguments. The program finds what it finds when it is started itself"""
    del sys.argv[0]
    if sys.path and os.path.realpath(sys.path[0]) == os.path.dirname(os.path.realpath(__file__)):
        sys.path[0] = os.path.dirname(os.path.realpath(sys.argv[0]))
    try:
        wrap()
    except ImportError:  # not mutmut's own files: the program says what is wrong, or runs with its own limit
        pass
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
