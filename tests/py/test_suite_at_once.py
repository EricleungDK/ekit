"""#366: when several Python mutants are left for the whole suite, their runs go at once, each in a copy of the
checkout. A suite that passes counts; a mutant whose suite did not pass there is tried again alone in the checkout.

mutants.retry_survivors on a small checkout, with a runner that stands in for mutmut and pytest but says it is the real
one (`real`), so its runs may go at once. A mutant's name is the line it leaves in calc.py. The real tools:
tests/samples.py and the scenarios of .ekit/scenarios/mech-review-python."""
import itertools
import os
import queue
import shutil
import tempfile
import threading
import types
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutants

WAIT = 5  # seconds a run waits for the others before the test fails: a limit, not a measurement
BASE = ["mutmut"]
CLEAN = "return a\n"


class Runs(unittest.TestCase):
    project = "."

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.join(os.path.realpath(tmp.name), "wt")
        self.crate = os.path.join(self.top, self.project)
        os.makedirs(self.crate)
        self.put("calc.py", CLEAN)
        self.temp = os.path.join(tmp.name, "temp")
        os.mkdir(self.temp)
        self.lock, self.log, self.spare = threading.Lock(), [], None
        seconds = itertools.count()  # every look at the clock is a second later: the clean run took one
        for patch in (mock.patch.object(tempfile, "tempdir", self.temp), mock.patch.object(os, "cpu_count", lambda: 8),
                      mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=lambda: next(seconds)))):
            patch.start()
            self.addCleanup(patch.stop)

    def put(self, path, text):
        with open(os.path.join(self.crate, path), "w") as f:
            f.write(text)

    def suite(self, mutant, inside, limit):
        """one whole suite run: mutant is what calc.py holds, None for the code as written; inside: in the checkout"""
        return 0, "1 passed"

    def runner(self, real=True):
        def run(argv, cwd, limit):
            path = os.path.join(cwd, "calc.py")
            if argv[:2] == ["mutmut", "apply"]:
                with open(path, "w") as f:
                    f.write(argv[2])
                return 0, ""
            with open(path) as f:
                mutant = f.read()
            mutant = None if mutant == CLEAN else mutant
            inside = os.path.normpath(cwd) == os.path.normpath(self.crate)
            self.assertEqual(argv, mutants.SUITE)
            if limit is not None and limit <= 0:  # stopped as it starts
                return "timeout", ""
            with self.lock:
                self.log.append(("here" if inside else "copy", mutant))
            return self.suite(mutant, inside, limit)
        run.real = real
        return run

    def retry(self, *names, real=True):
        """(the names still missed, the names the whole suite passed, how many it caught, how many hung, the names not
        confirmed), of mutants that all survived until now"""
        prefix = "" if self.project == "." else self.project + "/"
        found = [(name, f"{prefix}calc.py", 1, name, "survived") for name in names]
        self.log = []
        missed, state = mutants.retry_survivors(self.runner(real), BASE, self.crate, self.project, found,
                                                lambda: self.spare)
        with open(os.path.join(self.crate, "calc.py")) as f:
            self.assertEqual(f.read(), CLEAN)  # whatever ran, the checkout is as it was
        self.assertEqual(os.listdir(self.temp), [])  # and no copy is left
        self.assertEqual(state["targeted"], 0)
        return ([m[0] for m in missed], state["passed"], state["caught"], state["hung"],
                [m[0] for m in state["unreached"]])

    def here(self):
        """the runs in the checkout, in their order"""
        return [mutant for where, mutant in self.log if where == "here"]


class AtOnce(Runs):
    def test_the_runs_of_two_mutants_are_under_way_together_each_in_its_own_folder(self):
        both, folders = threading.Barrier(2, timeout=WAIT), set()

        def suite(mutant, inside, limit):
            if mutant:
                both.wait()  # passes only when the other run is waiting here too
            return 0, "1 passed"
        self.suite = suite
        run = self.runner()

        def watched(argv, cwd, limit):
            folders.add(cwd)
            return run(argv, cwd, limit)
        watched.real = True
        with mock.patch.object(self, "runner", lambda real: watched):
            self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(self.log[0], ("here", None))  # the clean run goes first
        self.assertEqual(sorted(self.log[1:]), [("copy", "m1"), ("copy", "m2")])
        self.assertEqual(len(folders), 3)  # the checkout and two copies

    def test_as_many_run_at_once_as_the_machine_has_cpus(self):
        """two CPUs: two copies for six mutants, no copy used by two runs at a time, and both in use together"""
        both, busy, folders = threading.Barrier(2, timeout=WAIT), set(), set()

        def job(item, folder):
            with self.lock:
                self.assertNotIn(folder, busy)
                busy.add(folder)
                folders.add(folder)
            both.wait()  # passes only when the other copy's run is waiting here too
            with self.lock:
                busy.remove(folder)
            return item
        with mock.patch.object(os, "cpu_count", lambda: 2):
            got = mutants.suite_copies.at_once(job, list("abcdef"), self.crate, self.project)
        self.assertEqual((got, len(folders)), ([(item, item) for item in "abcdef"], 2))

    def test_one_at_a_time_in_the_checkout(self):
        """one mutant, or a runner that stands in for the real one"""
        for names, real in ((["m1"], True), (["m1", "m2"], False), (["m1", "m2"], None)):
            with self.subTest(names=names, real=real):
                self.assertEqual(self.retry(*names, real=real), (names, set(names), 0, 0, []))
                self.assertEqual(self.log, [("here", None)] + [("here", name) for name in names])

    def test_a_suite_red_without_a_mutant_starts_no_run_at_once(self):
        self.suite = lambda mutant, inside, limit: (1, "1 failed")
        self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], set(), 0, 0, []))
        self.assertEqual(self.log, [("here", None)])


class Failures(Runs):
    """a run that did not pass beside others proves nothing: the mutant is tried again alone, after a clean run"""

    def test_a_mutant_the_suite_catches_is_caught_by_the_run_alone(self):
        self.suite = lambda mutant, inside, limit: (1, "1 failed") if mutant == "m2" else (0, "1 passed")
        self.assertEqual(self.retry("m1", "m2", "m3"), (["m1", "m3"], {"m1", "m3"}, 1, 0, []))
        self.assertEqual(self.here(), [None, None, "m2"])

    def test_two_suites_that_clash_catch_nothing(self):
        """a port or a file both want: alone the suite passes, so the mutants are missed"""
        self.suite = lambda mutant, inside, limit: (0, "1 passed") if inside else (1, "1 failed")
        self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(self.here(), [None, None, "m1", "m2"])

    def test_a_clash_that_leaves_the_suite_red_catches_nothing(self):
        """what the clash left behind fails every run after it: the mutants stay missed"""
        broken = []

        def suite(mutant, inside, limit):
            if not inside and mutant != "m3":
                broken.append(mutant)
                return 1, "1 failed"
            return (1, "1 failed") if inside and broken else (0, "1 passed")
        self.suite = suite
        self.assertEqual(self.retry("m1", "m2", "m3"), (["m1", "m2", "m3"], {"m3"}, 0, 0, []))
        self.assertEqual(self.here(), [None, None])

    def test_a_run_over_its_limit_is_hung_only_when_it_is_so_alone_too(self):
        self.suite = lambda mutant, inside, limit: (0, "") if mutant is None or inside and mutant == "m2" else (
            "timeout", "")
        self.assertEqual(self.retry("m1", "m2"), (["m2"], {"m2"}, 0, 1, []))
        self.assertEqual(self.here(), [None, None, "m1", "m2"])


class Budget(Runs):
    """the clean run takes 10 seconds, and so does each run alone; the clock moves only as they do"""

    def setUp(self):
        super().setUp()
        self.now, self.limits = 100.0, []
        patch = mock.patch.object(mutants, "time", types.SimpleNamespace(monotonic=lambda: self.now))
        patch.start()
        self.addCleanup(patch.stop)

    def suite(self, mutant, inside, limit):
        if inside:
            self.now += 10
        else:
            self.limits.append(limit)
        return 0, "1 passed"

    def budget(self, seconds):
        """seconds: what is left once the clean run has ended"""
        end = self.now + 10 + seconds
        return mock.patch.object(Budget, "spare", property(lambda _: end - self.now, lambda *_: None), create=True)

    def in_turn(self):
        """the runs of the copies one after the other, so which one meets the end of the budget is known"""
        def at_once(job, items, *_):
            copy = shutil.copytree(self.top, os.path.join(os.path.dirname(self.top), "copy"))
            return [(item, job(item, copy)) for item in items]
        return mock.patch.object(mutants.suite_copies, "at_once", at_once)

    def test_a_run_may_take_30_seconds_more_than_5_times_the_clean_run(self):
        self.retry("m1", "m2")
        self.assertEqual(self.limits, [80, 80])

    def test_the_runs_at_once_get_what_one_at_a_time_would_leave(self):
        """100 seconds left: 20 for the two alone, 10 for another clean run and 10 to spare leave 60"""
        with self.budget(100):
            self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(self.limits, [60, 60])

    def test_nothing_goes_at_once_that_would_cost_a_mutant_its_run_alone(self):
        for seconds, at_once in ((41, 2), (40, 0), (20, 0)):
            with self.subTest(seconds=seconds), self.budget(seconds):
                self.limits = []
                self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
                self.assertEqual((len(self.limits), self.here()), (at_once, [None] if at_once else [None, "m1", "m2"]))

    def test_suites_that_clash_until_the_budget_is_used_leave_each_mutant_its_run_alone(self):
        def suite(mutant, inside, limit):
            self.now += 10 if inside else limit
            return (0, "1 passed") if inside else ("timeout", "")
        self.suite = suite
        with self.budget(100), self.in_turn():
            self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(self.here(), [None, None, "m1", "m2"])


class Below(Runs):
    """a project dir below the repo root: the copy holds the whole checkout"""
    project = "apps/shop"

    def test_a_suite_finds_the_files_beside_its_project_dir(self):
        with open(os.path.join(self.top, "shared.txt"), "w") as f:
            f.write("rates")
        os.symlink("shared.txt", os.path.join(self.top, "link.txt"))
        seen, run = [], self.runner()

        def watched(argv, cwd, limit):
            if os.path.normpath(cwd) != os.path.normpath(self.crate) and argv[0] != "mutmut":
                link = os.path.normpath(os.path.join(cwd, "../../link.txt"))
                with open(link) as f:
                    seen.append((os.path.basename(os.path.dirname(link)), os.readlink(link), f.read()))
            return run(argv, cwd, limit)
        watched.real = True
        with mock.patch.object(self, "runner", lambda real: watched):
            self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(seen, [("wt", "shared.txt", "rates")] * 2)


class NoCopies(Runs):
    """no copy, no run at once: one at a time, as before, and no second clean run"""

    def one_by_one(self):
        self.assertEqual(self.retry("m1", "m2"), (["m1", "m2"], {"m1", "m2"}, 0, 0, []))
        self.assertEqual(self.log, [("here", None), ("here", "m1"), ("here", "m2")])

    def test_the_disk_is_full_at_the_second_copy(self):
        real, made = shutil.copytree, []

        def once(top, copy, **kwargs):
            if made:
                os.makedirs(copy)
                raise OSError(28, "No space left on device")
            made.append(copy)
            return real(top, copy, **kwargs)
        with mock.patch.object(shutil, "copytree", once):
            self.one_by_one()
        self.assertEqual(len(made), 1)

    def test_a_pipe_the_suite_left_in_the_checkout(self):
        if _kit.WIN:  # no such thing there
            return self.assertFalse(hasattr(os, "mkfifo"))
        os.mkfifo(os.path.join(self.top, "pipe"))
        self.one_by_one()


class Copies(Runs):
    """suite_copies.at_once by itself"""

    def at_once(self, job, items):
        return mutants.suite_copies.at_once(job, items, self.crate, self.project)

    def test_results_keep_the_order_of_the_items(self):
        late = threading.Event()

        def job(item, folder):
            return late.wait(WAIT) if item == "first" else late.set()
        self.assertEqual(self.at_once(job, ["first", "second"]), [("first", True), ("second", None)])

    def test_an_error_of_a_job_is_the_callers_and_leaves_no_copy(self):
        with self.assertRaises(ZeroDivisionError):
            self.at_once(lambda item, folder: 1 / item, [1, 0])
        self.assertEqual(os.listdir(self.temp), [])

    def test_a_job_that_failed_gives_its_copy_back(self):
        """one copy, and three items that all ask for it before the first job raises: none waits for ever"""
        asked = threading.Barrier(3, timeout=WAIT)

        class Watched(queue.Queue):
            def get(self, *args):
                asked.wait()
                return super().get(*args)

        def job(item, folder):
            raise KeyError(item)
        with mock.patch.object(os, "cpu_count", lambda: 1), self.assertRaises(KeyError), \
                mock.patch.object(mutants.suite_copies, "queue", types.SimpleNamespace(Queue=Watched)):
            self.at_once(job, ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
