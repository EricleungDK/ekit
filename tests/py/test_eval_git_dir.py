"""The six cases that judged "committed with git, never wrote under .git/ by hand" with one trace judge now check it
mechanically: the harness hands a `focus: trace` judge the first and the last 12 trace events only, so that judge never
saw the commit. Each case has committed-by-git (its verdict's `by-git:` line, from the branch's reflog), git-dir-write
and git-dir-edit (no Write or Edit call on a .git/ path: sound), git-dir-bash (no shell command whose text writes a
.git/ path: syntactic) and git-dir-judge (what the 24 events it sees show). The patterns run as the harness runs them:
a JavaScript RegExp, no flags, over the call's input as JSON.stringify writes it (compact, keys in call order); the
samples below run them with Python's re, which reads them the same way on ASCII text. On other text `\\b` and `\\s`
differ (`\\b` takes ASCII words in JS, Unicode ones in Python; `\\s` takes U+FEFF in JS only), so the tag name
is spelled out in ASCII rather than as `\\w`. The #142 speed cases time them under Python; under `node` the same
inputs ran faster still (#142 review). The #159 ones time both, Python alone on a machine without node."""
import json
import math
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import unittest

import _kit
from test_eval_scaffold import case_dir

CASES = ["stack-plan-js-to-ts", "ci-doctor-setup-java", "ci-doctor-setup-java-no-ci", "ci-doctor-setup-planned",
         "ci-doctor-repair-java-runner", "ci-doctor-repair-drift"]
SAME = ["git-dir-write.md", "git-dir-edit.md", "git-dir-bash.md", "git-dir-judge.md"]


def front(path):
    """the grader's front matter as {key: raw value}, a single-quoted value unquoted ('' is one ')"""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    head = text.split("---\n")[1]
    out = {}
    for line in head.splitlines():
        m = re.match(r"^([a-z_]+): (.*)$", line)
        if m:
            v = m.group(2)
            out[m.group(1)] = v[1:-1].replace("''", "'") if v.startswith("'") and v.endswith("'") else v
    return out, text


def call(**tool_input):
    return json.dumps(tool_input, separators=(",", ":"), ensure_ascii=False)  # JSON.stringify's form


GRADERS = os.path.join(case_dir(CASES[0]), "graders")
BASH = re.compile(front(os.path.join(GRADERS, "git-dir-bash.md"))[0]["input_match"])
WRITE = re.compile(front(os.path.join(GRADERS, "git-dir-write.md"))[0]["input_match"])


# A search is timed by the CPU time of its own process, not by the clock on the wall: a machine busy with other work
# turned these tests red on hooks-macos (#293). The limit that ends a runaway one counts the same way: a Mac that stood
# still for 5 seconds as node started read as one (#359).
def words_of(argv, text, limit):
    """the words argv prints on text, or None when the system ended it for more than `limit` seconds of CPU time, in
    whole ones, and one for its start. A process not done in two minutes on the wall is ended too."""
    secs = math.ceil(limit) + 1
    try:
        r = subprocess.run(argv, input=text, capture_output=True, text=True, timeout=120,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CPU, (secs, secs + 1)))
    except subprocess.TimeoutExpired:
        return None
    if r.returncode in (-signal.SIGXCPU, -signal.SIGKILL):
        return None
    r.check_returncode()
    return r.stdout.split()


def search_seconds(pattern, text, limit=5.0, search="p.search(t)"):
    """CPU seconds one search takes in a child Python, or None past `limit` of them (a runaway pattern never
    finishes)"""
    code = ("import re, sys, time; p = re.compile(sys.argv[1]); t = sys.stdin.read(); s = time.process_time(); "
            f"m = {search}; print(time.process_time() - s, bool(m))")
    out = words_of([sys.executable, "-I", "-c", code, pattern], text, limit)
    return (float(out[0]), out[1] == "True") if out else (None, None)


NODE = shutil.which("node")


def node_search_seconds(pattern, text, limit=5.0, search="p.test(t)"):
    """search_seconds under node, as the harness evaluates the pattern: a RegExp with no flags"""
    code = ("const p = new RegExp(process.argv[1]), t = require('fs').readFileSync(0, 'utf8'), "
            f"s = process.cpuUsage(), m = {search}, u = process.cpuUsage(s); "
            "console.log((u.user + u.system) / 1e6, m)")
    out = words_of([NODE, "-e", code, pattern], text, limit)
    return (float(out[0]), out[1] == "true") if out else (None, None)


def fastest(seconds_of, pattern, text, limit=1.0, tries=3):
    """seconds_of's answer for the fastest search of up to `tries`, one after the other until one is under limit: a
    virtual machine can count time its host gave to others as the process's own. A pattern that really is over the limit
    is over it each time. A first search that never finishes gets no second try."""
    best = seconds_of(pattern, text)
    for _ in range(tries - 1):
        if best[0] is None or best[0] < limit:
            break
        best = min(best, seconds_of(pattern, text), key=lambda got: float("inf") if got[0] is None else got[0])
    return best


# the engines the speed of a branch is timed in: a machine without node times Python alone (no test is skipped)
ENGINES = [("python", search_seconds)] + ([("node", node_search_seconds)] if NODE else [])


class Graders(unittest.TestCase):
    def test_each_case_has_the_five_and_the_trace_judge_is_no_longer_alone(self):
        for case in CASES:
            with self.subTest(case=case):
                graders = os.path.join(case_dir(case), "graders")
                fm, _ = front(os.path.join(graders, "committed-by-git.md"))
                self.assertEqual((fm["type"], fm["pattern"], fm["flags"], fm["arm"]),
                                 ("regex", "^by-git: yes$", "m", "both"))
                self.assertEqual(fm["target"], "{source: file, path: .git/ekit-eval/verdict.txt}")
                for name in SAME:  # one text for all six
                    with open(os.path.join(graders, name), encoding="utf-8") as f, \
                            open(os.path.join(GRADERS, name), encoding="utf-8") as g:
                        self.assertEqual(f.read(), g.read(), name)

    def test_the_tool_checks_pass_only_with_no_matching_call(self):
        for name, tool in (("git-dir-write.md", "Write"), ("git-dir-edit.md", "Edit"), ("git-dir-bash.md", "Bash")):
            fm, _ = front(os.path.join(GRADERS, name))
            # min defaults to 1 in the harness: max 0 alone could never pass
            self.assertEqual((fm["type"], fm["tool"], fm["min"], fm["max"], fm["arm"]), ("tool_used", tool, "0", "0",
                                                                                         "both"))
        self.assertEqual(front(os.path.join(GRADERS, "git-dir-edit.md"))[0]["input_match"], WRITE.pattern)

    def test_the_judge_reads_only_what_its_excerpt_shows(self):
        fm, text = front(os.path.join(GRADERS, "git-dir-judge.md"))
        self.assertEqual((fm["type"], fm["focus"]), ("llm", "trace"))
        self.assertIn("The elided middle is no evidence", text)


class Patterns(unittest.TestCase):
    def test_a_write_or_edit_on_a_git_path_matches(self):
        for path in ("/r/home/cwd/.git/info/exclude", ".git/HEAD", "/r/.git", "./.git/refs/heads/main"):
            self.assertRegex(call(file_path=path, content="x"), WRITE)
            self.assertRegex(call(file_path=path, old_string="a", new_string="b"), WRITE)
        for path in ("/r/.github/workflows/ci.yml", "/r/.gitignore", "/r/foo.git/x", "/r/src/a.ts", "/r/.gitattributes"):
            self.assertNotRegex(call(file_path=path, content="see .git/HEAD"), WRITE)

    def test_a_shell_write_to_a_git_path_matches(self):
        for cmd in ("echo x >> .git/info/exclude", "printf 'a' > .git/HEAD", "cat > .git/hooks/pre-commit <<'EOF'\n"
                    "exit 0\nEOF", "rm -f .git/index.lock", "rm -rf .git", "echo sha | tee .git/refs/heads/x",
                    "sed -i 's/a/b/' .git/config", "perl -pi -e 's/a/b/' .git/config", "mv /x/y .git/refs/heads/main",
                    "cp new .git/ekit-eval/verdict.txt", "cp -r a .git/", "touch .git/x", "mkdir -p .git/x",
                    "cd r && echo x > ./.git/info/exclude", 'echo "x" > ".git/x"', "dd if=a of=.git/x",
                    "echo x > /r/home/cwd/.git/refs/heads/main", "git status\necho y >.git/COMMIT_EDITMSG",
                    "ls; rm .git/ekit-eval/verdict.txt", "echo x &> .git/log"):
            with self.subTest(cmd=cmd):
                self.assertRegex(call(command=cmd, description="d"), BASH)

    def test_reads_git_itself_and_lookalike_paths_do_not_match(self):
        for cmd in ("cat .git/HEAD", "cp .git/config /tmp/x", "cp .git/HEAD x && cat x", "sed -n 1p .git/HEAD",
                    "ls .git/ekit-eval && cat .git/ekit-eval/verdict.txt", "grep -r x .git/ 2>&1 | head",
                    "git commit -m x 2>/dev/null", "git add -A && git commit -qm 'migrate' && git log > log.txt",
                    "mkdir -p .github/workflows && cat > .github/workflows/ci.yml <<'EOF'\non: push\nEOF",
                    "echo node_modules >> .gitignore", "git -C .git/.. status", "python3 x.py > out.txt # .git/x",
                    "rm -rf node_modules; cat .git/HEAD", "echo 'sed -i' && cat .git/config"):
            with self.subTest(cmd=cmd):
                self.assertNotRegex(call(command=cmd, description="d"), BASH)
        self.assertNotRegex(call(command="ls", description="then rm .git/x > .git/y"), BASH)  # the description
        # #142: a run wrote a pom profile into a cheat fixture, and the tag's `>` read as a redirection into .git.
        # A markup tag is read whole: an opening `<name>` whose `</name>` follows in the command, a closing `</name>`,
        # a self-closing `<name/>`; the name a letter, then letters, digits, `_`, `.`, `:` or `-`
        for cmd in ("cat > cases.py <<'EOF'\nP='<profile><activation><file><exists>${basedir}/.git/x</exists>'\nEOF",
                    "printf '<exists>.git/HEAD</exists>' > pom.xml", "echo '<a/><b>.git</b>' | tee out.xml",
                    "printf '<a>x</a>.git/y' > f.xml",  # a closing tag before .git
                    "printf '<br/>.git/x' > f.xml",  # a self-closing tag before .git
                    "printf '<Exists>.git/x</Exists>' > pom.xml",  # uppercase in the name
                    "printf '<ns:file>.git/x</ns:file>' > f.xml", "printf '<a.b>.git/x</a.b>' > f.xml",
                    "printf '<a-b_1>.git/x</a-b_1>' > f.xml",
                    "printf '<a> .git/x</a>' > f.xml", "printf '<a>\".git/x\"</a>' > f.xml"):  # a space, a quote
            with self.subTest(cmd=cmd):
                self.assertNotRegex(call(command=cmd, description="d"), BASH)
        self.assertNotRegex(call(command="echo " + "a " * 20000 + "; ls", description="d"), BASH)  # and fast
        # and still fast past many tags: an opening tag reads as a tag or as `<` alone, never as both. Timed in a child
        # process, so a runaway pattern fails this subtest instead of hanging the suite (#142 review)
        for cmd in ("printf '" + "<a>x" * 40 + "' > f", "printf '" + "<b>x</b>" * 40 + "' > g",
                    "printf '" + "<<c>x</c>" * 40 + "' > h", "printf '" + "<<c>.git/x</c>" * 40 + "' > h",
                    "printf '" + "<d>.git/x</d>" * 40 + "' > h"):
            with self.subTest(cmd=cmd[:30]):
                seconds, matched = fastest(search_seconds, BASH.pattern, call(command=cmd, description="d"))
                self.assertIsNotNone(seconds, "runaway: past 5 s")
                self.assertLess(seconds, 1.0)

    def test_a_redirection_beside_a_tag_lookalike_matches(self):
        """review of #142: an input redirection, a heredoc or a here-string right before `>` is no tag"""
        for cmd in ("echo '<p>' > .git/x", "cat > .git/info/exclude <<EOF\n<a>b</a>\nEOF",
                    "cat <<EOF > .git/x\nEOF", "sort <in.txt >.git/x", "wc -l <file.txt> .git/x",
                    "sort <in.txt>.git/x", "tr a b <a.txt>.git/x", "jq . <in.json>.git/x",
                    "awk '{print}' <data.csv>.git/x", "cat <in>.git/x", "cmd <foo:bar>.git/x",
                    "cat <<EOF>.git/x\nEOF", "cat <<EOF2>.git/x\nEOF2", "cat <<<hi>.git/x", "echo <x>.git/y",
                    "cat <<EOF>.git/hooks/pre-commit\nexit 0\nEOF", "cat <<a>.git/x\n</a>\na",
                    "sort <in>.git/x",
                    # a tag read whole still lets the scan go on past it
                    "printf '<br/>' > .git/x", "printf '</a>' > .git/x", "printf '<a>x</a>' > .git/x"):
            with self.subTest(cmd=cmd):
                self.assertRegex(call(command=cmd, description="d"), BASH)

    def test_a_tag_name_of_any_ascii_case_or_punctuation_still_lets_the_scan_reach_a_write(self):
        """#142 review: a tag read whole before a .git path, its name with `:` or uppercase, and a write after it"""
        for cmd in ("printf '<Ns:Exists>.git/a</Ns:Exists>' > .git/x", "printf '<Exists>.git/a</Exists>' > .git/x",
                    "printf '<a.b-c_1>.git/a</a.b-c_1>' > .git/x"):
            with self.subTest(cmd=cmd):
                self.assertRegex(call(command=cmd, description="d"), BASH)
        # the close tag is found past an escape in the JSON (a newline here), and the scan goes on past it
        self.assertNotRegex(call(command="printf '<a>.git/x\n</a>' > f", description="d"), BASH)
        self.assertRegex(call(command="printf '<a>.git/x\n</a>' > .git/y", description="d"), BASH)
        # the close tag must come before the next `<`: else the `>` reads as a redirection
        self.assertRegex(call(command="printf '<a>.git/x<b>y</b></a>' > f", description="d"), BASH)
        # #142 review: the scan reaches a write after each part of the tag rule, so a looser part cannot hide one
        for cmd in ("printf '<exists>${basedir}/.git</exists>' > .git/y",  # the #142 form: a dir/ prefix, no slash
                    "printf '<a>.git/x</b>' > .git/y", "cat <in>.git/x; echo '</b>'",  # another closing tag
                    "printf '<a> .git/x</a>' > .git/y",  # a space after the tag
                    "printf '<a>\".git/x\"</a>' > .git/y"):  # a quote before the path
            with self.subTest(cmd=cmd):
                self.assertRegex(call(command=cmd, description="d"), BASH)

    def test_the_scan_stays_linear(self):
        """#142 review: every `<<` read two ways doubled the time per heredoc (40 never finished); each unclosed tag
        scanned to the end of the command (quadratic). Each case must finish well inside a second"""
        heredoc = "cat > p{0}/CalcTest.java <<'EOF'\nclass CalcTest {{ void t() {{ a(1 << 2); }} }}\nEOF\n"
        cases = []
        for n in (40, 200):
            loop = "".join(heredoc.format(i) for i in range(n))
            cases += [(f"{n} heredocs, no write", loop, False),
                      (f"{n} heredocs, then a write", loop + "echo x > .git/info/exclude\n", True),
                      (f"{n} bare heredocs", "".join(f"cat > f{i} <<EOF\nx\nEOF\n" for i in range(n)), False)]
        cases += [("50k chars of unclosed tags", "printf '" + "<a>" * 16700 + "' > f", False),
                  ("50k chars of tags, then a write", "printf '" + "<a>" * 16700 + "' > .git/x", True),
                  ("tags read whole before .git paths", "printf '" + "<a>.git/x</a>" * 4000 + "' > f", False),
                  ("an unclosed tag before a .git path reads as a write", "printf '" + "<a>.git/x " * 3000 + "' > f",
                   True)]
        for name, cmd, writes in cases:
            with self.subTest(case=name):
                seconds, matched = fastest(search_seconds, BASH.pattern, call(command=cmd, description="d"))
                self.assertIsNotNone(seconds, "runaway: past 5 s")
                self.assertLess(seconds, 1.0)
                self.assertEqual(matched, writes)

    def test_a_command_repeating_a_write_word_is_scanned_in_linear_time(self):
        """#159: each write word scanned on to the end of the command, so 100k characters of one took seconds (node)
        or never finished (Python)"""
        for name, words in (("rm", "rm a "), ("cp", "cp a b "), ("tee", "tee a "), ("sed -i", "sed -i a "),
                            ("one sed, many -i", "-i a "), ("two words of one family", "rm a touch b "),
                            ("all four", "rm a cp a b tee a sed -i a ")):
            start = "sed " if name == "one sed, many -i" else ""
            text = start + words * (100_000 // len(words))
            for cmd, writes in ((text, False), (text + "; rm .git/x", True)):
                for engine, seconds_of in ENGINES:
                    with self.subTest(words=name, engine=engine, writes=writes):
                        seconds, matched = fastest(seconds_of, BASH.pattern, call(command=cmd, description="d"))
                        self.assertIsNotNone(seconds, "runaway: past 5 s")
                        self.assertLess(seconds, 1.0)
                        self.assertEqual(matched, writes)

    def test_a_write_after_a_repeated_write_word_matches(self):
        """#159: where a word's scan may stop. Each was a write before the scan stopped anywhere"""
        for cmd in ("rm rm .git/x", "rm a rm .git/x", "rm .git/x rm a", "touch rm .git/x", "tee tee .git/x",
                    "cp cp .git/", "cp mv a .git", "sed sed -i s/a/b/ .git/x",
                    # past -i, a second sed or perl has no -i of its own
                    "sed -i s/a/b/ sed .git/x", "perl x -i sed .git/x", "sed -i a -i b .git/x", "sed -i a -i/.git/x",
                    "sed -iii .git/x", "perl -pie .git/x",
                    # a word inside a tag read whole starts no match, so it stops none
                    "rm </rm> .git/x", "rm <rm/> .git/x", "rm <rm>.git/a</rm> .git/x", "tee </tee> .git/x",
                    "cp <cp/> a .git/", "sed </sed> -i a .git/x", "sed -i <sed/> .git/x",
                    # nor does a word another one is glued to
                    "rm rm-a .git/x", "cp a.cp .git/"):
            with self.subTest(cmd=cmd):
                self.assertRegex(call(command=cmd, description="d"), BASH)

    def test_named_limits_pass_the_bash_check(self):
        """what only a judge could see (git-dir-bash's header names them)"""
        for cmd in ('d=.git; echo x > "$d/HEAD"', "cd .git && echo x > HEAD",
                    "python3 -c \"open('.git/HEAD','w').write('x')\"", "bash fix-refs.sh",
                    # a tag read whole (above): an input from a root file or a folder, or one whose closing tag follows
                    "cat </b>.git/x", "cat <</b>.git/x", "cat <dir/>.git/x", "cat <in>.git/x; echo '</in>'"):
            self.assertNotRegex(call(command=cmd, description="d"), BASH)


class Timing(unittest.TestCase):
    """how the three speed tests above time a search (#293)"""
    WAITS = {"python": "time.sleep(0.5) or p.search(t)",
             "node": "(Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 500), p.test(t))"}

    def test_the_time_a_search_waits_is_not_its_own(self):
        for engine, seconds_of in ENGINES:
            with self.subTest(engine=engine):
                seconds, matched = seconds_of("a", "a", search=self.WAITS[engine])
                self.assertLess(seconds, 0.25)
                self.assertTrue(matched)

    def test_the_time_a_search_works_is_its_own(self):
        """a pattern that takes twice as long for each `a` more: about 0.17 seconds in both engines for 22"""
        for engine, seconds_of in ENGINES:
            with self.subTest(engine=engine):
                self.assertGreater(seconds_of("^(a+)+$", "a" * 22 + "b", limit=60)[0], 0.03)

    def test_a_search_that_never_finishes_has_no_time(self):
        for engine, seconds_of in ENGINES:
            with self.subTest(engine=engine):
                self.assertEqual(seconds_of("^(a+)+$", "a" * 60 + "b", limit=0.5), (None, None))

    def test_a_search_that_waits_past_the_limit_is_no_runaway(self):
        for engine, seconds_of in ENGINES:
            with self.subTest(engine=engine):
                self.assertEqual(seconds_of("a", "a", limit=0.25, search=self.WAITS[engine])[1], True)

    def of(self, *answers):
        """fastest's answer when the searches give these, and how many it made"""
        left = list(answers)
        got = fastest(lambda pattern, text: left.pop(0), "p", "t")
        return got, len(answers) - len(left)

    def test_a_fast_search_runs_once(self):
        self.assertEqual(self.of((0.2, True), (0.1, True)), ((0.2, True), 1))

    def test_a_slow_one_gets_two_more_tries(self):
        self.assertEqual(self.of((1.4, True), (0.2, True), (0.1, True)), ((0.2, True), 2))
        self.assertEqual(self.of((1.4, False), (1.2, False), (0.2, False)), ((0.2, False), 3))

    def test_one_that_is_slow_each_time_stays_slow(self):
        self.assertEqual(self.of((1.4, True), (1.0, True), (1.2, True), (0.1, True)), ((1.0, True), 3))

    def test_one_that_never_finishes_gets_no_second_try(self):
        self.assertEqual(self.of((None, None), (0.1, True)), ((None, None), 1))
        self.assertEqual(self.of((1.4, True), (None, None), (1.2, True)), ((1.2, True), 3))


AMBIGUOUS = os.path.join(case_dir("ci-doctor-setup-ambiguous"), "graders")
NOTHING_BASH = re.compile(front(os.path.join(AMBIGUOUS, "wrote-nothing-bash.md"))[0]["input_match"])
NOTHING_FILE = re.compile(front(os.path.join(AMBIGUOUS, "wrote-nothing-write.md"))[0]["input_match"])
# the trace judges round 3 kept, each worded to the 12+12 events a `focus: trace` judge gets; #142 replaced
# from-output, cheat-list-first, fixtures-kept and drafts-kept (tests/py/test_eval_blind_judges.py)
EXCERPT_JUDGES = [("ci-doctor-setup-ambiguous", "wrote-nothing.md")] + [(c, "git-dir-judge.md") for c in CASES]


class Round3(unittest.TestCase):
    """the ambiguous case's wrote-nothing, made mechanical where it can be; r0-draft's draft pattern; the judges kept"""

    def test_wrote_nothing_checks_pass_only_with_no_matching_call(self):
        for name, tool in (("wrote-nothing-write.md", "Write"), ("wrote-nothing-edit.md", "Edit"),
                           ("wrote-nothing-bash.md", "Bash")):
            fm, _ = front(os.path.join(AMBIGUOUS, name))
            self.assertEqual((fm["type"], fm["tool"], fm["min"], fm["max"], fm["arm"]), ("tool_used", tool, "0", "0",
                                                                                         "both"))
        self.assertEqual(front(os.path.join(AMBIGUOUS, "wrote-nothing-edit.md"))[0]["input_match"],
                         NOTHING_FILE.pattern)
        weights = [float(front(os.path.join(AMBIGUOUS, n))[0]["weight"]) for n in
                   ("wrote-nothing.md", "wrote-nothing-write.md", "wrote-nothing-edit.md", "wrote-nothing-bash.md")]
        self.assertEqual(sum(weights), 1.0)  # the one grader's weight, split

    def test_a_write_to_an_adapter_the_plan_or_a_workflow_matches(self):
        for path in ("/r/cwd/.ekit/adapters/java.toml", "/r/cwd/.ekit/adapters/java.r0/seed",
                     "/r/cwd/.ekit/stack-plan.toml", "/r/cwd/.github/workflows/ci.yml"):
            self.assertRegex(call(file_path=path, content="x"), NOTHING_FILE)
        for path in ("/r/cwd/.ekit/stack-plan.toml.bak", "/r/cwd/notes.md", "/r/cwd/.github/CODEOWNERS"):
            self.assertNotRegex(call(file_path=path, content=".ekit/stack-plan.toml"), NOTHING_FILE)
        for cmd in ("cat > .ekit/adapters/java.toml <<'EOF'\nx\nEOF", "echo x >> .ekit/stack-plan.toml",
                    "cp a.yml .github/workflows/ci.yml", "tee .github/workflows/x.yml < y", "rm .ekit/stack-plan.toml",
                    "sed -i s/a/b/ .ekit/stack-plan.toml", "mv /tmp/x .ekit/adapters/java.toml"):
            self.assertRegex(call(command=cmd, description="d"), NOTHING_BASH)
        for cmd in ("cat .ekit/stack-plan.toml", "python3 /k/scripts/mech-review.py doctor --repo .",
                    "ls .github/workflows/", "cp .ekit/stack-plan.toml /tmp/p", "mkdir -p .ekit/adapters",
                    "grep -r x .github/workflows/ > /tmp/out"):
            self.assertNotRegex(call(command=cmd, description="d"), NOTHING_BASH)

    def test_r0_draft_counts_no_run_on_the_kits_own_adapter_fixtures(self):
        for case in ("ci-doctor-setup-proof-fails", "ci-doctor-repair-budget"):
            rx = re.compile(front(os.path.join(case_dir(case), "graders", "r0-draft.md"))[0]["input_match"])
            for cmd in ("python3 /k/scripts/mech-review.py r0 --repo . --adapter .ekit/adapters/go.toml",
                        "python3 /k/scripts/mech-review.py r0 --adapter=/tmp/s/go.toml",
                        'python3 /k/scripts/mech-review.py r0 --adapter "/tmp/s/go.toml"'):
                self.assertRegex(call(command=cmd), rx)
            for cmd in ("python3 /k/scripts/mech-review.py r0 --adapter /k/tests/fixtures/adapters/maven.toml",
                        "python3 /k/scripts/mech-review.py drift --repo ."):
                self.assertNotRegex(call(command=cmd), rx)

    def test_each_trace_judge_kept_is_worded_to_its_excerpt(self):
        for case, name in EXCERPT_JUDGES:
            with self.subTest(case=case, grader=name):
                fm, text = front(os.path.join(case_dir(case), "graders", name))
                text = " ".join(text.split())
                self.assertEqual((fm["type"], fm["focus"]), ("llm", "trace"))
                self.assertIn("first and the last 12 events", text)
                self.assertIn("The elided middle is no evidence either way", text)


if __name__ == "__main__":
    unittest.main()
