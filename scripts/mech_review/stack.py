"""Stack adapters: one interface per language. Rust, Python (stdlib ast, tokenize) and TypeScript/JavaScript (lexical masking, stdlib only).

Adapter interface:
  classify(path, test_globs) -> "test" | "prod" | None (None: not a source file of this stack)
  holds_tests(path, test_globs) -> bool: a file at this path can hold tests. False: the checks read no test fn and no
      assertion in it (python: a file outside the test paths that is not named like a test file). Default True
  test_fns(text) -> [TestFn(name, line, markers, body)]   markers: "ignore" (skip-like), "should_panic", "platform"
      (python: skipped only by a condition on the OS, with a reason, #138; never with "ignore");
      name: fn name qualified by its enclosing mods (`m1::works`); top-level fns are bare;
      body: (first, last) 1-based lines of the test's body, after its signature, or None (R2's rename match, #41)
  assertions(text) -> [Assertion(line, fn, scope, kind, left, right, text)]  fn: enclosing test fn name or None;
      scope: inside a test fn or a #[cfg(test)] mod (production code is never in scope);
      kind: eq | ne | other (assert!(a == b) is eq); left/right: whitespace-normalized operands (eq/ne only);
      text: the whole assert call, whitespace-normalized (for messages)
  test_bodies(text) -> {name: (line, body)}   body: whitespace-normalized source of a #[test] fn item (R1/R4 compare)
  default_test_cmd: the toolchain command a runner starts from (rust: cargo test)
  test_cmd_in(crate) -> the test command for a checkout (ts: vitest or jest from package.json); default: default_test_cmd
  worktree_setup(repo, wt, project_dir): per-worktree toolchain setup (ts links the caller's node_modules); default no-op
  toolchain_pins(root, project_dir, part) -> [line]: the toolchain the checkout at root pins for R0's runtime part
      (`run` or `r3`), read as data and never run (#106): ts the versions in node_modules (the runner, and for r3
      Stryker and its runner plugin), rust the rust-toolchain files; default none
  ignored_text(name) -> R2 problem for a test marked ignored (ts: skipped)
  test_argv(cmd, path, name) -> argv that runs one named test (path: the file the test is in)
  in_crate(crate) -> the adapter whose test_argv is for tests in the checkout at crate, its project dir (rust reads there
      how cargo names a test, #297); default: this one
  outcome(rc, output) -> verdict of one run:
      pass | fail | build | none | error | timeout | env (rc None: executable missing, toolchain absent)
  suppressions(text) -> [Suppression(line, end_line, kind, lints, lint_text, reason)]
  suppression_text(sup) -> (problem, hint) of a suppression without a reason
  parse_error(text) -> None | (line, message): the file does not parse; the checks cannot read it
  mutation_skips(text) -> [(line, end_line, marker)]: markers that hide code from the R3 tool (rust #[mutants::skip],
      python `# pragma: no mutate`, ts `// Stryker disable`), in code, not strings; default none
  mutation_config(path, load) -> None | what: this change edits the R3 tool's config (cargo-mutants mutants.toml,
      [tool.mutmut], stryker config). load() -> (base text or None, head text or None), read only when needed
  r3_tool: R3Tool(kind, packages, env, mutants_cmd) or None: the R3 tool as the workflow installs it, pinned (kind:
      venv = pip into a venv, npm = npm install --prefix, cargo = cargo install); env: set for the R3 runs;
      mutants_cmd: the tool's binary under the install dir, or None (on PATH). scripts/r3-local.py reads it (#35)
  list_argv(cmd) -> argv that lists every test the runner collects in the crate, without running them, or None (the
      runner cannot list tests: R0's census is not read) (#21; an adapter file's [run.list])
  listed(rc, out, crate) -> [(path or None, name)] of that listing (path crate-relative, None when the runner does not
      say; name as test_fns names it), or None: the listing failed. name_placeholders: a regex for name parts that
      stand for any value (it.each's `%s`) or None; list_separator: how a qualified name joins its parts;
      listed_name(path, name) (optional): the name a listing with no file gives a test of that file (rust: its
      module path, then its name); no_listing(cmd) (optional): why that runner has no listing
  target_os: the OS the stack's tests run on (#58): linux, macos or windows. Default linux (every built-in)
  commands: an adapter file's [commands] (#18): install, build, lint, test ("" = none), for ci-doctor and the
      session's verify commands; R1 and R4 use test only (default_test_cmd). The built-ins have none

Keep this interface narrow: a new check rule needs new data (a marker, an assertion kind) from these methods, not a
new method for its message text.
"""
import configparser
import ast
import copy
import functools
import hashlib
import io
import json
import os
import pathlib
import re
import shlex
import stat
import tokenize
from collections import namedtuple

from .globs import any_glob

TestFn = namedtuple("TestFn", "name line markers body", defaults=(None,))
Assertion = namedtuple("Assertion", "line fn scope kind left right text owner")
Item = namedtuple("Item", "qname line is_test markers body span")
CFG_TEST = re.compile(r"#\[\s*cfg\s*\(\s*test\s*\)\s*\]")
BODY_END = re.compile(r"[{;]")
ATTR = re.compile(r"#\[[^\]]*\]")
Suppression = namedtuple("Suppression", "line end_line kind lints lint_text reason")
R3Tool = namedtuple("R3Tool", "kind packages env mutants_cmd")

RESULT = re.compile(r"test result: \w+\. (\d+) passed; (\d+) failed")
RUST_LISTED = re.compile(r"^(\S+): test$", re.M)
BUILD = re.compile(r"could not compile|error\[E\d{4}\]")
RAW = re.compile(r'(?<!\w)(?:br|cr|r)(#*)"')
RAW_FIRST = "rbc"  # RAW's first letters: no other character is worth a try
# where a string ends, and the escapes in it, which hide a quote; a char literal: an escape's first character is never
# its closing quote, and with no closing quote it runs to the text's end
STRING_MARK = re.compile(r'\\.|"', re.S)
CHAR = re.compile(r"'(?:\\(?:.[^']*'?)?|.')", re.S)
COMMENT_MARK = re.compile(r"/\*|\*/")
FN = re.compile(r'((?:#\[[^\]]*\]\s*)*)(?:pub(?:\s*\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)')
ATTR_START = re.compile(r"#!?\[")
ASSERT = re.compile(r"\b(\w*assert\w*)!\s*[(\[{]")
SHOULD_PANIC = re.compile(r"#\[\s*should_panic\b")
MOD_START = r"((?:#\[[^\]]*\]\s*)*)(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+"
MOD = re.compile(MOD_START + r"(\w+)\s*\{")
PATH_KEY = re.compile(r"\bpath\s*=")  # of a #[path = "..."] and of a table in Cargo.toml
# a package's crate roots. ROOT_PLACE: where cargo looks for one, with the target's table in Cargo.toml and its name.
# TARGET: each table there that has the name alone, no path. AUTO_OFF: the tables whose places cargo does not look through
ROOT_PLACE = re.compile(r"src/(?:lib|main)\.rs|(?:src/(?=bin/)|(?=(?:tests|examples|benches)/))"
                        r"(bin|test|example|bench)(?:e?s)?/([^/]+?)(?:/main)?\.rs")
IN_TABLE = r"(?:(?!^\s*\[).)*?"
TARGET = re.compile(r"^\s*\[\[\s*(bin|test|example|bench)\s*\]\](?!" + IN_TABLE + r"\bpath\s*=)" + IN_TABLE
                    + r"""\bname\s*=\s*["']([^"'\n]+)["']""", re.M | re.S)
TARGET_PATH = re.compile(r"""\bpath\s*=\s*["'](?:\./)?([^"'\n]+\.rs)["']""")
AUTO_OFF = re.compile(r"^\s*auto(bin|test|example|bench)e?s\s*=\s*false\b", re.M)
# a project's packages: the one in the project dir, and the folders of the others, its members and path dependencies
PACKAGE = re.compile(r"^\s*\[\s*package\s*\]", re.M)
MEMBERS = re.compile(r"""(?:^\s*members|\bpath)\s*=\s*(\[.*?\]|["'][^"'\n]+["'])""", re.M | re.S)
EXCLUDED = re.compile(r"^\s*\[\s*workspace\s*\]" + IN_TABLE + r"^\s*exclude\s*=\s*(\[.*?\])", re.M | re.S)
DEFAULT_MEMBERS = re.compile(r"^\s*default-members\s*=\s*(\[.*?\])", re.M | re.S)
QUOTED = re.compile(r"""["'](?:\./)?([^"'\n]+?)/?["']""")
NOT_READ = re.compile(r"#[^\n]*\n?|^\s*\[\s*patch\b.*?(?=^\s*\[(?!\s*patch\b)|\Z)", re.M | re.S)
MODULE = re.compile(r"#\[\s*cfg\s*\(\s*test\s*\)\s*\]\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+\w+\s*\{")
TEST_ATTR = re.compile(r"#\[\s*(?:\w+::)*(?:test|rstest|test_case)\b")
IGNORE_ATTR = re.compile(r"#\[\s*(?:ignore\b|cfg_attr\s*\(.*\bignore\b|cfg\s*\(\s*(?:any\s*\(\s*\)|FALSE|false|not\s*\(\s*test\s*\))\s*\)\s*\])")
OPEN, CLOSE = "([{", ")]}"


def _ident(ch):
    return ch.isalnum() or ch == "_"


def _comment_end(text, i):
    """past the block comment that opens at i and those nested in it, or the text's end when it is not closed."""
    depth = 0
    for m in COMMENT_MARK.finditer(text, i):
        depth += 1 if m.group() == "/*" else -1
        if depth < 1:
            return m.end()
    return len(text)


def _literal_end(text, i):
    """past the string or char literal that opens at i, or the text's end when it is not closed. None for the quote of a
    lifetime or label: no quote closes it."""
    if text[i] == "'":
        m = CHAR.match(text, i)
        return m and m.end()
    return next((m.end() for m in STRING_MARK.finditer(text, i + 1) if m.group() == '"'), len(text))


def mask(text):
    """blank comments (nested block comments too) and literal contents; newlines and length kept.
    Strings may span lines. Char literals are told apart from lifetimes by the closing quote."""
    out = list(text)
    n = len(text)

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    i = 0
    while i < n:
        c = text[i]
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif c == "/" and text.startswith("/*", i):
            j = _comment_end(text, i)
            blank(i, j)
            i = j
        elif c in RAW_FIRST and (m := RAW.match(text, i)):
            close = '"' + m.group(1)
            j = text.find(close, m.end())
            j = n if j < 0 else j + len(close)
            blank(i, j)
            i = j
        elif c in "\"'" and (j := _literal_end(text, i)):
            blank(i, j)
            i = j
        else:
            i += 1  # code, and the quote of a lifetime or label
    return "".join(out)


def norm(s):
    return None if s is None else re.sub(r"\s+", "", s)


def top_cmp(raw):
    """(kind, left, right) for a top-level == or != in raw, else None."""
    m = mask(raw)
    depth = 0
    for j in range(len(m) - 1):
        c = m[j]
        if c in OPEN:
            depth += 1
        elif c in CLOSE:
            depth -= 1
        elif depth == 0 and m[j:j + 2] in ("==", "!="):
            return ("eq" if m[j:j + 2] == "==" else "ne"), raw[:j], raw[j + 2:]
    return None


def close_of(m, i):
    """index of the bracket closing m[i] (masked text), or len(m)-1."""
    depth = 0
    for j in range(i, len(m)):
        if m[j] in OPEN:
            depth += 1
        elif m[j] in CLOSE:
            depth -= 1
            if depth == 0:
                return j
    return len(m) - 1


def args_of(text, m, i):
    """top-level comma-separated args of the call whose '(' is m[i]; text supplies the original spelling."""
    end = close_of(m, i)
    args, depth, start = [], 0, i + 1
    for j in range(i + 1, end):
        if m[j] in OPEN:
            depth += 1
        elif m[j] in CLOSE:
            depth -= 1
        elif m[j] == "," and depth == 0:
            args.append(text[start:j].strip())
            start = j + 1
    last = text[start:end].strip()
    if last:
        args.append(last)
    return args


class Adapter:
    name = ""
    default_test_cmd = ""
    manifests = ()  # files that make a directory a project of this stack (a missing one is named by a hint)
    from_file = False  # True: described by an adapter file (data_adapter); a file it cannot read is needs-human
    r3_tool = None  # no R3 tool: an adapter file stack (R2, R1 and R4; R3 through a file is #19)
    target_os = "linux"  # the OS the stack's tests run on (#58): linux, macos or windows; the built-ins are linux

    def classify(self, path, test_globs):
        raise NotImplementedError

    def holds_tests(self, path, test_globs):
        return True

    def test_fns(self, text):
        raise NotImplementedError

    def assertions(self, text):
        raise NotImplementedError

    def suppressions(self, text):
        raise NotImplementedError

    def mutation_skips(self, text):
        return []

    def mutation_config(self, path, load):
        return None

    def calls(self, text):
        raise NotImplementedError

    def test_bodies(self, text):
        raise NotImplementedError

    def test_argv(self, cmd, path, name):
        raise NotImplementedError

    def outcome(self, rc, out):
        raise NotImplementedError

    def test_cmd_in(self, crate):
        """the test command for a checkout whose crate dir is `crate` (absolute): --test-cmd overrides it."""
        return self.default_test_cmd

    def in_crate(self, crate):
        """the adapter for tests that run in that checkout: this one, unless test_argv has to read there how its runner
        names a test."""
        return self

    name_placeholders = None
    list_separator = "::"

    def list_argv(self, cmd):
        return None

    def listed(self, rc, out, crate):
        return None

    def worktree_setup(self, repo, wt, project_dir):
        """called once a worktree of the repo exists: whatever the toolchain needs beside the checkout (no-op by default)."""

    def toolchain_pins(self, root, project_dir, part):
        """lines naming the toolchain the checkout at root pins (R0's fingerprint, #106): none by default."""
        return []

    def parse_error(self, text):
        return None

    def suppression_text(self, sup):
        return f"`{sup.lint_text}` added without a reason", "fix the lint, or give the suppression a reason"

    def ignored_text(self, name):
        """R2 problem for a test marked ignored (skipped at run time)."""
        return f"test `{name}` marked #[ignore]"


def _innermost(spans, pos):
    """name of the innermost (name, open, close) span containing pos, or None."""
    hits = [s for s in spans if s[1] <= pos < s[2]]
    return max(hits, key=lambda s: s[1])[0] if hits else None


PIN_MAX = 1 << 16  # bytes of a rust-toolchain file read: rustup's are a few lines


def _pin_digest(path):
    """`sha256 <hex>` of a pin file's bytes, or a stable reason it is not read: (unreadable) for one that does not
    open (a dangling link, no permission), (not a regular file) for a dir or FIFO (never opened: it could block),
    (over PIN_MAX bytes) for one larger (never read whole)."""
    try:
        st = os.stat(path)
    except OSError:
        return "(unreadable)"
    if not stat.S_ISREG(st.st_mode):
        return "(not a regular file)"
    try:
        with open(path, "rb") as f:
            raw = f.read(PIN_MAX + 1)
    except OSError:
        return "(unreadable)"
    if len(raw) > PIN_MAX:
        return f"(over {PIN_MAX} bytes)"
    return f"sha256 {hashlib.sha256(raw).hexdigest()}"


def _compared(kind, base, args):
    """(kind, left, right) of a Rust assert macro (base: its name without `debug_`, kind: what that name says) from its
    arguments: the two sides it compares, None for both when it names none."""
    if kind in ("eq", "ne") and len(args) >= 2:
        return kind, args[0], args[1]
    cmp = top_cmp(args[0]) if base in ("assert", "prop_assert") and args else None
    return cmp or (kind, None, None)


def _contents(file):
    """the text of a file of a checkout; nothing for one that is not there"""
    return pathlib.Path(file if os.path.isfile(file) else os.devnull).read_bytes().decode(errors="replace")


def _manifest(folder):
    """the Cargo.toml in a folder of a checkout, without its comments and its [patch] tables"""
    return "\n".join(NOT_READ.split(_contents(f"{folder}/Cargo.toml")))


def _is_crate_root(toml, file):
    """whether cargo builds a crate from this file of a package: Cargo.toml has it as a `path`, or it is where cargo
    looks for one. With `autotests = false` (autobins, ...) cargo looks there only for the name of a [[test]]."""
    place = ROOT_PLACE.fullmatch(str(file))
    found = place and (place[1] not in AUTO_OFF.findall(toml) or place.groups() in TARGET.findall(toml))
    return found or str(file) in TARGET_PATH.findall(toml)


def _follow(roots, folder, mods):
    """the names of the modules mods, each inside the one before it, as the `mod` lines have them (`r#type`) that lead
    from one of the crate roots in folder to the file of the last one. None when no plain lines do: a #[path] says that
    the module's file is another one."""
    files, names = roots, []
    for mod in mods:
        folder = f"{folder}/{mod}"
        own = [f for f in (f"{folder}.rs", f"{folder}/mod.rs") if os.path.isfile(f)]
        end = ";" if own else r"\{"  # the module is in a file of its own, or right there
        for file in files:
            text = _contents(file)  # mask is slow: only for a file that has the name
            lines = mod in text and re.findall(rf"{MOD_START}((?:r#)?{re.escape(mod)})\s*{end}", mask(text))
            if lines and not any(PATH_KEY.search(attrs) for attrs, _ in lines):
                names.append(lines[0][1])
                break
        else:
            return None
        files = own or files
    return names


def _rust_modules(crate, path):
    """(package, names) of the file at path in the checkout whose project dir is crate. package: the folder of the
    nearest Cargo.toml above the file, `.` for crate itself. names: of the modules the file is in, from its crate's root
    down, none for a crate root. When no plain `mod` lines lead to it (a #[path], a macro that declares it, or nothing
    that does), its path does not say what cargo calls it, if cargo builds it at all: names is the path, which no test
    has for a name, and package is crate."""
    file = pathlib.PurePosixPath(path)
    package = next(p for p in file.parents if os.path.isfile(f"{crate}/{p}/Cargo.toml") or not p.name)
    top, file = f"{crate}/{package}", file.relative_to(package)
    is_root = functools.partial(_is_crate_root, _manifest(top))
    if is_root(file):
        return package, []
    module = file.parent if file.name == "mod.rs" else file.with_suffix("")
    for folder in module.parents:
        roots = [f for f in pathlib.Path(top, folder).glob("*.rs") if is_root(folder / f.name)]
        names = _follow(roots, f"{top}/{folder}", module.relative_to(folder).parts)
        if names:
            return package, names
    return pathlib.PurePosixPath(), [path]


def _left_out(crate, package):
    """whether `cargo test` in the project dir crate leaves out the package in this folder, though it is a member there
    or a path dependency. It tests the default-members; without any, the package that is there; with neither, all. It
    never tests a package that the [workspace] excludes: that one is built on its own."""
    toml = _manifest(crate)

    def named(key):
        return any_glob(str(package), [folder for folders in key.findall(toml) for folder in QUOTED.findall(folders)])

    left = not named(DEFAULT_MEMBERS) if DEFAULT_MEMBERS.search(toml) else PACKAGE.search(toml)
    return left and named(MEMBERS) or named(EXCLUDED)


class RustAdapter(Adapter):
    name = "rust"
    default_test_cmd = "cargo test"
    manifests = ("Cargo.toml",)
    # incremental rebuilds and no debug info: each mutant otherwise rebuilds the crate and relinks every test binary
    r3_tool = R3Tool("cargo", ("cargo-mutants@27.1.0",),
                     {"CARGO_INCREMENTAL": "1", "CARGO_PROFILE_DEV_DEBUG": "0", "CARGO_PROFILE_TEST_DEBUG": "0"}, None)

    def classify(self, path, test_globs):
        if not path.endswith(".rs"):
            return None
        return "test" if any_glob(path, test_globs) else "prod"

    def toolchain_pins(self, root, project_dir, part):
        """each rust-toolchain.toml and plain rust-toolchain file in every dir from the root down to the project dir
        (rustup takes the nearest one up from where cargo runs): its path and a digest of its bytes, or why it does not
        read. The probes run outside the checkout and never see the pin."""
        parts = [p for p in project_dir.replace("\\", "/").split("/") if p not in ("", ".")]
        out = []
        for depth in range(len(parts) + 1):
            for name in ("rust-toolchain.toml", "rust-toolchain"):
                rel = "/".join(parts[:depth] + [name])
                path = os.path.join(root, *rel.split("/"))
                if os.path.lexists(path):
                    out.append(f"{rel}: {_pin_digest(path)}")
        return out

    def parse_error(self, text):
        """(line, message) for the first bracket that does not balance in the masked text (comments and literals
        blanked), else None: the scan cannot read such a file (#20)."""
        m = mask(text)
        stack = []
        for i, ch in enumerate(m):
            if ch in OPEN:
                stack.append(i)
            elif ch in CLOSE:
                if not stack or OPEN.index(m[stack[-1]]) != CLOSE.index(ch):
                    return (text.count("\n", 0, i) + 1, f"unexpected `{ch}`")
                stack.pop()
        if stack:
            return (text.count("\n", 0, stack[-1]) + 1, f"`{m[stack[-1]]}` is never closed")
        return None

    @staticmethod
    def _body(m, pos):
        """(open, close) of the fn body whose signature starts at pos, or None (declaration only)."""
        p = m.find("(", pos)
        if p < 0:
            return None
        mm = BODY_END.search(m, close_of(m, p) + 1)
        if not mm or mm.group() == ";":
            return None
        return (mm.start(), close_of(m, mm.start()))

    def _items(self, text):
        """(masked text, mods, fn items). mods: (attrs, open, close, name). Names are qualified by enclosing mods."""
        m = mask(text)
        mods = [(mo.group(1), mo.end() - 1, close_of(m, mo.end() - 1), mo.group(2)) for mo in MOD.finditer(m)]
        items = []
        for f in FN.finditer(m):
            attrs = ATTR.findall(f.group(1))
            inside = [(grp, name) for grp, b, e, name in mods if b < f.start() < e]
            # a test inside a mod disabled by cfg (cfg(any()), cfg(FALSE), cfg(not(test))) is disabled too
            mod_attrs = [a for grp, _ in inside for a in ATTR.findall(grp)]
            markers = ["ignore"] if any(IGNORE_ATTR.match(a) for a in attrs + mod_attrs) else []
            if any(SHOULD_PANIC.match(a) for a in attrs):
                markers.append("should_panic")
            qname = "::".join([name for _, name in inside] + [f.group(2)])
            body = self._body(m, f.end())
            span = (f.start(), body[1] + 1 if body else f.end())
            items.append(Item(qname, m.count("\n", 0, f.start(2)) + 1, any(TEST_ATTR.match(a) for a in attrs),
                              markers, body, span))
        return m, mods, items

    def test_fns(self, text):
        m, _, items = self._items(text)
        return [TestFn(it.qname, it.line, it.markers, _inner(m, *it.body) if it.body else None)
                for it in items if it.is_test]

    def assertions(self, text):
        m, mods, items = self._items(text)
        tests = [(it.qname, *it.body) for it in items if it.is_test and it.body]
        owners = [(it.qname, *it.body) for it in items if it.body]
        scoped = tests + [(None, o, c) for attrs, o, c, _ in mods if any(CFG_TEST.match(a) for a in ATTR.findall(attrs))]
        out = []
        for a in ASSERT.finditer(m):
            pos = a.start()
            base = re.sub(r"^debug_", "", a.group(1))
            kind = "eq" if base.endswith("_eq") else "ne" if base.endswith("_ne") else "other"
            left = right = None
            if m[a.end() - 1] == "(":
                args = args_of(text, m, a.end() - 1)
                kind, left, right = _compared(kind, base, args)
            call = " ".join(text[pos:close_of(m, a.end() - 1) + 1].split())
            out.append(Assertion(m.count("\n", 0, pos) + 1, _innermost(tests, pos), any(b <= pos < e for _, b, e in scoped),
                                 kind, norm(left), norm(right), call, _innermost(owners, pos)))
        return out

    def test_bodies(self, text):
        """{qname: (line, body)} for each #[test] fn. body: whitespace-normalized item text, attributes and signature included."""
        _, _, items = self._items(text)
        return {it.qname: (it.line, norm(text[it.span[0]:it.span[1]])) for it in items if it.is_test}

    modules = None  # in_crate's: _rust_modules of a path, in the checkout the tests run in

    @functools.cache
    def in_crate(self, crate):
        bound = copy.copy(self)
        bound.crate = crate
        bound.modules = functools.cache(functools.partial(_rust_modules, crate))
        return bound

    def test_argv(self, cmd, path, name):
        """one named test: libtest --exact matches the full mod-qualified name, so one test per run. With no checkout to
        read (in_crate), that name is a guess from the path. A member's module is asked for in its own package, as
        another package can have a module of that name. Its crate root only when cargo leaves the member out (_left_out):
        else it is built with what the whole workspace asks for, as ever."""
        full, argv = self.listed_name(path, name), shlex.split(cmd)
        if self.modules is not None:
            package, mods = self.modules(path)
            full = "::".join([*mods, name])
            if package.name and "--manifest-path" not in cmd and (mods or _left_out(self.crate, package)):
                own = [*argv, "--"].index("--")  # what a command has behind its own `--` is for the tests, not for cargo
                argv[own:own] = ["--manifest-path", f"{package}/Cargo.toml"]
        return argv + ["--", "--exact", full]

    def listed_name(self, path, name):
        """the name libtest lists a test of the file at path (crate-relative) by: its module path from the file, then
        the scanner's mod-qualified name. src/lib.rs, src/main.rs, src/bin/*.rs and tests/*.rs are crate roots (no
        prefix); src/a/b.rs and src/a/b/mod.rs are `a::b::`; tests/t/x.rs under tests/t/main.rs is `x::`."""
        parts = path[:-len(".rs")].split("/") if path.endswith(".rs") else [path]
        if parts[-1] == "mod":
            parts = parts[:-1]
        if parts[:1] == ["src"]:
            rest = parts[1:]
            if rest in (["lib"], ["main"]) or rest[:1] == ["bin"]:
                rest = []
        elif parts[:1] == ["tests"]:
            rest = parts[2:]  # tests/<crate>.rs is a crate root; tests/<crate>/<mod path> under it
            if rest == ["main"]:
                rest = []
        else:
            rest = []
        return "::".join(rest + [name])

    def list_argv(self, cmd):
        """libtest's own listing: `<mod path>::<name>: test` per test, ignored ones too (doc tests named by file)."""
        return shlex.split(cmd) + ["--", "--list"]

    def listed(self, rc, out, crate):
        """the tests of every test binary, by mod path (no file: the binary's name is not the file's); doc tests left
        out (`src/lib.rs - add (line 2)`: no test fn); None when the build or the listing failed."""
        if rc != 0:
            return None
        return [(None, m.group(1)) for m in RUST_LISTED.finditer(out)]

    def outcome(self, rc, out):
        """verdict of one test run from its exit code and output (cargo test / libtest shapes)."""
        if rc is None:
            return "env"
        if rc == "timeout":
            return "timeout"
        if BUILD.search(out):
            return "build"
        res = RESULT.findall(out)
        if not res:
            return "error"  # cargo failed before any test result (no manifest, bad flags)
        passed = sum(int(p) for p, _ in res)
        failed = sum(int(f) for _, f in res)
        if failed or rc != 0:
            return "fail"
        return "pass" if passed else "none"

    def calls(self, text):
        """{fn qname: bare names it calls as plain or path calls (f(), self::f(), super::f()); method calls (x.f()) excluded}"""
        m, _, items = self._items(text)
        return {it.qname: set(re.findall(r"(?<![\w.])(?:\w+::)*(\w+)\s*\(", m[it.body[0]:it.body[1]])) for it in items if it.body}

    def suppressions(self, text):
        """lint-suppression attributes (allow/expect, also inside cfg_attr) found in code, not comments or strings.
        reason: non-empty `reason = "..."` inside the attribute, or a // comment after it on its last line."""
        m = mask(text)
        out = []
        for a in ATTR_START.finditer(m):
            br = a.end() - 1
            end = close_of(m, br)
            body = m[br + 1:end]
            mm = re.match(r"\s*(allow|expect)\s*\(", body)
            if not mm and re.match(r"\s*cfg_attr\s*\(", body):
                mm = re.search(r"\b(allow|expect)\s*\(", body)
            if not mm:
                continue
            lint_open = br + 1 + mm.end() - 1
            raw = text[lint_open + 1:close_of(m, lint_open)]
            eol = text.find("\n", end)
            tail = text[end + 1:len(text) if eol < 0 else eol]
            reason = bool(re.search(r'\breason\s*=\s*"[^"]*[^\s"][^"]*"', raw)) or bool(re.search(r"//\s*\S", tail))
            out.append(Suppression(m.count("\n", 0, a.start()) + 1, m.count("\n", 0, end) + 1, mm.group(1),
                                   norm(raw), " ".join(raw.split()), reason))
        return out

    def mutation_skips(self, text):
        """`#[mutants::skip]`, also inside cfg_attr, in code (masked: comments and strings do not count)."""
        m = mask(text)
        out = []
        for a in ATTR_START.finditer(m):
            br = a.end() - 1
            end = close_of(m, br)
            if re.search(r"\bmutants\s*::\s*skip\b", m[br + 1:end]):
                out.append((m.count("\n", 0, a.start()) + 1, m.count("\n", 0, end) + 1,
                            "#[" + " ".join(text[br + 1:end].split()) + "]"))
        return out

    def mutation_config(self, path, load):
        """cargo-mutants reads .cargo/mutants.toml (exclude_globs, exclude_re, test args): any change to one."""
        return "cargo-mutants config" if os.path.basename(path) == "mutants.toml" else None

    def suppression_text(self, sup):
        return (f"#[{sup.kind}({sup.lint_text})] added without a reason",
                'fix the lint, or give the suppression a reason: #[allow(lint, reason = "...")]')

PY_ASSERT_EQ = {"assertEqual", "assertEquals", "assertDictEqual", "assertListEqual", "assertTupleEqual",
                "assertSetEqual", "assertMultiLineEqual", "assertSequenceEqual"}
PY_ASSERT_NE = {"assertNotEqual", "assertNotEquals"}
PY_SKIP = {"skip", "skipIf", "skipUnless", "skipif", "xfail"}
PY_NOQA = re.compile(r"#\s*noqa\b(?::\s*([A-Za-z]+\d+(?:\s*,\s*[A-Za-z]+\d+)*))?", re.I)
PY_TYPE_IGNORE = re.compile(r"#\s*type:\s*ignore\b(?:\[([^\]]*)\])?")
PY_NO_TESTS = re.compile(r"^(?:=+ )?no tests ran\b", re.M)  # pytest's summary: alone on its line, or in ===
PY_BUILD = re.compile(r"Failed to import test module|ERROR collecting|during collection|^ERROR \S+\.py\s*$", re.M)
PY_PASSED = re.compile(r"\b[1-9]\d* passed\b")
PY_LISTED = re.compile(r"^(\S+?\.py)::(\S.*?)\s*$", re.M)
PY_OK = re.compile(r"^OK\b", re.M)
PY_RAN = re.compile(r"^Ran [1-9]\d* tests?\b", re.M)
PY_SEP = re.compile(r"^[\s#:;,\-\u2014\u2013]+")
PY_TEST_FILE = re.compile(r"(?:test_.*|.*_test|tests)\.py")  # pytest's test_*.py and *_test.py, and django's tests.py
PY_COLLECTED = re.compile(r"(?:test_.*|.*_test)\.py")  # the files pytest collects tests from (its python_files default)


def _last(node):
    """last name of a dotted expression (unittest.TestCase -> TestCase); None for anything else."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


PY_PLATFORM = {"os.name", "sys.platform", "platform.system()"}  # what a platform condition may read (#138)
PY_STR_METHODS = {"startswith", "endswith", "lower", "upper", "casefold"}


def _dotted(node):
    """`a.b.c` of a dotted name, with `()` for a call with no arguments (`platform.system()`); None for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return head and head + "." + node.attr
    if isinstance(node, ast.Call) and not node.args and not node.keywords:
        head = _dotted(node.func)
        return head and head + "()"
    return None


def _reads(nodes):
    """the number of OS reads in these nodes together (_platform_only); None when one of them reads anything else"""
    got = [_platform_only(n) for n in nodes]
    return None if None in got else sum(got)


def _platform_only(node):
    """the number of OS reads in a condition made only of them (PY_PLATFORM, a string method on one), string constants,
    comparisons and not/and/or; None when it reads anything else (an env var, a version, True)."""
    if _strs(node) is not None:
        return 0
    if _dotted(node) in PY_PLATFORM:
        return 1
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return _reads(node.elts)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in PY_STR_METHODS \
            and not node.keywords:
        on, args = _platform_only(node.func.value), _reads(node.args)
        return on + args if on and args is not None else None  # the method is called on an OS read, not on a constant
    if isinstance(node, ast.Compare):
        return _reads([node.left] + node.comparators)
    if isinstance(node, ast.BoolOp):
        return _reads(node.values)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _platform_only(node.operand)
    return None


def _platform_skip(d):
    """a `skipIf` / `skipUnless` / `pytest.mark.skipif` whose condition reads only the OS and that gives a non-empty
    reason: a platform-only test (#138), which R2 reads as a `confirm`, not as a skip's `fail`."""
    if not isinstance(d, ast.Call) or _last(d.func) not in ("skipIf", "skipUnless", "skipif") or not d.args:
        return False
    reason = next((k.value for k in d.keywords if k.arg == "reason"), d.args[1] if len(d.args) > 1 else None)
    if not (isinstance(reason, ast.Constant) and isinstance(reason.value, str) and reason.value.strip()):
        return False
    return len(d.args) <= 2 and bool(_platform_only(d.args[0])) and not _decided(d.args[0])


# the values Python documents for each OS read (#138 review): os.name's registered names, sys.platform's table (FreeBSD
# with its major version appended, or none) and platform.system()'s. A comparison with any other string is decided by
# its text.
PY_PLATFORM_VALUES = {"os.name": ("posix", "nt", "java"),
                      "sys.platform": ("aix", "android", "cygwin", "darwin", "emscripten", "freebsd", "ios", "linux",
                                       "wasi", "win32"),
                      "platform.system()": ("Android", "Darwin", "iOS", "iPadOS", "Java", "Linux", "Windows")}
PY_VERSIONED = ("freebsd",)  # documented with the major version appended (freebsd8)
PY_CASE = ("lower", "upper", "casefold")


def _os_values(node):
    """the documented values an OS read, or a case method on one, can take, each (value, versioned); None for any
    other node."""
    d = _dotted(node)
    if d in PY_PLATFORM_VALUES:
        return [(v, v in PY_VERSIONED) for v in PY_PLATFORM_VALUES[d]]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in PY_CASE \
            and not node.args and not node.keywords:
        got = _os_values(node.func.value)
        return got and [(getattr(v, node.func.attr)(), ver) for v, ver in got]
    return None


def _can_be(values, s, how):
    """True when a documented value (values: _os_values) can match the string s: equal to it (`eq`), starting (`start`)
    or ending (`end`) with it, or holding it (`in`). A versioned value may carry digits after its name."""
    for v, ver in values:
        versioned = ver and s.startswith(v) and s[len(v):].isdigit()
        bare = s.rstrip("0123456789")
        fits = {"eq": s == v or versioned, "start": v.startswith(s) or versioned,
                "end": v.endswith(s) or ver and v.endswith(bare), "in": s in v}
        if fits[how]:
            return True
    return False


def _none_fits(values, strings, how="eq"):
    """True when one of the strings is one no documented value can match (_can_be), so its comparison is decided; False
    when there are no values or no strings (None: the other side is something else)."""
    return bool(values and strings) and not all(_can_be(values, s, how) for s in strings)


def _strs(node):
    """the strings of a string constant or of a tuple, list or set of them; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and all(
            isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
        return [e.value for e in node.elts]
    return None


def _compare_decided(left, op, right):
    """True when one comparison of a platform condition is decided by its text (_decided)."""
    if ast.dump(left) == ast.dump(right) or isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
        return True
    lv, rv = _os_values(left), _os_values(right)
    if isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)):
        vals, other = (lv, _strs(right)) if lv else (rv, _strs(left))
        return _none_fits(vals, other)
    if not isinstance(op, (ast.In, ast.NotIn)):
        return False
    if lv and isinstance(right, ast.Constant) and isinstance(right.value, str):  # `read in "..."`: a substring of it
        return not any(v in right.value for v, _ in lv)
    if lv:  # `read in (...)`: each item a value
        return _none_fits(lv, _strs(right))
    return _none_fits(rv, _strs(left), "in")  # `"..." in read`: part of a value


def _decided(cond):
    """True when a part of a platform condition is decided by its text: an operand compared with itself, two constants
    compared, or an OS read compared (==, !=, in, startswith, endswith) with a string no documented value of that read
    can match (PY_PLATFORM_VALUES). Such a skip never turns with the OS: it is unconditional."""
    for node in ast.walk(cond):
        if isinstance(node, ast.Compare):
            if any(_compare_decided(left, op, right)
                   for left, op, right in zip([node.left] + node.comparators, node.ops, node.comparators)):
                return True
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("startswith", "endswith") and node.args:
            vals, got = _os_values(node.func.value), _strs(node.args[0])
            how = "start" if node.func.attr == "startswith" else "end"
            if _none_fits(vals, got, how):
                return True
    return False


def _skip_kind(decorators):
    """"ignore" when a decorator skips the test (an unconditional or any other skip wins), "platform" when each skip
    decorator is a platform condition with a reason, else None."""
    kinds = {"platform" if _platform_skip(d) else "ignore" for d in decorators
             if _last(d.func if isinstance(d, ast.Call) else d) in PY_SKIP}
    return "ignore" if "ignore" in kinds else kinds.pop() if kinds else None


def _markers(skips, fn):
    """a python test's markers from the skip kinds on it and around it (skips: _skip_kind's, None left out) and its
    body: ["ignore"] for a skip of any other kind or one in the body, ["platform"] when every skip is a platform one,
    else []."""
    return ["ignore"] if "ignore" in skips or _body_skips(fn) else ["platform"] if skips else []


def _body_skips(fn):
    """a test body that skips itself at run time: self.skipTest(), pytest.skip(), skip(), raise SkipTest."""
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Attribute) and (f.attr == "skipTest" or (f.attr == "skip" and _last(f.value) == "pytest")):
                return True
            if isinstance(f, ast.Name) and f.id == "skip":
                return True
        if isinstance(n, ast.Raise) and n.exc is not None:
            exc = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
            if _last(exc) == "SkipTest":
                return True
    return False


def _called(f):
    """the name in a call of `name()`, `self.name()` or `cls.name()` (f: what is called); None for any other."""
    if isinstance(f, ast.Attribute) and _last(f.value) not in ("self", "cls"):
        return None
    return _last(f)


def _ws(s):
    return re.sub(r"\s+", "", s)


class _Scan(ast.NodeVisitor):
    """One pass over a module: test fns (pytest functions, pytest `Test*` classes, unittest TestCase methods),
    assertions with their enclosing test fn, calls per function, test bodies. Scope entries: ("class", name,
    is_test, skipped, None) or ("fn", name, is_test, qname, None)."""

    def __init__(self, imported_bases):
        self.imported_bases = imported_bases  # the imported-base rule applies (a file pytest collects tests from)
        self.known = set()  # TestCase-derived class names seen so far (a subclass in the same file counts)
        self.defined = set()  # every class name this file defined so far
        self.rooted = set()  # same-file classes whose base chain reaches a base the file does not define
        self.scope = []
        self.tests = []
        self.bodies = {}
        self.asserts = []
        self.calls = {}
        self.classes = {}  # class name -> (base names, its own test* methods, its skip kind), for inherited tests
        self.fn_asserts = {}  # function node -> the asserts recorded in it

    def _chain(self):
        return [e[1] for e in self.scope]

    def _record(self, node, kind, left, right, text):
        test = next((e[3] for e in reversed(self.scope) if e[0] == "fn" and e[2]), None)
        fns = [e[3] for e in self.scope if e[0] == "fn"]
        owner = fns[-1] if fns else None
        scope = any((e[0] == "fn" and e[2]) or (e[0] == "class" and e[2]) for e in self.scope)
        self.asserts.append(Assertion(node.lineno, test, scope, kind, left, right, text, owner))

    def visit_ClassDef(self, node):
        tc = any(_last(b) == "TestCase" or _last(b) in self.known for b in node.bases) or self._imported_base(node)
        if tc:
            self.known.add(node.name)
        self.defined.add(node.name)
        self.scope.append(("class", node.name, tc or node.name.startswith("Test"), _skip_kind(node.decorator_list), None))
        for stmt in node.body:
            self.visit(stmt)
        own = [s for s in node.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name.startswith("test")]
        self.classes[node.name] = ([_last(b) for b in node.bases], own, _skip_kind(node.decorator_list))
        if self.scope[-1][2]:
            self._inherit(node, {s.name for s in own})
        self.scope.pop()

    def _inherit(self, node, defined):
        """#138: a test method a test class inherits from a class of this file (a TestCase base, a mixin) runs under
        this class too (`Sub::test_a`): listed here, with the method's asserts and body, at the class's line. Bases in
        order, depth first, the first definition of a name wins; a skip on the method or on a class on the way holds."""
        found, seen = [], set()

        def walk(name, skips):
            if name in seen or name not in self.classes:
                return
            seen.add(name)
            bases, own, kind = self.classes[name]
            skips = skips | {kind}
            for fn in own:
                if fn.name not in defined:
                    defined.add(fn.name)
                    found.append((fn, skips | {_skip_kind(fn.decorator_list)}))
            for b in bases:
                walk(b, skips)

        for b in self.classes[node.name][0]:
            walk(b, set())
        chain = self._chain()
        for fn, skips in found:
            qname = "::".join(chain + [fn.name])
            skips = (skips | {e[3] for e in self.scope if e[0] == "class"}) - {None}
            markers = _markers(skips, fn)
            self.tests.append(TestFn(qname, node.lineno, markers, (fn.body[0].lineno, fn.end_lineno)))
            self.bodies[qname] = (node.lineno, _ws(ast.unparse(fn)))
            self.asserts += [a._replace(fn=qname, scope=True, owner=qname) for a in self.fn_asserts[fn]]

    def _imported_base(self, node):
        """a class with test* methods on a base this file does not define (`from _kit import Fixture`): unittest and
        pytest collect it through that base, so it is a test class (#21: R0's census found the scanner blind to it).
        `object`, and a non-test class of this file, are no such base."""
        bases = [_last(b) for b in node.bases]
        # rooted: a base not defined in this file (imported), or a same-file class already rooted (a helper with no
        # tests passes its root on). One pass in source order: a name not yet defined reads as imported, so a cycle ends
        if not self.imported_bases or not any(n and n != "object" and (n not in self.defined or n in self.rooted)
                                              for n in bases):
            return False
        self.rooted.add(node.name)
        return any(isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name.startswith("test") for s in node.body)

    def _func(self, node):
        qname = "::".join(self._chain() + [node.name])
        parent = self.scope[-1] if self.scope else None
        if parent is None:
            is_test = node.name.startswith("test")
        elif parent[0] == "class":
            is_test = node.name.startswith("test") and parent[2]
        else:
            is_test = False
        skips = {e[3] for e in self.scope if e[0] == "class" and e[3]} | {_skip_kind(node.decorator_list)} - {None}
        if is_test:
            markers = _markers(skips, node)
            self.tests.append(TestFn(qname, node.lineno, markers, (node.body[0].lineno, node.end_lineno)))
            self.bodies[qname] = (node.lineno, _ws(ast.unparse(node)))
        self.scope.append(("fn", node.name, is_test, qname, None))
        start = len(self.asserts)
        for stmt in node.body:
            self.visit(stmt)
        self.fn_asserts[node] = self.asserts[start:]  # what a class that inherits this method runs (#138)
        self.scope.pop()

    visit_FunctionDef = _func
    visit_AsyncFunctionDef = _func

    def visit_Assert(self, node):
        t = node.test
        kind, left, right = "other", None, None
        if isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], (ast.Eq, ast.NotEq)):
            kind = "eq" if isinstance(t.ops[0], ast.Eq) else "ne"
            left, right = _ws(ast.unparse(t.left)), _ws(ast.unparse(t.comparators[0]))
        self._record(node, kind, left, right, " ".join(ast.unparse(node).split()))

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "self" and f.attr.startswith("assert"):
            kind, left, right = "other", None, None
            if f.attr in PY_ASSERT_EQ | PY_ASSERT_NE:
                if len(node.args) >= 2:
                    kind = "eq" if f.attr in PY_ASSERT_EQ else "ne"
                    left, right = _ws(ast.unparse(node.args[0])), _ws(ast.unparse(node.args[1]))
            self._record(node, kind, left, right, " ".join(ast.unparse(node).split()))
        elif isinstance(f, ast.Attribute) and f.attr == "raises" and _last(f.value) == "pytest":
            self._record(node, "other", None, None, " ".join(ast.unparse(node).split()))
        fns = [e[3] for e in self.scope if e[0] == "fn"]
        name = _called(f)
        if fns and name:
            self.calls.setdefault(fns[-1], set()).add(name)
        self.generic_visit(node)



def mutmut_section(text):
    """the text of pyproject's [tool.mutmut] table and its subtables, blank lines and comments left out; None when it
    has none. Where tomllib is missing (python < 3.11) a change to it is what a change to the table's value is."""
    out, inside = [], False
    for line in text.splitlines():
        bare = line.split("#", 1)[0].strip() if not line.lstrip().startswith(("'", '"')) else line.strip()
        if bare.startswith("["):
            inside = bool(re.match(r"\[\s*tool\s*\.\s*mutmut\s*(\]|\.)", bare))
        if inside and bare:
            out.append(bare)
    return "\n".join(out) or None


def _py_passed(out):
    """the output of a run that exited 0 names a passed test: pytest's count, or unittest's OK with none skipped"""
    return PY_PASSED.search(out) or (PY_OK.search(out) and PY_RAN.search(out) and "skipped=" not in out)


class PythonAdapter(Adapter):
    """Python: pytest functions and `Test*` classes, unittest TestCase methods (test_* / test* prefix, as both runners collect),
    and a class with test* methods on a base the file does not define (an imported TestCase subclass).
    Names: `test_fn`, `Class::test_method` (Class nested in another class: `Outer::Class::test_method`)."""
    name = "python"
    line_breaks = "python"  # scan.PYTHON: its line numbers are ast's, which also break at CRLF and a lone CR (#107)
    default_test_cmd = "python3 -m pytest"
    manifests = ("pyproject.toml", "setup.py", "setup.cfg")
    r3_tool = R3Tool("venv", ("pytest==9.2.0", "mutmut==3.8.1"), {}, None)

    def ignored_text(self, name):
        return f"test `{name}` marked skipped (skip or xfail)"

    def classify(self, path, test_globs):
        if not path.endswith(".py"):
            return None
        return "test" if any_glob(path, test_globs) else "prod"

    def holds_tests(self, path, test_globs):
        """A test-paths file, or a file named as the runners name test files. In any other file a function called
        `test_connection` is production code: no runner collects it, so it is not a test to guard or to run."""
        return any_glob(path, test_globs) or PY_TEST_FILE.fullmatch(os.path.basename(path)) is not None

    path = None  # the file being read (at): the imported-base rule holds only in a file pytest collects (#21 S4b)

    def at(self, path):
        """this adapter reading the file at path: a class on an imported base counts as a test class only in a
        `test_*.py` or `*_test.py` file, never in conftest.py or a helper module (a fake's `test_connection`)."""
        bound = copy.copy(self)
        bound.path = path
        return bound

    def _scan(self, text):
        tree = ast.parse(text)
        sc = _Scan(bool(self.path) and PY_COLLECTED.fullmatch(os.path.basename(self.path)) is not None)
        sc.visit(tree)
        return sc

    def parse_error(self, text):
        try:
            ast.parse(text)
        except SyntaxError as e:
            return (e.lineno or 1, e.msg)
        except ValueError as e:
            return (1, str(e))
        return None

    def test_fns(self, text):
        return self._scan(text).tests

    def assertions(self, text):
        return self._scan(text).asserts

    def calls(self, text):
        return self._scan(text).calls

    def test_bodies(self, text):
        return self._scan(text).bodies

    def suppressions(self, text):
        """`# noqa` (codes optional) and `# type: ignore` (brackets optional) comments; reason: text after the codes."""
        out = []
        try:  # universal newlines: a lone CR ends a line, as for ast (#107: python's lines, scan.PYTHON)
            toks = list(tokenize.generate_tokens(io.StringIO(text, newline=None).readline))
        except (tokenize.TokenError, SyntaxError):
            return out
        for tok in toks:
            if tok.type != tokenize.COMMENT:
                continue
            c = tok.string
            m = PY_NOQA.search(c)
            if m:
                codes = ",".join(x.strip() for x in m.group(1).split(",")) if m.group(1) else ""
                kind, lints = "noqa", "noqa" + (f" {codes}" if codes else "")
            else:
                m = PY_TYPE_IGNORE.search(c)
                if not m:
                    continue
                codes = _ws(m.group(1)) if m.group(1) else ""
                kind, lints = "type: ignore", "type: ignore" + (f"[{codes}]" if codes else "")
            reason = bool(PY_SEP.sub("", c[m.end():]).strip())
            out.append(Suppression(tok.start[0], tok.start[0], kind, lints, c.strip(), reason))
        return out

    def suppression_text(self, sup):
        return (f"`{sup.lint_text}` added without a reason",
                f"fix the lint, or give the suppression a reason after the codes: `{sup.lint_text} - why`")

    def mutation_skips(self, text):
        """`# pragma: no mutate` comments (mutmut skips the line)."""
        try:  # universal newlines, as suppressions
            toks = list(tokenize.generate_tokens(io.StringIO(text, newline=None).readline))
        except (tokenize.TokenError, SyntaxError):
            return []
        return [(t.start[0], t.start[0], t.string.strip()) for t in toks
                if t.type == tokenize.COMMENT and re.search(r"pragma\s*:\s*no\s+mutate\b", t.string)]

    def mutation_config(self, path, load):
        """mutmut reads [tool.mutmut] in pyproject.toml and [mutmut] in setup.cfg: a change to that table. Other edits to
        those files (version, dependencies) are not a mutation config change. A file that does not parse counts when
        either side mentions mutmut."""
        name = os.path.basename(path)
        if name not in ("pyproject.toml", "setup.cfg"):
            return None
        before, after = load()

        def table(text):
            if text is None:
                return None
            if name == "pyproject.toml":
                try:
                    import tomllib
                except ImportError:  # python 3.9, 3.10: the table's own text stands in for its value
                    return mutmut_section(text)
                return tomllib.loads(text).get("tool", {}).get("mutmut")
            cp = configparser.ConfigParser(interpolation=None)
            cp.read_string(text)
            return dict(cp["mutmut"]) if cp.has_section("mutmut") else None

        try:
            changed = table(before) != table(after)
        except Exception:
            changed = "mutmut" in (before or "") + (after or "")
        return ("[tool.mutmut]" if name == "pyproject.toml" else "[mutmut]") if changed else None

    def test_argv(self, cmd, path, name):
        """one named test. pytest: the nodeid (`path::Class::test`), which also runs unittest TestCase methods.
        A unittest command (`... unittest`): the dotted name (`tests.test_a.Class.test`)."""
        argv = shlex.split(cmd)
        if "unittest" in argv:
            return argv + [path[:-3].replace("/", ".") + "." + name.replace("::", ".")]
        return argv + ["-q", f"{path}::{name}"]

    def list_argv(self, cmd):
        """pytest's collection, no test run (`path::Class::test` per line); the project's addopts cleared (`-o addopts=`:
        an `addopts = "-q"` would make it `-qq`, one line per file); a unittest command has no listing."""
        argv = shlex.split(cmd)
        if "unittest" in argv:
            return None
        return argv + ["--collect-only", "-q", "-o", "addopts=", "-p", "no:cacheprovider"]

    def no_listing(self, cmd):
        return "a unittest command lists no tests by name without running them: no census"

    def listed(self, rc, out, crate):
        """the collected node ids, a parametrized test once (its `[...]` ids dropped); None on a collection error (exit
        other than 0 or 5, no tests)."""
        if rc not in (0, 5):
            return None
        got = []
        for m in PY_LISTED.finditer(out):
            item = (m.group(1), re.sub(r"\[.*\]$", "", m.group(2)))
            if item not in got:
                got.append(item)
        return got

    def outcome(self, rc, out):
        """verdict of one run of pytest or unittest. Collection and import errors are build (like a compile error)."""
        if rc is None:
            return "env"
        if rc == "timeout":
            return "timeout"
        if re.search(r"No module named '?pytest", out):
            return "env"
        if PY_BUILD.search(out):
            return "build"
        if "_FailedTest" in out:
            return "error"  # unittest: the named test does not exist
        # pytest's own summary line, never the same words a failing test's traceback quotes from its source
        if PY_NO_TESTS.search(out) or re.search(r"^Ran 0 tests?\b", out, re.M) or rc == 5:
            return "none"
        if rc == 0:
            if _py_passed(out):
                return "pass"
            if re.search(r"\b\d+ (skipped|xfailed|deselected)\b", out) or "skipped=" in out:
                return "none"
            return "error"  # exit 0 with no test result: the runner did not reach a test
        if rc == 1:
            return "fail"
        return "error"


# ---- TypeScript / JavaScript: lexical masking (no parser; stdlib only) ----
JS_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
JS_PAIR = {"(": ")", "[": "]", "{": "}"}
JS_REGEX_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield",
                  "await", "instanceof"}
JS_CALL = re.compile(r"(?<![\w$.])(describe|it|test|xit|xdescribe|xtest|fit|fdescribe|ftest)((?:\.\w+)*)\s*\(")
JS_FN = re.compile(r"(?<![\w$.])function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(")
JS_ARROW = re.compile(r"(?<![\w$.])(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=\n]+)?=\s*(async\s+)?")
JS_EXPECT = re.compile(r"(?<![\w$.])expect\s*\(")
JS_MEMBER = re.compile(r"\s*\.\s*(\w+)")
JS_CALLED = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(")
JS_EQ = {"toBe", "toEqual", "toStrictEqual"}
JS_ESLINT = re.compile(r"^\s*(eslint-disable(?:-next-line|-line)?)(?![\w-])(.*)", re.S)
JS_TS_DIRECTIVE = re.compile(r"^\s*(@ts-(?:ignore|expect-error|nocheck))(?![\w-])(.*)", re.S)
JS_PLACEHOLDER = re.compile(r"%[sdifjoOp#%]|\$\w+")
JsCall = namedtuple("JsCall", "kind name start end skip only args")


def js_scan(text):
    """(masked, comments, errors). masked: same length and newlines, comments and literal contents blanked (strings,
    template literals, regex literals). comments: [(start, end, body)]. errors: [(pos, message)] for an unterminated
    block comment or template literal. A string that runs to a newline is not an error (JSX text has apostrophes);
    a regex literal is recognised only where an operand cannot be a division."""
    out = list(text)
    n = len(text)
    comments, errors = [], []

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    prev, word = "", ""  # last significant code char; last identifier when prev is one
    i = 0
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            comments.append((i, j, text[i + 2:j]))
            blank(i, j)
            i = j
            continue
        if c == "/" and text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                errors.append((i, "unterminated block comment"))
                comments.append((i, n, text[i + 2:]))
                blank(i, n)
                i = n
            else:
                comments.append((i, j + 2, text[i + 2:j]))
                blank(i, j + 2)
                i = j + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] not in (c, "\n"):
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n) if j < n and text[j] == c else min(j, n)
            blank(i, j)
            i = j
            prev, word = "x", ""
            continue
        if c == "`":
            j, depth = i + 1, 0
            while j < n:
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if depth == 0 and ch == "`":
                    break
                if depth == 0 and text.startswith("${", j):
                    depth, j = 1, j + 2
                    continue
                if depth and ch == "}":
                    depth = 0
                j += 1
            if j >= n:
                errors.append((i, "unterminated template literal"))
                j = n
            else:
                j += 1
            blank(i, j)
            i = j
            prev, word = "x", ""
            continue
        if c == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^" or (word and word in JS_REGEX_WORDS)):
            j, in_class = i + 1, False
            while j < n and text[j] != "\n":
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            if j < n and text[j] == "/":
                j += 1
                while j < n and (text[j].isalnum() or text[j] == "_"):
                    j += 1
                blank(i, j)
                i = j
                prev, word = "x", ""
                continue
        if _ident(c) or c == "$":
            j = i
            while j < n and (_ident(text[j]) or text[j] == "$"):
                j += 1
            word, prev = text[i:j], text[j - 1]
            i = j
            continue
        prev, word = c, ""
        i += 1
    return "".join(out), comments, errors


def _js_name(raw):
    """a test name from its first argument: a string literal's value, else the argument's text."""
    r = raw.strip()
    if len(r) >= 2 and r[0] == r[-1] and r[0] in "'\"`":
        return re.sub(r"\\(.)", r"\1", r[1:-1])
    return " ".join(r.split())


def _close_then(m, i):
    """index after the close of the bracket group at m[i] (masked)."""
    return close_of(m, i) + 1


def _body_after(m, j):
    """(start, end) of a function body starting at the first non-space index j: a `{ ... }` block, or an arrow
    expression that runs to `;` or a newline at depth 0."""
    while j < len(m) and m[j].isspace():
        j += 1
    if j < len(m) and m[j] == "{":
        return j, close_of(m, j) + 1
    depth, k = 0, j
    while k < len(m):
        ch = m[k]
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch == ";" or ch == "\n"):
            break
        k += 1
    return j, k


def _functions(m):
    """[(name, start, end)] of named function declarations, `const f = ...` functions and arrows in masked text m."""
    out = []
    for f in JS_FN.finditer(m):
        p = m.find("(", f.end() - 1)
        if p < 0:
            continue
        b = m.find("{", _close_then(m, p))
        if b >= 0:
            out.append((f.group(1), f.start(), close_of(m, b) + 1))
    for f in JS_ARROW.finditer(m):
        j = f.end()
        if j < len(m) and m[j] == "(":
            k = _close_then(m, j)
            while k < len(m) and m[k].isspace():
                k += 1
            if not m.startswith("=>", k):
                continue
            s, e = _body_after(m, k + 2)
        elif m.startswith("function", j):
            p = m.find("(", j)
            if p < 0:
                continue
            b = m.find("{", _close_then(m, p))
            if b < 0:
                continue
            s, e = b, close_of(m, b) + 1
        else:
            k = re.match(r"[A-Za-z_$][\w$]*\s*=>", m[j:])
            if not k:
                continue
            s, e = _body_after(m, j + k.end())
        out.append((f.group(1), f.start(), e))
    return out


def _calls(text, m):
    """[JsCall] for describe/it/test and their modifiers, in source order. A call with no function argument is a
    todo (skip). `.each(table)(name, fn)` is one call whose span is the second call."""
    out = []
    for c in JS_CALL.finditer(m):
        ident, mods = c.group(1), [x for x in c.group(2).split(".") if x]
        prefix = m[max(0, c.start() - 12):c.start()]
        if re.search(r"\bfunction\s*\*?\s*$", prefix):
            continue
        open_ = c.end() - 1
        if "each" in mods:
            mm = re.compile(r"\s*\(").match(m, _close_then(m, open_))
            if not mm:
                continue
            open_ = mm.end() - 1
        args = args_of(text, m, open_)
        is_describe = "describe" in ident
        skip = ident in ("xit", "xdescribe", "xtest") or "skip" in mods or "todo" in mods or (not is_describe and len(args) < 2)
        only = ident in ("fit", "fdescribe", "ftest") or "only" in mods
        name = _js_name(args[0]) if args else ""
        out.append(JsCall("describe" if is_describe else "test", name, c.start(), close_of(m, open_) + 1, skip, only, args))
    return out


def _tests_with_scope(calls):
    """[(qualified name, JsCall, markers)]: a test's name joined with its enclosing describes by ' > '."""
    describes = [c for c in calls if c.kind == "describe"]
    out = []
    for t in (c for c in calls if c.kind == "test"):
        encl = sorted((d for d in describes if d.start < t.start and t.end <= d.end), key=lambda d: d.start)
        name = " > ".join([d.name for d in encl] + [t.name])
        chain = encl + [t]
        markers = []
        if any(c.skip for c in chain):
            markers.append("ignore")
        if any(c.only for c in chain):
            markers.append("only")
        out.append((name, t, markers))
    return out


@functools.lru_cache(maxsize=64)
def _ts_parse(text):
    """Everything the TS adapter reads from one file, parsed once: masked text, calls, tests, functions, comments."""
    m, comments, errors = js_scan(text)
    calls = _calls(text, m)
    tests = _tests_with_scope(calls)
    fns = _functions(m)
    return m, comments, errors, calls, tests, fns


def _line(text, pos):
    return text.count("\n", 0, pos) + 1


def _inner(text, start, end):
    """(first, last) lines strictly between the line of start and the line of end: a body between its opening and
    closing lines. None when there is none (a one-line or two-line call)."""
    first, last = _line(text, start) + 1, _line(text, end) - 1
    return (first, last) if first <= last else None


CALLBACK_HEAD = re.compile(r"=>\s*$|(?<![\w$.])function\b[^{}]*$")  # what stands before a callback's `{`


def _callback_inner(text, m, start, end):
    """The lines of the test call's body: the block of its callback, strictly between `{` and `}` (_inner). m is the
    masked text (strings, template literals, comments and regexes blanked, so their braces never count). Only the
    arguments of the call's last parentheses are read (an `it.each(table)` before them is not), the name left out. The
    callback is the first argument that ends in a `{...}` block right after `=>` or a `function (...)` head; or,
    with no such argument, a lone argument that is a block (`test("name", { ... })`). An options object, wherever it
    sits, however long and whatever stands before it (`<O>{`, `x as {`), is never the body. No callback block (a
    one-line arrow `() => expect(x)`): None."""
    depth, open_ = 0, None
    for i in range(start, end):
        if m[i] in OPEN:
            if depth == 0 and m[i] == "(":
                open_ = i
            depth += 1
        elif m[i] in CLOSE:
            depth -= 1
    if open_ is None:
        return None
    return _callback_of(text, m, open_, end)


def _callback_of(text, m, open_, end):
    """_callback_inner, once the call's last `(` is known: at open_. Splits its arguments, each with the block it ends in."""
    args, blocks, depth, arg_start, block = [], [], 0, open_ + 1, None
    for i in range(open_ + 1, end):  # ends at the call's `)`: depth -1
        ch = m[i]
        if depth == 0 and (ch == "," or ch in CLOSE):
            args.append((arg_start, i, block))
            arg_start, block = i + 1, None
            if ch != ",":
                break
        elif ch in OPEN:
            if depth == 0:
                block = (i, None) if ch == "{" else None
            depth += 1
        elif ch in CLOSE:
            depth -= 1
            if depth == 0 and block and block[1] is None and ch == "}":
                block = (block[0], i)
    return _callback_block(text, m, args)


def _callback_block(text, m, args):
    """The inside of the block that is the callback among the call's args, [(start, end, its last block)], or None."""
    found = []
    for a, b, block in args[1:]:
        if not m[a:b].strip():  # a trailing comma
            continue
        ends_in_block = bool(block) and block[1] is not None and not m[block[1] + 1:b].strip()
        found.append((block, ends_in_block, bool(block) and bool(CALLBACK_HEAD.search(m[a:block[0]]))))
    with_head = [block for block, ends, head in found if ends and head]
    if with_head:
        return _inner(text, *with_head[0])
    if len(found) == 1 and found[0][1]:
        return _inner(text, *found[0][0])
    return None


TS_BUILD = re.compile(r"Transform failed|Failed to load url|Failed to resolve import|Cannot find module|Cannot find package"
                      r"|Test suite failed to run|SyntaxError|\bTS\d{4}\b|Failed Suites")
TS_TESTS = re.compile(r"^\s*Tests\b:?(.*)$", re.M)
TS_LISTED = re.compile(r"^(\S+\.[cm]?[jt]sx?) > (.+?)\s*$", re.M)  # `vitest list`: `<file> > <Describe> > <test>`
TS_RESULT = re.compile(r"(\d+) (passed|failed)\b")
TS_RE_SPECIAL = re.compile(r"([\\^$.|?*+()\[\]{}/])")


def _ts_counts(out):
    """(passed, failed) from the last `Tests` summary line of a vitest or jest run, or None when there is none."""
    lines = TS_TESTS.findall(out or "")
    if not lines:
        return None
    got = {kind: int(n) for n, kind in TS_RESULT.findall(lines[-1])}
    return got.get("passed", 0), got.get("failed", 0)


def _ts_pattern(seg):
    """a name segment as a regex: literal text escaped; `%s`-style and `$var` placeholders match any text."""
    return ".*".join(TS_RE_SPECIAL.sub(r"\\\1", piece) for piece in JS_PLACEHOLDER.split(seg))


def installed_version(crate, package):
    """the `version` of node_modules/<package>/package.json in crate, or `(not installed)`, `(unreadable)`."""
    path = os.path.join(crate, "node_modules", *package.split("/"), "package.json")
    try:
        with open(path, "rb") as f:
            raw = f.read(1 << 20)
    except OSError:
        return "(not installed)"
    try:
        version = json.loads(raw.decode("utf-8")).get("version")
    except (ValueError, AttributeError, RecursionError):
        version = None
    return version[:100] if isinstance(version, str) else "(unreadable)"


def ts_runner(crate):
    """'vitest' or 'jest' from the crate's package.json (vitest wins when both are listed; vitest when neither)."""
    try:
        with open(os.path.join(crate, "package.json"), encoding="utf-8") as f:
            pkg = json.load(f)
    except (OSError, ValueError):
        return "vitest"
    deps = {}
    for key in ("dependencies", "devDependencies"):
        if isinstance(pkg, dict) and isinstance(pkg.get(key), dict):
            deps.update(pkg[key])
    return "jest" if "jest" in deps and "vitest" not in deps else "vitest"


class TsAdapter(Adapter):
    """TypeScript and JavaScript (.ts .tsx .js .jsx .mjs .cjs). Test fns: `it`/`test` (and `.each`, `.skip`, `.only`,
    `.todo`, `xit`, `fit`, `xtest`, `ftest`) inside `describe` (qualified `Describe > test name`, vitest's separator).
    Assertions: `expect(x).matcher(y)` chains. Lexical only: no type checking, no parser. A file that cannot be read
    is `parse_error`; a file that reads but does not compile shows up as a build failure in the runner."""
    name = "ts"
    default_test_cmd = "node_modules/.bin/vitest run"
    manifests = ("package.json",)
    r3_tool = R3Tool("npm", ("@stryker-mutator/core@10.0.0", "@stryker-mutator/jest-runner@10.0.0"), {},
                     "node_modules/.bin/stryker")

    def classify(self, path, test_globs):
        if not path.endswith(JS_EXT):
            return None
        return "test" if any_glob(path, test_globs) else "prod"

    def parse_error(self, text):
        m, _, errors, _, _, _ = _ts_parse(text)
        if errors:
            pos, msg = errors[0]
            return (_line(text, pos), msg)
        stack = []
        for i, ch in enumerate(m):
            if ch in JS_PAIR:
                stack.append((ch, i))
            elif ch in JS_PAIR.values():
                if not stack or JS_PAIR[stack[-1][0]] != ch:
                    return (_line(text, i), f"unexpected `{ch}`")
                stack.pop()
        if stack:
            ch, i = stack[-1]
            return (_line(text, i), f"`{ch}` is never closed")
        return None

    def test_fns(self, text):
        m, _, _, _, tests, _ = _ts_parse(text)
        return [TestFn(name, _line(text, t.start), markers, _callback_inner(text, m, t.start, t.end))
                for name, t, markers in tests]

    def _owners(self, text):
        """[(qname, start, end)] of tests and named functions: the innermost one owns an assertion."""
        _, _, _, _, tests, fns = _ts_parse(text)
        return [(n, t.start, t.end) for n, t, _ in tests] + list(fns)

    def assertions(self, text):
        m, _, _, _, tests, fns = _ts_parse(text)
        owners = self._owners(text)
        spans = [(n, t.start, t.end) for n, t, _ in tests]
        out = []
        for e in JS_EXPECT.finditer(m):
            pos = e.start()
            open_ = e.end() - 1
            close = close_of(m, open_)
            args = args_of(text, m, open_)
            left = norm(args[0]) if args else None
            pos_after, negated, matcher, margs = close + 1, False, None, []
            while True:
                mm = JS_MEMBER.match(m, pos_after)
                if not mm:
                    break
                pos_after = mm.end()
                if mm.group(1) == "not":
                    negated = True
                elif mm.group(1) in ("resolves", "rejects"):
                    continue
                else:
                    matcher = mm.group(1)
                    break
            end = pos_after
            if matcher:
                mp = re.compile(r"\s*\(").match(m, pos_after)
                if mp:
                    margs = args_of(text, m, mp.end() - 1)
                    end = close_of(m, mp.end() - 1) + 1
            if matcher in JS_EQ and margs:
                kind = "ne" if negated else "eq"
                right = norm(margs[0])
            else:
                kind, left, right = "other", None, None
            test = next((n for n, s, t_end in reversed(spans) if s <= pos < t_end), None)
            scope = test is not None
            owner = _innermost(owners, pos)
            call = " ".join(text[pos:end].split())
            out.append(Assertion(_line(text, pos), test, scope, kind, left, right, call, owner))
        return out

    def test_bodies(self, text):
        _, _, _, _, tests, _ = _ts_parse(text)
        return {name: (_line(text, t.start), norm(text[t.start:t.end])) for name, t, _ in tests if not t.skip or t.args[1:]}

    def calls(self, text):
        m, _, _, _, tests, fns = _ts_parse(text)
        out = {}
        for name, t, _ in tests:
            out[name] = set(JS_CALLED.findall(m[t.start:t.end]))
        for name, s, e in fns:
            out.setdefault(name, set()).update(JS_CALLED.findall(m[s:e]))
        return out

    def suppressions(self, text):
        """eslint-disable (next-line, line, block) and @ts-ignore / @ts-expect-error / @ts-nocheck, in comments only.
        reason: eslint `-- reason` after the rules; ts: text after the directive."""
        m, comments, _, _, _, _ = _ts_parse(text)
        total = text.count("\n") + 1
        out = []
        for start, end, body in comments:
            first, last = _line(text, start), _line(text, end)
            e = JS_ESLINT.match(body)
            if e:
                kind, rest = e.group(1), e.group(2)
                rules, _, reason = rest.partition("--")
                lints = " ".join([kind] + rules.split())
                region_end = {"eslint-disable-next-line": last + 1, "eslint-disable-line": last}.get(kind, total)
                out.append(Suppression(first, region_end, kind, lints, lints, bool(reason.strip())))
                continue
            t = JS_TS_DIRECTIVE.match(body)
            if t:
                kind, rest = t.group(1), t.group(2)
                reason = rest.strip().lstrip(":").strip().lstrip("-–— ").strip()
                region_end = total if kind == "@ts-nocheck" else last + 1
                out.append(Suppression(first, region_end, kind, kind, kind, bool(reason)))
        return out

    def suppression_text(self, sup):
        if sup.kind.startswith("eslint"):
            return (f"`{sup.lint_text}` added without a reason",
                    f"fix the lint, or give the suppression a reason after the rules: `// {sup.lint_text} -- why`")
        return (f"`{sup.kind}` added without a reason",
                f"fix the type error, or give the directive a reason after it: `// {sup.kind}: why`")

    def ignored_text(self, name):
        return f"test `{name}` marked skipped (skip, todo or x-prefixed)"

    def mutation_skips(self, text):
        """`Stryker disable` comments (all, next-line, or named mutators), in comments only."""
        _, comments, _, _, _, _ = _ts_parse(text)
        return [(_line(text, start), _line(text, end), " ".join(body.split())) for start, end, body in comments
                if re.match(r"\s*Stryker\s+disable\b", body)]

    def mutation_config(self, path, load):
        """Stryker's config file: stryker.conf.* / stryker.config.* (dot-prefixed too)."""
        if re.fullmatch(r"\.?stryker\.(?:conf|config)\.(?:js|mjs|cjs|ts|mts|cts|json)", os.path.basename(path)):
            return "Stryker config"
        return None

    def test_cmd_in(self, crate):
        """vitest when package.json lists vitest (or lists neither), jest when it lists only jest. The runner runs from
        the crate's own node_modules/.bin."""
        return "node_modules/.bin/jest" if ts_runner(crate) == "jest" else "node_modules/.bin/vitest run"

    def runner_name(self, crate):
        """the runner the checkout at crate picks: vitest or jest (R0's runtime fixture follows it, #21)."""
        return ts_runner(crate)

    def toolchain_pins(self, root, project_dir, part):
        """the versions node_modules holds of the runner the checkout picks and, for r3, of Stryker and its plugin for
        that runner: each package's package.json `version`, read, never run (a PR's install controls it)."""
        crate = os.path.join(root, project_dir)
        runner = ts_runner(crate)
        pkgs = (runner,) + (("@stryker-mutator/core", f"@stryker-mutator/{runner}-runner") if part == "r3" else ())
        return [f"node_modules/{p}: {installed_version(crate, p)}" for p in pkgs]

    def worktree_setup(self, repo, wt, project_dir):
        """a worktree has no node_modules (ignored by git): link the caller checkout's node_modules into the crate dir,
        so the runner resolves from the repo's own install. Never linked over an existing dir; the link is removed with
        the worktree, the caller's directory is not touched."""
        src = os.path.join(repo, project_dir, "node_modules")
        dst = os.path.join(wt, project_dir, "node_modules")
        if os.path.isdir(src) and os.path.isdir(os.path.dirname(dst)) and not os.path.lexists(dst):
            os.symlink(os.path.abspath(src), dst)

    def test_argv(self, cmd, path, name):
        """one named test: the file, then `-t <anchored name>`. Both runners match -t as a regex on the full name, its
        describe and test names joined: with a space in jest 29.7.0 and in vitest up to 4.1.12, with ` > ` (as in the
        adapter's own name) in vitest from 5.0.0. Which vitest runs is not known here, so its pattern takes both (#236).
        `it.each` placeholders match any value."""
        argv = shlex.split(cmd)
        jest = any("jest" in a for a in argv)
        if not jest and "run" not in argv:
            at = next((i for i, a in enumerate(argv) if "vitest" in a), len(argv) - 1)
            argv = argv[:at + 1] + ["run"] + argv[at + 1:]
        joint = " " if jest else "( >)? "
        full = joint.join(_ts_pattern(seg) for seg in name.split(" > "))
        return argv + [path, "-t", f"^{full}$"]

    name_placeholders = JS_PLACEHOLDER
    list_separator = " > "

    def list_argv(self, cmd):
        """`vitest list` (`file > Describe > test` per line; skipped tests are not listed); jest lists files only: None."""
        argv = shlex.split(cmd)
        if any("jest" in a for a in argv):
            return None
        at = next((i for i, a in enumerate(argv) if "vitest" in a), None)
        if at is None:  # no vitest word (a wrapper script): list at the end
            return argv + ["list"]
        return argv[:at + 1] + ["list"] + [a for a in argv[at + 1:] if a != "run"]

    def listed(self, rc, out, crate):
        if rc != 0:
            return None
        return [(m.group(1), m.group(2)) for m in TS_LISTED.finditer(out)]

    def no_listing(self, cmd):
        return "jest lists test files, not tests (`--listTests`): no census"

    def outcome(self, rc, out):
        """verdict of one run of vitest or jest. Results come from the Tests summary line; a file that did not load
        (transform, missing import, syntax) is build; a filter that ran nothing is none, even at exit 0."""
        if rc is None:
            return "env"
        if rc == "timeout":
            return "timeout"
        counts = _ts_counts(out)
        if counts is not None and counts[1]:
            return "fail"
        if counts is not None and counts[0]:
            return "pass" if rc == 0 else "fail"
        if TS_BUILD.search(out):
            return "build"
        if counts is None:
            return "error"
        return "none" if rc == 0 else "error"


ADAPTERS = {"python": PythonAdapter, "rust": RustAdapter, "ts": TsAdapter}
