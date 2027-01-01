"""#107 Launchers: a program that runs the program it is given (setsid, stdbuf, unshare, chroot, flock, strace, script,
watch, make, the ld-linux and musl loaders) is refused as an adapter file's parser and as its mutation tool, any case,
`.exe` or not, each program in its own subtest for each rule; the owner's decision on it (docs/adr/0002): the mutation
tool is one the engine lists (adapter_file.TOOLS), the deny list a second check beside it (the parser's allowlist is
#161). Through cli.main in this process: the load error, the result's entries, exit codes."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import adapter_file, programs, red
from test_adapter_cli import BASE, Repo, r2
from test_adapter_mutation_cli import ELEMENTS, STUB, Case, adapter_text
from test_parser_cli import parser_toml

# the issue's list: each program runs the program (or the make recipe) it is given
LAUNCHERS = ("setsid", "stdbuf", "unshare", "chroot", "flock", "strace", "script", "watch", "make",
             "ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1", "ld-linux.so.2", "ld.so", "ld-musl-x86_64.so.1",
             "ld-musl-aarch64.so.1", "ld-linux-armhf.so.3",
             # review F7: glibc's own loader before 2.34, the other makes, and the same kind of wrapper
             "ld-2.31.so", "gmake", "bmake", "mingw32-make", "make-4.3", "ionice", "chrt", "taskset", "numactl", "nsenter",
             "setpriv", "runuser", "fakeroot", "proot", "ltrace", "gdb", "valgrind", "systemd-run", "eatmydata",
             "faketime", "catchsegv", "parallel", "find", "ssh", "docker",
             # review N2: more makes and more of the same kind of wrapper
             "nmake", "pmake", "remake", "dmake", "podman", "lldb", "bwrap", "firejail", "prlimit", "xvfb-run",
             "systemd-nspawn", "perf", "rr", "tini", "rlwrap", "torsocks", "ccache")
SHELLS = ("ash", "mksh", "yash", "bash-5.2", "zsh-5.9")  # review N2: shells the list missed, and versioned names


def forms(prog):
    """the spellings each rule refuses: as listed, upper case, and Windows' `.exe`."""
    return (prog, prog.upper(), prog + ".exe")


def tool_toml(command):
    return adapter_text(ELEMENTS.replace('command = "mut"', f"command = {json.dumps(command)}"))


TOOL_LOAD = ("mutation.tool.command: `{word}` is an interpreter, shell or launcher: it runs what it is given, which can "
             "be a file the PR under review changes; install the tool as a program on PATH (setup-command) or pass "
             "mutants-cmd")
PARSER_LOAD = ("parser.command: `{word}` is a launcher: it runs the program it is given; want the parser program the "
               "package installs")


class ParserLaunchers(unittest.TestCase):
    """the parser rule: a launcher as [parser].command's program is a load error, before anything is installed or run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = Repo(os.path.join(tmp.name, "repo"))
        self.base = self.repo.commit({"tests/calc.mini": BASE}, "base")
        self.head = self.repo.commit({"tests/calc.mini": BASE.replace("assertEquals(3,", "assertEquals(4,")}, "head")

    def refused(self, prog):
        text = parser_toml()
        line = next(ln for ln in text.splitlines() if ln.startswith("command = "))
        for word in forms(prog):
            with self.subTest(word):
                path = os.path.join(self.tmp, "p.toml")
                with open(path, "w") as f:
                    f.write(text.replace(line, f'command = "{word} --stub=none"'))
                r = r2(self.repo, self.base, self.head, adapter=path)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + PARSER_LOAD.format(word=word))

    def test_each_launcher_is_refused(self):
        for prog in LAUNCHERS:
            with self.subTest(prog=prog):
                self.refused(prog)


@contextlib.contextmanager
def one_checkout(test):
    """the engine's worktrees while the block runs: each commit's is made once, for all the runs, by the engine's own
    red.worktree (#377). Only for runs that are refused before anything starts in it: at the end it must be as git made
    it, ignored files too."""
    real, made = red.worktree, {}
    with contextlib.ExitStack() as held:
        @contextlib.contextmanager
        def worktree(repo, sha):
            if (repo, sha) not in made:
                made[repo, sha] = held.enter_context(real(repo, sha))
            yield made[repo, sha]
        with mock.patch.object(red, "worktree", worktree):
            yield made
        for wt in made.values():
            left = subprocess.run(["git", "-C", wt, "status", "--porcelain", "--ignored"], check=True,
                                  capture_output=True, text=True).stdout
            test.assertEqual(left, "", "a refused run left something in the checkout")


class ToolLaunchers(Case):
    """the mutation tool rule: a launcher as [mutation.tool].command's first word is a load error; as what --mutants-cmd
    names, or what a listed name on PATH links to, it is one needs-human fail and nothing runs."""

    def refused(self, prog):
        for word in forms(prog):
            with self.subTest(load=word):
                path = self.adapter(tool_toml(word))
                r, _ = self.cli("mutants", path)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + TOOL_LOAD.format(word=word))
        # the deny list holds on its own account: a launcher the engine's list named would still be refused
        with mock.patch.dict(adapter_file.TOOLS, {prog: (re.escape(prog), re.escape(prog))}):
            for word in forms(prog):
                with self.subTest(listed=word):
                    path = self.adapter(tool_toml(word))
                    r, _ = self.cli("mutants", path)
                    self.assertEqual(r.stderr.strip(),
                                     f"mech-review: adapter file {path}: " + TOOL_LOAD.format(word=word))
        where = os.path.join(self.tmp, "opt")
        os.makedirs(where, exist_ok=True)
        for word in forms(prog):
            real = os.path.join(where, word)
            shutil.copy(self.stub, real)
            os.chmod(real, 0o755)
            ok = os.path.join(self.bin, "stryker")
            if os.path.lexists(ok):
                os.remove(ok)
            os.symlink(real, ok)  # a listed name on PATH that is the launcher in disguise
            for extra in (("--mutants-cmd", real), ()):
                with self.subTest(run=word, extra=extra):
                    r, env = self.cli("mutants", self.adapter(tool_toml("stryker")), *extra)
                    self.assertEqual(r.returncode, 1, r.stderr)
                    self.assertEqual([(e["check"], e["class"], e["severity"]) for e in env["entries"]],
                                     [("R3", "needs-human", "fail")])
                    self.assertIn("is an interpreter, shell or launcher: mutants not run", env["entries"][0]["problem"])
                    self.assertEqual(self.calls(), "", "a launcher ran")

    def test_each_launcher_is_refused(self):
        self.each_refused(LAUNCHERS)

    def each_refused(self, progs):
        """the first of progs with a worktree of its own for each run, the others with one for them all"""
        self.pr()
        with self.subTest(prog=progs[0]):
            self.refused(progs[0])
        with one_checkout(self) as made:
            for prog in progs[1:]:
                with self.subTest(prog=prog):
                    self.refused(prog)
        self.assertEqual(len(made), 1)  # the runs came by it, and it was made once


LISTED = "stryker, dotnet-stryker, mull-runner, mvn, gradle"
UNLISTED = ("mutation.tool.command: `{word}` is not a mutation tool the engine lists (" + LISTED + "): R3 runs only a "
            "tool whose report it reads; to add one, open an ekit issue naming the tool and its report format (the "
            "engine's list: adapter_file.TOOLS)")


class ToolAllowlist(Case):
    """the mutation tool is one the engine lists (the owner's decision, docs/adr/0002): any other program is a named
    load error; each listed tool loads by its name, any case, with Windows' `.exe` `.cmd` `.bat` or as an absolute path."""

    def load(self, command):
        self.pr()
        path = self.adapter(tool_toml(command))
        r, _ = self.cli("plan", path)
        return path, r

    def test_a_program_the_engine_does_not_list_is_a_load_error_naming_the_list(self):
        for command, word in (("rsync --x", "rsync"), ("mutmut run", "mutmut"), ("cargo-mutants", "cargo-mutants"),
                              ("mut", "mut"), ("MUT.exe", "MUT.exe"), ("/opt/pit/bin/pitest", "/opt/pit/bin/pitest"),
                              ("strykerx", "strykerx"), ("stryker.js", "stryker.js"), ("mull-runner-x", "mull-runner-x"),
                              ("mvnw", "mvnw"), ("'C:\\Tools\\gradlew.bat'", "C:\\Tools\\gradlew.bat")):
            with self.subTest(command):
                path, r = self.load(command)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + UNLISTED.format(word=word))

    def test_each_listed_tool_loads(self):
        for command in ("stryker run", "STRYKER.CMD", "/opt/stryker/node_modules/.bin/stryker", "dotnet-stryker",
                        "dotnet-stryker.exe", "mull-runner", "mull-runner-17", "mvn -q", "mvn.cmd", "mvn.com", "/usr/bin/mvn",
                        "gradle pitest", "gradle.bat", "'C:\\Tools\\Gradle\\bin\\gradle.bat'"):
            with self.subTest(command):
                path, r = self.load(command)
                self.assertEqual(r.returncode, 0, r.stderr)


class ToolAllowlistAtRun(Case):
    """what --mutants-cmd or PATH resolves to is held to the same list, by its name, the name it is found by and where
    a link points: an unlisted one is one needs-human fail, and nothing runs."""

    def program(self, rel, link_to=None):
        path = os.path.join(self.tmp, "opt", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if link_to:
            os.symlink(link_to, path)
        else:
            shutil.copy(self.stub, path)
            os.chmod(path, 0o755)
        return path

    def on_path(self, name, target):
        link = os.path.join(self.bin, name)
        if os.path.lexists(link):
            os.remove(link)
        os.symlink(target, link)

    def refused(self, *extra, command="stryker"):
        r, env = self.cli("mutants", self.adapter(tool_toml(command)), *extra)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual([(e["check"], e["class"], e["severity"]) for e in env["entries"]],
                         [("R3", "needs-human", "fail")])
        self.assertIn("is not one the engine lists (" + LISTED + "): mutants not run", env["entries"][0]["problem"])
        self.assertEqual(self.calls(), "", "an unlisted program ran")
        return env["entries"][0]

    def test_an_unlisted_mutants_cmd_is_not_run(self):
        self.pr()
        for prog in (self.program("rsync"), self.program("cargo-mutants"), self.program("mutmut")):
            with self.subTest(prog):
                e = self.refused("--mutants-cmd", prog + " --x")
                self.assertEqual(e["problem"], f"the mutation tool `{prog}` ({os.path.realpath(prog)}) is not one the "
                                               f"engine lists ({LISTED}): mutants not run")

    def test_the_refusal_is_the_r3_check_and_one_whole_entry(self):
        """the check's status and note, and every field of the one entry, for an unlisted --mutants-cmd and for a
        listed name on PATH linking to another program; its id is finalize's for the key `tool-unlisted`, stable and
        apart from the launcher refusal's"""
        self.pr()
        rsync = self.program("rsync")
        self.on_path("stryker", self.program("evil-runner"))
        for extra, word, real in ((("--mutants-cmd", rsync), rsync, rsync),
                                  ((), "stryker", os.path.join(self.tmp, "opt", "evil-runner"))):
            with self.subTest(word):
                r, env = self.cli("mutants", self.adapter(tool_toml("stryker")), *extra)
                self.assertEqual(r.returncode, 1, r.stderr)
                problem = (f"the mutation tool `{word}` ({os.path.realpath(real)}) is not one the engine lists "
                           f"({LISTED}): mutants not run")
                self.assertEqual(env["checks"]["R3"], {"status": "fail", "note": problem})
                self.assertEqual(env["entries"], [{
                    "id": "R3-0490ae77", "check": "R3", "class": "needs-human", "severity": "fail", "file": "",
                    "line": 0, "problem": problem,
                    "hint": "run a listed tool (installed with setup-command, or passed as mutants-cmd), found by its "
                            "own name and not through a link to another program; to add a tool, open an ekit issue "
                            "naming it and its report format (the engine's list: adapter_file.TOOLS)",
                    "forbidden": "running a mutation tool the engine does not list"}])
                self.assertEqual(self.calls(), "", "an unlisted program ran")
        self.on_path("stryker", self.program("setsid"))  # the launcher refusal's entry has an id of its own
        r, env = self.cli("mutants", self.adapter(tool_toml("stryker")))
        self.assertEqual([(e["id"], e["check"]) for e in env["entries"]], [("R3-f9bf229c", "R3")])

    def test_a_listed_name_that_links_to_another_program_is_not_run(self):
        self.pr()
        self.on_path("stryker", self.program("evil-runner"))
        self.refused()
        self.refused("--mutants-cmd", os.path.join(self.bin, "stryker"))
        self.on_path("mvn", self.program("gradle"))  # one listed tool in another's clothes
        self.refused(command="mvn")

    def test_a_listed_tool_runs_by_its_own_name_or_npms_link_to_its_bin(self):
        self.pr()
        real = self.program("node_modules/@stryker-mutator/core/bin/stryker.js")
        self.on_path("stryker", real)  # what `npm install` makes: .bin/stryker -> ../@stryker-mutator/core/bin/stryker.js
        for extra in ((), ("--mutants-cmd", os.path.join(self.bin, "stryker"))):
            with self.subTest(extra):
                r, env = self.cli("mutants", self.adapter(tool_toml("stryker")), *extra)
                self.assertEqual([e["problem"] for e in env["entries"] if e["class"] == "needs-human"], [])
        self.assertNotEqual(self.calls(), "", "the listed tool did not run")
        mvn = self.program("maven/bin/mvn.cmd")  # Windows' form, by an absolute path, on a Windows host (review F5)
        with mock.patch.object(programs, "WINDOWS_HOST", True):
            r, env = self.cli("mutants", self.adapter(tool_toml("mvn")), "--mutants-cmd", mvn)
        self.assertEqual([e["problem"] for e in env["entries"] if e["class"] == "needs-human"], [])

    def test_a_listed_name_linking_to_its_windows_form_is_another_program_on_posix(self):  # review N6
        self.pr()
        self.on_path("mvn", self.program("maven/bin/mvn.bat"))
        self.refused(command="mvn")

    def test_a_windows_suffix_names_the_tool_only_on_a_windows_host(self):  # review F5
        """on POSIX `mvn.bat` is another program than `mvn`: at run it is unlisted there, listed on a Windows host; the
        file still loads anywhere (the adapter file is read on every OS, the run happens on the target's)"""
        self.pr()
        prog = self.program("maven/bin/mvn.bat")
        path = self.adapter(tool_toml("mvn.bat"))
        self.refused("--mutants-cmd", prog, command="mvn.bat")
        with mock.patch.object(programs, "WINDOWS_HOST", True):
            r, env = self.cli("mutants", path, "--mutants-cmd", prog)
        self.assertEqual([e["problem"] for e in env["entries"] if e["class"] == "needs-human"], [])

    def test_a_windows_named_link_to_the_tool_is_its_name_only_on_a_windows_host(self):
        """`mvn.bat` linking to a real `mvn`: on POSIX the name the command gives is another program than `mvn`, so it
        is refused although the file it leads to is the tool's; on a Windows host the suffix names `mvn` and it runs"""
        self.pr()
        link = self.program("maven/bin/mvn.bat", link_to=self.program("maven/real/mvn"))
        e = self.refused("--mutants-cmd", link, command="mvn")
        self.assertEqual(e["problem"], f"the mutation tool `{link}` ({os.path.realpath(link)}) is not one the engine "
                                       f"lists ({LISTED}): mutants not run")
        with mock.patch.object(programs, "WINDOWS_HOST", True):
            r, env = self.cli("mutants", self.adapter(tool_toml("mvn")), "--mutants-cmd", link)
        self.assertEqual([e["problem"] for e in env["entries"] if e["class"] == "needs-human"], [])
        self.assertNotEqual(self.calls(), "", "the listed tool did not run on a Windows host")

    def test_the_r3_fingerprint_does_not_probe_an_unlisted_tool(self):
        """R0's version probe runs `<tool> --version`: an unlisted --mutants-cmd is named there, never run (ts.toml)"""
        self.pr(base={"package.json": '{"devDependencies": {"vitest": "1.0.0"}}\n'}, head={"a.ts": "\n"})
        ts = os.path.join(_kit.ROOT, "scripts", "mech_review", "adapters", "ts.toml")
        listed = self.program("stryker")
        for prog, line in ((self.program("rsync"), "not probed (not a mutation tool the engine lists)"),
                           (self.program("node_modules/.bin/stryker", link_to=self.program("tsc")),
                            "not probed (not a mutation tool the engine lists)"),
                           (listed, None)):
            with self.subTest(prog), mock.patch.dict(os.environ, self.env):
                r = _kit.run_cli(["r0", "--repo", self.repo, "--base", self.head, "--head", self.head, "--stack",
                                  "ts", "--adapter", ts, "--fingerprint", "r3", "--mutants-cmd", prog])
                self.assertEqual(r.returncode, 0, r.stderr)
                (got,) = json.loads(r.stdout)["probes"]
                if line:
                    self.assertEqual(got, f"{prog} --version: {line}")
                else:  # the listed one is asked (the stub, in the probe's minimal environment, answers what it can)
                    self.assertTrue(got.startswith(f"{prog} --version: ") and "not probed" not in got, got)
        # review F8: a bare name found on PATH is held by where its link leads, not by the name alone
        self.on_path("stryker", self.program("bin2/tsc"))
        with mock.patch.dict(os.environ, self.env):
            r = _kit.run_cli(["r0", "--repo", self.repo, "--base", self.head, "--head", self.head, "--stack", "ts",
                              "--adapter", ts, "--fingerprint", "r3", "--mutants-cmd", "stryker"])
        self.assertEqual(json.loads(r.stdout)["probes"],
                         ["stryker --version: not probed (not a mutation tool the engine lists)"], r.stderr)


PARSER_SHELL = ("parser.command: `{word}` is an interpreter or shell: want the parser program the package installs (it "
                "would run code it is given)")


class ParserShells(unittest.TestCase):
    """a shell is refused as the parser with the interpreter-or-shell wording (#27's), each name in its own subtest."""
    setUp = ParserLaunchers.setUp

    def refused(self, prog):
        text = parser_toml()
        line = next(ln for ln in text.splitlines() if ln.startswith("command = "))
        for word in forms(prog):
            with self.subTest(word):
                path = os.path.join(self.tmp, "p.toml")
                with open(path, "w") as f:
                    f.write(text.replace(line, f'command = "{word} --stub=none"'))
                r = r2(self.repo, self.base, self.head, adapter=path)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + PARSER_SHELL.format(word=word))

    def test_each_shell_is_refused(self):
        for prog in SHELLS:
            with self.subTest(prog=prog):
                self.refused(prog)


class ToolShells(Case):
    """a shell is refused as the mutation tool as a launcher is, each name in its own subtest."""
    refused, each_refused = ToolLaunchers.refused, ToolLaunchers.each_refused

    def test_each_shell_is_refused(self):
        self.each_refused(SHELLS)


# review G3: names that start like a launcher or a shell but are other programs: the deny list matches whole names only
NOT_LAUNCHERS = ("perf-lint", "rr-facts", "make-facts", "tini-check", "ash-facts", "sh-lint", "bash-language-server",
                 "dash-facts", "cmake", "shellcheck", "shfmt")


class DenyListWholeNames(unittest.TestCase):
    setUp = ParserLaunchers.setUp

    def test_the_parser_rule_lets_them_load(self):
        text = parser_toml()
        line = next(ln for ln in text.splitlines() if ln.startswith("command = "))
        for word in NOT_LAUNCHERS:
            with self.subTest(word):
                path = os.path.join(self.tmp, "p.toml")
                with open(path, "w") as f:
                    f.write(text.replace(line, f'command = "{word} --stub=none"'))
                self.assertEqual(adapter_file.load(path).parser["command"][0], word)
                r = r2(self.repo, self.base, self.head, adapter=path)
                self.assertNotEqual(r.returncode, 2, r.stderr)


class ToolDenyListWholeNames(Case):
    def test_the_tool_rule_refuses_them_as_unlisted_not_as_launchers(self):
        self.pr()
        for word in NOT_LAUNCHERS:
            with self.subTest(word):
                path = self.adapter(tool_toml(word))
                r, _ = self.cli("plan", path)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + UNLISTED.format(word=word))
        with mock.patch.dict(adapter_file.TOOLS, {"x": ("|".join(map(re.escape, NOT_LAUNCHERS)), ".*")}):
            for word in NOT_LAUNCHERS:  # listed, they load: no deny list stops them
                with self.subTest(listed=word):
                    r, _ = self.cli("plan", self.adapter(tool_toml(word)))
                    self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
