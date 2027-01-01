"""The parser command of an adapter file (#27): run it on one file and check the facts it prints.

For a language the lexer table cannot describe, an adapter file's `[parser]` names one command in place of patterns.
It gets one file's text on stdin and its path as its last argument, and prints the file's facts as one JSON object on
stdout: the adapter interface (stack.py) serialized. Schema (docs/mech-review-ci.md#parser), every key required,
no other key:
  format          1
  parse_error     null, or {line, message}: the file does not parse; the other lists are then not read
  tests           [{name, line, end_line, markers, body, calls}]  markers: ignore | only | should_panic, each once;
                  body: null or [first, last] lines of the body, within [line, end_line]; calls: names the test calls
  asserts         [{line, test, owner, kind, left, right, text}]  test: a name in tests, or null (outside tests);
                  owner: the innermost test or function holding it, or null; kind: eq | ne | other; left/right: the
                  operands (strings) for eq and ne, null for other; text: the assert, for messages
  suppressions    [{line, end_line, kind, lints, reason}]  kind: the directive; lints: the entry's name for it;
                  reason: true when the suppression gives one
  mutation_skips  [{line, end_line, marker}]
A line is a whole number (never a bool) from 1 to the file's line count; an end is never before its start.

The command is argv (split at load, never a shell string). It runs with the file's text on stdin, a fresh empty temp dir
as its cwd and HOME (no project config, no checkout), a minimal environment (PATH and a UTF-8 locale: no token, no
secret) and a timeout. A command that cannot run, exits non-zero, times out, or prints what the schema refuses is a
ParserError: R2 turns it into one blocking CI entry. Nothing falls back to patterns."""
import errno
import json
import os
import re
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import unicodedata

from . import ended, parser_provenance

try:
    import resource  # POSIX: what the parser may write is bounded (#108 round 4)
except ImportError:  # Windows
    resource = None

FORMAT = 1
MAX_OUTPUT = 16 * 1024 * 1024  # bytes of stdout: more is refused, not read
WRITE_MAX = MAX_OUTPUT + 1  # bytes of any file the parser writes (POSIX): one more than stdout may hold, to tell it
MAX_ITEMS = 100000  # entries per list
MAX_TEXT = 65536  # characters per string
MAX_DEPTH = 32  # nested arrays and objects: the facts nest 4 deep; checked by the core, whatever python's own limit
MARKERS = ("ignore", "only", "should_panic")
KINDS = ("eq", "ne", "other")
TOP = ("format", "parse_error", "tests", "asserts", "suppressions", "mutation_skips")


SEMVER = r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?"
# installer: (package name, exact version, install steps (package, version, prefix), the dir its programs land in under
# the prefix, the environment they run with). A closed set: the core builds the install step (#27) into a prefix of
# its own per installer, package and version, and runs the parser program from there only, never from PATH. A version
# is one release, never a range (the package's own dependencies resolve at install time); each name pattern leaves out
# URLs, spaces, options and version syntax.
INSTALLERS = {
    "pip": (r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?",
            r"\d+(?:\.\d+)*(?:(?:a|b|rc)\d+)?(?:\.post\d+)?(?:\.dev\d+)?",
            lambda p, v, d: _pip_steps(p, v, d), "bin", lambda d: {}),
    "npm": (r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", SEMVER,
            lambda p, v, d: [["npm", "install", "--no-save", "--prefix", d, f"{p}@{v}"]],
            "node_modules/.bin", lambda d: {}),
    "cargo": (r"[A-Za-z][A-Za-z0-9_-]{0,63}", SEMVER,
              lambda p, v, d: [["cargo", "install", p, "--version", v, "--locked", "--root", d]],
              "bin", lambda d: {}),
    "gem": (r"[A-Za-z0-9][A-Za-z0-9._-]*", r"\d+(?:\.[0-9A-Za-z]+)*",
            lambda p, v, d: [["gem", "install", p, "-v", v, "--install-dir", d, "--bindir", f"{d}/bin"]],
            "bin", lambda d: {"GEM_HOME": d, "GEM_PATH": d}),
    "go": (r"[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)+(?:/(?!\.\.?(?:/|$))[A-Za-z0-9._~-]+)+", "v?" + SEMVER,
           lambda p, v, d: _go_steps(p, v, d),
           "bin", lambda d: {}),
}
HOME_VAR = "EKIT_PARSER_HOME"  # the dir the prefixes sit under: set by the workflow (#17) and the tests, never a PR
WIN = os.name == "nt"  # the install layouts differ on Windows (#108); a seam the tests set, as shells.WIN
WIN_BIN = {"pip": "Scripts"}  # where a Windows venv puts its programs, in place of bin
WIN_EXE = ("pip", "cargo", "go")  # installers whose programs are `<name>.exe` on Windows (a console script, a binary)


def _pip_steps(p, v, d):
    """pip's install steps: a venv in the prefix, then pip in it. On Windows the venv's Python is Scripts/python.exe,
    and the venv is made by the Python that runs the engine: `python3` is no name every Windows Python has."""
    if WIN:
        return [[sys.executable, "-m", "venv", d], [f"{d}/Scripts/python.exe", "-m", "pip", "install", f"{p}=={v}"]]
    return [["python3", "-m", "venv", d], [f"{d}/bin/python", "-m", "pip", "install", f"{p}=={v}"]]


# go on Windows (#108 F4): no `env` program there, so the engine's own Python sets GOBIN and starts go (argv, no shell)
# go's exit code is the step's; a go the OS cannot start is 127 naming why, as `env` gives on POSIX (#108 F4 round 2).
# The step names the engine's Python (sys.executable): `parser-install --run` and `red` read the same record only under
# the same Python, as the workflow runs both (else the record reads as another parser's: unreadable, named).
GO_WIN = ("import os, subprocess, sys\nos.environ['GOBIN'] = sys.argv[1]\ntry:\n    rc = subprocess.call(sys.argv[2:])\n"
          "except OSError as e:\n    print(f'cannot run {sys.argv[2]}: {e.strerror or e}')\n    rc = 127\nsys.exit(rc)")


def _go_steps(p, v, d):
    """go's install step: `go install` with GOBIN the prefix's bin, set by `env` (POSIX) or by the engine's Python."""
    go = ["go", "install", f"{p}@v{v.removeprefix('v')}"]
    if WIN:
        return [[sys.executable, "-I", "-c", GO_WIN, f"{d}/bin", *go]]
    return [["env", f"GOBIN={d}/bin", *go]]


def home():
    """the dir every parser prefix sits under: $EKIT_PARSER_HOME, else ~/.cache/ekit/parsers."""
    return os.environ.get(HOME_VAR) or os.path.join(os.path.expanduser("~"), ".cache", "ekit", "parsers")


def prefix(parser, at):
    """the install dir of the parser's package at its version, under at (home())."""
    return "/".join([at.rstrip("/"), parser["installer"], parser["package"], parser["version"]])


def install_steps(parser, at):
    """the argvs that install the parser at its pinned version into its prefix under at (#17's workflow step runs them
    in order): parser is the [parser] table as adapter_file validated it."""
    return INSTALLERS[parser["installer"]][2](parser["package"], parser["version"], prefix(parser, at))


def program_path(parser, at):
    """where the parser program (the command's first word) is after install_steps: the only place it is run from."""
    installer, name = parser["installer"], parser["command"][0]
    where = INSTALLERS[installer][3]
    if WIN:
        where = WIN_BIN.get(installer, where)
        if installer in WIN_EXE and not name.lower().endswith(".exe"):
            name += ".exe"
    return "/".join([prefix(parser, at), where, name])


def run_env(parser, at):
    """the variables the installed program needs beside the minimal environment (gem: where its gems are)."""
    return INSTALLERS[parser["installer"]][4](prefix(parser, at))


def record_path(parser, at):
    """where `parser-install --run` records how the install steps went (#108): beside the prefix, never in it."""
    return prefix(parser, at) + ".install.json"


RECORD_MAX = 16384  # bytes: a record `install` writes is far smaller (its steps, 400 characters of output)
TAIL_BYTES = 8192  # bytes read from the end of a failing parser's stderr: 401 characters of 4 bytes, and its last blanks
NOTE_MAX = 1500  # characters of a failed parser's message in R1's, R4's and R2's entries: both ends kept (#108)
STDERR_SHOWN = 400  # characters of a failing parser's stderr its error shows: its last ones, one line (#108 round 3)
NOTE_FIELD = {"argv": 300, "status": 200, "output": 400}  # characters of each record field a note shows (#108 F1)


def record(parser, at):
    """(the install record {"steps", "failed"}, None), (None, None) when there is none, or (None, why it is unreadable).
    The record is hostile input: it sits under the parser home, where PR code runs before the engine in red-first
    (#107). Only a regular file is read (no link followed, no FIFO opened, at most RECORD_MAX bytes), and every field
    is checked against what `install` writes for this parser (its steps, a step number of them, that step's argv, a
    failing exit code or reason, text), so a planted or broken record is named, never a hang, a crash or nonsense
    (#108 F1)."""
    raw, why = _record_bytes(record_path(parser, at), RECORD_MAX)
    if raw is None:
        return None, why
    try:
        text = raw.decode("utf-8")
        # the depth is counted here, as for the parser's stdout: json's own limit differs between Pythons (3.13 raises
        # RecursionError on 16000 `[`, 3.14 reads them all), and the record nests 3 deep
        if _depth(text) > MAX_DEPTH:
            raise RecursionError
        got = json.loads(text)
    except UnicodeDecodeError:
        return None, "not UTF-8"
    except ValueError:  # a number past Python's digit limit too
        return None, "not JSON"
    except RecursionError:
        return None, "not JSON: nested too deep"
    return _valid_record(got, install_steps(parser, at))


def _record_bytes(path, cap):
    """(the bytes of the regular file at path, at most cap, None), (None, None) when there is none, or (None, why not)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, e.strerror or str(e)
    if stat.S_ISLNK(st.st_mode):
        return None, "a link, not a regular file"
    if not stat.S_ISREG(st.st_mode):
        return None, "not a regular file"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)  # no link followed, no FIFO waited on, if one took the file's place since lstat
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, "a link, not a regular file" if e.errno == errno.ELOOP else (e.strerror or str(e))
    return _read_regular(fd, cap)


def _read_regular(fd, cap):
    """_record_bytes' answer for the file open at fd, and fd closed."""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "not a regular file"
        chunks, size = [], 0
        while size <= cap:
            chunk = os.read(fd, cap + 1 - size)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
    except OSError as e:
        return None, e.strerror or str(e)
    finally:
        os.close(fd)
    if size > cap:
        return None, f"larger than {cap} bytes"
    return b"".join(chunks), None


def _valid_record(got, steps):
    """(got, None) when got is a record `install` writes for these steps, else (None, why not)."""
    if not isinstance(got, dict):
        return None, "not a JSON object"
    if got.get("steps") != steps:
        return None, "its steps are not this parser's install steps"
    failed = got.get("failed")
    if failed is None:
        return got, None
    if not isinstance(failed, dict):
        return None, "`failed` is neither null nor an object"
    why = _bad_failure(failed, steps)
    return (None, why) if why else (got, None)


def _bad_failure(failed, steps):
    """why the record's `failed` is none that `install` writes for these steps; None when it is one."""
    step, status = failed.get("step"), failed.get("status")
    if type(step) is not int or not 1 <= step <= len(steps):
        return f"`failed.step` is no step number of its {len(steps)} steps"
    if failed.get("argv") != steps[step - 1]:
        return "`failed.argv` is not that step's argv"
    if not (type(status) is int and status != 0 and -2 ** 31 <= status < 2 ** 32  # an exit code, on any OS
            or isinstance(status, str) and (status == UNFINISHED or status.startswith(CANNOT_RUN) and len(status) > len(CANNOT_RUN))):
        return "`failed.status` is no failing exit code or reason"
    if not isinstance(failed.get("output"), str):
        return "`failed.output` is not text"
    return None


# what oneline writes as an escape (#108 round 4): a backslash and the
# line breaks and tab by name; every control, format, surrogate, private-use or unassigned character, U+2028 and U+2029,
# every space separator but U+0020 (Zs: not printable), and the default-ignorable ones, as \\uXXXX or \\UXXXXXXXX. IGNORABLE is comment._IGNORABLE's table (a test pins
# them equal): importing comment here is a cycle (comment -> mutants -> red -> this module).
ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t", "\\": "\\\\"}
HIDDEN = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")
IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
             (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
             (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
             (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF))
_IGNORABLE_RE = re.compile("[" + "".join(f"\\U{a:08x}-\\U{b:08x}" for a, b in IGNORABLE) + "]")


def _piece(c, backslash=True):
    """c as oneline writes it: itself, or its one escape (a backslash kept as it is when not backslash)."""
    if c in ESCAPES and (backslash or c != "\\"):
        return ESCAPES[c]
    if unicodedata.category(c) in HIDDEN or (c != " " and unicodedata.category(c) == "Zs") or _IGNORABLE_RE.match(c):
        digits = f"{ord(c):x}"  # 4 hex digits fit \\u, more take \\U: a width, so no code point boundary to get wrong
        return "\\u" + digits.zfill(4) if len(digits) <= 4 else "\\U" + digits.zfill(8)
    return c


_ESCAPE = re.compile(r"\\(?:u[0-9a-f]{4}|U[0-9a-f]{8}|[nrt\\])|.", re.S)  # an escape oneline wrote, or one character


def _fit(units, room, escaped):
    """the units (characters, or escapes already written when escaped) as oneline writes them, in order, as many whole
    ones as fit in room characters."""
    out, n = [], 0
    for u in units:
        piece = u if len(u) > 1 else _piece(u, not escaped)
        if n + len(piece) > room:
            break
        out.append(piece)
        n += len(piece)
    return out


def oneline(text, cap, keep="head", escaped=False):
    """text as one line of at most cap characters (#108 rounds 3, 4): each hidden character (above) written as its one
    escape, then, when longer, cut with `…` between whole escapes, keeping its head, its tail or both ends (keep: head,
    tail, middle; anything else is a ValueError). Only as much text is read as the cut can keep. escaped: text that
    already holds oneline's escapes (a message built of oneline's parts and other text): those are kept whole, a
    backslash is not escaped again, any hidden character still there is. For the note and CI entry R1 and R4 print to
    stderr and keep in the result JSON, read by people and tools beside the PR comment; the comment makes the text inert
    itself (comment._text)."""
    if keep not in ("head", "tail", "middle"):
        raise ValueError(f"keep: `{keep}`: want head, tail or middle")
    if cap < 1:
        return ""
    units = _ESCAPE.findall(text) if escaped else text
    if len(units) <= cap:  # every unit shows as one or more characters: more units are cut anyway
        whole = "".join(_fit(units, len(text) * 10, escaped))
        if len(whole) <= cap:
            return whole
    room = cap - 1
    if keep == "head":
        return "".join(_fit(units[:room], room, escaped)) + "…"
    if keep == "tail":
        return "…" + "".join(reversed(_fit(list(reversed(units[-room:])), room, escaped)))
    head = room // 2
    return ("".join(_fit(units[:head], head, escaped)) + "…"
            + "".join(reversed(_fit(list(reversed(units[-(room - head):])), room - head, escaped))))


def shown(text, cap, tail=False):
    """a value from the install record in the note: oneline, as one code span of its own (its bounds are plain to see
    in the JSON and the log; the comment keeps a well-formed span, #158)."""
    return _code_span(oneline(text, cap, "tail" if tail else "head"))


def _code_span(text):
    """comment._span's code span: a delimiter longer than any backtick run inside, a space pad for text that starts or
    ends with a backtick. Its own copy: importing comment here is a cycle (comment -> mutants -> red -> this module),
    and mech_review has no function-level imports (tests/mech-modules.test.sh)."""
    d = "`" * (max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{d}{pad}{text}{pad}{d}"


def is_program(path):
    """a file the OS may run: what the install must leave at program_path (a dir there is none)."""
    return os.path.isfile(path) and os.access(path, os.X_OK)


def installed(parser, at):
    """the parser's argv with its program resolved in its prefix; ParserError when the package did not install it,
    naming the install step that failed when the record (`parser-install --run`) says one did (#108), or why the
    program there is not the package's own (#161, parser_provenance)."""
    program = program_path(parser, at)
    if not is_program(program):
        raise ParserError(_not_installed(parser, at, program))
    why = parser_provenance.refused(parser, prefix(parser, at), program, _record_bytes)
    if why:
        raise ParserError(f"not installed by the declared package ({parser['installer']} {parser['package']} "
                          f"{parser['version']}): {why}")
    return [program] + list(parser["command"][1:])


def _not_installed(parser, at, program):
    """why the program is not there: the install step that failed, as the record says, else what the record shows."""
    what = f"not installed by the declared package ({parser['installer']} {parser['package']} {parser['version']}"
    rec, bad = record(parser, at)
    if bad:
        return f"{what}: no program at {program}; install record unreadable: {bad})"
    if rec is None:  # the steps ran without `parser-install --run`, or not at all: their log is the job's
        return f"{what}: no program at {program}; no install record: the install step's log says why)"
    failed = rec["failed"]
    if failed is None:
        return f"{what}: the install steps ran, no program at {program})"
    status, out = failed["status"], failed["output"]
    how = (f"exit {status}" if isinstance(status, int) else status if status == UNFINISHED
           else CANNOT_RUN + shown(status[len(CANNOT_RUN):], NOTE_FIELD["status"]))
    return (f"{what}): install step {failed['step']} of {len(rec['steps'])} failed ({how}): "
            f"{shown(shlex.join(failed['argv']), NOTE_FIELD['argv'])}"
            + (f": {shown(out, NOTE_FIELD['output'], tail=True)}" if out else ""))


def install(parser, at, log):
    """run the install steps in order, as argv (never a shell), each in a fresh empty dir (not a checkout, whose files
    `python -m pip` would import), and record how they went (record_path): {"steps", "failed": null or {step (from 1),
    argv, status (the exit code, `cannot run: <why>`, or `did not finish`), output (its last 400 characters)}}. Stops
    at the first step that fails. The record is written before each step too, naming it as `did not finish` (#108 F7):
    a run killed in a hung step (the workflow step's timeout bounds it) still names that step; one killed between a
    step's end and the next step's write, a moment, leaves the earlier step named as not finished. Each step's output
    goes to log. Returns the record; RecordWriteError when it cannot be written."""
    steps = install_steps(parser, at)
    failed = None
    with tempfile.TemporaryDirectory(prefix="ekit-parser-install-") as cwd:
        for i, argv in enumerate(steps, 1):
            _write_record(parser, at, steps, {"step": i, "argv": argv, "status": UNFINISHED, "output": ""})
            print(f"install: {shlex.join(argv)}", file=log, flush=True)
            try:
                r = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                status, out = r.returncode, r.stdout.decode("utf-8", "replace")
            except OSError as e:
                status, out = f"{CANNOT_RUN}{e.strerror or str(e) or '(no reason)'}", ""
            log.write(out)
            if status != 0:
                failed = {"step": i, "argv": argv, "status": status, "output": out.strip()[-400:]}
                break
    return _write_record(parser, at, steps, failed)


UNFINISHED = "did not finish"  # a step's status in the record while it runs (#108 F7)
CANNOT_RUN = "cannot run: "  # a step's status when the OS could not start it, before why


class RecordWriteError(Exception):
    """the install record cannot be written (a dir at its path, a home that is not writable): `--run` names it."""


def _write_record(parser, at, steps, failed):
    """write the record whole, never through a link: a temp file in the same dir, then os.replace over the path (a
    link planted there is replaced, the file it names untouched). RecordWriteError when it cannot be written."""
    rec, path = {"steps": steps, "failed": failed}, record_path(parser, at)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".install-", suffix=".tmp")
    except OSError as e:
        raise RecordWriteError(f"cannot write the install record {path}: {e.strerror or e}") from None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise RecordWriteError(f"cannot write the install record {path}: {e.strerror or e}") from None
    return rec


class ParserError(Exception):
    """the parser command failed on one file: it cannot run, exited non-zero, timed out, or printed invalid facts."""


def run(argv, path, text, timeout, roots=(), extra_env=None):
    """the facts (validated, see the module docstring) the command argv prints for the file at path whose text is text.
    roots: the checkout dirs (the reviewed repo, the engine's worktrees): a word of argv that is a path inside one (or a
    `--flag=<path>` word whose value is) is refused before anything runs, since it would run the PR's code or read its
    config. ParserError names what went wrong."""
    for w in argv:
        # every `/` in a word starts a path it may name (the program, `--a=b:/x`): none may lead into a root
        if any(_inside(w[i:], roots) for i, ch in enumerate(w) if ch == "/"):
            raise ParserError(f"`{w}` is inside the checkout: the parser runs no code or config from the PR")
    return check(_printed(argv, path, text, timeout, extra_env), text)


def _printed(argv, path, text, timeout, extra_env):
    """the bytes the command prints on stdout; ParserError when it cannot run, fails, times out or prints too much."""
    with tempfile.TemporaryDirectory(prefix="ekit-parser-") as tmp:
        work = os.path.join(tmp, "cwd")
        os.mkdir(work)
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": work, "TMPDIR": work, "LANG": "C.UTF-8",
               "LC_ALL": "C.UTF-8", **(_win_env(work) if WIN else {}), **(extra_env or {})}
        with open(os.path.join(tmp, "stdin"), "w+b") as fin, open(os.path.join(tmp, "stdout"), "w+b") as fout, \
                open(os.path.join(tmp, "stderr"), "w+b") as ferr:
            fin.write(text.encode("utf-8", "surrogateescape"))
            fin.seek(0)
            try:
                proc = subprocess.Popen(list(argv) + [as_path(path)], stdin=fin, stdout=fout, stderr=ferr, cwd=work,
                                        env=env, start_new_session=True,
                                        preexec_fn=_limit_writes if resource is not None else None)
            except (OSError, ValueError) as e:
                raise ParserError(f"cannot run `{argv[0]}`: {getattr(e, 'strerror', None) or e}") from None
            try:
                rc = ended.wait(proc, timeout)
            except subprocess.TimeoutExpired:
                _kill(proc)
                raise ParserError(f"timed out after {timeout}s") from None
            finally:
                _kill(proc)  # whatever it left running in its session
            if os.fstat(fout.fileno()).st_size > MAX_OUTPUT:  # the size, whatever offset the command left
                raise ParserError(f"printed more than {MAX_OUTPUT} bytes")
            if rc != 0:
                full = os.fstat(ferr.fileno()).st_size >= WRITE_MAX
                tail = oneline(_end(ferr, TAIL_BYTES).strip(), STDERR_SHOWN, "tail")
                raise ParserError(_how_it_ended(rc)
                                  + (f" (its stderr reached the {WRITE_MAX}-byte limit)" if full else "")
                                  + (f": {tail}" if tail else ""))
            fout.seek(0)
            return fout.read()


def _how_it_ended(rc):
    """a failed parser's end (#108 round 5): its exit status, or the signal that stopped it, by name; for SIGXFSZ, that
    a file it wrote (its stderr, or a file of its own) reached the write limit."""
    if rc >= 0:
        return f"exited with status {rc}"
    try:
        name = signal.Signals(-rc).name
    except ValueError:
        name = "an unknown signal"
    xfsz = getattr(signal, "SIGXFSZ", None)
    return (f"killed by signal {-rc} ({name})"
            + (f": a file it wrote reached the {WRITE_MAX}-byte limit" if xfsz is not None and -rc == xfsz else ""))


def _limit_writes():
    """in the parser, before it starts (POSIX): no file it writes, its stdout and stderr among them, past WRITE_MAX bytes
    (#108 rounds 4, 5: a flood fills no disk; Python then gets EFBIG, another program SIGXFSZ). The hard limit too, so
    the parser cannot lift it; an operator's lower limit, soft or hard (`ulimit -f`), is kept, never raised."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    hard = WRITE_MAX if hard == resource.RLIM_INFINITY else min(WRITE_MAX, hard)
    soft = hard if soft == resource.RLIM_INFINITY else min(soft, hard)
    resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


def _end(f, n):
    """the last n bytes of the file f as text (#108 round 4: read from its end, never the whole file), a character
    the seek landed inside dropped, any other bad byte replaced."""
    size = os.fstat(f.fileno()).st_size
    f.seek(max(0, size - n))
    data = f.read(n)
    if size > n:
        cut = 0
        while cut < 3 and cut < len(data) and data[cut] & 0xC0 == 0x80:  # UTF-8 continuation bytes
            cut += 1
        data = data[cut:]
    return data.decode("utf-8", "replace")


def _win_env(work):
    """what a program needs to start on Windows beside the minimal environment (#108): SYSTEMROOT (a Python started
    without it cannot seed its hash), and TEMP and TMP, Windows' names for the temp dir (the empty cwd, as TMPDIR)."""
    root = os.environ.get("SYSTEMROOT")
    return {**({"SYSTEMROOT": root} if root else {}), "TEMP": work, "TMP": work}


def as_path(path):
    """the path as the parser's last argument (#108): one that starts with `-` gets `./` before it, so no option
    parser reads it as an option; any other is passed as it is."""
    return "./" + path if path.startswith("-") else path


def _inside(p, roots):
    """p, as written or resolved, is a root or under one (a sibling `/repo2` is not under `/repo`)."""
    seen = {os.path.normpath(p), os.path.realpath(p)}
    tops = {t for x in roots for t in (os.path.normpath(os.path.abspath(x)), os.path.realpath(x))}
    return any(f == t or f.startswith(t.rstrip(os.sep) + os.sep) for f in seen for t in tops)


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, AttributeError):  # gone already; no process groups (Windows): kill the process alone
        try:
            proc.kill()
        except OSError:
            pass
    proc.wait()


class _Bad(ValueError):
    pass


def _no_dupes(pairs):
    """an object's pairs as a dict: a key given twice is refused (linear: a set of the keys seen), and so is a key that
    could not be echoed safely in a message (a lone surrogate, a control character)."""
    seen = set()
    for k, _ in pairs:
        if _unsafe(k):
            raise _Bad("a key holds a lone surrogate or a control character")
        if k in seen:
            raise _Bad(f"key `{k[:80]}` given twice")
        seen.add(k)
    return dict(pairs)


def _unsafe(v, allowed=frozenset()):
    """why v cannot reach an entry, an id or a comment as it is, else None: a lone surrogate (it has no UTF-8 form), or
    a control character not in allowed."""
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return "want text without a lone surrogate"
    if any((ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f) and ch not in allowed for ch in v):
        return "want text without control characters"
    return None


def _depth(text):
    """the deepest nesting of arrays and objects in JSON text, brackets inside strings not counted (linear)."""
    depth = deepest = 0
    in_str = escaped = False
    for ch in text:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            deepest = max(deepest, depth)
        elif ch in "]}":
            depth -= 1
    return deepest


def _no_constant(name):
    raise _Bad(f"`{name}` is not JSON")


def check(raw, text):
    """the facts in raw (the command's stdout, bytes) for a file whose text is text, validated: ParserError otherwise."""
    try:
        body = raw.decode("utf-8")
        if _depth(body) > MAX_DEPTH:
            raise RecursionError
        doc = json.loads(body, object_pairs_hook=_no_dupes, parse_constant=_no_constant)
    except UnicodeDecodeError as e:
        raise ParserError(f"printed invalid JSON: not UTF-8 ({e.reason} at byte {e.start})") from None
    except _Bad as e:
        raise ParserError(f"printed invalid JSON: {e}") from None
    except ValueError as e:
        raise ParserError(f"printed invalid JSON: {e}") from None
    except RecursionError:
        raise ParserError("printed invalid JSON: nested too deep") from None
    try:
        return _facts(doc, text.count("\n") + 1)
    except _Bad as e:
        raise ParserError(f"printed facts the schema refuses: {e}") from None


def _obj(v, field, keys):
    if not isinstance(v, dict):
        raise _Bad(f"{field}: want an object")
    for k in v:
        if k not in keys:
            raise _Bad(f"{field}.{k}: unknown key")
    for k in keys:
        if k not in v:
            raise _Bad(f"{field}.{k}: missing")
    return v


def _list(v, field):
    if not isinstance(v, list):
        raise _Bad(f"{field}: want a list")
    if len(v) > MAX_ITEMS:
        raise _Bad(f"{field}: more than {MAX_ITEMS} entries")
    return v


def _str(v, field, null=False, allowed=frozenset()):
    """a string with something in it besides whitespace; allowed: the control characters it may hold (a multi-line
    assert's text, a parse error's message: tab and line ends)."""
    if v is None and null:
        return None
    if not isinstance(v, str) or not v.strip():
        raise _Bad(f"{field}: want a non-empty string" + (" or null" if null else ""))
    if len(v) > MAX_TEXT:
        raise _Bad(f"{field}: longer than {MAX_TEXT} characters")
    why = _unsafe(v, allowed)
    if why:
        raise _Bad(f"{field}: {why}")
    return v


MULTILINE = frozenset(map(chr, (9, 10, 13)))  # tab, line feed, carriage return


def _line(v, field, n_lines, start=1):
    if type(v) is not int or not start <= v <= n_lines:
        raise _Bad(f"{field}: want a whole number from {start} to {n_lines}")
    return v


def _span(d, field, n_lines):
    first = _line(d["line"], field + ".line", n_lines)
    return first, _line(d["end_line"], field + ".end_line", n_lines, first)


def _facts(doc, n_lines):
    _obj(doc, "facts", TOP)
    if type(doc["format"]) is not int or doc["format"] != FORMAT:
        raise _Bad(f"format: want {FORMAT}")
    out = {k: [] for k in TOP[2:]}
    pe = doc["parse_error"]
    if pe is not None:
        _obj(pe, "parse_error", ("line", "message"))
        out["parse_error"] = (_line(pe["line"], "parse_error.line", n_lines), _str(pe["message"], "parse_error.message", allowed=MULTILINE))
    else:
        out["parse_error"] = None
    spans = _tests(doc, n_lines, out)
    _asserts(doc, n_lines, out, spans)
    _skips(doc, n_lines, out)
    return out


def _tests(doc, n_lines, out):
    """the facts' tests, into out; returns spans, for _asserts"""
    spans = {}  # test name: [(line, end_line)], to place each assert in its test
    for i, t in enumerate(_list(doc["tests"], "tests")):
        f = f"tests[{i}]"
        _obj(t, f, ("name", "line", "end_line", "markers", "body", "calls"))
        line, end = _span(t, f, n_lines)
        markers = _list(t["markers"], f + ".markers")
        for j, m in enumerate(markers):
            if m not in MARKERS:
                raise _Bad(f"{f}.markers[{j}]: want ignore, only or should_panic")
            if m in markers[:j]:
                raise _Bad(f"{f}.markers[{j}]: `{m}` given twice")
        body = t["body"]
        if body is not None:
            if not isinstance(body, list) or len(body) != 2:
                raise _Bad(f"{f}.body: want null or [first, last]")
            b0 = _line(body[0], f + ".body[0]", end, line)
            body = (b0, _line(body[1], f + ".body[1]", end, b0))
        calls = {_str(c, f"{f}.calls[{j}]") for j, c in enumerate(_list(t["calls"], f + ".calls"))}
        name = _str(t["name"], f + ".name")
        spans.setdefault(name, []).append((line, end))
        out["tests"].append((name, line, end, list(markers), body, calls))
    return spans


def _asserts(doc, n_lines, out, spans):
    """the facts' asserts, into out"""
    for i, a in enumerate(_list(doc["asserts"], "asserts")):
        f = f"asserts[{i}]"
        _obj(a, f, ("line", "test", "owner", "kind", "left", "right", "text"))
        test = _str(a["test"], f + ".test", null=True)
        if test is not None and test not in spans:
            raise _Bad(f"{f}.test: `{test}` is not a name in tests")
        line = _line(a["line"], f + ".line", n_lines)
        if test is not None and not any(b <= line <= e for b, e in spans[test]):
            where = ", ".join(f"lines {b} to {e}" for b, e in spans[test][:5])
            raise _Bad(f"{f}.line: {line} is outside test `{test}` ({where})")
        kind = a["kind"]
        if kind not in KINDS:
            raise _Bad(f"{f}.kind: want eq, ne or other")
        if kind == "other":
            if a["left"] is not None or a["right"] is not None:
                raise _Bad(f"{f}: kind other has no operands: want left and right null")
            left = right = None
        else:
            left, right = (_str(a[k], f"{f}.{k}", allowed=MULTILINE) for k in ("left", "right"))
        out["asserts"].append((line, test, _str(a["owner"], f + ".owner", null=True),
                               kind, left, right, _str(a["text"], f + ".text", allowed=MULTILINE)))


def _skips(doc, n_lines, out):
    """the facts' suppressions and mutation skips, into out"""
    for i, s in enumerate(_list(doc["suppressions"], "suppressions")):
        f = f"suppressions[{i}]"
        _obj(s, f, ("line", "end_line", "kind", "lints", "reason"))
        if not isinstance(s["reason"], bool):
            raise _Bad(f"{f}.reason: want true or false")
        out["suppressions"].append((*_span(s, f, n_lines), _str(s["kind"], f + ".kind"), _str(s["lints"], f + ".lints"),
                                    s["reason"]))
    for i, s in enumerate(_list(doc["mutation_skips"], "mutation_skips")):
        f = f"mutation_skips[{i}]"
        _obj(s, f, ("line", "end_line", "marker"))
        out["mutation_skips"].append((*_span(s, f, n_lines), _str(s["marker"], f + ".marker")))
