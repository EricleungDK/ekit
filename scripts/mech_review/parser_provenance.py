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
The records are read as data, never run. Both `bin/` and Windows' `Scripts/` layouts: a path is compared as the
platform compares it (os.path.normcase)."""
import csv
import glob
import json
import os
import re

WIN = os.name == "nt"  # npm writes shims, not links, on Windows; a seam the tests set
SHIM = re.compile(r"\.(?:exe|cmd|bat|ps1)$", re.I)  # Windows' forms of a program a package installs


def refused(prefix, installer, package, version, program):
    """None when program (a path in the install dir prefix) is one the declared package installed, as installer's record
    says; else why not, naming the program, the package and the record read."""
    name = os.path.basename(program)
    why = CHECKS[installer](prefix, package, program, name)
    if why is None:
        return None
    return (f"`{name}` is not a program the declared package installed ({installer} {package} {version}): {why}; the "
            f"parser is a program of the package itself, never a dependency's or the environment's")


def _same(a, b):
    return os.path.normcase(os.path.normpath(os.path.abspath(a))) == os.path.normcase(os.path.normpath(os.path.abspath(b)))


def _pip_key(name):
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503's normalized name


def _pip(prefix, package, program, name):
    sites = glob.glob(os.path.join(glob.escape(prefix), "lib", "python*", "site-packages")) + \
        glob.glob(os.path.join(glob.escape(prefix), "Lib", "site-packages"))
    infos = [os.path.join(s, d) for s in sites for d in sorted(os.listdir(s))
             if d.endswith(".dist-info") and _pip_key(d[:-len(".dist-info")].rpartition("-")[0]) == _pip_key(package)]
    records = [os.path.join(d, "RECORD") for d in infos if os.path.isfile(os.path.join(d, "RECORD"))]
    if not records:
        return f"no install record (no {package} dist-info with a RECORD in the venv's site-packages)"
    for rec in records:
        site = os.path.dirname(os.path.dirname(rec))
        try:
            with open(rec, encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
        except (OSError, UnicodeDecodeError, csv.Error) as e:
            return f"its install record {rec} does not read ({e})"
        if any(row and _same(os.path.join(site, row[0]), program) for row in rows):
            return None
    return f"its install record ({', '.join(records)}) does not list {program}"


def _npm(prefix, package, program, name):
    pkg = os.path.join(prefix, "node_modules", *package.split("/"))
    try:
        with open(os.path.join(pkg, "package.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except (OSError, ValueError) as e:
        return f"no install record ({os.path.join(pkg, 'package.json')} does not read: {getattr(e, 'strerror', None) or e})"
    bins = meta.get("bin") if isinstance(meta, dict) else None
    if isinstance(bins, str):
        bins = {package.rpartition("/")[2]: bins}
    if not isinstance(bins, dict):
        bins = {}
    key = SHIM.sub("", name) if WIN else name
    target = bins.get(key)
    if not isinstance(target, str):
        return f"its package.json names no such bin ({', '.join(sorted(map(str, bins))) or 'none'})"
    if WIN and not os.path.islink(program):
        return None  # npm's shim on Windows: a file that runs the bin, by its name
    if not os.path.islink(program) or not _same(os.path.realpath(program), os.path.realpath(os.path.join(pkg, target))):
        return f"{program} is not npm's link to the package's bin `{target}`"
    return None


def _cargo(prefix, package, program, name):
    path = os.path.join(prefix, ".crates2.json")
    try:
        with open(path, encoding="utf-8") as f:
            installs = json.load(f).get("installs")
    except (OSError, ValueError, AttributeError) as e:
        return f"no install record ({path} does not read: {getattr(e, 'strerror', None) or e})"
    if not isinstance(installs, dict):
        return f"no install record ({path} has no installs)"
    mine = [v for k, v in installs.items() if isinstance(k, str) and k.split(" ", 1)[0] == package]
    if not mine:
        return f"no install record ({path} lists no crate {package})"
    if any(isinstance(v, dict) and isinstance(v.get("bins"), list) and name in v["bins"] for v in mine):
        return None
    return f"its install record ({path}) lists no bin {name} for it"


EXECUTABLES = re.compile(r"^\s*s\.executables\s*=\s*\[(.*)\]\s*$", re.M)
QUOTED = re.compile(r'\s*"((?:[^"\\]|\\.)*)"(?:\.freeze)?\s*(?:,|$)')


def _gem(prefix, package, program, name):
    specs = sorted(p for p in glob.glob(os.path.join(glob.escape(prefix), "specifications", "*.gemspec"))
                   if re.fullmatch(re.escape(package) + r"-[0-9][^/\\]*\.gemspec", os.path.basename(p)))
    if not specs:
        return f"no install record (no {package}-<version>.gemspec in {os.path.join(prefix, 'specifications')})"
    for spec in specs:
        try:
            with open(spec, encoding="utf-8") as f:
                m = EXECUTABLES.search(f.read())
        except (OSError, UnicodeDecodeError) as e:
            return f"its install record {spec} does not read ({e})"
        names = [q.group(1) for q in QUOTED.finditer(m.group(1))] if m else []
        if (SHIM.sub("", name) if WIN else name) in names:
            return None
    return f"its install record ({', '.join(specs)}) lists no executable {name}"


def go_name(package):
    """the name `go install <package>@<version>` gives the program it builds (cmd/go's rule, without `.exe`)."""
    parts = package.split("/")
    if len(parts) > 1 and re.fullmatch(r"v(?:[2-9]|[1-9][0-9]+)", parts[-1]):
        return parts[-2]
    return parts[-1]


def _go(prefix, package, program, name):
    want = go_name(package) + (".exe" if WIN else "")
    if name == want:
        return None
    return f"go install builds one program for it, `{want}` (go keeps no install record: its name is the package path's)"


CHECKS = {"pip": _pip, "npm": _npm, "cargo": _cargo, "gem": _gem, "go": _go}
