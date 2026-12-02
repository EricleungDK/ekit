"""#107, the owner's decision (docs/adr/0002): the parser is a program its declared, pinned package itself installed, as
the installer's own record says. A program the install dir holds that the package did not install (the venv's
`python`, a dependency's script) is refused, one blocking CI entry naming it, and never runs. R2 through cli.main in
this process; each installer's record at parser_provenance's interface (install dir, installer, package, version,
program), bin/ and Windows' Scripts/ layouts."""
import json
import os
import shlex
import shutil
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import adapter_file, parser_cmd, parser_provenance, programs
from test_adapter_cli import BASE, Repo, r2
from test_parser_cli import parser_home, parser_toml

# what rubygems 3.5.22 wrote on `gem install` of a gem with `s.executables = ["fä", "facts"]` (see
# Records.test_the_gemspec_rubygems_installs_for_an_escaped_name)
RUBYGEMS_3_5_22_SPEC = """# -*- encoding: utf-8 -*-
# stub: facts 1.0.0 ruby lib

Gem::Specification.new do |s|
  s.name = "facts".freeze
  s.version = "1.0.0".freeze

  s.required_rubygems_version = Gem::Requirement.new(">= 0".freeze) if s.respond_to? :required_rubygems_version=
  s.require_paths = ["lib".freeze]
  s.authors = ["t".freeze]
  s.bindir = "exe".freeze
  s.date = "2026-12-02"
  s.executables = ["f\\u00E4".freeze, "facts".freeze]
  s.files = ["exe/facts".freeze, "exe/f\\u00E4".freeze]
  s.licenses = ["MIT".freeze]
  s.rubygems_version = "3.5.22".freeze
  s.summary = "t".freeze

  s.installed_by_version = "3.5.22".freeze
end
"""


def gemspec(name, version, exes):
    """a specification as rubygems writes one (Specification#to_ruby): its name, version and executables."""
    return (f'Gem::Specification.new do |s|\n  s.name = "{name}".freeze\n  s.version = "{version}".freeze\n'
            f"  s.executables = {exes}\nend\n")


WHY = ("`{name}` is not a program the declared package installed ({installer} {package} {version}): {why}; the parser "
       "is a program of the package itself, never a dependency's or the environment's")


class ParserProvenanceR2(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repo = Repo(os.path.join(tmp.name, "repo"))
        self.base = self.repo.commit({"tests/calc.mini": BASE}, "base")
        self.head = self.repo.commit({"tests/calc.mini": BASE.replace("assertEquals(3,", "assertEquals(4,")}, "head")
        self.home = parser_home(self)
        self.record = os.path.join(self.tmp, "ran.jsonl")
        path = os.path.join(self.tmp, "p.toml")
        with open(path, "w") as f:
            f.write(parser_toml("--record " + shlex.quote(self.record)))
        self.path = path
        self.parser = adapter_file.load(path).parser
        self.prefix = parser_cmd.prefix(self.parser, self.home)
        self.info = os.path.join(self.prefix, "lib", "python3", "site-packages", "mini_facts-1.0.0.dist-info")

    def entries(self):
        r = r2(self.repo, self.base, self.head, adapter=self.path)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return json.loads(r.stdout)["entries"]

    def refused(self, why):
        ents = self.entries()
        self.assertEqual([(e["check"], e["class"], e["severity"]) for e in ents], [("CI", "adapter-fix", "fail")])
        self.assertEqual(ents[0]["problem"], "the adapter's parser failed: parser `mini-facts` on tests/calc.mini: "
                         + WHY.format(name="mini-facts", installer="pip", package="mini-facts", version="1.0.0",
                                      why=why))
        self.assertFalse(os.path.exists(self.record), "a program the package did not install ran")

    def test_the_packages_own_program_runs(self):
        self.assertEqual([e["check"] for e in self.entries()], ["R2"])
        self.assertTrue(os.path.exists(self.record))

    def test_a_program_no_record_lists_is_refused(self):  # the venv's own `python`, a file planted in bin/
        shutil.rmtree(self.info)
        self.refused("no install record (no mini-facts dist-info with a RECORD in the venv's site-packages)")

    def test_a_dependencys_script_is_refused(self):
        program = parser_cmd.program_path(self.parser, self.home)
        with open(os.path.join(self.info, "RECORD"), "w") as f:
            f.write("mini_facts/__init__.py,,\n")
        dep = os.path.join(os.path.dirname(self.info), "facts_core-2.0.dist-info")
        os.makedirs(dep)
        with open(os.path.join(dep, "RECORD"), "w") as f:  # what the dependency's install wrote
            f.write("../../../bin/mini-facts,,\n")
        self.refused(f"its install record ({os.path.join(self.info, 'RECORD')}) does not list {program}")

    def relink(self, target_name):
        """bin/mini-facts made a link to a copy of itself named target_name outside the install dir: the RECORD still
        lists bin/mini-facts."""
        program = parser_cmd.program_path(self.parser, self.home)
        where = os.path.join(self.tmp, "elsewhere")
        os.makedirs(where, exist_ok=True)
        real = os.path.join(where, target_name)
        shutil.copy(program, real)
        os.chmod(real, 0o755)
        os.remove(program)
        os.symlink(real, program)
        return real

    def test_a_record_listed_program_that_links_to_a_launcher_is_refused(self):  # review F4
        for name in ("bash", "python3.12", "setsid", "SH.exe"):
            with self.subTest(name):
                real = self.relink(name)
                ents = self.entries()
                self.assertEqual([(e["check"], e["class"], e["severity"]) for e in ents], [("CI", "adapter-fix", "fail")])
                self.assertEqual(ents[0]["problem"], "the adapter's parser failed: parser `mini-facts` on "
                                 f"tests/calc.mini: `mini-facts` resolves to {real}, an interpreter, shell or launcher: it "
                                 "runs what it is given; the parser is a program of the package itself")
                self.assertFalse(os.path.exists(self.record), "a launcher ran")

    def test_a_record_listed_program_that_links_out_of_the_install_dir_is_refused(self):  # review F4
        real = self.relink("facts")
        ents = self.entries()
        self.assertEqual(ents[0]["problem"], "the adapter's parser failed: parser `mini-facts` on tests/calc.mini: "
                         f"`mini-facts` resolves to {real}, outside the install dir {self.prefix}: the parser is a "
                         "program of the package itself")
        self.assertFalse(os.path.exists(self.record), "a program outside the install dir ran")


class Records(unittest.TestCase):
    """each installer's record, read by parser_provenance.refused; None is ok, else the reason."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = tmp.name

    def program(self, rel):
        path = os.path.join(self.prefix, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(path, 0o755)
        return path

    def why(self, installer, package, program):
        return parser_provenance.refused(self.prefix, installer, package, "1.0.0", program)

    def test_pip_windows_layout(self):  # a Windows venv: Lib/site-packages, Scripts/<name>.exe
        prog = self.program("Scripts/facts.exe")
        info = os.path.join(self.prefix, "Lib", "site-packages", "Facts.Kit-1.0.0.dist-info")
        os.makedirs(info)
        with open(os.path.join(info, "RECORD"), "w") as f:
            f.write("../../Scripts/facts.exe,sha256=x,12\n")
        self.assertIsNone(self.why("pip", "facts-kit", prog))
        pip = self.program("Scripts/pip.exe")  # the venv's own pip: in Scripts/, not in the package's RECORD
        self.assertIn("does not list", self.why("pip", "facts-kit", pip))
        self.assertIn("no install record", self.why("pip", "other", prog))

    def test_npm_bin_and_its_link(self):
        pkg = os.path.join(self.prefix, "node_modules", "@ekit", "facts")
        dep = os.path.join(self.prefix, "node_modules", "dep")
        for d, meta in ((pkg, {"version": "1.0.0", "bin": {"facts": "./bin/facts.js"}}),
                         (dep, {"version": "1.0.0", "bin": "bin/dep.js"})):
            os.makedirs(os.path.join(d, "bin"))
            with open(os.path.join(d, "package.json"), "w") as f:
                json.dump(meta, f)
            for js in ("facts.js", "dep.js"):
                open(os.path.join(d, "bin", js), "w").close()
        bin_dir = os.path.join(self.prefix, "node_modules", ".bin")
        os.makedirs(bin_dir)
        os.symlink("../@ekit/facts/bin/facts.js", os.path.join(bin_dir, "facts"))
        os.symlink("../dep/bin/dep.js", os.path.join(bin_dir, "dep"))
        os.symlink("../dep/bin/facts.js", os.path.join(bin_dir, "other"))
        self.assertIsNone(self.why("npm", "@ekit/facts", os.path.join(bin_dir, "facts")))
        self.assertIsNone(self.why("npm", "dep", os.path.join(bin_dir, "dep")))  # a string bin: the package's name
        self.assertEqual(self.why("npm", "@ekit/facts", os.path.join(bin_dir, "dep")),
                         WHY.format(name="dep", installer="npm", package="@ekit/facts", version="1.0.0",
                                    why="its package.json names no such bin (facts)"))
        os.remove(os.path.join(bin_dir, "facts"))
        os.symlink("../dep/bin/facts.js", os.path.join(bin_dir, "facts"))  # the name, linked elsewhere
        self.assertIn("is not npm's link to the package's bin `./bin/facts.js`",
                      self.why("npm", "@ekit/facts", os.path.join(bin_dir, "facts")))
        self.assertIn("no install record", self.why("npm", "absent", os.path.join(bin_dir, "facts")))
        with mock.patch.object(programs, "WINDOWS_HOST", True):  # Windows: npm's .cmd shim, by its name
            shim = self.program("node_modules/.bin/facts.cmd")
            self.assertIsNone(self.why("npm", "@ekit/facts", shim))

    def test_an_npm_bin_outside_the_package_is_refused(self):  # review F3
        outside = self.program("elsewhere/facts.js")
        pkg = os.path.join(self.prefix, "node_modules", "facts")
        os.makedirs(pkg)
        link = os.path.join(self.prefix, "node_modules", ".bin", "facts")
        os.makedirs(os.path.dirname(link))
        os.symlink(outside, link)
        for bins in ({"facts": os.path.relpath(outside, pkg)}, {"facts": outside}, outside):
            with self.subTest(bins):
                with open(os.path.join(pkg, "package.json"), "w") as f:
                    json.dump({"version": "1.0.0", "bin": bins}, f)
                self.assertIn("lies outside the package", self.why("npm", "facts", link))

    def test_cargo_crates2(self):
        prog = self.program("bin/rs-facts")
        dep = self.program("bin/helper")
        with open(os.path.join(self.prefix, ".crates2.json"), "w") as f:
            json.dump({"installs": {"rs-facts 1.0.0 (registry+x)": {"bins": ["rs-facts"]},
                                    "helper 0.1.0 (registry+x)": {"bins": ["helper"]}}}, f)
        self.assertIsNone(self.why("cargo", "rs-facts", prog))
        self.assertIn("lists no bin helper for it", self.why("cargo", "rs-facts", dep))
        os.remove(os.path.join(self.prefix, ".crates2.json"))
        self.assertIn("no install record", self.why("cargo", "rs-facts", prog))

    def test_gem_specification(self):
        prog = self.program("bin/rb-facts")
        dep = self.program("bin/rbf-core")
        os.makedirs(os.path.join(self.prefix, "specifications"))
        for name, exes in (("rb-facts-1.0.0", '["rb-facts".freeze, "rbf".freeze]'), ("rb-facts-core-1.0.0", '["rbf-core"]')):
            with open(os.path.join(self.prefix, "specifications", name + ".gemspec"), "w") as f:
                f.write(gemspec(*name.rsplit("-", 1), exes))
        self.assertIsNone(self.why("gem", "rb-facts", prog))
        self.assertIn("lists no executable rbf-core", self.why("gem", "rb-facts", dep))  # rb-facts-core's, not rb-facts'
        self.assertIsNone(self.why("gem", "rb-facts-core", dep))
        self.assertIn("no install record", self.why("gem", "absent", prog))

    def test_a_gem_executable_listed_after_an_escaped_one_is_found(self):  # review round 6, H1
        prog = self.program("bin/facts")
        specs = os.path.join(self.prefix, "specifications")
        os.makedirs(specs)
        for exes, ok in (('["f\\u00E4".freeze, "facts".freeze]', True),  # as rubygems 3.5 writes `fä`
                         ('["a\\"b".freeze, "facts".freeze]', True),  # an escaped quote before it
                         ('["a\\\\".freeze, "facts".freeze]', True),  # a backslash at the end of a body
                         ('["fa\\cts".freeze]', False),  # a body with an escape is not the name
                         ('["\\"facts\\"".freeze]', False)):  # nor are quotes escaped around it
            with self.subTest(exes):
                with open(os.path.join(specs, "facts-1.0.0.gemspec"), "w") as f:
                    f.write(gemspec("facts", "1.0.0", exes))
                why = self.why("gem", "facts", prog)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("lists no executable facts", why)

    def test_the_gemspec_rubygems_installs_for_an_escaped_name(self):  # review round 6, H1
        """the exact text rubygems 3.5.22 wrote for `s.executables = ["fä", "facts"]`: `gem build facts.gemspec`, then
        `gem install --local --no-document --install-dir <dir> --bindir <dir>/bin facts-1.0.0.gem` (LANG=C.UTF-8),
        <dir>/specifications/facts-1.0.0.gemspec copied byte for byte"""
        prog = self.program("bin/facts")
        os.makedirs(os.path.join(self.prefix, "specifications"))
        with open(os.path.join(self.prefix, "specifications", "facts-1.0.0.gemspec"), "w") as f:
            f.write(RUBYGEMS_3_5_22_SPEC)
        self.assertIsNone(self.why("gem", "facts", prog))
        self.assertIn("lists no executable fä", self.why("gem", "facts", self.program("bin/fä")))  # escaped: not read

    def test_an_unclosed_string_ends_the_names(self):  # review round 7, J4: in-process
        self.assertEqual(parser_provenance._quoted('"facts'), [])
        self.assertEqual(parser_provenance._quoted('"a".freeze, "facts'), ["a"])
        prog = self.program("bin/facts")
        os.makedirs(os.path.join(self.prefix, "specifications"))
        with open(os.path.join(self.prefix, "specifications", "facts-1.0.0.gemspec"), "w") as f:
            f.write(gemspec("facts", "1.0.0", '["facts]'))
        self.assertIn("lists no executable facts", self.why("gem", "facts", prog))

    def test_the_last_executables_line_counts_and_only_as_rubygems_writes_it(self):  # review round 7
        prog = self.program("bin/facts")
        os.makedirs(os.path.join(self.prefix, "specifications"))
        for exes, ok in (('["facts".freeze]\n  s.executables = ["other".freeze]', False),  # Ruby takes the last
                         ('["other".freeze]\n  s.executables = ["facts".freeze]', True),
                         ('["facts"].freeze', True),
                         ('["x".freeze] # ["facts"]', False),  # a comment after it is no name
                         ('["facts"].freeze + "x"', False)):
            with self.subTest(exes):
                with open(os.path.join(self.prefix, "specifications", "facts-1.0.0.gemspec"), "w") as f:
                    f.write(gemspec("facts", "1.0.0", exes))
                why = self.why("gem", "facts", prog)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("lists no executable facts", why)

    def test_gem_spec_is_the_packages_own_at_the_pinned_version(self):  # review F6
        prog = self.program("bin/rb-facts")
        specs = os.path.join(self.prefix, "specifications")
        os.makedirs(specs)

        def spec(name, exes, platform=""):
            with open(os.path.join(specs, name + platform + ".gemspec"), "w") as f:
                f.write(gemspec(*name.rsplit("-", 1), exes))

        spec("rb-facts-1.0.0", '["rbf"]')
        spec("rb-facts-2fa-1.0.0", '["rb-facts"]')  # a dependency whose name starts with the package's and a digit
        spec("rb-facts-0.9.0", '["rb-facts"]')  # another version's
        self.assertIn("lists no executable rb-facts", self.why("gem", "rb-facts", prog))
        spec("rb-facts-1.0.0", '["rb-facts"]', "-x86_64-linux")  # the pinned version, a platform gem
        self.assertIsNone(self.why("gem", "rb-facts", prog))

    def test_a_gem_spec_names_the_package_and_its_version_inside(self):  # review N7
        prog = self.program("bin/rb-facts")
        specs = os.path.join(self.prefix, "specifications")
        os.makedirs(specs)
        with open(os.path.join(specs, "rb-facts-1.0.0-x-2.0.gemspec"), "w") as f:  # a gem `rb-facts-1.0.0-x` 2.0
            f.write(gemspec("rb-facts-1.0.0-x", "2.0", '["rb-facts"]'))
        self.assertIn("names gem rb-facts-1.0.0-x 2.0", self.why("gem", "rb-facts", prog))
        with open(os.path.join(specs, "rb-facts-1.0.0-x-2.0.gemspec"), "w") as f:  # no name or version in it
            f.write('  s.executables = ["rb-facts"]\n')
        self.assertIn("names gem None None", self.why("gem", "rb-facts", prog))

    def test_a_gem_spec_needs_both_its_name_and_its_version(self):  # review G1
        prog = self.program("bin/rb-facts")
        specs = os.path.join(self.prefix, "specifications")
        os.makedirs(specs)
        path = os.path.join(specs, "rb-facts-1.0.0.gemspec")
        exes = '  s.executables = ["rb-facts".freeze]\n'
        for text, got in (
                (gemspec("other", "1.0.0", '["rb-facts"]'), "other 1.0.0"),  # the right version, another name
                (gemspec("rb-facts", "2.0", '["rb-facts"]'), "rb-facts 2.0"),  # the right name, another version
                # a commented line is no field: the name and version are what the spec sets
                ('  # s.name = "rb-facts".freeze\n  s.version = "1.0.0".freeze\n' + exes, "None 1.0.0"),
                ('  s.name = "rb-facts".freeze\n  # s.version = "1.0.0".freeze\n' + exes, "rb-facts None"),
                # a field the line goes on past is not that string: the whole line is the field
                ('  s.name = "rb-facts".freeze + "x"\n  s.version = "1.0.0".freeze\n' + exes, "None 1.0.0"),
                ('  s.name = "rb-facts".freeze\n  s.version = "1.0.0".freeze + "1"\n' + exes, "rb-facts None")):
            with self.subTest(got):
                with open(path, "w") as f:
                    f.write(text)
                self.assertIn(f"names gem {got}", self.why("gem", "rb-facts", prog))

    def test_go_names_its_one_program_after_the_package_path(self):
        self.assertIsNone(self.why("go", "example.com/x/cmd/facts", self.program("bin/facts")))
        self.assertIsNone(self.why("go", "example.com/facts/v2", self.program("bin/facts")))
        self.assertIsNone(self.why("go", "example.com/x/v1", self.program("bin/v1")))  # v1 is no major suffix
        self.assertEqual(self.why("go", "example.com/x/cmd/facts", self.program("bin/gofmt")),
                         WHY.format(name="gofmt", installer="go", package="example.com/x/cmd/facts", version="1.0.0",
                                    why="go install builds one program for it, `facts` (go keeps no install record: "
                                        "its name is the package path's)"))
        with mock.patch.object(programs, "WINDOWS_HOST", True):
            self.assertIsNone(self.why("go", "example.com/x/cmd/facts", self.program("bin/facts.exe")))


class Pinned(unittest.TestCase):
    """review F9: each record rule a mutant changed without a test noticing."""
    setUp, program, why = Records.setUp, Records.program, Records.why

    def test_cargo_matches_the_crate_by_its_whole_name(self):
        prog = self.program("bin/rs-facts")
        with open(os.path.join(self.prefix, ".crates2.json"), "w") as f:  # another crate whose name starts with it
            json.dump({"installs": {"rs-facts-evil 1.0.0 (registry+x)": {"bins": ["rs-facts"]}}}, f)
        self.assertIn("lists no crate rs-facts", self.why("cargo", "rs-facts", prog))

    def test_a_scoped_npm_packages_string_bin_is_named_after_its_name_without_the_scope(self):
        pkg = os.path.join(self.prefix, "node_modules", "@ekit", "facts")
        os.makedirs(os.path.join(pkg, "bin"))
        open(os.path.join(pkg, "bin", "f.js"), "w").close()
        with open(os.path.join(pkg, "package.json"), "w") as f:
            json.dump({"version": "1.0.0", "bin": "bin/f.js"}, f)
        link = os.path.join(self.prefix, "node_modules", ".bin", "facts")
        os.makedirs(os.path.dirname(link))
        os.symlink("../@ekit/facts/bin/f.js", link)
        self.assertIsNone(self.why("npm", "@ekit/facts", link))

    def test_a_gems_windows_wrapper_is_its_executable(self):
        prog = self.program("bin/rb-facts.bat")
        os.makedirs(os.path.join(self.prefix, "specifications"))
        with open(os.path.join(self.prefix, "specifications", "rb-facts-1.0.0.gemspec"), "w") as f:
            f.write(gemspec("rb-facts", "1.0.0", '["rb-facts".freeze]'))
        with mock.patch.object(programs, "WINDOWS_HOST", True):
            self.assertIsNone(self.why("gem", "rb-facts", prog))
        self.assertIn("lists no executable rb-facts.bat", self.why("gem", "rb-facts", prog))  # POSIX: another name

    def test_an_unreadable_record_does_not_hide_one_that_lists_the_program(self):
        """decided: every record of the package is read; one that lists the program is enough, and only when none
        does is an unreadable one named."""
        prog = self.program("bin/facts")
        site = os.path.join(self.prefix, "lib", "python3", "site-packages")
        os.makedirs(os.path.join(site, "facts-1.0.dist-info", "RECORD"))  # 1.0 == 1.0.0; a dir, so it does not read
        self.assertIn("does not read", self.why("pip", "facts", prog))
        os.makedirs(os.path.join(site, "facts-1.0.0.dist-info"))
        with open(os.path.join(site, "facts-1.0.0.dist-info", "RECORD"), "w") as f:
            f.write("../../../bin/facts,,\n")
        self.assertIsNone(self.why("pip", "facts", prog))


# the RECORD real pip 26.2.2 wrote installing a wheel `evil` 1.0.0 whose one script is named `facts\nx` (a hand-built
# wheel with `evil-1.0.0.data/scripts/facts\nx`, `pip install --no-index ./evil-1.0.0-py3-none-any.whl` into a fresh
# venv): its first row is the quoted field `../../../bin/facts\nx`, which only starts with the path of `bin/facts`
PIP_26_2_2_RECORD = (
    b'"../../../bin/facts\nx",,\r\n'
    b"evil-1.0.0.data/scripts/factsx,sha256=v5SXsQYzGrJAXNZRz5YIN7DLv3dc9slhMwAUsFa9pAE,18\r\n"
    b"evil-1.0.0.dist-info/INSTALLER,sha256=zuuue4knoyJ-UwPPXg8fezS7VCrXJQrAP7zeNuwvFQg,4\r\n"
    b"evil-1.0.0.dist-info/METADATA,sha256=SxgdtKeE3cVeAE5jlLX0Q6Pi8wHVE7lAlbsMdkDLT0s,48\r\n"
    b"evil-1.0.0.dist-info/RECORD,,\r\n"
    b"evil-1.0.0.dist-info/REQUESTED,sha256=47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU,0\r\n"
    b"evil-1.0.0.dist-info/WHEEL,sha256=aqXGFb0UxhuyESyS_oF0S_8090OgK_qCvBIDoiT0S30,75\r\n"
    b"evil-1.0.0.dist-info/direct_url.json,sha256=7YnmYvf_qErPyCpvGyorp4JO18Es72V9QjOXNlKXd5c,322\r\n"
    b"evil/__init__.py,sha256=47DEQpj8HBSa-_TImW-5JCeuQeRkm5NMpJWZG3hSuFU,0\r\n")


class PipRows(unittest.TestCase):
    """review round 6, H3 and H4: a RECORD row names the program only by its whole first field, as pip writes it;
    on a Windows host `\\` and `/` and ASCII case compare equal."""
    setUp, program, why = Records.setUp, Records.program, Records.why

    def record(self, rows, site=("lib", "python3", "site-packages")):
        info = os.path.join(self.prefix, *site, "facts-1.0.0.dist-info")
        os.makedirs(info, exist_ok=True)
        with open(os.path.join(info, "RECORD"), "w") as f:
            f.write(rows)

    def test_a_longer_name_or_a_later_field_is_not_the_program(self):
        prog = self.program("bin/facts")
        for rows in ("../../../bin/facts-gui2,,\n", "../../../bin/facts.exe,,\n", "../../../bin/xfacts,,\n",
                     "../../../bin/sub/facts,,\n", "x,../../../bin/facts,,\n", '"../../../bin/facts-gui2",,\n'):
            with self.subTest(rows):
                self.record(rows)
                self.assertIn("does not list", self.why("pip", "facts", prog))
        for rows in ("../../../bin/facts,,\n", '"../../../bin/facts",sha256=x,1\r\n', "a,,\r../../../bin/facts"):
            with self.subTest(rows):
                self.record(rows)
                self.assertIsNone(self.why("pip", "facts", prog))

    def test_a_quoted_first_field_that_only_starts_with_the_path_is_not_the_program(self):  # review round 7, J1
        prog = self.program("bin/facts")
        info = os.path.join(self.prefix, "lib", "python3", "site-packages", "evil-1.0.0.dist-info")
        os.makedirs(info)
        with open(os.path.join(info, "RECORD"), "wb") as f:
            f.write(PIP_26_2_2_RECORD)
        self.assertIn("does not list", parser_provenance.refused(self.prefix, "pip", "evil", "1.0.0", prog))
        for rows in ('"../../../bin/facts\nx",,\n', '"../../../bin/facts\r\nx",1\n',
                     '"junk\n../../../bin/facts,x",1\n', '"junk\n"../../../bin/facts",1\n'):
            with self.subTest(rows):
                self.record(rows)
                self.assertIn("does not list", self.why("pip", "facts", prog))

    def test_the_first_row_naming_the_program_counts_whatever_comes_before_it(self):
        prog = self.program("bin/facts")
        for rows, ok in (("../../../bin/facts-gui2,,\n../../../bin/facts,,\n", True),  # a prefix hit, then the row
                         ("../../../bin/facts-gui2,../../../bin/facts,1\n", False),  # the path in a later field
                         ("a,,\r../../../bin/facts,,\rb,,\r", True)):  # CR line ends, the row not the last
            with self.subTest(rows):
                self.record(rows)
                why = self.why("pip", "facts", prog)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("does not list", why)

    def test_utf8_is_checked_across_the_mib_chunks(self):  # review round 7: a character split at 2**20 reads
        prog = self.program("bin/facts")
        info = os.path.join(self.prefix, "lib", "python3", "site-packages", "facts-1.0.0.dist-info")
        os.makedirs(info, exist_ok=True)
        for ch in ("\u00e4", "\u20ac", "\U0001f600"):  # 2, 3 and 4 bytes
            size = len(ch.encode("utf-8"))
            for before in range(1, size):  # the boundary after each of its bytes but the last
                with self.subTest(ch=ascii(ch), before=before):
                    with open(os.path.join(info, "RECORD"), "wb") as f:
                        f.write(b"x" * (2 ** 20 - before) + ch.encode("utf-8") + b"\n../../../bin/facts,,\n")
                    self.assertIsNone(self.why("pip", "facts", prog))
        with open(os.path.join(info, "RECORD"), "wb") as f:  # a sequence cut at the end, outside the naming row
            f.write(b"../../../bin/facts,,\n\xe2\x82")
        self.assertIn("is not UTF-8 (unexpected end of data)", self.why("pip", "facts", prog))

    def test_the_naming_row_is_at_most_65536_bytes(self):
        prog = self.program("bin/facts")
        head = "../../../bin/facts,"
        for size, ok in ((65536, True), (65537, False)):
            with self.subTest(size):
                self.record(head + "x" * (size - len(head)) + "\n")
                why = self.why("pip", "facts", prog)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("is not a RECORD (a row past 65536 bytes)", why)

    def test_a_windows_host_folds_separators_and_case(self):
        prog = self.program("Scripts/facts.exe")
        for rows in ("..\\..\\Scripts\\facts.exe,,\n", "../../Scripts/Facts.EXE,,\n"):
            with self.subTest(rows):
                self.record(rows, ("Lib", "site-packages"))
                with mock.patch.object(programs, "WINDOWS_HOST", True):
                    self.assertIsNone(self.why("pip", "facts", prog))
                self.assertIn("does not list", self.why("pip", "facts", prog))  # POSIX: another path


class Versions(unittest.TestCase):
    """review N5: the record is the package's at the pinned version (1.0.0), for pip, npm and cargo as for gem."""
    setUp, program, why = Records.setUp, Records.program, Records.why

    def pip(self, dist):
        prog = self.program("bin/facts")
        info = os.path.join(self.prefix, "lib", "python3", "site-packages", dist + ".dist-info")
        os.makedirs(info)
        with open(os.path.join(info, "RECORD"), "w") as f:
            f.write("../../../bin/facts,,\n")
        return self.why("pip", "facts", prog)

    def test_pip(self):
        for dist, ok in (("facts-1.0.0", True), ("facts-1.0", True), ("Facts-1.0.0.0", True), ("facts-9.9.9", False),
                         ("facts-1.0.0rc1", False), ("facts-1.0.0.post1", False), ("facts-1.0.0+local", False),
                         ("facts-1!1.0.0", False)):
            with self.subTest(dist):
                self.setUp()
                why = self.pip(dist)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("no install record at version 1.0.0", why)

    def test_pip_compares_every_part_of_the_version(self):  # review G2
        for dist, pinned in (("facts-1.5", "1.0.0"), ("facts-1.0rc2", "1.0rc1"), ("facts-1.0rc1", "1.0"),
                             ("facts-1.0", "1.0rc1"), ("facts-1.0a1", "1.0rc1"), ("facts-1.0.dev1", "1.0"), ("facts-1.0.post2", "1.0.post1")):
            with self.subTest(dist=dist, pinned=pinned):
                self.setUp()
                prog = self.program("bin/facts")
                info = os.path.join(self.prefix, "lib", "python3", "site-packages", dist + ".dist-info")
                os.makedirs(info)
                with open(os.path.join(info, "RECORD"), "w") as f:
                    f.write("../../../bin/facts,,\n")
                why = parser_provenance.refused(self.prefix, "pip", "facts", pinned, prog)
                self.assertIn(f"no install record at version {pinned} (the venv's site-packages holds facts at "
                              f"{dist.partition('-')[2]})", why)

    def test_npm(self):
        pkg = os.path.join(self.prefix, "node_modules", "facts")
        os.makedirs(os.path.join(pkg, "bin"))
        open(os.path.join(pkg, "bin", "f.js"), "w").close()
        link = os.path.join(self.prefix, "node_modules", ".bin", "facts")
        os.makedirs(os.path.dirname(link))
        os.symlink("../facts/bin/f.js", link)
        for version, ok in (("1.0.0", True), ("9.9.9", False), (None, False), (1, False)):
            with self.subTest(version):
                with open(os.path.join(pkg, "package.json"), "w") as f:
                    json.dump({"bin": "bin/f.js", **({} if version is None else {"version": version})}, f)
                why = self.why("npm", "facts", link)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("is not at version 1.0.0", why)

    def test_cargo(self):
        prog = self.program("bin/facts")
        for key, ok in (("facts 1.0.0 (registry+x)", True), ("facts 9.9.9 (registry+x)", False)):
            with self.subTest(key):
                with open(os.path.join(self.prefix, ".crates2.json"), "w") as f:
                    json.dump({"installs": {key: {"bins": ["facts"]}}}, f)
                why = self.why("cargo", "facts", prog)
                if ok:
                    self.assertIsNone(why)
                else:
                    self.assertIn("lists no crate facts at version 1.0.0", why)


class OneHostSeam(unittest.TestCase):
    """review N8: the tool rule and the parser rule ask the same seam whether the host is Windows."""

    def test_the_parser_rule_follows_programs_windows_host(self):
        self.assertFalse(hasattr(parser_provenance, "WIN"), "a second host seam")
        with tempfile.TemporaryDirectory() as prefix:
            prog = os.path.join(prefix, "bin", "facts.exe")
            os.makedirs(os.path.dirname(prog))
            open(prog, "w").close()
            with mock.patch.object(programs, "WINDOWS_HOST", True):
                self.assertIsNone(parser_provenance.refused(prefix, "go", "example.com/facts", "1.0.0", prog))
            with mock.patch.object(programs, "WINDOWS_HOST", False):
                self.assertIn("builds one program for it, `facts`",
                              parser_provenance.refused(prefix, "go", "example.com/facts", "1.0.0", prog))

    def test_a_record_opens_with_no_controlling_terminal_and_without_blocking(self):
        with tempfile.TemporaryDirectory() as prefix:
            path = os.path.join(prefix, ".crates2.json")
            with open(path, "w") as f:
                f.write("{}")
            flags = []
            real = os.open

            def spy(p, fl, *a, **k):
                flags.append(fl)
                return real(p, fl, *a, **k)

            with mock.patch.object(parser_provenance.os, "open", spy):
                parser_provenance.refused(prefix, "cargo", "facts", "1.0.0", os.path.join(prefix, "bin", "facts"))
            self.assertTrue(flags and all(f & os.O_NOCTTY and f & os.O_NONBLOCK for f in flags), flags)


class EveryInstaller(unittest.TestCase):
    def test_each_installer_has_a_provenance_check(self):
        self.assertEqual(sorted(parser_provenance.CHECKS), sorted(parser_cmd.INSTALLERS))


if __name__ == "__main__":
    unittest.main()
