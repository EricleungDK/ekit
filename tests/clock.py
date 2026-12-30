#!/usr/bin/env python3
"""clock: the places where a test judges by the clock on the wall. Such a test turns red on a slow machine, although the
code is fine (#325). tests/py/test_clock.py holds the number of places each file of tests/py/ may have.

usage: python3 tests/clock.py FILE...   its places, a line each

A place is one of four, in the test itself or in a string of it (code or shell text it starts; a docstring is not):
  MEASURES  a clock read minus a moment, a name that was given a clock read: `time.monotonic() - t0`, `end - t0`
  ACTS      in a string: a sleep of 1 second or more, and something after it: `sleep 3; echo late`. One of STILL seconds
            or more is a stub that stands still until it is stopped: what comes after it never runs
  WAITS     in the test itself: `sleep(1)` or longer
  SHORT     in the test itself: under a second as the time limit of a call named as in LIMITED, whoever's it is. The
            source does not say what is waited for: a thread or an event counts as a process does
Not a place: a wait in a loop that waits until something has happened (`while`, or a `for` with a `break` or `return`),
CPU time (time.process_time), the age of a file (`time.time() - 7200`: no moment is taken off), a limit or a sleep that
is not written as a number.
"""
import ast
import glob
import os
import re
import sys

MEASURES = "measures how long something took"
ACTS = "starts code that waits a fixed time, then acts"
WAITS = "waits a fixed time"
SHORT = "gives under a second to end"
INSTEAD = ("let the test wait for a signal (a file, a line of output, the end of a process), or count CPU time "
           "(_kit.growth, _kit.within) instead of time on the wall")
NUMBERS = "tests/py/test_clock.py"
STILL = 30  # seconds: _kit.LONG

READ = r"(?:\btime\.)?\b(?:time|monotonic|perf_counter)(?:_ns)?\(\)|\b(?:performance|Date)\.now\(\)"
GIVEN = re.compile(rf"([\w.]+)\s*=\s*(?:{READ})")
MINUS = re.compile(rf"({READ}|[\w.]+)\s*-\s*([\w.]+)")
SLEEP = re.compile(r"\bsleep(?:\(\s*|[ \t]+)(\d+(?:\.\d+)?)\b(?:\s*\))?")
# what follows a sleep: a separator (after a comment, if any), then no closing bracket, quote or word
THEN = re.compile(r"[ \t]*(?:#[^\n]*)?(?:;|&&|\n)\s*(?!(?:done|fi|esac)\b)[^\s)}\]'\"`;]")
LOOP = re.compile(r"\b(?:while|until|for)\b(?!.*;\s*done\b)")  # the head of a loop its line does not end
INNER = re.compile(r"\n([ \t]*)(?:while|until|for)\b.*(?:\n\1[ \t]+.*)*")  # a loop in a loop's block, all its lines
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
LOOPS = (ast.While, ast.For, ast.AsyncFor)
# the calls that take a time limit, and its position among their arguments
LIMITED = {"wait": 0, "join": 0, "communicate": 1, "run": None, "check_call": None, "check_output": None}


def is_read(node):
    return (isinstance(node, ast.Call) and not node.args and not node.keywords
            and re.fullmatch(READ, ast.unparse(node)) is not None)


def number(node):
    value = getattr(node, "value", None)
    return value if isinstance(node, ast.Constant) and type(value) in (int, float) else None


def holder(node):
    """the name of a value: `began` for began[0]"""
    return ast.unparse(node.value if isinstance(node, ast.Subscript) else node)


def ends_early(loop):
    """whether it waits until something has happened: a while, or a for with a break or return of its own"""
    left = [(node, True) for node in loop.body]
    while left:
        node, own = left.pop()
        if isinstance(node, ast.Return) or own and isinstance(node, ast.Break):
            return True
        if not isinstance(node, FUNCTIONS):
            left += [(child, own and not isinstance(node, LOOPS)) for child in ast.iter_child_nodes(node)]
    return isinstance(loop, ast.While)


def walk(tree):
    """[(node, whether such a loop of its own function is around it)], but for docstrings, and for the pieces of an
    f-string, which in_text gets as one text"""
    out, left = [], [(tree, False)]
    while left:
        node, loop = item = left.pop()
        out.append(item)
        skip = ast.Constant if isinstance(node, (ast.Expr, ast.JoinedStr)) else ()
        loop = isinstance(node, LOOPS) and ends_early(node) or loop and not isinstance(node, FUNCTIONS)
        for field in node._fields:
            child = getattr(node, field, None)
            for one in child if isinstance(child, list) else (child,):
                if isinstance(one, ast.AST) and one._fields and not isinstance(one, skip):
                    left.append((one, loop))
    return out


def moments(nodes):
    """the names given a clock read, anywhere in the module: `t0 = time.time()`, `began.append(time.time())`"""
    names = set()
    for node, _ in nodes:
        pairs = []
        if isinstance(node, ast.Assign):
            pairs = [(target, node.value) for target in node.targets]
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
            pairs = [(node.target, node.value)]
        elif isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "append" and node.args:
            pairs = [(node.func.value, node.args[0])]
        for target, value in pairs:
            if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple):
                names |= {holder(t) for t, v in zip(target.elts, value.elts) if is_read(v)}
            elif is_read(value):
                names.add(holder(target))
    return names


def until_something(text, head, at, end):
    """whether the loop with this head, whose block goes on from text[at] to the first match of end, waits until
    something has happened: a while or until, or a for with a break or return of its own"""
    stop = re.compile(end).search(text, at)
    block = text[head.end():stop.start() if stop else len(text)]
    return (head[0] != "for" or re.search(r"\breturn\b", block) is not None
            or re.search(r"\bbreak\b", INNER.sub("", block)) is not None)


def in_loop(text, at):
    """whether text[at] is in such a loop: on the loop's own line, or in the block indented under it"""
    start = text.rfind("\n", 0, at) + 1
    indent = re.compile(r"[ \t]*").match(text, start).end() - start
    head = LOOP.search(text, start, at)
    if head and until_something(text, head, at, rf";\s*done\b|\n[ \t]{{0,{indent}}}(?=\S)"):
        return True
    for line in reversed(list(re.finditer(r"^([ \t]*)(?=\S).*", text[:start], re.M))):
        if len(line[1]) < indent:
            indent = len(line[1])
            head = LOOP.match(text, line.end(1), line.end())
            if head and until_something(text, head, line.end(), rf"\n[ \t]{{0,{indent}}}(?=\S)"):
                return True
    return False


def in_text(text):
    """[(the match, its kind)] of a string of the test"""
    given = set(GIVEN.findall(text))
    out = [(m, MEASURES) for m in (MINUS.finditer(text) if given else ())
           if m[2] in given and (m[1] in given or re.fullmatch(READ, m[1]))]
    return out + [(m, ACTS) for m in SLEEP.finditer(text)
                  if 1 <= float(m[1]) < STILL and THEN.match(text, m.end()) and not in_loop(text, m.start())]


def in_call(call):
    """the kind of a call in the test itself, or None"""
    name = getattr(call.func, "attr", getattr(call.func, "id", ""))
    if name == "sleep":
        return WAITS if call.args and (number(call.args[0]) or 0) >= 1 else None
    if name in LIMITED:
        at = LIMITED[name]
        given = [k.value for k in call.keywords if k.arg == "timeout"]
        given += call.args[at:at + 1] if at is not None else []
        return SHORT if any(0 < (number(value) or 0) < 1 for value in given) else None


def places(source):
    """[(line, kind)] of a test module's source, sorted"""
    lines, nodes, out = source.split("\n"), walk(ast.parse(source)), []
    given = moments(nodes)

    def string(node, text):
        for m, kind in in_text(text):
            # the line of the file it stands in; the string's first when its text is written another way there
            has = [n for n in range(node.lineno, node.end_lineno + 1) for _ in range(lines[n - 1].count(m[0]))]
            out.append(((has[text.count(m[0], 0, m.start()):] or [node.lineno])[0], kind))

    for node, loop in nodes:
        if isinstance(node, ast.JoinedStr):
            string(node, "".join(part.value if isinstance(part, ast.Constant) else "_" for part in node.values))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            string(node, node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and given:
            if holder(node.right) in given and (is_read(node.left) or holder(node.left) in given):
                out.append((node.lineno, MEASURES))
        elif isinstance(node, ast.Call) and not loop and in_call(node):
            out.append((node.lineno, in_call(node)))
    return sorted(out)


def suite(root):
    """{"tests/py/<file>": its places} of every python file there"""
    out = {}
    for file in sorted(glob.glob(os.path.join(root, "tests", "py", "**", "*.py"), recursive=True)):
        with open(file, encoding="utf-8") as f:
            out[os.path.relpath(file, root).replace(os.sep, "/")] = places(f.read())
    return out


def complaints(found, numbers):
    """what is wrong with the suite's places, a line each: a file has more than its number (0 when it has none), or
    fewer, so that a new place would go unseen"""
    out = []
    for name in sorted({*found, *numbers}):
        got, most = found.get(name, []), numbers.get(name, 0)
        if len(got) > most:
            out.append(f"{name}: places that judge by the clock on the wall: {len(got)}, allowed: {most}. Instead of "
                       f"a new one, {INSTEAD}. All of them:")
            out += [f"  {name}:{line}: {kind}" for line, kind in got]
        elif len(got) < most:
            now = f"lower its number in {NUMBERS} to {len(got)}" if got else f"take its line out of {NUMBERS}"
            out.append(f"{name}: places that judge by the clock on the wall: {len(got)}, its number: {most}. Now {now}")
    return out


if __name__ == "__main__":
    for path in sys.argv[1:]:
        with open(path, encoding="utf-8") as src:
            for at, what in places(src.read()):
                print(f"{path}:{at}: {what}")
