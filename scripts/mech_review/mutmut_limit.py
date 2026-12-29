"""A mutant that loops for good ends after one test's time, not after all its tests' (#307). mutmut 3.8.1 gives a mutant 15
times the seconds of every test that reaches its function, summed: a function that 70 seconds of tests reach holds a
shard for 18 minutes when its first test never returns. Here no single test of a mutant gets more than mutmut would give
a mutant with its slowest test alone. mutmut's limit on them all stays, and the end is mutmut's own: the same signal, so
the same status, neither caught nor missed.

mutmut's python runs this file in place of mutmut's program: it wraps two of mutmut's methods, then runs the program. A
mutant's process writes when its test began into memory it shares with mutmut, and mutmut looks once a second. Nothing a
test could see is added to its process: no thread, no signal handler, no variable."""
import functools
import mmap
import os
import runpy
import shlex
import shutil
import signal
import sys
import threading
import time

FLOOR = 60  # seconds: no test is stopped sooner, however short its mutant's tests are without a mutant


def argv(cmd, runner):
    """the words that start mutmut with that limit, when cmd is the program of a venv that says it is mutmut 3.8.1; else
    cmd's own words: any other mutmut has its own limit alone, and so has what a runner with no true `real` starts"""
    from . import mutmut_version  # here: this file is also run alone, by mutmut's python
    if not getattr(runner, "real", None) or mutmut_version.installed(cmd) is None:
        return shlex.split(cmd)
    program = shutil.which(*shlex.split(cmd))
    with open(program, "rb") as f:
        python = os.fsdecode(f.readline()[2:-1])
    return [python, os.path.abspath(__file__), program]


def look(running, watched, now):
    """ends each mutant whose test began too long ago. running: the processes mutmut waits for; watched: process ->
    (when its test began, 0 between tests; its limit), without the ones that are over"""
    for pid, (began, limit) in list(watched.items()):
        if pid in running and not (began[0] and now - began[0] > limit):
            continue
        del watched[pid]
        if pid in running:
            try:
                os.kill(pid, signal.SIGXCPU)  # as mutmut ends one
            except ProcessLookupError:  # it ended just now
                pass


def keep_looking(running, watched):
    while True:
        time.sleep(1)
        look(running, watched, time.monotonic())


def watching(submit, durations, config):
    """mutmut's submit (it starts one mutant's process) that has the process watched. durations(): each test's seconds
    without a mutant"""
    watched, threads = {}, []

    def watched_submit(runner, mutant_name, tests, *args):
        # only the call of a test is timed, as in mutmut's durations: a fixture has mutmut's limit alone
        began = runner.test_runner.began = memoryview(mmap.mmap(-1, 8)).cast("d")
        before = set(runner._running)
        submit(runner, mutant_name, tests, *args)
        alone = [(durations()[test] + config().timeout_constant) * config().timeout_multiplier for test in tests]
        limit = max([FLOOR, *alone])  # mutmut's, for a mutant with the slowest test alone
        if not threads:  # not sooner: mutmut too starts its thread after its first fork
            threads.append(threading.Thread(target=keep_looking, args=(runner._running, watched), daemon=True))
            threads[0].start()
        watched.update((pid, (began, limit)) for pid in set(runner._running) - before)
    return watched_submit


def timing(run_tests):
    """mutmut's run_tests that writes when each test of a mutant begins and ends"""
    def timed_run_tests(runner, *, mutant_name, tests):
        if mutant_name is not None:  # its own process: what is set here goes with it
            import pytest

            class Began:
                @pytest.hookimpl(hookwrapper=True, tryfirst=True)
                def pytest_runtest_call(self):
                    runner.began[0] = time.monotonic()
                    yield
                    runner.began[0] = 0
            runner.execute_pytest = functools.partial(runner.execute_pytest, plugins=[Began()])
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
        sys.path[0] = os.path.dirname(sys.argv[0])
    try:
        wrap()
    except ImportError:  # not mutmut's own files: the program says what is wrong, or runs with its own limit
        pass
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
