"""#246: a shard does not generate the baseline's mutants again. The baseline hands on the three files mutmut 3.8.1 writes
for each file it mutates (`mutants/<file>`, `.meta`, `.spans`) with its stats' key; a shard that uses those stats puts the
files where its own mutmut finds them. mutmut generates nothing for a file whose mutated copy is newer than its source
(__main__.py create_mutants_for_file)."""
import json
import os
import tempfile
import unittest

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import mutated_files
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
        self.assertEqual(sorted(os.listdir(self.stats)), ["ekit-r3-stats-key.json", "mutmut-stats.json"])
        self.baseline_cli(Generating(STATUSES, env_rc=1))  # no key without its python: nothing is kept
        self.assertEqual(os.listdir(self.stats), [])


class Packed(unittest.TestCase):
    """pack and unpack on a crate's files themselves"""

    PATHS = ["src/a.py", "b.py"]

    def setUp(self):
        self.crate, self.want = self.dir(), {}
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

    def pack(self):
        """what the baseline packs, as the shard reads it: through JSON"""
        return json.loads(json.dumps(mutated_files.pack(self.crate, self.PATHS)))

    def checkout(self, mode=0o644):
        """a shard's crate dir, the sources in it"""
        shard = self.dir()
        for path in self.PATHS:
            file = os.path.join(shard, path)
            os.makedirs(os.path.dirname(file), exist_ok=True)
            with open(file, "w"):
                pass
            os.chmod(file, mode)
        return shard

    def unpacked(self, packed):
        """{name: bytes} of what a shard's mutants/ then holds"""
        shard = self.checkout()
        mutated_files.unpack(shard, self.PATHS, packed)
        top = os.path.join(shard, "mutants")
        return {os.path.relpath(os.path.join(d, f), top).replace(os.sep, "/"): read(os.path.join(d, f))
                for d, _, names in os.walk(top) for f in names}

    def of(self, path):
        return {path + kind: self.want[path + kind] for kind in KINDS}

    def test_every_file_arrives_as_it_was(self):
        packed = self.pack()
        self.assertEqual(self.unpacked(packed), self.want)
        self.assertLess(len(json.dumps(packed)), sum(map(len, self.want.values())))

    def test_files_already_there_are_replaced_by_newer_ones(self):
        shard = self.checkout()
        self.write(shard, "b.py", b"old", 0)
        mutated_files.unpack(shard, self.PATHS, self.pack())
        file = os.path.join(shard, "mutants", "b.py")
        self.assertEqual(read(file), self.want["b.py"])
        self.assertGreater(os.stat(file).st_mtime_ns, 10 ** 18 + 10 ** 9)  # now, not the baseline's time

    def test_a_mutated_file_has_its_sources_mode(self):
        # mutmut copies the source with its mode and writes into the copy: a suite may run a mutated script as a program
        for mode in (0o755, 0o644):
            with self.subTest(mode=oct(mode)):
                shard = self.checkout(mode)
                mutated_files.unpack(shard, self.PATHS, self.pack())
                self.assertEqual([os.stat(os.path.join(shard, "mutants", path)).st_mode for path in self.PATHS],
                                 [os.stat(os.path.join(shard, path)).st_mode for path in self.PATHS])

    def test_a_file_without_all_three_is_left_out_and_the_next_one_kept(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                gone = os.path.join(self.crate, "mutants", "src/a.py" + kind)
                os.rename(gone, gone + ".away")
                packed = self.pack()
                os.rename(gone + ".away", gone)
                self.assertEqual(self.unpacked(packed), self.of("b.py"))

    def test_a_file_written_again_after_the_next_is_left_out(self):
        for kind, at in (("", 2), (".meta", 3)):
            with self.subTest(kind=kind):
                self.write(self.crate, "src/a.py" + kind, b"the suite's", at)
                self.assertEqual(self.unpacked(self.pack()), self.of("b.py"))
                self.write(self.crate, "src/a.py" + kind, self.want["src/a.py" + kind], KINDS.index(kind))

    def test_three_files_of_one_time_are_kept(self):
        # a file system whose clock ticks slower than mutmut writes
        for kind in KINDS:
            self.write(self.crate, "b.py" + kind, self.want["b.py" + kind], 5)
        self.assertEqual(self.unpacked(self.pack()), self.want)

    def test_what_pack_did_not_make_is_not_used_and_the_next_file_is(self):
        # never two of a file's three: mutmut lists no mutant for one without its .meta, and R3 would pass on nothing
        for packed in (None, [], "src/a.py", 1, {}):
            with self.subTest(packed=packed):
                self.assertEqual(self.unpacked(packed), {})
        good = self.pack()["src/a.py"]
        for texts in (None, 5, "", [], good[:2], good[1:], good + good[:1], [good[0], None, good[2]],
                      [good[0], good[1][:-8], good[2]], [good[0], "*" + good[1], good[2]], [good[0], "\u00e9", good[2]],
                      [good[0], good[1], "AAAA"]):
            with self.subTest(texts=texts):
                self.assertEqual(self.unpacked(dict(self.pack(), **{"src/a.py": texts})), self.of("b.py"))


if __name__ == "__main__":
    unittest.main()
