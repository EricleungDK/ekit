"""scripts/orch-status.py (#38): "is it stuck?" for agent worktrees in one call.

main(argv, run=..., procs=...) in this process. git runs for real on throwaway repos (a pushed branch is a bare remote);
`gh` and the process list are fakes. The process readers are tested on a fake /proc and fake ps / powershell output."""
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse

import _kit

st = _kit.load("orch-status")


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def write(repo, rel, text="x\n"):
    p = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", newline="\n") as f:
        f.write(text)


def run_(name, status, conclusion=None):
    """A check run as REST's commits/<sha>/check-runs lists it."""
    return {"name": name, "status": status, "conclusion": conclusion}


def status_(context, state):
    """A commit status as REST's commits/<sha>/status lists it (the latest per context)."""
    return {"context": context, "state": state}


class Repos(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        self.wt = os.path.join(self.tmp, "wt-agent-7")
        os.makedirs(self.wt)
        git(self.wt, "init", "-q", "-b", "main")
        git(self.wt, "remote", "add", "origin", self.remote)
        write(self.wt, "a.py")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "base")
        git(self.wt, "push", "-q", "origin", "main")
        git(self.wt, "checkout", "-q", "-b", "agent/x")
        # GitHub as REST shows it (#169): the branch's PRs, then the PR head's check runs and commit statuses.
        self.pulls = [{"number": 9, "state": "open", "head": {"sha": "abc123", "ref": "agent/x"}}]
        self.check_runs = [run_("a", "completed", "success"), run_("b", "completed", "failure")]
        self.statuses = [status_("c", "pending"), status_("d", "success")]
        self.gh_rc, self.gh_err = 0, ""
        self.gh_fail = {}  # endpoint path suffix -> (rc, stderr)
        self.procs = []
        self.gh_calls = []

    def commit(self, msg, rel="a.py", text=None):
        write(self.wt, rel, text or msg + "\n")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", msg)

    def fake_run(self, argv, env=None, cwd=None):
        if argv[0] == "gh":
            self.gh_calls.append((list(argv), cwd))
            return self.fake_gh_api(argv)
        return st.run_cmd(argv, env, cwd)

    def fake_gh_api(self, argv):
        """`gh api <endpoint>` against self.pulls / check_runs / statuses, paged as GitHub pages (per_page, page)."""
        if self.gh_rc != 0:
            return self.gh_rc, "", self.gh_err
        self.assertEqual(argv[:2], ["gh", "api"])
        path, _, query = argv[2].partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        for suffix, (rc, err) in self.gh_fail.items():
            if path.endswith(suffix):
                return rc, "", err
        if path == "repos/{owner}/{repo}/pulls":
            return 0, json.dumps(self.pulls), ""
        per, page = int(q["per_page"]), int(q["page"])
        if path.endswith("/check-runs"):
            items = self.check_runs[(page - 1) * per:page * per]
            return 0, json.dumps({"total_count": len(self.check_runs), "check_runs": items}), ""
        if path.endswith("/status"):
            items = self.statuses[(page - 1) * per:page * per]
            return 0, json.dumps({"state": "pending", "total_count": len(self.statuses), "statuses": items}), ""
        self.fail(f"unexpected gh call: {argv}")

    def status(self, *wts):
        r = _kit.run_cli(list(wts or [self.wt]), main=lambda a: st.main(a, run=self.fake_run, procs=lambda: self.procs))
        return r


class Commits(Repos):
    def test_commits_ahead_of_the_pushed_branch(self):
        self.commit("one")
        git(self.wt, "push", "-q", "-u", "origin", "agent/x")
        self.commit("two")
        self.commit("three")
        r = self.status()
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], f"{self.wt} [agent/x]")
        self.assertIn("  commits: 2 ahead of origin/agent/x", out)

    def test_pushed_without_upstream_uses_the_remote_branch(self):
        self.commit("one")
        git(self.wt, "push", "-q", "origin", "agent/x")
        self.commit("two")
        self.assertIn("  commits: 1 ahead of origin/agent/x", self.status().stdout.splitlines())

    def test_up_to_date(self):
        self.commit("one")
        git(self.wt, "push", "-q", "-u", "origin", "agent/x")
        self.assertIn("  commits: 0 ahead of origin/agent/x (all pushed)", self.status().stdout.splitlines())

    def test_never_pushed_counts_from_origin_main(self):
        self.commit("one")
        self.commit("two")
        self.assertIn("  commits: not pushed; 2 ahead of origin/main", self.status().stdout.splitlines())

    def test_never_pushed_and_no_origin_main(self):
        git(self.wt, "remote", "remove", "origin")
        self.assertIn("  commits: not pushed (no origin/main)", self.status().stdout.splitlines())

    def test_last_commit_age_and_subject(self):
        self.commit("fix the parser")
        line = [x for x in self.status().stdout.splitlines() if x.startswith("  last commit: ")][0]
        self.assertTrue(line.endswith(" ago: fix the parser"), line)


class Dirty(Repos):
    def test_clean(self):
        self.assertIn("  dirty: none", self.status().stdout.splitlines())

    def test_dirty_files_are_counted_and_named(self):
        write(self.wt, "a.py", "changed\n")
        write(self.wt, "new.py")
        self.assertIn("  dirty: 2 file(s): a.py, new.py", self.status().stdout.splitlines())

    def test_five_dirty_files_are_all_named_with_none_more(self):
        for i in range(5):
            open(os.path.join(self.wt, f"f{i}.txt"), "w").close()
        self.assertIn("  dirty: 5 file(s): f0.txt, f1.txt, f2.txt, f3.txt, f4.txt", self.status().stdout.splitlines())

    def test_many_dirty_files_are_cut_at_five(self):
        for i in range(7):
            write(self.wt, f"f{i}.py")
        self.assertIn("  dirty: 7 file(s): f0.py, f1.py, f2.py, f3.py, f4.py (+2 more)", self.status().stdout.splitlines())


class Processes(Repos):
    def test_live_test_processes_in_the_worktree(self):
        self.procs = [
            {"pid": 11, "age": "4m", "cwd": self.wt, "cmd": "python3 -m pytest tests/py"},
            {"pid": 12, "age": "1m", "cwd": "/elsewhere", "cmd": "mutmut run"},
            {"pid": 13, "age": "9m", "cwd": None, "cmd": f"bash verify-wsl.sh {self.wt} 'bash tests/run.sh'"},
            {"pid": 14, "age": None, "cwd": None,
             "cmd": "python3 -m mutmut run --max-children 4 in /home/u/.cache/ekit-verify/wt-agent-7"},
            {"pid": 15, "age": "2m", "cwd": self.wt, "cmd": "vim a.py"},
            {"pid": 16, "age": None, "cwd": None, "cmd": "python3 -m pytest " + os.path.join(self.wt, "tests")},
        ]
        out = self.status().stdout.splitlines()
        i = out.index("  processes: 4 live")
        self.assertEqual(out[i + 1:i + 5], [
            "    pid 11 (4m) python3 -m pytest tests/py",
            f"    pid 13 (9m) bash verify-wsl.sh {self.wt} 'bash tests/run.sh'",
            "    pid 14 python3 -m mutmut run --max-children 4 in /home/u/.cache/ekit-verify/wt-agent-7",
            "    pid 16 python3 -m pytest " + os.path.join(self.wt, "tests"),
        ])

    def test_the_wsl_snapshot_clone_counts_as_a_whole_component(self):
        """verify-wsl runs the suites in ~/.cache/ekit-verify/<worktree basename>."""
        self.procs = [{"pid": 31, "age": None, "cwd": "/home/u/.cache/ekit-verify/wt-agent-7/tests", "cmd": "pytest"},
                      {"pid": 32, "age": None, "cwd": "/home/u/.cache/ekit-verify/wt-agent-77", "cmd": "pytest"},
                      {"pid": 33, "age": None, "cwd": None, "cmd": "pytest /x/wt-agent-7/tests"}]
        out = self.status().stdout.splitlines()
        self.assertIn("  processes: 1 live", out)
        self.assertIn("    pid 31 pytest", out)

    def test_drive_paths_match_in_any_case(self):
        p = {"pid": 5, "age": None, "cwd": None, "cmd": "pytest c:\\users\\E\\WT-agent-7\\tests"}
        self.assertTrue(st.names(p, "C:\\Users\\e\\wt-agent-7"))
        self.assertFalse(st.names({"pid": 5, "age": None, "cwd": None, "cmd": "pytest /home/E/wt"}, "/home/e/wt"))

    def test_shell_punctuation_ends_a_path(self):
        wt = "C:\\Users\\e\\ekit"
        for cmd in ("cd /mnt/c/Users/e/ekit&&pytest", "(C:/Users/e/ekit) pytest", "pytest C:/Users/e/ekit|tee",
                    "pytest C:/Users/e/ekit>log", "pytest C:/Users/e/ekit,x"):
            self.assertTrue(st.names({"pid": 1, "age": None, "cwd": None, "cmd": cmd}, wt), cmd)

    def test_a_worktree_path_inside_a_longer_name_is_not_a_match(self):
        self.procs = [{"pid": 1, "age": "1m", "cwd": self.wt + "7", "cmd": f"pytest {self.wt}7/tests"}]
        self.assertIn("  processes: none", self.status().stdout.splitlines())

    def test_a_process_belongs_to_the_deepest_worktree_only(self):
        nested = os.path.join(self.wt, ".claude", "worktrees", "n1")
        git(self.wt, "worktree", "add", "-q", "-b", "agent/n1", nested)
        self.procs = [{"pid": 21, "age": "1m", "cwd": nested, "cmd": "python3 -m pytest"},
                      {"pid": 22, "age": "1m", "cwd": None, "cmd": f"mutmut run {nested}"},
                      {"pid": 23, "age": "1m", "cwd": self.wt, "cmd": "python3 -m pytest"}]
        out = self.status(self.wt, nested).stdout.splitlines()
        i, j = out.index(f"{self.wt} [agent/x]"), out.index(f"{nested} [agent/n1]")
        self.assertEqual([x for x in out[i:j] if x.startswith("    pid")], ["    pid 23 (1m) python3 -m pytest"])
        self.assertEqual([x for x in out[j:] if x.startswith("    pid")],
                         ["    pid 21 (1m) python3 -m pytest", f"    pid 22 (1m) mutmut run {nested}"])

    def test_path_forms_cover_windows_git_bash_and_wsl(self):
        self.assertEqual(st.path_forms("C:\\Users\\e\\wt"),
                         ["C:\\Users\\e\\wt", "C:/Users/e/wt", "/c/Users/e/wt", "/mnt/c/Users/e/wt"])
        self.assertEqual(st.path_forms("/home/e/wt"), ["/home/e/wt"])

    def test_a_windows_worktree_named_in_git_bash_form_is_a_match(self):
        p = {"pid": 5, "age": None, "cwd": None, "cmd": "bash verify-wsl.sh /c/Users/e/wt-agent-7 'bash tests/run.sh'"}
        self.assertTrue(st.names(p, "C:\\Users\\e\\wt-agent-7"))
        self.assertFalse(st.names(p, "C:\\Users\\e\\wt-agent"))

    def test_a_long_command_is_cut(self):
        self.procs = [{"pid": 1, "age": "1m", "cwd": self.wt, "cmd": "pytest " + "x" * 300}]
        line = [x for x in self.status().stdout.splitlines() if x.startswith("    pid 1 ")][0]
        self.assertEqual(len(line), len("    pid 1 (1m) ") + 120)
        self.assertTrue(line.endswith("..."))

    def test_no_process_list_is_a_note_not_a_crash(self):
        self.procs = "unavailable on this host (no /proc, ps or powershell)"
        self.assertIn("  processes: unavailable on this host (no /proc, ps or powershell)", self.status().stdout.splitlines())


class Ci(Repos):
    PULLS = "repos/{owner}/{repo}/pulls?head={owner}:agent/x&state=all&per_page=100"

    def test_ci_counts_by_bucket(self):
        """Check runs and commit statuses merged, as `gh pr checks` lists both (#169), read by the PR's head commit."""
        out = self.status().stdout.splitlines()
        self.assertIn("  CI: 2 pass, 1 fail, 1 pending", out)
        self.assertEqual(self.gh_calls, [
            (["gh", "api", self.PULLS], self.wt),
            (["gh", "api", "repos/{owner}/{repo}/commits/abc123/check-runs?per_page=100&page=1"], self.wt),
            (["gh", "api", "repos/{owner}/{repo}/commits/abc123/status?per_page=100&page=1"], self.wt),
        ])

    def test_pending_checks_exit_8_still_count(self):
        """`gh pr checks` exited 8 with checks pending; REST has no such exit: a queued or running check is pending."""
        self.check_runs = [run_("a", "completed", "success"), run_("b", "completed", "failure"), run_("c", "in_progress")]
        self.statuses = [status_("d", "success")]
        self.assertIn("  CI: 2 pass, 1 fail, 1 pending", self.status().stdout.splitlines())

    def test_states_map_to_the_buckets_gh_pr_checks_shows(self):
        """gh's own mapping (pkg/cmd/pr/checks/aggregate.go): a completed run by its conclusion, any other by its status;
        a commit status by its state."""
        cases = [
            (run_("r", "completed", "success"), "pass"),
            (run_("r", "completed", "failure"), "fail"),
            (run_("r", "completed", "timed_out"), "fail"),
            (run_("r", "completed", "action_required"), "fail"),
            (run_("r", "completed", "cancelled"), "cancel"),
            (run_("r", "completed", "skipped"), "skipping"),
            (run_("r", "completed", "neutral"), "skipping"),
            (run_("r", "completed", "stale"), "pending"),
            (run_("r", "queued"), "pending"),
            (run_("r", "in_progress"), "pending"),
            (run_("r", "waiting"), "pending"),
            (status_("s", "success"), "pass"),
            (status_("s", "failure"), "fail"),
            (status_("s", "error"), "fail"),
            (status_("s", "pending"), "pending"),
        ]
        for check, bucket in cases:
            with self.subTest(check=check):
                self.check_runs = [check] if "status" in check else []
                self.statuses = [check] if "context" in check else []
                self.gh_calls = []
                self.assertIn(f"  CI: 1 {bucket}", self.status().stdout.splitlines())

    def test_the_buckets_are_named_in_one_order_whatever_order_the_checks_have(self):
        ends = ("cancelled", "skipped", "stale", "failure", "success", "neutral")
        self.check_runs = [run_(e, "completed", e) for e in ends]
        self.statuses = []
        self.assertIn("  CI: 1 pass, 1 fail, 1 pending, 2 skipping, 1 cancel", self.status().stdout.splitlines())

    def test_every_page_is_read(self):
        self.check_runs = [run_(f"r{i}", "completed", "success") for i in range(230)]
        self.statuses = [status_(f"s{i}", "failure") for i in range(100)]
        out = self.status().stdout.splitlines()
        self.assertIn("  CI: 230 pass, 100 fail", out)
        pages = [c[0][2].rsplit("/", 1)[1] for c in self.gh_calls[1:]]
        self.assertEqual(pages, ["check-runs?per_page=100&page=1", "check-runs?per_page=100&page=2",
                                 "check-runs?per_page=100&page=3", "status?per_page=100&page=1",
                                 "status?per_page=100&page=2"])

    def test_the_open_pr_is_read_before_a_closed_one(self):
        self.pulls = [{"number": 8, "state": "closed", "head": {"sha": "old0", "ref": "agent/x"}},
                      {"number": 9, "state": "open", "head": {"sha": "new1", "ref": "agent/x"}}]
        self.status()
        self.assertIn("commits/new1/check-runs", self.gh_calls[1][0][2])

    def test_a_closed_pr_still_shows_its_checks(self):
        self.pulls = [{"number": 8, "state": "closed", "head": {"sha": "old0", "ref": "agent/x"}}]
        self.assertIn("  CI: 2 pass, 1 fail, 1 pending", self.status().stdout.splitlines())
        self.assertIn("commits/old0/check-runs", self.gh_calls[1][0][2])

    def test_no_checks_yet(self):
        self.check_runs, self.statuses = [], []
        self.assertIn("  CI: no checks yet", self.status().stdout.splitlines())

    def test_no_pr(self):
        self.pulls = []
        self.assertIn('  CI: no PR (no pull requests found for branch "agent/x")', self.status().stdout.splitlines())
        self.assertEqual(len(self.gh_calls), 1)

    def test_pr_lookup_failure_reads_as_no_pr(self):
        self.gh_rc, self.gh_err = 1, "HTTP 404: Not Found\n"
        self.assertIn("  CI: no PR (HTTP 404: Not Found)", self.status().stdout.splitlines())

    def test_checks_unreadable(self):
        cases = [
            ("/check-runs", 1, "  CI: checks unreadable (HTTP 502: Bad Gateway)", 2),
            ("/status", 1, "  CI: checks unreadable (HTTP 502: Bad Gateway)", 3),
            ("/check-runs", 127, "  CI: gh unavailable (HTTP 502: Bad Gateway)", 2),
        ]
        for suffix, rc, line, calls in cases:
            with self.subTest(suffix=suffix, rc=rc):
                self.gh_fail, self.gh_calls = {suffix: (rc, "HTTP 502: Bad Gateway\n")}, []
                self.assertIn(line, self.status().stdout.splitlines())
                self.assertEqual(len(self.gh_calls), calls)  # a failed read stops there

    def test_gh_missing(self):
        self.gh_rc, self.gh_err = 127, "gh: not found\n"
        self.assertIn("  CI: gh unavailable (gh: not found)", self.status().stdout.splitlines())

    def test_detached_head_says_so_and_looks_up_no_pr(self):
        self.commit("one")
        git(self.wt, "checkout", "-q", "--detach")
        short = git(self.wt, "rev-parse", "--short", "HEAD")
        out = self.status().stdout.splitlines()
        self.assertEqual(out[0], f"{self.wt} [detached at {short}]")
        self.assertIn("  commits: detached HEAD (no branch to compare)", out)
        self.assertIn("  CI: no PR lookup (detached HEAD)", out)
        self.assertEqual(self.gh_calls, [])


class Index(Repos):
    def test_the_index_is_not_rewritten(self):
        """git status refreshes a stale index and takes index.lock: it could collide with the agent's own commit."""
        later = os.path.getmtime(os.path.join(self.wt, "a.py")) + 100
        os.utime(os.path.join(self.wt, "a.py"), (later, later))  # stat data stale: a plain status rewrites the index
        index = os.path.join(self.wt, ".git", "index")
        before = (os.path.getmtime(index), open(index, "rb").read())
        self.status()
        self.assertEqual((os.path.getmtime(index), open(index, "rb").read()), before)


class Args(Repos):
    def test_several_worktrees_and_a_bad_one(self):
        bad = os.path.join(self.tmp, "nope")
        os.makedirs(bad)
        r = self.status(self.wt, bad)
        self.assertEqual(r.returncode, 2)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], f"{self.wt} [agent/x]")
        self.assertTrue(any(x.startswith(f"{bad}: not a git worktree (") for x in out), out)

    def test_a_subdir_gets_a_note_naming_the_top_level(self):
        sub = os.path.join(self.wt, "src")
        os.makedirs(sub)
        out = self.status(sub).stdout.splitlines()
        self.assertIn(f"  note: not a worktree's top level (top: {self.wt})", out)

    def test_no_worktree_is_a_usage_error(self):
        r = _kit.run_cli([], main=lambda a: st.main(a, run=self.fake_run, procs=lambda: []))
        self.assertEqual(r.returncode, 2)

    def test_procs_are_read_once_for_all_worktrees(self):
        n = []

        def procs():
            n.append(1)
            return []

        _kit.run_cli([self.wt, self.wt], main=lambda a: st.main(a, run=self.fake_run, procs=procs))
        self.assertEqual(n, [1])


class Readers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name

    def proc(self, pid, cmd, start_ticks):
        d = os.path.join(self.root, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, "cmdline"), "wb") as f:
            f.write(b"\0".join(x.encode() for x in cmd) + b"\0")
        fields = [str(pid), "(x y)", "S"] + ["0"] * 18 + [str(start_ticks)] + ["0"] * 10
        with open(os.path.join(d, "stat"), "w") as f:
            f.write(" ".join(fields))

    def test_proc_reads_cmdline_age_and_cwd(self):
        with open(os.path.join(self.root, "uptime"), "w") as f:
            f.write("1000.50 3.0\n")
        self.proc(42, ["python3", "-m", "pytest"], 100 * 700)
        self.proc(43, ["mutmut", "run"], 100 * 995)
        os.makedirs(os.path.join(self.root, "self"))
        os.makedirs(os.path.join(self.root, "44"))  # gone mid-read: no cmdline
        got = sorted(st.proc_list(self.root, ticks=100), key=lambda p: p["pid"])
        self.assertEqual([(p["pid"], p["age"], p["cmd"]) for p in got],
                         [(42, "5m", "python3 -m pytest"), (43, "5s", "mutmut run")])

    def test_proc_cwd_is_the_cwd_link_or_none(self):
        with open(os.path.join(self.root, "uptime"), "w") as f:
            f.write("10 1\n")
        self.proc(7, ["pytest"], 0)
        self.proc(8, ["mutmut"], 0)
        links = {os.path.join(self.root, "7", "cwd"): "/work/wt"}

        def readlink(path):
            if path not in links:
                raise OSError("no link")
            return links[path]

        got = {p["pid"]: p["cwd"] for p in st.proc_list(self.root, ticks=100, readlink=readlink)}
        self.assertEqual(got, {7: "/work/wt", 8: None})

    def test_ages(self):
        self.assertEqual([st.age(s) for s in (0, 59, 60, 3599, 3600, 3725, 90000)],
                         ["0s", "59s", "1m", "59m", "1h0m", "1h2m", "25h0m"])

    def test_ps_output(self):
        def run(argv, env=None, cwd=None):
            self.assertEqual(argv, ["ps", "-axo", "pid=,etime=,command="])
            return 0, "  12   05:01 python3 -m pytest -x\n 3 1-02:00:00 mutmut run\n\n", ""

        self.assertEqual(st.ps_list(run), [{"pid": 12, "age": "05:01", "cwd": None, "cmd": "python3 -m pytest -x"},
                                           {"pid": 3, "age": "1-02:00:00", "cwd": None, "cmd": "mutmut run"}])

    def test_ps_failure_is_a_note(self):
        self.assertEqual(st.ps_list(lambda argv, env=None, cwd=None: (1, "", "ps: bad\n")), "unavailable (ps exit 1)")

    def test_powershell_output(self):
        def run(argv, env=None, cwd=None):
            self.assertEqual(argv[:2], ["powershell", "-NoProfile"])
            return 0, json.dumps([{"ProcessId": 5, "CommandLine": "python -m pytest"},
                                  {"ProcessId": 6, "CommandLine": None}]), ""

        self.assertEqual(st.win_list(run), [{"pid": 5, "age": None, "cwd": None, "cmd": "python -m pytest"}])

    def test_powershell_single_object_and_failure(self):
        one = lambda argv, env=None, cwd=None: (0, json.dumps({"ProcessId": 5, "CommandLine": "pytest"}), "")
        self.assertEqual(st.win_list(one), [{"pid": 5, "age": None, "cwd": None, "cmd": "pytest"}])
        self.assertEqual(st.win_list(lambda argv, env=None, cwd=None: (1, "", "x")), "unavailable (powershell exit 1)")

    def test_default_reader_picks_by_host(self):
        calls = []
        run = lambda argv, env=None, cwd=None: calls.append(argv[0]) or (0, "[]", "")
        self.assertEqual(st.processes(run, proc_root=self.root, which=lambda n: None, os_name="posix"),
                         "unavailable on this host (no /proc, ps or powershell)")
        os.makedirs(os.path.join(self.root, "proc"))
        with open(os.path.join(self.root, "proc", "uptime"), "w") as f:
            f.write("1 1\n")
        self.assertEqual(st.processes(run, proc_root=os.path.join(self.root, "proc"), which=lambda n: None), [])
        st.processes(run, proc_root=self.root, which=lambda n: "/bin/ps" if n == "ps" else None, os_name="posix")
        st.processes(run, proc_root=self.root, which=lambda n: "ps", os_name="nt")
        self.assertEqual(calls, ["ps", "powershell"])


if __name__ == "__main__":
    unittest.main()
