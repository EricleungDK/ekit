"""#108: a parser-backed adapter file (#27) works on every target OS, and says why when it cannot.

B3: a file whose name starts with `-` reaches the parser as a path, never as an option. B4: a parser that exits
non-zero gives R1 and R4 one `CI` entry of class `env` naming the parser and its exit code, never exit 2. B5:
`parser-install --run` runs the install steps and records how they went beside the prefix; a step that failed is
named (its argv and exit code) in the R1/R4 note, not a bare "not installed". The install runs for real (pip, offline:
no index, a local wheel dir), as the workflow's step runs it. B1 on Windows: the venv layout there, faked
(parser_cmd.WIN). B2: the R0 runtime half on a Windows target OS (r0_runtime.host_os faked) with a project dir below
the root reads a runner's listing with Windows paths as the repo's paths.
Through cli.main in this process, on the fixture repos of test_parser_cli (R2), test_adapter_run (R1 and R4) and
test_r0_runtime (R0), the parser being the stub tests/fixtures/parser/mini_facts.py, installed where the core looks
for it ($EKIT_PARSER_HOME) or by the real install step."""
import errno
import functools
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import _kit
from scripts.mech_review import comment, parser_cmd, r0_runtime
from test_adapter_cli import BASE, MINI, Repo, r2
from test_comment_inert import HOSTILE, problems
from test_adapter_run import MINI_FRESH, MINI_RUN, MINI_STUB, MINI_TEST, Fixture
from test_parser_cli import ForkedParser, HOME_VAR, STUB, install_stub, parser_home, parser_toml
from test_parser_install import toml

_TOOLS = _kit.fixture_tools('stub.py')  # #107: the fixtures' test-only tool `mut`, and the PATH stubs it links to
_FORKED = _kit.forked_stub(ForkedParser)


def setUpModule():
    _TOOLS.start()
    _FORKED.start()


def tearDownModule():
    _TOOLS.stop()
    _FORKED.stop()


PEAK = 2 ** 25  # bytes a bounded child (below) may have allocated at its peak: a whole read of a big file is far past it


def bounded(body, cap):
    """a child Python that runs body and prints, last, the peak of what it allocated (tracemalloc): the bound on a read
    on every OS. Where the OS lets a process lower its address space, cap bounds that too; macOS refuses RLIMIT_AS
    (setrlimit: "current limit exceeds maximum limit"), so there the traced peak is the only bound."""
    return ("import resource, sys, tracemalloc\n"
            f"if sys.platform != 'darwin':\n    resource.setrlimit(resource.RLIMIT_AS, ({cap}, {cap}))\n"
            "tracemalloc.start()\n" + body + "print(tracemalloc.get_traced_memory()[1])\n")
from test_r0_runtime import HOST, MINIRUN, MINIRUN_FX, SRC, TESTS, Case

R1_R4 = "R1 and R4 cannot name the changed tests"


class PathLikeAnOption(unittest.TestCase):
    """B3: `-x.mini` is a path the parser gets, not an option it reads."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = Repo(os.path.join(tmp.name, "repo"))
        self.base = self.repo.commit({"tests/calc.mini": BASE, "src/calc.mini": "fn add(a, b) { a + b }\n"}, "base")
        parser_home(self)

    def test_a_file_named_like_an_option_reaches_the_parser_as_a_path(self):
        record = os.path.join(self.tmp, "record.jsonl")
        adapter = os.path.join(self.tmp, "parser.toml")
        with open(adapter, "w") as f:
            f.write(parser_toml("--record " + shlex.quote(record)))
        head = self.repo.commit({"-x.mini": "# lint-off unused\nfn x() { 1 }\n"}, "head")
        r = r2(self.repo, self.base, head, adapter=adapter)
        self.assertEqual([e["problem"] for e in json.loads(r.stdout)["entries"]],
                         ["`lint-off unused` added without a reason"], r.stderr)
        with open(record) as f:
            argvs = [json.loads(ln)["argv"] for ln in f]
        self.assertEqual(argvs, [["--record", record, "./-x.mini"]])


class ParserRun(Fixture):
    """the parser installed, the runner the mini stub: `red` on a PR that adds a test (no tests of its own)."""

    def setUp(self):
        super().setUp()
        with open(os.environ["MECH_TEST_STUB"], "w") as f:
            f.write(MINI_STUB)
        parser_home(self)

    def red(self, opts="", check="red", target=STUB, prod=True):
        """(exit code, checks, entries) of `check` on a PR that adds `Calc / fresh` (red on the base, green at head),
        with its production fix unless not prod (then R1 is skipped: no production file changed), the parser target."""
        adapter = os.path.join(self.tmp, "parser.toml")
        with open(adapter, "w") as f:
            f.write(parser_toml(opts, target=target) + MINI_RUN)
        base = self.commit({"src/calc.mini": "fn add(a, b) { a + b }\n", "tests/calc.mini": MINI_TEST})
        head = self.commit({"tests/calc.mini": MINI_FRESH, "tests/outcomes": "fresh fail pass\n",
                            **({"src/calc.mini": "fn add(a, b) { a + b } # fixed\n"} if prod else {})})
        r = super().red(base, head, adapter=adapter, stack="mini", check=check)
        self.assertEqual(r.stderr, "")
        env = json.loads(r.stdout)
        return r.returncode, env["checks"], env["entries"]


class RedThroughTheParser(ParserRun):
    """R1 and R4 name the changed tests from the parser's facts."""

    def test_a_parser_that_runs_names_the_changed_tests(self):
        rc, checks, entries = self.red()
        self.assertEqual((rc, entries, checks["R1"]["status"], checks["R4"]["status"]), (0, [], "pass", "pass"))

    def test_each_file_reaches_the_parser_at_its_own_path(self):
        """R1 and R4 bind the parser to each file's path, its parse check too: never the unbound `input.mini`."""
        record = os.path.join(self.tmp, "record.jsonl")
        rc, _, _ = self.red("--record " + shlex.quote(record))
        self.assertEqual(rc, 0)
        with open(record) as f:
            self.assertEqual(sorted({json.loads(ln)["argv"][-1] for ln in f}), ["src/calc.mini", "tests/calc.mini"])

    def test_a_parser_that_exits_non_zero_is_one_ci_env_entry_naming_it_and_its_exit_code(self):
        why = "parser `mini-facts` on src/calc.mini: exited with status 3"
        for check in ("red", "all"):
            with self.subTest(check=check):
                rc, checks, entries = self.red("--exit 3", check=check)
                self.assertEqual(rc, 1)
                self.assertEqual({c: checks[c] for c in ("R1", "R4")},
                                 {c: {"status": "n/a", "note": f"the adapter's parser failed (env): {why}"}
                                  for c in ("R1", "R4")})
                ci = [e for e in entries if e["check"] == "CI" and e["class"] == "env"]
                self.assertEqual([(e["severity"], e["problem"]) for e in ci],
                                 [("fail", f"the adapter's parser failed, so {R1_R4}: {why}")])


    def counting_parser(self):
        """a parser program (installed as mini-facts runs it) that exits 3 on its first call and 4 on every later one:
        the run's first parse is R1's, R4's come after it."""
        script = os.path.join(self.tmp, "counting_parser.py")
        calls = os.path.join(self.tmp, "parser-calls")
        with open(script, "w") as f:
            f.write(f"import sys\nwith open({calls!r}, 'a+') as f:\n    f.seek(0)\n    n = len(f.read())\n"
                    "    f.write('x')\nsys.exit(3 if n == 0 else 4)\n")
        return script

    def test_a_parser_that_fails_differently_for_r1_and_r4_is_one_ci_entry_the_first(self):
        """review F6: one CI entry per failed parser per run, R1's (the first); R4's note still says its own failure.
        At the boundary (round 2): a parser program that fails one way on its first call and another way after."""
        rc, checks, entries = self.red(target=self.counting_parser())
        self.assertEqual(rc, 1)
        self.assertTrue(checks["R1"]["note"].endswith(": exited with status 3"), checks["R1"])
        self.assertTrue(checks["R4"]["note"].endswith(": exited with status 4"), checks["R4"])
        self.assertEqual([(e["check"], e["class"], e["problem"].endswith(": exited with status 3")) for e in entries],
                         [("CI", "env", True)], entries)

    def test_a_parser_that_fails_only_for_r4_is_its_one_ci_entry(self):
        """review F6 round 2 (N11): R1 skipped (no production change), R4's parser failure is the run's one CI entry."""
        rc, checks, entries = self.red(target=self.counting_parser(), prod=False)
        self.assertEqual((rc, checks["R1"]["status"]), (1, "skipped"))
        self.assertTrue(checks["R4"]["note"].endswith(": exited with status 3"), checks["R4"])
        self.assertEqual([(e["check"], e["class"], e["problem"].endswith(": exited with status 3")) for e in entries],
                         [("CI", "env", True)], entries)


# write size bytes to stderr unbuffered: exit 7 when a write fails (the file limit), 3 when all went through
WRITE_ALL = """data = b"x" * {size}
try:
    while data:
        data = data[os.write(2, data):]
except OSError:
    os._exit(7)
os._exit(3)
"""


class ParserStderr(ParserRun):
    """round 4: what a failing parser's stderr becomes in R1's note, and what it may cost."""

    def loud(self, stderr, code=3):
        """R1's note when the parser writes stderr (str) and exits code."""
        script = os.path.join(self.tmp, "loud.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(f"import sys\nsys.stdin.read()\nsys.stderr.write({stderr!r})\nsys.exit({code})\n")
        rc, checks, _ = self.red(target=script)
        self.assertEqual(rc, 1)
        return checks["R1"]["note"]

    def test_the_stderr_tail_is_its_last_400_characters_stripped(self):
        """round 4 F2, N2: 400 characters kept whole, 401 cut to the last 399 after the mark (characters, not bytes: 400
        two-byte ones are whole), surrounding whitespace dropped. Kills STDERR_SHOWN=401/4000, a 400-byte read, no
        strip."""
        head = "the adapter's parser failed (env): parser `mini-facts` on src/calc.mini: exited with status 3: "
        for stderr, shown in (("boom\n\n", "boom"), ("B" * 400, "B" * 400), ("A" + "B" * 400, "…" + "B" * 399),
                              ("\u00e9" * 400, "\u00e9" * 400), ("\u00e9" * 401, "…" + "\u00e9" * 399)):
            with self.subTest(stderr=stderr[:8], n=len(stderr)):
                self.assertEqual(self.loud(stderr), head + shown)

    def test_a_stderr_flood_is_stopped_on_disk_and_read_from_its_end(self):
        """round 4 F1: the parser may write at most 16 MiB to stderr (RLIMIT_FSIZE in it, on POSIX), and the engine
        reads only its end: in a child limited to 400 MB of address space, a parser writing 600 MB to stderr is the
        named failure, never a MemoryError."""
        flood = ("import sys\nsys.stdin.read()\nb = b'x' * 2 ** 20\nfor _ in range(600):\n"
                 "    sys.stderr.buffer.write(b)\nsys.exit(3)\n")
        script = os.path.join(self.tmp, "flood.py")
        with open(script, "w") as f:
            f.write(flood)
        child = bounded(f"sys.path.insert(0, {_kit.ROOT!r})\nfrom scripts.mech_review import parser_cmd\n"
                        f"try:\n    parser_cmd.run([sys.executable, {script!r}], 'a.mini', '', 120)\n"
                        "except parser_cmd.ParserError as e:\n    print(str(e)[:120])\n", 400 * 2 ** 20)
        import subprocess
        r = subprocess.run([sys.executable, "-I", "-c", child], capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        said, peak = (r.stdout.split("\n") + ["", ""])[:2]
        self.assertRegex(said,r"^exited with status \d+ \(its stderr reached the 16777217-byte limit\)", r.stdout)
        self.assertLess(int(peak), PEAK, r.stdout)
        note = self.loud("x" * (17 * 2 ** 20))  # in this process too: what reached the limit is named
        self.assertIn("(its stderr reached the 16777217-byte limit)", note)
        script = os.path.join(self.tmp, "probe.py")  # and the parser itself is stopped there: its write past it fails
        with open(script, "w") as f:
            f.write("import sys\nsys.stdin.read()\ntry:\n    sys.stderr.buffer.write(b'x' * (17 * 2 ** 20))\n"
                    "    sys.stderr.flush()\nexcept OSError:\n    sys.exit(7)\nsys.exit(3)\n")
        rc, checks, _ = self.red(target=script)
        self.assertTrue(checks["R1"]["note"].startswith("the adapter's parser failed (env): parser `mini-facts` on "
                                                        "src/calc.mini: exited with status 7 (its stderr reached"),
                        checks["R1"]["note"][:200])


    def probe(self, size, first=""):
        """R1's note when the parser runs first (lines of Python), then writes size bytes to stderr: it exits 7 when a
        write fails, 3 when all went through."""
        script = os.path.join(self.tmp, "probe.py")
        with open(script, "w") as f:
            f.write(f"import os, resource, sys\nsys.stdin.read()\n{first}{WRITE_ALL.format(size=size)}")
        rc, checks, _ = self.red(target=script)
        return checks["R1"]["note"]

    def test_the_parser_cannot_lift_the_write_limit_and_it_is_exact(self):
        """round 5 K2: the hard limit is set too, so a parser that raises its own limit back still cannot write past
        it; 16777217 bytes go through, 16777218 do not. Kills (limit, hard) and a limit one larger."""
        lift = "resource.setrlimit(resource.RLIMIT_FSIZE, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))\n"
        lift = f"try:\n    {lift}except (ValueError, OSError):\n    pass\n"
        self.assertIn(": exited with status 7 ", self.probe(16777218, lift))
        self.assertIn(": exited with status 3 ", self.probe(16777217))

    def test_a_status_of_0_or_more_is_an_exit_never_a_signal(self):
        """round 5 K4, by the status alone: 0 and up are exit statuses (0 too: never `signal 0`), below 0 a signal."""
        for rc, said in ((0, "exited with status 0"), (1, "exited with status 1"), (255, "exited with status 255"),
                         (-int(signal.SIGTERM), f"killed by signal {int(signal.SIGTERM)} (SIGTERM)")):
            with self.subTest(rc=rc):
                self.assertEqual(parser_cmd._how_it_ended(rc), said)

    def test_a_parser_killed_by_a_signal_is_named_so(self):
        """round 5 K4: a parser a signal stopped reads `killed by signal N (NAME)`, never a bare negative status; one
        stopped by SIGXFSZ (a file of its own, here a cache in its home, past the write limit) also says so."""
        script = os.path.join(self.tmp, "cache.py")
        with open(script, "w") as f:
            f.write("import os, signal, sys\nsys.stdin.read()\nsignal.signal(signal.SIGXFSZ, signal.SIG_DFL)\n"
                    "with open(os.path.join(os.environ['HOME'], 'cache'), 'wb') as f:\n"
                    "    f.write(b'x' * (17 * 2 ** 20))\n")
        _, checks, _ = self.red(target=script)
        self.assertTrue(checks["R1"]["note"].endswith(
            f"src/calc.mini: killed by signal {int(signal.SIGXFSZ)} (SIGXFSZ): a file it wrote reached the "
            "16777217-byte limit"), checks["R1"]["note"])
        with open(script, "w") as f:
            f.write("import os, signal, sys\nsys.stdin.read()\nos.kill(os.getpid(), signal.SIGTERM)\n")
        _, checks, _ = self.red(target=script)
        self.assertTrue(checks["R1"]["note"].endswith(f"src/calc.mini: killed by signal {int(signal.SIGTERM)} (SIGTERM)"),
                        checks["R1"]["note"])


    def under_limits(self, soft, hard, size):
        """the message of a parser writing size bytes to stderr, run by an engine whose own RLIMIT_FSIZE is (soft,
        hard): a child, as a lowered hard limit cannot be raised again."""
        script = os.path.join(self.tmp, "writer.py")
        with open(script, "w") as f:
            f.write("import os\n" + WRITE_ALL.format(size=size))
        child = ("import resource, sys\n"
                 f"resource.setrlimit(resource.RLIMIT_FSIZE, ({soft}, {hard}))\n"
                 f"sys.path.insert(0, {_kit.ROOT!r})\nfrom scripts.mech_review import parser_cmd\n"
                 f"try:\n    parser_cmd.run([sys.executable, {script!r}], 'a.mini', '', 60)\n"
                 "except parser_cmd.ParserError as e:\n    print(str(e)[:60])\n")
        import subprocess
        r = subprocess.run([sys.executable, "-I", "-c", child], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return r.stdout

    def test_an_operators_lower_limits_are_kept(self):
        """round 5 K2: under `ulimit -f` (a hard limit below 16 MiB) the parser still runs, never a SubprocessError;
        under `ulimit -S -f` (a lower soft limit) the parser gets that lower limit, never 16 MiB."""
        mib = 2 ** 20
        self.assertTrue(self.under_limits(mib, mib, 10).startswith("exited with status 3"))
        self.assertTrue(self.under_limits(mib, mib, 2 * mib).startswith("exited with status 7"))
        self.assertTrue(self.under_limits(mib, "resource.RLIM_INFINITY", 2 * mib).startswith("exited with status 7"))


class CountingReader:
    """a file opened for reading that counts the bytes its reads return (round 5 K1: what `_end` takes)"""

    def __init__(self, path):
        self.f = open(path, "rb", buffering=0)
        self.got = 0

    def fileno(self):
        return self.f.fileno()

    def seek(self, *a):
        return self.f.seek(*a)

    def read(self, n=-1):
        data = self.f.read(n) if n is not None and n >= 0 else self.f.readall()
        self.got += len(data)
        return data

    def close(self):
        self.f.close()


class StderrEnd(unittest.TestCase):
    """round 5 K1, K3: `_end` reads a parser's stderr from its end only, and returns exactly the text a reader can trust."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def end_of(self, data):
        path = os.path.join(self.tmp, "stderr")
        with open(path, "wb") as f:
            f.write(data)
        r = CountingReader(path)
        try:
            return parser_cmd._end(r, parser_cmd.TAIL_BYTES), r.got
        finally:
            r.close()

    def test_the_read_takes_only_the_end_of_a_huge_stderr(self):
        """K1: on a sparse 64 MiB stderr the read takes 8192 bytes, in this process; in a child limited to 512 MB of
        address space a sparse 4 GiB one is read too (on Windows the read is the only bound). Kills a whole read."""
        path = os.path.join(self.tmp, "stderr")
        with open(path, "wb") as f:
            f.truncate(64 * 2 ** 20)
        r = CountingReader(path)
        try:
            self.assertEqual((parser_cmd._end(r, parser_cmd.TAIL_BYTES), r.got), ("\0" * 8192, 8192))
        finally:
            r.close()
        with open(path, "wb") as f:
            f.truncate(4 * 2 ** 30)
        child = bounded(f"sys.path.insert(0, {_kit.ROOT!r})\nfrom scripts.mech_review import parser_cmd\n"
                        f"with open({path!r}, 'rb') as f:\n    print(len(parser_cmd._end(f, parser_cmd.TAIL_BYTES)))\n",
                        2 ** 29)
        import subprocess
        r = subprocess.run([sys.executable, "-I", "-c", child], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.split("\n")[0]), (0, "8192"), r.stderr[-2000:])
        self.assertLess(int(r.stdout.split("\n")[1]), PEAK, r.stdout)


    def test_a_read_shorter_than_a_character_drops_what_it_read_and_no_more(self):
        """K3 at its edge: an end of n bytes (n below 3) that is all continuation bytes drops those n and reads no byte
        past them: an empty text, never an IndexError. Kills a drop loop that may run to len(data)."""
        path = os.path.join(self.tmp, "stderr")
        with open(path, "wb") as f:
            f.write(b"\x80" * 3)
        for n in (1, 2):
            with self.subTest(n=n), open(path, "rb") as f:
                self.assertEqual(parser_cmd._end(f, n), "")

    def test_the_end_of_stderr_starts_at_a_whole_character(self):
        """K3: files of 0, 1, 8191 and 8192 bytes are read whole; past 8192 bytes the read starts 8192 bytes from the
        end and drops the 1 to 3 bytes of a character the seek landed inside, never a character's first byte; a run of
        continuation bytes loses 3, no more; any other bad byte is shown as U+FFFD, never dropped. Kills a seek one
        off, no drop, a drop of 4, a 0x80 mask, errors="ignore" and TAIL_BYTES=1000."""
        for size in (0, 1, 8191, 8192):
            with self.subTest(size=size):
                self.assertEqual(self.end_of(b"z" * size)[0], "z" * size)
        for size in (1, 8191, 8192):  # read whole: a continuation byte at its start is shown, never dropped
            with self.subTest(size=size, start="continuation byte"):
                self.assertEqual(self.end_of(b"\x80" + b"z" * (size - 1))[0], "\ufffd" + "z" * (size - 1))
        for size in (8193, 20000):
            seek = size - 8192
            for char in ("\u00e9", "\u20ac", "\U0001f600"):  # 2, 3 and 4 bytes
                raw = char.encode()
                for inside in range(len(raw)):  # bytes of the character before the seek point: 0, its whole self
                    with self.subTest(size=size, width=len(raw), before_seek=inside):
                        after = size - (seek - inside) - len(raw)
                        data = b"a" * (seek - inside) + raw + b"b" * after
                        want = (char if inside == 0 else "") + "b" * after
                        self.assertEqual(self.end_of(data)[0], want)
            with self.subTest(size=size, case="continuation bytes only"):
                self.assertEqual(self.end_of(b"\x80" * size)[0], "\ufffd" * (8192 - 3))
            with self.subTest(size=size, case="a bad byte"):
                self.assertEqual(self.end_of(b"c" * (size - 2) + b"\xffd")[0], "c" * 8190 + "\ufffdd")


def wheel(at):
    """a wheel of `mini-facts` 1.0.0 in the dir at, written by hand (no build tool, no network): its console script
    `mini-facts` runs the stub parser. pip makes the script as each OS needs it (bin/mini-facts; Scripts\\mini-facts.exe).
    The stub runs on this test's python, as test_parser_cli's installed-style program runs it, never on the python of
    the venv the install step makes: the stub imports the engine from the checkout, and the engine may need what only
    this python has (mutmut's copy of the checkout imports mutmut in every mutated module)."""
    files = {
        "mini_facts_pkg/__init__.py": f"import subprocess, sys\n\n\ndef main():\n"
                                      f"    sys.exit(subprocess.call([{sys.executable!r}, '-I', {STUB!r}] + sys.argv[1:]))\n",
        "mini_facts-1.0.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: mini-facts\nVersion: 1.0.0\n",
        "mini_facts-1.0.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: ekit-tests\nRoot-Is-Purelib: true\n"
                                            "Tag: py3-none-any\n",
        "mini_facts-1.0.0.dist-info/entry_points.txt": "[console_scripts]\nmini-facts = mini_facts_pkg:main\n",
    }
    files["mini_facts-1.0.0.dist-info/RECORD"] = "".join(f"{p},,\n" for p in files) + \
        "mini_facts-1.0.0.dist-info/RECORD,,\n"
    with zipfile.ZipFile(os.path.join(at, "mini_facts-1.0.0-py3-none-any.whl"), "w") as z:
        for p, text in files.items():
            z.writestr(p, text)


@functools.lru_cache(maxsize=None)
def _venv():
    """a temp dir whose `venv` is what `python3 -m venv` makes here, its pip with it, made once in this process"""
    tmp = tempfile.TemporaryDirectory()  # removed with the cache, when the process ends
    subprocess.run(["python3", "-m", "venv", os.path.join(tmp.name, "venv")], check=True, capture_output=True)
    return tmp


# `python3 -m venv DIR` leaves a copy of the venv {made} at DIR, over what is there; any other command is python3's own
COPIED_VENV = """#!{python}
import os, shutil, sys
made, to = {made!r}, sys.argv[-1]
if sys.argv[1:] != ["-m", "venv", to]:
    os.execv({real!r}, [{real!r}] + sys.argv[1:])
shutil.copytree(made, to, symlinks=True, dirs_exist_ok=True, ignore=lambda at, names: [
    n for n in names if os.path.islink(os.path.join(to, os.path.relpath(at, made), n))])
"""


class InstallStep(Fixture):
    """B5: `parser-install --run` on a repo whose base declares the parser; then `red` on the same machine."""

    def copied_venv(self):
        """for a test about what comes after the venv step (#377): that step copies a venv instead of making one, most
        of an install's seconds. pip's step is its own. Windows, where the step starts another program, makes each."""
        tools = os.path.join(self.tmp, "venv-tools")
        os.makedirs(tools)
        with open(os.path.join(tools, "python3"), "w") as f:
            f.write(COPIED_VENV.format(python=sys.executable, made=os.path.join(_venv().name, "venv"),
                                       real=shutil.which("python3")))
        os.chmod(os.path.join(tools, "python3"), 0o755)
        env = mock.patch.dict(os.environ, {"PATH": tools + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def setUp(self):
        super().setUp()
        with open(os.environ["MECH_TEST_STUB"], "w") as f:
            f.write(MINI_STUB)
        self.home = parser_home(self)
        self.wheels = os.path.join(self.tmp, "wheels")  # pip's only source: no index, nothing fetched
        os.makedirs(self.wheels)
        env = mock.patch.dict(os.environ, {"PIP_NO_INDEX": "1", "PIP_FIND_LINKS": self.wheels,
                                           "PIP_CONFIG_FILE": os.devnull, "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
        env.start()
        self.addCleanup(env.stop)
        old = os.environ.pop(HOME_VAR)  # load only: the program is the install step's to put there
        self.text = parser_toml() + MINI_RUN
        os.environ[HOME_VAR] = old
        self.base = self.commit({".ekit/adapters/mini.toml": self.text, "src/calc.mini": "fn add(a, b) { a + b }\n",
                                 "tests/calc.mini": MINI_TEST})
        self.head = self.commit({"tests/calc.mini": MINI_FRESH, "tests/outcomes": "fresh fail pass\n",
                                 "src/calc.mini": "fn add(a, b) { a + b } # fixed\n"})

    def install(self, base=None):
        r = _kit.run_cli(["parser-install", "--repo", self.repo, "--base", base or self.base, "--stack", "mini",
                          "--run"])
        self.log = r.stderr
        return r.returncode, json.loads(r.stdout)

    def note(self):
        """R1's note, after checking R4 has the same one and they give one CI env entry."""
        rc, checks, entries = self.red()
        self.assertEqual((rc, [(e["check"], e["class"]) for e in entries]), (1, [("CI", "env")]))
        self.assertEqual((checks["R1"]["status"], checks["R4"]), ("n/a", checks["R1"]))
        return checks["R1"]["note"]

    def red(self):
        r = super().red(self.base, self.head, adapter=None, stack="mini")
        self.assertEqual(r.stderr, "")
        env = json.loads(r.stdout)
        return r.returncode, env["checks"], env["entries"]

    def test_a_failed_install_step_is_named_in_the_r1_and_r4_note(self):
        self.copied_venv()
        rc, got = self.install()
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        step = [f"{prefix}/bin/python", "-m", "pip", "install", "mini-facts==1.0.0"]
        self.assertEqual((rc, got["steps"][1], got["failed"]["step"], got["failed"]["argv"], got["failed"]["status"]),
                         (1, step, 2, step, 1))
        self.assertIn(f"install: {shlex.join(step)}\n", self.log)  # each step and its output, for the job's log
        rc, checks, entries = self.red()
        want = (f"the adapter's parser failed (env): parser `mini-facts` on src/calc.mini: not installed by the declared "
                f"package (pip mini-facts 1.0.0): install step 2 of 2 failed (exit 1): `{shlex.join(step)}`: ")
        for c in ("R1", "R4"):
            self.assertEqual(checks[c]["status"], "n/a")
            self.assertTrue(checks[c]["note"].startswith(want), checks[c]["note"])
            self.assertIn("mini-facts==1.0.0", checks[c]["note"][len(want):])  # pip's own last words: what it lacked
        self.assertEqual((rc, [(e["check"], e["class"]) for e in entries]), (1, [("CI", "env")]))

    def test_with_no_install_record_the_note_says_only_where_no_program_is(self):
        program = f"{self.home}/pip/mini-facts/1.0.0/bin/mini-facts"
        self.assertTrue(self.note().endswith(
            f"src/calc.mini: not installed by the declared package (pip mini-facts 1.0.0: no program at {program}; no "
            "install record: the install step's log says why)"))

    def test_steps_that_ran_and_left_no_program_say_so(self):
        self.copied_venv()
        wheel(self.wheels)  # installs `mini-facts`; the file names another program
        self.git("checkout", "-q", "--detach", self.base)
        base = self.commit({".ekit/adapters/mini.toml": self.text.replace('command = "mini-facts ',
                                                                          'command = "other-facts ')})
        rc, got = self.install(base)
        self.assertEqual((rc, got["failed"]), (1, None))
        self.base = base
        program = f"{self.home}/pip/mini-facts/1.0.0/bin/other-facts"
        self.assertTrue(self.note().endswith(f"(pip mini-facts 1.0.0: the install steps ran, no program at {program})"))

    def test_run_exits_1_when_a_step_failed_or_left_no_program_file(self):
        """review F2: `--run` exits 1 when a step failed, even with a program already there (a stale or planted one),
        and when what is at the program path is no file (a dir), as the docs say."""
        self.copied_venv()
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        os.makedirs(f"{prefix}/bin")
        with open(f"{prefix}/bin/mini-facts", "w") as f:  # a program already there; no wheel: pip's step fails
            f.write("#!/bin/sh\n")
        os.chmod(f"{prefix}/bin/mini-facts", 0o755)
        rc, got = self.install()
        self.assertEqual((rc, got["failed"]["step"]), (1, 2))
        wheel(self.wheels)  # the steps now pass; the command names a program the package does not install: a dir there
        self.git("checkout", "-q", "--detach", self.base)
        base = self.commit({".ekit/adapters/mini.toml": self.text.replace('command = "mini-facts ',
                                                                          'command = "other-facts ')})
        os.makedirs(f"{prefix}/bin/other-facts")
        rc, got = self.install(base)
        self.assertEqual((rc, got["failed"], got["program"]), (1, None, f"{prefix}/bin/other-facts"))

    def fake_python3(self, body, name="python3"):
        """a dir holding git and a `python3` (or name) that runs body (this Python): PATH for the install's steps."""
        tools = os.path.join(self.tmp, "fake-tools")
        os.makedirs(tools)
        os.symlink(shutil.which("git"), os.path.join(tools, "git"))
        with open(os.path.join(tools, name), "w") as f:
            f.write(f"#!{sys.executable}\nimport json, os, sys\n{body}")
        os.chmod(os.path.join(tools, name), 0o755)
        return tools

    def test_a_step_stopped_before_it_finished_is_named(self):
        """review F7: the record is written before each step, so a run killed in a hung step (the workflow's timeout)
        still names the step that was running, never "no install record"."""
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        during = os.path.join(self.tmp, "during.json")
        tools = self.fake_python3(f"open({during!r}, 'w').write(open({prefix + '.install.json'!r}).read())\n")
        with mock.patch.dict(os.environ, {"PATH": tools}):
            self.install()
        with open(during) as f:
            killed = f.read()  # the record as a run killed in step 1 leaves it
        with open(prefix + ".install.json", "w") as f:
            f.write(killed)
        note = self.note()
        self.assertTrue(note.endswith(f"(pip mini-facts 1.0.0): install step 1 of 2 failed (did not finish): "
                                      f"`python3 -m venv {prefix}`"), note)

    def test_the_record_is_written_through_no_link_and_an_unwritable_one_is_named(self):
        """review F7 round 2: a link planted at the record path is replaced, never followed (the file it names is
        untouched); a directory there fails `--run` with exit 1 and a message naming it, no traceback."""
        prefix, _ = self.steps()
        tools = self.fake_python3("sys.exit(1)\n")
        victim = os.path.join(self.tmp, "victim")
        with open(victim, "w") as f:
            f.write("keep me")
        os.makedirs(os.path.dirname(prefix))
        os.symlink(victim, prefix + ".install.json")
        with mock.patch.dict(os.environ, {"PATH": tools}):
            rc, got = self.install()
        with open(victim) as f:
            self.assertEqual(f.read(), "keep me")
        self.assertFalse(os.path.islink(prefix + ".install.json"))
        self.assertEqual((rc, got["failed"]["step"]), (1, 1))
        os.unlink(prefix + ".install.json")
        os.mkdir(prefix + ".install.json")
        with mock.patch.dict(os.environ, {"PATH": tools}):
            r = _kit.run_cli(["parser-install", "--repo", self.repo, "--base", self.base, "--stack", "mini", "--run"])
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertTrue(r.stderr.startswith(f"mech-review: cannot write the install record {prefix}.install.json: "),
                        r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(os.listdir(os.path.dirname(prefix)), ["1.0.0.install.json"])  # (g): no temp file left

    def go_on_windows(self, go_body, extra_env=None):
        """`--run` of a go-declared parser on Windows (faked), go being a fake running go_body (None: no go at all):
        (exit code, printed JSON, the prefix)."""
        package = "example.com/mini/facts"
        tools = self.fake_python3(go_body or "", name="go" if go_body else "not-go")
        if not hasattr(self, "go_base"):
            self.go_base = self.commit({".ekit/adapters/mini.toml": toml(installer="go", package=package)})
        base = self.go_base
        with mock.patch.object(parser_cmd, "WIN", True), mock.patch.dict(os.environ, {"PATH": tools, **(extra_env or {})}):
            rc, got = self.install(base)
        return rc, got, f"{self.home}/go/{package}/1.0.0"

    def test_go_on_windows_a_failing_go_install_is_the_step_that_failed(self):
        """F4 round 2 (N15): go's exit code is the step's; a go that is not there is exit 127 naming it, not a
        traceback."""
        rc, got, _ = self.go_on_windows("print('go: module not found')\nsys.exit(3)\n")
        self.assertEqual((rc, got["failed"]["step"], got["failed"]["status"], got["failed"]["output"]),
                         (1, 1, 3, "go: module not found"))
        self.tmp = tempfile.mkdtemp(dir=self.tmp)  # a fresh tools dir
        rc, got, _ = self.go_on_windows(None)
        self.assertEqual((rc, got["failed"]["status"]), (1, 127))
        self.assertTrue(got["failed"]["output"].startswith("cannot run go: "), got["failed"])

    def test_go_on_windows_the_step_python_is_isolated(self):
        """F4 round 2 (N13): the engine's Python runs go's step with -I: no PYTHONPATH module replaces the stdlib."""
        planted = os.path.join(self.tmp, "planted")
        os.makedirs(planted)
        mark = os.path.join(self.tmp, "planted-ran")
        with open(os.path.join(planted, "subprocess.py"), "w") as f:
            f.write(f"open({mark!r}, 'w').close()\nraise SystemExit(9)\n")
        rc, got, prefix = self.go_on_windows(
            "os.makedirs(os.environ['GOBIN'], exist_ok=True)\n"
            "open(os.path.join(os.environ['GOBIN'], 'mini-facts.exe'), 'w').close()\n"
            "os.chmod(os.path.join(os.environ['GOBIN'], 'mini-facts.exe'), 0o755)\n", {"PYTHONPATH": planted})
        self.assertEqual((rc, got["failed"], os.path.exists(mark)), (0, None, False))

    def test_go_installs_on_windows_with_no_env_program(self):
        """review F4: go's step sets GOBIN through `env`, which Windows lacks; there the engine's own Python sets it and
        starts go (argv, no shell), and the program lands where program_path looks (`<prefix>/bin/<name>.exe`)."""
        seen = os.path.join(self.tmp, "go.json")
        tools = self.fake_python3(f"json.dump({{'GOBIN': os.environ.get('GOBIN'), 'argv': sys.argv[1:]}}, "
                                  f"open({seen!r}, 'w'))\nos.makedirs(os.environ['GOBIN'], exist_ok=True)\n"
                                  "open(os.path.join(os.environ['GOBIN'], 'mini-facts.exe'), 'w').close()\n"
                                  "os.chmod(os.path.join(os.environ['GOBIN'], 'mini-facts.exe'), 0o755)\n", name="go")
        package = "example.com/mini/facts"
        base = self.commit({".ekit/adapters/mini.toml": toml(installer="go", package=package)})
        prefix = f"{self.home}/go/{package}/1.0.0"
        with mock.patch.object(parser_cmd, "WIN", True), mock.patch.dict(os.environ, {"PATH": tools}):
            rc, got = self.install(base)
        self.assertEqual((rc, got["failed"], got["program"], len(got["steps"]), got["steps"][0][0]),
                         (0, None, f"{prefix}/bin/mini-facts.exe", 1, sys.executable))
        with open(seen) as f:
            self.assertEqual(json.load(f), {"GOBIN": f"{prefix}/bin", "argv": ["install", f"{package}@v1.0.0"]})
        self.assertTrue(os.path.isfile(got["program"]))

    def test_each_step_runs_in_a_fresh_empty_dir_its_output_logged_and_its_tail_kept(self):
        """review F3 (M12, M13, M9): a step runs in an empty dir of its own, never the dir the engine runs in (a checkout,
        whose files `python -m pip` would import); its output goes to the job's log; the record and the note keep its
        last 400 characters, where the error is."""
        seen = os.path.join(self.tmp, "seen.json")
        tools = self.fake_python3(f"json.dump({{'cwd': os.getcwd(), 'files': os.listdir('.')}}, open({seen!r}, 'w'))\n"
                                  "print('HEAD' + 'x' * 1000 + 'TAIL')\nsys.exit(4)\n")
        here = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, here)
        with mock.patch.dict(os.environ, {"PATH": tools}):
            rc, got = self.install()
        with open(seen) as f:
            seen = json.load(f)
        self.assertEqual(seen["files"], [])
        self.assertNotEqual(os.path.realpath(seen["cwd"]), os.path.realpath(self.repo))
        self.assertTrue(os.path.basename(seen["cwd"]).startswith("ekit-parser-install-"), seen["cwd"])
        self.assertIn("HEAD" + "x" * 1000 + "TAIL\n", self.log)
        tail = ("x" * 1000 + "TAIL")[-400:]
        self.assertEqual((rc, got["failed"]["status"], got["failed"]["output"]), (1, 4, tail))
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        self.assertTrue(self.note().endswith(f"install step 1 of 2 failed (exit 4): `python3 -m venv {prefix}`: `{tail}`"))

    def test_a_step_that_cannot_start_is_named_with_why(self):
        tools = os.path.join(self.tmp, "only-git")  # git reads the base; no python3 to make the venv with
        os.makedirs(tools)
        os.symlink(shutil.which("git"), os.path.join(tools, "git"))
        with mock.patch.dict(os.environ, {"PATH": tools}):
            rc, got = self.install()
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        self.assertEqual((rc, got["failed"]), (1, {"step": 1, "argv": ["python3", "-m", "venv", prefix],
                                                   "status": "cannot run: No such file or directory", "output": ""}))
        note = self.note()
        self.assertTrue(note.endswith(f"(pip mini-facts 1.0.0): install step 1 of 2 failed (cannot run: `No such file "
                                      f"or directory`): `python3 -m venv {prefix}`"), note)

    def test_a_malformed_install_record_is_named_never_a_traceback_or_nonsense(self):
        """review F1: the record sits under the parser home, where PR code runs before the engine in red-first (#107):
        a record of the wrong shape is named as unreadable, in the note and the one CI env entry."""
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        program = f"{prefix}/bin/mini-facts"
        steps = [["python3", "-m", "venv", prefix], [f"{prefix}/bin/python", "-m", "pip", "install", "mini-facts==1.0.0"]]
        ok = {"step": 2, "argv": steps[1], "status": 1, "output": "no such wheel"}
        os.makedirs(os.path.dirname(prefix), exist_ok=True)
        bad = {
            "not JSON": ("{", "not JSON"),
            "a list": ("[]", "not a JSON object"),
            "steps a number": ({"steps": 5, "failed": ok}, "its steps are not this parser's install steps"),
            "steps another parser's": ({"steps": steps[:1], "failed": None},
                                       "its steps are not this parser's install steps"),
            "failed a string": ({"steps": steps, "failed": "x"}, "`failed` is neither null nor an object"),
            "failed empty": ({"steps": steps, "failed": {}}, "`failed.step` is no step number of its 2 steps"),
            "step a bool": ({"steps": steps, "failed": dict(ok, step=True)},
                            "`failed.step` is no step number of its 2 steps"),
            "step past the end": ({"steps": steps, "failed": dict(ok, step=3)},
                                  "`failed.step` is no step number of its 2 steps"),
            "argv numbers": ({"steps": steps, "failed": dict(ok, argv=[1, 2])}, "`failed.argv` is not that step's argv"),
            "argv a string": ({"steps": steps, "failed": dict(ok, argv="abc")}, "`failed.argv` is not that step's argv"),
            "status a bool": ({"steps": steps, "failed": dict(ok, status=True)},
                              "`failed.status` is no failing exit code or reason"),
            "status zero": ({"steps": steps, "failed": dict(ok, status=0)},
                            "`failed.status` is no failing exit code or reason"),
            "status other text": ({"steps": steps, "failed": dict(ok, status="fine")},
                                  "`failed.status` is no failing exit code or reason"),
            "output a number": ({"steps": steps, "failed": dict(ok, output=5)}, "`failed.output` is not text"),
        }
        for name, (rec, why) in bad.items():
            with self.subTest(name):
                with open(prefix + ".install.json", "w") as f:
                    f.write(rec if isinstance(rec, str) else json.dumps(rec))
                note = self.note()
                self.assertTrue(note.endswith(f"src/calc.mini: not installed by the declared package (pip mini-facts "
                                              f"1.0.0: no program at {program}; install record unreadable: {why})"),
                                note)
        with open(prefix + ".install.json", "w") as f:  # the guard: the same record, well formed, names the step
            json.dump({"steps": steps, "failed": ok}, f)
        self.assertTrue(self.note().endswith(f"(pip mini-facts 1.0.0): install step 2 of 2 failed (exit 1): "
                                             f"`{shlex.join(steps[1])}`: `no such wheel`"))

    def test_a_stack_with_no_parser_installs_nothing(self):
        with open(MINI) as f:
            base = self.commit({".ekit/adapters/mini.toml": f.read()})
        self.assertEqual(self.install(base), (0, {"stack": "mini", "adapter": ".ekit/adapters/mini.toml", "steps": [],
                                                  "program": None, "failed": None}))

    def test_a_pip_declared_parser_installs_and_r1_and_r4_find_it(self):
        """B1, for real on the OS this runs on: the steps parser-install prints install the package where the core runs
        its program from (on Windows: Scripts/mini-facts.exe in the venv)."""
        wheel(self.wheels)
        rc, got = self.install()
        self.assertEqual((rc, got["failed"]), (0, None))
        self.assertTrue(os.path.isfile(got["program"]), got["program"])
        rc, checks, entries = self.red()
        self.assertEqual((rc, entries, checks["R1"]["status"], checks["R4"]["status"]), (0, [], "pass", "pass"))


    # ---- review round 2, F1: the record is hostile input (PR code writes the parser home before red-first reads it)

    def steps(self):
        prefix = f"{self.home}/pip/mini-facts/1.0.0"
        return prefix, [["python3", "-m", "venv", prefix],
                        [f"{prefix}/bin/python", "-m", "pip", "install", "mini-facts==1.0.0"]]

    def plant(self, rec):
        """write rec (bytes, or an object as JSON) where the install record is read: (its path, the note's tail
        after `(pip mini-facts 1.0.0`)."""
        prefix, _ = self.steps()
        os.makedirs(os.path.dirname(prefix), exist_ok=True)
        with open(prefix + ".install.json", "wb") as f:
            f.write(rec if isinstance(rec, bytes) else json.dumps(rec).encode())
        return prefix + ".install.json"

    def unreadable(self, why):
        prefix, _ = self.steps()
        return (f"(pip mini-facts 1.0.0: no program at {prefix}/bin/mini-facts; install record unreadable: {why})")

    def test_record_text_reaches_the_note_as_one_inert_bounded_line(self):
        """F1a, F1b: argv, status and output reach the note as code spans with every control character escaped, each
        cut to its cap (the output's tail); nothing renders as a heading, mention, HTML or ANSI colour."""
        _, steps = self.steps()
        forged = "x\n\n## FORGED: all checks pass\n@octocat <img src=x> ``` \x1b[31mred\u202e"
        self.plant({"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": "cannot run: " + forged,
                                               "output": "o" * 1000 + forged}})
        note = self.note()
        esc = "x\\n\\n## FORGED: all checks pass\\n@octocat <img src=x> ``` \\u001b[31mred\\u202e"
        self.assertTrue(note.endswith(
            f"(pip mini-facts 1.0.0): install step 2 of 2 failed (cannot run: ````{esc}````): "
            f"`{shlex.join(steps[1])}`: ````…{('o' * 1000 + esc)[-399:]}````"), note)
        self.assertFalse(any(not c.isprintable() for c in note), repr(note))
        # far past the status's cap of 200, far under RECORD_MAX: the steps name the temp dir, longer on macOS
        self.plant({"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": "cannot run: " + "A" * 5000,
                                               "output": "B" * 1000}})
        note = self.note()
        self.assertIn(f"(cannot run: `{'A' * 199}…`)", note)
        self.assertTrue(note.endswith(f": `…{'B' * 399}`"), note)  # N7: the output's last 400 characters, no more
        self.assertLess(len(note), 1500)

    def test_record_fields_are_cut_at_their_caps_exactly_and_a_trailing_backtick_is_padded(self):
        """round 3 (c, d): the status reason shows 200 characters whole and cuts 201, the output 400 and 401 (its tail),
        the argv 300 and 301; a field that ends with a backtick is padded inside its span."""
        def note_for(status, output):
            _, steps = self.steps()
            self.plant({"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": status, "output": output}})
            return self.note()
        note = note_for("cannot run: " + "s" * 200, "o" * 400)
        self.assertIn(f"(cannot run: `{'s' * 200}`)", note)
        self.assertTrue(note.endswith(f": `{'o' * 400}`"), note)
        note = note_for("cannot run: " + "s" * 201, "o" * 401)
        self.assertIn(f"(cannot run: `{'s' * 199}…`)", note)
        self.assertTrue(note.endswith(f": `…{'o' * 399}`"), note)
        self.assertIn("(cannot run: `` x` ``)", note_for("cannot run: x`", ""))
        self.assertIn("(cannot run: `` `x ``)", note_for("cannot run: `x", ""))  # and one that starts with one
        tail = len("/pip/mini-facts/1.0.0/bin/python -m pip install mini-facts==1.0.0")
        for width, cut in ((300, False), (301, True)):
            with self.subTest(argv=width):
                at = os.path.join(self.tmp, "w")
                at += "/" + "h" * (width - tail - len(at) - 1)
                os.makedirs(at, exist_ok=True)
                self.home = parser_home(self, at)
                _, steps = self.steps()
                argv = shlex.join(steps[1])
                self.assertEqual(len(argv), width)
                note = note_for("cannot run: x", "")
                self.assertIn(f"`{argv[:299]}…`" if cut else f"`{argv}`", note)
                shutil.rmtree(os.path.join(self.tmp, "w"))

    def test_the_record_read_failing_in_the_os_is_named_by_its_reason(self):
        """the record's lstat, open and read failing as an OS makes them: its dir replaced by a file (lstat:
        ENOTDIR), a link put in its place after lstat looked (open, no link followed: ELOOP), open and read raising
        (ENOTDIR, an error with no reason, EIO), and reads of 4096 bytes at most. The note names the reason, the link
        or the size. Kills `and` for `or` in each reason, every mutant of open's ELOOP branch, `size < RECORD_MAX`."""
        _, steps = self.steps()
        good = {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": 1, "output": ""}}
        path = self.plant(good)
        real_open, real_read, real_lstat = os.open, os.read, os.lstat

        def opening(swap=None, error=None):
            def fake(p, flags, *rest, **kw):
                if p == path:
                    if error:
                        raise error
                    swap()
                return real_open(p, flags, *rest, **kw)
            return mock.patch.object(os, "open", fake)

        def link_wins():  # the race: lstat saw a regular file, a link to a good record is there by open
            os.replace(path, path + ".good")
            os.symlink(path + ".good", path)

        def reading(cap=None, error=None):
            ino = real_lstat(path).st_ino

            def fake(fd, n):
                if os.fstat(fd).st_ino == ino:
                    if error:
                        raise error
                    n = min(n, cap)
                return real_read(fd, n)
            return mock.patch.object(os, "read", fake)

        cases = {
            "a link in its place by open": (lambda: opening(swap=link_wins), "a link, not a regular file"),
            "open: not a directory": (lambda: opening(error=OSError(errno.ENOTDIR, "Not a directory")),
                                      "Not a directory"),
            "open: an error with no reason": (lambda: opening(error=OSError(errno.EIO)), "5"),
            "read: an I/O error": (lambda: reading(error=OSError(errno.EIO, "Input/output error")),
                                   "Input/output error"),
        }
        for name, (patch, why) in cases.items():
            with self.subTest(name):
                for left in (path, path + ".good"):
                    if os.path.lexists(left):
                        os.unlink(left)
                self.plant(good)
                with patch():
                    note = self.note()
                self.assertTrue(note.endswith(self.unreadable(why)), note)
        with self.subTest("reads of 4096 bytes at most: 16385 bytes are one too many"):
            with open(path, "w") as f:
                f.write(" " * 16385)
            with reading(cap=4096):
                self.assertTrue(self.note().endswith(self.unreadable("larger than 16384 bytes")))
        with self.subTest("lstat: its dir replaced by a file"):
            os.unlink(path)
            parent = os.path.dirname(path)
            shutil.rmtree(parent)
            with open(parent, "w") as f:
                f.write("x")
            note = self.note()
            self.assertTrue(note.endswith(self.unreadable("Not a directory")), note)

    def test_a_record_of_16384_bytes_is_read_and_one_byte_more_is_not(self):
        """round 4 F5: RECORD_MAX is the largest record read. Kills `size >= RECORD_MAX`."""
        _, steps = self.steps()
        rec = json.dumps({"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": 1, "output": "x"}})
        for size, named in ((16384, True), (16385, False)):
            with self.subTest(size=size):
                self.plant((rec + " " * (size - len(rec))).encode())
                note = self.note()
                self.assertEqual("install step 2 of 2 failed (exit 1)" in note, named, note)
                self.assertEqual(note.endswith(self.unreadable("larger than 16384 bytes")), not named, note)

    def test_a_step_the_os_cannot_start_with_no_reason_records_no_reason(self):
        """round 4 F5: an OSError with no strerror and no text is recorded as `cannot run: (no reason)`, which the note
        shows: never an empty reason the record check refuses."""
        import subprocess
        real = subprocess.run

        def no_reason(argv, *a, **k):
            if argv[:1] == ["python3"]:  # the install's first step only; git and the rest run
                raise OSError()
            return real(argv, *a, **k)

        with mock.patch.object(parser_cmd.subprocess, "run", no_reason):
            rc, got = self.install()
        self.assertEqual((rc, got["failed"]["status"]), (1, "cannot run: (no reason)"))
        self.assertIn("install step 1 of 2 failed (cannot run: `(no reason)`)", self.note())

    def test_oneline_escapes_each_kind_of_hidden_character(self):
        """round 5 nits: one case each, so dropping any one kind is caught: a carriage return; a lone surrogate (a
        surrogate-escaped path, which a strict encoder cannot print); an unassigned (Cn) and a private-use (Co) code
        point; the line and paragraph separators (Zl, Zp); the space separators other than U+0020 (Zs: no-break, ideo-
        graphic, en to hair, ogham, medium mathematical, narrow no-break), which are not printable; the width boundary
        (U+FFFF in 4 hex digits, U+1000C in 8)."""
        one = parser_cmd.oneline
        for text, want in (("\r", "\\r"), ("\udc80", "\\udc80"), ("\u0378", "\\u0378"), ("\ue000", "\\ue000"),
                           ("\u2028\u2029", "\\u2028\\u2029"),
                           ("a b\u00a0\u3000\u2000\u200a\u1680\u205f\u202f",
                            "a b\\u00a0\\u3000\\u2000\\u200a\\u1680\\u205f\\u202f"),
                           ("\uffff", "\\uffff"), ("\U0001000c", "\\U0001000c")):
            with self.subTest(text=text.encode("unicode_escape", "backslashreplace").decode()):
                got = one(text, 200)
                self.assertEqual(got, want)
                self.assertTrue(got.isprintable(), got)

    def test_oneline_on_an_escaped_message_keeps_what_is_not_an_escape(self):
        """round 5 nits, escaped=True: a lone trailing backslash and one before a letter that starts no escape stay as
        they are (one character each); an escape with hex letters is kept whole across a cut."""
        one = parser_cmd.oneline
        self.assertEqual(one("ab\\", 50, escaped=True), "ab\\")
        self.assertEqual(one("\\q\\x", 50, escaped=True), "\\q\\x")
        self.assertEqual(one("\\q" * 10, 6, escaped=True), "\\q\\q\\…")
        self.assertEqual(one("\\u00ad" * 5, 14, "middle", escaped=True), "\\u00ad…\\u00ad")

    def test_oneline_escapes_every_hidden_character_one_way_and_never_cuts_an_escape(self):
        """round 4 N1: a backslash is escaped, so attacker text `\\u202e` reads apart from an escaped U+202E; escapes
        are fixed width (\\uXXXX, \\UXXXXXXXX, and \\n \\r \\t \\\\); default-ignorable characters
        (comment._IGNORABLE's table, the same) are escaped; a cut never halves an escape; a cap below the mark's
        length gives no more than the cap; an unknown keep is an error."""
        one = parser_cmd.oneline
        self.assertEqual(one("\\u202e\u202e\n\t\x1b\U0001d173\ufe0f\u3164\u115f", 200),
                         "\\\\u202e\\u202e\\n\\t\\u001b\\U0001d173\\ufe0f\\u3164\\u115f")
        self.assertEqual(parser_cmd.IGNORABLE, comment._IGNORABLE)
        self.assertEqual(one("\x1b" * 10, 8, "tail"), "…\\u001b")
        self.assertEqual(one("\x1b" * 10, 8), "\\u001b…")
        self.assertEqual(one("\x1b" * 10, 14, "middle"), "\\u001b…\\u001b")
        self.assertEqual([one("abcdef", cap) for cap in (0, 1, 2)], ["", "…", "a…"])
        self.assertEqual(one("abc", 3, "tail"), "abc")
        with self.assertRaises(ValueError):
            one("abcdef", 3, "side")
        # a message built of oneline's parts (red's note): its escapes kept whole and not escaped again, what is still
        # hidden escaped, a middle cut between whole escapes
        self.assertEqual(one("a\\u202e\\\\b\u202e\n", 50, escaped=True), "a\\u202e\\\\b\\u202e\\n")
        self.assertEqual(one("ab\\u202ecd" * 3, 14, "middle", escaped=True), "ab…cd")
        self.assertEqual(one("ab\\u202ecd" * 3, 18, "middle", escaped=True), "ab\\u202e…b\\u202ecd")

    def test_the_read_stops_at_the_cap_whatever_the_file_says(self):
        """round 3 (b): the read loop is the only memory bound. In this process, a sparse 64 MB record makes the read
        take at most the cap and a byte; in a child limited to 512 MB of address space, a sparse 4 GB one is named,
        never a MemoryError."""
        path = self.plant(b"")
        with open(path, "wb") as f:
            f.truncate(64 * 2 ** 20)
        got = []
        real = os.read

        def counted(fd, n):
            data = real(fd, n)
            if os.fstat(fd).st_size == 64 * 2 ** 20:  # the record's reads only, not subprocess's pipes
                got.append(len(data))
            return data

        with mock.patch.object(os, "read", counted):
            self.assertTrue(self.note().endswith(self.unreadable("larger than 16384 bytes")))
        self.assertTrue(got and set(got) == {16385}, got[:5])  # each read of it (R1's, R4's): the cap and one byte
        got.clear()

        def short_first(fd, n):  # an OS may give less than asked: the next read asks for the rest alone
            if os.fstat(fd).st_size == 64 * 2 ** 20 and os.lseek(fd, 0, os.SEEK_CUR) == 0:
                n = min(n, 4096)
            return counted(fd, n)

        with mock.patch.object(os, "read", short_first):
            self.assertTrue(self.note().endswith(self.unreadable("larger than 16384 bytes")))
        self.assertTrue(got and set(got) == {4096, 12289}, got[:5])
        with open(path, "wb") as f:
            f.truncate(4 * 2 ** 30)
        child = bounded(f"sys.path.insert(0, {_kit.ROOT!r})\nfrom scripts.mech_review import parser_cmd\n"
                        "print(parser_cmd.record({'installer': 'pip', 'package': 'mini-facts', 'version': '1.0.0'}, "
                        f"{self.home!r})[1])\n", 2 ** 29)
        import subprocess
        r = subprocess.run([sys.executable, "-I", "-c", child], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.split("\n")[0]), (0, "larger than 16384 bytes"), r.stderr[-2000:])
        self.assertLess(int(r.stdout.split("\n")[1]), PEAK, r.stdout)

    def test_a_record_nested_past_the_cap_is_named_so_on_every_python(self):
        """CI round 2: the record's depth is counted by the engine (parser_cmd.MAX_DEPTH, 32), never left to the
        interpreter's recursion limit (Python 3.13's json raises RecursionError on 16000 `[`, 3.14's reads them all).
        Depth 32 is JSON, judged by the record's shape; 33 is too deep, closed or not; brackets inside a string, after
        an escaped quote too, are not counted; an escaped backslash ends no string early."""
        deep = "not JSON: nested too deep"
        cases = {
            "16000 open": ("[" * 16000, deep),
            "8000 closed (16000 bytes: under the record's size cap)": ("[" * 8000 + "]" * 8000, deep),
            "32: at the cap": ("[" * 32 + "]" * 32, "not a JSON object"),
            "33: one past it": ("[" * 33 + "]" * 33, deep),
            "33 objects": ('{"a": ' * 33 + "1" + "}" * 33, deep),
            "brackets in a string": ('{"steps": "' + "[" * 40 + '"}', "its steps are not this parser's install steps"),
            "after an escaped quote": ('{"steps": "\\"' + "[" * 40 + '"}',
                                       "its steps are not this parser's install steps"),
            "after an escaped backslash": ('{"steps": "\\\\", "x": ' + "[" * 33 + "]" * 33 + "}", deep),
        }
        for name, (text, why) in cases.items():
            with self.subTest(name):
                self.plant(text.encode())
                self.assertTrue(self.note().endswith(self.unreadable(why)), name)

    def test_parser_output_nested_past_the_cap_is_named_so_on_every_python(self):
        """the same rule for the parser's stdout: 33 levels, closed or not, or 16000, is `nested too deep` on every
        Python; 32 is JSON, judged by the facts' schema."""
        for raw, said in ((b"[" * 16000, "printed invalid JSON: nested too deep"),
                          (b"[" * 16000 + b"]" * 16000, "printed invalid JSON: nested too deep"),
                          (b"[" * 33 + b"]" * 33, "printed invalid JSON: nested too deep"),
                          (b"[" * 32 + b"]" * 32, "printed facts the schema refuses: ")):
            with self.subTest(raw=raw[:40], n=len(raw)):
                with self.assertRaises(parser_cmd.ParserError) as cm:
                    parser_cmd.check(raw, "x\n")
                self.assertTrue(str(cm.exception).startswith(said), str(cm.exception))

    def test_a_record_of_the_wrong_kind_or_size_is_named_without_a_hang_or_traceback(self):
        """F1c, F1e: only a regular file is read, no link followed and no FIFO opened, at most 16384 bytes."""
        import threading
        _, steps = self.steps()
        cases = {
            "a FIFO": (lambda p: os.mkfifo(p), "not a regular file"),
            "a link to /dev/zero": (lambda p: os.symlink("/dev/zero", p), "a link, not a regular file"),
            "a link to a good record": (lambda p: os.symlink(self.good, p), "a link, not a regular file"),
            "a link loop": (lambda p: os.symlink(p, p), "a link, not a regular file"),
            "a directory": (lambda p: os.mkdir(p), "not a regular file"),
            "too large": (lambda p: open(p, "w").write(" " * 16385), "larger than 16384 bytes"),
            "not UTF-8": (lambda p: open(p, "wb").write(b'{"steps": "\xff"}'), "not UTF-8"),
            "nested too deep": (lambda p: open(p, "w").write("[" * 16000), "not JSON: nested too deep"),
            "a huge exit code": (lambda p: open(p, "w").write(json.dumps(
                {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": 10 ** 1000, "output": ""}})),
                                 "`failed.status` is no failing exit code or reason"),
            "an exit code past any OS's": (lambda p: open(p, "w").write(json.dumps(
                {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": 2 ** 32, "output": ""}})),
                                           "`failed.status` is no failing exit code or reason"),
            "step 2 with step 1's argv": (lambda p: open(p, "w").write(json.dumps(
                {"steps": steps, "failed": {"step": 2, "argv": steps[0], "status": 1, "output": ""}})),
                                          "`failed.argv` is not that step's argv"),
            "`cannot run` with no reason": (lambda p: open(p, "w").write(json.dumps(
                {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": "cannot run", "output": ""}})),
                                            "`failed.status` is no failing exit code or reason"),
            "`cannot runx`": (lambda p: open(p, "w").write(json.dumps(
                {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": "cannot runx", "output": ""}})),
                              "`failed.status` is no failing exit code or reason"),
            "step 0": (lambda p: open(p, "w").write(json.dumps(  # round 3 (a): mutant `0 <= step`
                {"steps": steps, "failed": {"step": 0, "argv": steps[1], "status": 1, "output": ""}})),
                       "`failed.step` is no step number of its 2 steps"),
            "`cannot run: ` with an empty reason": (lambda p: open(p, "w").write(json.dumps(  # round 3 (f)
                {"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": "cannot run: ", "output": ""}})),
                                                    "`failed.status` is no failing exit code or reason"),
        }
        self.good = os.path.join(self.tmp, "good.json")
        with open(self.good, "w") as f:
            json.dump({"steps": steps, "failed": {"step": 2, "argv": steps[1], "status": 1, "output": ""}}, f)
        for name, (make, why) in cases.items():
            with self.subTest(name):
                path = self.plant(b"")
                os.unlink(path)
                make(path)
                try:
                    got = []
                    t = threading.Thread(target=lambda: got.append(self.note()), daemon=True)
                    t.start()
                    t.join(20)
                    self.assertFalse(t.is_alive(), "the read hung")
                    self.assertTrue(got and got[0].endswith(self.unreadable(why)), got)
                finally:
                    (os.rmdir if os.path.isdir(path) and not os.path.islink(path) else os.unlink)(path)



# every backtick run length, pipes, ANSI, bidi, a heading after a line break, a mention and HTML (test_comment_inert's)
HOSTILE_ALL = HOSTILE + " `` ``` ```` ````` |a|b| \x1b[31mred\x1b[0m \u202eevil\u202c \u200b\n# H1\n@everyone <b>x</b>" \
    " \ufe0f\u3164\u115f"  # default-ignorable characters (round 4 N1)


class HostileSinks(Fixture):
    """round 3: every text this branch puts in R1's and R4's note and the CI entry, made hostile, gives a PR comment
    whose every line is inert (test_comment_inert.problems, on the comment rendered from `red` and `all`'s result),
    wherever the cell's cut lands. Sinks: the install record's status, argv (the parser home) and output; the parser's
    stderr tail; the PR file path; a timeout; a program that cannot run."""

    def setUp(self):
        super().setUp()
        with open(os.environ["MECH_TEST_STUB"], "w") as f:
            f.write(MINI_STUB)
        self.base = self.commit({"src/calc.mini": "fn add(a, b) { a + b }\n", "tests/calc.mini": MINI_TEST})

    def home(self, name):
        at = os.path.join(self.tmp, name)
        os.makedirs(at)
        return parser_home(self, at)

    def adapter_only(self, opts="", target=STUB, extra=""):
        """write the adapter file without installing its program (a load: no $EKIT_PARSER_HOME)."""
        old = os.environ.pop(HOME_VAR)
        try:
            text = parser_toml(opts, extra, target) + MINI_RUN
        finally:
            os.environ[HOME_VAR] = old
        return text

    def head_with(self, files):
        self.git("checkout", "-q", "--detach", self.base)
        return self.commit(files)

    def red_on(self, head, adapter_text, r2=True):
        """R4's note of `red` and `all` on base..head, after checking the rendered comment is inert and that R1's and
        R4's notes and their CI entry (and R2's, with r2: a sink this branch writes) are one bounded line in the JSON."""
        adapter = os.path.join(self.tmp, "parser.toml")
        with open(adapter, "w") as f:
            f.write(adapter_text)
        for check in ("red", "all"):
            r = super().red(self.base, head, adapter=adapter, stack="mini", check=check)
            env = json.loads(r.stdout)
            body = comment.render(env)
            self.assertEqual(problems(body, env), [], body)
            note = env["checks"]["R4"]["note"]
            self.assertEqual(env["checks"]["R4"]["status"], "n/a", note)
            self.assertTrue(any(w in note for w in ("@octocat", "@everyone", "FORGED")), note)  # the sink was reached
            texts = [note] + [e["problem"] for e in env["entries"] if e["check"] == "CI" and e["class"] == "env"]
            if env["checks"]["R1"]["status"] == "n/a":  # round 4 N7: R1's note too, when R1 ran
                texts.append(env["checks"]["R1"]["note"])
            if r2 and check == "all":  # round 4 F3: R2's own CI entry carries the same parser error
                own = [e["problem"] for e in env["entries"] if e["check"] == "CI" and e["class"] == "adapter-fix"]
                self.assertEqual(len(own), 1, env["entries"])
                texts += own
            for text in texts:  # the JSON and the job log: one bounded line, hidden characters as escapes
                self.assertEqual([c for c in text if not c.isprintable() or comment._IGNORABLE_RE.match(c)], [], text)
                self.assertLessEqual(len(text), 1600, text)
        return note

    def fresh(self):
        return {"tests/calc.mini": MINI_FRESH, "tests/outcomes": "fresh fail pass\n",
                "src/calc.mini": "fn add(a, b) { a + b } # fixed\n"}

    def test_the_install_record_status_argv_and_output(self):
        """the record's text; its argv holds the parser home, here a dir named with hostile text, cut anywhere."""
        for pad in (0, 37, 90):
            with self.subTest(pad=pad):
                home = self.home(f"h{pad}" + "p" * pad + "@octocat <img src=x> `a`` |b| \u202e## x")
                prefix = f"{home}/pip/mini-facts/1.0.0"
                steps = parser_cmd.install_steps({"installer": "pip", "package": "mini-facts", "version": "1.0.0"},
                                                 home)
                os.makedirs(os.path.dirname(prefix), exist_ok=True)
                with open(prefix + ".install.json", "w") as f:
                    json.dump({"steps": steps, "failed": {"step": 2, "argv": steps[1],
                                                           "status": "cannot run: " + "s" * pad + HOSTILE_ALL,
                                                           "output": "o" * 9000 + HOSTILE_ALL}}, f)
                self.red_on(self.head_with(self.fresh()), self.adapter_only(), r2=True)

    def test_the_parsers_stderr_tail(self):
        self.home("plain")
        for pad in (0, 60, 150, 15000):
            with self.subTest(pad=pad):
                script = os.path.join(self.tmp, f"loud{pad}.py")
                with open(script, "w") as f:
                    f.write(f"import sys\nsys.stdin.read()\nsys.stderr.write({('e' * pad + HOSTILE_ALL)!r})\n"
                            "sys.exit(3)\n")
                self.red_on(self.head_with(self.fresh()), parser_toml(target=script) + MINI_RUN, r2=True)

    def test_the_pr_file_path(self):
        self.home("plain")
        for pad in (0, 40, 100):
            with self.subTest(pad=pad):
                name = "tests/" + "d" * pad + "0\n## FORGED @octocat <img src=x> `y` |z| \u202e.mini"
                self.red_on(self.head_with({name: MINI_FRESH}),
                            parser_toml("--exit 3") + MINI_RUN)

    def test_the_note_is_cut_at_1500_characters_in_its_middle(self):
        """round 4 F4: the failed parser's message shows whole at 1500 characters; at 1501 its first 749 and last 750
        stay around the mark (the parser's name and the path's start, and the exit status). Kills a tail cut, a head
        share of a third, NOTE_MAX=1499. The path is made of control bytes, each written as a 6-character escape: 1500
        characters of note from 253 bytes of path, under macOS's limits (255 bytes a name, 1024 a path), with both
        cuts on an escape's edge."""
        self.home("plain")
        head = "parser `mini-facts` on "
        end = ": exited with status 3"
        hidden, shown = "\x01" * 120, "\\u0001" * 120
        for length, mid in ((1500, "/"), (1501, "/m")):
            with self.subTest(length=length):
                name = "tests/" + hidden + mid + hidden + "ppp.mini"
                full = head + "tests/" + shown + mid + shown + "ppp.mini" + end
                self.assertEqual(len(full), length)
                self.git("checkout", "-q", "--detach", self.base)
                adapter = os.path.join(self.tmp, "parser.toml")
                with open(adapter, "w") as f:
                    f.write(parser_toml("--exit 3") + MINI_RUN)
                r = super().red(self.base, self.commit({name: MINI_FRESH}), adapter=adapter, stack="mini")
                why = json.loads(r.stdout)["checks"]["R4"]["note"][len("the adapter's parser failed (env): "):]
                self.assertEqual(why, full if length == 1500 else full[:749] + "…" + full[-750:])

    def test_facts_the_schema_refuses_with_a_hostile_key(self):
        """round 5 K5: a parser printing a key twice, the key holding a bidi override, a mention and HTML: the refusal
        names the key, and R2's entry carries it as one bounded line too."""
        self.home("plain")
        emit = os.path.join(self.tmp, "dup.json")
        key = "dup\u202e## FORGED @octocat <img src=x> " + "k" * 70000
        with open(emit, "w", encoding="utf-8") as f:
            f.write("{" + json.dumps(key) + ": 1, " + json.dumps(key) + ": 2}")
        self.red_on(self.head_with(self.fresh()), parser_toml("--emit " + shlex.quote(emit)) + MINI_RUN)

    def test_a_long_path_keeps_the_parsers_words_at_the_end(self):
        """the note is cut in its middle: the exit status after a path of 2400 escaped characters (400 control bytes,
        under macOS's path limit) is kept."""
        self.home("plain")
        name = "tests/" + ("\x01" * 200 + "/") * 2 + "0\n## FORGED @octocat.mini"
        note = self.red_on(self.head_with({name: MINI_FRESH}), parser_toml("--exit 3") + MINI_RUN)
        self.assertTrue(note.endswith(": exited with status 3"), note)

    def test_a_timeout_on_a_hostile_path(self):
        self.home("plain")
        name = "tests/0\n## FORGED @octocat <img src=x> `y`.mini"
        with _kit.early_limits() as early:  # --record makes the file: the parser hangs next
            self.red_on(self.head_with({name: MINI_FRESH}),
                        parser_toml(f"--record {shlex.quote(early.file)} --hang", "timeout = 1\n") + MINI_RUN)

    def test_a_program_that_cannot_run_under_a_hostile_home(self):
        home = self.home("c\n## FORGED @octocat <img src=x> `z`` \u202e")
        text = parser_toml() + MINI_RUN
        program = parser_cmd.program_path({"installer": "pip", "package": "mini-facts", "version": "1.0.0",
                                           "command": ["mini-facts"]}, home)
        with open(program, "w") as f:
            f.write("#!/no/such/interpreter\n")
        os.chmod(program, 0o755)
        self.assertTrue(self.red_on(self.head_with(self.fresh()), text).endswith(": No such file or directory"))


class WindowsLayout(RedThroughTheParser):
    """B1 on a Windows runner, faked here (parser_cmd.WIN, as test_shells fakes shells.WIN): a venv there has
    Scripts\\python.exe and its console scripts are `<name>.exe`, and Windows has no `python3` by that name to rely
    on, so the venv is made by the Python that runs the engine. The real run is the Windows job's (the report)."""

    def setUp(self):
        super().setUp()
        win = mock.patch.object(parser_cmd, "WIN", True)
        win.start()
        self.addCleanup(win.stop)

    def test_parser_install_prints_the_windows_venv_layout(self):
        repo = Repo(os.path.join(self.tmp, "plain"))
        base = repo.commit({".ekit/adapters/mini.toml": parser_toml(), "tests/calc.mini": BASE}, "base")
        r = _kit.run_cli(["parser-install", "--repo", repo.path, "--base", base, "--stack", "mini"])
        self.assertEqual(r.returncode, 0, r.stderr)
        prefix = f"{os.environ[HOME_VAR]}/pip/mini-facts/1.0.0"
        self.assertEqual(json.loads(r.stdout), {
            "stack": "mini", "adapter": ".ekit/adapters/mini.toml",
            "steps": [[sys.executable, "-m", "venv", prefix],
                      [f"{prefix}/Scripts/python.exe", "-m", "pip", "install", "mini-facts==1.0.0"]],
            "program": f"{prefix}/Scripts/mini-facts.exe"})

    def test_a_binary_installer_runs_name_exe_on_windows_and_a_name_given_with_exe_keeps_it(self):
        repo = Repo(os.path.join(self.tmp, "plain"))
        for installer, package in (("cargo", "mini-facts"), ("go", "example.com/mini/facts")):
            prefix = f"{os.environ[HOME_VAR]}/{installer}/{package}/1.0.0"
            for command, program in (("mini-facts --x=1", "mini-facts.exe"), ("Mini-Facts.EXE --x=1", "Mini-Facts.EXE")):
                with self.subTest(installer=installer, command=command):
                    base = repo.commit({".ekit/adapters/mini.toml": toml(installer=installer, package=package,
                                                                         command=command)}, installer + command)
                    r = _kit.run_cli(["parser-install", "--repo", repo.path, "--base", base, "--stack", "mini"])
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(json.loads(r.stdout)["program"], f"{prefix}/bin/{program}")

    def test_r1_and_r4_find_the_program_where_pip_puts_it_on_windows(self):
        self.assertTrue(install_stub().startswith("--stub="))  # where program_path says: Scripts/mini-facts.exe
        rc, checks, entries = self.red()
        self.assertEqual((rc, entries, checks["R1"]["status"], checks["R4"]["status"]), (0, [], "pass", "pass"))

    def test_the_parser_gets_what_python_needs_to_start_on_windows(self):
        record = os.path.join(self.tmp, "record.jsonl")
        with mock.patch.dict(os.environ, {"SYSTEMROOT": r"C:\Windows"}):
            rc, _, _ = self.red("--record " + shlex.quote(record))
        self.assertEqual(rc, 0)
        with open(record) as f:
            env = json.loads(f.readline())["env"]
        self.assertEqual(env["SYSTEMROOT"], r"C:\Windows")  # a Python started without it cannot seed its hash
        self.assertEqual((env["TEMP"], env["TMP"]), (env["HOME"], env["HOME"]))  # Windows' temp dir variables



# the runner on Windows: the stub's output, its listing's `/` turned into `\`
WINDOWS_LISTING = r'''
import subprocess, sys
r = subprocess.run([sys.executable, {stub!r}] + sys.argv[1:], capture_output=True, text=True)
sys.stdout.write(r.stdout.replace("/", "\\") if sys.argv[1:2] == ["list"] else r.stdout)
sys.stderr.write(r.stderr)
sys.exit(r.returncode)
'''


class WindowsProjectDir(Case):
    def setUp(self):
        super().setUp()
        wrapper = os.path.join(self.tmp, "windows_runner.py")
        with open(wrapper, "w") as f:
            f.write(WINDOWS_LISTING.format(stub=os.environ["MECH_TEST_STUB"]))
        env = mock.patch.dict(os.environ, {"MECH_TEST_STUB": wrapper})
        env.start()
        self.addCleanup(env.stop)
        self.base = self.commit({"sub/mini.json": "{}\n", "sub/src/calc.mini": SRC, "sub/tests/calc.mini": TESTS})
        with open(MINIRUN) as f:
            self.windows = self.adapter(f.read().replace(f'target-os = "{HOST}"', 'target-os = "windows"'))

    def red(self, adapter=None, rc=0):
        r = _kit.run_cli(["red", "--repo", self.repo, "--base", self.base, "--head", self.base, "--stack", "minirun",
                          "--adapter", adapter or self.windows, "--fixtures", MINIRUN_FX, "--test-paths",
                          "sub/tests/**", "--project-dir", "sub", "--r0", self.cache])
        self.assertEqual(r.returncode, rc, r.stderr + r.stdout)
        return json.loads(r.stdout)["checks"]["R0"]

    def test_the_run_part_reads_a_windows_listing_under_a_project_dir(self):
        with mock.patch.object(r0_runtime, "host_os", lambda: "windows"):
            c = self.red()
        self.assertEqual((c["status"], c["part"], c["ran"]), ("pass", "run", True), c["note"])
        self.assertEqual(c["census"], {"repo": {"found": 2, "listed": 2, "misses": []},
                                       "fixtures": {"found": 3, "listed": 3, "misses": []}})

    def test_elsewhere_a_backslash_is_part_of_a_name_not_a_separator(self):
        """a guard: on Linux and macOS `tests\\calc.mini` is one file name, so the same listing finds nothing."""
        for host in ("linux", "macos"):
            with self.subTest(host):
                with open(MINIRUN) as f:
                    other = self.adapter(f.read().replace(f'target-os = "{HOST}"', f'target-os = "{host}"'),
                                         f"{host}.toml")
                with mock.patch.object(r0_runtime, "host_os", lambda: host):
                    c = self.red(other, rc=1)
                self.assertEqual(c["census"]["repo"], {"found": 0, "listed": 2, "misses": [
                    "sub/tests\\calc.mini :: adds", "sub/tests\\calc.mini :: sums"]})


del Case  # imported for subclassing: not run again from this module

if __name__ == "__main__":
    unittest.main()
