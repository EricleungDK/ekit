"""The mutated copy of a large file, with the mutants of the functions the diff touches alone (#258). mutmut 3.8.1 writes a
whole copy of a function for each of its mutants, so a file of 150 KB becomes one of 30 MB; python 3.12 and 3.14 read a
file with f-strings in time that grows with the square of its size, and mutmut, the suite and each shard all read it. R3
runs only mutants of touched functions. Without these files mutmut makes its own, so nothing here is an error."""
import json
import os
from pathlib import Path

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


def large(source):
    return os.path.isfile(source) and os.path.getsize(source) >= LARGE


def shrink(copy, outside):
    """empties the lines of a mutated file (copy) that hold mutants of functions outside the diff (outside: a mutant's name
    -> bool), and their entries in mutmut's tables. Every other line keeps its number (mutmut's `.spans` index says where
    a function is) and the file its time. False when the file cannot be read that way."""
    try:
        spans = json.loads(Path(f"{copy}.spans").read_bytes())["spans"]
        lines = Path(copy).read_bytes().split(b"\n")
        gone = tuple(name[:-1] for name in spans if name.endswith("__mutmut_1") and outside(name))
        for name, (first, last) in spans.items():
            if name.startswith(gone) and not name.endswith("_orig"):
                lines[first - 1:last] = [b""] * (last - first + 1)
        entries = tuple(f"mutants_{fn[:-1]}['{fn}".encode() for fn in gone)
        made = os.stat(copy)
        Path(copy).write_bytes(b"\n".join(b"" if line.startswith(entries) else line for line in lines))
        os.utime(copy, ns=(made.st_atime_ns, made.st_mtime_ns))
    except (OSError, ValueError, KeyError):
        return False
    return True
