"""The files R2 reads from git, and an adapter file with its R0 fixtures, come in one git call however many they are
(#248), and read as they did one by one: gitio.batch, gitio.blob_reader, and the checks that use them. So does a file
read alone, such as the stack plan (#336): gitio.file_at, gitio.files_at."""
import os
import random
import shutil
import subprocess
import tempfile
import unittest
import zlib
from unittest import mock

import _kit
from scripts.mech_review import gitio, r0, stack_plan
from scripts.mech_review.parser_cmd import ParserError
from scripts.mech_review.r2 import r2
from scripts.mech_review.stack import PythonAdapter

FILE, LINK, SUBMODULE = "100644", "120000", "160000"
ODD = "od\udcffd.txt"  # a file name that is no UTF-8
FIXTURES = os.path.join(_kit.ROOT, "tests", "fixtures", "adapters")


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        gitio.git(self.repo, "init", "-q")

    def commit(self, files, *parents):
        """a commit whose tree is files ({path: bytes, or (mode, bytes)}), written past the working tree: a file system
        may refuse such a name"""
        gitio.git(self.repo, "read-tree", "--empty")
        rows = b""
        for path, content in files.items():
            mode, data = content if isinstance(content, tuple) else (FILE, content)
            oid = "1" * 40
            if mode != SUBMODULE:
                oid = gitio.git(self.repo, "hash-object", "-w", "--stdin", data=data).strip()
            rows += f"{mode} {oid}\t{path}\0".encode("utf-8", "surrogateescape")
        gitio.git(self.repo, "update-index", "-z", "--index-info", data=rows)
        tree = gitio.git(self.repo, "write-tree").strip()
        return gitio.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-m", "c",
                         *(x for p in parents for x in ("-p", p))).strip()

    def reads(self, call, *args):
        """(what call gives, the `git cat-file` calls it made, as their arguments)"""
        made, run = [], subprocess.run

        def spy(argv, **kwargs):
            made.append(argv[argv.index("cat-file") + 1:] if "cat-file" in argv else None)
            return run(argv, **kwargs)

        with mock.patch.object(gitio.subprocess, "run", spy):
            got = call(*args)
        return got, [m for m in made if m is not None]


class Read(Repo):
    def test_every_kind_of_path_reads_in_one_call(self):
        files = {"a.txt": b"one\ntwo\n", "empty": b"", "dir/in.txt": b"in\n", "sub": (SUBMODULE, None),
                 "link": (LINK, b"a.txt"), "bytes": b"\xff\0\r\n1234567 blob 3\n", "no end": b"x", ODD: b"odd",
                 "f blob 3": b"named like git's own line", "mid\rdle": b"mid", "z.txt": b"last\n"}
        sha = self.commit(files)
        want = {"a.txt": b"one\ntwo\n", "gone": None, "empty": b"", "dir": None, "sub": None, "link": b"a.txt",
                "bytes": files["bytes"], "gone blob 3": None, "no end": b"x", ODD: b"odd", "mid\rdle": b"mid",
                "f blob 3": files["f blob 3"], "dir/in.txt": b"in\n", "z.txt": b"last\n"}
        got, made = self.reads(gitio.batch, self.repo, [(sha, p) for p in want])
        self.assertEqual(got, {(sha, p): data for p, data in want.items()})
        self.assertEqual(made, [["--batch"]])

    def test_a_name_that_is_not_one_line_is_left_out_and_read_alone(self):
        """git ends its input line at a NUL too: it would answer `a\\0b` with the file `a`"""
        sha = self.commit({"a\nb": b"break", "end\r": b"return", "a": b"plain"})
        wanted = [(sha, p) for p in ("a\nb", "end\r", "a\0b", "a")]
        self.assertEqual(gitio.batch(self.repo, wanted), {(sha, "a"): b"plain"})
        read = gitio.blob_reader(self.repo, wanted)
        self.assertEqual([read(sha, p) for p in ("a\nb", "end\r", "a")], ["break", "return", "plain"])
        with self.assertRaisesRegex(ValueError, "null byte"):
            read(sha, "a\0b")

    def test_nothing_to_read_asks_git_nothing(self):
        self.assertEqual(self.reads(gitio.batch, self.repo, []), ({}, []))
        self.assertEqual(self.reads(gitio.batch, self.repo, [("HEAD", "a\nb")]), ({}, []))

    def test_a_call_that_fails_gives_no_answer(self):
        shutil.rmtree(os.path.join(self.repo, ".git"))
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": os.path.dirname(self.repo)}):
            self.assertEqual(gitio.batch(self.repo, [("HEAD", "a")]), {})
            with self.assertRaisesRegex(gitio.Die, "not a git repository"):
                gitio.blob_reader(self.repo, [("HEAD", "a")])("HEAD", "a")

    def test_a_reader_gives_the_texts_of_several_commits(self):
        old = self.commit({"a": b"\xffone\r\n", "b": b"b", "c": b"c"})
        new = self.commit({"a": b"two"})
        read, made = self.reads(gitio.blob_reader, self.repo, [(old, "a"), (new, "a"), (old, "b"), (old, "a")])
        self.assertEqual(made, [["--batch"]])
        got, made = self.reads(lambda: [read(old, "a"), read(new, "a"), read(old, "b")])
        self.assertEqual((got, made), (["\udcffone\r\n", "two", "b"], []))
        self.assertEqual(read(old, "c"), "c")  # one it was not told of

    def test_a_text_that_is_not_there_is_gits_error_once_it_is_asked_for(self):
        sha = self.commit({"a": b"a", "d/b": b"b"})
        read = gitio.blob_reader(self.repo, [(sha, "gone"), (sha, "d"), (sha, "a")])
        self.assertEqual(read(sha, "a"), "a")
        for path in ("gone", "d"):
            with self.subTest(path):
                with self.assertRaises(gitio.Die) as one:
                    gitio.blob(self.repo, sha, path)
                with self.assertRaises(gitio.Die) as several:
                    read(sha, path)
                self.assertEqual(str(several.exception), str(one.exception))

    def rewrite(self, sha, path, raw):
        """the object of the file at path holds raw instead"""
        oid = gitio.git(self.repo, "rev-parse", f"{sha}:{path}").strip()
        at = os.path.join(self.repo, ".git", "objects", oid[:2], oid[2:])
        os.chmod(at, 0o644)
        with open(at, "wb") as f:
            f.write(raw)

    def test_a_file_is_read_alone_in_one_call(self):
        sha = self.commit({"a": b"\xffone\r\n", "d/b": b"b", "sub": (SUBMODULE, None), "link": (LINK, b"a")})
        for path, data in (("a", b"\xffone\r\n"), ("link", b"a"), ("gone", None), ("d", None), ("sub", None)):
            with self.subTest(path):
                self.assertEqual(self.reads(gitio.file_at, self.repo, sha, path), (data, [["--batch"]]))

    def test_a_file_whose_name_is_not_one_line_is_read_by_its_kind_and_content(self):
        """a folder and a file that is not there are no file, however they are asked for"""
        sha = self.commit({"a\nb": b"\xffbreak", "d\n/in": b"in", "c": b"c"})
        got = gitio.files_at(self.repo, sha, ["a\nb", "c", "d\n", "gone\n", "gone"])
        self.assertEqual(got, {"a\nb": b"\xffbreak", "c": b"c", "d\n": None, "gone\n": None, "gone": None})

    def test_a_damaged_file_read_alone_is_an_error_and_not_a_missing_file(self):
        noise = random.Random(336).randbytes(9000)
        sha = self.commit({"a": b"a", "bad": noise})
        self.rewrite(sha, "bad", zlib.compress(b"blob 9000\0" + noise)[:5000])
        with self.assertRaises(gitio.Die):
            gitio.file_at(self.repo, sha, "bad")

    def test_a_damaged_object_is_the_error_of_its_own_file_alone(self):
        noise = random.Random(248).randbytes(9000)  # no shorter once compressed: the cut leaves its header whole
        sha = self.commit({"a": b"a", "bad": noise, "z": b"z"})
        self.rewrite(sha, "bad", zlib.compress(b"blob 9000\0" + noise)[:5000])
        wanted = [(sha, "a"), (sha, "bad"), (sha, "z")]
        self.assertEqual(gitio.batch(self.repo, wanted), {})
        read = gitio.blob_reader(self.repo, wanted)
        self.assertEqual((read(sha, "a"), read(sha, "z")), ("a", "z"))
        with self.assertRaises(gitio.Die):
            read(sha, "bad")

    def test_an_object_of_another_size_than_it_says_gives_no_wrong_text(self):
        """git writes what the object holds after the size it says: all that follows would be read out of step"""
        text = b"hel\nlo"
        for said in (3, 4, 5, 7, 8, 100000):
            bad = f"bad{said}"
            sha = self.commit({"a": b"a", bad: text + b"%d" % said, "z": b"z"})
            self.rewrite(sha, bad, zlib.compress(b"blob %d\0" % said + text))
            for paths in ([bad], [bad, "gone"], ["a", bad, "z"]):
                with self.subTest(said=said, paths=paths):
                    self.assertEqual(gitio.batch(self.repo, [(sha, p) for p in paths]), {})

    def test_a_size_that_runs_to_the_end_of_the_output_hides_no_file_after_it(self):
        sha = self.commit({"bad": b"hello", "z": b"zz"})
        after = f"\n{gitio.git(self.repo, 'rev-parse', sha + ':z').strip()} blob 2\nzz".encode()
        self.rewrite(sha, "bad", zlib.compress(b"blob %d\0hello" % len(b"hello" + after)))
        self.assertEqual(gitio.batch(self.repo, [(sha, "bad"), (sha, "z")]), {})


def checks(name, value):
    """a test file's bytes: one test, test_<name>, that <name>() is value"""
    return f"def test_{name}():\n    assert {name}() == {value}\n".encode()


class Checks(Repo):
    """each check through its own entry: what it says of several files, and that more files are no more git calls"""

    def r2(self, base, head):
        r, made = self.reads(_kit.run_cli, ["r2", "--repo", self.repo, "--base", base, "--head", head, "--stack",
                                            "python", "--test-paths", "tests/**", "--format", "text"])
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.stdout, made

    def test_r2_reads_every_changed_file_in_one_call(self):
        names = ["a", "b", "c", "d"]
        old = {f"tests/test_{n}.py": checks(n, 1) for n in names}
        base = self.commit(old)
        one = self.commit({**old, "tests/test_a.py": checks("a", 2)}, base)
        every = self.commit({p: t.replace(b"== 1", b"== 2") for p, t in old.items()}, base)
        _, for_one = self.r2(base, one)
        out, for_all = self.r2(base, every)
        for n in names:
            self.assertIn(f"expected value changed in `test_{n}`: was 1, now 2", out)
        self.assertEqual(len(for_all), len(for_one))

    def test_r2_reads_a_file_moved_out_of_or_into_the_stack_on_the_side_it_is_in_it(self):
        keep = b"".join(checks(f"k{i}", i) for i in range(9))
        base = self.commit({"tests/test_out.py": keep, "tests/in.txt": keep.replace(b"k", b"m") + b"def (:\n"})
        head = self.commit({"tests/out.txt": keep, "tests/test_in.py": keep.replace(b"k", b"m") + b"def (:\n"}, base)
        out, _ = self.r2(base, head)
        self.assertIn("test fn `test_k8` removed", out)
        self.assertIn("file does not parse", out)
        self.assertNotIn("base file does not parse", out)

    def test_a_file_r2_never_reaches_is_no_error(self):
        """a parser that fails ends R2's reading: the submodule after it, no file to read, is then nobody's error"""
        class NoParser(PythonAdapter):
            def parse_error(self, text):
                raise ParserError("not installed")

        base = self.commit({"a.py": b"x = 1\n"})
        head = self.commit({"a.py": b"x = 2\n", "z.py": (SUBMODULE, None)}, base)
        got = r2(gitio.Review(self.repo, base, head, NoParser(), ["tests/**"]), [])
        self.assertEqual([(e["check"], e["file"]) for e in got], [("CI", "a.py")])
        with self.assertRaises(gitio.Die):  # with a parser that works, R2 reaches it
            r2(gitio.Review(self.repo, base, head, PythonAdapter(), ["tests/**"]), [])

    def adapter_repo(self):
        files, fixtures = {}, os.path.join(FIXTURES, "maven.r0")
        for top, _, names in os.walk(fixtures):
            for name in names:
                full = os.path.join(top, name)
                rel = os.path.relpath(full, FIXTURES).replace(os.sep, "/")
                with open(full, "rb") as f:
                    files[f".ekit/adapters/{rel}"] = f.read()
        with open(os.path.join(FIXTURES, "maven.toml"), "rb") as f:
            files[".ekit/adapters/maven.toml"] = f.read()
        return files, self.commit(files)

    def test_an_adapter_and_its_fixtures_are_written_from_one_call(self):
        files, sha = self.adapter_repo()
        dest = os.path.join(self.repo, "out")
        _, made = self.reads(stack_plan.write_adapter, self.repo, sha, ".ekit/adapters/maven.toml", dest)
        wrote = {}
        for top, _, names in os.walk(dest):
            for name in names:
                with open(os.path.join(top, name), "rb") as f:
                    wrote[os.path.relpath(os.path.join(top, name), dest).replace(os.sep, "/")] = f.read()
        self.assertEqual(wrote, files)
        self.assertEqual(made, [["--batch"]])

    def test_the_plan_and_the_adapter_file_it_names_are_one_call_each(self):
        plan = '[[stack]]\nname = "jvm"\nfolder = "."\nadapter = ".ekit/adapters/maven.toml"\n' \
               'status = "current"\n'
        files, _ = self.adapter_repo()
        sha = self.commit({**files, stack_plan.PATH: plan.encode()})
        got, made = self.reads(stack_plan.at, self.repo, sha)
        self.assertEqual([(e.name, e.adapter.name) for e in got.entries], [("jvm", "maven")])
        self.assertEqual(made, [["--batch"]] * 2)

    def test_all_workflow_files_of_a_side_are_one_call(self):
        def caller(limit):
            return (f"jobs:\n  mech:\n    uses: EricleungDK/ekit/.github/workflows/mech-review.yml@v0\n    with:\n"
                    f"      max-mutants: {limit}\n").encode()

        folder = ".github/workflows/"
        rest = {f"{folder}{n}": b"jobs: {}\n" for n in ("b.yaml", "c.yml", "notes.txt")}
        base = self.commit({**rest, f"{folder}a.yml": caller(60)})
        head = self.commit({**rest, f"{folder}a.yml": caller(50)}, base)
        got, made = self.reads(r0._workflow_items, self.repo, base, head)
        self.assertEqual(got, [(f"{folder}a.yml", [f"`max-mutants` 60 -> 50 in {folder}a.yml, job `mech`"])])
        self.assertEqual(made, [["--batch"]] * 2)

    def test_the_workflow_files_are_the_yaml_files_of_their_folder(self):
        folder = ".github/workflows/"
        sha = self.commit({f"{folder}a.yml": b"\xffa", f"{folder}in/b.yaml": b"b", f"{folder}c.txt": b"c",
                           f"{folder}sub.yml": (SUBMODULE, None), "d.yml": b"d"})
        self.assertEqual(r0._workflow_texts(self.repo, sha),
                         {f"{folder}a.yml": "\ufffda", f"{folder}in/b.yaml": "b", f"{folder}sub.yml": ""})
        self.assertEqual(r0._workflow_texts(self.repo, "1" * 40), {})  # a commit git does not have

    def test_a_fixture_git_cannot_be_asked_for_by_line_is_written_too(self):
        path = ".ekit/adapters/x.toml"
        sha = self.commit({path: b"x", ".ekit/adapters/x.r0/a\nb": b"\xffbreak", ".ekit/adapters/x.r0/c": b""})
        dest = os.path.join(self.repo, "out")
        stack_plan.write_adapter(self.repo, sha, path, dest)
        wrote = {}
        for name in ("a\nb", "c"):
            with open(os.path.join(dest, ".ekit", "adapters", "x.r0", name), "rb") as f:
                wrote[name] = f.read()
        self.assertEqual(wrote, {"a\nb": b"\xffbreak", "c": b""})

    def test_an_adapter_that_is_not_there_is_not_written(self):
        sha = self.commit({".ekit/adapters/x.r0/c": b"c"})
        dest = os.path.join(self.repo, "out")
        stack_plan.write_adapter(self.repo, sha, ".ekit/adapters/x.toml", dest)
        self.assertEqual(os.listdir(os.path.join(dest, ".ekit", "adapters")), ["x.r0"])


if __name__ == "__main__":
    unittest.main()
