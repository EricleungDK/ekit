"""push-gate.py as Claude Code runs it before a Bash command (PreToolUse): the payload on stdin, the verdict in the exit
code (0 let through, 2 refused) and the reason on stderr. In-process, so R3 sees each line it reaches."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

pg = _kit.load("push-gate")
tv = _kit.load("task-verify")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


MISTAKE_SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
MISTAKE = (f'result = "Mistake: {MISTAKE_SHA}: pushed without running the module test"\n'
           f'rounds = ["{MISTAKE_SHA}"]\n')
RESULT = (f'result = "No check: pushed without running the module test: a class: the gate runs it now"\n'
          f'rounds = ["{MISTAKE_SHA}"]\n')
LOG = os.path.join(".ekit", "mistakes")
PRE_PUSH = os.path.join(".ekit", "pre-push.toml")
CHECK = "test -f a.txt"
TOML = f'format = 1\n\n[[command]]\nrun = "{CHECK}"\nwhy = "#1: a.txt went missing in a push"\n'


class Gate(unittest.TestCase):
    """A repo whose main has one commit and whose branch `work` is checked out; task-verify's records in a temp state
    dir."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        env = mock.patch.dict(os.environ, {"EKIT_STATE": os.path.join(self.tmp, "state"), "EKIT_PY": "python3"})
        env.start()
        self.addCleanup(env.stop)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        write(os.path.join(self.repo, "a.txt"), "a\n")
        self.commit("base")
        git(self.repo, "checkout", "-q", "-b", "work")

    def commit(self, msg="work"):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def hook(self, command, cwd=None, tool="Bash", payload=None):
        data = payload if payload is not None else {"tool_name": tool, "tool_input": {"command": command},
                                                    "cwd": cwd or self.repo, "hook_event_name": "PreToolUse"}
        stdin = data if isinstance(data, str) else json.dumps(data)
        with mock.patch("sys.stdin", io.StringIO(stdin)):
            return _kit.run_cli([], main=lambda argv: pg.main())

    def refused(self, command, cwd=None):
        r = self.hook(command, cwd)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr.rstrip().splitlines()[-1][:13], "[ekit] Next: ", r.stderr)
        return r.stderr

    def allowed(self, command, cwd=None):
        r = self.hook(command, cwd)
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        return r.stderr

    def mistake(self, commit=True):
        write(os.path.join(self.repo, LOG, "2026-12-30-mistake-a1b2.toml"), MISTAKE)
        if commit:
            self.commit("the mistake line")

    def result(self, commit=True):
        write(os.path.join(self.repo, LOG, "2026-12-30-no-check-a1b2.toml"), RESULT)
        if commit:
            self.commit("its result")


class WhatIsAPush(Gate):
    """Only a command that pushes or merges a PR is gated; every other one passes, silent."""

    def setUp(self):
        super().setUp()
        self.mistake()

    def test_a_command_that_does_not_push_passes_silently(self):
        for cmd in ("git status", "git log --oneline -3", "echo git push", "grep -rn 'git push' docs", "ls push",
                    "git commit -m 'push it'", "gh pr view 3", "gh pr create --fill", "gh api repos/o/r/pulls/3",
                    "gh api repos/o/r/pulls/3/merge", "gh pr checks 3 --watch", "gh pr view --json mergeable",
                    "git stash push", "", "cat <<'EOF'\ngit push\nEOF"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.allowed(cmd), "")

    def test_a_push_in_any_spelling_is_refused(self):
        for cmd in ("git push", "git push origin HEAD:refs/heads/work", "git status && git push",
                    "git add -A; git push -u origin work", "true | git push", "GIT_TRACE=1 git push",
                    "env FOO=1 git push", f"git -C {self.repo} push", "git -c push.default=current push",
                    "/usr/bin/git push", "(git push)", "git --no-pager push", "git status\ngit push",
                    "git status || git push"):
            with self.subTest(cmd=cmd):
                self.assertIn("Open mistake: ", self.refused(cmd))

    def test_a_push_inside_a_wrapper_or_a_shell_string_is_refused(self):
        for cmd in ("timeout 60 git push", "timeout -s KILL -k 5 60 git push", "bash -c 'git push'",
                    "sh -c 'git push origin HEAD'", "bash -lc 'cd . && git push'", "zsh -ec \"git push\"",
                    "bash -o pipefail -c 'true | git push'", "nice git push", "nice -n 5 git push",
                    "sudo -u me git push", "env -u X git push", "env -i A=1 git push", "git \\\n  push",
                    "git -C . \\\npush origin work", "x=$((1<<2))\ngit push", "echo \"a<<b\"\ngit push",
                    "echo 'a<<b'; git push", "cat <<<word; git push", "nohup git push &", "command git push",
                    "bash -c \"bash -c 'git push'\"", "sudo -E git push", "env -i git push",
                    "sudo -E; git push", "nice --\ngit push"):
            with self.subTest(cmd=cmd):
                self.assertIn("Open mistake: ", self.refused(cmd))

    def test_words_that_only_name_a_push_pass(self):
        for cmd in ('echo "git push"', "grep 'git push' f", "git log --grep push", "git commit -m 'then git push'",
                    "git stash push", "git remote set-url --push origin x", "# git push", "true # git push",
                    "cat <<EOF\ngit push\nEOF\necho done", "cat <<-'END'\n\tgit push\n\tEND",
                    "cat > f <<\"EOF\"\ngit push\nEOF", "bash -c 'echo git push'", "bash script.sh git push",
                    "timeout 60 echo git push", "sudo -u git echo push", "sudo -- -E git push"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.allowed(cmd), "")

    def test_a_pr_merge_is_refused_as_a_push_is(self):
        for cmd in ("gh pr merge 12 --squash", "gh pr merge --merge --delete-branch",
                    "gh api -X PUT repos/o/r/pulls/12/merge", "gh api repos/o/r/pulls/12/merge -X PUT -f merge_method=squash",
                    "cd . && gh pr merge 3"):
            with self.subTest(cmd=cmd):
                self.assertIn("Open mistake: ", self.refused(cmd))

    def test_another_tool_is_not_gated(self):
        r = self.hook("git push", tool="Write")
        self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_the_push_is_judged_in_the_checkout_it_runs_in(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        git(other, "init", "-q")
        self.assertEqual(self.allowed("git push", cwd=other), "")
        self.assertIn("Open mistake: ", self.refused(f"git -C {self.repo} push", cwd=other))
        self.assertIn("Open mistake: ", self.refused(f"cd {self.repo} && git push", cwd=other))
        self.assertEqual(self.allowed(f"cd {other} && git push"), "")
        self.assertEqual(self.allowed(f"git -C {other} push"), "")


class OpenMistakes(Gate):
    def test_a_mistake_head_holds_is_open_with_the_log_gone_from_the_working_tree(self):
        self.mistake()
        os.remove(os.path.join(self.repo, LOG, "2026-12-30-mistake-a1b2.toml"))
        self.assertIn(f"Open mistake: {MISTAKE_SHA}", self.refused("git push"))

    def test_a_push_with_an_open_mistake_is_refused_naming_it(self):
        self.mistake()
        err = self.refused("git push")
        self.assertIn(f"Open mistake: {MISTAKE_SHA}: pushed without running the module test", err)
        self.assertIn("mistake-to-check", err.splitlines()[-1])
        self.assertIn(f"rule-line --repo {self.repo} --round {MISTAKE_SHA} '<result>'", err.splitlines()[-1])
        self.assertIn("commit", err.splitlines()[-1])
        self.assertIn("push again", err.splitlines()[-1])

    def test_the_next_line_starts_the_entry_command(self):
        self.mistake()
        self.assertIn(f"python3 -I {os.path.join(_kit.SCRIPTS, 'ekit.py')} rule-line".replace(os.sep, "/"),
                      self.refused("git push").splitlines()[-1].replace(os.sep, "/"))

    def test_a_push_once_the_result_is_committed_passes(self):
        self.mistake()
        self.result()
        self.assertEqual(self.allowed("git push"), "")

    def test_a_result_not_committed_closes_nothing(self):
        self.mistake()
        self.result(commit=False)
        self.assertIn(f"Open mistake: {MISTAKE_SHA}", self.refused("git push"))

    def test_a_mistake_line_not_committed_yet_is_open_too(self):
        self.mistake(commit=False)
        self.assertIn(f"Open mistake: {MISTAKE_SHA}", self.refused("git push"))

    def test_a_repo_with_no_mistake_log_passes(self):
        self.assertEqual(self.allowed("git push"), "")

    def test_a_mistake_main_already_holds_is_not_this_branchs(self):
        git(self.repo, "checkout", "-q", "main")
        self.mistake()
        git(self.repo, "checkout", "-q", "-b", "next")
        self.assertEqual(self.allowed("git push"), "")


class GitQuestions(Gate):
    """What one check of a push asks git (#361): each question once, and nothing of the branch with no entry to judge."""

    def asked(self, check, *args):
        """(what check gave, the words of each git call the kit made in it, past `git -C <repo>`)"""
        seen, run = [], subprocess.run

        def noted(argv, *a, **kw):
            seen.append(tuple(argv[3:]))
            return run(argv, *a, **kw)
        with mock.patch.object(subprocess, "run", noted):
            return check(*args), seen

    def test_a_refused_push_asks_git_no_question_twice(self):
        self.mistake()
        err, seen = self.asked(self.refused, "git push")
        self.assertIn(f"Open mistake: {MISTAKE_SHA}: ", err)
        self.assertEqual([q for q in seen if q[0] == "merge-base"], [("merge-base", "main", "HEAD")])
        self.assertEqual(sorted(seen), sorted(set(seen)))

    def test_mech_heads_question_before_a_push_asks_git_nothing_twice(self):
        self.mistake()
        ekit = pg.ekit
        found, seen = self.asked(ekit.open_mistakes, ekit.script("task-verify"), self.repo, ekit.entries(self.repo),
                                 ekit.entries(self.repo, at_head=True))
        self.assertEqual(found, [(MISTAKE_SHA, "pushed without running the module test")])
        self.assertEqual(sorted(seen), sorted(set(seen)))

    def test_an_origin_head_that_names_no_branch_is_not_looked_up(self):
        self.mistake()
        _, seen = self.asked(self.refused, "git push")
        self.assertIn(("rev-parse", "--verify", "origin/main^{commit}"), seen)
        self.assertNotIn(("rev-parse", "--verify", "^{commit}"), seen)

    def test_a_repo_with_no_entry_is_not_asked_where_the_branch_starts(self):
        said, seen = self.asked(self.allowed, "git push")
        self.assertEqual(said, "")
        self.assertIn(("ls-tree", "-z", "HEAD:.ekit/mistakes"), seen)
        self.assertEqual([q for q in seen if q[0] in ("symbolic-ref", "merge-base", "rev-list")], [])

    def test_no_entry_held_none_is_new_and_git_is_not_asked(self):
        new, seen = self.asked(pg.ekit.new_entries, tv, self.repo, {})
        self.assertEqual((new, seen), ({}, []))

    def test_an_answer_is_not_kept_for_the_next_push(self):
        self.mistake()
        self.refused("git push")
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "--ff-only", "work")
        git(self.repo, "checkout", "-q", "work")
        self.assertEqual(self.allowed("git push"), "")

    def test_an_entry_the_working_tree_changed_is_open_in_both_its_wordings(self):
        self.mistake()
        path = os.path.join(self.repo, LOG, "2026-12-30-mistake-a1b2.toml")
        write(path, MISTAKE.replace("the module test", "any test"))
        err = self.refused("git push")
        lines = [ln.strip() for ln in err.splitlines() if ln.startswith("  Open mistake: ")]
        self.assertEqual(lines, [f"Open mistake: {MISTAKE_SHA}: pushed without running any test",
                                 f"Open mistake: {MISTAKE_SHA}: pushed without running the module test"])


class PrePush(Gate):
    """.ekit/pre-push.toml as HEAD holds it: each command passed on HEAD's files, else the push is refused."""

    def pre_push(self, text=TOML, commit=True):
        write(os.path.join(self.repo, PRE_PUSH), text)
        if commit:
            self.commit("the pre-push commands")

    def run_check(self, cmd=CHECK):
        with mock.patch("sys.stderr", io.StringIO()):
            return tv.cmd_run(self.repo, [cmd])

    def test_a_command_never_run_refuses_the_push_naming_it(self):
        self.pre_push()
        err = self.refused("git push")
        self.assertIn(f"`{CHECK}`: no run recorded (it catches: #1: a.txt went missing in a push)", err)
        self.assertIn(f"task-verify --repo {self.repo} run -- '{CHECK}'`", err.splitlines()[-1])
        self.assertTrue(err.splitlines()[-1].endswith("then push again."), err)

    def test_a_command_that_passed_on_the_files_at_head_lets_the_push_through(self):
        self.pre_push()
        self.assertEqual(self.run_check(), 0)
        self.assertEqual(self.allowed("git push"), "")
        self.assertEqual(self.allowed("gh pr merge 4 --squash"), "")

    def test_a_pass_on_files_not_committed_yet_does_not_count_once_they_are(self):
        """a command may judge the commit (R2 reads --head HEAD), not the files: a pass while HEAD was another commit
        says nothing of the one that holds those files now"""
        self.pre_push()
        write(os.path.join(self.repo, "c.txt"), "c\n")
        self.assertEqual(self.run_check(), 0)
        self.commit("c")
        err = self.refused("git push")
        self.assertIn(f"`{CHECK}`: its pass ran on files HEAD did not hold then", err)
        self.assertIn(f"run -- '{CHECK}'", err.splitlines()[-1])

    def test_a_run_again_on_the_clean_commit_counts(self):
        self.pre_push()
        write(os.path.join(self.repo, "c.txt"), "c\n")
        self.run_check()
        self.commit("c")
        self.run_check()
        self.assertEqual(self.allowed("git push"), "")

    def test_a_pass_recorded_by_an_older_task_verify_does_not_count(self):
        self.pre_push()
        self.run_check()
        path = os.path.join(tv.store(self.repo), "verify.json")
        with open(path) as f:
            runs = json.load(f)
        for r in runs:
            r.pop("head_tree", None)
        with open(path, "w") as f:
            json.dump(runs, f)
        self.assertIn("its pass ran on files HEAD did not hold then", self.refused("git push"))

    def test_a_failed_run_refuses_the_push(self):
        self.pre_push(TOML.replace(CHECK, "test -f b.txt"))
        self.assertEqual(self.run_check("test -f b.txt"), 1)
        self.assertIn("`test -f b.txt`: the run exited 1", self.refused("git push"))

    def test_a_pass_on_other_files_refuses_the_push(self):
        self.pre_push()
        self.run_check()
        write(os.path.join(self.repo, "c.txt"), "c\n")
        self.commit("more work")
        self.assertIn(f"`{CHECK}`: no run on the files at HEAD", self.refused("git push"))

    def test_a_pass_on_files_head_does_not_hold_refuses_the_push(self):
        self.pre_push()
        write(os.path.join(self.repo, "c.txt"), "not committed\n")
        self.run_check()
        self.assertIn(f"`{CHECK}`: no run on the files at HEAD", self.refused("git push"))

    def test_a_pass_of_a_command_declared_to_cover_it_counts(self):
        self.pre_push()
        with mock.patch("sys.stderr", io.StringIO()):
            tv.cmd_covers(self.repo, CHECK, ["test -f a.txt && true"])
        self.run_check("test -f a.txt && true")
        self.assertEqual(self.allowed("git push"), "")

    def test_a_file_head_does_not_hold_asks_nothing(self):
        self.pre_push(commit=False)
        self.assertEqual(self.allowed("git push"), "")

    def test_each_command_is_named_and_both_kinds_of_work_end_in_one_next_line(self):
        self.pre_push(TOML + '\n[[command]]\nrun = "test -f d.txt"\nwhy = "#2"\n')
        self.mistake()
        err = self.refused("git push")
        self.assertIn(f"`{CHECK}`: no run recorded", err)
        self.assertIn("`test -f d.txt`: no run recorded (it catches: #2)", err)
        self.assertIn("Open mistake: ", err)
        self.assertEqual(err.count("[ekit] Next: "), 1, err)
        last = err.splitlines()[-1]
        self.assertIn("rule-line", last)
        self.assertIn("run -- 'test -f d.txt'", last)

    def test_a_command_holding_a_quote_is_quoted_for_the_shell(self):
        self.pre_push("format = 1\n[[command]]\nrun = \"test -f 'a.txt'\"\nwhy = \"#3\"\n")
        last = self.refused("git push").splitlines()[-1]
        self.assertIn("run -- 'test -f '\"'\"'a.txt'\"'\"''", last)


BAD = {
    "format = 1\n[[command]\nrun = 'x'\n": None,
    "[[command]]\nrun = 'x'\nwhy = 'y'\n": "does not read: it has no `format = 1`",
    "format = 2\n": "`format = 2`",
    "format = true\n": "`format = True`",
    "format = '1'\n": "`format = '1'`",
    "format = 1\nrules = []\n": "unknown key `rules`",
    "format = 1\ncommand = 'x'\n": "`command` is not a list of `[[command]]` tables",
    "format = 1\ncommand = ['x']\n": "`command` is not a list of `[[command]]` tables",
    "format = 1\n[[command]]\nwhy = 'y'\n": "command 1: `run` is no text",
    "format = 1\n[[command]]\nrun = 'x'\nwhy = '  '\n": "command 1: `why` is no text",
    "format = 1\n[[command]]\nrun = 3\nwhy = 'y'\n": "command 1: `run` is no text",
    "format = 1\n[[command]]\nrun = 'x'\nwhy = 'y'\n[[command]]\ncmd = 'x'\n": "command 2: unknown key `cmd`",
}


class Malformed(Gate):
    said_otherwise = {}  # {text: what this reader says of it, where BAD's words are tomllib's}

    def check_refusals(self):
        for text, said in BAD.items():
            said = self.said_otherwise.get(text, said)
            with self.subTest(text=text):
                write(os.path.join(self.repo, PRE_PUSH), text)
                self.commit()
                err = self.refused("git push")
                self.assertIn(f"{PRE_PUSH} at HEAD does not read: ", err)
                if said:
                    self.assertIn(said, err)
                self.assertIn(f"fix {PRE_PUSH}", err.splitlines()[-1])

    def test_a_file_that_does_not_read_refuses_the_push_saying_what_is_wrong(self):
        self.check_refusals()

    def test_bytes_that_are_no_utf8_refuse_the_push(self):
        os.makedirs(os.path.join(self.repo, ".ekit"))
        with open(os.path.join(self.repo, PRE_PUSH), "wb") as f:
            f.write(b"format = 1\n# \xff\n")
        self.commit()
        self.assertIn("does not read: ", self.refused("git push"))

    def test_an_empty_list_of_commands_asks_nothing(self):
        write(os.path.join(self.repo, PRE_PUSH), "# nothing yet\nformat = 1\n")
        self.commit()
        self.assertEqual(self.allowed("git push"), "")


@mock.patch.object(pg, "tomllib", None)
class OldPython(Malformed):
    """python 3.9 and 3.10 have no tomllib: the file's own shape is read without it, as strictly."""

    said_otherwise = {"format = true\n": "line 1: `true` is no whole number or one-line string",
                      "format = 1\nrules = []\n": "line 2: `[]` is no whole number or one-line string",
                      "format = 1\ncommand = ['x']\n": "line 2: `['x']` is no whole number or one-line string"}

    def test_the_file_shape_reads_without_tomllib(self):
        text = ("# the commands\nformat = 1  # the only one\n\n[[command]]  # first\n"
                "run = 'test -f a.txt'  # literal\nwhy = \"#1: a \\\"quoted\\\" why\" # basic\n"
                "  [[ command ]]\n  run=\"true\"\n  why = 'w'\n")
        self.assertEqual(pg.commands_of(text.encode()),
                         ([("test -f a.txt", '#1: a "quoted" why'), ("true", "w")], None))

    def test_what_the_old_reader_refuses(self):
        for text, said in (("format = 1\nformat = 1\n", "line 2: `format` is given twice"),
                           ("format = 1\nrun = 'x' y\n", "line 2: `'x' y` is no whole number"),
                           ("format = 1\nrun = \"x\n", "line 2: `\"x` is no whole number"),
                           ("format = 1\nrun = 'x\n", "line 2: `'x` is no whole number"),
                           ("format = 1\nrun = [1]\n", "line 2: `[1]` is no whole number"),
                           ("format = 1\nrun = \"\"\"x\"\"\"\n", "is no whole number"),
                           ("format = 1\n[table]\n", "line 2: not `key = value` or `[[command]]`"),
                           ("format = 1\ncommand = 1\n[[command]]\n", "line 3: `command` is a key and a table"),
                           ("format = 1\nrun = 7 # n\nwhy = 1x\n", "line 3: `1x` is no whole number")):
            with self.subTest(text=text):
                _, wrong = pg.commands_of(text.encode())
                self.assertIn(said, wrong or "")


def mistake_entry(sha, text):
    return f'result = "Mistake: {sha}: {text}"\nrounds = ["{sha}"]\n'


class StaleDefaultBranch(Gate):
    """An entry is the branch's only when a commit of HEAD's first-parent chain since the merge-base added it: one a
    merge brought in is main's, whatever the refs here say. main merged a mistake still open (as the loop did),
    origin/main here is from before that, and the branch merged main."""

    def setUp(self):
        super().setUp()
        self.old = git(self.repo, "rev-parse", "main")
        git(self.repo, "checkout", "-q", "main")
        self.mistake()
        git(self.repo, "update-ref", "refs/remotes/origin/main", self.old)
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(self.repo, "checkout", "-q", "-b", "feat", self.old)
        write(os.path.join(self.repo, "x.txt"), "x\n")
        self.commit("feat")
        self.merge_main()

    def merge_main(self):
        git(self.repo, "merge", "-q", "--no-edit", "main")

    def own_mistake(self, sha, text):
        write(os.path.join(self.repo, LOG, f"2026-12-30-mistake-{sha[:4]}.toml"), mistake_entry(sha, text))
        self.commit(f"the branch's own mistake {sha[:4]}")

    def test_main_s_own_mistakes_do_not_refuse_a_branch_behind_a_stale_origin(self):
        self.assertEqual(self.allowed("git push"), "")

    def test_with_no_local_main_main_s_mistakes_are_still_main_s(self):
        git(self.repo, "branch", "-q", "-D", "main")
        self.assertEqual(self.allowed("git push"), "")

    def test_the_branch_s_own_mistake_is_refused_naming_it_alone(self):
        git(self.repo, "branch", "-q", "-D", "main")
        self.own_mistake("f" * 40, "the branch's own")
        err = self.refused("git push")
        self.assertIn("Open mistake: " + "f" * 40, err)
        self.assertNotIn(f"Open mistake: {MISTAKE_SHA}", err)

    def test_a_local_main_moved_onto_the_branch_hides_nothing(self):
        self.own_mistake("e" * 40, "the branch's own")
        git(self.repo, "branch", "-f", "main", "feat")
        self.assertIn("Open mistake: " + "e" * 40, self.refused("git push"))

    def test_a_mistake_first_committed_in_the_branch_s_merge_commit_is_the_branch_s(self):
        git(self.repo, "checkout", "-q", "main")
        write(os.path.join(self.repo, LOG, "2026-12-30-mistake-cccc.toml"), mistake_entry("c" * 40, "main's second"))
        self.commit("main's second mistake")
        git(self.repo, "checkout", "-q", "feat")
        write(os.path.join(self.repo, LOG, "2026-12-30-mistake-bbbb.toml"), mistake_entry("b" * 40, "swept one"))
        git(self.repo, "merge", "-q", "--no-commit", "--no-ff", "main")
        self.commit("Merge main")
        git(self.repo, "branch", "-q", "-D", "main")
        err = self.refused("git push")
        self.assertIn("Open mistake: " + "b" * 40, err)
        self.assertNotIn("Open mistake: " + "c" * 40, err)
        self.assertNotIn(f"Open mistake: {MISTAKE_SHA}", err)

    def test_a_rebased_branch_s_own_mistake_is_refused(self):
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        self.own_mistake("a" * 40, "before the rebase")
        git(self.repo, "rebase", "-q", "main")
        git(self.repo, "branch", "-q", "-D", "main")
        err = self.refused("git push")
        self.assertIn("Open mistake: " + "a" * 40, err)

    def test_a_branch_that_merged_main_twice_is_refused_for_its_own_mistake_alone(self):
        self.own_mistake("d" * 40, "between the merges")
        git(self.repo, "checkout", "-q", "main")
        write(os.path.join(self.repo, LOG, "2026-12-30-mistake-cccc.toml"), mistake_entry("c" * 40, "main's second"))
        self.commit("main's second mistake")
        git(self.repo, "checkout", "-q", "feat")
        self.merge_main()
        git(self.repo, "branch", "-q", "-D", "main")
        err = self.refused("git push")
        self.assertIn("Open mistake: " + "d" * 40, err)
        self.assertNotIn("Open mistake: " + "c" * 40, err)
        self.assertNotIn(f"Open mistake: {MISTAKE_SHA}", err)


class NotARepo(Gate):
    def test_a_push_outside_any_repo_passes(self):
        out = os.path.join(self.tmp, "plain")
        os.makedirs(out)
        self.assertEqual(self.allowed("git push", cwd=out), "")

    def test_a_folder_that_does_not_exist_passes(self):
        self.assertEqual(self.allowed("git push", cwd=os.path.join(self.tmp, "gone")), "")


class FailOpen(Gate):
    def test_a_payload_that_is_no_json_passes_with_one_note(self):
        r = self.hook(None, payload="not json")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("push gate", r.stderr)

    def test_a_payload_without_a_command_passes_silently(self):
        for payload in ({}, {"tool_name": "Bash"}, {"tool_name": "Bash", "tool_input": "git push"},
                        {"tool_name": "Bash", "tool_input": {"command": 3}}, []):
            with self.subTest(payload=payload):
                self.assertEqual(self.hook(None, payload=payload), (0, "", ""))

    def test_the_kits_own_error_lets_the_push_through_with_one_note_and_no_traceback(self):
        self.mistake()
        with mock.patch.object(pg, "reasons", side_effect=RuntimeError("boom")):
            r = self.hook("git push")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("boom", r.stderr)
        self.assertIn("let through", r.stderr)

    def test_a_command_the_shell_cannot_split_is_read_word_by_word(self):
        self.mistake()
        self.assertIn("Open mistake: ", self.refused("git push 'unbalanced"))
        self.assertEqual(self.allowed("echo 'unbalanced git push"), "")


class AsTheHookRunsIt(Gate):
    """The script itself, started as hooks.json starts it: its exit code is the hook's verdict."""

    def run_script(self, command):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo})
        return subprocess.run([sys.executable, "-I", os.path.join(_kit.SCRIPTS, "push-gate.py")], input=payload,
                              capture_output=True, text=True)

    def test_a_refusal_is_exit_2_and_a_command_that_does_not_push_exit_0(self):
        self.mistake()
        r = self.run_script("git push")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn(f"Open mistake: {MISTAKE_SHA}", r.stderr)
        self.assertEqual(self.run_script("git status").returncode, 0)


class EkitsOwnFile(unittest.TestCase):
    """ekit's own .ekit/pre-push.toml reads with and without tomllib: a file that does not read refuses every push."""

    def test_it_reads_and_names_the_cheap_checks(self):
        with open(os.path.join(_kit.ROOT, PRE_PUSH), "rb") as f:
            raw = f.read()
        for reader in (pg.tomllib, None):
            with self.subTest(tomllib=reader is not None), mock.patch.object(pg, "tomllib", reader):
                cmds, wrong = pg.commands_of(raw)
                self.assertIsNone(wrong)
                self.assertIn("bash tests/mech-modules.test.sh", [run for run, _ in cmds])
                self.assertTrue(any(run.startswith("python3 scripts/mech-review.py r2 ") for run, _ in cmds), cmds)


if __name__ == "__main__":
    unittest.main()
