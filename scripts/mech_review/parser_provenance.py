"""Where an adapter file's parser program came from (#161, docs/adr/0002): it must be one the declared, pinned package
itself installed, as its installer's own record in the install dir says. A dependency's program there, or the
environment's (a venv's `pip`), is refused, named; so are the interpreters, shells and launchers of programs.py, by the
program's name and by the name of the file its links lead to.

What is read, per installer:
  pip    the package's `*.dist-info/RECORD`: a row whose first field is the program's path from site-packages
  npm    `node_modules/<package>/package.json`: the program is a name npm gives its `bin`, `.bin/<name>`
         links to that path in the package
  cargo  `.crates2.json`: the crate's entry lists the program in `bins`
  gem    `specifications/<package>-<version>.gemspec`: `s.executables` lists the program
  go     nothing: `go install` keeps no record; the program has the one name it builds from the package path
PR code can write the install dir before the engine reads it (red-first), so a record is hostile input: it is read with
the format's own reader (csv, json; a gemspec by the lines rubygems writes), never run, at most MAX_RECORD bytes of a
pip RECORD and MAX_SMALL of any other, MAX_FOUND records a check. Whatever does not read is a refusal, never a
traceback. A forged record that reads well is believed: a limit the ADR states."""
import csv
import io
import json
import os
import posixpath
import re

from . import programs

MAX_RECORD = 8 * 1024 * 1024  # bytes: tensorflow-cpu 2.16.1's wheel RECORD is 1.2 MiB, about twice that installed
MAX_SMALL = 1024 * 1024  # bytes: a package.json, .crates2.json or gemspec is some KiB
MAX_FOUND = 8  # records of one package, or pythons of one venv: an install leaves one, a venv remade by a newer python two


class _Refused(Exception):
    """why the program is not the package's: the message, without the package (the caller names it)."""


def refused(parser, top, program, read):
    """None when program, in the install dir top, is one parser's package installed; else why not. read(path, cap) gives
    (a regular file's bytes, None), (None, None) when there is none, or (None, why not): parser_cmd's bounded read."""
    name, real = os.path.basename(program), os.path.realpath(program)
    if programs.launcher(real):  # the program itself when it is no link; a link's own name was held to the list at load
        return f"`{name}` resolves to {real}, an interpreter, shell or launcher: it runs what it is given"
    try:
        CHECKS[parser["installer"]](parser["package"], parser["version"], top, program, name, read)
    except _Refused as e:
        return str(e)
    return None


def _read(read, path, cap=MAX_SMALL):
    raw, why = read(path, cap)
    if raw is None:
        raise _Refused(f"its install record {path} cannot be read: {why}" if why else f"no install record {path}")
    return raw


def _found(where, pattern):
    """the paths in the dir where whose names match pattern, sorted; none when there is no such dir."""
    names = []
    try:
        with os.scandir(where) as entries:
            for e in entries:
                if re.fullmatch(pattern, e.name):
                    names.append(e.name)
                    if len(names) > MAX_FOUND:
                        raise _Refused(f"more than {MAX_FOUND} install records in {where}")
    except FileNotFoundError:
        pass
    except OSError as e:
        raise _Refused(f"its install records in {where} cannot be read: {e.strerror or e}") from None
    return [os.path.join(where, n) for n in sorted(names)]


def _pip(package, version, top, program, name, read):
    # a venv's site-packages: CPython's, PyPy's (3.8 on), and Windows'
    sites = [os.path.join(d, "site-packages") for d in _found(os.path.join(top, "lib"), r"(?:python|pypy)[0-9].*")]
    sites.append(os.path.join(top, "Lib", "site-packages"))
    own = "[-_.]+".join(map(re.escape, re.split(r"[-_.]+", package)))  # any spelling of the name (PEP 503)
    infos = [d for site in sites for d in _found(site, rf"(?i:{own})-[^-]+\.dist-info")]
    if not infos:
        raise _Refused(f"no install record: no {package} dist-info in the venv's site-packages under {top}")
    for info in infos:
        path = os.path.join(info, "RECORD")
        want = os.path.relpath(program, os.path.dirname(info)).replace(os.sep, "/")  # as pip writes it on every OS
        rows = csv.reader(io.TextIOWrapper(io.BytesIO(_read(read, path, MAX_RECORD)), "utf-8", newline=""), strict=True)
        listed = False
        try:
            for row in rows:  # all of it, so that a record that breaks off later is refused too
                listed = listed or row[:1] == [want]
        except (csv.Error, UnicodeDecodeError) as e:
            raise _Refused(f"its install record {path} is no CSV: {e}") from None
        if listed:
            return
    raise _Refused(f"its install record {path} does not list `{want}`")


def _json(read, path):
    """the JSON object in the file at path."""
    try:
        got = json.loads(_read(read, path))
    except RecursionError:
        raise _Refused(f"its install record {path} is not JSON: nested too deep") from None
    except ValueError:  # not JSON, not UTF-8, a number past Python's digit limit
        raise _Refused(f"its install record {path} is not JSON") from None
    if not isinstance(got, dict):
        raise _Refused(f"its install record {path} is not a JSON object")
    return got


def _npm(package, version, top, program, name, read):
    where = os.path.join(top, "node_modules", *package.split("/"))
    path = os.path.join(where, "package.json")
    bins = _json(read, path).get("bin")
    # what npm links is its own reading of `bin` (npm-normalize-package-bin): a path is named after the package, a list's
    # after themselves; a name is its last part, `\` and `:` read as `/`; a path is one from the package's root (`./x`,
    # `/x` and `../x` are all `<package>/x`), dropped when it is no text or empty; the last of one name wins
    pairs = bins.items() if isinstance(bins, dict) else ()
    if isinstance(bins, str):
        pairs = [(package, bins)]
    elif isinstance(bins, list):
        pairs = [(b, b) for b in bins if isinstance(b, str)]
    target = ""
    for key, to in pairs:
        if isinstance(to, str) and re.split(r"[\\:/]", key.rstrip("\\:/"))[-1] == name:
            target = posixpath.normpath("/" + to.replace("\\", "/")).lstrip("/") or target
    if not target:
        raise _Refused(f"its install record {path} lists no bin `{name}`")
    want = os.path.join(where, target)
    try:
        link = os.path.normpath(os.path.join(os.path.dirname(program), os.readlink(program)))
    except OSError:
        link = None
    if link != os.path.normpath(want):
        raise _Refused(f"{program} is not npm's link to the bin its install record {path} lists")


def _cargo(package, version, top, program, name, read):
    path = os.path.join(top, ".crates2.json")
    installs = _json(read, path).get("installs")
    for crate, got in installs.items() if isinstance(installs, dict) else ():  # `<crate> <version> (<source>)`
        bins = got.get("bins") if isinstance(got, dict) else None
        if crate.split(" ")[0] == package and isinstance(bins, list) and name in bins:
            return
    raise _Refused(f"its install record {path} lists no bin `{name}` of crate {package}")


# one line of a gemspec as rubygems writes it (Specification#to_ruby): Ruby's inspect of each name, an escape for a
# quote, a backslash and what is not ASCII, so a line break is never in a name
_NAME = r'"([^"\\]*(?:\\.[^"\\]*)*)"(?:\.freeze)?'
_EXECUTABLES = re.compile(rf"  s\.executables = \[{_NAME}(?:, {_NAME})*\]")


def _gem(package, version, top, program, name, read):
    where = os.path.join(top, "specifications")
    release = re.escape(re.sub(r"(?:\.0+)+$", "", version))  # 1.0 installs 1.0.0: rubygems' equal versions
    specs = _found(where, rf"{re.escape(package)}-{release}(?:\.0+)*(?:-[\w.-]+)?\.gemspec")  # `-<platform>` last
    if not specs:
        raise _Refused(f"no install record: no {package}-{version}.gemspec in {where}")
    for path in specs:
        lines = _read(read, path).decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
        if not any(ln in (f'  s.name = "{package}"', f'  s.name = "{package}".freeze') for ln in lines):
            continue  # another gem, whose name starts as this one's file name does
        for m in filter(None, map(_EXECUTABLES.fullmatch, lines)):
            if name in re.findall(_NAME, m.group()):
                return
    raise _Refused(f"its install record {path} lists no executable `{name}` of gem {package}")


def _go(package, version, top, program, name, read):
    parts = package.split("/")
    # cmd/go's rule: the path's last part, or the one before a major version (`yq/v4` builds yq)
    want = parts[-2] if re.fullmatch(r"v(?:[2-9]|[1-9][0-9]+)", parts[-1]) else parts[-1]
    if name not in (want, want + ".exe"):
        raise _Refused(f"`go install` builds one program from it, `{want}`, not `{name}`")


CHECKS = {"pip": _pip, "npm": _npm, "cargo": _cargo, "gem": _gem, "go": _go}
