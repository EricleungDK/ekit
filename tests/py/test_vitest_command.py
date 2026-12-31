"""R3 for ts on a repo with vitest and no Stryker config (#346): npx is asked once, in Stryker's first run of the suite, for
the environment it gives a test run; that run and each mutant's then start vitest directly in it. Through the CLI in this process, with
stand-ins for Stryker (it runs the command of the config it finds, once without a mutant and once for each of three, in
one sandbox folder), for npx (what npm 10.9.9 does with `--no-install vitest run` and `--no-install -c <script>`, seen
on the real one: PATH, INIT_CWD, npm_*) and for vitest (it writes down its arguments, its folder and its environment).
node is the real one. The shipped adapter file has the same command: test_adapter_mutation_ts."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _kit

NPX = "npx --no-install vitest run"
MUTANT = "__STRYKER_ACTIVE_MUTANT__"
STRYKER = r'''
import json, os, shutil, subprocess, sys
args = sys.argv[1:]
if args[:1] != ["run"]:
    sys.exit("no listing here" if args != ["--version"] else print("10.0.0"))
with open("stryker.conf.json") as f:
    command = json.load(f)["commandRunner"]["command"]
with open(os.environ["LOG"] + ".command", "w") as f:
    f.write(command)
box = os.path.join(".stryker-tmp", "sandbox-1")
os.makedirs(box)
shutil.copy("package.json", box)
os.symlink(os.path.abspath("node_modules"), os.path.join(box, "node_modules"))
def run(**mutant):
    return subprocess.run(command, shell=True, cwd=box, env={**os.environ, **mutant}).returncode
if run():
    sys.exit("There were failed tests in the initial test run")
with open("src/calc.ts") as f:
    source = f.read()
made = [{"id": str(k), "mutatorName": "ArithmeticOperator", "replacement": f"a - {k}", "coveredBy": ["all"], "testsCompleted": 1,
         "location": {"start": {"line": 2, "column": 10}, "end": {"line": 2, "column": 15}},
         "status": "Killed" if run(__STRYKER_ACTIVE_MUTANT__=str(k)) else "Survived"} for k in range(3)]
os.makedirs("reports/mutation")
with open("reports/mutation/mutation.json", "w") as f:
    json.dump({"schemaVersion": "2", "files": {"src/calc.ts": {"source": source, "mutants": made}}}, f)
'''
NPX_STAND_IN = r'''
import json, os, sys
args = sys.argv[1:]
with open(os.environ["LOG"] + ".npx", "a") as f:
    f.write(json.dumps(args) + "\n")
assert args[0] == "--no-install", args
if args[1] == "-c" and os.environ.get("NPX_CANNOT"):
    sys.exit("npm error")
here, env = os.getcwd(), dict(os.environ)
env.update(PATH=os.path.join(here, "node_modules", ".bin") + os.pathsep + env["PATH"], INIT_CWD=here, npm_command="exec",
           npm_package_version="1.2.3", npm_config_local_prefix=here, npm_lifecycle_event="npx",
           npm_lifecycle_script=args[2] if args[1] == "-c" else args[1], npm_config_user_agent="npm/10.9.9 it's \"here\"")
if args[1] == "-c":
    env["npm_config_call"] = args[2]
if args[1] == env.get("NPX_ADDS_TO", args[1]):
    env.update(json.loads(env.get("NPX_ADDS", "{}")))
os.execvpe("sh", ["sh", "-c", args[2] if args[1] == "-c" else " ".join(args[1:])], env)
'''
VITEST = r'''
import json, os, sys
with open(os.environ["LOG"] + ".vitest", "a") as f:
    f.write(json.dumps([sys.argv[1:], os.getcwd(), dict(os.environ)]) + "\n")
with open(os.environ["LOG"] + ".files", "a") as f:
    beside = [os.stat(e).st_mode for e in os.scandir("..") if e.is_file()]
    f.write(json.dumps([sorted(os.listdir()), [mode & 0o077 for mode in beside]]) + "\n")
ends = os.environ.get("VITEST_ENDS" + os.environ.get("__STRYKER_ACTIVE_MUTANT__", ""), "0")
os.kill(os.getpid(), 9) if ends == "killed" else sys.exit(int(ends))
'''
SHELLS_OWN = ("_", "SHLVL", "OLDPWD", "LC_CTYPE", "__CF_USER_TEXT_ENCODING")  # a shell's or a Python's, by how many started
AWKWARD = {"QUOTES": """it's "so" `x` $HOME \\ \\n""", "LINES": "one\n  two\n\n", "EMPTY": "", "SPACES": "  a  b  "}


class OneNpx(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.top, "repo")
        self.log = os.path.join(self.top, "log")
        self.temp = os.path.join(self.top, "it's a temp dir")  # holds the worktree
        os.mkdir(self.temp)
        self.write("package.json", '{"name": "calc", "version": "1.2.3", "devDependencies": {"vitest": "5.0.5"}}\n')
        self.write("src/calc.ts", "export const add = (a: number) =>\n  a+1;\n")
        self.write(".gitignore", "node_modules/\n")
        self.git("init", "-q")
        self.commit("base")
        self.write("src/calc.ts", "export const add = (a: number) =>\n  a + 1;\n")
        self.commit("head")
        self.program("repo/node_modules/.bin/vitest", VITEST)
        self.program("bin/npx", NPX_STAND_IN)
        self.write("../stryker.py", STRYKER)
        self.env = {"PATH": os.path.join(self.top, "bin") + os.pathsep + os.environ["PATH"], "LOG": self.log,
                    "MECH_TEST_STUB": os.path.join(self.top, "stryker.py"), **AWKWARD}

    def write(self, rel, text):
        path = os.path.normpath(os.path.join(self.repo, rel))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def program(self, rel, source):
        path = os.path.join(self.top, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(f"#!{sys.executable} -S\n{source}")
        os.chmod(path, 0o755)

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                        *args], check=True, capture_output=True)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def lines(self, what):
        if not os.path.exists(f"{self.log}.{what}"):
            return []
        with open(f"{self.log}.{what}") as f:
            return [json.loads(line) for line in f]

    def r3(self, **env):
        with mock.patch.dict(os.environ, {**self.env, **env}), mock.patch.object(tempfile, "tempdir", self.temp):
            r = _kit.run_cli(["mutants", "--repo", self.repo, "--base", "HEAD~1", "--head", "HEAD", "--stack", "ts",
                              "--test-paths", "tests/**"])
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.assertEqual(os.listdir(self.temp), [])  # what the command kept is gone with the worktree
        return json.loads(r.stdout)

    def mutants_of_runs(self):
        return [env.get(MUTANT) for _, _, env in self.lines("vitest")]

    def test_npx_starts_once_for_a_run_of_three_mutants(self):
        r3 = self.r3(VITEST_ENDS1="1")
        self.assertEqual(self.mutants_of_runs(), [None, "0", "1", "2"])
        self.assertEqual(len(self.lines("npx")), 1, self.lines("npx"))
        self.assertTrue(r3["checks"]["R3"]["note"].startswith(
            "3/3 tested: 2 missed in the diff, 0 missed outside the diff, 0 unlocated, 1 caught"), r3["checks"]["R3"])

    def test_each_run_has_the_arguments_folder_and_environment_npx_gives(self):
        self.r3()
        runs = self.lines("vitest")
        box = runs[0][1]
        self.assertEqual(os.path.basename(box), "sandbox-1")
        os.makedirs(os.path.join(box, "node_modules", ".bin"))  # the worktree is gone: the same folder once more
        self.program(os.path.join(box, "node_modules", ".bin", "vitest"), VITEST)
        for mutant, (argv, cwd, env) in zip(({}, {MUTANT: "0"}, {MUTANT: "1"}, {MUTANT: "2"}), runs):
            with mock.patch.dict(os.environ, {**self.env, **mutant}):  # inherited, as in r3: readline, which pytest
                subprocess.run(NPX, shell=True, cwd=box, check=True)  # loads, sets COLUMNS past os.environ
            by_npx = self.lines("vitest")[-1]
            for name in SHELLS_OWN:
                env.pop(name, None), by_npx[2].pop(name, None)
            self.assertEqual([argv, cwd, env], by_npx)
            self.assertEqual({name: env[name] for name in AWKWARD}, AWKWARD)
            self.assertEqual((env["npm_package_version"], env["INIT_CWD"]), ("1.2.3", box))

    def test_a_suite_red_at_head_is_told_and_no_mutant_runs(self):
        r3 = self.r3(VITEST_ENDS="3")
        self.assertEqual(r3["checks"]["R3"]["note"], "baseline tests fail at head: mutants not run")
        self.assertEqual(self.mutants_of_runs(), [None])

    def test_a_node_that_takes_code_for_es_modules_runs_the_suite(self):
        """NODE_OPTIONS says so on node 18 to 22; a later node does not start with it, for npx neither"""
        option = "--experimental-default-type=module"
        taken = subprocess.run(["node", "-e", "0"], env={**os.environ, "NODE_OPTIONS": option}, capture_output=True)
        r3 = self.r3(VITEST_ENDS1="1", NODE_OPTIONS=option if taken.returncode == 0 else "")
        self.assertEqual(self.mutants_of_runs(), [None, "0", "1", "2"])
        self.assertIn(", 1 caught", r3["checks"]["R3"]["note"])

    def test_a_run_that_a_signal_ends_is_no_pass(self):
        r3 = self.r3(VITEST_ENDS2="killed")
        self.assertIn(", 1 caught", r3["checks"]["R3"]["note"])

    def test_what_is_kept_is_not_among_the_repos_files_and_for_this_user_alone(self):
        self.r3()
        self.assertEqual(self.lines("files"), 4 * [[["node_modules", "package.json"], [0]]])

    def test_a_name_no_shell_can_hold_reaches_each_run(self):
        """bash hands on such a name of npx's, as npm_package_bin_my-tool; dash drops it before vitest starts"""
        os.symlink(shutil.which("bash"), os.path.join(self.top, "bin", "sh"))
        self.r3(NPX_ADDS=json.dumps({"npm_package_bin_my-tool": "x.js"}))
        self.assertEqual([env.get("npm_package_bin_my-tool") for _, _, env in self.lines("vitest")], 4 * ["x.js"])
        self.assertEqual(len(self.lines("npx")), 1)

    def test_each_run_goes_through_npx_when_its_environment_cannot_be_read(self):
        r3 = self.r3(NPX_CANNOT="1", VITEST_ENDS1="1")
        self.assertEqual(self.mutants_of_runs(), [None, "0", "1", "2"])
        self.assertEqual(self.lines("npx")[1:], 4 * [["--no-install", "vitest", "run"]])
        self.assertIn(", 1 caught", r3["checks"]["R3"]["note"])

    def test_a_vitest_that_does_not_start_directly_starts_through_npx_and_catches_nothing(self):
        """npx answers with a PATH that has node and no vitest"""
        few = os.path.join(self.top, "few")
        os.mkdir(few)
        for name in ("node", "sh"):
            os.symlink(shutil.which(name), os.path.join(few, name))
        r3 = self.r3(NPX_ADDS=json.dumps({"PATH": few}), NPX_ADDS_TO="-c")
        self.assertEqual(len(self.lines("npx")), 5)
        self.assertEqual(self.mutants_of_runs(), [None, "0", "1", "2"])
        self.assertIn(", 0 caught", r3["checks"]["R3"]["note"])

    def installed(self, manifest):
        """the package.json of the vitest that is installed; none: it says nothing"""
        path = os.path.join(self.repo, "node_modules", "vitest", "package.json")
        if manifest is None:
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        else:
            self.write(path, manifest)
        for what in ("vitest", "npx"):  # the runs before this one
            if os.path.exists(f"{self.log}.{what}"):
                os.remove(f"{self.log}.{what}")

    def test_a_mutants_run_stops_at_its_first_failing_test_and_the_first_run_does_not(self):
        for version in ("5.0.5", "4.0.0", "12.0.0-beta.1"):
            with self.subTest(version):
                self.installed(json.dumps({"name": "vitest", "version": version}))
                r3 = self.r3(VITEST_ENDS1="1")
                self.assertEqual([(env.get(MUTANT), argv) for argv, _, env in self.lines("vitest")],
                                 [(None, ["run"])] + [(k, ["run", "--bail=1"]) for k in "012"])
                self.assertIn(": 2 missed in the diff, 0 missed outside the diff, 0 unlocated, 1 caught",
                              r3["checks"]["R3"]["note"])

    def test_a_mutants_run_through_npx_stops_there_too(self):
        self.installed('{"name": "vitest", "version": "5.0.5"}')
        self.r3(NPX_CANNOT="1")
        self.assertEqual(self.lines("npx")[1:], [["--no-install", "vitest", "run"]]
                         + 3 * [["--no-install", "vitest", "run", "--bail=1"]])

    def test_a_vitest_before_4_or_of_unknown_version_runs_without_the_option(self):
        """0.30 refuses --bail, which would read as a caught mutant; 3.2 with pool threads takes 10 seconds to close after it"""
        for manifest in ('{"name": "vitest", "version": "0.30.1"}', '{"name": "vitest", "version": "3.2.4"}',
                         '{"name": "vitest"}', '{"name": "a-fork", "version": "5.0.5"}', "not JSON", None):
            with self.subTest(manifest):
                self.installed(manifest)
                r3 = self.r3()
                self.assertEqual([argv for argv, _, _ in self.lines("vitest")], 4 * [["run"]])
                self.assertIn(", 0 caught", r3["checks"]["R3"]["note"])

    def test_windows_goes_through_npx(self):
        """node told that it runs on Windows, and a stand-in for the cmd.exe it then starts npx with"""
        self.write("../windows.js", "Object.defineProperty(process, 'platform', { value: 'win32' });\n")
        self.program("bin/cmd.exe", "import os, sys\nos.execvp('sh', ['sh', '-c', sys.argv[-1].strip('\"')])\n")
        self.r3(NODE_OPTIONS="--require=" + os.path.join(self.top, "windows.js"), ComSpec="cmd.exe", comspec="cmd.exe")
        self.assertEqual(self.mutants_of_runs(), [None, "0", "1", "2"])
        self.assertEqual(self.lines("npx"), 4 * [["--no-install", "vitest", "run"]])


if __name__ == "__main__":
    unittest.main()
