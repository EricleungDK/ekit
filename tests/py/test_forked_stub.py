"""_kit.forked_stub (#383): the stand-in program of the engine's tests, MECH_TEST_STUB, runs in the forked child, without
a new Python, and gives what a new Python gives. Each case runs one stub both ways and compares the two."""
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from unittest import mock

import _kit

# what a new program gets beside the environment it is given: GNU readline's two, once pytest has imported it, and macOS's
ADDED = ("LINES", "COLUMNS", "__CF_USER_TEXT_ENCODING")
# what a stub reads of its start
SAYS = """
import json, os, sys
env = sorted((k, v) for k, v in os.environ.items() if k not in %r)
print(json.dumps([sys.argv, os.path.realpath(os.getcwd()), env, __name__, __file__]))
print("to stderr", file=sys.stderr)
""" % (ADDED,)
ENDS = {  # {name: (the stub's last lines, its exit code)}
    "at its end": ("", 0),
    "exit 0": ("sys.exit(0)", 0),
    "exit with nothing": ("sys.exit()", 0),
    "exit 3": ("sys.exit(3)", 3),
    "exit 259": ("sys.exit(259)", 3),
    "exit with a text": ("sys.exit('no such mutant')", 1),
    "exit with an empty text": ("sys.exit('')", 1),
    "its last words without a line end": ("sys.stderr.write('boom'); sys.exit(1)", 1),
    "an error": ("raise ValueError('boom')", 1),
}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.stub = os.path.join(self.tmp, "stub.py")
        env = mock.patch.dict(os.environ, {"MECH_TEST_STUB": self.stub})
        env.start()
        self.addCleanup(env.stop)

    def write(self, text):
        with open(self.stub, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(text))

    def started(self, *args, program=None, **kw):
        kw = {"cwd": self.tmp, "capture_output": True, "text": True, **kw}
        return subprocess.run([sys.executable, program or self.stub, *args], **kw)

    def forked(self, *args, **kw):
        with _kit.forked_stub():
            return self.started(*args, **kw)

    def same(self, *args, **kw):
        """the result of both ways, which is one"""
        new, here = self.started(*args, **kw), self.forked(*args, **kw)
        self.assertEqual((here.returncode, here.stdout), (new.returncode, new.stdout))
        return here, new


class Same(Case):
    def test_its_arguments_folder_and_environment(self):
        self.write(SAYS)
        # with LC_ALL set, a new Python adds no LC_CTYPE of its own
        for name, env in (("its own", {"ONLY": "this", "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"]}), ("the test's", None)):
            with self.subTest(name):
                here, new = self.same("run", "--re", "a b|ü", env=env)
                self.assertIn('"run", "--re"', here.stdout)
                self.assertEqual(here.stderr, new.stderr)

    def test_each_way_to_end(self):
        for name, (last, code) in ENDS.items():
            with self.subTest(name):
                self.write(SAYS + last)
                here, new = self.same()
                self.assertEqual(here.returncode, code)
                # a new Python quotes the line of an error below its place, and the frames here are more
                self.assertEqual(here.stderr.splitlines()[-1:], new.stderr.splitlines()[-1:])
                self.assertEqual(here.stderr.splitlines()[0], "to stderr")

    def test_more_output_than_a_pipe_holds_and_a_file_left_open(self):
        self.write("""
            import json, sys
            left = open("left.txt", "w")
            left.write("all of it")
            json.load(open("list.json"))  # never closed, as the stubs do: no warning
            print("x" * 300_000)
            sys.stderr.write("y" * 300_000)
            """)
        with open(os.path.join(self.tmp, "list.json"), "w") as f:
            f.write("[]")
        here, new = self.same()
        self.assertEqual((len(here.stdout), here.stderr == new.stderr == "y" * 300_000), (300_001, True), here.stderr[-400:])
        os.remove(os.path.join(self.tmp, "left.txt"))
        self.forked()
        with open(os.path.join(self.tmp, "left.txt")) as f:
            self.assertEqual(f.read(), "all of it")

    def test_what_its_caller_does_before_it_starts_and_a_write_past_that_limit(self):  # #405: a parser's, in parser_cmd.py
        self.write("""
            import os, resource
            print(resource.getrlimit(resource.RLIMIT_FSIZE)[0], flush=True)
            try:
                with open("big.txt", "wb") as f:
                    f.write(b"x" * 2000)
            except OSError as e:
                print(e.strerror)
            reads, writes = os.pipe()
            os.close(reads)
            try:
                os.write(writes, b"x")
            except OSError as e:
                print(e.strerror)
            """)

        def limit():
            import resource
            resource.setrlimit(resource.RLIMIT_FSIZE, (1000, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
        here, _ = self.same(preexec_fn=limit)
        self.assertEqual((here.returncode, here.stdout), (0, "1000\nFile too large\nBroken pipe\n"))

    def test_a_folder_that_is_gone(self):
        self.write(SAYS)
        for run in (self.started, self.forked):
            with self.subTest(run.__name__), self.assertRaises(FileNotFoundError):
                run(cwd=os.path.join(self.tmp, "gone"))

    def test_it_is_a_process_of_its_own_and_ends_when_its_session_is_stopped(self):
        """as the engine stops a run at its time limit; a handler some test before left in this process is not the stub's"""
        self.addCleanup(signal.signal, signal.SIGTERM, signal.signal(signal.SIGTERM, lambda *_: sys.exit(143)))
        self.write("""
            import os, time
            print(os.getpid(), os.getsid(0), flush=True)
            print("lost with it", end="")
            time.sleep(600)
            """)
        with _kit.forked_stub():
            proc = subprocess.Popen([sys.executable, self.stub], stdout=subprocess.PIPE, text=True, start_new_session=True)
        with proc:
            self.assertEqual(proc.stdout.readline().split(), [str(proc.pid)] * 2)
            self.assertIsNone(proc.poll())  # Popen did not wait for its end
            os.killpg(proc.pid, signal.SIGTERM)
            self.assertEqual(proc.stdout.read(), "")
        self.assertEqual(proc.returncode, -signal.SIGTERM)


class Where(Case):
    """which starts are forked: a stub that runs here sees the modules of this test"""

    def setUp(self):
        super().setUp()
        self.write("import sys\nprint('_kit' in sys.modules)\n")

    def test_the_stub_needs_no_new_python_where_the_os_can_fork(self):
        self.assertEqual(self.started().stdout, "False\n")
        self.assertEqual(self.forked().stdout, f"{not _kit.WIN}\n")

    def test_a_stub_started_while_another_thread_runs_is_a_new_python(self):
        # hooks-macos (1) stood still for hours on 2 Jan 2027 (#394): a child forked while another thread may hold a lock
        # can wait for it forever, and a child that stands still before it closes Popen's pipe holds Popen() itself,
        # where no timeout reaches
        for thread in ("main", "worker"):
            with self.subTest(thread=thread):
                release, got = threading.Event(), []
                other = threading.Thread(target=release.wait)
                other.start()
                try:
                    if thread == "main":
                        got.append(self.forked().stdout)
                    else:
                        worker = threading.Thread(target=lambda: got.append(self.forked().stdout))
                        worker.start()
                        worker.join()
                finally:
                    release.set()
                    other.join()
                self.assertEqual(got, ["False\n"])

    def test_it_reads_the_stub_as_it_is_now(self):
        self.forked()
        self.write("print('a later one')\n")
        self.assertEqual(self.forked().stdout, "a later one\n")

    def test_any_other_program_is_started_as_always(self):
        other = os.path.join(self.tmp, "other.py")
        os.rename(self.stub, other)
        self.assertEqual(self.forked(program=other).stdout, "False\n")
        self.assertEqual(self.forked().returncode, 2)  # no stub there: Python says so
        with mock.patch.dict(os.environ):
            del os.environ["MECH_TEST_STUB"]
            self.assertEqual(self.forked(program=other).stdout, "False\n")

    def test_a_modules_own_stand_in_is_forked_and_mech_test_stub_then_is_not(self):  # #386: samples.py's engines
        class Own(_kit.ForkedStub):
            @staticmethod
            def stub(args):
                return args[2:] if args[1:2] == ["-I"] else []
        own = os.path.join(self.tmp, "own.py")
        with open(own, "w", encoding="utf-8") as f:
            f.write(SAYS + "print('_kit' in sys.modules)\nsys.exit(3)\n")
        env = {"ONLY": "this", "LC_ALL": "C.UTF-8", "PATH": os.environ["PATH"]}
        argv = {"args": [sys.executable, "-I", own, "all", "--r0", "a b"], "cwd": self.tmp, "env": env, "capture_output": True,
                "text": True}
        new = subprocess.run(**argv)
        with _kit.forked_stub(Own):
            here, stub = subprocess.run(**argv), self.started()
        self.assertEqual((new.stdout.splitlines()[1], here.stdout.splitlines()[1]), ("False", str(not _kit.WIN)))
        self.assertEqual((here.returncode, here.stdout.splitlines()[0], here.stderr),
                         (new.returncode, new.stdout.splitlines()[0], new.stderr))
        self.assertEqual((here.returncode, stub.stdout), (3, "False\n"))

    def test_windows_keeps_its_own_start(self):
        with mock.patch.object(_kit, "WIN", True):
            self.assertEqual(self.forked().stdout, "False\n")

    def test_the_patch_ends(self):
        before = subprocess.Popen
        with _kit.forked_stub():
            pass
        self.assertIs(subprocess.Popen, before)


if __name__ == "__main__":
    unittest.main()
