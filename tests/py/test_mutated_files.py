"""#246: a shard does not generate the baseline's mutants again. The baseline hands on the three files mutmut 3.8.1 writes
for each file it mutates (`mutants/<file>`, `.meta`, `.spans`) beside its stats; a shard that uses those stats puts the
files where its own mutmut finds them. mutmut generates nothing for a file whose mutated copy is newer than its source
(__main__.py create_mutants_for_file)."""
import os
import tempfile
import unittest
import warnings
import zipfile

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutated_files
from test_mutmut_run import SUB1, SUB2
from test_r3_stats import STATUSES, Handoff, StatsMutmut

KINDS = ("", ".meta", ".spans")  # the order mutmut writes them in


def read(path):
    with open(path, "rb") as f:
        return f.read()


class Generating(StatsMutmut):
    """StatsMutmut that also mutates calc.py as mutmut 3.8.1 does: each `run` whose mutated copy is missing, or not newer
    than its source, generates it (generated counts them) and writes the .meta and the .spans after it. spoil: a file of
    the three that the suite writes again once they are made."""

    def __init__(self, statuses, spoil=None, **kw):
        super().__init__(statuses, **kw)
        self.generated, self.spoil, self.files = 0, spoil, None

    def __call__(self, argv, cwd, timeout):
        if argv[1:2] != ["run"]:
            return super().__call__(argv, cwd, timeout)
        source, copy = os.path.join(cwd, "calc.py"), os.path.join(cwd, "mutants", "calc.py")
        if not os.path.exists(copy) or os.stat(source).st_mtime_ns >= os.stat(copy).st_mtime_ns:
            self.generated += 1
            os.makedirs(os.path.dirname(copy), exist_ok=True)
            now = os.stat(source).st_mtime_ns
            for i, kind in enumerate(KINDS + ((self.spoil,) if self.spoil is not None else ())):
                with open(copy + kind, "w") as f:
                    f.write(f"calc.py{kind} by {self.mark}")
                os.utime(copy + kind, ns=(now, now + 1000 * (i + 1)))
        self.files = [read(copy + kind) for kind in KINDS]  # what this run works with
        return super().__call__(argv, cwd, timeout)


class Shard(Handoff):
    def given(self, spoil=None, **kw):
        """a shard's mutmut, given what the baseline left in the stats dir"""
        base = Generating(STATUSES, mark="baseline", spoil=spoil)
        self.baseline_cli(base)
        self.assertEqual(base.generated, 1)
        fake = Generating(STATUSES, **kw)
        self.env = self.shard(fake, "--stats-in", self.stats)
        return fake

    def test_a_shard_generates_no_mutant_the_baseline_generated(self):
        own = Generating(STATUSES)
        want = self.shard(own)
        self.assertEqual((own.generated, own.stats_runs), (1, 1))
        fake = self.given()
        self.assertEqual((fake.generated, fake.stats_runs), (0, 0))
        self.assertEqual(fake.files, [f"calc.py{kind} by baseline".encode() for kind in KINDS])
        self.assertEqual(self.env["entries"], want["entries"])
        got = self.env["checks"]["R3"]
        self.assertEqual([got[k] for k in ("status", "tested", "total")],
                         [want["checks"]["R3"][k] for k in ("status", "tested", "total")])
        self.assertTrue(got["note"].endswith("; stats from the baseline (no stats run here)"), got["note"])

    def test_stats_of_another_run_bring_no_files(self):
        fake = self.given(env="another python\n")
        self.assertEqual((fake.generated, fake.stats_runs), (1, 1))
        self.assertEqual(fake.files, [f"calc.py{kind} by shard".encode() for kind in KINDS])

    def test_a_file_the_suite_wrote_after_mutmut_is_not_handed_on(self):
        for spoil in KINDS[:2]:
            with self.subTest(spoil=spoil):
                fake = self.given(spoil=spoil)
                self.assertEqual((fake.generated, fake.stats_runs), (1, 0))

    def test_an_earlier_baselines_files_are_gone_when_this_one_keeps_none(self):
        self.given()
        left = os.listdir(self.stats)
        self.assertEqual(len(left), 3)  # the stats, their key, the mutated files
        self.baseline_cli(Generating(STATUSES, env_rc=1))  # no key without its python: nothing is kept
        self.assertEqual(os.listdir(self.stats), [])


class Archive(unittest.TestCase):
    """save and load on a crate's files themselves"""

    PATHS = ["src/a.py", "b.py"]

    def setUp(self):
        self.crate, self.out, self.shard = (self.dir() for _ in range(3))
        self.want = {}
        for n, path in enumerate(self.PATHS):
            for i, kind in enumerate(KINDS):
                self.want[path + kind] = f"{path}{kind}\r\n\u00e9".encode() * 50
                self.write(self.crate, path + kind, self.want[path + kind], 1000 * n + i)

    def dir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return tmp.name

    def write(self, crate, name, data, at):
        file = os.path.join(crate, "mutants", name)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        with open(file, "wb") as f:
            f.write(data)
        os.utime(file, ns=(10 ** 18 + at, 10 ** 18 + at))

    def handed(self):
        """{name: bytes} of what a shard's mutants/ holds once the archive is loaded into it"""
        shard = self.dir()
        mutated_files.load(shard, self.PATHS, self.out)
        top = os.path.join(shard, "mutants")
        return {os.path.relpath(os.path.join(d, f), top).replace(os.sep, "/"): read(os.path.join(d, f))
                for d, _, names in os.walk(top) for f in names}

    def test_every_file_arrives_as_it_was(self):
        mutated_files.save(self.crate, self.PATHS, self.out)
        self.assertEqual(self.handed(), self.want)
        self.assertLess(os.path.getsize(os.path.join(self.out, mutated_files.ARCHIVE)), sum(map(len, self.want.values())))

    def test_files_already_there_are_replaced_by_newer_ones(self):
        mutated_files.save(self.crate, self.PATHS, self.out)
        self.write(self.shard, "b.py", b"old", 0)
        mutated_files.load(self.shard, self.PATHS, self.out)
        file = os.path.join(self.shard, "mutants", "b.py")
        self.assertEqual(read(file), self.want["b.py"])
        self.assertGreater(os.stat(file).st_mtime_ns, 10 ** 18 + 10 ** 9)  # now, not the baseline's time

    def test_a_file_without_all_three_is_left_out_and_the_next_one_kept(self):
        only_b = {name: data for name, data in self.want.items() if name.startswith("b.py")}
        for kind in KINDS:
            with self.subTest(kind=kind):
                gone = os.path.join(self.crate, "mutants", "src/a.py" + kind)
                os.rename(gone, gone + ".away")
                mutated_files.save(self.crate, self.PATHS, self.out)
                os.rename(gone + ".away", gone)
                self.assertEqual(self.handed(), only_b)

    def test_a_file_written_again_after_the_next_is_left_out(self):
        only_b = {name: data for name, data in self.want.items() if name.startswith("b.py")}
        for kind, at in (("", 2), (".meta", 3)):
            with self.subTest(kind=kind):
                self.write(self.crate, "src/a.py" + kind, b"the suite's", at)
                mutated_files.save(self.crate, self.PATHS, self.out)
                self.assertEqual(self.handed(), only_b)
                self.write(self.crate, "src/a.py" + kind, self.want["src/a.py" + kind], KINDS.index(kind))

    def test_three_files_of_one_time_are_kept(self):
        # a file system whose clock ticks slower than mutmut writes
        for kind in KINDS:
            self.write(self.crate, "b.py" + kind, self.want["b.py" + kind], 5)
        mutated_files.save(self.crate, self.PATHS, self.out)
        self.assertEqual(self.handed(), self.want)

    def test_no_archive_or_a_damaged_one_leaves_nothing(self):
        self.assertEqual(self.handed(), {})
        mutated_files.save(self.crate, self.PATHS, self.out)
        archive = os.path.join(self.out, mutated_files.ARCHIVE)
        good = read(archive)
        tries = [good[:n] for n in range(0, len(good), 7)]  # cut short, and one byte wrong at a time
        tries += [good[:n] + bytes([good[n] ^ bit]) + good[n + 1:] for n in range(len(good)) for bit in (1, 64, 255)]
        for data in tries:
            with open(archive, "wb") as f:
                f.write(data)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # zipfile's own, on two entries that now overlap
                got = self.handed()
            # a byte no reader looks at changes nothing; a member that lost its name takes its file's other two with it
            whole = [path for path in self.PATHS if path in got]
            self.assertEqual(got, {path + kind: self.want[path + kind] for path in whole for kind in KINDS})

    def test_two_of_a_files_three_are_not_used(self):
        # mutmut lists no mutant for a mutated file without its .meta: R3 would pass on nothing
        for lost in ("0", "0.meta", "0.spans"):
            with self.subTest(lost=lost):
                with zipfile.ZipFile(os.path.join(self.out, mutated_files.ARCHIVE), "w") as archive:
                    for i, path in enumerate(self.PATHS):
                        for kind in KINDS:
                            if f"{i}{kind}" != lost:
                                archive.writestr(f"{i}{kind}", self.want[path + kind])
                self.assertEqual(self.handed(), {n: d for n, d in self.want.items() if n.startswith("b.py")})


if __name__ == "__main__":
    unittest.main()
