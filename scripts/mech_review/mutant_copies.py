"""The mutated copy of a large file, with the mutants of the functions the diff touches alone (#258). mutmut 3.8.1 writes a
whole copy of a function for each of its mutants, so a file of 150 KB becomes one of 30 MB; python 3.12 and 3.14 read a
file with f-strings in time that grows with the square of its size, and mutmut, the suite and each shard all read it. R3
runs only mutants of touched functions. Without these files mutmut makes its own, so nothing here is an error."""
import json
import os
import shutil
import time

from . import mutmut_results

LARGE = 40000  # bytes of a source: below it, starting python once more costs about what the smaller copy saves

# mutmut's own first steps, run by its python in the crate: the sources copied, the mutants generated, each file written
# as `mutmut run` writes it. mutmut then parses each whole file, to find a mutant that is no python; here each function's
# copy is parsed alone, and what is left of the file: the same answer, in time that grows with the size and no faster.
# The folder it runs in is dropped from the path first: a module there may have the name of one mutmut needs
GENERATE = r"""import ast, json, os, sys, types
if sys.path and sys.path[0] in ('', '.'):
    sys.path.pop(0)
from importlib.metadata import version
import mutmut.__main__ as mutmut
if version('mutmut') != '3.8.1':
    sys.exit(1)
mutmut.ast = types.SimpleNamespace(parse=lambda text: None)
os.makedirs('mutants', exist_ok=True)
mutmut.copy_src_dir()
mutmut.create_mutants(os.cpu_count() or 4)
for path in mutmut.walk_mutatable_files():
    copy = os.path.join('mutants', path)
    with open(copy, newline='') as f:
        lines = f.read().split('\n')
    with open(copy + '.spans') as f:
        spans = json.load(f)['spans']
    for name, (first, last) in spans.items():
        ast.parse(('class C:\n' if '\u01c1' in name else '') + '\n'.join(lines[first - 1:last]))
        lines[first - 1:last] = [''] * (last - first + 1)
    ast.parse('\n'.join(lines))
"""


def _large(source):
    return os.path.isfile(source) and os.path.getsize(source) >= LARGE


def _shrink(copy, outside):
    """empties the lines of a mutated file (copy) that hold mutants of functions outside the diff, and their entries in
    mutmut's tables. Every other line keeps its number (mutmut's `.spans` index says where a function is) and the file its
    time. False when the file cannot be read that way."""
    try:
        with open(copy + ".spans", encoding="utf-8") as f:
            spans = json.load(f)["spans"]
        with open(copy, "rb") as f:
            lines = f.read().split(b"\n")
        gone = {fn for fn in {name.rpartition("__mutmut_")[0] for name in spans} if outside(fn + "__mutmut_1")}
        for name, (first, last) in spans.items():
            fn, _, number = name.rpartition("__mutmut_")
            if fn in gone and number != "orig":
                lines[first - 1:last] = [b""] * (last - first + 1)
        entries = tuple(f"mutants_{fn}__mutmut['{fn}__mutmut_".encode() for fn in gone)
        text = b"\n".join(b"" if line.startswith(entries) else line for line in lines)
        made = os.stat(copy)
        with open(copy, "wb") as f:
            f.write(text)
        os.utime(copy, ns=(made.st_atime_ns, made.st_mtime_ns))
    except (OSError, ValueError, KeyError):
        return False
    return True


def keep_touched(runner, python, crate, version, paths, outside, budget):
    """before `mutmut run` lists the mutants of paths (crate-relative) in crate: has mutmut generate them, and keeps those
    of the functions that are not outside the diff (outside: a mutant's name -> bool). mutmut generates nothing again for
    a mutated file newer than its source, and lists every mutant from `.meta`, which is left as it is. Nothing happens
    when no source is large, for another mutmut, or when there is a `mutants` already (a shard given the baseline's). When
    a file is not all right, `mutants` goes, and mutmut starts afresh. python: the argv of mutmut's python, up to `-c`.
    Returns what is left of budget for that run, at least a second, in seconds (None: no budget)."""
    top = os.path.join(crate, "mutants")
    if version.strip() != mutmut_results.VERSION or os.path.lexists(top) or \
            not any(_large(os.path.join(crate, path)) for path in paths):
        return budget
    t0 = time.monotonic()
    rc, _ = runner(python + [GENERATE], crate, budget)
    if rc != 0 or not all(_shrink(os.path.join(top, path), outside) for path in paths):
        shutil.rmtree(top, ignore_errors=True)
    return None if budget is None else max(1.0, budget - (time.monotonic() - t0))
