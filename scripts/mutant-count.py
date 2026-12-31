#!/usr/bin/env python3
"""mutant-count: the number of mutants R3 tests in a Python change, counted before the push (#352). R3 stops at its cap
(ekit's own CI: 160) and reads `partial` past it, which a push finds out only after CI's listing. This count picks the
mutants as R3 does, none of them run: R3's pinned mutmut makes each changed production file's named mutants, and R3's
own filters keep those on a changed line.

usage: python3 -I scripts/mutant-count.py [--repo DIR] --base REF [--head REF] [--test-paths GLOB ...]
           [--project-dir DIR] [--max-mutants N] [--env-dir DIR]

--base: the pull request's base (a stacked layer: the layer under it). --test-paths, --project-dir and --max-mutants as
R3 gets them; the defaults are the workflow's, as r3-local's (tests/**, the cap 40; ekit: 'tests/**' and
'.ekit/scenarios/**', the cap 160). --env-dir holds the venv with the
pinned mutmut (default ~/.cache/ekit/mutant-count), set up from PyPI on the first run. Prints each file's count and the
total. The head's committed files are counted: uncommitted changes are not. Needs Python 3.10+ (mutmut 3.8.1 does).
exit: 0 at or under the cap; 1 over it; 2 usage, a git error, mutmut not set up or not able to read a file, or any
other error.
"""
import argparse
import contextlib
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir from sys.path

from mech_review import cli, engine, gitio, mutants, red  # noqa: E402 - imported after the sys.path line above
from mech_review.stack import ADAPTERS  # noqa: E402 - imported after the sys.path line above, like the one before it

WORKER = "--worker"
CAP = 40  # the workflow's default max-mutants, as r3-local's (ekit passes its own 160)
TEST_PATHS = ["tests/**"]  # the workflow's default test-paths, as r3-local's
ENV_DIR = os.path.join(os.path.expanduser("~"), ".cache", "ekit", "mutant-count")


class Stop(Exception):
    """a reason to end with exit 2, said on stderr"""


def changed_files(repo, base, head, test_globs, project_dir):
    """{path: (its text at head, its changed lines [(n, text)])} of the Python production files under project_dir that
    the change touches, as R3 picks them: a rename or a file the change only deletes lines from too, with no changed
    line (R3 keeps the mutants of theirs it cannot place)"""
    try:
        _, head_sha, mb = gitio.merge_base(repo, base, head)
        rv = gitio.Review(repo, mb, head_sha, ADAPTERS["python"](), engine.test_paths(test_globs))
        added = gitio.added_lines(repo, mb, head_sha)
        paths = sorted({ch.new for ch in red.prod_changes(rv) if ch.new and mutants._under(ch.new, project_dir)})
        return {p: (gitio.git(repo, "show", f"{head_sha}:{p}"), added.get(p, [])) for p in paths}
    except gitio.Die as e:
        raise Stop(f"git: {e}")


def _r3_local():
    """scripts/r3-local.py as a module: its venv setup with the workflow's pins"""
    spec = importlib.util.spec_from_file_location("r3_local", os.path.join(os.path.dirname(__file__), "r3-local.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def mutmut_python(env_dir, run=None):
    """the python of env_dir's venv with R3's pinned mutmut, set up there first when it is not yet (again when the
    venv's python is gone, a system upgrade say). What the setup prints goes to stderr, not into the count"""
    local = _r3_local()
    py = os.path.join(env_dir, "venv", "bin", "python")
    if not os.path.exists(py):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(env_dir, local.MARKER))
    try:
        with contextlib.redirect_stdout(sys.stderr):
            local.setup(run or local.run_cmd, ADAPTERS["python"]().r3_tool, env_dir, None, [])
    except local.Stop as e:
        raise Stop(f"mutmut: {e}\n[ekit] Next: the first run installs mutmut 3.8.1 from PyPI into {env_dir}: run it "
                   "once with network, on Python 3.10+")
    return py


def made(texts, python):
    """{crate path: (mutmut's keys of its named mutants, its mutated copy)}, made by this script's worker in python (a
    mutmut venv's) from texts {crate path: text}"""
    r = subprocess.run([python, "-I", os.path.abspath(__file__), WORKER], input=json.dumps(texts),
                       capture_output=True, text=True)
    if r.returncode:
        lines = r.stderr.strip().splitlines()
        where = next((x[3:-1] for x in reversed(lines) if x.startswith("in ") and x.endswith(":")), None)
        raise Stop(f"mutmut could not make the mutants{f' of {where}' if where else ''}: {(lines or ['no output'])[-1]}")
    return {p: (keys, code) for p, (keys, code) in json.loads(r.stdout).items()}


def worker(stdin, stdout, mutmut=None):
    """{crate path: [keys, mutated copy]} as JSON on stdout of the texts on stdin, by mutmut's mutate_file_contents and
    get_mutant_name: R3's mutmut names a file's mutants so. mutmut reads its config before it makes a mutant: a dir of
    its own gives it one. mutmut: (mutate_file_contents, get_mutant_name), None for mutmut's own"""
    if mutmut is None:
        from mutmut.mutation.file_mutation import mutate_file_contents
        from mutmut.utils.format_utils import get_mutant_name
        mutmut = mutate_file_contents, get_mutant_name
    mutate, key = mutmut
    texts = json.load(stdin)
    with tempfile.TemporaryDirectory(prefix="ekit-mutant-count-") as top:
        os.mkdir(os.path.join(top, "src"))
        with open(os.path.join(top, "setup.cfg"), "w") as f:
            f.write("[mutmut]\nsource_paths=src\n")
        was = os.getcwd()
        os.chdir(top)
        try:
            got = {}
            for p, text in texts.items():
                try:
                    m = mutate(p, text)
                except Exception:
                    print(f"in {p}:", file=sys.stderr)
                    raise
                got[p] = [[key(pathlib.Path(p), n) for n in m.mutant_names], m.code]
        finally:
            os.chdir(was)
    json.dump(got, stdout)
    return 0


def on_changed_lines(files, copies, project_dir):
    """{repo path: its mutants on a changed line}: R3's filters (outside_diff, then changed_line_mutants on mutmut's
    copies) on each file's named mutants. copies: made()'s, by crate path"""
    counts = {}
    with tempfile.TemporaryDirectory() as crate:
        for f, (text, changed) in files.items():
            c = mutants._crate_path(project_dir, f)
            keys, code = copies[c]
            os.makedirs(os.path.dirname(os.path.join(crate, "mutants", c)), exist_ok=True)
            with open(os.path.join(crate, "mutants", c), "wb") as out:
                out.write(code.encode())
            with open(os.path.join(crate, "mutants", c + ".meta"), "w") as out:
                json.dump({"exit_code_by_key": dict.fromkeys(keys)}, out)
            sources, lines = {f: text}, {f: changed}
            inside = [k for k in keys if not mutants.outside_diff(k, sources, lines)]
            kept, _ = mutants.changed_line_mutants(inside, mutants.MutantFiles(crate, [c]), sources, lines, project_dir)
            counts[f] = len(kept)
    return counts


def report(counts, cap, out):
    """print each file's count and the total; 1 when the total is over cap"""
    for p, n in sorted(counts.items()):
        print(f"{n:6}  {p}", file=out)
    total = sum(counts.values())
    if total > cap:
        print(f"mutant-count: {total} mutants on the changed lines, over R3's cap of {cap}: R3 would test {cap} and "
              "read partial", file=out)
        print("[ekit] Next: split the change into pull requests of at most the cap each, or change fewer lines; then "
              "count again. A stacked layer counts from the layer under it: `--base <its own base>` (with "
              "`task-verify covers '<this command>' -- '<that one>'` when the push gate asks for this one).", file=out)
        return 1
    print(f"mutant-count: {total} mutants on the changed lines, at most R3's cap of {cap}", file=out)
    return 0


def parse(argv):
    p = argparse.ArgumentParser()
    p.add_argument("--repo", default=".")
    p.add_argument("--base", required=True)
    p.add_argument("--head", default="HEAD")
    p.add_argument("--test-paths", action="append")
    p.add_argument("--project-dir", default=".", type=cli.project_dir_arg)
    p.add_argument("--max-mutants", type=int, default=CAP)
    p.add_argument("--env-dir", default=ENV_DIR)
    a = p.parse_args(argv)
    if a.max_mutants < 1:
        p.error("--max-mutants N: want N >= 1")
    a.test_paths = a.test_paths or TEST_PATHS
    if not os.path.isdir(os.path.join(a.repo, a.project_dir)):
        p.error(f"--project-dir {a.project_dir}: no such directory in {a.repo}")
    return a


def count(a, python):
    """{repo path: its mutants on a changed line} of the change a names; python: the mutmut venv's (None: set up)"""
    files = changed_files(a.repo, a.base, a.head, a.test_paths, a.project_dir)
    if not files:
        return {}
    texts = {mutants._crate_path(a.project_dir, f): text for f, (text, _) in files.items()}
    return on_changed_lines(files, made(texts, python or mutmut_python(a.env_dir)), a.project_dir)


def main(argv, out=sys.stdout, python=None):
    if argv == [WORKER]:
        return worker(sys.stdin, out)
    a = parse(argv)
    try:
        counts = count(a, python)
    except Stop as e:
        print(f"mutant-count: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # exit 1 is "over the cap" only: anything unforeseen is a 2, not a split
        print(f"mutant-count: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    return report(counts, a.max_mutants, out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
