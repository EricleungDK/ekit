"""What `mutmut apply` writes, made from the files it makes it from (#265): mutmut 3.8.1 keeps a whole copy of a function
for each of its mutants in `mutants/<file>`, with the lines of each copy in `<file>.spans`, and starting it to put one in
the source costs about half a second, up to twice for each surviving mutant."""
import io
import json
import os
import re
import tokenize

from . import mutmut_results

# mutmut writes a source anew: with LF for each line end, no BOM and no form feed before a `def`
REWRITTEN = re.compile(rb"[\r\f]|\A\xef\xbb\xbf")
MUTANT = re.compile(r"x(?:_|\u01c1.+\u01c1)(.+)__mutmut_\d+")  # a copy's name: `x_add__mutmut_1`, `xǁCalcǁadd__mutmut_1`


def _function(lines, spans, copy, name):
    """the text of a function's copy from its def line on, under the function's own name"""
    first, last = spans[copy]
    above, mark, rest = b"\n".join(lines[first - 1:last] + [b""]).partition(f"def {copy}(".encode())
    if not mark:
        raise ValueError(f"{copy} is not on its lines")
    return above[above.rfind(b"\n") + 1:] + f"def {name}(".encode() + rest


def _indent(text):
    """the first indent in a python text (bytes), which mutmut takes for its unit; None when nothing in it is indented"""
    tokens = tokenize.generate_tokens(io.StringIO(text.decode()).readline)
    return next((t.string for t in tokens if t.type == tokenize.INDENT), None)


def _mutated(source, mutated, index, copy):
    """the source's text (bytes) with the function of a mutant (copy: its copy's name) as the mutant has it: what
    `mutmut apply` writes. ValueError, KeyError, TypeError, TokenError: the files do not say it plainly."""
    name = MUTANT.fullmatch(copy)
    if not name or copy.count("__mutmut") != 1 or REWRITTEN.search(source) or index["version"] != 1:
        raise ValueError(copy)
    lines, name = mutated.split(b"\n"), name.group(1)
    was, now = (_function(lines, index["spans"], c, name) for c in (re.sub(r"\d+$", "orig", copy), copy))
    # mutmut takes the first function of that name, whatever its class: only one that is alone is surely the same
    twins = re.findall(rb"\bdef[\s\\]+" + name.encode() + rb"(?![\w\x80-\xff])", source)
    if len(twins) != 1 or was not in source or _indent(was) not in (None, _indent(source)):
        raise ValueError(copy)
    return source.replace(was, now)


def _write(crate, paths, name):
    """whether the mutant was written into its source file; nothing is written when mutmut's files do not hold it"""
    owners = [p for p in paths if name in (mutmut_results._exit_codes(crate, p) or ())]
    if len(owners) != 1:
        return False
    path, copy = os.path.join(crate, owners[0]), os.path.join(crate, "mutants", owners[0])
    try:
        texts = []
        for file in (path, copy, copy + ".spans"):
            with open(file, "rb") as f:
                texts.append(f.read())
        text = _mutated(texts[0], texts[1], json.loads(texts[2]), name.rpartition(".")[2])
        with open(path, "wb") as f:
            f.write(text)
    except (OSError, ValueError, KeyError, TypeError, tokenize.TokenError):
        return False
    return True


def writing(runner, base, crate, paths, version):
    """runner, but for `mutmut apply` (base, `apply`, a mutant's name): when mutmut's own files hold the mutant it is
    written here, and mutmut is not started. paths: the files it mutates, crate-relative; version: what its --version
    printed."""
    def run(argv, cwd, limit):
        if argv[:-1] == base + ["apply"] and version.strip() == mutmut_results.VERSION and _write(crate, paths, argv[-1]):
            return 0, ""
        return runner(argv, cwd, limit)
    return run
