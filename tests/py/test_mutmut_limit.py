"""R3 for python ends a mutant that loops for good after one test's time, not after the time of all its tests (#307).
The suite has no real mutmut: its methods are stand-ins here, and the processes they end are real."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from test_mutmut_run import ADD1, SUB1, SUB2, DiffOfSub
from test_mutmut_version import MUTMUT, STATS, Venv, write
from scripts.mech_review import mutants, mutmut_limit, mutmut_version
from scripts.mech_review.gitio import Review, merge_base
from scripts.mech_review.stack import ADAPTERS

# the files of mutmut 3.8.1 that hold what is wrapped
FILES = {"configuration": "def config():\n    pass\n", "state": "def state():\n    pass\n", "runners/__init__": "",
         "runners/harness": "class PytestRunner:\n    def run_tests(self):\n        pass\n", "workers/__init__": "",
         "workers/isolation": "class ForkRunner:\n    def submit(self):\n        pass\n"}
LIMITED = """def limited():
    from mutmut.runners.harness import PytestRunner
    from mutmut.workers.isolation import ForkRunner
    return [ForkRunner.submit.__name__, PytestRunner.run_tests.__name__]


def cli():"""


class InR3(Venv, DiffOfSub):
    """which `mutmut run` of R3 has the limit, asked of the mutmut that runs"""

    def setUp(self):
        super().setUp()
        package = os.path.join(self.top, "lib", "python{}.{}".format(*sys.version_info), "site-packages", "mutmut")
        for name, text in FILES.items():
            write(os.path.join(package, f"{name}.py"), text)
        main = MUTMUT.replace("def cli():", LIMITED).replace("[verb, os.getcwd()]", "[args, limited(), sys.argv[0]]")
        write(os.path.join(package, "__main__.py"), main)
        self.log = os.path.join(os.path.dirname(self.top), "log")

    def runs(self, cmd=None, runner=None):
        write(self.log, "")
        _, head, mb = merge_base(self.repo, "HEAD~1", "HEAD")
        review = Review(self.repo, mb, head, ADAPTERS["python"](), ["tests/**"], ".")
        with mock.patch.dict(os.environ, {"STUB_LOG": self.log, "STUB_MUTANTS": json.dumps([ADD1, SUB1, SUB2]),
                                          "STUB_STATS": json.dumps(STATS)}):
            check, _ = mutants.run(review, cmd, 5, runner=runner)
        self.assertEqual((check["status"], check["tested"]), ("pass", 2))
        with open(self.log) as f:
            return [json.loads(line) for line in f][-2:]

    def test_the_limit_is_in_the_run_of_the_mutants(self):
        _, (names, had, program) = self.runs()
        self.assertEqual((names, had), (["calc.x_sub__mutmut_*"], ["watched_submit", "timed_run_tests"]))
        self.assertEqual(program, self.there)  # as when the kernel starts it

    def test_another_command_or_a_stand_in_runs_as_it_is(self):
        real = mutants.default_runner()

        def stand_in(argv, cwd, budget):
            self.assertIn(argv[0], ("mutmut", sys.executable, os.path.join(self.top, "bin", "python3")))
            return real(argv, cwd, budget)
        for given in ({"cmd": os.path.join(self.top, "bin", "python3") + " -m mutmut"}, {"runner": stand_in}):
            with self.subTest(given=given):
                self.assertEqual([had for _, had, _ in self.runs(**given)], [["submit", "run_tests"]] * 2)


class Words(Venv):
    def words(self, *words, **runner):
        return mutmut_version.limited(list(words), types.SimpleNamespace(**runner))

    def test_the_program_of_a_venv_is_run_by_the_file_with_the_limit_and_its_own_python(self):
        start = [os.path.join(self.top, "bin", "python3"), os.path.abspath(mutmut_limit.__file__), self.there]
        self.assertEqual(self.words("mutmut", "run", "a b", real=True), [*start, "run", "a b"])
        self.assertEqual(self.words(self.there, real=True), start)

    def test_a_program_in_a_folder_with_a_space(self):
        spaced = os.path.join(os.path.dirname(self.top), "a venv")
        os.mkdir(spaced)
        os.symlink(self.there, os.path.join(spaced, "mutmut"))
        words = self.words(os.path.join(spaced, "mutmut"), "run", real=True)
        self.assertEqual(words[2:], [os.path.join(spaced, "mutmut"), "run"])

    def test_any_other_command_or_runner_keeps_the_commands_words(self):
        self.assertEqual(self.words("python3", "-m", "mut mut", real=True), ["python3", "-m", "mut mut"])
        self.assertEqual(self.words("mutmut", "run", real=False), ["mutmut", "run"])
        self.assertEqual(self.words("mutmut", "run"), ["mutmut", "run"])


class Ended(unittest.TestCase):
    """processes that would run for ten minutes, each ended by the signal of its limit or not at all"""

    def setUp(self):
        self.runner = types.SimpleNamespace(_running={}, test_runner=types.SimpleNamespace())
        self.threads, self.procs, self.given, self.sent = [], [], [], []
        config = types.SimpleNamespace(timeout_constant=1.0, timeout_multiplier=15.0)
        self.submit = mutmut_limit.watching(self.start, lambda: {"a": 9.0, "b": 0.5, "c": 1.0}, lambda: config)
        kill = os.kill

        def sent(pid, number):
            kill(pid, number)
            self.sent.append((pid, number))
        for patch in (mock.patch.object(mutmut_limit, "start_new_thread", self.thread),
                      mock.patch.object(os, "kill", sent)):
            patch.start()
            self.addCleanup(patch.stop)

    def thread(self, function, args):
        self.threads.append((function, args))
        return 0  # a thread's number: any

    def start(self, runner, name, tests, *rest):
        self.assertEqual(len(self.threads), min(len(self.procs), 1))  # none before the first process is there
        self.given.append((name, tests, rest))
        proc = subprocess.Popen([sys.executable, "-c", "import time; print(flush=True); time.sleep(600)"],
                                stdout=subprocess.PIPE)
        self.addCleanup(proc.communicate)
        self.addCleanup(proc.kill)
        proc.stdout.readline()  # python is up: a signal before that may end it another way
        self.procs.append(proc)
        runner._running[proc.pid] = name

    def mutant(self, *tests):
        """(the process of one more mutant with these tests, the count of their starts and ends)"""
        self.submit(self.runner, "x", list(tests), 30, 10.5)
        return self.procs[-1], self.runner.test_runner.count

    def look(self, now):
        [(_, (running, watched))] = self.threads
        self.assertIs(running, self.runner._running)
        mutmut_limit.look(running, watched, now)
        return watched

    def end(self, proc):
        """how it ended, None when it was sent nothing. It is waited for as long as the machine needs"""
        return proc.wait() if proc.pid in [pid for pid, _ in self.sent] else None

    def test_a_test_past_the_limit_of_the_slowest_ends_the_mutant(self):
        proc, count = self.mutant("a", "b", "c")
        count[0] = 1
        self.look(1000.0)
        self.assertIn(proc.pid, self.look(1150.0))  # 15 times 9 seconds and one
        self.assertIsNone(self.end(proc))
        self.assertEqual(self.look(1150.5), {})
        self.assertEqual(self.end(proc), -signal.SIGXCPU)
        self.assertEqual(self.given, [("x", ["a", "b", "c"], (30, 10.5))])

    def test_no_test_is_ended_within_a_minute(self):
        for tests in (("b", "c"), ()):
            proc, count = self.mutant(*tests)
            count[0] = 1
            for now in (1000.0, 1060.0):
                self.look(now)
            self.assertIsNone(self.end(proc))
            self.look(1060.5)
            self.assertEqual(self.end(proc), -signal.SIGXCPU)
            del self.runner._running[proc.pid]

    def test_between_two_tests_nothing_ends(self):
        proc, count = self.mutant("b")
        self.assertEqual(list(count), [0])
        for tests in (0, 2):
            count[0] = tests
            for now in (1000.0, 1e9):
                self.assertIn(proc.pid, self.look(now))
        self.assertIsNone(self.end(proc))

    def test_each_test_has_the_whole_limit(self):
        proc, count = self.mutant("b")
        for test, now in ((1, 1000.0), (3, 1059.0), (3, 1119.0), (5, 1120.0), (5, 1180.0)):  # each within a minute
            count[0] = test
            self.assertIn(proc.pid, self.look(now))
        self.assertIsNone(self.end(proc))
        self.assertEqual(self.look(1180.5), {})
        self.assertEqual(self.end(proc), -signal.SIGXCPU)

    def test_each_mutant_has_its_own_count_and_one_thread_looks_at_all(self):
        (first, one), (second, two), (third, three) = self.mutant("a"), self.mutant("b"), self.mutant("b")
        one[0] = two[0] = 1
        self.look(1000.0)
        three[0] = 1
        self.look(1050.0)
        self.assertEqual(sorted(self.look(1061.0)), sorted([first.pid, third.pid]))
        self.assertEqual([self.end(p) for p in (first, second, third)], [None, -signal.SIGXCPU, None])
        self.assertEqual([function for function, _ in self.threads], [mutmut_limit.keep_looking])

    def test_a_process_that_is_over_is_left_alone(self):
        (first, one), (second, two) = self.mutant("b"), self.mutant("b")
        one[0] = two[0] = 1
        self.look(1000.0)
        del self.runner._running[first.pid]  # mutmut has its result: the number may be another process by now
        self.assertEqual(self.look(2000.0), {})
        self.assertEqual([self.end(p) for p in (first, second)], [None, -signal.SIGXCPU])

    def test_a_process_that_ends_just_now_stops_no_look(self):
        (first, one), (second, two) = self.mutant("b"), self.mutant("b")
        one[0] = two[0] = 1
        self.look(1000.0)
        first.kill()
        first.wait()
        self.assertEqual(self.look(2000.0), {})
        self.assertEqual(self.end(second), -signal.SIGXCPU)

    def test_a_process_shares_its_count_with_the_one_that_looks(self):
        _, count = self.mutant("b")
        child = os.fork()
        if not child:
            count[0] = 7
            os._exit(0)
        os.waitpid(child, 0)
        self.assertEqual(list(count), [7])


class Looking(unittest.TestCase):
    def test_it_looks_once_a_second_until_mutmut_ends(self):
        done = []

        def sleep(seconds):
            done.append(seconds)
            if len(done) == 5:
                raise KeyboardInterrupt
        with mock.patch.object(mutmut_limit, "look", lambda *given: done.append(given)), \
                mock.patch.object(mutmut_limit, "sleep", sleep), \
                mock.patch.object(mutmut_limit, "monotonic", lambda: 5.0), \
                self.assertRaises(KeyboardInterrupt):
            mutmut_limit.keep_looking("running", "watched")
        self.assertEqual(done, [1, ("running", "watched", 5.0), 1, ("running", "watched", 5.0), 1])

    def test_it_looks_when_a_conftest_replaced_threads_and_sleep(self):  # gevent's patch_all, a sleep that does nothing
        looked = threading.Event()

        def look(*given):
            looked.set()
            raise SystemExit  # ends that thread alone
        config = types.SimpleNamespace(timeout_constant=1.0, timeout_multiplier=15.0)
        runner = types.SimpleNamespace(_running={}, test_runner=types.SimpleNamespace())
        submit = mutmut_limit.watching(lambda *given: None, lambda: {"a": 1.0}, lambda: config)
        with mock.patch.object(mutmut_limit, "look", look), mock.patch.object(threading, "Thread") as thread, \
                mock.patch.object(time, "sleep") as sleep:
            submit(runner, "m", ["a"])
            self.assertTrue(looked.wait(60))
        self.assertEqual((thread.call_count, sleep.call_count), (0, 0))


class Timed(unittest.TestCase):
    """what a mutant's process does around each test; pytest is a stand-in, as the suite may run without it"""

    def setUp(self):
        self.hook, self.runs = {}, []

        def hookimpl(**options):
            self.hook.update(options)
            return lambda method: method
        fake = mock.patch.dict(sys.modules, {"pytest": types.SimpleNamespace(hookimpl=hookimpl)})
        fake.start()
        self.addCleanup(fake.stop)
        self.runner = types.SimpleNamespace(count=[0], execute_pytest=lambda *a, **kw: self.runs.append((a, kw)) or 3)

        def run_tests(runner, *, mutant_name, tests):
            return runner.execute_pytest([mutant_name, *tests])
        self.run_tests = mutmut_limit.timing(run_tests)

    def test_the_starts_and_ends_of_a_mutants_tests_are_counted(self):
        self.assertEqual(self.run_tests(self.runner, mutant_name="m", tests=["a"]), 3)
        [((params,), options)] = self.runs
        [plugin] = options.pop("plugins")
        self.assertEqual((params, options), (["m", "a"], {}))
        self.assertEqual(self.hook, {"hookwrapper": True, "tryfirst": True})
        for test in (1, 3):
            call = plugin.pytest_runtest_call()
            self.assertIsNone(next(call))
            self.assertEqual(self.runner.count, [test])
            self.assertRaises(StopIteration, next, call)
            self.assertEqual(self.runner.count, [test + 1])

    def test_a_child_that_a_test_forks_does_not_count(self):
        self.run_tests(self.runner, mutant_name="m", tests=["a"])
        plugin = self.runs[0][1]["plugins"][0]
        call = plugin.pytest_runtest_call()
        next(call)
        with mock.patch.object(mutmut_limit, "getpid", lambda: 0):  # the child leaves by an exception pytest catches
            child = plugin.pytest_runtest_call()
            next(child)
            self.assertRaises(StopIteration, next, child)
        self.assertEqual(self.runner.count, [1])
        self.assertRaises(StopIteration, next, call)
        self.assertEqual(self.runner.count, [2])

    def test_no_clock_is_read_there(self):  # the test may have replaced it, or set it to 1970
        self.run_tests(self.runner, mutant_name="m", tests=["a"])
        clocks = ["monotonic", "perf_counter", "time"]
        with mock.patch.multiple(time, **{name: mock.DEFAULT for name in clocks}) as patched, \
                mock.patch.object(mutmut_limit, "monotonic") as own:
            list(self.runs[0][1]["plugins"][0].pytest_runtest_call())
        self.assertEqual([clock.call_count for clock in [own, *patched.values()]], [0] * 4)

    def test_the_clean_run_is_not_counted(self):
        self.assertEqual(self.run_tests(self.runner, mutant_name=None, tests=["a"]), 3)
        self.assertEqual(self.runs, [(([None, "a"],), {})])


class Started(unittest.TestCase):
    """the file as mutmut's python runs it. mutmut's own modules are never touched: the R3 of this repo runs in them"""

    def test_mutmuts_two_methods_are_wrapped(self):
        fork, tests = type("ForkRunner", (), {"submit": "submit"}), type("PytestRunner", (), {"run_tests": "run"})
        state = types.SimpleNamespace(duration_by_test={"a": 1.0})
        modules = {"mutmut": types.ModuleType("mutmut"), "mutmut.runners": types.ModuleType("runners"),
                   "mutmut.workers": types.ModuleType("workers"),
                   "mutmut.configuration": types.SimpleNamespace(config="config"),
                   "mutmut.runners.harness": types.SimpleNamespace(PytestRunner=tests),
                   "mutmut.state": types.SimpleNamespace(state=lambda: state),
                   "mutmut.workers.isolation": types.SimpleNamespace(ForkRunner=fork)}
        with mock.patch.dict(sys.modules, modules), \
                mock.patch.object(mutmut_limit, "watching", lambda *given: given), \
                mock.patch.object(mutmut_limit, "timing", lambda *given: given):
            mutmut_limit.wrap()
        submit, durations, config = fork.submit
        self.assertEqual((submit, durations(), config, tests.run_tests), ("submit", {"a": 1.0}, "config", ("run",)))

    def program(self, path, wrap):
        """what the program sees when this file runs it with sys.path[0] as given"""
        with tempfile.TemporaryDirectory() as top:
            top = os.path.realpath(top)  # macOS: a link
            program = os.path.join(top, "mutmut")
            write(program, "import sys\nseen = [__name__, __file__, list(sys.argv), sys.path[0]]\nsys.exit(seen)\n")
            with mock.patch.object(mutmut_limit, "wrap", wrap), \
                    mock.patch.object(sys, "argv", [mutmut_limit.__file__, program, "run", "m"]), \
                    mock.patch.object(sys, "path", [path, *sys.path]), self.assertRaises(SystemExit) as end:
                mutmut_limit.main()
        return end.exception.code, program

    def test_the_program_sees_what_it_sees_when_it_is_started_itself(self):
        wrapped = []
        here = os.path.dirname(os.path.abspath(mutmut_limit.__file__))
        seen, program = self.program(here, lambda: wrapped.append(list(sys.path)[0]))
        self.assertEqual(seen, ["__main__", program, [program, "run", "m"], os.path.dirname(program)])
        self.assertEqual(wrapped, [os.path.dirname(program)])  # mutmut's modules are looked for there, not here

    def test_a_link_to_the_program_has_the_programs_own_folder_first(self):  # as python does
        with tempfile.TemporaryDirectory() as top:
            top = os.path.realpath(top)
            os.mkdir(os.path.join(top, "bin"))
            write(os.path.join(top, "bin", "mutmut"), "import sys\nsys.exit(sys.path[0])\n")
            os.symlink(os.path.join(top, "bin", "mutmut"), os.path.join(top, "mutmut"))
            with mock.patch.object(mutmut_limit, "wrap"), \
                    mock.patch.object(sys, "argv", [mutmut_limit.__file__, os.path.join(top, "mutmut")]), \
                    mock.patch.object(sys, "path", [os.path.dirname(mutmut_limit.__file__)]), \
                    self.assertRaises(SystemExit) as end:
                mutmut_limit.main()
        self.assertEqual(end.exception.code, os.path.join(top, "bin"))

    def test_a_python_that_puts_no_folder_first_keeps_its_path(self):  # PYTHONSAFEPATH
        self.assertEqual(self.program("/lib/python", lambda: None)[0][3], "/lib/python")

    def test_a_mutmut_without_those_files_runs_as_it_is(self):
        seen, program = self.program("/lib/python", mock.Mock(side_effect=ImportError("libcst")))
        self.assertEqual(seen[2], [program, "run", "m"])
