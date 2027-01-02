"""R1 red-first and R4 determinism: run the tests a branch adds or changes, through an injectable runner.

runner(argv, cwd) -> (rc, output). rc: int exit code, "timeout", or None (executable missing: toolchain absent).
Tests run in a `git worktree` at the red commit (R1) or at head (R4), like can-fail: the caller's working tree never moves.
Vocabulary of verdicts: see stack.Adapter.outcome.
"""
import contextlib
import errno
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from .gitio import Die, blob, changes, git
from .globs import any_glob
from .parser_cmd import NOTE_MAX, ParserError, oneline
from .report import entry

TEST_RUNS = 5  # R4: each new or changed test, this many times at head
TEST_TIMEOUT = 900  # seconds per run; a timeout is a verdict, not a crash
NOT_FOUND = ": not found"  # the runner's output when the executable is missing (rc None)
CANNOT_RUN = ": cannot run: "  # `<program>: cannot run: <error>`: it exists, the OS will not start it (rc None, #107)
# what an exec error says of the program itself (no execute bit, a directory or a file in its path, a bad `#!` line, a
# link loop): env. Any other (the arguments past the OS's limit, memory, file descriptors, a busy file, a dir to run in
# that is gone) is the run's, never the toolchain's: CannotStart (#107 review F1)
PROGRAM_ERRORS = frozenset({errno.EACCES, errno.EPERM, errno.ENOEXEC, errno.EISDIR, errno.ENOTDIR, errno.ENOENT,
                            errno.ELOOP})


class CannotStart(Die):
    """the run could not start for a reason that is not the program's (#107 review F1): R1 and R4 read it as a test
    that cannot run (a fail naming it, red.run_named); any other caller stops with it named (a Die: exit 2)."""


def stubbed(argv, stub):
    """argv with the stub in place of the toolchain executable (argv[0]); the arguments stay. A `.py` stub runs with
    this Python: Windows starts no script by its shebang."""
    if not stub:
        return argv
    return ([sys.executable, stub] if stub.endswith(".py") else [stub]) + list(argv[1:])


def default_runner():
    """Real runner. MECH_TEST_STUB, when set, replaces the toolchain executable (argv[0]): `stubbed`."""
    stub = os.environ.get("MECH_TEST_STUB")

    def run(argv, cwd):
        argv = stubbed(argv, stub)
        try:
            r = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=TEST_TIMEOUT)
        except subprocess.TimeoutExpired:
            return "timeout", ""
        except (OSError, ValueError) as e:
            return start_failed(argv, cwd, e)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")

    return run


def start_failed(argv, cwd, err):
    """the split of a start's errors, for every runner (red's, mutants'): (None, note) for the program's own
    (PROGRAM_ERRORS: `<prog>: not found` or `<prog>: cannot run: <why>`, env), else CannotStart naming it: the
    child's dir that cannot be entered, an argument past the OS's limit (E2BIG, with the arguments' size), a NUL byte
    in one (Python's ValueError), the machine's limits (#107 review F1, N6, N7)."""
    if isinstance(err, ValueError):
        raise CannotStart(f"`{argv[0]}` could not start: {err}") from None
    if getattr(err, "filename", None) == cwd:  # the child's chdir failed: the dir, not the program
        raise CannotStart(f"`{argv[0]}` could not start in `{cwd}`: {err.strerror or err}") from None
    if err.errno not in PROGRAM_ERRORS:
        size = f" (its arguments: {sum(len(os.fsencode(a)) + 1 for a in argv)} bytes)" if err.errno == errno.E2BIG \
            else ""
        raise CannotStart(f"`{argv[0]}` could not start: {err.strerror or err}{size}") from None
    why = cannot_start(argv[0], cwd, err)
    return None, argv[0] + (CANNOT_RUN + why if why else NOT_FOUND)


def _exec_path(prog, cwd):
    """the path the OS starts prog from; None when no PATH entry holds the name"""
    if os.sep in prog or (os.altsep and os.altsep in prog):
        path = os.path.join(cwd, prog)
    else:  # the first PATH entry that holds the name, as exec searches (shutil.which skips a dir or a non-executable);
        # a relative entry is the child's (its cwd), and an empty one is that dir itself, as exec reads them (review N5)
        path = next((p for p in (os.path.join(cwd, d or ".", prog)
                                 for d in os.environ.get("PATH", os.defpath).split(os.pathsep)) if os.path.exists(p)),
                    None)
    return path


def cannot_start(prog, cwd, err):
    """why prog, which the OS refused to start with err, exists but cannot run; '' when it is not there (not found).
    A program with no execute bit, a directory, a file the OS cannot execute; ENOENT on a file that is there is its
    `#!` interpreter that is missing (#107)."""
    path = _exec_path(prog, cwd)
    if not path or not os.path.exists(path):  # a dangling link is a program that is not there
        return "" if isinstance(err, FileNotFoundError) else (err.strerror or str(err))
    if os.path.isdir(path):
        return "Is a directory"
    if isinstance(err, FileNotFoundError):
        try:
            with open(path, "rb") as f:
                first = f.readline(512)
        except OSError:
            first = b""
        words = first[2:].decode("utf-8", "replace").split() if first.startswith(b"#!") else []
        return f"bad interpreter `{words[0]}`" if words else "its interpreter or loader is missing"
    return err.strerror or str(err)


@contextlib.contextmanager
def worktree(repo, sha):
    """Detached checkout of sha in a temp dir; gone on exit, git's entry for it too, the caller's checkout untouched."""
    tmp = tempfile.mkdtemp(prefix="mech-wt-")
    wt = os.path.join(tmp, "wt")
    try:
        git(repo, "worktree", "add", "--detach", wt, sha)
        yield wt
    finally:
        removed = subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", wt], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
        if removed.returncode:  # git keeps its entry of the checkout: prune drops it, and that of any other folder away
            subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True)


def check(status, note):
    return {"status": status, "note": note}


def prod_changes(rv):
    """changes between mb and head that touch a production file (a deleted one counts)."""
    return [ch for ch in changes(rv.repo, rv.mb, rv.head) if rv.adapter.classify(ch.new or ch.old, rv.test_globs) == "prod"]


def touched(rv):
    """[(path, name, line)] of #[test] fns new or changed between mb (before) and head (after), in the files that can
    hold tests (adapter.holds_tests)."""
    repo, a, b, adapter, test_globs, _ = rv
    out = []
    for ch in changes(repo, a, b):
        if ch.new is None or adapter.classify(ch.new, test_globs) is None or not adapter.holds_tests(ch.new, test_globs):
            continue
        text_after = blob(repo, b, ch.new)
        if _at(adapter, ch.new).parse_error(text_after):
            continue  # reported by unparseable(): its tests cannot be named
        after = _at(adapter, ch.new).test_bodies(text_after)
        text_before = blob(repo, a, ch.old) if ch.old else None
        before = (_at(adapter, ch.old).test_bodies(text_before)
                  if text_before is not None and not _at(adapter, ch.old).parse_error(text_before) else {})
        for name, (line, body) in sorted(after.items(), key=lambda kv: kv[1][0]):
            if name not in before or before[name][1] != body:
                out.append((ch.new, name, line))
    return out


def _at(adapter, path):
    """the adapter reading the file at path, as R2 binds it: the python built-in's imported-base rule holds in test
    files only (#21), a parser-backed one gives its command that path (#27)."""
    return adapter.at(path) if hasattr(adapter, "at") else adapter


def unparseable(rv):
    """R4 fail entries for changed files at head that the stack cannot parse: their tests cannot run."""
    repo, a, b, adapter, test_globs, _ = rv
    out = []
    for ch in changes(repo, a, b):
        if ch.new is None or adapter.classify(ch.new, test_globs) is None:
            continue
        err = _at(adapter, ch.new).parse_error(blob(repo, b, ch.new))
        if err:
            out.append(entry("R4", ch.new, err[0], f"unparseable:{ch.new}", "agent-fixable", "fail",
                             f"file does not parse: {err[1]} (line {err[0]})",
                             "fix the syntax error: the tests in this file cannot run",
                             "a check that did not run"))
    return out


PARSER_RUN = "parser-run"  # the key of R1's and R4's one CI entry for a failed parser (the engine keeps the first)


def parser_failed(err):
    """(R1 or R4 check, entries) when the adapter's parser failed (#108): the check is n/a, naming the parser and why
    (its exit code, or the install step that failed), with one `CI` entry of class `env` (the engine keeps one for R1
    and R4), never a usage exit. R2 makes the same failure its own `adapter-fix` entry."""
    why = oneline(str(err), NOTE_MAX, "middle", escaped=True)  # one bounded line: the PR's path and the parser's stderr are in it
    return check("n/a", f"the adapter's parser failed (env): {why}"), [entry(
        "CI", "", 0, PARSER_RUN, "env", "fail",
        f"the adapter's parser failed, so R1 and R4 cannot name the changed tests: {why}",
        "read the parser's message: a failed install step or a runner fault is fixed on the runner, then the job is "
        "rerun; a parser that fails on the file is fixed (its command or its pinned install step) in the adapter file, "
        "in a PR of its own",
        "falling back to patterns, or passing R1 and R4, when the parser fails")]


def run_named(runner, adapter, cmd, cwd, path, name):
    """(verdict, a line of output): the line says why a run had no test result. The first line, or the line the
    adapter's verdict came from when it names one (adapter.why: an adapter file's env or no_test pattern)."""
    try:
        rc, out = runner(adapter.test_argv(cmd, path, name), cwd)
    except CannotStart as e:  # the run's own error (a test name past the OS's limit): a test that cannot run, no env
        return "error", str(e)[:200]
    verdict = adapter.outcome(rc, out)
    why = getattr(adapter, "why", None)
    line = why(verdict, out) if why and rc is not None else None
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    return verdict, (line or (lines[0] if lines else ""))[:200]


def run_in(rv, runner, cmd, wt, path, name):
    """run_named in the crate dir. A dir missing in this commit is an error verdict (the test cannot run), not a missing toolchain.
    The test's path is given crate-relative (what pytest and unittest name tests by); the verdict is the same either way."""
    adapter, project_dir = rv.adapter, rv.project_dir
    cwd = os.path.join(wt, project_dir)
    if not os.path.isdir(cwd):
        return "error", f"project dir {project_dir} not in this commit"
    rel = path[len(project_dir) + 1:] if project_dir != "." and path.startswith(project_dir + "/") else path
    adapter = adapter.in_crate(cwd)
    return run_named(runner, adapter, cmd, cwd, rel, name)


def manifest_label(adapter):
    """`Cargo.toml`, or `pyproject.toml, setup.py or setup.cfg`: how a hint names the project's manifest files."""
    names = list(adapter.manifests)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def no_manifest_hint(adapter, wt, project_dir):
    """an existing project dir with none of the stack's manifest files. Returns the hint suffix naming project-dir, or ''."""
    cwd = os.path.join(wt, project_dir)
    if adapter.manifests and os.path.isdir(cwd) and not any(os.path.isfile(os.path.join(cwd, m)) for m in adapter.manifests):
        return f"; no {manifest_label(adapter)} in {project_dir}: set project-dir"
    return ""


def absent(cmd, what, first="", adapter=None):
    """n/a note for a toolchain or test runner that is not installed: names the tool and the input that installs it.
    An adapter file that names an install command ([commands].install) names it as the fix; a run its [run.outcome]
    env pattern read as env (the runner started, its toolchain is missing) is quoted by its first line."""
    if "No module named" in first:  # python: the runner is there, its test deps are not
        name = "pytest" if "pytest" in first else "test runner"
        return f"{name} not installed (env): `{first}`: install the test deps, or set setup-command ({what})"
    install = getattr(adapter, "commands", {}).get("install", "").strip()
    fix = f"run the adapter's install command (`{install}`)" if install else "install it"
    if CANNOT_RUN in first:  # the runner's rc None: the program is there and will not start (#107)
        prog, _, why = first.rpartition(CANNOT_RUN)
        return (f"test program cannot run (env): `{prog}`: {why}: give it the execute bit and a `#!` line whose "
                f"interpreter exists, {fix}, or set setup-command ({what})")
    if getattr(adapter, "from_file", False) and first and not first.endswith(NOT_FOUND):
        return f"toolchain absent (env): `{first}`: {fix}, or set setup-command ({what})"
    return f"toolchain absent: `{shlex.split(cmd)[0]}` not found (env): {fix}, or set setup-command ({what})"


def overlay_tests(rv, wt):
    """In a worktree at mb, put head's version of every file under test_globs the PR changed (deleted ones go), so the
    PR's tests meet the base's production code. Returns the changed test-path files at head."""
    repo, mb, head, _, test_globs, _ = rv
    out = []
    for ch in changes(repo, mb, head):
        if ch.old and any_glob(ch.old, test_globs) and ch.old != ch.new:
            git(wt, "rm", "-q", "--ignore-unmatch", "--", ch.old)
        if ch.new and any_glob(ch.new, test_globs):
            git(wt, "checkout", head, "--", ch.new)
            out.append(ch.new)
    return out


# branch prefixes the supported harnesses give their own branches, plus the kit's `agent/`
AGENT_PREFIXES = ("agent/", "claude/", "codex/", "copilot/", "cursor/")


def agent_prefixes(value):
    """--agent-prefix as a list: None (the flag not given) is the default set; a string or strings split on commas
    and whitespace. `*` matches every branch, and so does a value that names no prefix (`--agent-prefix ''`, which
    matched every branch when the flag took one prefix)."""
    if value is None:
        return list(AGENT_PREFIXES)
    items = [value] if isinstance(value, str) else list(value)
    return [p for item in items for p in re.split(r"[,\s]+", item) if p] or ["*"]


UNCAUGHT = "a production change no test catches"  # what each R1 entry forbids


def r1(rv, head_branch, agent_prefix, cmd, runner):
    """R1 red-first: the tests this PR adds or changes, run against the base's production code (a worktree at the merge
    base with head's test-path files on top), must catch the change: at least one fails there. Tests that pass there
    pin existing behaviour (guards) and are fine. Commit order does not matter, so a later commit can fix an R1 fail.
    Only tests in test-path files are run there; one in any other file is counted in the note and left to R4.
    R4 runs every new or changed test at head. Returns (check, entries)."""
    if head_branch is None:
        return check("skipped", "no --head-branch: cannot tell an agent branch"), []
    prefixes = agent_prefixes(agent_prefix)
    if not any(p == "*" or head_branch.startswith(p) for p in prefixes):
        return check("skipped", f"branch {head_branch} does not match an agent prefix ({' '.join(prefixes)})"), []
    if not prod_changes(rv):
        return check("skipped", "no production file changed"), []
    try:
        tests = touched(rv)
    except ParserError as e:
        return parser_failed(e)
    return _r1_judged(rv, tests, cmd, runner)


def _r1_judged(rv, tests, cmd, runner):
    """r1 from the touched tests on: which of them R1 can run on the base's code, and what it says when there is none"""
    repo, mb, head, adapter, test_globs, _ = rv
    forbidden = UNCAUGHT
    if not tests:
        # test-path files of another language (a python PTY smoke in a rust crate): R1 runs only this stack's tests and
        # cannot prove them red. A fail the agent can fix alone, with the route in the hint; not "no new test"
        other = sorted({ch.new for ch in changes(repo, mb, head)
                        if ch.new and any_glob(ch.new, test_globs) and adapter.classify(ch.new, test_globs) is None})
        if other:
            entries = [entry("R1", path, 0, f"other-stack:{path}", "agent-fixable", "fail",
                             f"test `{path}` does not count: R1 runs only {adapter.name} tests, so it cannot "
                             "prove this one fails without the change",
                             f"add a {adapter.name} test that fails without this PR's production change, for the "
                             "ticket's reason (keep the smoke too). Logic only a smoke reaches (a run loop, key "
                             "handling): move the decision into a pure fn and test that fn; R3 needs that test as well",
                             forbidden) for path in other]
            return check("fail", f"0 {adapter.name} tests changed; {len(other)} test file{'s' if len(other) > 1 else ''} "
                                 f"R1 cannot run ({adapter.name} stack)"), entries
        return check("fail", "no new or changed test"), [
            entry("R1", "", 0, "no-tests", "agent-fixable", "fail", "the PR adds or changes no test",
                  "add a test that fails without this PR's production change, for the ticket's reason", forbidden)]
    # only test-path files are put on the base's code (overlay_tests). A test in any other file (a rust `#[cfg(test)]`
    # mod beside the code it tests) is absent there, or the base's own version: it proves nothing, so it is not run
    judged = [t for t in tests if adapter.classify(t[0], test_globs) == "test"]
    beside = len(tests) - len(judged)
    if not judged:
        path, _, line = tests[0]
        return check("fail", f"0 of {beside} new or changed test(s) are in a test-paths file"), [
            entry("R1", path, line, "outside-test-paths", "agent-fixable", "fail",
                  f"R1 cannot run this PR's {beside} new or changed test(s) on the base's code: they are in files "
                  f"outside test-paths (first: `{path}`), which the base has in its own version",
                  "add a test in a test-paths file that fails without this PR's production change, through the "
                  "public interface; the tests beside the code can stay", forbidden)]
    return _r1_runs(rv, judged, beside, cmd, runner)


def _r1_runs(rv, judged, beside, cmd, runner):
    """r1's runs: each judged test once on the base's code. beside: how many touched tests R1 leaves to R4"""
    repo, mb, _, adapter, _, project_dir = rv
    forbidden = UNCAUGHT
    entries, red_count, compile_red, guards = [], 0, 0, []
    with worktree(repo, mb) as wt:
        overlay_tests(rv, wt)
        adapter.worktree_setup(repo, wt, project_dir)
        cmd = cmd or adapter.test_cmd_in(os.path.join(wt, project_dir))
        for path, name, line in judged:
            verdict, first = run_in(rv, runner, cmd, wt, path, name)
            if verdict == "env":
                return check("n/a", absent(cmd, "tests on the base's production code", first, adapter)), []
            if verdict == "fail":
                red_count += 1
            elif verdict == "build":
                # compile-red: the test files are head's, so only production code (or build files) differ. R4 builds and
                # runs the same test at head in this job; if it passes there, the PR's change is what it needs to build.
                # A typo fails at head too. Red, with no reviewer step.
                compile_red += 1
            elif verdict == "pass":
                guards.append(name)
            else:
                extra = no_manifest_hint(adapter, wt, project_dir) if verdict == "error" else ""
                entries.append(entry("R1", path, line, f"red-unproven:{name}", "agent-fixable", "fail",
                                     f"`{name}` cannot be proven red on the base's production code ({verdict}: {first})",
                                     "fix the test so it runs on the base's code too (setup, fixtures, names)" + extra,
                                     forbidden))
    return _r1_verdict(judged, beside, red_count, compile_red, guards, entries)


def _r1_verdict(judged, beside, red_count, compile_red, guards, entries):
    """r1's (check, entries) once every judged test ran. guards: the names that pass on the base's code"""
    forbidden = UNCAUGHT
    if red_count + compile_red == 0 and not any(e["severity"] == "fail" for e in entries):
        shown = ", ".join(f"`{n}`" for n in guards[:5]) + (f" and {len(guards) - 5} more" if len(guards) > 5 else "")
        path, _, line = judged[0]
        entries.append(entry("R1", path, line, "no-red", "agent-fixable", "fail",
                             f"no new or changed test fails without this PR's production change: {shown} pass on "
                             "the base's code too",
                             "add or change a test so it fails on the base's code for the ticket's reason; tests that "
                             "pin existing behaviour can stay as guards",
                             forbidden))
    note = f"{red_count + compile_red} of {len(judged)} new or changed test(s) fail on the base's production code"
    if compile_red:
        note += f" ({compile_red} compile-red)"
    if beside:
        note += f"; {beside} in files outside test-paths: not run there"
    return check("fail" if any(e["severity"] == "fail" for e in entries) else "pass", note), entries


NOT_RUN_HINT = ("find why the runner gave it no result: not collected (its file or name outside the runner's discovery "
                "pattern), filtered out (a marker, a skip or the command's filter) or renamed (the name the change "
                "gives it is not the one run)")


def _unsteady(name, bad):
    """(problem, hint, forbidden) of a test whose runs at head did not all pass; bad: the verdicts that are no pass."""
    if len(bad) == TEST_RUNS and all(v == "none" for v in bad):  # not flaky: it never ran (#139)
        return f"test `{name}` did not run at head", NOT_RUN_HINT, "a check that did not run"
    kinds = ", ".join(sorted(set(bad)))
    return (f"test `{name}` failed {len(bad)} of {TEST_RUNS} runs at head ({kinds})",
            "find the nondeterminism (time, order, shared state, sleep) and fix it; never retry to green",
            "retrying a test until it passes")


def r4(rv, cmd, runner):
    """R4 determinism: each new or changed test runs TEST_RUNS times at head; any failing run is a fail. Returns (check, entries)."""
    repo, mb, head, adapter, test_globs, project_dir = rv
    try:
        tests = touched(rv)
        entries = unparseable(rv)
    except ParserError as e:
        return parser_failed(e)
    if not tests:
        if entries:
            return check("fail", "a changed file does not parse"), entries
        return check("pass", "0 new or changed tests"), []
    with worktree(repo, head) as wt:
        adapter.worktree_setup(repo, wt, project_dir)
        cmd = cmd or adapter.test_cmd_in(os.path.join(wt, project_dir))
        for path, name, line in tests:
            verdicts = []
            for _ in range(TEST_RUNS):
                verdict, first = run_in(rv, runner, cmd, wt, path, name)
                if verdict == "env":
                    return check("n/a", absent(cmd, "new or changed tests", first, adapter)), []
                if verdict == "build":
                    entries.append(entry("R4", path, line, f"build:{name}", "agent-fixable", "fail",
                                         f"does not build at head: `{name}` cannot run",
                                         "fix the build: new or changed tests must run", "a test that does not build"))
                    return check("fail", "does not build at head"), entries
                if verdict == "error":
                    extra = no_manifest_hint(adapter, wt, project_dir)
                    entries.append(entry("R4", path, line, f"cannot-run:{name}", "agent-fixable", "fail",
                                         f"test `{name}` cannot run at head: {first}",
                                         "fix the test setup (manifest, flags); the toolchain did not reach a test result" + extra,
                                         "a check that did not run"))
                    return check("fail", "a new or changed test cannot run at head"), entries
                verdicts.append(verdict)
            bad = [v for v in verdicts if v != "pass"]
            if not bad:
                continue
            problem, hint, forbidden = _unsteady(name, bad)
            # the key stays `flaky:` for both: an entry's id is made from it, so a waiver given before keeps its id
            entries.append(entry("R4", path, line, f"flaky:{name}", "agent-fixable", "fail", problem, hint, forbidden))
    status = "fail" if entries else "pass"
    return check(status, f"{len(tests)} new or changed test(s) run {TEST_RUNS}x at head"), entries
