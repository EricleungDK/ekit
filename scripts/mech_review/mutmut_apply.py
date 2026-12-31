"""What `mutmut apply` writes, made from the files it makes it from (#265): mutmut 3.8.1 keeps a whole copy of a function
for each of its mutants in `mutants/<file>`, with the lines of each copy in `<file>.spans`, and starting it to put one in
the source costs about half a second, up to twice for each surviving mutant. `mutmut apply` writes a mutant into the first
function of its name, whatever its class (#273): what it wrote stands only when that is the function the mutant is of."""
import ast
import io
import json
import re
import tokenize
from pathlib import Path

from . import mutmut_results

# a function's name in its copy's: `x_add__mutmut_1`, `xǁCalcǁadd__mutmut_1`; none when mutmut's own mark is in it too
NAME = re.compile(r"\A(?!.*__mutmut.*__mutmut)x(?:_|\u01c1.+\u01c1)(.+)__mutmut_\d+\Z")
NUMBER = re.compile(r"\d+\Z")
DEF = b"def %s"
DEFINED = rb"\bdef[\s\\]+%s(?![\w\x80-\xff])"
# mutmut writes a source anew: with LF for each line end, no BOM and no form feed before a `def`
REWRITTEN = re.compile(rb"[\r\f]|\A\xef\xbb\xbf")
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
UNREADABLE = (SyntaxError, ValueError, RecursionError, MemoryError)  # what ast.parse and ast.dump say of a source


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


def _mutable(node):
    """true for a function mutmut mutates: one with no decorator, or with @staticmethod or @classmethod alone"""
    return isinstance(node, DEFS) and [getattr(d, "id", None) for d in node.decorator_list] in (
        [], ["staticmethod"], ["classmethod"])


def _own(tree, copy):
    """(the body that holds it, the function of a python file's tree that mutmut made copy from): a function of the
    module, or a method of one of its classes. ValueError unless exactly one can be it."""
    bodies = [("x_", tree.body)] + [(f"x\u01c1{c.name}\u01c1", c.body) for c in tree.body if isinstance(c, ast.ClassDef)]
    stem = copy.rpartition("__mutmut_")[0]
    [found] = [(body, node) for start, body in bodies for node in body if _mutable(node) and start + node.name == stem]
    return found


def _placed(source, mutated, spans, copy):
    """as `_mutated`, for a name the source defines more than once: the mutant's lines go where python finds its
    function, and nowhere when the lines there are not the ones mutmut copied. Each line end is LF, as mutmut writes it."""
    source = source.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    node = _own(ast.parse(source), copy)[1]
    lines, copies, first = source.split(b"\n"), mutated.split(b"\n"), node.lineno - 1
    was, now = (_function(copies, spans[c], c, node.name).split(b"\n") for c in (NUMBER.sub("orig", copy), copy))
    above = was.index(lines[first])  # a ValueError when the copy has no such `def` line
    last = first + len(was) - above
    return b"\n".join(lines[:first] + now[above:] + lines[last:]) if lines[first:last] == was[above:] else None


def _parts(source, copy):
    """(what a python file (bytes) holds besides the function of a mutant, that function), as python reads them"""
    tree = ast.parse(source)
    body, node = _own(tree, copy)
    body.remove(node)
    return ast.dump(tree), ast.dump(node)


def _holders(crate, paths, name):
    """the files whose mutants mutmut's own files name this one among"""
    return [p for p in paths if name in (mutmut_results._exit_codes(crate, p) or ())]


def _landed(crate, before, name):
    """true when one file is not as it was (before: {path: bytes}) and what python reads
    in it changed in the mutant's own function alone"""
    try:
        [path] = [p for p, was in before.items() if Path(crate, p).read_bytes() != was]
        copy = name.rpartition(".")[2]
        (rest, own), (rest_now, own_now) = (_parts(t, copy) for t in (before[path], Path(crate, path).read_bytes()))
        return len(_holders(crate, before, name)) < 2 and rest == rest_now and own != own_now
    except UNREADABLE:
        return False


def _write(crate, paths, name, mutate):
    """true when the mutant was written into its source file, as mutate (`_mutated` or `_placed`) has it; nothing is
    written when mutmut's files do not hold it"""
    try:
        [path] = _holders(crate, paths, name)
        source, copy = Path(crate, path), Path(crate, "mutants", path)
        spans = json.loads(Path(f"{copy}.spans").read_bytes())["spans"]
        text = mutate(source.read_bytes(), copy.read_bytes(), spans, name.rpartition(".")[2])
        return text and source.write_bytes(text)
    except (OSError, KeyError, TypeError, tokenize.TokenError) + UNREADABLE:
        return False


def writing(runner, base, crate, paths, version):
    """runner, but for `mutmut apply` (base, `apply`, a mutant's name): when mutmut's own files hold the mutant it is
    written here, and mutmut is not started. What mutmut writes into another function than the mutant's own is taken back
    and written here in the right one; a mutant whose place is not certain is not written, and the command fails.
    paths: the files it mutates, crate-relative; version: what its --version printed."""
    known = version.strip() == mutmut_results.VERSION

    def run(argv, cwd, limit):
        crate = cwd  # the checkout, or a copy of it (#366)
        if argv[:-1] != base + ["apply"]:
            return runner(argv, cwd, limit)
        name = argv[-1]
        if known and _write(crate, paths, name, _mutated):
            return 0, ""
        before = {p: Path(crate, p).read_bytes() for p in paths if Path(crate, p).is_file()}
        rc, text = runner(argv, cwd, limit)
        if rc != 0 or _landed(crate, before, name):
            return rc, text
        for path, was in before.items():
            Path(crate, path).write_bytes(was)
        if known and _write(crate, paths, name, _placed):
            return 0, ""
        return 1, f"ekit: no certain place in the source for {name}"
    run.real = getattr(runner, "real", None)
    return run
