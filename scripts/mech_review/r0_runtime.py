"""R0, the adapter proof (#21, parent #13): the runtime half. The adapter measured against the test runner, not just
against itself. Two parts, each with its own fingerprint, run where their tools are:
  run  (in `red`, the red-first job)  census: every test the runner lists (the adapter's list command) must be found by
       the scanner, `found/listed` with the misses named, on the fixture project and on the repo at head; assert
       density: the repo's tests with no recognised assert, listed, and above the limit (`[limits] assert-density`,
       default 10%) a needs-human fail until a person accepts the list (ACCEPTED, read at the base); runner controls:
       the fixture tests read pass, fail, none (skipped), build and none (no such test), and the skipped one carries
       the adapter's skip marker (the skip idiom)
  r3   (in `mutants`, shard 0)  the R3 control: the weak-assert fixture gives a MISSED mutant, the strong one none
A part's runner-dependent cases run only when its fingerprint is not in the cache dir (`--r0 DIR`) as passed: a
hash of the part, the stack's name and project dir, the adapter (an adapter file's bytes, a built-in's name), the
fixture dir, the ekit version (the plugin version and the engine's own source), the target OS, the commands the part
runs, the version lines of the toolchain programs the adapter names, and what the head's tree picks (tree_inputs,
#106: the runner and its fixture variant, the toolchain it pins; that runner's variant is the one the cases run). A hit
skips the repo and fixture census and the controls (run) or the R3 control (r3); assert density, and in `red` the
census of the PR's changed test files, run on every run. The hit is read (prepare) before any PR code runs, and Cache
rewrites the dir at the end with only the verdicts that run decided: no sandbox (the job runs PR code), but a file
planted during the run does not outlive it.
A part runs only on the stack's target OS (n/a elsewhere).

Version probes run programs, so they keep #19's program rules (mutation_tool._program_path, mutation_tool._in_checkout,
adapter_file.launcher): a program on PATH's absolute entries or an absolute path, never one in the reviewed checkout,
and for an adapter file's programs never an interpreter, shell or launcher. A probe runs `<program> --version` (the
built-ins: ekit's own fixed argv) in an empty temp dir with a minimal environment. A program not probed is named in the
fingerprint's lines, never run. The runner controls and the census run the test command as R1 and R4 do.

Runtime fixtures: `runtime/` in the fixture dir (r0.builtin_fixtures, or `<adapter>.r0/` read at the base):
  controls.json   {"pass": {"file": F, "name": N}, "fail": ..., "skipped": ..., "build": ..., "no-such-test": ...}
                  file: project-relative; name: the adapter's name for the test (no-such-test: a name no test has)
  project/        the runnable project, every file `<name>.r0` (written without the suffix)
  build/          laid over the project for the build control only (a test file that does not build)
  r3/base/        the R3 control's base commit: a project whose suite passes (R3 needs a green baseline)
  r3/weak/, r3/strong/   each laid over r3/base as one PR's head: a production file and a test of it, weak (a
                  MISSED mutant) and strong (none)
The fixture project's tests sit under tests/ (TEST_GLOBS), or where controls.json's `test-paths` globs say.
"""
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor

from . import adapter_file, gitio, mutants, mutation_tool, mutmut_version, r0, red, report, stack_plan, stryker_version
from .gitio import Review, blob, changes
from .report import entry

PARTS = ("run", "r3")
BLOCKS = {"run": ("R1", "R2", "R4"), "r3": ("R3",)}  # the checks a failed part leaves unproven: n/a (blocked)
CONTROLS = {"pass": "pass", "fail": "fail", "skipped": "none", "build": "build", "no-such-test": "none"}
ACCEPTED = r0.ACCEPTED  # {"assert-density": {"<stack>": ["<path>::<test name>", ...]}}, read at the base
TEST_GLOBS = ("tests/**",)
PROBE_TIMEOUT = 60
JDK_LINE = re.compile(r"(?:java version|(?:launcher |daemon )?jvm)\s*:", re.I)  # mvn --version, gradle --version
DENSITY = r0.LIMITS["assert-density"][1]
CENSUS = r0.LIMITS["census"][1]
SHOWN = 10  # misses named in a note or an entry, the rest counted
OUTPUT_LINES, OUTPUT_CHARS, CMD_CHARS = 20, 2000, 300  # a failing control's output tail and command, capped (#139)
ENGINE = os.path.dirname(os.path.abspath(__file__))

PIP_SHOW = ["python3", "-m", "pip", "show", "mutmut"]
# the built-ins' toolchain programs, as ekit names them (fixed argv, ekit's own): the run part's and R3's
BUILTIN_PROBES = {
    "rust": {"run": (("cargo", "--version"), ("rustc", "--version")), "r3": (("cargo", "mutants", "--version"),)},
    "python": {"run": (("python3", "--version"), ("python3", "-m", "pytest", "--version")),
               # mutmut 3.8.1 reads its config as it starts, so `mutmut --version` fails outside a project: pip says
               "r3": (PIP_SHOW,)},
    "ts": {"run": (("node", "--version"),), "r3": (("node", "--version"),)},
}

# the built-ins whose R3 tool, given as an absolute --mutants-cmd, is probed `<it> --version` in r3 (ts: Stryker prints
# its version; mutmut's fails outside a project, so python's is not)
PROBED_MUTANTS_CMD = ("ts",)
AT_ONCE = ("python", "ts")  # the built-ins whose two R3 control runs go side by side: the caches they share hold (#252)

# dirs as {relpath: bytes}; globs: the fixture project's test paths (controls.json's test-paths, else TEST_GLOBS)
Runtime = namedtuple("Runtime", "controls project build r3_base weak strong where globs", defaults=(TEST_GLOBS,))


def loads(text):
    """json.loads with the engine's own nesting limit (mutation_tool.MAX_JSON_DEPTH), never Python's RecursionError, whose
    depth differs between interpreters: ValueError when it nests deeper."""
    if mutation_tool._too_deep(text):
        raise ValueError(f"nested too deep (more than {mutation_tool.MAX_JSON_DEPTH} levels)")
    return json.loads(text)


def host_os():
    """the OS this engine runs on, in target-os words."""
    return "macos" if sys.platform == "darwin" else "windows" if sys.platform.startswith(("win", "cygwin")) else "linux"


def _tree(path):
    """{relpath without `.r0`: bytes} of the `.r0` files under path ({} for no dir)."""
    out = {}
    if not os.path.isdir(path):
        return out
    for top, dirs, files in os.walk(path):
        dirs.sort()
        for fn in sorted(files):
            if fn.endswith(r0.SUFFIX):
                full = os.path.join(top, fn)
                rel = os.path.relpath(full, path).replace(os.sep, "/")[:-len(r0.SUFFIX)]
                with open(full, "rb") as f:
                    out[rel] = f.read()
    return out


def variant(fixtures_dir, runner=None):
    """the runtime fixture dir the part's cases run, or None: `runtime-<runner>/` for the checkout's runner when there
    is one (ts: runtime-jest/ for a jest checkout), else `runtime/`."""
    if not fixtures_dir:
        return None
    rt = os.path.join(fixtures_dir, "runtime")
    if runner and os.path.isdir(f"{rt}-{runner}"):
        rt = f"{rt}-{runner}"
    return rt if os.path.isdir(rt) else None


def load_runtime(fixtures_dir, runner=None):
    """Runtime of a fixture dir's variant (variant()), or None when it has no runtime/ dir. r0.FixtureError: a
    controls.json that does not read."""
    rt = variant(fixtures_dir, runner)
    if rt is None:
        return None
    path = os.path.join(rt, "controls.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = loads(f.read())
    except FileNotFoundError:
        raw = {}
    except (OSError, ValueError) as e:
        raise r0.FixtureError(f"R0 runtime fixture {path}: cannot read: {e}") from None
    controls = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if k not in CONTROLS:
            continue
        if not (isinstance(v, dict) and isinstance(v.get("file"), str) and isinstance(v.get("name"), str)):
            raise r0.FixtureError(f"R0 runtime fixture {path}: `{k}`: want {{\"file\": ..., \"name\": ...}}")
        controls[k] = (v["file"], v["name"])
    return Runtime(controls, _tree(os.path.join(rt, "project")), _tree(os.path.join(rt, "build")),
                   _tree(os.path.join(rt, "r3", "base")), _tree(os.path.join(rt, "r3", "weak")),
                   _tree(os.path.join(rt, "r3", "strong")), rt, _fixture_globs(raw, path))


def _fixture_globs(raw, path):
    """controls.json's `test-paths` (#22: tests that sit elsewhere, Maven's src/test/), else TEST_GLOBS."""
    if not isinstance(raw, dict) or "test-paths" not in raw:
        return TEST_GLOBS
    globs = raw["test-paths"]
    if isinstance(globs, list) and globs and all(isinstance(g, str) and g for g in globs):
        return tuple(globs)
    raise r0.FixtureError(f"R0 runtime fixture {path}: `test-paths`: want a list of globs, such as [\"src/test/**\"]")


def _write_tree(root, *trees):
    for tree in trees:
        for rel, raw in tree.items():
            full = os.path.join(root, *rel.split("/"))
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(raw)


# ---- the fingerprint ----

def _digest_dir(h, path):
    if not path or not os.path.isdir(path):
        h.update(b"no dir\0")
        return
    for top, dirs, files in os.walk(path):
        dirs.sort()
        for fn in sorted(files):
            full = os.path.join(top, fn)
            h.update(os.path.relpath(full, path).replace(os.sep, "/").encode("utf-8", "surrogateescape") + b"\0")
            with open(full, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())


def engine_digest():
    """the engine's own source (scripts/mech_review/*.py), hashed: a change to ekit between releases is a change too."""
    h = hashlib.sha256()
    for fn in sorted(os.listdir(ENGINE)):
        if fn.endswith(".py"):
            with open(os.path.join(ENGINE, fn), "rb") as f:
                h.update(fn.encode() + b"\0" + hashlib.sha256(f.read()).digest())
    return h.hexdigest()[:16]


def _words(cmd):
    try:
        return shlex.split(cmd or "")
    except ValueError:
        return []


def _own_version(tool, part, words):
    """the version args an adapter file declares for its R3 tool, when words is that tool's command; None for none"""
    if part == "r3" and tool.get("command") and _words(tool["command"])[:1] == words[:1]:
        return tool.get("version")
    return None


def probes(adapter, part, cmds):
    """[(argv, from a file: True, or "tool" for an adapter file's R3 tool)] the version probes of a part: a built-in's fixed argv (and for ts's r3, `--version` after
    an absolute --mutants-cmd's program), or for an adapter file `--version` after the program of each command it
    names (cmds: the part's commands, as the run will use them; the R3 tool's declared `version` args when it has
    them)."""
    if not getattr(adapter, "from_file", False):
        out = [(list(a), False) for a in BUILTIN_PROBES.get(adapter.name, {}).get(part, ())]
        words = _words(cmds[0]) if cmds else []
        if part == "r3" and adapter.name in PROBED_MUTANTS_CMD and words and os.path.isabs(words[0]):
            out.append(([words[0], "--version"], False))  # #106 review F6: CI's pinned Stryker, as --mutants-cmd
        return out
    out, seen = [], set()
    tool = getattr(adapter, "mutation_tool", None) or {}
    for cmd in cmds:
        words = _words(cmd)
        if not words or words[0] in seen:
            continue
        seen.add(words[0])
        version = _own_version(tool, part, words)
        out.append(([words[0]] + list(version or ["--version"]), "tool" if part == "r3" else True))
    return out


# paths each process resolves its own way (/proc/self/cwd, /dev/fd/N)
PER_PROCESS = ("/proc", "/dev/fd", "/dev/stdin", "/dev/stdout", "/dev/stderr")


def _under(path, top):
    top = top.rstrip(os.sep)
    return path == top or path.startswith(top + os.sep)


def _inside(real, roots):
    """True when the real path is, or lies in, one of roots (the reviewed checkout), roots' links resolved."""
    return any(_under(real, os.path.realpath(root)) for root in roots)


def _probe_path(roots):
    """[dir] of the probe's PATH (#106 review round 3): each absolute entry of this PATH, resolved to its real path,
    once; a relative or empty entry (it resolves against the probe's own dir, not where any check looked) and one whose
    real path is in roots (the reviewed checkout) are dropped. The interpreter check and the probe see this PATH."""
    out = []
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or not os.path.isabs(d):
            continue
        real = os.path.realpath(d)
        if real not in out and not _inside(real, roots):
            out.append(real)
    return out


def _java_home(roots):
    """(JAVA_HOME as the probe gets it or None, why no probe runs or None). A build tool runs the JDK JAVA_HOME names
    (#106 review F2), so the probe is handed only a value the engine resolved and checked, never the string: not
    absolute (it resolves against wherever the tool runs) or naming a per-process path (/proc, /dev/fd: each process
    resolves it its own way) is refused; else its real path, refused when it is in roots (the reviewed checkout)."""
    java_home = os.environ.get("JAVA_HOME")
    if not java_home:
        return None, None
    if not os.path.isabs(java_home):
        return None, f"JAVA_HOME is not an absolute path: {java_home[:200]}"
    real = os.path.realpath(java_home)
    if any(_under(p, top) for p in (re.sub(r"/+", "/", java_home), real) for top in PER_PROCESS):
        return None, f"JAVA_HOME names a per-process path: {java_home[:200]}"
    if _inside(real, roots):
        return None, f"JAVA_HOME in the reviewed checkout: {real}"
    return real, None


def _probe_env(path, java_home):
    """the probe's environment: a few toolchain variables, PATH as _probe_path gives it, JAVA_HOME as _java_home does
    (the JDK a build tool runs on, mvn and gradle, as the tests' run sees it, #106)."""
    keep = ("HOME", "SYSTEMROOT", "RUSTUP_HOME", "CARGO_HOME", "RUSTUP_TOOLCHAIN")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.update({"PATH": os.pathsep.join(path), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"})
    if java_home:
        env["JAVA_HOME"] = java_home
    return env


def _which(name, path):
    found = shutil.which(name, path=os.pathsep.join(path)) if path else None
    return found if found and os.path.isabs(found) else None


ENV_WORD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*\Z")  # a program name env runs as it is: no option, no assignment


def _interpreter_refused(prog, roots, path):
    """why the script prog's `#!` interpreter keeps the probe from running, else None (#106 review F7, round 3).
    `#!/abs/interp` is that path; `#!/usr/bin/env NAME` the NAME the probe's PATH (path) finds; both refused when their
    real path is in roots (the reviewed checkout). An env line with an option, an assignment, no program or anything
    but one plain program name first (`-S`, `--split-string=`, `A=1`, `-C dir`) is refused: what env would run is not
    read with certainty.
    A relative interpreter is refused too. Only a regular file's first 256 bytes are read, never run."""
    real = os.path.realpath(prog)
    try:
        if not stat.S_ISREG(os.stat(real).st_mode):
            return None
        with open(real, "rb") as f:
            head = f.read(256)
    except OSError:
        return None
    if not head.startswith(b"#!"):
        return None
    words = head[2:].split(b"\n", 1)[0].decode("utf-8", "replace").split()
    if not words:
        return None
    if not os.path.isabs(words[0]):
        return f"its `#!` interpreter `{words[0][:100]}` is not an absolute path"
    found = words[0]
    if os.path.basename(words[0]) == "env":
        if len(words) < 2 or not ENV_WORD.match(words[1]):
            return f"its `#!` env line is not one plain program name: `{' '.join(words)[:200]}`"
        found = _which(words[1], path)
        if found is None:
            return None  # env finds nothing on the probe's PATH: the probe runs and says so
    inside = mutation_tool._in_checkout(found, roots)
    return f"its interpreter `{os.path.basename(found)}` in the reviewed checkout: {inside}" if inside else None


def probe(argv, from_file, roots):
    """one version line: `<argv>: <first line it prints>`, or `<argv>: not probed (<why>)` when the program rules
    refuse it (not found, in the reviewed checkout, a launcher an adapter file names, an R3 tool the engine does not
    list (from_file "tool", #107), a script whose `#!` interpreter
    is in the checkout or not read, a JAVA_HOME that is relative, per-process or in the checkout). Runs in an empty
    temp dir, with only resolved values: PATH and JAVA_HOME as _probe_path and _java_home give them. The line kept is
    the first that starts with `version` (pip show's `Version: 3.8.1`), else the first; a JDK line beside it
    (JDK_LINE: Maven's `Java version: 21.0.5, ...`) is kept too, `; ` between, as the JDK the build runs on (#106)."""
    label = " ".join(argv)
    if ("/" in argv[0] or "\\" in argv[0]) and not os.path.isabs(argv[0]):
        return f"{label}: not probed (a path in the project dir, which the PR under review can change)"
    prog = mutation_tool._program_path(argv[0])
    if prog is None:
        return f"{label}: not probed (not found on PATH)"
    if from_file and any(adapter_file.launcher(w) for w in (argv[0], prog, os.path.realpath(prog))):
        return f"{label}: not probed (an interpreter, shell or launcher)"
    if from_file == "tool" and not adapter_file.listed(argv[0], prog):  # #107: R3's tool is one the engine lists
        return f"{label}: not probed (not a mutation tool the engine lists)"
    return _probe_program(label, argv, prog, roots)


def _probe_program(label, argv, prog, roots):
    """probe's line for the program argv[0] names, prog: refused when it, or what it runs on, is in the
    checkout or cannot be told"""
    inside = mutation_tool._in_checkout(prog, roots)
    if inside:
        return f"{label}: not probed (in the reviewed checkout: {inside})"
    path = _probe_path(roots)
    why = _interpreter_refused(prog, roots, path)  # Stryker's `#!/usr/bin/env node` runs the node path finds
    if why:
        return f"{label}: not probed ({why})"
    java_home, why = _java_home(roots)  # mvn and gradle run $JAVA_HOME/bin/java: never one the PR controls
    if why:
        return f"{label}: not probed ({why})"
    if os.path.basename(argv[0]) == "cargo" and len(argv) > 1 and not argv[1].startswith("-"):
        # `cargo mutants` runs `cargo-mutants` from PATH: that binary keeps the same rules (#21 review N2)
        sub = f"cargo-{argv[1]}"
        sub_prog = mutation_tool._program_path(sub)  # the probe's PATH finds this one too, or one is refused here
        if sub_prog is None:
            return f"{label}: not probed (`{sub}` not found on PATH)"
        inside = mutation_tool._in_checkout(sub_prog, roots)
        if inside:
            return f"{label}: not probed (`{sub}` in the reviewed checkout: {inside})"
    return _version_line(label, argv, prog, path, java_home)


def _install_says(argv, prog, path):
    """the version R3's tool prints for the probe argv, read from its install (#390: Stryker takes half a second and more
    to start, pip 0.2), or None: the program is started. prog: the program argv[0] names, path: the probe's PATH. A
    Stryker that does not start reads the same here. That keeps no wrong pass: a pass is kept only after the control's
    own runs of that version, and R3 itself runs Stryker after it."""
    if os.environ.get("MECH_TEST_STUB"):  # a stand-in answers
        return None
    if argv == PIP_SHOW:
        return mutmut_version.shown(prog)
    if argv[1:] == ["--version"] and stryker_version.installed(shlex.quote(argv[0])) and _which("node", path):
        return stryker_version.PLAIN
    return None


def _version_line(label, argv, prog, path, java_home):
    """probe's line for a program that keeps its rules: what its install says it prints, else what it prints, run in an
    empty temp dir"""
    said = _install_says(argv, prog, path)
    if said:
        return f"{label}: {said}"
    with tempfile.TemporaryDirectory(prefix="ekit-r0-probe-") as tmp:
        try:
            r = subprocess.run(red.stubbed([prog] + list(argv[1:]), os.environ.get("MECH_TEST_STUB")), cwd=tmp,
                               env=_probe_env(path, java_home), capture_output=True, timeout=PROBE_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"{label}: did not answer ({type(e).__name__})"
    lines = [ln.strip() for ln in (r.stdout + r.stderr).decode("utf-8", "replace").splitlines() if ln.strip()]
    line = next((ln for ln in lines if re.match(r"version\b", ln, re.I)), lines[0] if lines else "no output")
    jdk = next((ln for ln in lines if ln != line and JDK_LINE.match(ln)), None)
    return f"{label}: {line[:200]}" + (f"; {jdk[:200]}" if jdk else "") + (f" (exit {r.returncode})" if r.returncode
                                                                           else "")


def fingerprint(part, adapter, adapter_raw, fixtures_dir, target_os, cmds, lines, extra=b"", project_dir=".",
                inputs=()):
    """the part's fingerprint (hex) over everything that can change what it proves; the stack's name and project dir
    too, so two stacks of one repo (#74's legs) never share a key. inputs: what the head's tree picks (tree_inputs)."""
    h = hashlib.sha256()
    for piece in (b"ekit-r0-runtime-3", part, adapter.name, project_dir, report.ekit_version(), engine_digest(),
                  target_os):
        h.update((piece if isinstance(piece, bytes) else str(piece).encode()) + b"\0")
    h.update(hashlib.sha256(adapter_raw or b"built-in").digest())
    _digest_dir(h, fixtures_dir)
    for x in list(cmds) + ["--"] + list(lines) + ["--"] + list(inputs):
        h.update(x.encode("utf-8", "surrogateescape") + b"\0")
    h.update(hashlib.sha256(extra).digest())
    return h.hexdigest()


def tree_inputs(adapter, part, fixtures_dir, root, project_dir="."):
    """(lines, runner) of what the checkout at root (the head's worktree, its installs linked) picks for a part, read
    as data, never run (#106): the runner (adapter.runner_name), the fixture variant it runs (variant()), and the
    toolchain the tree pins (adapter.toolchain_pins: ts's node_modules versions, rust's rust-toolchain files). The same
    runner picks the fixture variant the part's cases run, so the pass a fingerprint names proved that variant."""
    runner = _runner_of(adapter, os.path.join(root, project_dir))
    rt = variant(fixtures_dir, runner)
    lines = [f"runner: {runner or '(none)'}", f"fixture variant: {os.path.basename(rt) if rt else '(none)'}"]
    pins = getattr(adapter, "toolchain_pins", None)
    return lines + (list(pins(root, project_dir, part)) if pins else []), runner


def _pass_file(cache_dir, part, fp):
    return os.path.join(cache_dir, f"{part}-{fp}.pass")


def cached(cache_dir, part, fp):
    """True when the cache dir holds this part's pass for exactly this fingerprint (the file names it inside)."""
    try:
        with open(_pass_file(cache_dir, part, fp), encoding="utf-8") as f:
            return loads(f.read()).get("fingerprint") == fp
    except (OSError, ValueError, AttributeError):
        return False


def _clear(path):
    """remove the cache dir and all in it, never following a link (a link in its place is removed, not its target)."""
    try:
        if os.path.islink(path) or (os.path.lexists(path) and not os.path.isdir(path)):
            os.unlink(path)
        elif os.path.isdir(path):
            shutil.rmtree(path)
    except OSError:
        pass


class Cache:
    """One run's view of the cache dir (#21 review B1). open() reads this part's hit before any PR code runs (R1, R4,
    the census and the controls all run later) and empties the dir at once; close() empties it again and writes back
    only the verdicts this run decided: the hit it read, or the pass it proved. So a file that PR code, a setup command
    or an install script planted does not outlive the run; a detached process that writes after the engine exits is
    the residue no engine can stop (the job runs PR code: it is no sandbox)."""

    def __init__(self, cache_dir):
        self.dir = cache_dir
        self.keep = {}  # (part, fp): probe lines

    def open(self, part, fp, lines):
        hit = bool(self.dir) and cached(self.dir, part, fp)
        if self.dir:
            _clear(self.dir)
        if hit:
            self.keep[(part, fp)] = list(lines)
        return hit

    def passed(self, part, fp, lines):
        self.keep[(part, fp)] = list(lines)

    def close(self):
        if not self.dir:
            return
        _clear(self.dir)
        if self.keep:
            os.makedirs(self.dir, exist_ok=True)
        for (part, fp), lines in self.keep.items():
            with open(_pass_file(self.dir, part, fp), "w", encoding="utf-8") as f:
                json.dump({"part": part, "fingerprint": fp, "probes": lines}, f)


# ---- the census ----

def found_tests(adapter, files):
    """{path: {name: markers}} of the tests the scanner finds in files ({path: text}); a file that does not parse is
    left out (R2 reads it as unparseable)."""
    out = {}
    for path, text in files.items():
        try:
            if adapter.parse_error(text):
                continue
            out[path] = {f.name: list(f.markers) for f in r0._at(adapter, path).test_fns(text)}
        except Exception:  # a scanner that crashes on a real file finds nothing there: the census names the misses
            out[path] = {}
    return out


def _placeholder_rx(adapter, name):
    ph = getattr(adapter, "name_placeholders", None)
    if ph is None or not any(m.end() > m.start() for m in ph.finditer(name)):
        return None
    parts, at = [], 0
    for m in ph.finditer(name):
        if m.end() > m.start():
            parts.append(re.escape(name[at:m.start()]))
            at = m.end()
    return re.compile(".+".join(parts + [re.escape(name[at:])]))


def _same(adapter, listed, name):
    if listed == name:
        return True
    rx = _placeholder_rx(adapter, name)
    return rx is not None and rx.fullmatch(listed) is not None


def _crate_rel(path, project_dir):
    pre = "" if project_dir in (".", "") else project_dir + "/"
    return path[len(pre):] if pre and path.startswith(pre) else path


Census = namedtuple("Census", "found listed misses scanned")


def census(adapter, listed, found, paths=None, project_dir="."):
    """Census of the runner's listing against the scanner's tests. listed: [(path or None, name)]; found:
    found_tests(); paths: only listed tests in these files (a listing with no file: all of it). scanned: the scanner's
    tests in scope that are not marked skipped (an empty listing beside them is a failed census, never 0/0).
    A listing with a file matches a test of that file (it.each placeholders match any value). A listing with no file
    (rust) matches each scanner test once, by its listed name (adapter.listed_name: the module path from its file),
    exact matches first, then by suffix (`#[path]`, a mod the path does not show). A name matched by suffix is a
    module some test binary includes (`mod helpers;`): each including binary lists it, so every further listing of
    that same name is found too; an exact match (a crate root's test) still counts once."""
    scope = {p: names for p, names in found.items() if _wanted(p, paths)}
    scanned = sum(1 for names in scope.values() for m in names.values() if "ignore" not in m)
    tied = [(p, n) for p, n in listed if p is not None and _wanted(p, paths)]
    loose = [n for p, n in listed if p is None]
    misses = [f"{p} :: {n}" for p, n in tied if not any(_same(adapter, n, f) for f in found.get(p, {}))]
    misses += _loose_misses(adapter, loose, found, project_dir)
    n = len(tied) + len(loose)
    return Census(n - len(misses), n, misses, scanned)


def _wanted(path, paths):
    return paths is None or path in paths


def _loose_misses(adapter, loose, found, project_dir):
    """census's misses of a listing with no file: the names in loose that no scanner test answers to"""
    misses = []
    if loose:
        named = getattr(adapter, "listed_name", lambda path, name: name)
        pool = {}
        for p, names in found.items():
            for f in names:
                key = named(_crate_rel(p, project_dir), f)
                pool[key] = pool.get(key, 0) + 1
        left = []
        for n in loose:
            if pool.get(n):
                pool[n] -= 1
            else:
                left.append(n)
        sep = getattr(adapter, "list_separator", None) or "::"
        shared = set()  # names matched by suffix: a module several binaries include, listed once by each (#217)
        for n in left:
            if n in shared:
                continue
            key = next((k for k, c in pool.items() if c and n.endswith(sep + k)), None)
            if key is None:
                misses.append(n)
            else:
                pool[key] -= 1
                shared.add(n)
    return misses


def listing(adapter, runner, cmd, crate, project_dir="."):
    """([(repo path or None, name)], None, None) of the tests the runner lists in crate, or (None, why not, status):
    status n/a when the runner has no listing or its toolchain is missing, fail when the listing failed."""
    argv = adapter.list_argv(cmd) if hasattr(adapter, "list_argv") else None
    if argv is None:
        why = getattr(adapter, "no_listing", None)
        return None, (why(cmd) if why else f"the `{adapter.name}` adapter names no command that lists the runner's "
                                            "tests ([run.list])"), "n/a"
    rc, out = runner(argv, crate)
    if rc is None:
        return None, f"env: `{argv[0]}` not found", "n/a"
    first = next((ln.strip() for ln in (out or "").splitlines() if ln.strip()), f"exit {rc}")[:200]
    if adapter.outcome(rc, out) == "env":  # the runner started, its toolchain is missing (`No module named pytest`)
        return None, f"env: {first}", "n/a"
    got = adapter.listed(rc, out, crate)
    if got is None:
        return None, f"the listing failed (exit {rc}): {first}", "fail"
    pre = "" if project_dir in (".", "") else project_dir + "/"
    return [(None if p is None else pre + _git_path(p), n) for p, n in got], None, None


def _git_path(p):
    """a path the runner listed, as git names it (#108): on Windows a runner may list `tests\\calc.mini`, and every path
    the census compares it with is git's, `/` between its parts."""
    return p.replace("\\", "/") if host_os() == "windows" else p


def census_case(case, adapter, c, limit, want=None):
    """the census case of a Census: pass at `limit` percent found; an empty listing beside scanner tests fails."""
    want = want or f"at least {limit}% of the listed tests found"
    if c.listed == 0:
        if c.scanned:
            return _case(case, "census", "fail", want, f"the runner listed no test, the adapter finds {c.scanned}: "
                                                      "the listing is not read (its output shape, or its options)",
                         found=0, listed=0, misses=[])
        return _case(case, "census", "pass", want, "0/0 found: no test listed or found", found=0, listed=0, misses=[])
    ok = c.found * 100 >= limit * c.listed
    return _case(case, "census", "pass" if ok else "fail", want,
                 f"{c.found}/{c.listed} found" + (f"; missed: {_shown(c.misses)}" if c.misses else ""),
                 found=c.found, listed=c.listed, misses=c.misses)


def _shown(items):
    return ", ".join(f"`{x}`" for x in items[:SHOWN]) + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def _test_files(rv, sha):
    """{path: text} of this stack's files that can hold tests at sha, under the project dir."""
    repo, _, _, adapter, globs, project_dir = rv
    pre = "" if project_dir == "." else project_dir + "/"
    names = gitio.git(repo, "ls-tree", "-r", "-z", "--full-tree", "--name-only", sha).split("\0")
    out = {}
    for p in names:
        if p and p.startswith(pre) and adapter.classify(p, globs) is not None and adapter.holds_tests(p, globs):
            out[p] = blob(repo, sha, p)
    return out


def _changed_tests(rv):
    repo, mb, head, adapter, globs, project_dir = rv
    pre = "" if project_dir == "." else project_dir + "/"
    return sorted({ch.new for ch in changes(repo, mb, head) if ch.new and ch.new.startswith(pre)
                   and adapter.classify(ch.new, globs) is not None and adapter.holds_tests(ch.new, globs)})


# ---- assert density ----

def asserting(adapter, text):
    """{test name: True when it has a recognised assert} of one file: its own, or one in a helper it calls by name."""
    tests = [f.name for f in adapter.test_fns(text) if "ignore" not in f.markers]
    asserts = adapter.assertions(text)
    calls = adapter.calls(text)
    owners = {a.owner for a in asserts if a.owner and a.fn is None}  # helpers' asserts, outside every test
    return {t: any(a.fn == t for a in asserts) or bool(set(calls.get(t, ())) & owners) for t in tests}


def accepted_list(repo, sha, stack):
    """(the names a person accepted as tests with no recognised assert, at sha (the base): [`path::name`], the list's
    bytes for the fingerprint). A list that does not read accepts none (R0's editing rules name it in its PR)."""
    raw = r0._blob(repo, sha, ACCEPTED)
    table = r0.accepted(raw)[0] or {}
    return list(table.get(stack, [])), raw or b""


def density(adapter, files, accepted):
    """(tests, [`path::name` with no recognised assert], [those accepted])."""
    total, bare = 0, []
    for path in sorted(files):
        try:
            if adapter.parse_error(files[path]):
                continue
            got = asserting(r0._at(adapter, path), files[path])
        except Exception:
            continue
        total += len(got)
        bare += [f"{path}::{t}" for t, ok in got.items() if not ok]
    return total, bare, [b for b in bare if b in accepted]


# ---- the runner controls ----

def _limit(adapter, key):
    return (getattr(adapter, "limits", None) or {}).get(key, r0.LIMITS[key][1])


def _case(case, kind, status, want, got, **more):
    return dict({"case": case, "kind": kind, "status": status, "want": want, "got": got}, **more)


def _git(repo, *args):
    return r0._git(repo, *args)


def _repo_of(root, *trees):
    """a throwaway git repo at root holding the trees: its head sha."""
    _git(root, "init", "-q", "--template=")
    _write_tree(root, *trees)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "--no-verify", "-m", "r0 runtime")
    return _git(root, "rev-parse", "HEAD").strip()


def _control(adapter, rt, runner, use, name, tmp, proj):
    """one runner control's case: the fixture test, run by name as R1 and R4 run one, reads its verdict (CONTROLS)."""
    case, want = f"control-{name}", CONTROLS[name]
    if name not in rt.controls:
        return _case(case, "control", "unproven", want, "no such control in controls.json")
    path, test = rt.controls[name]
    cwd = proj
    if name == "build":  # the build overlay on a copy of the project, for this control only
        cwd = os.path.join(tmp, "build")
        shutil.copytree(proj, cwd, symlinks=True)
        _write_tree(cwd, rt.build)
    seen = {}

    def kept(argv, at):  # the run's command and output, for a control that reads wrong (#139)
        rc, out = runner(argv, at)
        seen.update(argv=argv, out=out)
        return rc, out

    verdict, first = red.run_named(kept, adapter, use, cwd, path, test)
    if verdict == "env":
        return _case(case, "control", "n/a", want, f"env: {first}")
    if verdict == want:
        return _case(case, "control", "pass", want, verdict)
    got = _case(case, "control", "fail", want, f"{verdict}: {first}")
    if seen:
        got.update(cmd=shlex.join(seen["argv"])[:CMD_CHARS], output=_tail(seen["out"]))
        # stderr is what the CI job log shows: the cause is read there, not only in the result file
        print(f"mech-review: R0 control `{name}` read {verdict} (want {want}): `{got['cmd']}`\n{got['output']}",
              file=sys.stderr)
    return got


def _tail(out):
    """the end of a control's output: its last OUTPUT_LINES non-blank lines, at most OUTPUT_CHARS characters."""
    return "\n".join([ln.rstrip() for ln in (out or "").splitlines() if ln.strip()][-OUTPUT_LINES:])[-OUTPUT_CHARS:]


def _skip_idiom(rt, scan):
    """the skip idiom's case: the skipped control carries the adapter's skip marker."""
    path, test = rt.controls["skipped"]
    marks = scan.get(path, {}).get(test)
    if marks is None:
        got, ok = f"the adapter finds no test `{test}` in {path}", False
    else:
        ok = "ignore" in marks
        got = "the adapter marks it skipped" if ok else (
            f"`{test}` runs as skipped (none), but the adapter sees no skip marker on it: it misses this skip idiom")
    return _case("skip-idiom", "control", "pass" if ok else "fail", "the skip marker found", got)


def controls(adapter, rt, runner, cmd, src, results):
    """the fixture census, the runner controls and the skip idiom on the fixture project: results gets one case each;
    returns the fixture Census or None. src: the reviewed project dir (worktree_setup links its installs).
    ts with ekit's own test command: the controls run side by side, each in a copy of the project, once the listing is
    done (vitest 5 clears a cache in the shared node_modules when a first run finds another lockfile). Elsewhere what
    the runs share is not known (python: a file PYTEST_ADDOPTS names, #359), so they go in turn."""
    found = None
    with tempfile.TemporaryDirectory(prefix="ekit-r0-run-") as tmp:
        proj = os.path.join(tmp, "project")
        os.makedirs(proj)
        _repo_of(proj, rt.project)
        adapter.worktree_setup(src, proj, ".")
        use = cmd or adapter.test_cmd_in(proj)
        texts = {p: raw.decode("utf-8", "surrogateescape") for p, raw in rt.project.items()}
        scan = found_tests(adapter, {p: t for p, t in texts.items() if adapter.classify(p, list(rt.globs)) is not None})
        listed, why, st = listing(adapter, runner, use, proj)
        if listed is None:
            results.append(_case("census-fixtures", "census", st, "every listed test found", why))
        else:
            found = census(adapter, listed, scan)
            results.append(census_case("census-fixtures", adapter, found, 100, "every listed test found"))
        at_once = adapter.name == "ts" and not (cmd or adapter.from_file)  # a file may be named like a built-in
        homes = [shutil.copytree(proj, f"{proj}-{name}", symlinks=True) if at_once else proj for name in CONTROLS]
        with ThreadPoolExecutor() as pool:  # at least 5 threads; not used, and none started, in turn
            results += (pool.map if at_once else map)(
                lambda name, at: _control(adapter, rt, runner, use, name, tmp, at), CONTROLS, homes)
        if "skipped" in rt.controls:
            results.append(_skip_idiom(rt, scan))
    return found


def _r3_case(case, check, ents, weak):
    missed = [e for e in ents if e["check"] == "R3" and e["forbidden"].startswith("MISSED mutant")]
    status = check.get("status")
    note = check.get("note", "")
    if status == "n/a" and ("not installed" in note or "toolchain absent" in note or "not runnable" in note):
        return _case(case, "r3", "n/a", "", f"env: {note}")
    if weak:
        ok = bool(missed)
        want = "a MISSED mutant"
    else:
        ok = not missed and status in ("pass", "partial")
        want = "no MISSED mutant"
    got = f"R3 {status}, {len(missed)} MISSED: {note}"
    if ok:
        return _case(case, "r3", "pass", want, got[:400])
    out = _r3_output(status, note, ents, missed)
    # stderr is what the CI job log shows: the mutants behind the verdict are read there, not only in the result file
    print(f"mech-review: R0 R3 control `{case}` gave R3 {status}, {len(missed)} MISSED (want {want}):\n{out}",
          file=sys.stderr)
    return _case(case, "r3", "fail", want, got[:400], output=out)


def _r3_output(status, note, ents, missed):
    """what the tool reported, for an R3 control that reads wrong (#216): each MISSED mutant as
    `file:line: description`; with none, R3's status and note and each of its entries. Bounded as a runner control's
    output (_tail)."""
    if missed:
        lines = []
        for e in missed:
            head, tail = "MISSED mutant `", f"` in `{e['file']}`"
            f = e["forbidden"]
            desc = f[len(head):-len(tail)] if f.startswith(head) and f.endswith(tail) else e["problem"]
            lines.append(f"{e['file']}:{e['line']}: {desc}")
    else:
        lines = [f"R3 {status}: {note}"] + [f"{e['check']} {e['file']}:{e['line']}: {e['problem']}" for e in ents]
    return _tail("\n".join(lines))


def own_build(project):
    """whether each copy of project (a cargo crate's {path: bytes}) is built in folders of its own: cargo, asked in one,
    names a target dir and a build dir inside it. A folder that its config or the environment names is one for all."""
    with tempfile.TemporaryDirectory() as tmp:
        _write_tree(tmp, project)
        try:
            rc, out = mutants.default_runner()(["cargo", "metadata", "--no-deps", "--format-version", "1"], tmp,
                                               mutants.PROBE_TIMEOUT)
            (said,) = [loads(line) for line in out.splitlines() if line.startswith("{")]
            return rc == 0 and all(_inside(os.path.realpath(said[d]), (tmp,))
                                   for d in ("target_directory", "build_directory"))
        except (red.CannotStart, ValueError, KeyError, TypeError):  # no plain answer; an older cargo names no build dir
            return False


def r3_control(adapter, rt, src, mutants_cmd, budget_min, results, roots=()):
    """the R3 control: R3 on the weak and the strong fixture PR (base: r3/base), each in a throwaway repo. roots: the
    reviewed checkout, where the tool must not resolve (as R3 refuses it there, #21 review N-d).
    The two go side by side for the built-ins of AT_ONCE, and for rust when own_build says so (#368). Elsewhere they may
    write one place, so they go one at a time: a target dir cargo's config or a given command shares (both build a crate
    of one name), a declared tool's own (Maven's repository)."""
    adapter = copy.copy(adapter)
    adapter.checkout_roots = tuple(getattr(adapter, "checkout_roots", ())) + tuple(roots)

    def one(case, tree, weak):
        results = []  # this case's own: the other may be writing its own at the same time
        if not tree:
            results.append(_case(case, "r3", "unproven", "a MISSED mutant" if weak else "no MISSED mutant",
                                 f"no fixture runtime/r3/{'weak' if weak else 'strong'}/"))
            return results
        with tempfile.TemporaryDirectory(prefix="ekit-r0-r3-") as tmp:
            base = _repo_of(tmp, rt.r3_base)
            _write_tree(tmp, tree)
            _git(tmp, "add", "-A")
            _git(tmp, "commit", "-q", "--allow-empty", "--no-verify", "-m", "r0 r3 head")
            head = _git(tmp, "rev-parse", "HEAD").strip()
            adapter.worktree_setup(src, tmp, ".")  # an install link (node_modules) stays untracked
            rv = Review(tmp, base, head, adapter, list(rt.globs) + [r0.FIXTURE_DIR + "/**"], ".")
            try:
                tool = mutation_tool if getattr(adapter, "from_file", False) else mutants  # #19: a file's declared tool
                check, ents = tool.run(rv, mutants_cmd, budget_min)
            except gitio.Die:
                raise
            except Exception as e:
                results.append(_case(case, "r3", "fail", "", f"R3 crashed: {type(e).__name__}: {e}"))
                return results
        results.append(_r3_case(case, check, ents, weak))
        return results
    at_once = not adapter.from_file and (  # a file may be named like a built-in
        adapter.name in AT_ONCE or adapter.name == "rust" and not mutants_cmd and own_build(rt.r3_base))
    with ThreadPoolExecutor() as pool:  # not used, and no thread started, one at a time
        for got in (pool.map if at_once else map)(one, ("r3-weak", "r3-strong"), (rt.weak, rt.strong), (True, False)):
            results.extend(got)


# ---- a part's result ----

def _status(results):
    sts = [r["status"] for r in results]
    return "fail" if "fail" in sts else "n/a" if "n/a" in sts else "unproven" if "unproven" in sts else "pass"


def _fail_text(r):
    if r["kind"] == "census":
        return f"census `{r['case']}`: {r['got']}"
    if r["case"] == "skip-idiom":
        return f"skip idiom: {r['got']}"
    if r["kind"] == "r3":
        return f"R3 control `{r['case']}` gave {r['got']} (want {r['want']})"
    return f"control `{r['case'][len('control-'):]}` read {r['got']} (want {r['want']})"


def _result(part, adapter, results, fp, lines, where, note_head, extra_entries=(), **fields):
    status = _status(results)
    failed = [r for r in results if r["status"] == "fail"]
    note = f"runtime half ({part}): {note_head}"
    if failed:
        note += "; failed: " + " ".join(r["case"] for r in failed)
    others = [r for r in results if r["status"] in ("n/a", "unproven")]
    if others:
        note += "; " + "; ".join(f"{r['status']} {r['case']}: {r['got']}" for r in others)
    check = {"status": status, "note": note, "half": "runtime", "part": part, "adapter": adapter.name,
             "fingerprint": fp, "probes": list(lines), "cases": results, **fields}
    entries = list(extra_entries)
    if failed:
        cause = (f"R0 runtime half ({part}) failed for the `{adapter.name}` adapter: "
                 + "; ".join(_fail_text(r) for r in failed))
        check.update(blocks=list(BLOCKS[part]), cause=cause)
        entries.append(entry("R0", where, 0, f"runtime:{part}:" + ",".join(r["case"] for r in failed), "adapter-fix",
                             "fail", cause, "repair the adapter (ci-doctor repair mode) in a PR of its own, then re-run "
                                            "R0; the PR under review never edits its own checker",
                             "tuning the adapter or its fixtures until this PR passes"))
    if any(e["severity"] == "fail" for e in entries) and check["status"] != "fail":
        check["status"] = "fail"
    return check, entries


def _where(adapter_path, fixtures_dir):
    """the entry's file: the adapter file, else the fixture dir (ekit's own as `ekit:<path>`)."""
    if adapter_path:
        return adapter_path
    return r0._where(r0.Fixtures("", None, {}, fixtures_dir)) if fixtures_dir else ""


def _wrong_os(part, adapter):
    if adapter.target_os == host_os():
        return None
    return {"status": "n/a", "half": "runtime", "part": part, "adapter": adapter.name,
            "note": f"runtime half ({part}): n/a: the stack runs on {adapter.target_os} (target-os), this machine is "
                    f"{host_os()}: R0 runs where the stack's tests run"}, []


def _file_sources(path, fixtures_dir):
    """(fixtures, raw, path) of an adapter file given as a path (--adapter): read as given, its fixtures beside it."""
    with open(path, "rb") as f:
        raw = f.read()
    return fixtures_dir or r0.adapter_fixtures(path), raw, path


def _repo_sources(repo, base, stack, project_dir, fixtures_dir, keep):
    """(fixtures, raw, repo path) of the repo's own adapter file and its fixtures, read at the base (written to a dir
    keep removes), so the PR cannot change what judges it."""
    _, path = stack_plan.repo_adapter_at(repo, base, stack, project_dir)
    tmp = keep.enter_context(tempfile.TemporaryDirectory())
    stack_plan.write_adapter(repo, base, path, tmp)
    return fixtures_dir or r0.adapter_fixtures(os.path.join(tmp, path)), r0._blob(repo, base, path), path


def plan_os(repo, base_ref, head_ref, stack, project_dir, adapter):
    """the stack's target OS as resolve settles it (#58): the plan entry's target-os first, else the adapter's."""
    plan, _ = stack_plan.target_plan(repo, base_ref, head_ref)
    entry = stack_plan.entry_for(plan, stack, project_dir)
    return entry.target_os if entry is not None and entry.target_os else adapter.target_os


def sources(repo, base_ref, head_ref, stack, project_dir, adapter, adapter_path, fixtures_dir, keep):
    """{fixtures, raw, path, target_os}: what the runtime half proves, as `--r0` and `r0 --fingerprint` read it.
    adapter: the stack's adapter (a built-in's instance too); adapter_path: the file given with --adapter, else None
    (adapter.from_file: the repo's own adapter file; else a built-in, with ekit's fixtures). fixtures_dir: --fixtures."""
    fixtures = os.path.abspath(fixtures_dir) if fixtures_dir else None
    head = None
    if adapter_path is not None:
        fixtures, raw, path = _file_sources(adapter_path, fixtures)
    elif getattr(adapter, "from_file", False):
        fixtures, raw, path = _repo_sources(repo, gitio.resolve(repo, base_ref), stack, project_dir, fixtures, keep)
        if keep is not None and fixtures_dir is None:
            head = _head_sources(repo, base_ref, head_ref, stack, path, keep)
    else:
        fixtures, raw, path = fixtures or r0.builtin_fixtures(stack), None, None
    out = {"fixtures": fixtures, "raw": raw, "path": path,
           "target_os": plan_os(repo, base_ref, head_ref, stack, project_dir, adapter)}
    if head is not None:
        out["head"] = head
    return out


def _head_sources(repo, base_ref, head_ref, stack, path, keep):
    """the PR's copy of the repo's adapter file for the head proof (#136), written to a temp dir keep holds:
    r0.head_copy's result, or None when the PR changes neither the file nor its fixtures."""
    _, head, mb = gitio.merge_base(repo, base_ref, head_ref)
    return r0.head_copy(repo, mb, head, stack, path, keep.enter_context(tempfile.TemporaryDirectory()))


def run_cmds(adapter, cmd, crate):
    """the commands the run part uses: the test command and the listing's."""
    use = cmd or adapter.test_cmd_in(crate)
    out = [use]
    argv = adapter.list_argv(use) if hasattr(adapter, "list_argv") else None
    if argv:
        out.append(" ".join(shlex.quote(a) for a in argv))
    return out


def run_fingerprint(rv, cmd, fixtures_dir, adapter_raw, accepted_raw, crate, inputs=()):
    adapter = rv.adapter
    cmds = run_cmds(adapter, cmd, crate)
    lines = [probe(a, f, (rv.repo,)) for a, f in probes(adapter, "run", cmds)]
    return fingerprint("run", adapter, adapter_raw, fixtures_dir, adapter.target_os, cmds, lines, accepted_raw,
                       rv.project_dir, inputs), lines


def r3_cmds(adapter, mutants_cmd):
    tool = getattr(adapter, "mutation_tool", None) if getattr(adapter, "from_file", False) else None
    if mutants_cmd:
        return [mutants_cmd]
    if tool:
        return [tool["command"]]
    return [{"rust": "cargo mutants", "python": "mutmut", "ts": "node_modules/.bin/stryker"}.get(adapter.name, "")]


def r3_fingerprint(rv, mutants_cmd, fixtures_dir, adapter_raw, inputs=()):
    adapter = rv.adapter
    cmds = r3_cmds(adapter, mutants_cmd)
    lines = [probe(a, f, (rv.repo,)) for a, f in probes(adapter, "r3", cmds)]
    return fingerprint("r3", adapter, adapter_raw, fixtures_dir, adapter.target_os, cmds, lines,
                       project_dir=rv.project_dir, inputs=inputs), lines


def _part_fingerprint(rv, part, cmd, mutants_cmd, fixtures_dir, adapter_raw):
    """(fingerprint, probe lines, runner) of a part, read from the head's checkout (its installs linked, as the part's
    runs see them): the runner it picks is the one whose fixture variant the part's cases run (#106)."""
    accepted_raw = accepted_list(rv.repo, rv.mb, rv.adapter.name)[1] if part == "run" else b""
    with red.worktree(rv.repo, rv.head) as wt:
        crate = os.path.join(wt, rv.project_dir)
        rv.adapter.worktree_setup(rv.repo, wt, rv.project_dir)
        inputs, runner = tree_inputs(rv.adapter, part, fixtures_dir, wt, rv.project_dir)
        if part == "r3":
            fp, lines = r3_fingerprint(rv, mutants_cmd, fixtures_dir, adapter_raw, inputs)
        else:
            fp, lines = run_fingerprint(rv, cmd, fixtures_dir, adapter_raw, accepted_raw, crate, inputs)
    return fp, lines, runner


def part_fingerprint(rv, part, cmd=None, mutants_cmd=None, fixtures_dir=None, adapter_raw=None):
    """(fingerprint, probe lines) of a part as `red --r0` (run) or `mutants --r0` (r3) computes it: the key the
    workflow's cache step restores before the run. The head's checkout is read (the test command and the runner it
    picks, the toolchain it pins), never run."""
    return _part_fingerprint(rv, part, cmd, mutants_cmd, fixtures_dir, adapter_raw)[:2]


# runner: the runner the head's checkout picks (tree_inputs), whose fixture variant the part's cases run
Prepared = namedtuple("Prepared", "part fp lines hit cache runner", defaults=(None,))


def prepare(rv, part, cache, cmd=None, mutants_cmd=None, fixtures_dir=None, adapter_raw=None):
    """the part's fingerprint and its cache hit, read before any PR code runs (#21 review B1): the engine calls it
    before R1, R4 and R3, and before the part's own census and controls. None on another OS (the part is n/a)."""
    if rv.adapter.target_os != host_os():
        return None
    fp, lines, runner = _part_fingerprint(rv, part, cmd, mutants_cmd, fixtures_dir, adapter_raw)
    return Prepared(part, fp, lines, cache.open(part, fp, lines), cache, runner)


def _density(adapter, files, accepted):
    """(density fields, note, [the needs-human entry when over the limit]): scanner only, so measured on every run."""
    total, bare, ok_bare = density(adapter, files, accepted)
    limit = _limit(adapter, "assert-density")
    left = [b for b in bare if b not in ok_bare]
    pct = (100.0 * len(left) / total) if total else 0.0
    dens = {"tests": total, "no_assert": bare, "accepted": ok_bare, "limit": limit, "percent": round(pct, 1)}
    note = (f"assert density: {len(bare)} of {total} tests with no recognised assert"
            + (f" ({len(ok_bare)} accepted)" if ok_bare else "") + f", {pct:.0f}% (limit {limit}%)")
    if pct <= limit:
        return dens, note, []
    note += f": {_shown(left)}"
    return dens, note, [entry(
        "R0", ACCEPTED, 0, f"assert-density:{adapter.name}", "needs-human", "fail",
        f"R0 assert density for the `{adapter.name}` adapter: {len(left)} of {total} tests ({pct:.0f}%) have "
        f"no assert the adapter recognises, over the {limit}% limit: {_shown(left)}",
        f"a person decides: if these tests use an assert the adapter does not know, repair the adapter in a PR "
        f"of its own (ci-doctor repair mode); if they are meant to have none, a person accepts the list: add "
        f"each name to {ACCEPTED} under assert-density.{adapter.name} in a PR of its own (R0's editing rules "
        f"make that PR needs-human); it counts from the base branch",
        "adding a dummy assert, or accepting the list in the PR it judges")]


def _pr_census(adapter, listed, why, st, scan, changed, limit, project_dir):
    """(the census-pr case, its census fields, its note) on a cache hit: the PR's changed test files only."""
    want = f"at least {limit}% of the listed tests in the changed test files found"
    if listed is None:
        return _case("census-pr", "census", st, want, why), {}, f"; census of the changed test files: not read ({why})"
    c = census(adapter, listed, scan, set(changed), project_dir)
    tied = any(p is not None for p, _ in listed)
    note = (f"; census of the {len(changed)} changed test file(s): {c.found}/{c.listed} listed tests found" if tied
            or not listed else f"; census on {len(changed)} changed test file(s): {c.found}/{c.listed} listed tests "
                               f"found (the `{adapter.name}` listing names no file: the whole listing is counted)")
    return census_case("census-pr", adapter, c, limit, want), {"pr": {"found": c.found, "listed": c.listed,
                                                                       "misses": c.misses}}, note


def _repo_census(adapter, listed, why, st, scan, limit, project_dir):
    """(the census-repo case, its census fields, its note): the whole listing at head."""
    if listed is None:
        return (_case("census-repo", "census", st, f"at least {limit}% of the listed tests found", why), {},
                f"census: not read ({why})")
    c = census(adapter, listed, scan, None, project_dir)
    note = f"census: {c.found}/{c.listed} listed tests found" + (f" (missed: {_shown(c.misses)})" if c.misses else "")
    return census_case("census-repo", adapter, c, limit), {"repo": {"found": c.found, "listed": c.listed,
                                                                     "misses": c.misses}}, note


def _controls_note(results, fx):
    ctl = [r for r in results if r["kind"] == "control" and r["case"].startswith("control-")]
    return ((f"; fixtures census: {fx.found}/{fx.listed}" if fx else "") + "; controls: "
            f"{sum(1 for r in ctl if r['status'] == 'pass')} of {len(CONTROLS)} read right")


def _runner_of(adapter, crate):
    """the name of the runner the checkout at crate picks (ts: vitest or jest; an adapter file's [[run.runner]]), or
    None: it picks the fixture variant the controls run (load_runtime). Read at the head (tree_inputs), never in the
    caller's checkout."""
    return adapter.runner_name(crate) if hasattr(adapter, "runner_name") else None


def _fixture_cases(adapter, runner, cmd, fixtures_dir, src, results, census_out, picked=None):
    """the fixture census and the runner controls into results; the fixture Census or None. picked: the runner the
    head's checkout picks (Prepared.runner), whose fixture variant runs."""
    rt = load_runtime(fixtures_dir, picked)
    if rt is None:
        results.append(_case("controls", "control", "unproven", "the runner controls", "no runtime/ fixtures"))
        return None
    fx = controls(adapter, rt, runner, cmd, src, results)
    if fx is not None:
        census_out["fixtures"] = {"found": fx.found, "listed": fx.listed, "misses": fx.misses}
    return fx


def run_part(rv, runner, cmd, fixtures_dir, adapter_raw=None, prepared=None, adapter_path=None):
    """(R0 check, raw entries) of the run part in `red`. Assert density (scanner only) on every run. On a cache hit
    (prepared.hit, read before any PR code ran) the runner-dependent cases (the repo census, the fixture census, the
    controls) are skipped and only the census of the PR's changed test files runs; else all of them. A pass of every
    runner-dependent case is kept in prepared.cache (a density fail does not stop it: density runs every time)."""
    repo, mb, head, adapter, globs, project_dir = rv
    wrong = _wrong_os("run", adapter)
    if wrong or prepared is None:
        return wrong or _wrong_os("run", adapter)
    fp, lines, hit = prepared.fp, prepared.lines, prepared.hit
    files = _test_files(rv, head)
    dens, dens_note, extra = _density(adapter, files, accepted_list(repo, mb, adapter.name)[0])
    changed, limit, results, census_out = _changed_tests(rv), _limit(adapter, "census"), [], {}
    with red.worktree(repo, head) as wt:
        crate = os.path.join(wt, project_dir)
        if not os.path.isdir(crate):
            return {"status": "n/a", "half": "runtime", "part": "run", "adapter": adapter.name,
                    "note": f"runtime half (run): n/a: project dir {project_dir} not in this commit"}, []
        adapter.worktree_setup(repo, wt, project_dir)
        need = not hit or changed
        listed, why, st = listing(adapter, runner, cmd or adapter.test_cmd_in(crate), crate, project_dir) if need \
            else (None, None, None)
        scan = found_tests(adapter, files) if need else {}
        if hit:
            note = f"fingerprint {fp[:12]} passed before (cache): runner controls and censuses not re-run"
            if changed:
                case, census_out, more = _pr_census(adapter, listed, why, st, scan, changed, limit, project_dir)
                results.append(case)
                note += more
            else:
                note += "; no test file changed"
            return _result("run", adapter, results, fp, lines, _where(adapter_path, fixtures_dir),
                           f"{note}; {dens_note}", extra, census=census_out, density=dens, ran=False)
        case, census_out, repo_note = _repo_census(adapter, listed, why, st, scan, limit, project_dir)
        results.append(case)
        fx = _fixture_cases(adapter, runner, cmd, fixtures_dir, os.path.join(repo, project_dir), results, census_out,
                            prepared.runner)
    note = f"fingerprint {fp[:12]} (ran); {repo_note}" + _controls_note(results, fx).replace(
        "; controls:", f"; {dens_note}; controls:", 1)
    check, entries = _result("run", adapter, results, fp, lines, _where(adapter_path, fixtures_dir), note, extra,
                             census=census_out, density=dens, ran=True)
    if results and all(r["status"] == "pass" for r in results):  # the runner's cases: density is measured every run
        prepared.cache.passed("run", fp, lines)
    return check, entries


def r3_part(rv, mutants_cmd, budget_min, fixtures_dir, adapter_raw=None, prepared=None, adapter_path=None):
    """(R0 check, raw entries) of the R3 control in `mutants`, unless prepared.hit (read before R3 ran)."""
    repo, mb, head, adapter, globs, project_dir = rv
    wrong = _wrong_os("r3", adapter)
    if wrong or prepared is None:
        return wrong or _wrong_os("r3", adapter)
    fp, lines = prepared.fp, prepared.lines
    where = _where(adapter_path, fixtures_dir)
    if prepared.hit:
        return _result("r3", adapter, [], fp, lines, where, f"fingerprint {fp[:12]} passed before (cache): not re-run",
                       ran=False)
    rt = load_runtime(fixtures_dir, prepared.runner)
    results = []
    if rt is None:
        results.append(_case("r3-weak", "r3", "unproven", "a MISSED mutant", "no runtime/ fixtures"))
    else:
        r3_control(adapter, rt, os.path.join(repo, project_dir), mutants_cmd, budget_min, results, (repo,))
    got = {r["case"]: r for r in results}
    head_note = f"fingerprint {fp[:12]} (ran); R3 control: " + ", ".join(
        f"{c} {got[c]['status']}" for c in ("r3-weak", "r3-strong") if c in got)
    check, entries = _result("r3", adapter, results, fp, lines, where, head_note, ran=True)
    if check["status"] == "pass":
        prepared.cache.passed("r3", fp, lines)
    return check, entries
