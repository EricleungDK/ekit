"""#107 review F1, F2: the parser's install dir is hostile input (a PR's code can write the parser home before the engine
reads it), so no record read leaves parser_provenance.refused with an exception: a record that is a directory, a FIFO
(never blocks), a link to /dev/zero (never read past the cap), a link loop, unreadable, not UTF-8, binary, nested past
the cap or over the size cap is a named refusal, for each installer's record (pip RECORD, npm package.json, cargo
.crates2.json, gem specification). Through cli.main (R2's one CI entry, no traceback) and at the module's interface."""
import json
import os
import shlex
import shutil
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import adapter_file, parser_cmd, parser_provenance
from test_adapter_cli import BASE, Repo, r2
from test_parser_cli import parser_home, parser_toml

# where each installer keeps the record of package `facts` 1.0.0 in its install dir, and a valid one naming bin `facts`
RECORDS = {
    "pip": ("lib/python3/site-packages/facts-1.0.0.dist-info/RECORD", b"../../../bin/facts,,\n"),
    "npm": ("node_modules/facts/package.json", b'{"version": "1.0.0", "bin": {"facts": "bin/facts.js"}}'),
    "cargo": (".crates2.json", b'{"installs": {"facts 1.0.0 (registry+x)": {"bins": ["facts"]}}}'),
    "gem": ("specifications/facts-1.0.0.gemspec", b'Gem::Specification.new do |s|\n  s.name = "facts".freeze\n  s.version = "1.0.0".freeze\n'
                                     b'  s.executables = ["facts"]\nend\n'),
}
PROGRAM = {"pip": "bin/facts", "npm": "node_modules/.bin/facts", "cargo": "bin/facts", "gem": "bin/facts"}


class _Prefixes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def prefix(self, installer):
        """an install dir with the valid record and the program (npm: its bin, and .bin's link to it)."""
        prefix = tempfile.mkdtemp(dir=self.tmp)
        rel, body = RECORDS[installer]
        os.makedirs(os.path.dirname(os.path.join(prefix, rel)), exist_ok=True)
        with open(os.path.join(prefix, rel), "wb") as f:
            f.write(body)
        prog = os.path.join(prefix, PROGRAM[installer])
        os.makedirs(os.path.dirname(prog), exist_ok=True)
        if installer == "npm":
            os.makedirs(os.path.join(prefix, "node_modules", "facts", "bin"))
            open(os.path.join(prefix, "node_modules", "facts", "bin", "facts.js"), "w").close()
            os.symlink("../facts/bin/facts.js", prog)
        else:
            with open(prog, "w") as f:
                f.write("#!/bin/sh\n")
        return prefix, os.path.join(prefix, rel), prog

    def why(self, installer, prefix, prog):
        return parser_provenance.refused(prefix, installer, "facts", "1.0.0", prog)


class HostileRecords(_Prefixes):

    def test_the_valid_records_pass(self):
        for installer in RECORDS:
            with self.subTest(installer):
                prefix, _, prog = self.prefix(installer)
                self.assertIsNone(self.why(installer, prefix, prog))

    def hostile(self):
        """(kind, make(record path)) for each hostile shape of a record file."""
        def directory(p):
            os.remove(p)
            os.mkdir(p)

        def fifo(p):
            os.remove(p)
            os.mkfifo(p)

        def zero(p):
            os.remove(p)
            os.symlink("/dev/zero", p)

        def loop(p):
            os.remove(p)
            os.symlink(os.path.basename(p), p)

        def binary(p):
            with open(p, "wb") as f:
                f.write(b"\x00\xff\xfe\x80" * 64)

        def huge(p):
            with open(p, "wb") as f:
                f.truncate(parser_provenance.MAX_RECORD + 1)

        def deep(p):
            with open(p, "w") as f:
                f.write("[" * 200000 + "]" * 200000)

        return [("a directory", directory), ("a FIFO", fifo), ("a link to /dev/zero", zero), ("a link loop", loop),
                ("binary", binary), ("over the size cap", huge), ("nested 200000 deep", deep)]

    def test_a_hostile_record_is_a_named_refusal(self):
        for installer in RECORDS:
            for kind, make in self.hostile():
                with self.subTest(installer=installer, kind=kind):
                    prefix, rec, prog = self.prefix(installer)
                    make(rec)
                    why = self.why(installer, prefix, prog)
                    self.assertIsInstance(why, str)
                    self.assertTrue(why.startswith("`facts` is not a program the declared package installed "
                                                   f"({installer} facts 1.0.0): "), why)

    def test_an_unreadable_record_or_dir_is_a_named_refusal(self):
        for installer in RECORDS:
            with self.subTest(installer):
                prefix, rec, prog = self.prefix(installer)
                real = os.open

                def denied(path, *a, **k):
                    if os.path.realpath(path) == os.path.realpath(rec):
                        raise PermissionError(13, "Permission denied", path)
                    return real(path, *a, **k)

                with mock.patch.object(parser_provenance.os, "open", denied):
                    why = self.why(installer, prefix, prog)
                self.assertIn("Permission denied", why)
        prefix, _, prog = self.prefix("pip")
        scan = os.scandir

        def no_site(path="."):  # the site-packages dir does not list (glob's own scans still do)
            if str(path).endswith("site-packages"):
                raise PermissionError(13, "Permission denied", path)
            return scan(path)

        with mock.patch.object(parser_provenance.os, "scandir", no_site):
            self.assertIn("Permission denied", self.why("pip", prefix, prog))

    def test_a_site_packages_that_is_a_file_is_a_named_refusal(self):
        prefix, _, prog = self.prefix("pip")
        site = os.path.join(prefix, "lib", "python3", "site-packages")
        shutil.rmtree(site)
        open(site, "w").close()
        self.assertIn("site-packages", self.why("pip", prefix, prog))

    def test_record_text_that_is_not_utf8_is_named(self):
        for installer in RECORDS:
            with self.subTest(installer):
                prefix, rec, prog = self.prefix(installer)
                with open(rec, "ab") as f:
                    f.write(b"\xc3\x28")
                self.assertIn("not UTF-8", self.why(installer, prefix, prog))

    def test_deep_json_is_refused_by_the_reader_not_the_interpreter(self):
        for installer in ("npm", "cargo"):
            with self.subTest(installer):
                prefix, rec, prog = self.prefix(installer)
                with open(rec, "w") as f:
                    f.write('{"a": ' * 100 + "1" + "}" * 100)
                self.assertIn("nested more than", self.why(installer, prefix, prog))

    def test_an_unexpected_error_is_a_named_refusal_never_a_pass(self):  # review N1: the check fails closed
        prefix, rec, prog = self.prefix("npm")
        with open(rec, "w") as f:  # a NUL in the bin path: realpath raises ValueError, which no reader expects
            json.dump({"version": "1.0.0", "bin": {"facts": "cli\u0000.js"}}, f)
        why = self.why("npm", prefix, prog)
        self.assertIsInstance(why, str)
        self.assertIn("its install record does not read (ValueError: ", why)

    def test_a_refusal_is_one_bounded_line(self):  # review N4: hostile names and content never shape the log
        prefix, rec, prog = self.prefix("npm")
        with open(rec, "w") as f:
            json.dump({"version": "1.0.0", "bin": {f"k{i}" + "\n@everyone " * 1000: "x.js" for i in range(5)}}, f)
        prefix2, _, prog2 = self.prefix("pip")
        site = os.path.join(prefix2, "lib", "python3", "site-packages")
        shutil.rmtree(os.path.join(site, "facts-1.0.0.dist-info"))
        os.makedirs(os.path.join(site, "facts-1.0.0\n::error::pwned\u2028x.dist-info"))
        for why in (self.why("npm", prefix, prog), self.why("pip", prefix2, prog2)):
            with self.subTest(why[:60]):
                self.assertLessEqual(len(why), 1000)
                self.assertFalse(any(ord(c) < 0x20 or 0x7f <= ord(c) <= 0x9f or c in "\u2028\u2029" for c in why), why)
        self.assertIn("\\n@everyone", self.why("npm", prefix, prog))  # made visible, not dropped

    def test_the_edges_of_the_control_ranges_are_escaped(self):  # review S2: U+001F, U+007F, U+0080, U+009F
        prefix, rec, prog = self.prefix("npm")
        edges = "\u001f\u007f\u0080\u009f"
        with open(rec, "w") as f:
            json.dump({"version": "1.0.0", "bin": {"k" + edges: "x.js"}}, f)
        why = self.why("npm", prefix, prog)
        self.assertFalse(set(edges) & set(why), ascii(why))
        self.assertIn("k\\u001f\\u007f\\u0080\\u009f", why)
        self.assertIn("(npm facts 1.0.0)", why)  # U+0020 and the printable text around the edges are kept

    def test_format_characters_surrogates_and_c1_are_escaped(self):  # review G4
        prefix, rec, prog = self.prefix("npm")
        odd = "\u202e\u2066\u200b\u0085\u009b"
        with open(rec, "w") as f:
            json.dump({"version": "1.0.0", "bin": {"k" + odd: "x.js"}}, f)
        why = self.why("npm", prefix, prog)
        self.assertFalse(set(odd) & set(why), ascii(why))
        self.assertIn("k\\u202e\\u2066\\u200b\\u0085\\u009b", why)
        prefix, rec, prog = self.prefix("pip")
        site = os.path.dirname(os.path.dirname(rec))
        shutil.rmtree(os.path.dirname(rec))
        os.makedirs(os.path.join(os.fsencode(site), b"facts-1.0.0\xff.dist-info"))  # not UTF-8: a lone surrogate in str
        why = self.why("pip", prefix, prog)
        self.assertIn("1.0.0\\udcff", why)
        why.encode("utf-8")  # strict: no lone surrogate left to print


class Boundaries(_Prefixes):
    """review N6: the caps the docs promise, as literals, and what the depth count must not count."""

    def test_a_record_at_its_cap_reads_and_one_byte_more_does_not(self):  # review N2: a pip RECORD 8 MiB, others 1 MiB
        for installer, cap in (("pip", 8 * 1024 * 1024), ("npm", 1024 * 1024), ("cargo", 1024 * 1024),
                               ("gem", 1024 * 1024)):
            with self.subTest(installer):
                prefix, rec, prog = self.prefix(installer)
                with open(rec, "rb") as f:
                    body = f.read()
                with open(rec, "wb") as f:  # the valid record, padded with whitespace to the cap
                    f.write(body + b"\n" * (cap - len(body)))
                self.assertIsNone(self.why(installer, prefix, prog))
                with open(rec, "ab") as f:
                    f.write(b"\n")
                self.assertIn(f"is over {cap} bytes", self.why(installer, prefix, prog))

    def npm(self, extra):
        prefix, rec, prog = self.prefix("npm")
        with open(rec, "w") as f:
            f.write('{"version": "1.0.0", "bin": {"facts": "bin/facts.js"}, "x": ' + extra + "}")
        return self.why("npm", prefix, prog)

    def test_json_nested_64_deep_reads_and_65_does_not(self):
        self.assertIsNone(self.npm("[" * 63 + "]" * 63))  # 64 with the outer object
        self.assertIn("is nested more than 64 deep", self.npm("[" * 64 + "]" * 64))

    def test_brackets_in_a_json_string_are_text(self):
        self.assertIsNone(self.npm('"' + "[{" * 100 + '"'))
        self.assertIsNone(self.npm('"a\\"' + "[{" * 100 + '"'))  # an escaped quote does not end the string
        self.assertIsNone(self.npm('"a\\\\"'))  # an escaped backslash does not escape the quote after it

    def test_a_bin_in_a_sibling_package_whose_name_starts_with_the_packages_is_outside_it(self):
        prefix, rec, prog = self.prefix("npm")
        evil = os.path.join(prefix, "node_modules", "facts-evil", "bin")
        os.makedirs(evil)
        open(os.path.join(evil, "x.js"), "w").close()
        with open(rec, "w") as f:
            json.dump({"version": "1.0.0", "bin": {"facts": "../facts-evil/bin/x.js"}}, f)
        os.remove(prog)
        os.symlink("../facts-evil/bin/x.js", prog)
        self.assertIn("lies outside the package", self.why("npm", prefix, prog))

    def test_a_record_that_is_no_csv_does_not_hide_one_that_lists_the_program(self):
        prefix, rec, prog = self.prefix("pip")
        site = os.path.dirname(os.path.dirname(rec))
        bad = os.path.join(site, "facts-1.0.0.0.dist-info")  # 1.0.0.0 == 1.0.0, and it sorts first
        os.makedirs(bad)
        with open(os.path.join(bad, "RECORD"), "w") as f:
            f.write("../../../bin/facts," + "x" * 70000 + "\n")  # the naming row past MAX_ROW: not a RECORD row
        self.assertIsNone(self.why("pip", prefix, prog))
        shutil.rmtree(os.path.dirname(rec))
        self.assertIn("is not a RECORD", self.why("pip", prefix, prog))

    def test_at_most_4_records_are_read_per_check(self):  # review G5: the cost of a check is bounded
        prefix, rec, prog = self.prefix("pip")
        site = os.path.dirname(os.path.dirname(rec))
        for v in ("1", "1.0", "1.0.0.0"):  # each equals 1.0.0: with the fixture's, 4 records; only the last lists it
            os.makedirs(os.path.join(site, f"facts-{v}.dist-info"))
            open(os.path.join(site, f"facts-{v}.dist-info", "RECORD"), "w").close()
        self.assertIsNone(self.why("pip", prefix, prog))
        os.makedirs(os.path.join(site, "facts-1.0.0.0.0.dist-info"))
        open(os.path.join(site, "facts-1.0.0.0.0.dist-info", "RECORD"), "w").close()
        self.assertIn("5 install records of facts 1.0.0, more than 4 (an install writes one)",
                      self.why("pip", prefix, prog))
        prefix, rec, prog = self.prefix("gem")
        with open(rec, "rb") as f:
            body = f.read()
        for plat in ("a", "b", "c"):
            with open(rec.replace(".gemspec", f"-{plat}.gemspec"), "wb") as f:
                f.write(body)
        self.assertIsNone(self.why("gem", prefix, prog))  # review S1: exactly 4 specs are read
        with open(rec.replace(".gemspec", "-d.gemspec"), "wb") as f:
            f.write(body)
        self.assertIn("5 install records of facts 1.0.0, more than 4 (an install writes one)",
                      self.why("gem", prefix, prog))

    def test_a_listing_past_100000_entries_is_refused_unread(self):  # review round 6: the dir scans are bounded
        for installer, where in (("pip", "lib/python3/site-packages"), ("gem", "specifications")):
            with self.subTest(installer):
                prefix, rec, prog = self.prefix(installer)
                d = os.path.join(prefix, where)
                have = len(os.listdir(d))
                for i in range(100000 - have):
                    os.close(os.open(os.path.join(d, f"z{i}"), os.O_CREAT | os.O_WRONLY, 0o644))
                self.assertIsNone(self.why(installer, prefix, prog))  # exactly 100000 entries are read
                os.close(os.open(os.path.join(d, "z-last"), os.O_CREAT | os.O_WRONLY, 0o644))
                self.assertIn("holds more than 100000 entries", self.why(installer, prefix, prog))

    def test_at_most_8_lib_python_dirs_are_scanned(self):  # review round 7: the venv's lib/python* scan is bounded
        prefix, rec, prog = self.prefix("pip")
        lib = os.path.join(prefix, "lib")
        for v in range(7):  # with the fixture's python3: 8
            os.makedirs(os.path.join(lib, f"python3.{v}"))
        self.assertIsNone(self.why("pip", prefix, prog))
        os.makedirs(os.path.join(lib, "python3.7"))
        self.assertIn("holds more than 8 python* dirs", self.why("pip", prefix, prog))

    def test_a_json_record_that_is_not_json_or_a_bin_that_is_no_map(self):  # review round 7, J4: in-process
        prefix, rec, prog = self.prefix("cargo")
        with open(rec, "w") as f:
            f.write("{not json")
        self.assertIn("is not JSON", self.why("cargo", prefix, prog))
        prefix, rec, prog = self.prefix("npm")
        with open(rec, "w") as f:
            json.dump({"version": "1.0.0", "bin": ["facts"]}, f)
        self.assertIn("its package.json names no such bin (none)", self.why("npm", prefix, prog))

    def test_a_crlf_gemspec_reads(self):  # rubygems writes LF; a CR before it is tolerated
        prefix, rec, prog = self.prefix("gem")
        with open(rec, "rb") as f:
            body = f.read()
        with open(rec, "wb") as f:
            f.write(body.replace(b"\n", b"\r\n"))
        self.assertIsNone(self.why("gem", prefix, prog))

    def test_a_gemspec_backup_is_no_record(self):
        prefix, rec, prog = self.prefix("gem")
        os.rename(rec, rec + ".bak")
        self.assertIn("no install record", self.why("gem", prefix, prog))


class OneLine(unittest.TestCase):
    """review S3 and its nits: the refusal's one line, at the module's own helper (parser_provenance._line)."""

    def test_the_1000_character_boundary_and_the_cut_mark(self):
        line = parser_provenance._line
        self.assertEqual(line("a" * 1000), "a" * 1000)
        self.assertEqual(line("a" * 1001), "a" * 999 + "\u2026")

    def test_a_cut_never_splits_an_escape(self):
        self.assertEqual(parser_provenance._line("a" * 997 + "\u202e" + "a" * 10), "a" * 997 + "\u2026")
        self.assertEqual(parser_provenance._line("a" * 993 + "\u202e" + "a" * 10), "a" * 993 + "\\u202e\u2026")

    def test_every_escape_is_one_form(self):
        line = parser_provenance._line
        self.assertEqual(line("a\\n"), "a\\\\n")  # a backslash is escaped, so `\\n` is never a newline's escape
        self.assertEqual(line("\ue000\u0378\U000f0000"), "\\ue000\\u0378\\U000f0000")  # Co, Cn, astral Co
        self.assertEqual(line("\uffff"), "\\uffff")  # the last code point with four digits (Cn)
        self.assertEqual(line("\U000e0001"), "\\U000e0001")  # past it, eight (Cf: LANGUAGE TAG)


class HostileThroughR2(unittest.TestCase):
    """the same through cli.main: one CI entry, no traceback, the parser never runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = Repo(os.path.join(tmp.name, "repo"))
        self.base = self.repo.commit({"tests/calc.mini": BASE}, "base")
        self.head = self.repo.commit({"tests/calc.mini": BASE.replace("assertEquals(3,", "assertEquals(4,")}, "head")
        self.home = parser_home(self)
        self.ran = os.path.join(self.tmp, "ran.jsonl")
        self.path = os.path.join(self.tmp, "p.toml")
        with open(self.path, "w") as f:
            f.write(parser_toml("--record " + shlex.quote(self.ran)))
        self.prefix = parser_cmd.prefix(adapter_file.load(self.path).parser, self.home)

    def test_a_site_packages_file_or_a_record_fifo_is_one_ci_entry(self):
        site = os.path.join(self.prefix, "lib", "python3", "site-packages")
        rec = os.path.join(site, "mini_facts-1.0.0.dist-info", "RECORD")
        for kind in ("fifo", "file"):
            with self.subTest(kind):
                if kind == "fifo":
                    os.remove(rec)
                    os.mkfifo(rec)
                else:
                    shutil.rmtree(site)
                    open(site, "w").close()
                r = r2(self.repo, self.base, self.head, adapter=self.path)
                self.assertEqual(r.returncode, 1, r.stderr)
                ents = json.loads(r.stdout)["entries"]
                self.assertEqual([(e["check"], e["class"]) for e in ents], [("CI", "adapter-fix")])
                self.assertIn("`mini-facts` is not a program the declared package installed (pip mini-facts 1.0.0)",
                              ents[0]["problem"])
                self.assertFalse(os.path.exists(self.ran), "the parser ran")


if __name__ == "__main__":
    unittest.main()
