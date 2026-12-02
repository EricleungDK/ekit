"""Where an adapter file's parser program came from (#107, docs/adr/0002): an allowlist by provenance. The program run
as `[parser].command` must be one the declared, pinned package itself installed, as its installer recorded it in the
package's install dir; a program the install dir holds that the package did not install (a dependency's program, the
venv's own `python` or `pip`) is refused, named.

What each installer records (the install dir is parser_cmd.prefix: one per installer, package and version):
  pip    the package's `<name>-<version>.dist-info/RECORD` in the venv's site-packages (`lib/python*/site-packages`, on
         Windows `Lib/site-packages`): every file pip wrote for it, the console and GUI scripts in `bin/` (`Scripts/`)
         among them. The program must be a RECORD entry of the package's own dist-info.
  npm    the package's own `node_modules/<package>/package.json`: its `bin` (a path, named after the package, or a map of
         names to paths). The program's name must be a key there, and the `node_modules/.bin` entry the link npm makes
         to that path (on Windows, where npm writes `.cmd`/`.ps1` shims rather than links, the name alone).
  cargo  `.crates2.json` in the install root (`cargo install --root`): per installed crate, the bins it put in `bin/`.
  gem    the package's `specifications/<name>-<version>.gemspec`, as rubygems writes it (`s.executables = [...]`).
  go     no install record: `go install <path>@<version>` builds the one main package it names, never a dependency's,
         into `$GOBIN`, named by cmd/go's rule (the path's last element; the one before it when that is a major
         version `v2`, `v3`, ...; `.exe` on Windows). The program must have that name.
The records are read as data, never run, and as hostile input (#107 review: PR code can write the parser home before the
engine reads it): only a regular file is read (links followed; a FIFO, a device, a dir, a link loop is named, never
opened or read), at most MAX_RECORD bytes for a pip RECORD and MAX_SMALL_RECORD for the others, MAX_RECORDS records a
check, as UTF-8, a JSON record nested at most MAX_DEPTH deep, in time linear in the record and bounded memory (see
_lists, _quoted), and no read raises out of refused(): each failure is a named refusal. A pip RECORD row is compared
with the wanted path as a string, exactly as pip writes it (`/` between parts; on a Windows host a backslash too, and any ASCII
case); npm's link is compared by its real path, a path the platform folds (os.path.normcase)."""
import codecs
import csv
import json
import os
import re
import stat
import unicodedata

from . import programs

SHIM = re.compile(r"\.(?:exe|cmd|bat|ps1)$", re.I)  # Windows' forms of a program a package installs


def _win():
    """the host is Windows (npm writes shims there, not links; programs end in `.exe`): programs.WINDOWS_HOST, the one
    seam the tool rule asks too (review N8)."""
    return programs.WINDOWS_HOST


# a record opens read-only, never blocking (a FIFO swapped in after the check), never as a controlling terminal
OPEN_FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0)
# bytes: a record past its cap is refused unread (#107 review round 5: the cap bounds a check's time and memory). A pip
# RECORD: tensorflow-cpu 2.16.1's wheel RECORD is 1.2 MiB (about twice that installed, with its .pyc rows); a
# package.json, .crates2.json or gemspec: bundler's gemspec is 12 KiB, a package.json some KiB
MAX_RECORD = 8 * 1024 * 1024
MAX_SMALL_RECORD = 1024 * 1024
MAX_RECORDS = 4  # records read per check: an install writes one; more (many forms of one version) is refused unread
MAX_DEPTH = 64  # nested arrays and objects in a JSON record (package.json, .crates2.json nest about 4 deep)


class _Unread(Exception):
    """a record that does not read: the message names the file and why."""


class _Missing(_Unread):
    """no record at all where the installer keeps it."""


MAX_WHY = 1000  # characters of a refusal: one line, whatever the hostile names and records hold (review N4)
ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t", "\\": "\\\\"}
HIDDEN = ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp")  # control, format, surrogate, private use, unassigned, line breaks


def _line(text):
    """text as one bounded line. Each character that hides or breaks text is an escape, never kept: a control character
    (Cc: C0, DEL, C1), a format character (Cf: U+202E, U+2066, U+200B: text that reads otherwise than it is), a lone
    surrogate (Cs: a name that is not UTF-8, which a strict encoder cannot print), a private-use or unassigned code point
    (Co, Cn: shown as nothing, or as anything), U+2028, U+2029; a backslash is escaped too, so every escape is one
    (`\\n`, `\\\\`, `\\uXXXX`, `\\UXXXXXXXX`). At most MAX_WHY characters: a longer line is cut before the escape that
    would cross the limit and ends in `\u2026`. Only as much text is read as the cut can keep (cost bounded by MAX_WHY)."""
    out, n = [], 0
    for c in text[:MAX_WHY]:  # every character shows as at least one: past MAX_WHY the line is cut anyway
        if c in ESCAPES:
            piece = ESCAPES[c]
        elif unicodedata.category(c) in HIDDEN:
            piece = f"\\u{ord(c):04x}" if ord(c) <= 0xFFFF else f"\\U{ord(c):08x}"
        else:
            piece = c
        out.append(piece)
        n += len(piece)
    if n <= MAX_WHY and len(text) <= MAX_WHY:
        return "".join(out)
    kept, n = [], 0
    for piece in out:
        if n + len(piece) > MAX_WHY - 1:
            break
        kept.append(piece)
        n += len(piece)
    return "".join(kept) + "\u2026"


def refused(prefix, installer, package, version, program):
    """None when program (a path in the install dir prefix) is one the declared package installed, as installer's record
    says; else why not, naming the program, the package and the record read: one line of at most MAX_WHY characters.
    Never raises."""
    why = _refused(prefix, installer, package, version, program)
    return None if why is None else _line(why)


def _refused(prefix, installer, package, version, program):
    name = os.path.basename(program)
    real = os.path.realpath(program)
    # review F4: the deny list is a second check for the parser too: by the resolved program and where its links lead
    if programs.launcher(name) or programs.launcher(real):
        return (f"`{name}` resolves to {real}, an interpreter, shell or launcher: it runs what it is given; the parser is "
                f"a program of the package itself")
    # a link may lead within the install dir (npm's .bin link into the package), never out of it (/bin/sh, a venv's
    # python linked to the system's)
    if not _under(real, os.path.realpath(prefix)):
        return (f"`{name}` resolves to {real}, outside the install dir {prefix}: the parser is a program of the package "
                f"itself")
    try:
        why = CHECKS[installer](prefix, package, version, program, name)
    except _Missing as e:
        why = f"no install record ({e})"
    except _Unread as e:
        why = f"its install record does not read ({e})"
    except Exception as e:  # noqa: BLE001 - the install dir is hostile input: any failure is a refusal, named
        why = f"its install record does not read ({type(e).__name__}: {str(e)[:200]})"
    if why is None:
        return None
    return (f"`{name}` is not a program the declared package installed ({installer} {package} {version}): {why}; the "
            f"parser is a program of the package itself, never a dependency's or the environment's")


def _read(path, cap):
    """the bytes of the regular file at path (links followed), at most cap; _Unread otherwise. A FIFO or a device
    is never opened (and the open does not block, should one appear between the check and the open)."""
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            raise _Unread(f"{path} is not a regular file")
        fd = os.open(path, OPEN_FLAGS)
    except FileNotFoundError as e:
        raise (_Missing if not os.path.lexists(path) else _Unread)(f"{path}: {e.strerror or e}") from None
    except OSError as e:
        raise _Unread(f"{path}: {e.strerror or e}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Unread(f"{path} is not a regular file")
        if st.st_size > cap:
            raise _Unread(f"{path} is over {cap} bytes")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(cap + 1)
    except OSError as e:
        raise _Unread(f"{path}: {e.strerror or e}") from None
    finally:
        os.close(fd)
    if len(data) > cap:
        raise _Unread(f"{path} is over {cap} bytes")
    return data


def _text(path, cap=MAX_SMALL_RECORD):
    try:
        return _read(path, cap).decode("utf-8")
    except UnicodeDecodeError as e:
        raise _Unread(f"{path} is not UTF-8 ({e.reason} at byte {e.start})") from None


def _json(path):
    """the JSON value of the file at path: nested at most MAX_DEPTH deep, counted here, never by the interpreter."""
    text = _text(path)
    depth = deepest = 0
    in_str = escaped = False
    for ch in text:
        if in_str:
            escaped, in_str = (False, True) if escaped else (ch == "\\", ch != '"')
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            deepest = max(deepest, depth)
            if deepest > MAX_DEPTH:
                raise _Unread(f"{path} is nested more than {MAX_DEPTH} deep")
        elif ch in "]}":
            depth -= 1
    try:
        return json.loads(text)
    except ValueError as e:
        raise _Unread(f"{path} is not JSON ({e})") from None


def _too_many(n, package, version):
    return f"{n} install records of {package} {version}, more than {MAX_RECORDS} (an install writes one)"


MAX_ENTRIES = 100000  # names a scan of site-packages or specifications/ reads: a large venv holds some thousands


def _listdir(path):
    """the sorted names in the dir at path, at most MAX_ENTRIES (a dir with more is refused, named, past that many: the
    scan stops there, so its cost is bounded whatever the dir holds); _Unread otherwise."""
    names = []
    try:
        with os.scandir(path) as it:
            for entry in it:
                if len(names) == MAX_ENTRIES:
                    raise _Unread(f"{path} holds more than {MAX_ENTRIES} entries")
                names.append(entry.name)
    except OSError as e:
        raise _Unread(f"{path}: {e.strerror or e}") from None
    return sorted(names)


def _under(path, top):
    """path is top or lies under it, as the platform compares paths."""
    path, top = os.path.normcase(path), os.path.normcase(top).rstrip(os.sep)
    return path == top or path.startswith(top + os.sep)


def _same(a, b):
    return os.path.normcase(os.path.normpath(os.path.abspath(a))) == os.path.normcase(os.path.normpath(os.path.abspath(b)))


MAX_PYTHONS = 8  # lib/python* dirs a venv check scans: a venv has one


def _pythons(lib):
    """the `python*` dirs in a venv's lib dir (none when it has no lib dir), at most MAX_PYTHONS; _Unread past that."""
    names = [d for d in _listdir(lib) if d.startswith("python")] if os.path.isdir(lib) else []
    if len(names) > MAX_PYTHONS:
        raise _Unread(f"{lib} holds more than {MAX_PYTHONS} python* dirs")
    return names


def _pip_key(name):
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503's normalized name


PEP440 = re.compile(r"([0-9]+(?:\.[0-9]+)*)(?:(a|b|rc)([0-9]+))?(?:\.post([0-9]+))?(?:\.dev([0-9]+))?")


def _pip_version(v):
    """a version as PEP 440 compares it ((release without trailing zeros, pre, post, dev)), for the forms the pinned
    version takes (adapter_file); None for any other form (an epoch, a local part), which is never taken as equal."""
    m = PEP440.fullmatch(v.lower())
    if not m:
        return None
    release = [int(x) for x in m.group(1).split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    return (tuple(release), m.group(2), m.group(3) and int(m.group(3)), m.group(4) and int(m.group(4)),
            m.group(5) and int(m.group(5)))


def _pip(prefix, package, version, program, name):
    sites = [os.path.join(prefix, "lib", d, "site-packages") for d in _pythons(os.path.join(prefix, "lib"))]
    sites = [d for d in sites + [os.path.join(prefix, "Lib", "site-packages")] if os.path.isdir(d)]
    infos = [(os.path.join(s, d), d[:-len(".dist-info")].rpartition("-")[2]) for s in sites for d in _listdir(s)
             if d.endswith(".dist-info") and _pip_key(d[:-len(".dist-info")].rpartition("-")[0]) == _pip_key(package)]
    pinned = _pip_version(version)
    # review N5: the package's dist-info at the pinned version, compared as PEP 440 does (1.0 == 1.0.0); a form this
    # cannot compare (an epoch, a local part) is not the pinned version
    other = [v for _, v in infos if pinned is None or _pip_version(v) != pinned]
    infos = [d for d, v in infos if pinned is not None and _pip_version(v) == pinned]
    records = [os.path.join(d, "RECORD") for d in infos if os.path.lexists(os.path.join(d, "RECORD"))]
    if not records:
        if other:
            return f"no install record at version {version} (the venv's site-packages holds {package} at " \
                   f"{', '.join(other)})"
        return f"no install record (no {package} dist-info with a RECORD in the venv's site-packages)"
    if len(records) > MAX_RECORDS:
        return _too_many(len(records), package, version)
    unread = []
    for rec in records:  # every record of the package: one that lists the program is enough; else the first unread
        try:
            data = _read(rec, MAX_RECORD)
            _utf8(data, rec)
            if _lists(data, os.path.dirname(os.path.dirname(rec)), program):
                return None
        except csv.Error as e:
            unread.append(f"{rec} is not a RECORD ({e})")
        except _Unread as e:
            unread.append(str(e))
    if unread:
        return f"its install record does not read ({unread[0]})"
    return f"its install record ({', '.join(records)}) does not list {program}"


def _utf8(data, path):
    """_Unread unless data is UTF-8, checked a MiB at a time: no string of the whole record is built (a record of wide
    characters would take 4 bytes a character as one)."""
    check = codecs.getincrementaldecoder("utf-8")()
    step = 1024 * 1024
    for i in range(0, len(data) + 1, step):
        try:
            check.decode(data[i:i + step], final=i + step >= len(data))
        except UnicodeDecodeError as e:
            raise _Unread(f"{path} is not UTF-8 ({e.reason})") from None  # no offset: a chunk's may be off by 3


MAX_ROW = 64 * 1024  # bytes of the RECORD row that names the program: pip writes a path, a hash and a size


def _lists(data, site, program):
    """True when a row of the RECORD data (bytes, pip's CSV) names program as its whole first field, relative to site
    as pip writes it (`../../../bin/x`, `/` between parts; quoted, `"../../../bin/x"`, when it holds a comma, quote or
    line break). Each place the wanted path occurs is checked with the bytes around it, in O(1), before any row is
    read: it must start a row outside any quoted field (the quotes before it are counted as the search goes, once), and
    the field must end right after it (unquoted: `,` or the row end; quoted: the closing `"`, then `,` or the row end),
    so a field that only starts with the path (`"../../../bin/x\\ny"`, `x-gui`) is not it. The first such row, at
    most MAX_ROW bytes, is read as strict CSV: one that is not is the record's refusal (csv.Error); the rest of the
    record is not read (pip writes every row as CSV; whoever can write a bad row can write a clean record), so a bad
    row before or after the naming one does not matter. Linear in the data, bounded in memory: on a Windows host the
    bytes are folded first (ASCII lower case, then `\\` to `/`: two copies of the record), nothing else is copied but
    the one row (#107 review rounds 6 and 7)."""
    want = os.path.relpath(program, site).replace(os.sep, "/")
    if _win():  # unreached by pip today (parser_cmd installs into bin/); #108 adds the Windows Scripts/ layout
        want, data = want.lower(), data.lower().replace(b"\\", b"/")
    w = want.encode("utf-8")
    quotes, counted = 0, 0
    at = data.find(w)
    while at != -1:
        quoted = at > 0 and data[at - 1] == 0x22  # `"`
        start = at - 1 if quoted else at
        quotes += data.count(b'"', counted, start)
        counted = start
        after = at + len(w)
        if quoted:
            ends = data[after:after + 1] == b'"' and data[after + 1:after + 2] in (b",", b"\r", b"\n", b"")
        else:
            ends = data[after:after + 1] in (b",", b"\r", b"\n", b"")
        if ends and quotes % 2 == 0 and (start == 0 or data[start - 1] in (0x0A, 0x0D)):
            return _row(data, start) == want
        at = data.find(w, at + 1)
    return False


def _row(data, start):
    """the first field of the row at start, read as strict CSV, the row at most MAX_ROW bytes; csv.Error otherwise."""
    cut = data[start:start + MAX_ROW + 1]
    ends = [e for e in (cut.find(b"\n"), cut.find(b"\r")) if e != -1]
    end = min(ends) if ends else len(cut)
    if end > MAX_ROW:
        raise csv.Error(f"a row past {MAX_ROW} bytes")
    return next(csv.reader([cut[:end].decode("utf-8")], strict=True))[0]


def _npm(prefix, package, version, program, name):
    pkg = os.path.join(prefix, "node_modules", *package.split("/"))
    meta = _json(os.path.join(pkg, "package.json"))
    if not isinstance(meta, dict) or meta.get("version") != version:  # review N5: npm installs the exact version
        got = meta.get("version") if isinstance(meta, dict) else None
        return f"its package.json is not at version {version} (`version`: {json.dumps(got)[:80]})"
    bins = meta.get("bin")
    if isinstance(bins, str):
        bins = {package.rpartition("/")[2]: bins}
    if not isinstance(bins, dict):
        bins = {}
    key = SHIM.sub("", name) if _win() else name
    target = bins.get(key)
    if not isinstance(target, str):
        return f"its package.json names no such bin ({', '.join(sorted(map(str, bins))) or 'none'})"
    real = os.path.realpath(os.path.join(pkg, target))
    if not _under(real, os.path.realpath(pkg)):  # review F3: `../../bin/sh` or `/bin/sh` is no program of the package
        return f"its package.json bin `{target}` lies outside the package ({real})"
    if _win() and not os.path.islink(program):
        return None  # npm's shim on Windows: a file that runs the bin, by its name
    if not os.path.islink(program) or not _same(os.path.realpath(program), real):
        return f"{program} is not npm's link to the package's bin `{target}`"
    return None


def _cargo(prefix, package, version, program, name):
    path = os.path.join(prefix, ".crates2.json")
    got = _json(path)
    installs = got.get("installs") if isinstance(got, dict) else None
    if not isinstance(installs, dict):
        return f"no install record ({path} has no installs)"
    mine = [v for k, v in installs.items() if isinstance(k, str) and k.split(" ", 1)[0] == package]
    if not mine:
        return f"no install record ({path} lists no crate {package})"
    # review N5: `<name> <version> (<source>)` at the pinned version (cargo install --version is exact)
    mine = [v for k, v in installs.items() if isinstance(k, str) and k.split(" ")[:2] == [package, version]]
    if not mine:
        return f"no install record ({path} lists no crate {package} at version {version})"
    if any(isinstance(v, dict) and isinstance(v.get("bins"), list) and name in v["bins"] for v in mine):
        return None
    return f"its install record ({path}) lists no bin {name} for it"


# a gemspec's lines, as rubygems writes them (Specification#to_ruby; a CR before a line end is tolerated). Linear:
# `[ \t]` never crosses a line (`\s` under re.M does, and made each line start scan to the end: #107 review round 5),
# and the quoted names are read by _quoted in one pass
# the last `s.executables` line is the one Ruby keeps; it counts only in the form rubygems writes (a list, `.freeze` at
# most after it): anything else after the `]` (a comment, an expression) is no list of names
EXECUTABLES_LINE = re.compile(r"^[ \t]*s\.executables\b[^\n]*", re.M)
EXECUTABLES = re.compile(r"[ \t]*s\.executables[ \t]*=[ \t]*\[([^\]\n]*)\](?:\.freeze)?[ \t]*\r?")
SPEC_NAME = re.compile(r'^[ \t]*s\.name[ \t]*=[ \t]*"([^"\\\n]*)"(?:\.freeze)?[ \t]*\r?$', re.M)
SPEC_VERSION = re.compile(r'^[ \t]*s\.version[ \t]*=[ \t]*"([^"\\\n]*)"(?:\.freeze)?[ \t]*\r?$', re.M)


def _quoted(text):
    """the raw bodies of the double-quoted strings in text (one line: `s.executables = [...]`), escapes left as written
    (rubygems writes `fä` as `"f\\u00E4"`): a body with an escape never equals a plain name, and none is decoded. One
    pass: each quote is looked at once, an escaped one (after an odd run of backslashes) is part of its body, and an
    unclosed string ends the scan, so the cost is linear in the line (#107 review round 6: a pattern that skipped escaped
    quotes got out of step with the quotes after one)."""
    bodies, i = [], text.find('"')
    while i != -1:
        j = i + 1
        while True:
            k = text.find('"', j)
            if k == -1:
                return bodies
            run = k
            while run > i + 1 and text[run - 1] == "\\":
                run -= 1
            if (k - run) % 2 == 0:  # an even run of backslashes before it: the quote closes the string
                break
            j = k + 1
        bodies.append(text[i + 1:k])
        i = text.find('"', k + 1)
    return bodies


def _gem(prefix, package, version, program, name):
    # review F6: the package's own spec at the pinned version (`<name>-<version>.gemspec`, or a platform gem's
    # `<name>-<version>-<platform>.gemspec`), never a dependency whose name starts with the package's
    where = os.path.join(prefix, "specifications")
    own = re.compile(re.escape(package) + "-" + re.escape(version) + r"(?:-[A-Za-z0-9_.-]+)?\.gemspec")
    specs = [os.path.join(where, p) for p in _listdir(where) if own.fullmatch(p)] if os.path.lexists(where) else []
    if not specs:
        return f"no install record (no {package}-{version}.gemspec in {where})"
    if len(specs) > MAX_RECORDS:
        return _too_many(len(specs), package, version)
    other = []
    for spec in specs:
        text = _text(spec)
        # review N7: the spec names the package and the pinned version itself (`s.name`, `s.version`), so a gem named
        # `<package>-<version>-x` is never taken for a platform gem of the package
        got = tuple(m.group(1) if m else None for m in (SPEC_NAME.search(text), SPEC_VERSION.search(text)))
        if got != (package, version):
            other.append(f"{spec} names gem {got[0]} {got[1]}")
            continue
        lines = EXECUTABLES_LINE.findall(text)
        m = EXECUTABLES.fullmatch(lines[-1]) if lines else None
        names = _quoted(m.group(1)) if m else []
        if (SHIM.sub("", name) if _win() else name) in names:
            return None
    if len(other) == len(specs):
        return f"no install record of gem {package} {version} ({'; '.join(other)})"
    return f"its install record ({', '.join(specs)}) lists no executable {name}"


def go_name(package):
    """the name `go install <package>@<version>` gives the program it builds (cmd/go's rule, without `.exe`)."""
    parts = package.split("/")
    if len(parts) > 1 and re.fullmatch(r"v(?:[2-9]|[1-9][0-9]+)", parts[-1]):
        return parts[-2]
    return parts[-1]


def _go(prefix, package, version, program, name):
    want = go_name(package) + (".exe" if _win() else "")
    if name == want:
        return None
    return f"go install builds one program for it, `{want}` (go keeps no install record: its name is the package path's)"


CHECKS = {"pip": _pip, "npm": _npm, "cargo": _cargo, "gem": _gem, "go": _go}
