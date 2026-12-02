"""#107 review round 5: reading a hostile install record costs bounded time and memory, for every installer. Each record
is written at its size cap in the worst shapes found (short CSV rows, one huge field, quotes; nested brackets to the
depth cap, a long flat array, a long string; a gemspec of newlines, of spaces inside `s.executables = [`, one long line,
many `s.name` lines), alone and as MAX_RECORDS records, and parser_provenance.refused runs on it in a child process
that is killed past the bound: a regression is a failed assert, never a hung suite. The child reports its own time and
peak memory (VmHWM, else getrusage), so the bound is the check's, not the interpreter start's.

Caps (literals, as the docs state them): a pip RECORD 8 MiB, a package.json, .crates2.json or gemspec 1 MiB. Bounds:
TIME_S per check (measured at 0.70 s at worst, load average 2.8; the headroom is for a loaded CI runner) and
PEAK_MIB of peak memory for the child, interpreter included."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _kit
from scripts.mech_review import parser_provenance

RECORD_CAP = 8 * 1024 * 1024
JSON_CAP = 1024 * 1024
GEM_CAP = 1024 * 1024
TIME_S = 4.0  # seconds for one refused() call: the worst measured is 0.70 s (4 RECORDs of prefix hits, load 2.8)
PEAK_MIB = 80  # peak RSS (VmHWM) of the child, the interpreter included: the worst measured is 61 MiB (JSON)
CHILD = r"""
import json, resource, sys, time
sys.path.insert(0, sys.argv[1])
from scripts.mech_review import parser_provenance, programs
programs.WINDOWS_HOST = sys.argv[3:] == ["windows"]  # the host seam, as a Windows runner sets it
t = time.perf_counter()
why = parser_provenance.refused(*json.loads(sys.argv[2]))
def peak_mib():
    # VmHWM: this process's own peak (getrusage's ru_maxrss keeps the parent's across exec on Linux: a child of a
    # large test run would report the runner's size)
    try:
        with open("/proc/self/status") as f:
            return next(int(ln.split()[1]) for ln in f if ln.startswith("VmHWM:")) / 1024
    except (OSError, StopIteration):
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)
print(json.dumps({"s": time.perf_counter() - t, "why": why, "peak_mib": peak_mib()}))
"""
WANT = "../../../bin/facts,,\n"


def _size(text):
    return len(text.encode("utf-8"))


def fill(head, unit, tail, cap):
    """head, then unit repeated, then tail: as many units as keep the whole at most cap bytes of UTF-8."""
    n = (cap - _size(head) - _size(tail)) // _size(unit)
    return head + unit * n + tail


class Cost(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def run_child(self, prefix, installer, prog, windows=False):
        """refused() in a child, killed past 4 x TIME_S: (seconds, peak MiB, the refusal)."""
        args = json.dumps([prefix, installer, "facts", "1.0.0", prog])
        try:
            r = subprocess.run([sys.executable, "-I", "-c", CHILD, _kit.ROOT, args] + (["windows"] if windows else []),
                               capture_output=True, text=True, timeout=4 * TIME_S)
        except subprocess.TimeoutExpired:
            self.fail(f"{installer}: refused() ran past {4 * TIME_S}s (killed)")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        return got["s"], got["peak_mib"], got["why"]

    def bounded(self, label, prefix, installer, prog, peak=PEAK_MIB, windows=False):
        s, mib, why = self.run_child(prefix, installer, prog, windows)
        print(f"\n  {label}: {s:.2f}s, peak {mib:.0f} MiB", file=sys.stderr)
        self.assertLess(s, TIME_S, f"{label}: {s:.2f}s")
        # the peak is the child's own only on Linux (VmHWM); elsewhere getrusage may count the parent's across exec, so
        # the memory bound is checked on Linux only (review round 6)
        if sys.platform.startswith("linux"):
            self.assertLess(mib, peak, f"{label}: peak {mib:.0f} MiB")
        return why

    def program(self, prefix, rel):
        path = os.path.join(prefix, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(path, 0o755)
        return path

    def prefix(self):
        return tempfile.mkdtemp(dir=self.tmp)

    def pip(self, body, versions=("1.0.0",)):
        prefix = self.prefix()
        prog = self.program(prefix, "bin/facts")
        for v in versions:
            info = os.path.join(prefix, "lib", "python3", "site-packages", f"facts-{v}.dist-info")
            os.makedirs(info)
            with open(os.path.join(info, "RECORD"), "w") as f:
                f.write(body)
        return prefix, prog

    def test_pip_records_at_the_cap(self):
        shapes = {
            "short rows `a`": fill("", "a\n", WANT, RECORD_CAP),
            "short rows `/a`": fill("", "/a\n", WANT, RECORD_CAP),
            "rows naming the program's file name": fill("", "x/facts,,\n", WANT, RECORD_CAP),
            "one huge field": fill('"', "x", '"\n' + WANT, RECORD_CAP),  # only the naming row is read as CSV
            "quotes": fill("", '"",\n', WANT, RECORD_CAP),
            "no row lists it": fill("", "a\n", "", RECORD_CAP),
            # the wanted path in the text but in no row's first field: every row of every record is read
            "the path only in a later field": fill("", "a\n", "x," + WANT, RECORD_CAP),
            # review round 6, H2: wide rows, wide characters, quotes, CR line ends; the file name without the path
            "one row of commas ending in the path": fill("", ",", WANT, RECORD_CAP),
            "one row of commas, an astral character": fill("\U0001f600", ",", WANT, RECORD_CAP),
            "astral characters": fill("", "\U0001f600", "\n" + WANT, RECORD_CAP),
            "quote marks": fill("", '"', "\n" + WANT, RECORD_CAP),
            "one quoted field of newlines": fill('"', "\n", '"\n' + WANT, RECORD_CAP),
            "CR line ends": fill("", "a\r", WANT.replace("\n", "\r"), RECORD_CAP),
            "the file name, never the path": fill("", "facts", "\n", RECORD_CAP),
            "rows of the file name, never the path": fill("", "facts\n", "", RECORD_CAP),
            # review round 7, J2: rows that start with the path and go on (prefix hits): each costs O(1)
            "prefix hits `\\n<path>x`": fill("", "\n../../../bin/factsx", "", RECORD_CAP),
            "prefix hits `<path>x\\n`": fill("", "../../../bin/factsx\n", "", RECORD_CAP),
            "prefix hits `<path>-x\\n`": fill("", "../../../bin/facts-x\n", "", RECORD_CAP),
            "prefix hits `<path>x\\r`": fill("", "../../../bin/factsx\r", "", RECORD_CAP),
        }
        for label, body in shapes.items():
            for versions in (("1.0.0",), ("1", "1.0", "1.0.0", "1.0.0.0")):  # alone, and MAX_RECORDS records
                with self.subTest(label, records=len(versions)):
                    prefix, prog = self.pip(body, versions)
                    why = self.bounded(f"pip {label} x{len(versions)}", prefix, "pip", prog)
                    if label in ("no row lists it", "the path only in a later field", "one row of commas ending in the path",
                                 "one row of commas, an astral character", "the file name, never the path",
                                 "rows of the file name, never the path") or label.startswith("prefix hits"):
                        self.assertIsInstance(why, str)
                    else:
                        self.assertIsNone(why)  # the last row lists it: every row was read
        for versions in (("1.0.0",), ("1", "1.0", "1.0.0", "1.0.0.0")):  # Windows: the fold, row by row
            with self.subTest("prefix hits with backslashes, a Windows host", records=len(versions)):
                prefix, prog = self.pip(fill("", "..\\..\\..\\bin\\factsx\n", "", RECORD_CAP), versions)
                self.assertIsInstance(self.bounded(f"pip prefix hits, backslashes, windows x{len(versions)}", prefix,
                                                   "pip", prog, windows=True), str)
            with self.subTest("empty rows, an astral character, a Windows host", records=len(versions)):
                prefix, prog = self.pip(fill("\U0001f600\n", "\n", WANT, RECORD_CAP), versions)
                self.assertIsNone(self.bounded(f"pip empty rows, astral, windows x{len(versions)}", prefix, "pip", prog,
                                               windows=True))
        prefix, prog = self.pip("a" * (RECORD_CAP + 1))
        self.assertIn(f"is over {RECORD_CAP} bytes", self.bounded("pip over the cap", prefix, "pip", prog))

    def json_record(self, installer, extra):
        prefix = self.prefix()
        if installer == "npm":
            pkg = os.path.join(prefix, "node_modules", "facts")
            os.makedirs(os.path.join(pkg, "bin"))
            open(os.path.join(pkg, "bin", "facts.js"), "w").close()
            prog = os.path.join(prefix, "node_modules", ".bin", "facts")
            os.makedirs(os.path.dirname(prog))
            os.symlink("../facts/bin/facts.js", prog)
            head, path = '{"version": "1.0.0", "bin": {"facts": "bin/facts.js"}, "x": ', os.path.join(pkg, "package.json")
        else:
            prog = self.program(prefix, "bin/facts")
            head = '{"installs": {"facts 1.0.0 (registry+x)": {"bins": ["facts"]}}, "x": '
            path = os.path.join(prefix, ".crates2.json")
        with open(path, "w") as f:
            f.write(head + extra(JSON_CAP - len(head) - 1) + "}")
        return prefix, prog

    def test_json_records_at_the_cap(self):
        nest = "[" * 62 + "]" * 62  # 64 deep with the outer object and the array that holds the nests
        shapes = {
            "nested to the depth cap": lambda n: "[" + ",".join([nest] * ((n - 2) // (len(nest) + 1))) + "]",
            "a long flat array": lambda n: "[" + ",".join(["0"] * ((n - 2) // 2)) + "]",
            "a long string": lambda n: '"' + "a" * (n - 2) + '"',
            "a long string of escapes": lambda n: '"' + "\\\\" * ((n - 2) // 2) + '"',
        }
        for installer in ("npm", "cargo"):
            for label, extra in shapes.items():
                with self.subTest(installer=installer, shape=label):
                    prefix, prog = self.json_record(installer, extra)
                    self.assertIsNone(self.bounded(f"{installer} {label}", prefix, installer, prog))
            with self.subTest(installer=installer, shape="over the cap"):
                prefix, prog = self.json_record(installer, lambda n: '"' + "a" * n + '"')
                self.assertIn(f"is over {JSON_CAP} bytes", self.bounded(f"{installer} over", prefix, installer, prog))

    def gem(self, body, platforms=("",)):
        prefix = self.prefix()
        prog = self.program(prefix, "bin/facts")
        specs = os.path.join(prefix, "specifications")
        os.makedirs(specs)
        for p in platforms:
            with open(os.path.join(specs, f"facts-1.0.0{p}.gemspec"), "w") as f:
                f.write(body)
        return prefix, prog

    def test_gemspecs_at_the_cap(self):
        own = '  s.name = "facts".freeze\n  s.version = "1.0.0".freeze\n'
        exe = '  s.executables = ["facts".freeze]\n'
        shapes = {
            "newlines only": (fill("", "\n", "", GEM_CAP), False),
            "newlines, then the fields": (fill("", "\n", own + exe, GEM_CAP), True),
            "spaces inside s.executables = [": (fill(own + "  s.executables = [", " ", '"facts"]\n', GEM_CAP), True),
            "spaces inside s.executables = [ with no name": (fill(own + "  s.executables = [", " ", "x]\n", GEM_CAP),
                                                             False),
            "a long line with no newline": (fill(own + exe, "x", "", GEM_CAP), True),
            # escaped quotes and no closing one: each quote is looked at once (review round 6, H1)
            "escaped quotes, never closed": (fill(own + '  s.executables = ["', '\\"', "]\n", GEM_CAP), False),
            "backslash runs between quotes": (fill(own + "  s.executables = [", '"\\\\\\\\",', '"facts"]\n', GEM_CAP), True),
            "many s.name lines": (fill("", '  s.name = "x"\n', own + exe, GEM_CAP), False),
            "spaces before a line's field": (fill("", " ", "s.name\n" + own + exe, GEM_CAP), True),
        }
        for label, (body, listed) in shapes.items():
            for platforms in (("",), ("", "-a", "-b", "-c")):
                with self.subTest(label, records=len(platforms)):
                    prefix, prog = self.gem(body, platforms)
                    why = self.bounded(f"gem {label} x{len(platforms)}", prefix, "gem", prog)
                    if listed:
                        self.assertIsNone(why)
                    else:
                        self.assertIsInstance(why, str)


    def test_a_refusal_of_16_mib_of_format_characters_is_cut_before_it_is_escaped(self):  # review S3
        code = (r"import json, resource, sys, time; sys.path.insert(0, sys.argv[1]); "
                r"from scripts.mech_review import parser_provenance as p; t = time.perf_counter(); "
                r"out = p._line('\u202e' * (16 * 1024 * 1024)); "
                r"print(json.dumps({'s': time.perf_counter() - t, 'n': len(out), 'end': out[-8:]}))")
        try:
            r = subprocess.run([sys.executable, "-I", "-c", code, _kit.ROOT], capture_output=True, text=True,
                               timeout=4 * TIME_S)
        except subprocess.TimeoutExpired:
            self.fail("_line on 16 MiB ran past its bound (killed)")
        got = json.loads(r.stdout)
        print(f"\n  _line on 16 MiB of U+202E: {got['s']:.3f}s", file=sys.stderr)
        self.assertLess(got["s"], 0.5)
        self.assertTrue(994 <= got["n"] <= 1000, got["n"])  # cut before the escape that would cross 999
        self.assertTrue(got["end"].endswith("\\u202e\u2026"), got["end"])  # whole escapes only, then the cut mark

if __name__ == "__main__":
    unittest.main()
