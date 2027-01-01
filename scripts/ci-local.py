#!/usr/bin/env python3
"""ci-local: what CI runs on ekit's own PRs, on this machine (#84). ekit's development only: not part
of the plugin, and no other OS is simulated (the macOS job stays CI's).

usage: python3 -I scripts/ci-local.py [--base REF] [--head-branch NAME] [--r3-env-dir DIR] [--repo DIR]
                                      [--step mech|suite|r3|scenarios ...] [--unrunnable-ok]

Steps, each run whatever the one before gave, with the inputs of .github/workflows/mech-review-self.yml, then the
scenarios:
  mech   the mech checks (R1, R2, R4: mech-review.py all) with this checkout's engine, the mech-review.py beside this
         file, never an installed copy: --stack python, test paths tests/** and .ekit/scenarios/**, protected paths
         .github/**, and R0's runtime half (--r0, as the red-first job passes it) in a fresh dir, as on a cache miss.
         R1 runs on every branch (--agent-prefix '*'): a local branch is often not named as the PR's.
  suite  bash tests/run.sh, the tests workflow's suite job: every tests/*.test.sh, tests/py's unittest suite among
         them (py.test.sh), on CI's Python (3.14, first on PATH) through uv with no project (uv run --no-project): no
         uv.lock and no .venv in the repo; one left there anyway is a failed step. A failing step names the test
         files with a FAIL line.
  r3     scripts/r3-local.py with the same inputs, --mutation-budget 30 and --max-mutants 160: a fail entry or an
         unconfirmed survivor fails the step.
  scenarios  every .ekit/scenarios scenario (scenarios.py run, the one beside this file; #115), as many at once as this
         machine has CPUs (--jobs), as the tests workflow's scenarios job runs it (#116), named as `--by ci-local
         scenarios step`: a pass is recorded
         for the tree, and the Stop gate's scenarios check reads it with no second run (#141). A FAIL fails the step, naming each; one this machine cannot run
         is not run here, naming it and what is missing: the runner's NOT-RUN (no shell for its run file), or a
         scenario that exits non-zero with its own one fail message on stderr, `ASSERT FAILED: unrunnable here: <what>`
         (lib.sh: fail "unrunnable here: ..."), as its last stderr line and its only ASSERT FAILED line. A timeout or a
         bad folder stays a FAIL. No verdict line, or PASS: 0/0, is not run here. Under each FAIL line of the runner's
         output (#167): the end of that scenario's transcript, its last 40 lines (stdout and stderr) cut at 300
         characters each, its last ASSERT FAILED line first when it is above them; a transcript that is missing or
         unreadable is named so. A passing scenario, and one not run here, get nothing under their line.
         As the job runs them (#168): the runner, and every scenario under it, run on the python3 of a throwaway
         venv (python3 -I -m venv --without-pip: none of the developer's site-packages, so no pytest), its bin first
         on PATH, with CI=true; the verdict line ends `(python3 without pytest, CI=true)`. No venv, or a venv python3
         that still finds pytest (a PYTHONPATH), is not run here, naming it; no scenario runs on the developer's
         python3.
mech runs first and alone. Then r3 starts, and the suite and after it the scenarios run while it works (#375): r3 begins
with the whole suite, one test after the other, which leaves the other CPUs idle. Its output comes last; the step lines
at the end are in CI's order.
mech and r3 test the HEAD commit (uncommitted changes are not in them); suite and scenarios run the working tree.
Each step ends as `<step>: passed|failed|not run here: <detail>`; a step that could not run is not a pass.
--r3-env-dir keeps r3-local's tool and results (its --env-dir; your own dir, never one another run uses).
--step runs only the steps named (repeatable; still in CI's order). A run that leaves a step out, on a base...head
(git diff --name-only of the merge base to HEAD, as mech and r3 see it) that changes a file under scripts/, ends with
one more line, after the step lines: `not run here for this base: <the left-out steps, in CI's order> (left out by
--step; ...: verification debt)` (#156: a PR split out of a verified branch gets its own R3 run); a diff git cannot
read prints it too, saying so. It never changes the exit code. --unrunnable-ok (#116: the tests workflow's
scenarios job, `--step scenarios --unrunnable-ok`): a scenarios step that is not run here only for scenarios this
machine cannot run, each named with what it lacks, does not fail the exit once at least one scenario passed; a FAIL
beside them still does, and so does every scenario unrunnable, and any other not run here (no verdict line, PASS: 0/0,
an unreadable results.json, or another step's).
exit: 0 every step passed; 1 a step failed or could not run here; 2 usage, or a base that is not a commit (no step ran).
"""
import argparse
import concurrent.futures
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile

EXIT = __doc__[__doc__.index("exit: "):].strip()
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPTS)
ENGINE = os.path.join(SCRIPTS, "mech-review.py")
R3_LOCAL = os.path.join(SCRIPTS, "r3-local.py")
RUNNER = os.path.join(SCRIPTS, "scenarios.py")

# ekit's caller inputs (.github/workflows/mech-review-self.yml) and CI's Python (ubuntu-latest's python3)
STACK = "python"
TEST_PATHS = ("tests/**", ".ekit/scenarios/**")
PROTECTED_PATHS = (".github/**",)
MUTATION_BUDGET = "30"
MAX_MUTANTS = "160"
CI_PYTHON = "3.14"
UV = ["uv", "run", "--no-project", "--python", CI_PYTHON]
LEFT_BEHIND = ("uv.lock", ".venv")  # what a uv run with a project writes into the repo
SUITE = ["bash", "tests/run.sh"]  # the tests workflow's suite job (.github/workflows/tests.yml)
BY = "ci-local scenarios step"  # who the runner's recorded pass names: the Stop gate reuses it for the tree (#141)
RAN = re.compile(r"\bRan \d+ tests?\b.*")

PASSED, FAILED, NOT_RUN = "passed", "failed", "not run here"
# a scenario's own fail message when this machine lacks a tool it needs (lib.sh: fail "unrunnable here: <what>")
UNRUNNABLE = re.compile(r"^ASSERT FAILED: unrunnable here: (.+)$")
# the runner's verdict line, once every scenario ran; an unfiltered run may print `N of M features working` after it
VERDICT = re.compile(r"^(PASS|FAIL|NOT-RUN): ((\d+)/(\d+) scenarios)$")
# a failed scenario's transcript under its FAIL line (#167): its last TAIL lines, each cut to WIDTH characters
TAIL, WIDTH = 40, 300
# #168: the tests workflow's scenarios job runs on a python3 with no pytest, CI=true (set by Actions). The step runs the
# runner on a fresh venv's python3 (no site-packages of the python3 that made it), its bin first on PATH, CI=true
AS_CI = "python3 without pytest, CI=true"
NO_PYTEST = "import importlib.util, sys; sys.exit(importlib.util.find_spec('pytest') is not None)"


class Stop(Exception):
    pass


def run_cmd(argv, cwd=None, env=None):
    """(exit code, stdout, stderr) of one command (env: its whole environment, default this process's); a missing
    executable is 127, as a shell reports it."""
    try:
        p = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)
    except OSError as e:
        return 127, "", f"{argv[0]}: {e}\n"
    return p.returncode, p.stdout, p.stderr


def _last(text, default):
    lines = [l for l in text.splitlines() if l.strip()]
    return lines[-1].strip() if lines else default


def _show(out, err):
    """a step's own output, as it printed it (captured, so it shows when the step ends)"""
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(err.rstrip(), file=sys.stderr)


def _show_run(out, err, tails):
    """Print the runner's output, each line that has a tail with it below."""
    if out.strip():
        for line in out.rstrip().splitlines():
            print(line)
            for t in tails.get(line, ()):
                print(t)
    if err.strip():
        print(err.rstrip(), file=sys.stderr)


def _inputs(a):
    """the arguments the engine's `all` and r3-local share: the commits, the stack and the test paths"""
    return (["--repo", a.repo, "--base", a.base_sha, "--head", a.head_sha, "--stack", STACK]
            + [x for g in TEST_PATHS for x in ("--test-paths", g)])


def mech(run, a):
    branch = a.head_branch
    if branch is None:
        rc, out, _ = run(["git", "-C", a.repo, "rev-parse", "--abbrev-ref", "HEAD"])
        branch = out.strip() if rc == 0 and out.strip() else "HEAD"
    argv = [sys.executable, "-I", ENGINE, "all"] + _inputs(a) + ["--head-branch", branch, "--agent-prefix", "*"]
    argv += [x for g in PROTECTED_PATHS for x in ("--protected-paths", g)]
    # CI's red-first job passes --r0 a cache dir it first empties; a miss proves the runtime half there, as this does
    with tempfile.TemporaryDirectory(prefix="ekit-ci-local-r0-") as r0:
        rc, out, err = run(argv + ["--r0", r0])
    if err.strip():
        print(err.rstrip(), file=sys.stderr)
    if rc > 1:
        return NOT_RUN, f"mech-review.py all exit {rc}: {_last(err, 'no result')}"
    try:
        env = json.loads(out)
        summary, checks, entries = env["summary"], env["checks"], env["entries"]
        print(summary)
        for e in entries:
            print(f"{e['severity']} {e['id']} {e['file']}:{e['line']} {e['problem']}")
        na = [f"{c} n/a ({k['note']})" for c, k in sorted(checks.items()) if k["status"] == "n/a"]
    except (ValueError, KeyError, TypeError) as e:
        return NOT_RUN, f"mech-review.py all exit {rc}: no usable result ({type(e).__name__}: {e})"
    if rc == 1:
        return FAILED, summary
    if na:  # the toolchain is missing here: CI has it, so this is not a pass
        return NOT_RUN, "; ".join(na)
    return PASSED, summary


def _failed_files(out):
    """the tests/*.test.sh files with a FAIL line, in run.sh's order (it prints each file's name before its lines)"""
    files, current = [], None
    for line in out.splitlines():
        if line.endswith(".test.sh") and not line.startswith(" "):
            current = line.strip()
        elif line.lstrip().startswith("FAIL ") and current and current not in files:
            files.append(current)
    return files


def _present(repo):
    """the names of LEFT_BEHIND that are in the repo, a dangling link too"""
    return [n for n in LEFT_BEHIND if os.path.lexists(os.path.join(repo, n))]


def suite(run, a):
    rc, out, err = run(UV + ["python", "-I", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], cwd=a.repo)
    if rc == 127:
        return NOT_RUN, f"uv not found ({_last(err, 'not on PATH')}): CI's Python {CI_PYTHON} comes through uv"
    if rc != 0:
        return NOT_RUN, f"uv has no Python {CI_PYTHON} here: {_last(err, f'exit {rc}')}"
    if out.strip() != CI_PYTHON:
        return NOT_RUN, f"uv ran Python {out.strip() or '?'}, not {CI_PYTHON}"
    before = _present(a.repo)
    rc, out, err = run(UV + SUITE, cwd=a.repo)
    _show(out, err)
    ran = next((m.group(0).strip() for l in reversed((err + out).splitlines()) for m in [RAN.search(l)] if m),
               "no `Ran` line")
    left = [n for n in _present(a.repo) if n not in before]
    if left:
        return FAILED, f"left {' and '.join(left)} in the repo (want uv run --no-project)"
    if rc != 0:
        files = _failed_files(out)
        why = f"FAIL in {' and '.join(files)}" if files else _last(err + out, f"exit {rc}")
        return FAILED, f"{ran}, {why} (Python {CI_PYTHON})"
    return PASSED, f"{ran} (Python {CI_PYTHON})"


def _r3_argv(a):
    argv = [sys.executable, "-I", R3_LOCAL] + _inputs(a)
    argv += ["--mutation-budget", MUTATION_BUDGET, "--max-mutants", MAX_MUTANTS]
    return argv + (["--env-dir", a.r3_env_dir] if a.r3_env_dir else [])


def r3(run, a):
    rc, out, err = run(_r3_argv(a))
    _show(out, err)
    summary = next(iter(out.splitlines()), "")
    if rc == 0:
        return PASSED, summary or "no production file changed in scope"
    if rc == 1:
        bad = [l for l in out.splitlines()[1:] if l.startswith(("fail ", "unconfirmed "))]  # [0]: the summary
        return FAILED, f"{summary} ({len(bad)} fail or unconfirmed entr{'y' if len(bad) == 1 else 'ies'})"
    return NOT_RUN, f"r3-local.py exit {rc}: {_last(err, 'no result')}"


def _runner():
    """scripts/scenarios.py as a module: where its run wrote results.json, and which rows it could not run (env)"""
    spec = importlib.util.spec_from_file_location("ekit_scenarios", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(transcript):
    if not isinstance(transcript, str):  # open() takes an int as a file descriptor: never one of this process's
        raise TypeError(f"transcript {transcript!r} is not a path")
    with open(transcript, "rb") as f:  # decoded as UTF-8 whatever the locale (bytes.decode's default)
        return f.read().decode(errors="replace")


def _missing_tool(transcript):
    return _unrunnable(_read(transcript))


def _unrunnable(text):
    """what the scenario says this machine lacks: its own fail message, the last line it wrote to stderr and its only
    `ASSERT FAILED: ` line (lib.sh's fail writes one, then exits), read as `ASSERT FAILED: unrunnable here: <what>`.
    None for any other: a tail of captured output, or a quoted failure, is no message."""
    err = text.partition("\n--- stderr ---\n")[2].rsplit("\n--- exit:", 1)[0]
    lines = [x.strip() for x in err.splitlines() if x.strip()]
    if not lines or [x for x in lines if x.startswith("ASSERT FAILED: ")] != lines[-1:]:
        return None
    m = UNRUNNABLE.match(lines[-1])
    return m.group(1) if m else None


def _tail(path, text):
    """the lines printed under a failed scenario's FAIL line: the end of its transcript (#167), each line cut to WIDTH,
    and its last `ASSERT FAILED` line first when that is above the last TAIL lines"""
    lines = text.splitlines()
    cut = max(len(lines) - TAIL, 0)
    asserts = [i for i, l in enumerate(lines) if l.lstrip().startswith("ASSERT FAILED")]
    above = asserts and asserts[-1] < cut
    which = "its last ASSERT FAILED line, then the last" if above else "last"
    head = [f"  transcript: {path} ({which} {len(lines) - cut} of {len(lines)} lines)"]
    shown = ([lines[asserts[-1]], "..."] if above else []) + lines[cut:]
    return head + [("  | " + (l if len(l) <= WIDTH else l[:WIDTH] + "...")).rstrip() for l in shown]


def _tails(repo):
    """{a failed scenario's FAIL line as the runner printed it: the lines to print under it}. A passing scenario and
    one not run here get none; a transcript that is missing or unreadable is named. Never raises: rows of another
    shape get nothing (the verdict line names them)."""
    try:
        sc = _runner()
        rows = list(json.loads(_read(os.path.join(sc.outdir(repo), "results.json")))["scenarios"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    tails = {}
    for r in rows:
        try:
            if not r.get("reason"):  # one not run here is keyed too, but the runner printed NOT-RUN, never FAIL
                continue
            line, path = f"FAIL {r['id']}: {r['reason']}", r.get("transcript")
        except (AttributeError, KeyError):
            continue
        if path is None:
            tails[line] = ["  transcript: none named in results.json"]
            continue
        try:
            text = _read(path)
        except FileNotFoundError:
            tails[line] = [f"  transcript: {path} is missing"]
            continue
        except (OSError, TypeError) as e:
            tails[line] = [f"  transcript: {path} is unreadable ({type(e).__name__}: {e})"]
            continue
        if r["reason"] == f"exit {r.get('exit')}" and _unrunnable(text) is not None:
            continue  # not run here, named in the verdict line
        tails[line] = _tail(path, text)
    return tails


def scenarios(run, a):
    with tempfile.TemporaryDirectory(prefix="ekit-ci-local-py-") as venv:
        rc, _, err = run([sys.executable, "-I", "-m", "venv", "--without-pip", venv])
        if rc != 0:
            return NOT_RUN, f"no python3 without pytest here: python3 -m venv exit {rc}: {_last(err, 'no output')}"
        bin_dir = os.path.join(venv, "bin")
        py = os.path.join(bin_dir, "python3")
        env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""), CI="true")
        rc, _, err = run([py, "-c", NO_PYTEST], env=env)  # a PYTHONPATH could still bring pytest in
        if rc == 1:
            return NOT_RUN, "no python3 without pytest here: the venv's python3 finds pytest (PYTHONPATH?)"
        if rc != 0:
            return NOT_RUN, f"no python3 without pytest here: the venv's python3 exit {rc}: {_last(err, 'no output')}"
        verdict, detail, *why = _scenarios(run, a, py, env)
    return (verdict, f"{detail} ({AS_CI})", *why)


def _scenarios(run, a, py, env):
    rc, out, err = run([py, "-I", RUNNER, "--repo", a.repo, "run", "--by", BY, "--jobs", str(os.cpu_count() or 1)],
                       env=env)
    verdict = next(filter(None, map(VERDICT.match, reversed(out.splitlines()))), None)
    # results.json is written before the verdict line: with no verdict it may be an earlier run's
    _show_run(out, err, _tails(a.repo) if verdict else {})
    if not verdict:  # no scenarios, or the runner stopped before its verdict
        return NOT_RUN, f"scenarios.py run exit {rc}: {_last(err, _last(out, 'no result'))}"
    word, counted, passed, total = verdict.groups()
    if total == "0":
        return NOT_RUN, f"no scenario ran ({verdict.group(0)})"
    if rc == 0 and word == "PASS" and passed == total:  # all three say so, or the rows below decide
        return PASSED, counted
    try:  # each scenario's reason and transcript: what tells a missing tool from a failure
        why, rows, failed, unrunnable = _read_rows(a.repo)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:  # results.json of another shape
        return NOT_RUN, f"{verdict.group(0)}, but no readable results.json ({type(e).__name__}: {e})"
    if why:  # the run itself wrote into the repo: none of its verdicts proves anything
        return FAILED, why
    if failed:
        also = f"; not run here: {'; '.join(unrunnable)}" if unrunnable else ""
        return FAILED, f"{len(failed)} of {len(rows)} failed: {', '.join(failed)}{also}"
    if unrunnable:  # a missing tool alone; the third value: one scenario passed, so --unrunnable-ok excuses it
        return NOT_RUN, "; ".join(unrunnable), len(rows) > len(unrunnable)  # no failed row: every other one passed
    # the runner said FAIL, so it failed whatever its rows leave out; a NOT-RUN or a short PASS blames no scenario
    return FAILED if word == "FAIL" else NOT_RUN, f"{verdict.group(0)}, but results.json names no failed or " \
                                                  "unrunnable scenario"


def _read_rows(repo):
    """(the run's own reason, its rows, failed rows, unrunnable rows) from the results.json the run wrote"""
    sc = _runner()
    with open(os.path.join(sc.outdir(repo), "results.json"), encoding="utf-8") as f:
        doc = json.load(f)
    rows, failed, unrunnable = list(doc["scenarios"]), [], []
    for r in rows:
        if not r.get("reason"):
            continue
        if sc.not_here(r):  # the runner's own: no shell for the run file
            unrunnable.append(f"{r['id']}: {r['reason']}")
            continue
        # only a plain exit-code failure can be a missing tool: a timeout or a bad folder is the runner's own FAIL
        what = _missing_tool(r["transcript"]) if r["reason"] == f"exit {r.get('exit')}" else None
        if what is not None:
            unrunnable.append(f"{r['id']}: {what}")
        else:
            failed.append(f"{r['id']} ({r['reason']})")
    return doc.get("reason"), rows, failed, unrunnable


STEPS = (("mech", mech), ("suite", suite), ("r3", r3), ("scenarios", scenarios))


def _run_steps(run, a, at_once):
    """[(step, what it gave)] of the steps to run, in CI's order. at_once (#375): r3's command starts once mech has ended,
    the suite and then the scenarios run while it works, and its output is shown after theirs"""
    steps = {name: step for name, step in STEPS if not a.step or name in a.step}
    gave = {}

    def do(names, run):
        for name in names:
            if name in steps:
                print(f"== {name}", flush=True)
                gave[name] = steps[name](run, a)

    do(["mech"], run)  # alone: it and r3 both add and prune worktrees of this checkout
    if at_once and "r3" in steps:
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            ends = pool.submit(run, _r3_argv(a))
            do(["suite", "scenarios"], run)
            do(["r3"], lambda _: ends.result())
    else:
        do(["suite", "r3", "scenarios"], run)
    return [(name, gave[name]) for name in steps]


def _sha(run, repo, ref):
    rc, out, err = run(["git", "-C", repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}"])
    if rc != 0:
        raise Stop(f"{ref}: not a commit ({_last(err, f'git exit {rc}')})")
    return out.strip()


def _left_out(run, a):
    """the line a partial run ends with when base...head changes a file under scripts/ (#156), or None"""
    left = [n for n, _ in STEPS if a.step and n not in a.step]
    if not left:
        return None
    # quotePath on, no -z: git quotes a name that is not ASCII (`"scripts/caf\351.py"`), so a name that is not UTF-8
    # never reaches run's decoding, whatever the user's git config says
    rc, out, err = run(["git", "-c", "core.quotePath=true", "-C", a.repo, "diff", "--no-ext-diff", "--no-renames",
                        "--name-only", f"{a.base_sha}...{a.head_sha}"])
    if rc != 0:
        why = f"the change could not be read ({_last(err, f'git exit {rc}')}), so it may be under scripts/"
    elif any(p.startswith(("scripts/", '"scripts/')) for p in out.splitlines()):
        why = "a change under scripts/ runs every step"
    else:
        return None
    return f"not run here for this base: {', '.join(left)} (left out by --step; {why}: verification debt)"


def parse(argv):
    p = argparse.ArgumentParser(prog="ci-local.py", description="what CI runs on ekit's own PRs, on this machine (#84)",
                                epilog=EXIT)
    p.add_argument("--base", default="origin/main", help="base ref (default origin/main, the PR's base)")
    p.add_argument("--head-branch", metavar="NAME", help="head branch for R1 (default: the checked-out branch)")
    p.add_argument("--r3-env-dir", metavar="DIR", help="r3-local's --env-dir (default: its temp dir, removed)")
    p.add_argument("--repo", default=ROOT, help="git repo (default: this checkout)")
    p.add_argument("--step", action="append", choices=[n for n, _ in STEPS],
                   help="run this step only (repeat for more; they run in CI's order). Default: every step")
    p.add_argument("--unrunnable-ok", action="store_true",
                   help="a scenarios step not run here only for scenarios this machine cannot run (each named), "
                        "with at least one scenario passed, does not fail the exit (the tests workflow's scenarios "
                        "job, #116)")
    return p.parse_args(argv)


def main(argv, run=run_cmd, at_once=False):
    a = parse(argv)
    a.repo = os.path.abspath(a.repo)
    try:
        a.base_sha, a.head_sha = _sha(run, a.repo, a.base), _sha(run, a.repo, "HEAD")
    except Stop as e:
        print(f"ci-local: {e}", file=sys.stderr)
        return 2
    print(f"ci-local: base {a.base_sha} head {a.head_sha}")
    _, dirty, _ = run(["git", "-C", a.repo, "status", "--porcelain"])
    if dirty.strip():
        print(f"ci-local: uncommitted changes are not in mech and r3 (they test {a.head_sha})", file=sys.stderr)
    debt = _left_out(run, a)  # read before the steps, printed after them
    results = []
    for name, (verdict, detail, *why) in _run_steps(run, a, at_once):
        results.append((name, verdict, detail, why == [True] and a.unrunnable_ok))
    for name, verdict, detail, _ in results:
        print(f"{name}: {verdict}: {detail}")
    if debt:
        print(debt)
    return 0 if all(v == PASSED or excused for _, v, _, excused in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], at_once=True))
