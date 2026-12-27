"""What `mutmut apply` writes, made from the files it makes it from (#265): mutmut 3.8.1 keeps a whole copy of a function
for each of its mutants in `mutants/<file>`, with the lines of each copy in `<file>.spans`, and starting it to put one in
the source costs about half a second, up to twice for each surviving mutant."""
import io
import json
import re
import tokenize
from pathlib import Path

from . import mutmut_results

# a function's name in its copy's: `x_add__mutmut_1`, `xǁCalcǁadd__mutmut_1`; none when mutmut's own mark is in it too
NAME = re.compile(r"\A(?!.*__mutmut.*__mutmut)x(?:_|\u01c1.+\u01c1)(.+)__mutmut_\d+\Z")
NUMBER = re.compile(r"\d+\Z")
DEF = b"def %s("
DEFINED = rb"\bdef[\s\\]+%s(?![\w\x80-\xff])"
# mutmut writes a source anew: with LF for each line end, no BOM and no form feed before a `def`
REWRITTEN = re.compile(rb"[\r\f]|\A\xef\xbb\xbf")


def _function(lines, span, copy, name):
    """the text of a function's copy, what stands above it included, under the function's own name"""
    first, last = span
    above, below = b"\n".join(lines[first - 1:last]).split(DEF % copy.encode())
    return above + DEF % name.encode() + below


def _indent(text):
    """the first indent in a python text (bytes), which mutmut takes for its unit; None when nothing in it is indented"""
    tokens = tokenize.generate_tokens(io.StringIO(text.decode()).readline)
    return next((t.string for t in tokens if t.type == tokenize.INDENT), None)


def _mutated(source, mutated, spans, copy):
    """the source's text (bytes) with the function of a mutant (copy: its copy's name) as the mutant has it: what
    `mutmut apply` writes. None or an error (one `_write` catches) when the files do not say it plainly."""
    [name] = NAME.findall(copy)
    # mutmut takes the first function of that name, whatever its class: only one that is alone is surely the same
    [_] = re.findall(DEFINED % name.encode(), source)
    lines = mutated.split(b"\n")
    was, now = (_function(lines, spans[c], c, name) for c in (NUMBER.sub("orig", copy), copy))
    before, after = source.split(was)
    plain = not REWRITTEN.search(source) and _indent(was) in (None, _indent(source))
    return before + now + after if plain else None


def _write(crate, paths, name):
    """true when the mutant was written into its source file; nothing is written when mutmut's files do not hold it"""
    try:
        [path] = [p for p in paths if name in (mutmut_results._exit_codes(crate, p) or ())]
        source, copy = Path(crate, path), Path(crate, "mutants", path)
        spans = json.loads(Path(f"{copy}.spans").read_bytes())["spans"]
        text = _mutated(source.read_bytes(), copy.read_bytes(), spans, name.rpartition(".")[2])
        return text and source.write_bytes(text)
    except (OSError, ValueError, KeyError, TypeError, tokenize.TokenError):
        return False


def writing(runner, base, crate, paths, version):
    """runner, but for `mutmut apply` (base, `apply`, a mutant's name): when mutmut's own files hold the mutant it is
    written here, and mutmut is not started. paths: the files it mutates, crate-relative; version: what its --version
    printed."""
    def run(argv, cwd, limit):
        if argv[:-1] == base + ["apply"] and version.strip() == mutmut_results.VERSION and _write(crate, paths, argv[-1]):
            return 0, ""
        return runner(argv, cwd, limit)
    return run
