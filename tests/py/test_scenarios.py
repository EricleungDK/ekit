import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts import scenarios
from _kit import symlink  # a skip naming the refusal where the OS will not make links

RUN_FILES = ("run.py", "run.sh", "run.ps1")  # #59: the formats a scenario may be written in


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args], check=True,
                       capture_output=True, text=True)
    return r.stdout.strip()


def write(repo, name, text, age=0):
    """age (seconds): an old mtime, so git trusts its index entry for the file and does not read it again"""
    path = os.path.join(repo, name)
    with open(path, "w") as f:
        f.write(text)
    if age:
        os.utime(path, (time.time() - age, time.time() - age))


@contextlib.contextmanager
def fd_output():
    """What this process and its children write to stdout and stderr, at the file descriptor level."""
    with tempfile.TemporaryFile() as f:
        saved = os.dup(1), os.dup(2)
        os.dup2(f.fileno(), 1)
        os.dup2(f.fileno(), 2)
        box = []
        try:
            yield box
        finally:
            for fd, old in zip((1, 2), saved):
                os.dup2(old, fd)
                os.close(old)
            f.seek(0)
            box.append(f.read().decode())


def backed(result):
    """(exit code, what check said after its first line) of a green check, whose first line names the recorded full
    pass that backs it (#141); a result that is not one is returned as it is, to fail the comparison."""
    code, out = result
    first, _, rest = out.partition("\n")
    return (code, rest) if first.startswith("fresh PASS: ") else result


class TreeHashCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.realpath(self.tmp.name)
        git(self.repo, "init", "-q")
        write(self.repo, "a.txt", "one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def hash(self):
        return scenarios.tree_hash(self.repo)


class TestTreeHash(TreeHashCase):
    def test_a_clean_tree_hashes_to_heads_tree(self):
        self.assertEqual(self.hash(), git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_committing_the_same_files_keeps_the_hash(self):
        write(self.repo, "a.txt", "two\n")
        write(self.repo, "new.txt", "n\n")
        dirty = self.hash()
        git(self.repo, "add", "-A")
        self.assertEqual(self.hash(), dirty)
        git(self.repo, "commit", "-q", "-m", "work")
        self.assertEqual(self.hash(), dirty)
        self.assertEqual(dirty, git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_unchanged_files_beside_a_changed_one_hash_from_the_repos_own_objects(self):
        os.makedirs(os.path.join(self.repo, "pkg", "sub"))
        write(self.repo, "pkg/keep.txt", "keep\n", age=7200)  # old: its blob is looked up, not written again
        write(self.repo, "pkg/sub/deep.txt", "deep\n", age=7200)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "more")
        write(self.repo, "pkg/sub/deep.txt", "deeper\n")
        dirty = self.hash()
        self.assertRegex(dirty, r"^[0-9a-f]{40}$")
        git(self.repo, "commit", "-q", "-am", "work")
        self.assertEqual(dirty, git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_a_linked_worktree_hashes_its_own_files(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        wt = os.path.join(os.path.realpath(holder.name), "wt")
        git(self.repo, "worktree", "add", "-q", "--detach", wt, "HEAD")
        self.assertEqual(scenarios.tree_hash(wt), git(wt, "rev-parse", "HEAD^{tree}"))
        write(wt, "a.txt", "changed in the worktree\n")
        changed = scenarios.tree_hash(wt)
        self.assertNotEqual(changed, self.hash())
        git(wt, "commit", "-q", "-am", "in worktree")
        self.assertEqual(changed, git(wt, "rev-parse", "HEAD^{tree}"))
        self.assertEqual(self.hash(), git(self.repo, "rev-parse", "HEAD^{tree}"))  # the main checkout is untouched

    def test_a_subdirectory_of_the_repo_hashes_the_whole_tree(self):
        os.makedirs(os.path.join(self.repo, "pkg"))
        write(self.repo, "pkg/keep.txt", "keep\n", age=7200)
        write(self.repo, "pkg/edit.txt", "one\n", age=7200)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "more")
        write(self.repo, "pkg/edit.txt", "two\n")
        self.assertEqual(scenarios.tree_hash(os.path.join(self.repo, "pkg")), self.hash())

    def test_nothing_is_left_in_the_temp_dir(self):
        with tempfile.TemporaryDirectory() as private, mock.patch.object(tempfile, "tempdir", private):
            self.hash()
            self.assertEqual(os.listdir(private), [])

    def test_a_sparse_entry_absent_from_the_worktree_stays_in_the_hash(self):
        write(self.repo, "sparse.txt", "not checked out\n", age=7200)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "sparse")
        git(self.repo, "update-index", "--skip-worktree", "sparse.txt")
        os.remove(os.path.join(self.repo, "sparse.txt"))
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.hash(), git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_objects_reached_through_the_callers_alternates_are_still_reached(self):
        with tempfile.TemporaryDirectory() as d:
            dst = os.path.join(os.path.realpath(d), "dst")
            git(self.repo, "clone", "-q", "--shared", self.repo, dst)
            alternates = os.path.join(dst, ".git", "objects", "info", "alternates")
            with open(alternates) as f:
                borrowed = f.read().strip()
            os.remove(alternates)
            with mock.patch.dict(os.environ, {"GIT_ALTERNATE_OBJECT_DIRECTORIES": borrowed}):
                old = time.time() - 7200
                os.utime(os.path.join(dst, "a.txt"), (old, old))
                git(dst, "update-index", "--refresh")
                self.assertEqual(scenarios.tree_hash(dst), git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_the_callers_git_environment_reaches_the_hash(self):
        clean = self.hash()
        write(self.repo, "scratch.tmp", "ignored by the user's own excludes file\n")
        with tempfile.NamedTemporaryFile("w", suffix=".ignore") as f:
            f.write("*.tmp\n")
            f.flush()
            env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile", "GIT_CONFIG_VALUE_0": f.name}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(self.hash(), clean)
        self.assertNotEqual(self.hash(), clean)

    def test_git_warnings_do_not_leak_into_the_runners_output(self):
        inner = os.path.join(self.repo, "inner")
        os.mkdir(inner)
        git(inner, "init", "-q")
        git(inner, "commit", "-q", "--allow-empty", "-m", "embedded repo: git add warns about it")
        with fd_output() as out:
            got = self.hash()
        self.assertRegex(got, r"^[0-9a-f]{40}$")
        self.assertEqual(out[0], "")

    def test_a_tree_git_cannot_write_is_exit_3_with_gits_reason_on_stderr(self):
        real = subprocess.run

        def run(argv, **kw):
            if "write-tree" in argv:
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal: git-write-tree: error building trees \xff\n")
            return real(argv, **kw)

        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(scenarios.subprocess, "run", run), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            self.hash()
        self.assertEqual(stop.exception.code, 3)
        self.assertEqual(err.getvalue(), "cannot hash the working tree: fatal: git-write-tree: error building trees \ufffd\n")
        self.assertEqual(out.getvalue(), "")

    def test_a_git_add_that_dies_is_exit_3_not_a_clean_hash(self):
        real = subprocess.run

        def run(argv, **kw):
            if "add" in argv:
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal: add died\n")
            return real(argv, **kw)

        err = io.StringIO()
        with mock.patch.object(scenarios.subprocess, "run", run), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stop:
            self.hash()
        self.assertEqual((stop.exception.code, err.getvalue()), (3, "cannot hash the working tree: fatal: add died\n"))

    def test_a_repo_with_no_commit_inside_is_left_out_and_the_other_files_count(self):
        """git cannot add it, for any user, root too: a file no one but its owner may read would not stop root"""
        write(self.repo, "z.txt", "after it\n")
        without = self.hash()
        git(self.repo, "init", "-q", "unborn")
        self.assertEqual(self.hash(), without)

    def test_a_git_killed_by_a_signal_is_exit_3_at_each_step(self):
        real = subprocess.run
        write(self.repo, "m.pyc", "b\n")  # so that update-index runs too
        for step in ("-o", "add", "-s", "update-index", "write-tree"):
            def run(argv, **kw):
                return subprocess.CompletedProcess(argv, -9, b"", b"") if step in argv else real(argv, **kw)

            with self.subTest(step), mock.patch.object(scenarios.subprocess, "run", run), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                self.hash()
            self.assertEqual(stop.exception.code, 3)

    def test_the_callers_pathspec_settings_do_not_hide_a_new_file(self):
        clean = self.hash()
        write(self.repo, "stray.txt", "x\n")
        for var in ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"):
            with self.subTest(var), mock.patch.dict(os.environ, {var: "1"}):
                self.assertNotEqual(self.hash(), clean)

    def test_untracked_python_bytecode_does_not_count(self):
        clean = self.hash()
        os.makedirs(os.path.join(self.repo, "pkg", "__pycache__"))
        write(self.repo, "pkg/__pycache__/m.cpython-312.pyc", "b\n")
        write(self.repo, "top.pyc", "b\n")
        write(self.repo, "pkg/old.pyo", "b\n")
        self.assertEqual(self.hash(), clean)
        self.assertEqual(scenarios.tree_hash(os.path.join(self.repo, "pkg")), clean)  # from a subdirectory too

    def test_a_tracked_bytecode_file_still_counts(self):
        write(self.repo, "t.pyc", "one\n", age=7200)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "tracked bytecode")
        clean = self.hash()
        write(self.repo, "t.pyc", "two\n")
        edited = self.hash()
        os.remove(os.path.join(self.repo, "t.pyc"))
        self.assertEqual(len({clean, edited, self.hash()}), 3)

    def test_a_file_that_is_not_bytecode_under_pycache_still_counts(self):
        clean = self.hash()
        os.makedirs(os.path.join(self.repo, "p", "__pycache__"))
        write(self.repo, "p/__pycache__/notes.txt", "x\n")
        self.assertNotEqual(self.hash(), clean)

    def test_a_tracked_edit_and_an_untracked_file_each_change_the_hash(self):
        clean = self.hash()
        write(self.repo, "a.txt", "two\n")
        edited = self.hash()
        self.assertNotEqual(edited, clean)
        write(self.repo, "new.txt", "n\n")
        self.assertNotEqual(self.hash(), edited)

    def test_a_same_size_edit_in_the_second_the_index_was_written_changes_the_hash(self):
        """Racy git: the edit keeps the size and the mtime second git recorded, and the index was written in that same
        second, so only re-reading the file shows it. git status re-reads it; the hash must too. The times are set,
        not waited for: the unit test cannot hit the second boundary by chance."""
        git(self.repo, "config", "core.trustctime", "false")  # a ctime cannot be set; this keeps it out of the compare
        t0, a = 1_700_000_000, os.path.join(self.repo, "a.txt")
        os.utime(a, (t0, t0))
        git(self.repo, "add", "-A")  # the entry now records mtime t0
        clean = self.hash()
        write(self.repo, "a.txt", "two\n")  # same size as "one\n"
        os.utime(a, (t0, t0))
        os.utime(os.path.join(self.repo, ".git", "index"), (t0, t0))  # the index was written in that second too
        edited = self.hash()  # before git status, which would rewrite the index and mark the entry for a re-read
        self.assertNotEqual(edited, clean)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "M a.txt")

    def test_an_ignored_file_does_not_count(self):
        write(self.repo, ".gitignore", "*.log\n")
        before = self.hash()
        write(self.repo, "debug.log", "noise\n")
        self.assertEqual(self.hash(), before)

    def test_hashing_writes_nothing_into_the_repo(self):
        write(self.repo, "new.txt", "n\n")
        before = (git(self.repo, "count-objects", "-v"), git(self.repo, "status", "--porcelain"))
        self.hash()
        self.assertEqual((git(self.repo, "count-objects", "-v"), git(self.repo, "status", "--porcelain")), before)

    def test_a_file_that_is_not_utf8_is_hashed(self):
        with open(os.path.join(self.repo, "latin.txt"), "wb") as f:
            f.write(b"caf\xe9\n")
        one = self.hash()
        with open(os.path.join(self.repo, "latin.txt"), "wb") as f:
            f.write(b"caf\xe9 two\n")
        self.assertRegex(one, r"^[0-9a-f]{40}$")
        self.assertNotEqual(self.hash(), one)

    def test_a_fresh_repo_with_no_commit_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q")
            write(d, "f", "x\n")
            self.assertRegex(scenarios.tree_hash(d), r"^[0-9a-f]{40}$")

    def test_outside_a_git_repo_the_hash_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(scenarios.tree_hash(d), "")

    def test_repo_state_is_head_and_the_tree_hash(self):
        self.assertEqual(scenarios.repo_state(self.repo), (git(self.repo, "rev-parse", "HEAD"), self.hash()))

    def test_an_empty_commit_changes_the_repo_state_but_not_the_hash(self):
        before = scenarios.repo_state(self.repo)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "by a scenario")
        after = scenarios.repo_state(self.repo)
        self.assertEqual(after[1], before[1])
        self.assertNotEqual(after[0], before[0])


class TestTreeHashInnerWorktrees(TreeHashCase):
    """#327: a worktree of the repo inside the checkout is no file of the checkout, wherever it sits and whatever is
    committed in it. Another repo in there counts, as `git add -A` records it."""

    def linked(self, name, repo=None):
        """a linked worktree at `name` in the checkout, or in `repo`"""
        wt = os.path.join(repo or self.repo, name)
        git(repo or self.repo, "worktree", "add", "-q", "--detach", wt, "HEAD")
        return wt

    def commit_in(self, repo):
        git(repo, "commit", "-q", "--allow-empty", "-m", "a helper's commit")

    def added(self):
        """what git itself writes for the files as they are, everything in the checkout added"""
        git(self.repo, "add", "-A")
        return git(self.repo, "write-tree")

    def test_a_worktree_in_any_folder_never_changes_the_hash(self):
        alone = self.hash()
        for name in (".claude/worktrees/w", "top", "with a space/w 1", "caf\u00e9/\u6a39", "a\ttab"):
            with self.subTest(name):
                wt = self.linked(name)
                self.assertEqual(self.hash(), alone)
                write(wt, "a.txt", "the helper's\n")
                git(wt, "commit", "-q", "-am", "work")
                self.assertEqual(self.hash(), alone)
                git(self.repo, "worktree", "remove", "--force", wt)
                self.assertEqual(self.hash(), alone)

    def test_a_file_of_the_checkout_beside_a_worktree_still_counts(self):
        alone = self.hash()
        self.linked("trees/w")
        write(self.repo, "trees/notes.txt", "n\n")
        with_notes = self.hash()
        self.assertNotEqual(with_notes, alone)
        write(self.repo, "a.txt", "two\n")
        self.assertNotIn(self.hash(), (with_notes, alone))

    def test_a_worktree_that_was_staged_with_the_files_does_not_count(self):
        alone = self.hash()
        wt = self.linked("w")
        self.assertNotEqual(self.added(), alone)  # `git add -A` put it in the index
        self.assertEqual(self.hash(), alone)
        self.commit_in(wt)
        self.assertEqual(self.hash(), alone)

    def test_a_worktree_hashes_its_own_files_without_the_worktrees_in_it(self):
        wt = self.linked("w")
        write(wt, "a.txt", "changed in the worktree\n")
        git(wt, "commit", "-q", "-am", "in worktree")
        own = git(wt, "rev-parse", "HEAD^{tree}")
        self.assertEqual(scenarios.tree_hash(wt), own)
        self.commit_in(self.linked("deeper/v", repo=wt))
        self.assertEqual(scenarios.tree_hash(wt), own)
        self.assertEqual(self.hash(), git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_plain_files_where_a_deleted_worktree_was_count(self):
        alone = self.hash()
        wt = self.linked("w")
        shutil.rmtree(wt)  # not `git worktree remove`: git still lists it
        self.assertEqual(self.hash(), alone)
        os.mkdir(wt)
        write(self.repo, "w/mine.txt", "m\n")
        self.assertNotEqual(self.hash(), alone)
        self.assertEqual(self.hash(), self.added())

    def test_a_worktree_whose_git_file_names_a_relative_path_does_not_count(self):
        alone = self.hash()
        write(self.linked("sub/w"), ".git", "gitdir: ../../.git/worktrees/w\n")
        self.assertEqual(self.hash(), alone)

    def test_through_a_symlink_to_the_checkout_the_hash_is_the_same(self):
        alone = self.hash()
        self.linked("w")
        with tempfile.TemporaryDirectory() as d:
            link = os.path.join(d, "link")
            symlink(self, self.repo, link)
            self.assertEqual(scenarios.tree_hash(link), alone)
            self.linked("by link", repo=link)
            self.assertEqual((scenarios.tree_hash(link), self.hash()), (alone, alone))

    def test_a_clone_inside_the_checkout_counts_beside_a_worktree(self):
        clone = os.path.join(self.repo, "clone")
        git(self.repo, "clone", "-q", self.repo, clone)
        cloned = self.hash()
        self.assertEqual(cloned, self.added())
        self.linked("w")
        self.assertEqual(self.hash(), cloned)
        self.commit_in(clone)
        self.assertNotEqual(self.hash(), cloned)

    def test_a_worktree_of_another_repo_inside_the_checkout_counts(self):
        with tempfile.TemporaryDirectory() as d:
            other = os.path.join(os.path.realpath(d), "other")
            git(self.repo, "clone", "-q", self.repo, other)
            git(other, "worktree", "add", "-q", "--detach", os.path.join(self.repo, "theirs"))
            self.assertEqual(self.hash(), self.added())
            self.assertNotEqual(self.hash(), git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_a_submodule_counts_beside_a_worktree(self):
        with tempfile.TemporaryDirectory() as d:
            other = os.path.join(os.path.realpath(d), "other")
            git(self.repo, "clone", "-q", self.repo, other)
            git(self.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", other, "sub")
            git(self.repo, "commit", "-q", "-m", "a submodule")
            clean = self.hash()
            self.assertEqual(clean, git(self.repo, "rev-parse", "HEAD^{tree}"))
            self.linked("w")
            self.assertEqual(self.hash(), clean)
            self.commit_in(os.path.join(self.repo, "sub"))
            self.assertNotEqual(self.hash(), clean)

    def test_an_index_git_cannot_list_is_exit_3_with_gits_reason(self):
        real = subprocess.run

        def run(argv, **kw):
            if "-s" in argv:
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal: list died\n")
            return real(argv, **kw)

        err = io.StringIO()
        with mock.patch.object(scenarios.subprocess, "run", run), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stop:
            self.hash()
        self.assertEqual((stop.exception.code, err.getvalue()), (3, "cannot hash the working tree: fatal: list died\n"))


class TestFind(unittest.TestCase):
    def test_scenarios_are_the_dirs_with_a_run_sh_parents_first_and_never_inside_fixtures(self):
        with tempfile.TemporaryDirectory() as repo:
            for d in ("a", "a/b", "a-x", "a/fixtures/sample-app", "notes"):
                os.makedirs(os.path.join(repo, ".ekit", "scenarios", d))
            for d in ("a", "a/b", "a-x", "a/fixtures/sample-app"):
                write(repo, f".ekit/scenarios/{d}/run.sh", "exit 0\n")
            write(repo, ".ekit/scenarios/notes/readme.txt", "not a scenario\n")
            self.assertEqual(scenarios.find(repo), ["a", "a/b", "a-x"])


    def test_a_run_py_or_a_run_ps1_makes_a_scenario_too_and_another_python_file_does_not(self):
        with tempfile.TemporaryDirectory() as repo:
            for d, f in (("py", "run.py"), ("ps", "run.ps1"), ("sh", "run.sh"), ("helper", "drive.py"),
                         ("py/fixtures/app", "run.py")):
                os.makedirs(os.path.join(repo, ".ekit", "scenarios", d))
                write(repo, f".ekit/scenarios/{d}/{f}", "\n")
            self.assertEqual(scenarios.find(repo), ["ps", "py", "sh"])

    def test_no_scenarios_names_every_run_file_in_the_layout(self):
        with tempfile.TemporaryDirectory() as repo:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(scenarios.cmd_run(repo), 2)
        self.assertEqual(out.getvalue(),
                         "no scenarios found. expected layout: .ekit/scenarios/<slug>/SCENARIO.md + run.sh, run.py or "
                         "run.ps1 (one of them)\n")


class TestRun(unittest.TestCase):
    """cmd_run in-process: one scenario in a repo, results under EKIT_STATE."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        self.state = os.path.join(os.path.realpath(self.tmp.name), "state")
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", "one"))
        git(self.repo, "init", "-q")
        write(self.repo, ".ekit/scenarios/one/SCENARIO.md", "- story: s\n")
        p = mock.patch.dict(os.environ, {"EKIT_STATE": self.state})
        p.start()
        self.addCleanup(p.stop)

    def run_all(self, script, run_file="run.sh"):
        write(self.repo, f".ekit/scenarios/one/{run_file}", script)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenario")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            failed = scenarios.cmd_run(self.repo)
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            return failed, out.getvalue(), json.load(f)

    def test_a_pass_is_recorded_for_the_tree_that_was_run(self):
        failed, out, doc = self.run_all("exit 0\n")
        self.assertIs(failed, False)
        self.assertEqual(out, "PASS one\nPASS: 1/1 scenarios\n")
        self.assertEqual((doc["verdict"], doc["tree"]), ("PASS", scenarios.tree_hash(self.repo)))

    def test_a_run_py_scenario_passes_and_fails_as_a_run_sh_one_does(self):
        failed, out, doc = self.run_all("import sys\nprint('hi')\nsys.exit(0)\n", "run.py")
        self.assertEqual((failed, out, doc["verdict"]), (False, "PASS one\nPASS: 1/1 scenarios\n", "PASS"))
        failed, out, doc = self.run_all("import sys\nprint('oops', file=sys.stderr)\nsys.exit(3)\n", "run.py")
        self.assertEqual((failed, out, doc["verdict"]), (True, "FAIL one: exit 3\nFAIL: 0/1 scenarios\n", "FAIL"))
        self.assertEqual(doc["scenarios"][0]["exit"], 3)

    def test_run_py_runs_with_the_python_running_the_runner_and_the_scenario_env(self):
        self.run_all("import json, os, sys\n"
                     "keys = ('EKIT_REPO', 'EKIT_SCENARIO_DIR', 'EKIT_PARENT_DIR', 'PYTHONDONTWRITEBYTECODE')\n"
                     "json.dump([sys.executable, os.getcwd()] + [os.environ[k] for k in keys],\n"
                     "          open(os.path.join(os.environ['EKIT_STATE'], 'seen.json'), 'w'))\n", "run.py")
        with open(os.path.join(self.state, "seen.json")) as f:
            exe, cwd, repo, d, parent, nobytecode = json.load(f)
        self.assertEqual((os.path.abspath(exe), repo, d, parent, nobytecode),  # abspath: the same file, `..` or not
                         (os.path.abspath(sys.executable), self.repo, os.path.join(self.repo, ".ekit", "scenarios", "one"), "", "1"))
        self.assertFalse(os.path.realpath(cwd).startswith(self.repo))

    def test_results_json_names_the_tree_the_repo_and_what_the_run_was_filtered_to(self):
        _, _, doc = self.main("exit 0\n")
        tree = scenarios.tree_hash(self.repo)
        self.assertEqual((doc["verdict"], doc["tree"], doc["repo"], doc["filter"], [r["id"] for r in doc["scenarios"]]),
                         ("PASS", tree, self.repo, None, ["one"]))
        _, _, doc = self.main("exit 0\n", "one")
        self.assertEqual((doc["verdict"], doc["tree"], doc["repo"], doc["filter"]), ("PASS", tree, self.repo, "one"))

    def test_a_run_clears_old_transcripts_of_other_trees_and_keeps_its_own(self):
        write(self.repo, ".ekit/scenarios/one/run.sh", "exit 0\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenario")
        other = os.path.join(scenarios.outdir(self.repo), "0" * 40)
        os.makedirs(other)
        # a clock a month ahead: every transcript dir is past the keep window, this run's own included
        ahead = time.time() + 30 * 86400
        with mock.patch.object(scenarios.time, "time", lambda: ahead), contextlib.redirect_stdout(io.StringIO()):
            scenarios.cmd_run(self.repo)
        tree = scenarios.tree_hash(self.repo)
        self.assertFalse(os.path.exists(other))
        self.assertEqual(os.listdir(os.path.join(scenarios.outdir(self.repo), tree)), ["one.log"])

    def test_a_child_run_alone_still_gets_its_parents_dir(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", "one", "kid"))
        write(self.repo, ".ekit/scenarios/one/run.sh", "exit 0\n")
        write(self.repo, ".ekit/scenarios/one/kid/SCENARIO.md", "- story: s\n")
        write(self.repo, ".ekit/scenarios/one/kid/run.sh", 'printf %s "$EKIT_PARENT_DIR" > "$EKIT_STATE/parent"\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenarios")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            scenarios.cmd_run(self.repo, "one/kid")
        self.assertEqual(out.getvalue(), "PASS one/kid\nPASS: 1/1 scenarios\n")
        with open(os.path.join(self.state, "parent")) as f:
            self.assertEqual(f.read(), os.path.join(self.repo, ".ekit", "scenarios", "one"))

    def test_a_file_saved_to_the_artifact_dir_is_kept_beside_the_transcript_and_listed(self):
        failed, _, doc = self.run_all('mkdir -p "$EKIT_ARTIFACT_DIR/shots"; echo png > "$EKIT_ARTIFACT_DIR/shots/home.png"\n')
        art = os.path.join(scenarios.outdir(self.repo), scenarios.tree_hash(self.repo), "one")
        self.assertIs(failed, False)
        self.assertEqual(doc["scenarios"][0]["artifacts"], [os.path.join(art, "shots", "home.png")])
        with open(os.path.join(art, "shots", "home.png")) as f:
            self.assertEqual(f.read(), "png\n")

    def test_a_failing_scenario_keeps_its_artifacts(self):
        failed, _, doc = self.run_all('echo png > "$EKIT_ARTIFACT_DIR/broken.png"; exit 1\n')
        art = os.path.join(scenarios.outdir(self.repo), scenarios.tree_hash(self.repo), "one")
        self.assertIs(failed, True)
        self.assertEqual(doc["scenarios"][0]["artifacts"], [os.path.join(art, "broken.png")])

    def test_artifacts_are_listed_in_the_order_of_their_paths(self):
        _, _, doc = self.run_all('mkdir "$EKIT_ARTIFACT_DIR/a"; touch "$EKIT_ARTIFACT_DIR/z" "$EKIT_ARTIFACT_DIR/a/b"\n')
        self.assertEqual([p.split("/one/")[1] for p in doc["scenarios"][0]["artifacts"]], ["a/b", "z"])

    def test_a_rerun_on_the_same_tree_lists_only_its_own_artifacts(self):
        write(self.repo, ".ekit/scenarios/one/run.sh",
              'if [ -e "$EKIT_STATE/second" ]; then echo b > "$EKIT_ARTIFACT_DIR/b.png"; '
              'else echo a > "$EKIT_ARTIFACT_DIR/a.png"; touch "$EKIT_STATE/second"; fi\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenario")
        with contextlib.redirect_stdout(io.StringIO()):
            scenarios.cmd_run(self.repo)
            scenarios.cmd_run(self.repo)
        art = os.path.join(scenarios.outdir(self.repo), scenarios.tree_hash(self.repo), "one")
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            self.assertEqual(json.load(f)["scenarios"][0]["artifacts"], [os.path.join(art, "b.png")])
        self.assertEqual(os.listdir(art), ["b.png"])

    def test_a_child_scenarios_artifacts_sit_beside_its_own_transcript(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", "one", "kid"))
        write(self.repo, ".ekit/scenarios/one/run.sh", "exit 0\n")
        write(self.repo, ".ekit/scenarios/one/kid/SCENARIO.md", "- story: s\n")
        write(self.repo, ".ekit/scenarios/one/kid/run.sh", 'echo png > "$EKIT_ARTIFACT_DIR/kid.png"\n')
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenarios")
        with contextlib.redirect_stdout(io.StringIO()):
            scenarios.cmd_run(self.repo)
        tdir = os.path.join(scenarios.outdir(self.repo), scenarios.tree_hash(self.repo))
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            kid = json.load(f)["scenarios"][1]
        self.assertEqual((kid["transcript"], kid["artifacts"]),
                         (os.path.join(tdir, "one__kid.log"), [os.path.join(tdir, "one__kid", "kid.png")]))

    def test_run_sh_gets_its_own_scenario_dir(self):
        self.run_all('printf %s "$EKIT_SCENARIO_DIR" > "$EKIT_STATE/dir"\n')
        with open(os.path.join(self.state, "dir")) as f:
            self.assertEqual(f.read(), os.path.join(self.repo, ".ekit", "scenarios", "one"))

    def test_a_scenario_that_removes_its_artifact_dir_still_passes(self):
        failed, out, doc = self.run_all('rmdir "$EKIT_ARTIFACT_DIR"\n')
        self.assertEqual((failed, out), (False, "PASS one\nPASS: 1/1 scenarios\n"))
        self.assertNotIn("artifacts", doc["scenarios"][0])

    def test_a_scenario_that_saves_nothing_has_no_artifacts_entry(self):
        _, _, doc = self.run_all("exit 0\n")
        self.assertNotIn("artifacts", doc["scenarios"][0])

    def test_a_scenario_that_commits_in_the_repo_fails_the_run(self):
        failed, out, doc = self.run_all('git -C "$EKIT_REPO" -c user.email=t@t -c user.name=t commit -q --allow-empty -m x\n')
        self.assertIs(failed, True)
        self.assertEqual(doc["verdict"], "FAIL")
        self.assertEqual(doc["reason"], "scenarios modified the repo: run in the temp cwd")
        self.assertIn("FAIL: scenarios modified the repo: run in the temp cwd\n", out)

    def main(self, script, *args, run_file="run.sh"):
        """the runner's entry, in-process: (exit code, stdout, results.json)"""
        write(self.repo, f".ekit/scenarios/one/{run_file}", script)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "scenario")  # a rerun of the same script: same tree
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, "run", *args])
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            return int(e.exception.code or 0), out.getvalue(), json.load(f)

    def test_python_bytecode_left_in_the_repo_is_not_a_repo_change(self):
        # the repo has no .gitignore: bytecode is untracked like any file, yet it is the interpreter's, not the scenario's
        code, out, doc = self.main('mkdir -p "$EKIT_REPO/pkg/__pycache__"\n'
                                   'echo b > "$EKIT_REPO/pkg/__pycache__/m.cpython-312.pyc"; echo b > "$EKIT_REPO/m.pyc"\n')
        self.assertEqual((code, out, doc["verdict"]), (0, "PASS one\nPASS: 1/1 scenarios\n", "PASS"))

    def test_a_real_untracked_file_beside_bytecode_still_fails_the_run(self):
        code, out, doc = self.main('mkdir -p "$EKIT_REPO/__pycache__"; echo b > "$EKIT_REPO/__pycache__/m.pyc"\n'
                                   'echo x > "$EKIT_REPO/stray.txt"\n')
        self.assertEqual((code, doc["reason"]), (1, "scenarios modified the repo: run in the temp cwd"))

    def test_scenarios_run_with_bytecode_writes_off(self):
        with mock.patch.dict(os.environ, {"PYTHONDONTWRITEBYTECODE": ""}):
            code, out, _ = self.main('[ "$PYTHONDONTWRITEBYTECODE" = 1 ] || { echo "bytecode on" >&2; exit 1; }\n')
        self.assertEqual((code, out), (0, "PASS one\nPASS: 1/1 scenarios\n"))

    def test_a_failed_transcript_stays_until_the_same_scenario_fails_again(self):
        # fails on the 1st and 3rd run, passes on the 2nd: a pass on the same tree rewrites one.log, not the failure kept
        script = ('n=$(cat "$EKIT_STATE/n" 2>/dev/null || echo 0); n=$((n + 1)); echo $n > "$EKIT_STATE/n"\n'
                  'echo "run $n"; [ $n = 2 ]\n')
        self.main(script)
        code, _, doc = self.main(script)
        self.assertEqual((code, doc["verdict"]), (0, "PASS"))
        kept = os.path.join(scenarios.outdir(self.repo), "failed", "one.log")
        with open(kept) as f:
            self.assertIn("--- stdout ---\nrun 1\n", f.read())
        code, _, doc = self.main(script)
        self.assertEqual((code, doc["scenarios"][0]["failed_transcript"]), (1, kept))
        with open(kept) as f:
            text = f.read()
        self.assertIn("--- stdout ---\nrun 3\n", text)
        self.assertNotIn("run 1\n", text)

    def test_kept_failures_of_a_child_and_a_look_alike_id_do_not_overwrite_each_other(self):
        for d, word in (("one/b", "child"), ("one__b", "look-alike")):
            os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", d))
            write(self.repo, f".ekit/scenarios/{d}/SCENARIO.md", "- story: s\n")
            write(self.repo, f".ekit/scenarios/{d}/run.sh", f"echo {word}; exit 1\n")
        _, _, doc = self.main("exit 0\n")
        kept = {r["id"]: r["failed_transcript"] for r in doc["scenarios"] if r.get("reason")}
        self.assertEqual(sorted(kept), ["one/b", "one__b"])
        self.assertNotEqual(kept["one/b"], kept["one__b"])
        for sid, word in (("one/b", "child"), ("one__b", "look-alike")):
            with open(kept[sid]) as f:
                self.assertIn(f"--- stdout ---\n{word}\n", f.read())

    def test_a_run_failed_only_by_a_repo_change_keeps_a_note_naming_the_change(self):
        code, _, doc = self.main('echo x > "$EKIT_REPO/stray.txt"\n')
        self.assertEqual((code, doc["scenarios"][0].get("reason")), (1, None))
        note = doc["failed_transcript"]
        self.assertEqual(os.path.dirname(note), os.path.join(scenarios.outdir(self.repo), "failed"))
        with open(note) as f:
            self.assertIn("?? stray.txt\n", f.read())

    def add_exits(self, rc):
        """git add, faked at the subprocess boundary, exits rc; every other git call is real"""
        real = subprocess.run

        def run(argv, **kw):
            if argv[3:5] == ["add", "-A"]:
                return subprocess.CompletedProcess(argv, rc, b"", b"error: unable to index file 'x'\n")
            return real(argv, **kw)
        return mock.patch.object(scenarios.subprocess, "run", run)

    def test_a_git_add_that_skipped_a_file_still_hashes_and_passes(self):
        with self.add_exits(1):
            code, out, doc = self.main("exit 0\n")
        self.assertEqual((code, out, doc["verdict"]), (0, "PASS one\nPASS: 1/1 scenarios\n", "PASS"))

    def test_a_git_add_that_dies_with_exit_2_or_128_cannot_hash(self):
        write(self.repo, ".ekit/scenarios/one/run.sh", "exit 0\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "scenario")
        for rc in (2, 128):
            err = io.StringIO()
            with self.subTest(rc), self.add_exits(rc), contextlib.redirect_stderr(err), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as e:
                scenarios.main(["--repo", self.repo, "run"])
            self.assertEqual((e.exception.code, err.getvalue()),
                             (3, "cannot hash the working tree: error: unable to index file 'x'\n"))

    def test_a_failed_transcript_holds_stdout_stderr_and_the_exit_code(self):
        _, _, doc = self.main("echo out; echo err >&2; exit 1\n")
        r = doc["scenarios"][0]
        for path in (r["transcript"], r["failed_transcript"]):
            with open(path, "rb") as f:
                self.assertTrue(f.read().endswith(b"\n--- stdout ---\nout\n\n--- stderr ---\nerr\n\n--- exit: 1 ---\n"))

    def test_a_timed_out_transcript_says_timeout(self):
        with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "1"}), _kit.early_limits():
            code, _, doc = self.main('echo out; echo err >&2; : > "$STANDS_STILL"; sleep 30\n')
        r = doc["scenarios"][0]
        self.assertEqual((code, r["reason"]), (1, "timeout after 1s"))
        with open(r["failed_transcript"], "rb") as f:
            self.assertTrue(f.read().endswith(b"\n--- stdout ---\nout\n\n--- stderr ---\nerr\n\n--- exit: timeout ---\n"))

    def test_a_timeout_stops_the_scenarios_children_too(self):
        """the whole process tree goes, not only bash: a child left behind would hold the run's pipes open"""
        mark = os.path.join(os.path.realpath(self.tmp.name), "late")
        with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "1"}), _kit.early_limits() as early:
            t0 = time.time()
            code, out, doc = self.main(f"(sleep 4; echo x > '{mark.replace(os.sep, '/')}') &\n"
                                       f"echo $! > '{mark.replace(os.sep, '/')}.pid'\n"
                                       ': > "$STANDS_STILL"; sleep 30\n')
        self.assertEqual((code, doc["scenarios"][0]["reason"]), (1, "timeout after 1s"))
        self.assertLess(time.time() - t0 + sum(early.cut), 20)
        self.assertLess(sum(early.cut), 4)  # with a longer limit the child would have left its file
        self.assertEqual(_kit.left_running(mark + ".pid"), [])
        self.assertFalse(os.path.exists(mark))

    def test_what_a_timed_out_scenario_printed_stays_even_when_a_child_escapes_the_stop(self):
        """a child the stop does not reach keeps the scenario's output open: the transcript still holds what the
        scenario printed, and the run does not wait for that child"""
        escaped = []

        def stop_nothing(p):
            escaped.append(p)  # as if the tree kill missed it

        spawn = _kit.short_waits(scenarios.shells.spawn, asked := [])
        with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "1"}), _kit.early_limits(), \
                mock.patch.object(scenarios.shells, "spawn", spawn), \
                mock.patch.object(scenarios.shells, "kill_tree", side_effect=stop_nothing):
            t0 = time.time()
            code, _, doc = self.main('echo early; echo err >&2; : > "$STANDS_STILL"; sleep 30\n')
        took = time.time() - t0
        for p in escaped:
            p.kill()
        r = doc["scenarios"][0]
        self.assertEqual((code, r["reason"]), (1, "timeout after 1s"))
        self.assertLess(took, 25)
        self.assertLess(sum(asked), 25)  # what it would have taken with the waits at their full length
        with open(r["failed_transcript"], "rb") as f:
            text = f.read()
        self.assertIn(b"--- stdout ---\nearly\n", text)
        self.assertIn(b"--- stderr ---\nerr\n", text)

    def test_a_background_child_does_not_outlive_its_scenario(self):
        """`server &` then exit 0: the scenario passes, and its child is stopped with it (a server would keep its
        port); a foreground hang still times out"""
        mark = os.path.join(os.path.realpath(self.tmp.name), "late").replace(os.sep, "/")
        code, out, doc = self.main(f"(sleep 3; echo x > '{mark}') &\necho $! > '{mark}.pid'\nexit 0\n")
        self.assertEqual((code, doc["scenarios"][0].get("reason")), (0, None))
        self.assertEqual(_kit.left_running(mark + ".pid"), [])
        self.assertFalse(os.path.exists(mark))
        with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "1"}), _kit.early_limits():
            code, _, doc = self.main(': > "$STANDS_STILL"; sleep 30\n')
        self.assertEqual((code, doc["scenarios"][0]["reason"]), (1, "timeout after 1s"))

    def test_a_run_py_timeout_stops_its_whole_tree_a_background_child_included_and_is_a_fail(self):
        mark = os.path.join(os.path.realpath(self.tmp.name), "late")
        child = f"import time; time.sleep(4); open({mark!r}, 'w')"
        script = (f"import os, subprocess, sys, time\np = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
                  f"open({mark + '.pid'!r}, 'w').write(str(p.pid))\n"
                  "print('started', flush=True)\nopen(os.environ['STANDS_STILL'], 'w').close()\ntime.sleep(30)\n")
        with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "1"}), _kit.early_limits() as early:
            t0 = time.time()
            code, out, doc = self.main(script, run_file="run.py")
        self.assertEqual((code, out, doc["scenarios"][0]["reason"]),
                         (1, "FAIL one: timeout after 1s\nFAIL: 0/1 scenarios\n", "timeout after 1s"))
        self.assertLess(time.time() - t0 + sum(early.cut), 20)
        self.assertLess(sum(early.cut), 4)  # with a longer limit the child would have left its file
        with open(doc["scenarios"][0]["failed_transcript"], "rb") as f:
            text = f.read()
        self.assertTrue(text.startswith(b"command: python run.py\n"), text)
        self.assertTrue(text.endswith(b"\n--- stdout ---\nstarted\n\n--- stderr ---\n\n--- exit: timeout ---\n"), text)
        self.assertEqual(_kit.left_running(mark + ".pid"), [])
        self.assertFalse(os.path.exists(mark))

    def test_a_timeout_stops_a_child_in_its_own_session_and_its_grandchild_for_every_format(self):
        """#59 (taste): a child that starts its own session is outside the scenario's process group, yet still its
        descendant: the timeout stops it and what it started. What the stop missed leaves a file, and only once the stop
        is over (a .go file says so): a slow stop fails nothing"""
        tmp = os.path.realpath(self.tmp.name)
        helper = os.path.join(tmp, "own_session.py")
        late = ("import os, sys, time\n"  # its last two arguments: the file it waits for, the file it leaves
                "end = time.time() + 30\n"  # a killed test run leaves no process for good
                "while time.time() < end and not os.path.exists(sys.argv[-2]): time.sleep(0.05)\n"
                "open(sys.argv[-1], 'w').close()")
        write(tmp, "own_session.py",
              "import os, subprocess, sys, time\n"
              f"late = {late!r}\n"
              "child = ('import subprocess, sys; late, go, mark = sys.argv[1:]; '\n"
              "         'p = subprocess.Popen([sys.executable, \"-c\", late, go, mark + \".grand\"]); '\n"
              "         'open(mark + \".grand.pid\", \"w\").write(str(p.pid)); exec(late)')\n"
              "mark = sys.argv[1]\n"
              "p = subprocess.Popen([sys.executable, '-c', child, late, mark + '.go', mark], start_new_session=True)\n"
              "open(mark + '.pid', 'w').write(str(p.pid))\n"
              "while not os.path.exists(mark + '.grand.pid') or not os.path.getsize(mark + '.grand.pid'): time.sleep(0.01)\n"
              "open(os.environ['STANDS_STILL'], 'w').close()\n"
              "time.sleep(30)\n")  # its parent lives on: the own-session child is a descendant when the timeout comes
        py = sys.executable.replace(os.sep, "/")
        for run_file, script in (
                ("run.py", f"import subprocess, sys\nsubprocess.run([sys.executable, {helper!r}, sys.argv[0] + '.x'])\n"),
                ("run.sh", f"'{py}' '{helper.replace(os.sep, '/')}' \"$EKIT_STATE/sh\"\n")):
            with self.subTest(run_file=run_file):
                mark = os.path.join(self.state, run_file)
                script = script.replace("sys.argv[0] + '.x'", repr(mark)).replace('"$EKIT_STATE/sh"', f"'{mark}'")
                for other in RUN_FILES:
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(os.path.join(self.repo, ".ekit", "scenarios", "one", other))
                with mock.patch.dict(os.environ, {"EKIT_SCENARIO_TIMEOUT": "2"}), _kit.early_limits():
                    code, out, _ = self.main(script, run_file=run_file)
                self.assertEqual((code, out), (1, "FAIL one: timeout after 2s\nFAIL: 0/1 scenarios\n"))
                write(self.state, run_file + ".go", "")  # the stop is over
                self.assertEqual(_kit.left_running(mark + ".pid", mark + ".grand.pid"), [])
                self.assertEqual([n for n in (mark, mark + ".grand") if os.path.exists(n)], [])

    def test_a_run_py_background_child_does_not_outlive_its_scenario(self):
        mark = os.path.join(os.path.realpath(self.tmp.name), "late")
        child = f"import time; time.sleep(3); open({mark!r}, 'w')"
        code, _, doc = self.main(f"import subprocess, sys\np = subprocess.Popen([sys.executable, '-c', {child!r}])\n"
                                 f"open({mark + '.pid'!r}, 'w').write(str(p.pid))\n", run_file="run.py")
        self.assertEqual((code, doc["scenarios"][0].get("reason")), (0, None))
        self.assertEqual(_kit.left_running(mark + ".pid"), [])
        self.assertFalse(os.path.exists(mark))

    def test_a_run_py_keeps_its_failed_transcript_and_lists_its_artifacts(self):
        code, _, doc = self.main("import os, sys\n"
                                 "open(os.path.join(os.environ['EKIT_ARTIFACT_DIR'], 'shot.png'), 'w').write('png')\n"
                                 "print('out'); print('err', file=sys.stderr); sys.exit(4)\n", run_file="run.py")
        r = doc["scenarios"][0]
        art = os.path.join(scenarios.outdir(self.repo), scenarios.tree_hash(self.repo), "one")
        self.assertEqual((code, r["reason"], r["artifacts"]), (1, "exit 4", [os.path.join(art, "shot.png")]))
        with open(r["failed_transcript"], "rb") as f:
            text = f.read()
        self.assertTrue(text.startswith(b"command: python run.py\n"), text)
        self.assertTrue(text.endswith(b"\n--- stdout ---\nout\n\n--- stderr ---\nerr\n\n--- exit: 4 ---\n"), text)

    def test_python_bytecode_a_run_py_leaves_in_the_repo_is_not_a_repo_change(self):
        code, out, doc = self.main("import os\nd = os.path.join(os.environ['EKIT_REPO'], '__pycache__')\n"
                                   "os.makedirs(d)\nopen(os.path.join(d, 'm.cpython-312.pyc'), 'w').write('b')\n",
                                   run_file="run.py")
        self.assertEqual((code, out, doc["verdict"]), (0, "PASS one\nPASS: 1/1 scenarios\n", "PASS"))
        code, _, doc = self.main("import os\nopen(os.path.join(os.environ['EKIT_REPO'], 'stray.txt'), 'w')\n",
                                 run_file="run.py")
        self.assertEqual((code, doc["reason"]), (1, "scenarios modified the repo: run in the temp cwd"))

    def test_a_repo_path_that_does_not_exist_is_named_not_no_scenarios(self):
        missing = os.path.join(os.path.realpath(self.tmp.name), "nope")
        err = io.StringIO()
        for verb in ("run", "check", "tree-hash"):
            with self.subTest(verb=verb), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
                scenarios.main(["--repo", missing, verb])
            self.assertEqual(e.exception.code, 2)
        self.assertEqual(err.getvalue(), f"scenarios.py: no such directory: {missing}\n" * 3)

    def test_a_machine_without_bash_fails_the_scenario_naming_why(self):
        """#59: not run here (env), never PASS and never a plain FAIL"""
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("exit 0\n")
        self.assertEqual((code, doc["scenarios"][0]["reason"]), (1, "bash is not on this machine (env)"))
        self.assertEqual((out, doc["verdict"]),
                         ("NOT-RUN one: bash is not on this machine (env)\nNOT-RUN: 0/1 scenarios\n", "NOT-RUN"))

    def test_a_folder_with_two_or_more_run_files_is_an_error_naming_them_all(self):
        """#59: never a silent pick, and not an env reason (nothing runs, whatever this host has)"""
        mark = os.path.join(self.state, "ran")
        write(self.repo, ".ekit/scenarios/one/run.py", f"open({mark!r}, 'w')\n")
        code, out, doc = self.main(f"touch '{mark}'\n")
        self.assertEqual((code, out, doc["verdict"]),
                         (1, "FAIL one: more than one run file (run.py, run.sh): keep one\nFAIL: 0/1 scenarios\n", "FAIL"))
        self.assertFalse(os.path.exists(mark))
        self.assertEqual(doc["scenarios"][0]["exit"], 1)
        with open(doc["scenarios"][0]["transcript"]) as f:
            self.assertEqual(f.read(), f"command: none\nscenario: {os.path.join(self.repo, '.ekit', 'scenarios', 'one')}\n"
                                       "cwd: \n--- stdout ---\n\n--- stderr ---\n\n--- exit: 1 ---\n")
        self.assertEqual(self.check(), (1, "last run FAIL\n"))
        write(self.repo, ".ekit/scenarios/one/run.ps1", "exit 0\n")
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("exit 0\n")
        self.assertEqual((code, doc["scenarios"][0]["reason"]),
                         (1, "more than one run file (run.py, run.sh, run.ps1): keep one"))

    def test_a_directory_named_like_a_run_file_is_not_a_second_run_file(self):
        d = os.path.join(self.repo, ".ekit", "scenarios", "one")
        os.makedirs(os.path.join(d, "run.py"))
        write(self.repo, ".ekit/scenarios/one/run.py/notes.txt", "data\n")
        code, out, _ = self.main("exit 0\n")
        self.assertEqual((code, out), (0, "PASS one\nPASS: 1/1 scenarios\n"))
        os.makedirs(os.path.join(self.repo, "data"))
        symlink(self, os.path.join(self.repo, "data"), os.path.join(d, "run.ps1"))  # a link to a directory
        code, out, _ = self.main("exit 0\n")
        self.assertEqual((code, out), (0, "PASS one\nPASS: 1/1 scenarios\n"))

    def test_can_fail_on_a_folder_with_two_run_files_is_the_error_not_a_proof(self):
        write(self.repo, ".ekit/scenarios/one/run.py", "raise SystemExit(1)\n")
        code, out = self.can_fail("exit 1\n")
        self.assertEqual((code, out.getvalue()), (2, "ERROR one: more than one run file (run.py, run.sh): keep one\n"))

    def fake_shell(self, name):
        """an executable `name` that records its arguments in $EKIT_STATE/argv.json and exits 7"""
        bin_ = os.path.join(os.path.realpath(self.tmp.name), "bin")
        os.makedirs(bin_, exist_ok=True)
        rec = os.path.join(bin_, "rec.py")
        write(bin_, "rec.py", "import json, os, sys\n"
                              "json.dump(sys.argv[1:], open(os.path.join(os.environ['EKIT_STATE'], 'argv.json'), 'w'))\n"
                              "sys.exit(7)\n")
        if os.name == "nt":
            path = os.path.join(bin_, name + ".cmd")
            write(bin_, name + ".cmd", f'@"{sys.executable}" "{rec}" %*\r\n@exit /b %ERRORLEVEL%\r\n')
        else:
            path = os.path.join(bin_, name)
            write(bin_, name, f'#!/bin/sh\nexec "{sys.executable}" "{rec}" "$@"\n')
            os.chmod(path, 0o755)
        return path

    # PowerShell's -File exits 0 on normal termination whatever the last native command gave (about_Pwsh): the
    # script is called from -Command: its own exit N, else 1 on an error, else the last native command's exit code
    # one line: cmd.exe (the .cmd fake on Windows) ends a command line at a line feed
    PS_LINE = ("$global:LASTEXITCODE = 0; & '{}'; if (-not $?) {{ if ($LASTEXITCODE) {{ exit $LASTEXITCODE }} "
               "else {{ exit 1 }} }}; exit $LASTEXITCODE")

    def test_a_run_ps1_runs_in_pwsh_else_windows_powershell_its_last_exit_code_kept(self):
        script = os.path.join(self.repo, ".ekit", "scenarios", "one", "run.ps1")
        for name in ("pwsh", "powershell"):
            with self.subTest(shell=name):
                fake = self.fake_shell(name)
                with mock.patch.object(scenarios.shells, "find", lambda n, fake=fake, name=name: fake if n == name else None):
                    code, out, doc = self.main("git -C no-such-dir status\n", run_file="run.ps1")
                self.assertEqual((code, out), (1, "FAIL one: exit 7\nFAIL: 0/1 scenarios\n"))
                with open(os.path.join(self.state, "argv.json")) as f:
                    self.assertEqual(json.load(f), ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                                    "-Command", self.PS_LINE.format(script)])
                with open(doc["scenarios"][0]["transcript"]) as f:
                    self.assertTrue(f.read().startswith(f"command: {name} run.ps1\n"))

    def test_a_run_ps1_path_with_quotes_is_one_powershell_literal(self):
        """a ' (or a typographic one, which PowerShell reads as a quote too) is doubled inside the '...' literal"""
        d = os.path.join(self.repo, ".ekit", "scenarios", "it's \u2019q\u2018 \u201alow\u201b $x")  # ' ‘ ’ ‚ ‛: IsSingleQuote
        os.makedirs(d)
        write(d, "SCENARIO.md", "- story: s\n")
        write(d, "run.ps1", "exit 0\n")
        fake = self.fake_shell("pwsh")
        with mock.patch.object(scenarios.shells, "find", lambda n: fake if n == "pwsh" else None):
            self.main("exit 0\n")
        with open(os.path.join(self.state, "argv.json")) as f:
            line = json.load(f)[-1]
        quoted = os.path.join(d, "run.ps1")
        for q in "'\u2018\u2019\u201a\u201b":
            quoted = quoted.replace(q, q * 2)
        self.assertEqual(line, self.PS_LINE.format(quoted))

    def test_a_run_ps1_path_with_wildcard_characters_goes_to_pwsh_as_it_is_and_escaped_to_windows_powershell(self):
        """pwsh 7 looks the literal path up first (an escape would be part of the name it looks for); Windows
        PowerShell 5.1 globs every command path and removes its escapes, so there [ ] * ? and a backtick are escaped
        with a backtick, which the '...' literal keeps"""
        cases = [("edge[1]", "edge[1]", "edge`[1`]"), ("tick`a", "tick`a", "tick``a")]
        if os.name != "nt":  # Windows forbids * and ? in a file name
            cases.append(("a*b?`c", "a*b?`c", "a`*b`?``c"))
        for shell, at in (("pwsh", 1), ("powershell", 2)):
            fake = self.fake_shell(shell)
            for case in cases:
                sid = case[0] + shell
                with self.subTest(shell=shell, sid=sid):
                    d = os.path.join(self.repo, ".ekit", "scenarios", sid)
                    os.makedirs(d)
                    write(d, "SCENARIO.md", "- story: s\n")
                    write(d, "run.ps1", "exit 0\n")
                    with mock.patch.object(scenarios.shells, "find", lambda n, fake=fake, shell=shell: fake if n == shell else None):
                        self.main("exit 0\n", sid)
                    with open(os.path.join(self.state, "argv.json")) as f:
                        line = json.load(f)[-1]
                    self.assertEqual(line, self.PS_LINE.format(os.path.join(self.repo, ".ekit", "scenarios",
                                                                            case[at] + shell, "run.ps1")))

    def test_a_machine_without_powershell_does_not_run_a_run_ps1(self):
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("exit 0\n", run_file="run.ps1")
        self.assertEqual((code, out, doc["verdict"]),
                         (1, "NOT-RUN one: PowerShell is not on this machine (env)\nNOT-RUN: 0/1 scenarios\n",
                          "NOT-RUN"))
        self.assertEqual(self.check(), (1, "cannot run here: one: PowerShell is not on this machine (env)\n"))

    def ps_beside(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", "ps"))
        write(self.repo, ".ekit/scenarios/ps/SCENARIO.md", "- story: s\n")
        write(self.repo, ".ekit/scenarios/ps/run.ps1", "exit 0\n")

    def test_a_run_with_a_not_run_scenario_on_files_changed_since_reads_stale_not_cannot_run_here(self):
        """the files changed after the run: what the run.py would do now is unknown, so it is no host debt"""
        self.ps_beside()
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("pass\n", run_file="run.py")
        self.assertEqual((code, doc["verdict"]), (1, "NOT-RUN"))
        write(self.repo, ".ekit/scenarios/one/run.py", "raise SystemExit(1)\n")
        self.assertEqual(self.check(), (1, "stale: tree changed since run\n"))

    def test_a_filtered_run_of_a_not_run_scenario_reads_partial_not_cannot_run_here(self):
        self.ps_beside()
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, _ = self.main("raise SystemExit(1)\n", "ps", run_file="run.py")
        self.assertEqual((code, out), (1, "NOT-RUN ps: PowerShell is not on this machine (env)\nNOT-RUN: 0/1 scenarios\n"))
        self.assertEqual(self.check(), (1, "partial run: only 'ps' was run; run all scenarios\n"))

    def test_a_scenario_this_host_cannot_run_beside_a_real_failure_is_a_failed_run(self):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", "two"))
        write(self.repo, ".ekit/scenarios/two/SCENARIO.md", "- story: s\n")
        write(self.repo, ".ekit/scenarios/two/run.py", "raise SystemExit(2)\n")
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("exit 0\n")
        self.assertEqual((code, out, doc["verdict"]),
                         (1, "NOT-RUN one: bash is not on this machine (env)\nFAIL two: exit 2\nFAIL: 0/2 scenarios\n",
                          "FAIL"))
        self.assertEqual(self.check(), (1, "last run FAIL\n"))

    def test_a_failed_assert_in_a_run_py_fails_even_when_the_caller_strips_asserts(self):
        for level in ("1", "2"):
            with self.subTest(PYTHONOPTIMIZE=level), mock.patch.dict(os.environ, {"PYTHONOPTIMIZE": level}):
                code, out, _ = self.main("assert False, 'broken'\n", run_file="run.py")
            self.assertEqual((code, out), (1, "FAIL one: exit 1\nFAIL: 0/1 scenarios\n"))

    def test_a_run_py_imports_a_helper_beside_it_even_when_the_caller_sets_pythonsafepath(self):
        write(self.repo, ".ekit/scenarios/one/helper.py", "WORD = 'helped'\n")
        with mock.patch.dict(os.environ, {"PYTHONSAFEPATH": "1"}):
            code, out, doc = self.main("import helper\nprint(helper.WORD)\n", run_file="run.py")
        self.assertEqual((code, out), (0, "PASS one\nPASS: 1/1 scenarios\n"))
        with open(doc["scenarios"][0]["transcript"]) as f:
            self.assertIn("--- stdout ---\nhelped\n", f.read())

    def test_a_run_py_keeps_its_exit_code_even_when_the_caller_sets_pythoninspect(self):
        with mock.patch.dict(os.environ, {"PYTHONINSPECT": "1", "EKIT_SCENARIO_TIMEOUT": "60"}):
            code, out, _ = self.main("import sys\nsys.exit(3)\n", run_file="run.py")
            self.assertEqual((code, out), (1, "FAIL one: exit 3\nFAIL: 0/1 scenarios\n"))
            code, out, _ = self.main("import sys\nsys.exit(0)\n", run_file="run.py")
            self.assertEqual((code, out), (0, "PASS one\nPASS: 1/1 scenarios\n"))

    def test_a_python_that_cannot_name_its_own_executable_does_not_run_a_run_py(self):
        with mock.patch.object(scenarios.sys, "executable", ""):
            code, out, doc = self.main("pass\n", run_file="run.py")
        self.assertEqual((code, out), (1, "NOT-RUN one: Python is not on this machine (env)\nNOT-RUN: 0/1 scenarios\n"))

    def test_a_dangling_run_py_link_is_the_scenario_and_fails_as_itself(self):
        d = os.path.join(self.repo, ".ekit", "scenarios", "one")
        symlink(self, os.path.join(d, "gone.py"), os.path.join(d, "run.py"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertIs(scenarios.cmd_run(self.repo), True)
        self.assertEqual(out.getvalue(), "FAIL one: exit 2\nFAIL: 0/1 scenarios\n")

    def test_a_run_py_needs_no_shell(self):
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out, doc = self.main("print('no shell needed')\n", run_file="run.py")
        self.assertEqual((code, out, doc["verdict"]), (0, "PASS one\nPASS: 1/1 scenarios\n", "PASS"))

    def check(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, "check"])
        return e.exception.code, out.getvalue()

    def test_check_after_a_run_this_host_could_not_do_says_it_cannot_run_here(self):
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            self.main("exit 0\n")
        self.assertEqual(self.check(), (1, "cannot run here: one: bash is not on this machine (env)\n"))

    def test_check_names_every_scenario_this_host_could_not_run(self):
        self.ps_beside()
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            self.main("exit 0\n")
        self.assertEqual(self.check(), (1, "cannot run here: one: bash is not on this machine (env); "
                                           "ps: PowerShell is not on this machine (env)\n"))

    def test_check_after_a_real_failure_is_a_failed_run(self):
        self.main("exit 1\n")
        self.assertEqual(self.check(), (1, "last run FAIL\n"))
        self.main("exit 0\n")
        self.assertEqual(backed(self.check()), (0, ""))

    def can_fail(self, script, stdout=None, run_file="run.sh"):
        """`can-fail HEAD` in-process: (exit code, what it printed). stdout: the stream it writes to."""
        write(self.repo, f".ekit/scenarios/one/{run_file}", script)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "scenario")
        out = stdout or io.StringIO()
        with mock.patch("sys.stdout", out), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, "can-fail", "HEAD"])
        return int(e.exception.code or 0), out

    def test_can_fail_on_a_host_without_bash_is_n_a_not_a_pass(self):
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out = self.can_fail("exit 0\n")
        self.assertEqual((code, out.getvalue()), (4, "N/A one: bash is not on this machine (env)\n"))

    def test_can_fail_reads_the_same_for_every_run_file(self):
        for run_file, passes, fails in (("run.py", "pass\n", "raise SystemExit(1)\n"), ("run.sh", "exit 0\n", "exit 1\n")):
            with self.subTest(run_file=run_file):
                for other in RUN_FILES:
                    with contextlib.suppress(FileNotFoundError):
                        os.remove(os.path.join(self.repo, ".ekit", "scenarios", "one", other))
                code, out = self.can_fail(fails, run_file=run_file)
                self.assertEqual((code, out.getvalue()), (0, "CAN-FAIL ✓ one\n"))
                code, out = self.can_fail(passes, run_file=run_file)
                self.assertEqual((code, out.getvalue()), (1, "CANNOT FAIL one: passes on baseline HEAD\n"))
        os.remove(os.path.join(self.repo, ".ekit", "scenarios", "one", "run.sh"))
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            code, out = self.can_fail("exit 0\n", run_file="run.ps1")
        self.assertEqual((code, out.getvalue()), (4, "N/A one: PowerShell is not on this machine (env)\n"))

    def test_can_fail_writes_its_mark_to_a_windows_pipe(self):
        """a pipe on Windows reads as cp1252 (as under Claude Code): ✓ must not raise"""
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n")
        code, out = self.can_fail("exit 1\n", stream)
        out.flush()
        self.assertEqual((code, out.buffer.getvalue().decode("utf-8")), (0, "CAN-FAIL ✓ one\n"))

    def test_the_kept_failures_outlive_the_transcript_window(self):
        self.main("echo boom; exit 1\n")
        kept = os.path.join(scenarios.outdir(self.repo), "failed", "one.log")
        ahead = time.time() + 30 * 86400
        write(self.repo, "other.txt", "a new tree\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "next")
        with mock.patch.object(scenarios.time, "time", lambda: ahead), contextlib.redirect_stdout(io.StringIO()):
            scenarios.cmd_run(self.repo)
        self.assertTrue(os.path.isfile(kept))


PASSES, FAILS = "pass\n", "raise SystemExit(1)\n"  # run.py bodies


class TestJobs(unittest.TestCase):
    """run --jobs N: N scenarios at once, their lines and results.json in the order one at a time gives them."""

    # each marks a shared dir and waits up to 3 s for the other's mark: both pass only when they run at the same time
    MEET = 'touch "$MEET/{me}"; for i in $(seq 30); do [ -e "$MEET/{other}" ] && exit 0; sleep 0.1; done; exit 1\n'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.repo, meet = os.path.join(base, "repo"), os.path.join(base, "meet")
        os.makedirs(meet)
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        p = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(base, "state"), "MEET": meet})
        p.start()
        self.addCleanup(p.stop)

    def scenario(self, sid, script):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", sid))
        write(self.repo, f".ekit/scenarios/{sid}/SCENARIO.md", "- story: s\n")
        write(self.repo, f".ekit/scenarios/{sid}/run.sh", script)

    def main(self, *args):
        """(exit code, stdout, results.json) of `run` with args, in-process"""
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "scenarios")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, "run", *args])
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            return int(e.exception.code or 0), out.getvalue(), json.load(f)

    def meeting(self):
        self.scenario("a", self.MEET.format(me="a", other="b"))
        self.scenario("b", self.MEET.format(me="b", other="a"))

    def test_jobs_runs_that_many_scenarios_at_once(self):
        self.meeting()
        code, out, doc = self.main("--jobs", "2")
        self.assertEqual((code, out, doc["verdict"]), (0, "PASS a\nPASS b\nPASS: 2/2 scenarios\n", "PASS"))

    def test_without_jobs_they_run_one_at_a_time(self):
        self.meeting()
        code, out, _ = self.main()
        self.assertEqual((code, out), (1, "FAIL a: exit 1\nPASS b\nFAIL: 1/2 scenarios\n"))

    def test_cmd_run_called_with_no_jobs_runs_one_at_a_time(self):
        self.meeting()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "s")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = scenarios.cmd_run(self.repo)
        self.assertEqual((code, out.getvalue()), (1, "FAIL a: exit 1\nPASS b\nFAIL: 1/2 scenarios\n"))

    def test_never_more_than_jobs_run_at_once(self):
        # each marks itself live, and fails when it sees a third one live; its mark goes before it ends
        for sid in "abcd":
            self.scenario(sid, f'touch "$MEET/{sid}"; sleep 1; n=$(ls "$MEET" | wc -l); rm "$MEET/{sid}"; [ "$n" -le 2 ]\n')
        code, out, _ = self.main("--jobs", "2")
        self.assertEqual((code, out), (0, "PASS a\nPASS b\nPASS c\nPASS d\nPASS: 4/4 scenarios\n"))

    def test_an_interrupt_starts_no_scenario_that_was_waiting(self):
        started = []

        def run_one(repo, sid, *rest):
            started.append(sid)
            if sid == "a":
                raise KeyboardInterrupt
            time.sleep(0.5)
        for sid in "abcdefgh":
            self.scenario(sid, "exit 0\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "s")
        with mock.patch.object(scenarios, "run_one", run_one), self.assertRaises(KeyboardInterrupt):
            scenarios.cmd_run(self.repo, jobs=2)
        self.assertIn("a", started)
        self.assertNotIn("h", started)

    def test_an_id_after_jobs_is_the_one_scenario_run(self):
        self.scenario("a", "exit 0\n")
        self.scenario("b", "exit 0\n")
        for argv in (["--jobs", "2", "b"], ["b", "--jobs", "2"], ["b", "ignored"]):
            with self.subTest(argv=argv):
                code, out, _ = self.main(*argv)
                self.assertEqual((code, out.splitlines()[0]), (0, "PASS b"))
                self.assertNotIn("PASS a", out)

    def test_lines_and_results_keep_the_order_of_the_scenarios_whichever_ends_first(self):
        self.scenario("a", "sleep 1\n")
        self.scenario("b", "exit 3\n")
        code, out, doc = self.main("--jobs", "2")
        self.assertEqual((code, out), (1, "PASS a\nFAIL b: exit 3\nFAIL: 1/2 scenarios\n"))
        self.assertEqual([r["id"] for r in doc["scenarios"]], ["a", "b"])

    def test_jobs_is_a_positive_whole_number_of_run_only(self):
        self.scenario("a", "exit 0\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "s")
        for argv in (["run", "--jobs"], ["run", "--jobs", "0"], ["run", "--jobs", "x"], ["run", "--jobs", "-1"],
                     ["run", "--jobs", "\u00b2"], ["check", "--jobs", "2"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as e:
                scenarios.main(["--repo", self.repo, *argv])
            self.assertEqual(e.exception.code, 2)
            self.assertEqual(err.getvalue(), "usage: scenarios.py [--repo DIR] run [ID] [--by WHO] [--jobs N]|tree-hash|"
                                             "check|can-fail REF|seeded ID\n")


class TestFeatures(unittest.TestCase):
    """#60: a scenario's `feature` marker in SCENARIO.md, the `N of M features working` line, and `seeded`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        p = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(self.tmp.name), "state")})
        p.start()
        self.addCleanup(p.stop)

    def scenario(self, sid, body, feature=None):
        d = os.path.join(self.repo, ".ekit", "scenarios", sid)
        os.makedirs(d, exist_ok=True)
        marker = f"- feature: {feature}\n" if feature else ""
        write(self.repo, f".ekit/scenarios/{sid}/SCENARIO.md", f"- story: s\n{marker}- covers: c\n")
        write(self.repo, f".ekit/scenarios/{sid}/run.py", body)

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, *args])
        return int(e.exception.code or 0), out.getvalue()

    def test_run_ends_with_how_many_marked_features_work(self):
        self.scenario("login", PASSES, "log in")
        self.scenario("logout", FAILS, "log out")
        self.scenario("tidy", PASSES)  # no marker: no feature
        code, out = self.cli("run")
        self.assertEqual((code, out), (1, "PASS login\nFAIL logout: exit 1\nPASS tidy\nFAIL: 2/3 scenarios\n"
                                          "1 of 2 features working\n"))

    def test_a_feature_works_only_when_every_scenario_marked_with_it_passes(self):
        self.scenario("cart-add", PASSES, "cart")
        self.scenario("cart-remove", FAILS, "cart")
        self.scenario("search", PASSES, "search")
        _, out = self.cli("run")
        self.assertEqual(out.splitlines()[-1], "1 of 2 features working")

    def test_a_feature_whose_first_scenario_fails_and_last_passes_does_not_work(self):
        self.scenario("cart-a", FAILS, "cart")
        self.scenario("cart-b", PASSES, "cart")
        _, out = self.cli("run")
        self.assertEqual(out.splitlines()[-1], "0 of 1 features working")

    def test_feature_names_that_differ_only_in_case_and_spacing_are_one_feature(self):
        self.scenario("a", PASSES, "Add Task")
        self.scenario("b", PASSES, "add  task")
        self.scenario("c", FAILS, " add task")
        _, out = self.cli("run")
        self.assertEqual(out.splitlines()[-1], "0 of 1 features working")

    def test_a_run_that_modified_the_repo_counts_no_feature_working(self):
        self.scenario("writer", 'import os\nopen(os.path.join(os.environ["EKIT_REPO"], "todo.py"), "w").close()\n',
                      "add a task")
        code, out = self.cli("run")
        self.assertEqual((code, out.splitlines()[-2:]), (1, ["FAIL: 1/1 scenarios", "0 of 1 features working"]))
        os.remove(os.path.join(self.repo, "todo.py"))
        self.assertEqual(self.cli("check"), (1, "last run FAIL\n0 of 1 features working\n"))

    def doc(self, sid, text):
        with open(os.path.join(self.repo, ".ekit", "scenarios", sid, "SCENARIO.md"), "w", encoding="utf-8") as f:
            f.write(text)

    def test_a_feature_line_inside_a_fenced_block_marks_nothing(self):
        self.scenario("tidy", FAILS)
        self.doc("tidy", "- story: s\n- steps:\n  ```\n  - feature: fake\n  ```\n~~~\n- feature: fake too\n~~~\n")
        self.assertEqual(self.cli("run"), (1, "FAIL tidy: exit 1\nFAIL: 0/1 scenarios\n"))
        self.assertEqual(self.cli("seeded", "tidy"), (2, "ERROR tidy: SCENARIO.md has no `- feature:` line\n"))

    def feature_of(self, text):
        """(run's features line, seeded's first line) for one scenario whose SCENARIO.md is `text`"""
        self.scenario("login", FAILS)
        self.doc("login", text)
        return self.cli("run")[1].splitlines()[-1], self.cli("seeded", "login")[1].splitlines()[0]

    def test_a_feature_line_after_a_closed_fence_is_read(self):
        for text in ("```\n- feature: fake\n```\n- feature: real\n",  # a fence closes
                     "```\n~~~\n- feature: fake\n```\n- feature: real\n",  # only a fence of its own kind closes it
                     "````\n```\n- feature: fake\n````\n- feature: real\n"):  # and no shorter one
            with self.subTest(text=text):
                line, seeded = self.feature_of(text)
                self.assertEqual((line, seeded[:15]), ("0 of 1 features working", "SEEDED ✓ login:"))

    def test_a_fence_never_closed_above_a_feature_line_is_named(self):
        err = "SCENARIO.md: the ``` fence opened above `- feature: add` is never closed"
        self.assertEqual(self.feature_of("- story: s\n```\ncode\n- feature: add  \n"),
                         ("FAIL: 0/1 scenarios", f"ERROR login: {err}"))
        self.assertEqual(self.cli("run")[1].splitlines()[0], f"FAIL login: {err}")

    def test_a_fence_left_open_with_no_feature_line_in_it_is_no_error(self):
        self.scenario("login", PASSES)
        self.doc("login", "- story: s\n```\ncode, never closed\n")
        self.assertEqual(self.cli("run"), (0, "PASS login\nPASS: 1/1 scenarios\n"))  # read as before
        line, seeded = self.feature_of("```\n- feature: fake\n```\n- feature: real\n```\nopen, nothing in it\n")
        self.assertEqual((line, seeded[:15]), ("0 of 1 features working", "SEEDED ✓ login:"))

    def test_a_feature_line_inside_an_html_comment_is_text(self):
        # a comment opens where `<!--` starts a line (CommonMark's HTML block) and ends on the line holding `-->`
        for text in ("<!--\n- feature: older\n-->\n- feature: real\n", "<!-- - feature: x -->\n- feature: real\n",
                     "  <!-- note\n- feature: older\n  still the note -->\n- feature: real\n",
                     "```\n<!--\n```\n- feature: real\n"):  # inside a fence, <!-- opens nothing
            with self.subTest(text=text):
                self.scenario("login", PASSES)
                self.doc("login", text)
                self.cli("run")
                with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
                    self.assertEqual(json.load(f)["scenarios"][0].get("feature"), "real")

    def test_a_comment_opener_inside_a_line_opens_no_comment(self):
        # e2e: a failing feature's `<!--` in its expected line hid its marker, so M lost it (1 of 1 for 1 of 2)
        self.scenario("a", PASSES, "add note")
        self.scenario("b", FAILS)
        self.doc("b", "- story: s\n- expected: the file keeps each note's `<!--` header\n- feature: export notes\n")
        _, out = self.cli("run")
        self.assertEqual(out.splitlines()[-1], "1 of 2 features working")
        self.assertEqual(self.cli("seeded", "b")[1].splitlines()[0][:11], "SEEDED ✓ b:")
        for text in ("- steps: type <!-- in the box\n- feature: real\n",
                     "- steps: an empty comment <!--> then text\n- feature: real\n",
                     "<!-->\n- feature: real\n", "<!--->\n- feature: real\n"):  # an empty comment closes itself
            with self.subTest(text=text):
                self.doc("b", text)
                self.cli("run")
                with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
                    self.assertEqual(json.load(f)["scenarios"][1].get("feature"), "real")

    def test_a_feature_line_keeps_its_whole_text(self):
        for name in ("parse `<!--` tags", "real <!-- was: older -->"):
            with self.subTest(name=name):
                self.scenario("login", PASSES)
                self.doc("login", f"- story: s\n- feature: {name}\n")
                self.cli("run")
                with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
                    self.assertEqual(json.load(f)["scenarios"][0].get("feature"), name)

    def test_a_comment_never_closed_above_a_feature_line_is_named(self):
        err = "SCENARIO.md: the <!-- comment opened above `- feature: add` is never closed"
        self.assertEqual(self.feature_of("- story: s\n<!-- notes\n- feature: add\n"),
                         ("FAIL: 0/1 scenarios", f"ERROR login: {err}"))
        self.assertEqual(self.cli("run")[1].splitlines()[0], f"FAIL login: {err}")
        self.scenario("login", PASSES)
        self.doc("login", "- story: s\n<!-- notes, never closed, no marker in it\n")
        self.assertEqual(self.cli("run"), (0, "PASS login\nPASS: 1/1 scenarios\n"))
        self.doc("login", "<!--\n- feature: old\n-->\n- feature: real\n<!-- open, nothing in it\n")  # a closed one's line
        self.assertEqual(self.cli("run"), (0, "PASS login\nPASS: 1/1 scenarios\n1 of 1 features working\n"))

    def test_a_line_that_opens_and_closes_a_comment_ends_it_there(self):
        # the comment's line is the whole HTML block: a feature line after it is read, so two lines are named
        self.scenario("login", PASSES)
        self.doc("login", "<!-- a --> <!--\n- feature: older\n--> \n- feature: real\n")
        self.assertEqual(self.cli("run")[1].splitlines()[0],
                         "FAIL login: SCENARIO.md has more than one feature line (older, real): keep one")

    def test_seeded_says_an_empty_feature_line_is_empty(self):
        self.assertEqual(self.feature_of("- story: s\n- feature:\n"),
                         ("FAIL: 0/1 scenarios", "ERROR login: SCENARIO.md feature line `- feature:` is empty"))

    def test_a_bom_before_a_first_line_marker_is_not_part_of_it(self):
        self.scenario("login", PASSES)
        self.doc("login", "﻿- feature: log in\n- story: s\n")
        self.assertEqual(self.cli("run")[1].splitlines()[-1], "1 of 1 features working")

    def test_two_feature_lines_are_a_named_error_in_run_and_seeded_never_a_pick(self):
        self.scenario("login", PASSES)
        self.doc("login", "- story: s\n- feature: log in\n- feature: log out\n")
        err = "SCENARIO.md has more than one feature line (log in, log out): keep one"
        self.assertEqual(self.cli("run"), (1, f"FAIL login: {err}\nFAIL: 0/1 scenarios\n"))
        self.assertEqual(self.cli("seeded", "login"), (2, f"ERROR login: {err}\n"))

    def test_a_feature_line_the_runner_cannot_read_is_a_named_error_in_run_and_seeded(self):
        for line in ("- Feature: log in", "- **feature**: log in", "- *Feature:* log in", "-feature :log in  "):
            with self.subTest(line=line):
                self.scenario("login", PASSES)
                self.doc("login", f"- story: s\n{line}\n")
                err = f"SCENARIO.md feature line `{line.rstrip()}` is not `- feature: <name>`"
                self.assertEqual(self.cli("run"), (1, f"FAIL login: {err}\nFAIL: 0/1 scenarios\n"))
                self.assertEqual(self.cli("seeded", "login"), (2, f"ERROR login: {err}\n"))

    def test_gherkin_nested_and_other_bullet_feature_lines_are_no_marker_and_pass_as_before(self):
        # an existing repo's scenarios (Gherkin `Feature:`, a nested bullet) read as they did before #60
        for text in ("Feature: Login\n  Scenario: user logs in\n", "- story: s\n- expected: e\n  * Feature: greyed out\n",
                     "- story: s\n  - feature: nested\n", "* feature: star bullet\n", "+ feature: plus bullet\n",
                     "- story: s\n- featured: no\n"):
            with self.subTest(text=text):
                self.scenario("login", PASSES)
                self.doc("login", text)
                self.assertEqual(self.cli("run"), (0, "PASS login\nPASS: 1/1 scenarios\n"))

    def unreadable_doc(self):
        """open() of a SCENARIO.md fails as an I/O error does; every other file opens as usual"""
        real = open

        def fake(path, *a, **kw):
            if str(path).endswith("SCENARIO.md"):
                raise OSError(5, "Input/output error")
            return real(path, *a, **kw)
        return mock.patch.object(scenarios, "open", fake, create=True)

    def test_a_scenario_md_that_cannot_be_read_is_that_scenarios_named_fail_not_a_crash(self):
        self.scenario("login", PASSES, "log in")
        self.scenario("other", PASSES)
        err = "SCENARIO.md cannot be read: Input/output error"
        with self.unreadable_doc():
            self.assertEqual(self.cli("run"), (1, f"FAIL login: {err}\nFAIL other: {err}\nFAIL: 0/2 scenarios\n"))
            self.assertEqual(self.cli("seeded", "login"), (2, f"ERROR login: {err}\n"))
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            self.assertEqual(json.load(f)["verdict"], "FAIL")

    def test_seeded_names_a_missing_scenario_md(self):
        self.scenario("login", FAILS, "log in")
        os.remove(os.path.join(self.repo, ".ekit", "scenarios", "login", "SCENARIO.md"))
        self.assertEqual(self.cli("seeded", "login"), (2, f"ERROR login: {scenarios.NODOC}\n"))

    def test_check_hashes_the_tree_only_when_its_answer_needs_it(self):
        # the Stop gate calls check on every stop: a hash of a big tree is its cost
        self.scenario("tidy", FAILS)
        self.cli("run")
        with mock.patch.object(scenarios, "tree_hash", wraps=scenarios.tree_hash) as h:
            self.assertEqual(self.cli("check"), (1, "last run FAIL\n"))
            self.assertEqual(h.call_count, 0)
            self.scenario("tidy", PASSES)
            self.cli("run", "tidy")
            h.reset_mock()
            self.assertEqual(self.cli("check"), (1, "partial run: only 'tidy' was run; run all scenarios\n"))
            self.assertEqual(h.call_count, 0)
            self.scenario("tidy", FAILS, "tidy up")
            self.cli("run")
            h.reset_mock()
            self.assertEqual(self.cli("check"), (1, "last run FAIL\n0 of 1 features working\n"))
            self.assertEqual(h.call_count, 1)  # the features line is said of the files as they are only

    def test_check_reads_a_malformed_results_row_as_no_feature(self):
        self.scenario("login", PASSES, "log in")
        self.cli("run")
        path = os.path.join(scenarios.outdir(self.repo), "results.json")
        with open(path) as f:
            doc = json.load(f)
        doc["scenarios"] += [{"id": "x", "feature": ["x"]}, {"id": "y", "feature": 3}, "not a row"]
        with open(path, "w") as f:
            json.dump(doc, f)
        shutil.rmtree(scenarios.passes_dir(self.repo))  # results.json read: no recorded pass answers first
        self.assertEqual(self.cli("check"), (0, "1 of 1 features working\n"))

    def test_no_marked_scenario_leaves_the_features_line_out(self):
        self.scenario("tidy", PASSES)
        self.assertEqual(self.cli("run"), (0, "PASS tidy\nPASS: 1/1 scenarios\n"))

    def test_a_filtered_run_leaves_the_features_line_out(self):
        self.scenario("login", PASSES, "log in")
        self.scenario("logout", FAILS, "log out")
        self.assertEqual(self.cli("run", "login"), (0, "PASS login\nPASS: 1/1 scenarios\n"))

    def test_an_empty_feature_field_marks_nothing_and_a_crlf_one_reads_as_its_name(self):
        self.scenario("blank", PASSES)
        write(self.repo, ".ekit/scenarios/blank/SCENARIO.md", "- story: s\n- feature:\n- covers: c\n")
        self.scenario("windows", PASSES)
        with open(os.path.join(self.repo, ".ekit/scenarios/windows/SCENARIO.md"), "w", newline="") as f:
            f.write("- story: s\r\n-  feature :  sign up \r\n- covers: c\r\n")
        _, out = self.cli("run")
        self.assertIn("PASS blank\n", out)  # an empty feature line marks nothing: no FAIL for it in run
        self.assertEqual(out.splitlines()[-1], "1 of 1 features working")
        with open(os.path.join(scenarios.outdir(self.repo), "results.json")) as f:
            self.assertEqual([r.get("feature") for r in json.load(f)["scenarios"]], [None, "sign up"])

    def test_check_gives_the_features_line_after_its_verdict_for_a_full_run_on_the_files_as_they_are(self):
        self.scenario("login", PASSES, "log in")
        self.scenario("logout", PASSES, "log out")
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, "2 of 2 features working\n"))
        self.scenario("logout", FAILS, "log out")
        self.cli("run")
        self.assertEqual(self.cli("check"), (1, "last run FAIL\n1 of 2 features working\n"))

    def test_check_leaves_the_features_line_out_when_the_run_is_stale_partial_or_marks_none(self):
        self.scenario("login", PASSES, "log in")
        self.cli("run")
        write(self.repo, "app.py", "edited since the run\n")
        self.assertEqual(self.cli("check"), (1, "stale: tree changed since run\n"))
        self.cli("run", "login")
        self.assertEqual(self.cli("check"), (1, "partial run: only 'login' was run; run all scenarios\n"))
        self.scenario("login", PASSES)
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, ""))

    def test_check_after_a_run_this_host_could_not_do_keeps_cannot_run_here_first(self):
        self.scenario("login", PASSES, "log in")
        os.rename(os.path.join(self.repo, ".ekit/scenarios/login/run.py"),
                  os.path.join(self.repo, ".ekit/scenarios/login/run.sh"))
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            self.cli("run")
        self.assertEqual(self.cli("check"),  # the Stop gate reads the ids from the first line
                         (1, "cannot run here: login: bash is not on this machine (env)\n0 of 1 features working\n"))

    def kept(self, sid):
        return os.path.join(scenarios.outdir(self.repo), "failed", sid.replace("/", "%2F") + ".log")

    def test_a_seeded_scenario_that_fails_on_the_repo_as_it_is_is_seeded(self):
        self.scenario("login", FAILS, "log in")
        self.assertEqual(self.cli("seeded", "login"),
                         (0, f"SEEDED ✓ login: fails on the repo as it is: exit 1\n  transcript: {self.kept('login')}\n"))

    def test_seeded_says_why_each_one_failed_and_keeps_its_transcript(self):
        self.scenario("login", "import sys\nprint('setting up', file=sys.stderr)\n"
                               "print('todo.py: no such file', file=sys.stderr)\nsys.exit(3)\n", "log in")
        self.assertEqual(self.cli("seeded", "login"),
                         (0, "SEEDED ✓ login: fails on the repo as it is: exit 3: todo.py: no such file\n"
                             f"  transcript: {self.kept('login')}\n"))
        with open(self.kept("login")) as f:
            self.assertIn("setting up\ntodo.py: no such file\n", f.read())

    def seeded_line(self, body):
        self.scenario("login", body, "log in")
        return self.cli("seeded", "login")[1].splitlines()[0]

    def test_a_seeded_scenario_silent_on_stderr_gives_its_last_stdout_line(self):
        self.assertEqual(self.seeded_line("print('setting up')\nprint('todo.py is missing')\nraise SystemExit(1)\n"),
                         "SEEDED ✓ login: fails on the repo as it is: exit 1: todo.py is missing")
        self.assertEqual(self.seeded_line("import sys\nprint('out')\nprint('err', file=sys.stderr)\nsys.exit(1)\n"),
                         "SEEDED ✓ login: fails on the repo as it is: exit 1: err")

    def test_a_long_last_line_is_cut_to_200_characters(self):
        self.assertEqual(self.seeded_line("import sys\nsys.exit('x' * 300)\n"),
                         "SEEDED ✓ login: fails on the repo as it is: exit 1: " + "x" * 200)

    def test_a_seeded_run_py_that_is_not_python_says_so(self):
        self.scenario("broken", "def (\n", "log in")
        code, out = self.cli("seeded", "broken")
        self.assertEqual(code, 0)
        self.assertRegex(out.splitlines()[0], r"^SEEDED ✓ broken: fails on the repo as it is: exit 1: SyntaxError: ")

    def test_a_seeded_scenario_that_writes_into_the_repo_is_an_error_naming_the_file(self):
        self.scenario("writer", 'import os\nopen(os.path.join(os.environ["EKIT_REPO"], "todo.py"), "w").close()\n'
                                "raise SystemExit(1)\n", "add a task")
        self.assertEqual(self.cli("seeded", "writer"),
                         (2, "ERROR writer: modified the repo (todo.py): run in the temp cwd\n"))

    def test_seeded_names_what_it_wrote_into_the_repo_and_not_the_bytecode_beside_it(self):
        self.scenario("writer", "import os\nfor name in ('a', 'cache.pyc', 'old.pyo'):\n"
                                "    open(os.path.join(os.environ['EKIT_REPO'], name), 'w').close()\n", "add a task")
        self.assertEqual(self.cli("seeded", "writer"),
                         (2, "ERROR writer: modified the repo (a): run in the temp cwd\n"))

    def writer(self, body):
        self.scenario("writer", "import os, subprocess\nrepo = os.environ['EKIT_REPO']\n" + body, "add a task")
        return self.cli("seeded", "writer")

    def test_seeded_names_a_dirty_file_written_again_an_untracked_one_removed_and_a_spaced_path_as_is(self):
        write(self.repo, "notes.txt", "one\n")
        git(self.repo, "add", "notes.txt")
        git(self.repo, "commit", "-q", "-m", "notes")
        write(self.repo, "notes.txt", "dirty before the run\n")
        write(self.repo, "old.txt", "untracked before the run\n")
        self.assertEqual(self.writer("open(os.path.join(repo, 'notes.txt'), 'a').write('more\\n')\n"
                                     "os.remove(os.path.join(repo, 'old.txt'))\n"
                                     "open(os.path.join(repo, 'my file.txt'), 'w').close()\n"),
                         (2, "ERROR writer: modified the repo (my file.txt, notes.txt, old.txt): run in the temp cwd\n"))

    def test_seeded_names_a_rename_a_tracked_pyc_and_a_deleted_tracked_file(self):
        for name in ("notes.txt", "cache.pyc", "gone.txt"):
            write(self.repo, name, "tracked\n")
        git(self.repo, "add", "notes.txt", "gone.txt")
        git(self.repo, "add", "-f", "cache.pyc")
        git(self.repo, "commit", "-q", "-m", "tracked")
        self.assertEqual(self.writer("subprocess.run(['git', '-C', repo, 'mv', 'notes.txt', 'moved.txt'], check=True)\n"
                                     "open(os.path.join(repo, 'cache.pyc'), 'a').write('x')\n"
                                     "os.remove(os.path.join(repo, 'gone.txt'))\n"),
                         (2, "ERROR writer: modified the repo (cache.pyc, gone.txt, moved.txt): run in the temp cwd\n"))

    def test_seeded_names_a_commit_as_head(self):
        self.assertEqual(self.writer("subprocess.run(['git', '-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t',"
                                     " 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)\n"),
                         (2, "ERROR writer: modified the repo (HEAD): run in the temp cwd\n"))

    def test_seeded_names_a_file_and_a_commit_one_scenario_left(self):
        self.assertEqual(self.writer("open(os.path.join(repo, 'made.txt'), 'w').close()\n"
                                     "subprocess.run(['git', '-C', repo, '-c', 'user.email=t@t', '-c', 'user.name=t',"
                                     " 'commit', '-q', '--allow-empty', '-m', 'x'], check=True)\n"),
                         (2, "ERROR writer: modified the repo (made.txt, HEAD): run in the temp cwd\n"))

    def test_seeded_names_each_scenarios_own_write_and_not_the_one_before_it(self):
        self.scenario("cart", "import os\nopen(os.path.join(os.environ['EKIT_REPO'], 'a'), 'w').close()\n", "cart")
        self.scenario("cart/kid", FAILS, "cart")
        self.scenario("cart/kid2", "import os\nopen(os.path.join(os.environ['EKIT_REPO'], 'b'), 'w').close()\n", "cart")
        code, out = self.cli("seeded", "cart")
        self.assertEqual((code, [x for x in out.splitlines() if not x.startswith("  transcript:")]),
                         (2, ["ERROR cart: modified the repo (a): run in the temp cwd",
                              "SEEDED ✓ cart/kid: fails on the repo as it is: exit 1",
                              "ERROR cart/kid2: modified the repo (b): run in the temp cwd"]))

    def test_seeded_reads_git_status_not_a_tree_hash_per_scenario(self):
        # a tree hash is the cost of a big repo (0.9 s at 60k files); seeded runs it for none of its scenarios
        for sid in ("cart", "cart/a", "cart/b"):
            self.scenario(sid, FAILS, "cart")
        with mock.patch.object(scenarios, "tree_hash", wraps=scenarios.tree_hash) as h:
            self.assertEqual(self.cli("seeded", "cart")[0], 0)
        self.assertEqual(h.call_count, 0)

    def test_seeded_exit_is_error_over_checks_nothing_yet_over_n_a(self):
        self.scenario("mix", FAILS)  # no marker: ERROR
        self.scenario("mix/kid", PASSES, "kid")
        self.assertEqual(self.cli("seeded", "mix"), (2, "ERROR mix: SCENARIO.md has no `- feature:` line\n"
                                                        "CHECKS NOTHING YET mix/kid: passes on the repo as it is\n"))
        self.scenario("other", "exit 0\n", "other")
        os.rename(os.path.join(self.repo, ".ekit/scenarios/other/run.py"),
                  os.path.join(self.repo, ".ekit/scenarios/other/run.sh"))
        self.scenario("other/kid", PASSES, "kid")
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            self.assertEqual(self.cli("seeded", "other")[0], 1)
            self.scenario("other/kid", FAILS, "kid")
            self.assertEqual(self.cli("seeded", "other")[0], 4)

    def test_a_seeded_scenario_that_already_passes_checks_nothing_yet(self):
        self.scenario("login", PASSES, "log in")
        self.assertEqual(self.cli("seeded", "login"),
                         (1, "CHECKS NOTHING YET login: passes on the repo as it is\n"))

    def test_seeded_checks_the_scenario_and_its_children_and_records_no_run(self):
        self.scenario("cart", FAILS, "cart")
        self.scenario("cart/empty", PASSES, "cart")
        self.scenario("cartography", PASSES, "maps")
        self.assertEqual(self.cli("seeded", "cart"),
                         (1, f"SEEDED ✓ cart: fails on the repo as it is: exit 1\n  transcript: {self.kept('cart')}\n"
                             "CHECKS NOTHING YET cart/empty: passes on the repo as it is\n"))
        self.assertFalse(os.path.exists(os.path.join(scenarios.outdir(self.repo), "results.json")))  # check unmoved

    def test_a_scenario_with_no_feature_marker_is_no_seeded_one(self):
        self.scenario("tidy", FAILS)
        self.assertEqual(self.cli("seeded", "tidy"), (2, "ERROR tidy: SCENARIO.md has no `- feature:` line\n"))

    def test_a_seeded_scenario_with_two_run_files_is_an_error_not_a_seed(self):
        self.scenario("login", FAILS, "log in")
        write(self.repo, ".ekit/scenarios/login/run.sh", "exit 1\n")
        self.assertEqual(self.cli("seeded", "login"),
                         (2, "ERROR login: more than one run file (run.py, run.sh): keep one\n"))

    def test_a_seeded_scenario_this_host_cannot_run_is_n_a(self):
        self.scenario("login", FAILS, "log in")
        os.rename(os.path.join(self.repo, ".ekit/scenarios/login/run.py"),
                  os.path.join(self.repo, ".ekit/scenarios/login/run.sh"))
        with mock.patch.object(scenarios.shells, "find", return_value=None):
            self.assertEqual(self.cli("seeded", "login"), (4, "N/A login: bash is not on this machine (env)\n"))

    def test_seeded_needs_a_scenario_that_exists(self):
        self.scenario("login", FAILS, "log in")
        self.assertEqual(self.cli("seeded", "logon"), (2, "no scenario 'logon' (or children) under .ekit/scenarios/\n"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.cli("seeded"), (2, ""))
        self.assertIn("seeded ID", err.getvalue())


GUIDE = "## Launch\ndrive.launch()\n## Ready\ndrive.ready()\n## Doctor\n## Drive\n## Cleanup\n- proof: guide\n"


class TestBlocks(unittest.TestCase):
    """blocks(): each line's kind, as its docstring names them, and the block left open"""

    def test_each_line_is_text_in_or_close_and_an_unclosed_block_is_named(self):
        cases = (
            ("﻿a\n<!-- c\nx\n-->\n```\ny\n```\nb\n<!-- one -->\n",
             ([("text", "a"), ("in", "<!-- c"), ("in", "x"), ("close", "-->"), ("in", "```"), ("in", "y"),
               ("close", "```"), ("text", "b"), ("in", "<!-- one -->")], "")),
            ("~~~~\nz\n~~~\n", ([("in", "~~~~"), ("in", "z"), ("in", "~~~")], "~~~~")),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(scenarios.blocks(text), want)


class TestGuideAndFeatures(unittest.TestCase):
    """#187: `check` says whether the driving guide (.ekit/scenarios/GUIDE.md) is proven by a run of its proof scenario,
    and names each feature of .ekit/scenarios/FEATURES.md that no scenario marks, after the features line."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios"))
        git(self.repo, "init", "-q")
        p = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(self.tmp.name), "state")})
        p.start()
        self.addCleanup(p.stop)

    def scenario(self, sid, body, feature=None):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", sid), exist_ok=True)
        marker = f"- feature: {feature}\n" if feature else ""
        write(self.repo, f".ekit/scenarios/{sid}/SCENARIO.md", f"- story: s\n{marker}")
        write(self.repo, f".ekit/scenarios/{sid}/run.py", body)

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, *args])
        return int(e.exception.code or 0), out.getvalue()

    def test_check_names_each_listed_feature_no_scenario_marks_in_list_order_after_the_features_line(self):
        write(self.repo, ".ekit/scenarios/FEATURES.md",
              "# Features\n\n- Add a note\n- list  notes\n- delete a note\n- export\n")
        self.scenario("add", PASSES, "add a NOTE")  # case and spacing aside, the same name
        self.scenario("tidy", PASSES, "export")  # any scenario's marker covers it, seeded or not
        self.cli("run")
        self.assertEqual(backed(self.cli("check")),
                         (0, "2 of 2 features working\nno scenario: list  notes\nno scenario: delete a note\n"))

    def test_only_top_level_bullets_outside_fences_and_comments_are_features(self):
        write(self.repo, ".ekit/scenarios/FEATURES.md",
              "\ufeff- search\n  - nested detail\n* star bullet\n````\n- fenced\n```\n~~~~\n- still fenced\n````\n"
              "~~~\n- tilde fenced\n~~~\n<!--\n- commented\n-->\n<!-- one line --> \n- \n- sort\n")
        self.scenario("tidy", PASSES)
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, "no scenario: search\nno scenario: sort\n"))

    def test_a_feature_listed_twice_is_named_once(self):
        write(self.repo, ".ekit/scenarios/FEATURES.md", "- search\n- Search\n")
        self.scenario("tidy", PASSES)
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, "no scenario: search\n"))

    def test_guide_and_features_read_past_a_bom_bytes_that_are_not_utf_8_and_spacing_inside_a_name(self):
        for name, data in ((".ekit/scenarios/GUIDE.md", b"\xef\xbb\xbf- proof: guide\n## Launch caf\xe9\n"),
                           (".ekit/scenarios/FEATURES.md", b"\xef\xbb\xbf- caf\xe9\n- Full  Text\tsearch\n- sort\n")):
            with open(os.path.join(self.repo, name), "wb") as f:
                f.write(data)
        self.scenario("guide", PASSES, "full text search")
        self.cli("run")
        self.assertEqual(backed(self.cli("check")),
                         (0, "1 of 1 features working\ndriving guide: proven by guide\n"
                             "no scenario: caf\ufffd\nno scenario: sort\n"))

    def test_a_full_pass_on_the_files_as_they_are_proves_the_guide(self):
        write(self.repo, ".ekit/scenarios/GUIDE.md", GUIDE)
        write(self.repo, ".ekit/scenarios/FEATURES.md", "- search\n")
        self.scenario("guide", PASSES)
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, "driving guide: proven by guide\nno scenario: search\n"))

    def test_a_fresh_full_run_with_a_pass_for_the_proof_proves_it_beside_another_scenarios_fail(self):
        write(self.repo, ".ekit/scenarios/GUIDE.md", GUIDE)
        self.scenario("guide", PASSES)
        self.scenario("search", FAILS, "search")
        self.cli("run")
        self.assertEqual(self.cli("check"),
                         (1, "last run FAIL\n0 of 1 features working\ndriving guide: proven by guide\n"))

    def test_the_guide_is_a_draft_naming_why_on_every_verdict(self):
        draft = "driving guide: draft (proof scenario 'guide' has no PASS in a full run on the files as they are)\n"
        cases = (
            ("no proof line", GUIDE.replace("- proof: guide\n", ""), PASSES, ("run",), None,
             (0, "driving guide: draft (no `- proof:` line)\n")),
            ("an empty proof line", GUIDE.replace("guide\n", "\n"), PASSES, ("run",), None,
             (0, "driving guide: draft (no `- proof:` line)\n")),
            ("no such scenario", GUIDE.replace("guide\n", "missing\n"), PASSES, ("run",), None,
             (0, "driving guide: draft (proof scenario 'missing' does not exist)\n")),
            ("proof failed", GUIDE, FAILS, ("run",), None, (1, "last run FAIL\n" + draft)),
            ("stale", GUIDE, PASSES, ("run",), "app.py", (1, "stale: tree changed since run\n" + draft)),
            ("partial", GUIDE, PASSES, ("run", "guide"), None,
             (1, "partial run: only 'guide' was run; run all scenarios\n" + draft)),
            ("never run", GUIDE, PASSES, (), None, (1, "no results: run scenarios\n" + draft)),
        )
        for name, guide, body, run, edit, expected in cases:
            with self.subTest(name):
                shutil.rmtree(os.path.join(os.path.realpath(self.tmp.name), "state"), ignore_errors=True)
                write(self.repo, ".ekit/scenarios/GUIDE.md", guide)
                self.scenario("guide", body)
                if run:
                    self.cli(*run)
                if edit:
                    write(self.repo, edit, "edited since the run\n")
                self.assertEqual(backed(self.cli("check")), expected)
                if edit:
                    os.remove(os.path.join(self.repo, edit))

    def test_a_proof_line_inside_a_fence_or_a_comment_is_text(self):
        write(self.repo, ".ekit/scenarios/GUIDE.md", "## Launch\n```\n- proof: guide\n```\n<!--\n- proof: guide\n-->\n")
        self.scenario("guide", PASSES)
        self.cli("run")
        self.assertEqual(backed(self.cli("check")), (0, "driving guide: draft (no `- proof:` line)\n"))

    def test_a_run_that_modified_the_repo_proves_no_guide(self):
        write(self.repo, ".ekit/scenarios/GUIDE.md", GUIDE)
        self.scenario("guide", "import os\nopen(os.path.join(os.environ['EKIT_REPO'], 'out.txt'), 'w').close()\n")
        self.cli("run")
        os.remove(os.path.join(self.repo, "out.txt"))  # the files are as they were: the run is fresh, and failed
        self.assertEqual(self.cli("check"), (1, "last run FAIL\ndriving guide: draft (proof scenario 'guide' has no "
                                                "PASS in a full run on the files as they are)\n"))


class TestPrune(unittest.TestCase):
    NOW = 1_800_000_000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = self.tmp.name
        p = mock.patch.object(scenarios.time, "time", return_value=self.NOW)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, name, age_days, is_dir=True, extra_s=0):
        p = os.path.join(self.out, name)
        if is_dir:
            os.mkdir(p)
        else:
            open(p, "w").close()
        t = self.NOW - age_days * 86400 - extra_s
        os.utime(p, (t, t))
        return p

    def test_the_window_is_keep_days_to_the_second(self):
        at, past = self.make("at", scenarios.KEEP_DAYS), self.make("past", scenarios.KEEP_DAYS, extra_s=1)
        scenarios.prune(self.out, "ccc")
        self.assertEqual((os.path.exists(at), os.path.exists(past)), (True, False))

    def test_a_dir_that_will_not_go_does_not_stop_the_run(self):
        stuck, gone = self.make("stuck", scenarios.KEEP_DAYS + 1), self.make("zgone", scenarios.KEEP_DAYS + 1)
        real = scenarios.shutil.rmtree

        def rmtree(path, ignore_errors=False):  # the filesystem refuses one directory, as a busy or foreign one would
            if path != stuck:
                return real(path, ignore_errors=ignore_errors)
            if not ignore_errors:
                raise PermissionError(13, "Permission denied", path)

        with mock.patch.object(scenarios.shutil, "rmtree", rmtree):
            scenarios.prune(self.out, "ccc")
        self.assertEqual((os.path.exists(stuck), os.path.exists(gone)), (True, False))

    def test_old_transcript_dirs_of_other_trees_go(self):
        old, kept = self.make("aaa", scenarios.KEEP_DAYS + 1), self.make("bbb", scenarios.KEEP_DAYS - 1)
        scenarios.prune(self.out, "ccc")
        self.assertEqual((os.path.exists(old), os.path.exists(kept)), (False, True))

    def test_the_current_trees_dir_stays_however_old(self):
        cur = self.make("ccc", scenarios.KEEP_DAYS * 3)
        scenarios.prune(self.out, "ccc")
        self.assertTrue(os.path.isdir(cur))

    def test_a_symlink_to_a_dir_is_left_alone(self):
        target = self.make("real", scenarios.KEEP_DAYS * 3)
        link = os.path.join(self.out, "link")
        symlink(self, target, link)
        scenarios.prune(self.out, "real")
        self.assertTrue(os.path.islink(link) and os.path.isdir(target))

    def test_files_are_never_removed(self):
        results = self.make("results.json", scenarios.KEEP_DAYS * 3, is_dir=False)
        scenarios.prune(self.out, "ccc")
        self.assertTrue(os.path.isfile(results))

class TestNextLines(unittest.TestCase):
    """#182: the runner's own output says what a verdict means and what to run next, on stderr (`next: ...`), so
    taste-it lists no verdict and an agent that calls scenarios.py directly (not through the entry command) reads
    it too. Its first comparison: head agents called scenarios.py, saw no entry command's Next line, and told the user
    to mark a criterion done on a check by hand."""

    DEBT = ("install what its line names and run it again, or list it as verification debt (`<cmd> → <reason> → "
            "<where to rerun>`). It is never a pass.")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, "app.txt", "v1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "one")
        p = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(os.path.realpath(self.tmp.name), "state")})
        p.start()
        self.addCleanup(p.stop)

    def scenario(self, sid, body, feature=None, run_file="run.py"):
        os.makedirs(os.path.join(self.repo, ".ekit", "scenarios", sid), exist_ok=True)
        marker = f"- feature: {feature}\n" if feature else ""
        write(self.repo, f".ekit/scenarios/{sid}/SCENARIO.md", f"- story: s\n{marker}")
        write(self.repo, f".ekit/scenarios/{sid}/{run_file}", body)

    def cli(self, *args):
        """(exit code, stdout, stderr) of scenarios.py, in this process"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as e:
            scenarios.main(["--repo", self.repo, *args])
        return int(e.exception.code or 0), out.getvalue(), err.getvalue()

    def no_bash(self):
        p = mock.patch.object(scenarios.shells, "find", lambda name: None)
        p.start()
        self.addCleanup(p.stop)
        self.scenario("win", "exit 0\n", feature="win", run_file="run.sh")

    def test_a_green_call_prints_no_next_line(self):
        self.scenario("lists", FAILS)
        for words in (["can-fail", "HEAD"], ["run"]):
            with self.subTest(words=words):
                code, _, err = self.cli(*words)
                self.assertEqual(code, 1 if words == ["run"] else 0)
                self.assertNotIn("next:", err)

    def test_a_scenario_that_passes_on_the_baseline_proves_nothing(self):
        self.scenario("lists", PASSES)
        self.assertEqual(self.cli("can-fail", "HEAD"), (
            1, "CANNOT FAIL lists: passes on baseline HEAD\n",
            "next: a CANNOT FAIL scenario passes without the change, so it proves nothing about it: tighten its "
            "assertion until it fails on the baseline, then run `can-fail HEAD` again. One that guards only behaviour "
            "older than the baseline may stay as it is.\n"))

    def test_a_baseline_that_cannot_be_checked_out_proves_nothing_and_no_check_by_hand_stands_in(self):
        self.scenario("lists", PASSES)
        code, out, err = self.cli("can-fail", "no-such-ref-182")
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("cannot create worktree at no-such-ref-182"), out)
        self.assertEqual(err, "next: can-fail could not check out the baseline, so nothing is proven and the criterion "
                              "is not verified: a check by hand is no `CAN-FAIL ✓`. A wrong ref: run it again with the "
                              "right one. A read-only git dir (a sandbox): run `can-fail no-such-ref-182` outside it, or "
                              "list it as verification debt (`<cmd> → <reason> → <where to rerun>`).\n")

    def test_a_scenario_this_machine_cannot_run_proves_nothing_either_way(self):
        self.no_bash()
        for words, code, line, kind in ((["can-fail", "HEAD"], 4, "N/A win: bash is not on this machine (env)", "an N/A"),
                                        (["seeded", "win"], 4, "N/A win: bash is not on this machine (env)", "an N/A"),
                                        (["run"], 1, "NOT-RUN win: bash is not on this machine (env)", "a NOT-RUN")):
            with self.subTest(words=words):
                got, out, err = self.cli(*words)
                self.assertEqual(got, code)
                self.assertIn(line, out)
                self.assertEqual(err, f"next: {kind} scenario could not run on this machine, so it proves nothing "
                                      f"either way: {self.DEBT}\n")

    def test_an_n_a_beside_a_cannot_fail_or_a_checks_nothing_yet_gets_its_own_line(self):
        """exit 1 outranks an N/A's exit 4: both lines print"""
        self.no_bash()
        self.scenario("win/lists", PASSES, feature="win")
        for words, first in ((["can-fail", "HEAD"], "next: a CANNOT FAIL scenario"),
                             (["seeded", "win"], "next: a CHECKS NOTHING YET scenario")):
            with self.subTest(words=words):
                code, _, err = self.cli(*words)
                self.assertEqual(code, 1)
                lines = err.splitlines()
                self.assertEqual(len(lines), 2, err)
                self.assertTrue(lines[0].startswith(first), err)
                self.assertTrue(lines[1].startswith("next: an N/A scenario could not run on this machine"), err)

    def test_a_check_after_a_run_this_machine_could_not_finish_names_the_blocked_report(self):
        self.no_bash()
        self.cli("run")
        code, out, err = self.cli("check")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("cannot run here: win: bash is not on this machine (env)"), out)
        self.assertEqual(err, "next: the last full run failed only on what this machine lacks: install it and run "
                              "every scenario again (`run`), or give a blocked report (`## Finish: blocked`) that "
                              "names each scenario as verification debt.\n")

    def test_a_check_after_a_failing_or_stale_run_names_no_blocked_report(self):
        """a real failure goes to failure-triage, and a run on other files proves nothing now: neither is a blocked
        report's verification debt"""
        self.scenario("lists", FAILS)
        self.cli("run")
        code, out, err = self.cli("check")
        self.assertEqual((code, out.splitlines()[0], err), (1, "last run FAIL", ""))
        shutil.rmtree(os.path.join(self.repo, ".ekit", "scenarios", "lists"))
        self.no_bash()
        self.cli("run")
        write(self.repo, "app.txt", "v2\n")
        code, out, err = self.cli("check")
        self.assertEqual((code, out, err), (1, "stale: tree changed since run\n", ""))

    def test_a_seeded_scenario_that_passes_checks_nothing_yet(self):
        self.scenario("add", PASSES, feature="add")
        self.assertEqual(self.cli("seeded", "add"), (
            1, "CHECKS NOTHING YET add: passes on the repo as it is\n",
            "next: a CHECKS NOTHING YET scenario passes before its feature exists, so it is not seeded: tighten its "
            "assertion until it fails on the repo as it is, then run `seeded add` again.\n"))

    def test_an_error_names_the_fix_and_the_same_call_again(self):
        self.scenario("add", FAILS)  # no `- feature:` line
        self.scenario("two", FAILS)
        write(self.repo, ".ekit/scenarios/two/run.sh", "exit 1\n")
        for words, line in ((["seeded", "add"], "ERROR add: SCENARIO.md has no `- feature:` line"),
                            (["can-fail", "HEAD"], "ERROR two: more than one run file")):
            with self.subTest(words=words):
                code, out, err = self.cli(*words)
                self.assertEqual(code, 2)
                self.assertIn(line, out)
                self.assertEqual(err, f"next: fix what each ERROR line names, then run `{' '.join(words)}` again.\n")


if __name__ == "__main__":
    unittest.main()
