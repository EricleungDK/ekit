"""The files a check reads from git come in one git call, however many they are (#248), and read as they did one by one:
gitio.files_at and gitio.blob_reader, and the checks that use them (R2, an adapter file's R0 proof, R0's census)."""
import os
import random
import shutil
import subprocess
import tempfile
import unittest
import zlib
from unittest import mock

import _kit
from scripts.mech_review import gitio, r0_runtime, stack_plan
from scripts.mech_review.parser_cmd import ParserError
from scripts.mech_review.r2 import r2
from scripts.mech_review.stack import ADAPTERS, PythonAdapter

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
                 "f blob 3": b"named like git's own line", "z.txt": b"last\n"}
        sha = self.commit(files)
        paths = ["a.txt", "gone", "empty", "dir", "sub", "link", "bytes", "gone blob 3", "no end", ODD, "f blob 3",
                 "dir/in.txt", "z.txt"]
        got, made = self.reads(gitio.files_at, self.repo, sha, paths)
        self.assertEqual(got, {"a.txt": b"one\ntwo\n", "gone": None, "empty": b"", "dir": None, "sub": None,
                               "link": b"a.txt", "bytes": files["bytes"], "gone blob 3": None, "no end": b"x",
                               ODD: b"odd", "f blob 3": files["f blob 3"], "dir/in.txt": b"in\n", "z.txt": b"last\n"})
        self.assertEqual(list(got), paths)
        self.assertEqual(made, [["--batch"]])

    def test_a_name_that_is_not_one_line_is_asked_for_alone(self):
        sha = self.commit({"a\nb": b"break", "end\r": b"return", "mid\rdle": b"mid", "d\ne/f": b"in", "a": b"plain"})
        got, made = self.reads(gitio.files_at, self.repo, sha, ["a\nb", "end\r", "mid\rdle", "d\ne", "no\nne", "a"])
        self.assertEqual(got, {"a\nb": b"break", "end\r": b"return", "mid\rdle": b"mid", "d\ne": None, "no\nne": None,
                               "a": b"plain"})
        self.assertEqual(made, [["--batch"], ["-t", f"{sha}:a\nb"], ["blob", f"{sha}:a\nb"], ["-t", f"{sha}:end\r"],
                                ["blob", f"{sha}:end\r"], ["-t", f"{sha}:d\ne"], ["-t", f"{sha}:no\nne"]])

    def test_a_name_with_a_nul_is_never_read_as_the_name_before_it(self):
        """git ends its input line there: it would answer with the file `a`"""
        sha = self.commit({"a": b"a"})
        for call in (gitio.file_at, lambda repo, rev, path: gitio.blob_reader(repo, [(rev, path)])(rev, path)):
            with self.assertRaisesRegex(ValueError, "null byte"):
                call(self.repo, sha, "a\0b")

    def test_no_path_asks_git_nothing(self):
        self.assertEqual(self.reads(gitio.files_at, self.repo, "HEAD", []), ({}, []))
        self.assertEqual(self.reads(gitio.blob_reader, self.repo, [])[1], [])

    def test_file_at_is_one_file_or_none(self):
        sha = self.commit({"a": b"\xffa", "d/b": b"b"})
        self.assertEqual([gitio.file_at(self.repo, sha, p) for p in ("a", "d", "gone")], [b"\xffa", None, None])
        self.assertIsNone(gitio.file_at(self.repo, "f" * 40, "a"))  # no such commit

    def test_outside_a_repo_no_file_is_there(self):
        shutil.rmtree(os.path.join(self.repo, ".git"))
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": os.path.dirname(self.repo)}):
            self.assertEqual(gitio.files_at(self.repo, "HEAD", ["a", "b"]), {"a": None, "b": None})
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

    def outcome(self, call, *args):
        try:
            return call(self.repo, *args)
        except gitio.Die as e:
            return str(e)

    def object_path(self, oid):
        return os.path.join(self.repo, ".git", "objects", oid[:2], oid[2:])

    def rewrite(self, sha, path, raw):
        """the object of the file at path holds raw instead"""
        at = self.object_path(gitio.git(self.repo, "rev-parse", f"{sha}:{path}").strip())
        os.chmod(at, 0o644)
        with open(at, "wb") as f:
            f.write(raw)

    def test_a_damaged_object_stops_no_other_file(self):
        """git ends the one call at the damaged file: each is then read alone, and that one alone is the error"""
        noise = random.Random(248).randbytes(9000)  # no shorter once compressed: the cut leaves its header whole
        sha = self.commit({"a": b"a", "bad": noise, "z": b"z"})
        self.rewrite(sha, "bad", zlib.compress(b"blob 9000\0" + noise)[:5000])
        with self.assertRaises(gitio.Die) as one:
            gitio.blob(self.repo, sha, "bad")
        with self.assertRaises(gitio.Die) as several:
            gitio.files_at(self.repo, sha, ["a", "bad", "z"])
        self.assertEqual(str(several.exception), str(one.exception))
        read = gitio.blob_reader(self.repo, [(sha, "a"), (sha, "bad"), (sha, "z")])
        self.assertEqual((read(sha, "a"), read(sha, "z")), ("a", "z"))

    def test_an_object_of_another_size_than_it_says_reads_as_it_does_alone(self):
        text = b"hel\nlo"
        for said in (3, 4, 5, 7, 8, 100000):
            sha = self.commit({"a": b"a", f"bad{said}": text + b"%d" % said, "z": b"z"})
            bad = f"bad{said}"
            self.rewrite(sha, bad, zlib.compress(b"blob %d\0" % said + text))
            alone = self.outcome(gitio._file_alone, sha, bad)
            for paths in ([bad], [bad, "gone"], ["a", bad, "z"]):
                with self.subTest(said=said, paths=paths):
                    got = self.outcome(gitio.files_at, sha, paths)
                    self.assertEqual(got[bad] if isinstance(got, dict) else got, alone)
                    if isinstance(got, dict) and "z" in paths:
                        self.assertEqual((got["a"], got["z"]), (b"a", b"z"))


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

    def test_an_adapters_proof_reads_no_file_alone(self):
        _, sha = self.adapter_repo()
        r, made = self.reads(_kit.run_cli, ["r0", "--repo", self.repo, "--base", sha, "--head", sha, "--stack", "maven"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("18 of 18 cases proved", r.stdout)
        self.assertEqual([m for m in made if m[0] == "blob"], [])  # every content came in a batch

    def test_the_census_reads_every_test_file_in_one_call(self):
        sha = self.commit({"tests/test_a.py": checks("a", 1), "tests/test_b.py": b"\xff", "tests/data.txt": b"no",
                           "app.py": b"x = 1\n", "web/tests/test_c.py": checks("c", 1)})
        rv = gitio.Review(self.repo, sha, sha, ADAPTERS["python"](), ["**/tests/**", "tests/**"])
        got, made = self.reads(r0_runtime._test_files, rv, sha)
        self.assertEqual(got, {"tests/test_a.py": checks("a", 1).decode(), "tests/test_b.py": "\udcff",
                               "web/tests/test_c.py": checks("c", 1).decode()})
        self.assertEqual(made, [["--batch"]])
        got, _ = self.reads(r0_runtime._test_files, rv._replace(project_dir="web"), sha)
        self.assertEqual(list(got), ["web/tests/test_c.py"])


if __name__ == "__main__":
    unittest.main()
