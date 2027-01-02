"""Shared setup for the python tests: the repo root on sys.path, so the kit imports as `scripts.<module>`.

That name is the one mutmut derives from the file path (scripts/mech_review/waiver.py -> scripts.mech_review.waiver),
which is what lets R3 tie a mutant to the tests that reach it. Hyphenated scripts are loaded under the same scheme."""
import collections
import contextlib
import http.server
import importlib.util
import io
import os
import signal
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import types
import warnings

# The repos these tests build are throwaway: no user or system git config reaches them (signing, hooks, templates).
os.environ["GIT_CONFIG_GLOBAL"] = os.devnull
os.environ["GIT_CONFIG_SYSTEM"] = os.devnull
# No background maintenance after a commit: git 2.47+ detaches it, and it changes .git while a test copies or removes it.
os.environ.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false")

WIN = os.name == "nt"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _alias_engine():
    """The scripts import the engine as `mech_review` (their own dir is on sys.path). Point that name at the
    `scripts.mech_review` modules, so a script under test and the tests share one copy of each module."""
    import pkgutil

    import scripts.mech_review as pkg
    sys.modules.setdefault("mech_review", pkg)
    for m in pkgutil.iter_modules(pkg.__path__):
        sys.modules.setdefault(f"mech_review.{m.name}", importlib.import_module(f"scripts.mech_review.{m.name}"))


Result = collections.namedtuple("Result", "returncode stdout stderr")


def run_cli(argv, main=None):
    """`main(argv)` in this process (default: the engine's cli.main, what scripts/mech-review.py runs), stdout and stderr
    captured. A SystemExit (argparse's usage error, sys.exit) is read as the exit code, as the shell would see it; any
    other exception fails the test. In-process is what lets R3's mutmut credit the test (#35): a subprocess hides it."""
    if main is None:
        from scripts.mech_review import cli
        main = cli.main
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = main(list(argv))
        except SystemExit as e:
            rc = e.code
            if rc is not None and not isinstance(rc, int):
                print(rc, file=sys.stderr)
                rc = 1
    return Result(0 if rc is None else rc, out.getvalue(), err.getvalue())


def running(pid):
    """Whether process pid still runs, from `ps` (Linux and macOS alike). A paused one does; one that ended and that its
    parent has not reaped yet (a zombie: an orphan's new parent may be slow, or never do it) does not."""
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    if r.stderr:  # ps says nothing about a pid that is gone: anything else is no answer, never "gone"
        raise OSError(f"ps cannot tell whether {pid} runs: {r.stderr.strip()}")
    return r.stdout.strip()[:1] not in ("", "Z", "X")


def left_running(*pid_files, secs=5):
    """The names of pid_files (each holds one process id) whose process still runs after secs, for a test that says those
    processes were stopped: it goes on as soon as they are gone. A process that ended by itself is gone too: let it leave
    a file at its end, and check that the file is not there. What is left is killed, so a failing test leaves nothing.
    Windows has no `ps`: there it waits all of secs, and that file alone tells."""
    if WIN:
        time.sleep(secs)
        return []
    left = {}
    for path in pid_files:
        with open(path) as f:
            left[path] = int(f.read())
    end = time.monotonic() + secs
    while True:
        left = {path: pid for path, pid in left.items() if running(pid)}
        if not left or time.monotonic() > end:
            break
        time.sleep(0.05)
    for pid in left.values():
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    return [os.path.basename(path) for path in left]


def short_waits(start, asked, most=1):
    """start (it returns a Popen) for a test in which the process outlives a wait: each wait of that process lasts `most`
    seconds at the longest, and the seconds the code asked for go to asked (inf: no timeout)."""
    def started(*args, **kw):
        proc = start(*args, **kw)
        real = proc.wait

        def wait(timeout=None):
            asked.append(float("inf") if timeout is None else timeout)
            return real(timeout=min(asked[-1], most))
        proc.wait = wait
        return proc
    return started


class ForkedStub(subprocess.Popen):
    """subprocess.Popen whose child runs the stub itself when the engine starts it, `[sys.executable, $MECH_TEST_STUB, ...]`
    (red.stubbed): a process like any other, with the arguments, folder, environment, files and session asked for, but
    forked from this one, with no exec. A new Python takes 20 ms to start, longer than any stub runs (#383). The stub
    sees this process's modules, a test's patches of them too. Any other program is started as always, and so is a stub
    while this process runs another thread: a child forked then may wait forever for a lock that thread held, and a
    child that stands still before it closes Popen's pipe holds Popen() itself, where no timeout reaches.
    hooks-macos (1) stood still for hours on 2 Jan 2027 (#394)."""

    anew = ()  # packages the stub imports itself, as a new Python does: a patch or a mutant of this process is not in them

    @staticmethod
    def stub(args):
        """the stub and its arguments, when args start one"""
        return args[1:] if args[:2] == [sys.executable, os.environ.get("MECH_TEST_STUB")] else []

    def __init__(self, args, *rest, **kw):
        argv = self.stub(list(args))
        if argv and threading.active_count() == 1 and os.path.isfile(argv[0]):
            with open(argv[0], encoding="utf-8") as f:
                code = compile(f.read(), argv[0], "exec")
            first = kw.get("preexec_fn") or (lambda: None)  # the caller's own: the engine limits there what a parser writes
            kw["preexec_fn"] = lambda: (first(), _run_here(code, argv, kw.get("env"), self.anew))
        super().__init__(args, *rest, **kw)


def _run_here(code, argv, env, anew):
    """In a forked child whose folder, outputs and session are set: code runs as `python3 argv...` runs it, and the
    process ends with its exit code. anew: ForkedStub.anew"""
    rc = 1
    try:
        for fd in os.listdir("/dev/fd"):  # the last pipe Popen waits on too: it goes on here, as after an exec
            if int(fd) > 2:
                with contextlib.suppress(OSError):  # the one that read the list is closed by now
                    os.close(int(fd))
        if env is not None:
            os.environ.clear()
            os.environ.update(env)
        for sig in signal.valid_signals():  # an exec drops handlers, and a test before this one may have left one
            if callable(signal.getsignal(sig)):
                signal.signal(sig, signal.default_int_handler if sig == signal.SIGINT else signal.SIG_DFL)
        for sig in (signal.SIGPIPE, signal.SIGXFSZ):  # Popen made them end the process; a Python that starts ignores them
            signal.signal(sig, signal.SIG_IGN)
        for name in [m for m in sys.modules if m.split(".")[0] in anew]:
            del sys.modules[name]
        warnings.simplefilter("ignore")  # unittest turns on those a Python of its own keeps quiet
        sys.argv = argv
        sys.stdin, sys.stdout = open(0, closefd=False), open(1, "w", closefd=False)
        sys.stderr = open(2, "w", buffering=1, errors="backslashreplace", closefd=False)
        main = {"__name__": "__main__", "__file__": argv[0]}
        try:
            exec(code, main)
            rc = 0
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else int(e.code is not None)
            if rc and rc is not e.code:
                print(e.code, file=sys.stderr)
        except BaseException:
            traceback.print_exc()
        main.clear()  # a file the stub left open is written out, as at a Python's end
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(rc & 0xFF)


def forked_stub(of=ForkedStub):
    """A patch for one test module: start it in setUpModule, stop it in tearDownModule. Not for a test of the start
    itself (a program the OS refuses). Windows has no fork: a stub is a new Python there, as without the patch.
    of: a ForkedStub whose `stub` knows the module's own stand-ins, where MECH_TEST_STUB names none."""
    from unittest import mock
    return mock.patch.object(subprocess, "Popen", subprocess.Popen if WIN else of)


LONG = 30  # seconds: the shortest sleep of a stub that stands still. A limit as long would let it end by itself


@contextlib.contextmanager
def early_limits():
    """For a test in which a time limit stops a process that stands still (#315): the process makes the file
    $STANDS_STILL (early.file) once it does, and the wait for it ends there, as if its limit had run out; early.cut gets
    that limit. A process that does not say so gets its whole limit. A wait with no limit, or with one of LONG seconds
    or more, is never cut: code that lost its limit still fails the test."""
    from unittest import mock
    with tempfile.TemporaryDirectory() as tmp:
        early = types.SimpleNamespace(file=os.path.join(tmp, "still"), cut=[])

        def said():
            """whether a process stands still, told once"""
            with contextlib.suppress(FileNotFoundError):
                os.remove(early.file)
                return True

        start = subprocess.Popen

        def started(*args, **kw):
            said()  # an earlier process did, too late: not this one
            proc = start(*args, **kw)
            real = proc.wait

            def wait(timeout=None):
                if timeout is None or timeout >= LONG:
                    return real(timeout=timeout)
                end = time.monotonic() + timeout
                while True:
                    left = end - time.monotonic()
                    try:
                        return real(timeout=min(left, 0.02))
                    except subprocess.TimeoutExpired:
                        if said():
                            early.cut.append(timeout)
                        elif left > 0.02:
                            continue
                        raise subprocess.TimeoutExpired(proc.args, timeout) from None
            proc.wait = wait
            return proc

        # the engine's wait (ended.py) asks the OS first: refused, it is Python's own, the one watched here
        with mock.patch.object(subprocess, "Popen", started), mock.patch.dict(os.environ, STANDS_STILL=early.file), \
                mock.patch.object(os, "pidfd_open", mock.Mock(side_effect=OSError), create=True):
            yield early


# This thread's CPU time. Windows counts it in steps of 16 ms, longer than what growth times: the wall clock there.
OWN_TIME = time.perf_counter if WIN else time.thread_time


def growth(small, large, limit, clock=OWN_TIME, tries=20):
    """How many times as long large() takes as small(), each at its fastest: for a test that says code stays linear.
    Another process can only slow a run down, so both run in turn, three times at the least, and go on while the answer
    is at limit or over it: code that is over it stays there through all the tries."""
    fastest = [float("inf")] * 2
    for n in range(1, tries + 1):
        for i, call in enumerate((small, large)):
            began = clock()
            call()
            fastest[i] = min(fastest[i], clock() - began)
        ratio = fastest[1] / max(fastest[0], 1e-6)
        if n >= 3 and ratio < limit:
            break
    return ratio


def within(call, secs):
    """[call()], or None when it is not done after secs seconds of its own, looked at every 0.05: the CPU time this
    process used since the last look, or those 0.05 when it used next to none (the call waits for something). What the
    machine gave to others is not in it. The call runs in a thread, which goes on when it is not done."""
    got, own, cpu = [], 0, time.process_time()
    t = threading.Thread(target=lambda: got.append(call()), daemon=True)
    t.start()
    while t.is_alive() and own < secs:
        t.join(0.05)
        before, cpu = cpu, time.process_time()
        own += cpu - before if cpu - before > 0.002 else 0.05
    return None if t.is_alive() else got


class LocalServer(http.server.HTTPServer):
    """An HTTPServer that does not ask the system for its host's name as it starts: nothing here reads the name, and a
    Mac can take most of a minute to answer (#317)."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


def fixture_tools(*stubs):
    """#107 (docs/adr/0002): a patch of the engine's list of mutation tools (adapter_file.TOOLS) for one test module, in
    this process only. It adds the fixtures' test-only tool `mut` (also `mut2`, `ekit-no-such-mut*`), never on the
    engine's list, and lets a tool's PATH name link to one of stubs (the file names of the module's stub programs, which
    MECH_TEST_STUB runs in its place). Start it in setUpModule, stop it in tearDownModule: nothing outside the test
    process reaches it, and a module without it (test_issue107_launchers) tests the engine's own list."""
    import re
    from unittest import mock

    from scripts.mech_review import adapter_file
    also = "".join("|" + re.escape(s) for s in stubs)
    tools = {t: (names, f"(?:{files}){also}") for t, (names, files) in adapter_file.TOOLS.items()}
    tools["mut"] = (r"mut2?|ekit-no-such-mut(?:-either)?", r"mut2?" + also)
    return mock.patch.dict(adapter_file.TOOLS, tools)


def load(name):
    """scripts/<name>.py as the module `scripts.<name>` (finish-gate, failure-match: not importable by name)."""
    _alias_engine()
    spec = importlib.util.spec_from_file_location(f"scripts.{name}", os.path.join(SCRIPTS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def symlink(test, target, path):
    """os.symlink, or a skip naming the refusal when the OS will not make links (Windows without Developer Mode or
    admin: winerror 1314; a filesystem without links: EPERM/ENOTSUP). Any other error is the test's own."""
    import errno
    try:
        os.symlink(target, path)
    except OSError as e:
        if getattr(e, "winerror", None) == 1314 or e.errno in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS):
            test.skipTest(f"the OS refused a symlink: {e}")
        raise
