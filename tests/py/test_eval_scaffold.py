"""The eval case that starts an orchestrate session (orchestrate-mech-tick) arms the Stop gate. Its prompt asks for a
verdict, not for work: running the scaffold's tests must leave the tree the gate hashes as it was at session start.
Otherwise the gate asks for a finish report, and that report replaces the answer the graders read."""
import functools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit
from scripts import shells  # bash: Git Bash on Windows, where a bare "bash" starts WSL's launcher



def case_dir(name, root=None):
    """evals/<name> of the git checkout that holds root (default _kit.ROOT, the tests' own checkout): its top, as
    `git rev-parse --show-toplevel` names it. R3's mutation run executes the tests from a copy under
    <checkout>/mutants/ that holds evals/ too (mutants.also_copy), its scripts mutated: a plain dir inside the checkout,
    so the case, its scaffold and the kit its hooks call are the checkout's, the code as written. A worktree inside
    another checkout (<repo>/.claude/worktrees/<name>) is a checkout of its own: its own case. Outside git, or a top
    with no such case: the nearest evals/<name> above root, else evals/<name> of root, for the error to name."""
    root = os.path.abspath(root or _kit.ROOT)
    here = root
    while not os.path.isdir(here) and os.path.dirname(here) != here:
        here = os.path.dirname(here)
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                                                            "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX")}
    top = subprocess.run(["git", "-C", here, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         env=env)  # a git hook's GIT_DIR would make it answer the cwd
    if top.returncode == 0 and os.path.isdir(os.path.join(top.stdout.strip(), "evals", name)):
        return os.path.join(top.stdout.strip(), "evals", name)
    at = root
    while not os.path.isdir(os.path.join(at, "evals", name)) and os.path.dirname(at) != at:
        at = os.path.dirname(at)
    return os.path.join(at if os.path.isdir(os.path.join(at, "evals", name)) else root, "evals", name)


def eval_git(root=None):
    """argv that runs git as the agent under an eval does: through evals/git-shim.sh, which evals/run.sh puts first on
    PATH as `git` and which runs a case's verdict script after each ref move (the eval sandbox turns git hooks off, so
    a scaffold installs none). The shim is the one beside case_dir's cases, the checkout's."""
    return [shells.find("bash"), os.path.join(os.path.dirname(case_dir("stack-plan-js-to-ts", root)), "git-shim.sh")]


@functools.lru_cache(maxsize=None)
def _built(case):
    """a temp dir whose `repo` holds the scaffold setup.sh of the case dir `case` writes, built once in this process"""
    tmp = tempfile.TemporaryDirectory()  # removed with the cache, when the process ends
    repo = os.path.join(tmp.name, "repo")
    os.mkdir(repo)
    bash = shells.find("bash")
    subprocess.run([bash, os.path.join(case, "setup.sh")], cwd=repo, check=True, capture_output=True,
                   env=shells.env_for(bash, "bash"))
    return tmp


def scaffold(case, repo):
    """the scaffold of the case dir `case` at repo (a new path), as its setup.sh writes it: a copy of the one built for
    this process's first test of the case, so no test sees another's changes"""
    shutil.copytree(os.path.join(_built(case).name, "repo"), repo, symlinks=True)


def assert_builds_again(test, case):
    """setup.sh of the case dir `case`, run once more in this checkout, leaves what the scaffold's copies hold:
    refs, commits and file names (a file may name a commit, whose id holds its time). #301: scaffold runs it once."""
    again = _built.__wrapped__(case)
    test.addCleanup(again.cleanup)
    copy = os.path.join(os.path.dirname(again.name), os.path.basename(again.name) + "-copy", "repo")
    test.addCleanup(shutil.rmtree, os.path.dirname(copy), ignore_errors=True)
    scaffold(case, copy)
    for args in (("log", "--all", "--format=%D %s"), ("ls-tree", "-r", "--name-only", "HEAD"), ("status", "--porcelain")):
        new, kept = (subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout
                     for repo in (os.path.join(again.name, "repo"), copy))
        test.assertEqual(new, kept)


def git_unread(repo, *args, at=None):
    """`git <args>` in the scaffold repo (at: one of its worktrees) past the shim, for a ref move whose verdict no test
    reads: the next command through eval_git, a move or not, grades the refs as they are by then. A verdict costs a
    second and more. The one standing is removed, so a test that reads it before that next command fails."""
    subprocess.run(["git", "-C", at or repo, *args], check=True, capture_output=True)
    verdict = os.path.join(repo, ".git", "ekit-eval", "verdict.txt")
    if os.path.exists(verdict):
        os.remove(verdict)


def scaffold_without_kit(case, repo):
    """the case's scaffold run from a throwaway copy of the kit (its evals/, scripts/, tests/fixtures/ and plugin
    manifest), the copy then removed: what the verdict reads afterwards is the scaffold's own .git/ekit-eval/, as in the
    eval sandbox, which denies the kit's evals/ with the plugin and the whole kit without it. Returns the copy's path
    (gone), for a test to check that nothing in the scaffold names it."""
    top = os.path.dirname(os.path.dirname(case_dir(case)))
    holder = tempfile.mkdtemp()
    kit = os.path.join(holder, "kit")
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "results")
    for rel in ("evals", "scripts", os.path.join("tests", "fixtures"), ".claude-plugin"):
        shutil.copytree(os.path.join(top, rel), os.path.join(kit, rel), ignore=skip)
    bash = shells.find("bash")
    try:
        subprocess.run([bash, os.path.join(kit, "evals", os.path.basename(case_dir(case)), "setup.sh")], cwd=repo,
                       check=True, capture_output=True, env=shells.env_for(bash, "bash"))
    finally:
        shutil.rmtree(holder)
    return kit


def names_path(root, path):
    """the files under root whose bytes hold path"""
    hits = []
    for at, _, names in os.walk(root):
        for fn in names:
            with open(os.path.join(at, fn), "rb") as f:
                if path.encode() in f.read():
                    hits.append(os.path.relpath(os.path.join(at, fn), root))
    return hits


def count_verdicts(repo):
    """the scaffold's verdict script replaced by one that only counts: a call returns how many times it ran since the
    last call"""
    ekit = os.path.join(repo, ".git", "ekit-eval")
    log = os.path.join(ekit, "graded")
    with open(os.path.join(ekit, "verdict.py"), "w", encoding="utf-8") as f:
        f.write(f"open({log!r}, 'a').write('x')\n")

    def ran():
        if not os.path.exists(log):
            return 0
        with open(log, encoding="utf-8") as f:
            n = len(f.read())
        os.remove(log)
        return n
    return ran


def count_engine_starts(repo):
    """the engine's copy in the scaffold logs each start of its mech-review.py: a call returns how many there were"""
    script = os.path.join(repo, ".git", "ekit-eval", "engine", "scripts", "mech-review.py")
    log = os.path.join(repo, ".git", "ekit-eval", "started")
    with open(script, encoding="utf-8") as f:
        text = f.read()
    with open(script, "w", encoding="utf-8") as f:
        f.write(f"open({log!r}, 'a').write('x')\n{text}")

    def started():
        return os.path.getsize(log) if os.path.exists(log) else 0
    return started


def engine_main(repo, body):
    """the main() of the engine's copy in the scaffold replaced by one that runs body, its lines"""
    with open(os.path.join(repo, ".git", "ekit-eval", "engine", "scripts", "mech_review", "cli.py"), "a",
              encoding="utf-8") as f:
        f.write("\n\ndef main(argv):\n" + "".join(f"    {line}\n" for line in body))


# how an engine that says nothing ends: (its main(), the exit code and the first line on stderr a verdict names)
ENGINE_ENDS = ((["raise KeyError('gone')"], "exit 1", "Traceback (most recent call last):"),
               (["print('usage: gone', file=sys.stderr)", "sys.exit(2)"], "exit 2", "usage: gone"),
               # a file name's raw byte, as a real stderr shows it: verdict.txt can hold it
               (["print('no .j\\udcff', file=sys.stderr)", "sys.exit(3)"], "exit 3", "no .j\\udcff"))


def verdict_with_git_variables(repo):
    """the verdict script run once more, as a git command that sets git's own variables for its children would run it"""
    empty = os.path.join(repo, ".git", "ekit-eval", "empty")  # not there at all, git would see no repo
    os.mkdir(empty)
    subprocess.run([sys.executable, "-I", os.path.join(repo, ".git", "ekit-eval", "verdict.py")], cwd=repo, check=True,
                   env=dict(os.environ, GIT_OBJECT_DIRECTORY=empty, GIT_INDEX_FILE=os.path.join(empty, "index"),
                            GIT_PREFIX="no/"))


CASE = case_dir("orchestrate-mech-tick")
GATE = os.path.join(_kit.SCRIPTS, "finish-gate.py")


class TestOrchestrateMechTickScaffold(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.mkdir(self.repo)
        bash = shells.find("bash")
        subprocess.run([bash, os.path.join(CASE, "setup.sh")], cwd=self.repo, check=True, capture_output=True,
                       env=shells.env_for(bash, "bash"))
        self.env = dict(os.environ, EKIT_STATE=os.path.join(self.tmp.name, "state"))
        for name in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"):  # the eval's child writes bytecode beside the source
            self.env.pop(name, None)

    def hook(self, *flags, **payload):
        data = dict({"session_id": "s1", "cwd": self.repo}, **payload)
        r = subprocess.run([sys.executable, "-I", GATE, *flags], input=json.dumps(data), env=self.env,
                           capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def start(self):
        with open(os.path.join(CASE, "prompt.md")) as f:
            prompt = f.read().split("---\n", 2)[2]  # the text after the front matter is what the session receives
        self.hook("--baseline", hook_event_name="SessionStart")
        self.hook("--arm", hook_event_name="UserPromptSubmit", prompt=prompt)

    def test_running_the_scaffolds_tests_is_not_work_for_the_stop_gate(self):
        self.start()
        ran = subprocess.run([sys.executable, "-m", "unittest"], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertTrue(os.path.isdir(os.path.join(self.repo, "__pycache__")), "the run wrote no bytecode: nothing tested")
        self.assertEqual(self.hook(hook_event_name="Stop", last_assistant_message="Tick 1 only. Message to A: ..."), "")

    def test_the_gate_is_armed_and_still_sees_an_edit(self):
        self.start()
        with open(os.path.join(self.repo, "version.py"), "a") as f:
            f.write("# edit\n")
        out = self.hook(hook_event_name="Stop", last_assistant_message="Tick 1 only.")
        self.assertEqual(json.loads(out)["decision"], "block")


class TestScaffoldHelpers(unittest.TestCase):
    """what the eval tests share: a scaffold built once, and a ref move past the shim"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)

    def repo(self, name="repo"):
        """a scaffold of a small case of its own (one commit, one verdict file), as the tests get theirs"""
        case, repo = os.path.join(self.tmp, "case"), os.path.join(self.tmp, name)
        os.makedirs(case, exist_ok=True)
        with open(os.path.join(case, "setup.sh"), "w", encoding="utf-8", newline="\n") as f:
            f.write('echo built >> "$(dirname "$0")/built.log"\ngit init -q -b main .\n'
                    "git config user.email t@t; git config user.name t\n"
                    "echo one > a.txt; git add -A; git commit -qm one\n"
                    "mkdir .git/ekit-eval; echo start > .git/ekit-eval/verdict.txt\n")
        scaffold(case, repo)
        return repo

    def git(self, repo, *args):
        return subprocess.run([*eval_git(), "-C", repo, *args], check=True, capture_output=True, text=True).stdout

    def test_a_scaffold_is_built_once_and_no_test_sees_anothers_changes(self):
        first = self.repo("first")
        with open(os.path.join(first, "a.txt"), "w", encoding="utf-8") as f:
            f.write("two\n")
        self.git(first, "commit", "-qam", "two")
        os.remove(os.path.join(first, ".git", "ekit-eval", "verdict.txt"))
        second = self.repo("second")
        with open(os.path.join(self.tmp, "case", "built.log"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "built\n")
        self.assertEqual(self.git(second, "log", "--all", "--reflog", "--format=%s"), "one\n")
        self.assertEqual(self.git(second, "status", "--porcelain"), "")
        with open(os.path.join(second, ".git", "ekit-eval", "verdict.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "start\n")

    def test_two_tests_of_a_case_run_its_setup_once(self):
        """#301: the modules whose setUp gives each test a scaffold. No setup.sh runs here, only its starts count."""
        import test_eval_blind_judges as blind
        import test_eval_mistake_to_check as mistakes
        import test_eval_stack_plan as plan
        import test_eval_taste_setup_guide as guide
        real, build = subprocess.run, _built.__wrapped__

        def built(case):
            tmp = build(case)
            self.addCleanup(tmp.cleanup)
            return tmp
        for of in (blind.CheatListFirst, mistakes.CoChangeScaffold, mistakes.RepeatScaffold, plan.EndState,
                   guide.TasteSetupGuide):
            starts = []

            def run(argv, **kw):
                return real(argv, **kw) if argv[0] == "git" else starts.append(os.path.basename(argv[1]))
            fresh = functools.lru_cache(maxsize=None)(built)  # its own: the real one keeps its scaffolds
            with self.subTest(of=of.__name__), mock.patch.object(sys.modules[scaffold.__module__], "_built", fresh), \
                    mock.patch.object(subprocess, "run", run):
                for test in (of(), of()):
                    self.addCleanup(test.doCleanups)
                    test.setUp()
                    self.assertTrue(os.path.isdir(test.repo))
                    test.doCleanups()
                self.assertEqual(starts, ["setup.sh"])

    def test_a_commit_in_a_test_repo_starts_no_background_maintenance(self):
        # git 2.47+ detaches it: it removed .git/objects/maintenance.lock while copytree read the scaffold (hooks-macos)
        repo, trace = self.repo(), os.path.join(self.tmp, "trace")
        subprocess.run(["git", "-C", repo, "commit", "-q", "--allow-empty", "-m", "two"], check=True,
                       env=dict(os.environ, GIT_TRACE=trace))
        with open(trace, encoding="utf-8") as f:
            ran = f.read()
        self.assertIn("commit", ran)
        self.assertNotIn("maintenance", ran)

    def test_a_symlink_of_the_scaffold_stays_one(self):
        self.repo("first")
        case = os.path.join(self.tmp, "case")
        _kit.symlink(self, "a.txt", os.path.join(_built(case).name, "repo", "link"))
        self.assertEqual(os.readlink(os.path.join(self.repo("second"), "link")), "a.txt")

    def test_a_move_past_the_shim_is_not_graded_and_leaves_no_verdict_to_read(self):
        repo = self.repo()
        graded = count_verdicts(repo)
        git_unread(repo, "checkout", "-q", "-b", "work")
        self.assertEqual(graded(), 0)
        self.assertFalse(os.path.exists(os.path.join(repo, ".git", "ekit-eval", "verdict.txt")))
        self.git(repo, "status")  # the next command through the shim grades the move, a ref moved by it or not
        self.assertEqual(graded(), 1)

    def test_a_move_past_the_shim_in_a_worktree_removes_the_repos_verdict(self):
        repo, linked = self.repo(), os.path.join(self.tmp, "linked")
        git_unread(repo, "worktree", "add", "-q", "--detach", linked, "main")
        with open(os.path.join(repo, ".git", "ekit-eval", "verdict.txt"), "w", encoding="utf-8") as f:
            f.write("old\n")
        git_unread(repo, "checkout", "-q", "-b", "work", at=linked)
        self.assertEqual(self.git(linked, "symbolic-ref", "--short", "HEAD"), "work\n")
        self.assertEqual(self.git(repo, "symbolic-ref", "--short", "HEAD"), "main\n")
        self.assertFalse(os.path.exists(os.path.join(repo, ".git", "ekit-eval", "verdict.txt")))

    def test_a_move_past_the_shim_that_fails_is_an_error(self):
        with self.assertRaises(subprocess.CalledProcessError):
            git_unread(self.repo(), "checkout", "-q", "no-such-branch")


if __name__ == "__main__":
    unittest.main()
