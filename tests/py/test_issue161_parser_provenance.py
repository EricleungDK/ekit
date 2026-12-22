"""#161: an adapter file's parser runs only when its declared, pinned package itself installed it, as the installer's own
record says (docs/adr/0002). A dependency's program, or the environment's, in the same install dir is one `CI` entry and
is not run; so is a record that cannot be read. Through cli.main, on the repo of test_parser_cli.

pip is installed for real (a venv, local wheels, no index). The other records are literals, each as its tool wrote it
on Linux: the tool and version are named beside each."""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import tracemalloc
import unittest
import zipfile
from unittest import mock

import _kit
from scripts.mech_review import parser_cmd
from test_adapter_cli import BASE, Repo, r2
from test_parser_cli import STUB, parser_home

RAN = [("R2", "confirm", "expected value changed in `Calc / adds`: was 3, now 4")]  # what R2 says when the parser ran

# npm 10.9.9, `npm install mocha@10.8.2`: package.json as npm unpacks it, cut to the fields a check could read
MOCHA = '''{
  "name": "mocha",
  "version": "10.8.2",
  "type": "commonjs",
  "bin": {
    "mocha": "./bin/mocha.js",
    "_mocha": "./bin/_mocha"
  },
  "directories": {
    "lib": "./lib",
    "test": "./test"
  }
}
'''
# its dependency he 1.2.0, cut the same: `bin` is one path, named after the package
HE = '''{
  "name": "he",
  "version": "1.2.0",
  "bin": "bin/he",
  "directories": {
    "bin": "bin",
    "man": "man",
    "test": "tests"
  }
}
'''
# cargo 1.97.0, `cargo install b3sum --version 1.5.4 --locked --root <dir>`: .crates2.json, whole
CRATES2 = r'''{"installs":{"b3sum 1.5.4 (registry+https://github.com/rust-lang/crates.io-index)":{"version_req":"=1.5.4","bins":["b3sum"],"features":[],"all_features":false,"no_default_features":false,"profile":"release","target":"x86_64-unknown-linux-gnu","rustc":"rustc 1.97.0 (2d8144b78 2026-07-07)\nbinary: rustc\ncommit-hash: 2d8144b7880597b6e6d3dfd63a9a9efae3f533d3\ncommit-date: 2026-07-07\nhost: x86_64-unknown-linux-gnu\nrelease: 1.97.0\nLLVM version: 22.1.6\n"}}}'''
# gem 3.5.22 (Ruby 3.3.6), `gem install parser -v 3.3.14.0`: its gemspec, whole
PARSER_GEMSPEC = r'''# -*- encoding: utf-8 -*-
# stub: parser 3.3.14.0 ruby lib

Gem::Specification.new do |s|
  s.name = "parser".freeze
  s.version = "3.3.14.0".freeze

  s.required_rubygems_version = Gem::Requirement.new(">= 0".freeze) if s.respond_to? :required_rubygems_version=
  s.metadata = { "bug_tracker_uri" => "https://github.com/whitequark/parser/issues", "changelog_uri" => "https://github.com/whitequark/parser/blob/v3.3.14.0/CHANGELOG.md", "documentation_uri" => "https://www.rubydoc.info/gems/parser/3.3.14.0", "source_code_uri" => "https://github.com/whitequark/parser/tree/v3.3.14.0" } if s.respond_to? :metadata=
  s.require_paths = ["lib".freeze]
  s.authors = ["whitequark".freeze]
  s.date = "2026-11-19"
  s.description = "A Ruby parser written in pure Ruby.".freeze
  s.email = ["whitequark@whitequark.org".freeze]
  s.executables = ["ruby-parse".freeze, "ruby-rewrite".freeze]
  s.files = ["bin/ruby-parse".freeze, "bin/ruby-rewrite".freeze]
  s.homepage = "https://github.com/whitequark/parser".freeze
  s.licenses = ["MIT".freeze]
  s.required_ruby_version = Gem::Requirement.new(">= 2.0.0".freeze)
  s.rubygems_version = "3.6.2".freeze
  s.summary = "A Ruby parser written in pure Ruby.".freeze

  s.installed_by_version = "3.5.22".freeze

  s.specification_version = 4

  s.add_runtime_dependency(%q<ast>.freeze, ["~> 2.4.1".freeze])
  s.add_runtime_dependency(%q<racc>.freeze, [">= 0".freeze])
  s.add_development_dependency(%q<bundler>.freeze, [">= 1.15".freeze])
  s.add_development_dependency(%q<rake>.freeze, ["~> 13.0.1".freeze])
  s.add_development_dependency(%q<cliver>.freeze, ["~> 0.3.2".freeze])
  s.add_development_dependency(%q<yard>.freeze, [">= 0".freeze])
  s.add_development_dependency(%q<kramdown>.freeze, [">= 0".freeze])
  s.add_development_dependency(%q<minitest>.freeze, ["~> 5.10".freeze])
  s.add_development_dependency(%q<simplecov>.freeze, ["~> 0.15.1".freeze])
  s.add_development_dependency(%q<gauntlet>.freeze, [">= 0".freeze])
end
'''
# gem 3.5.22: a gem built for this test whose executables' names hold a bracket, a quote and a letter outside ASCII
ODD_GEMSPEC = r'''# -*- encoding: utf-8 -*-
# stub: x-facts 1.0.0 ruby lib

Gem::Specification.new do |s|
  s.name = "x-facts".freeze
  s.version = "1.0.0".freeze

  s.required_rubygems_version = Gem::Requirement.new(">= 0".freeze) if s.respond_to? :required_rubygems_version=
  s.require_paths = ["lib".freeze]
  s.authors = ["a".freeze]
  s.date = "2026-12-22"
  s.executables = ["facts".freeze, "fa]cts".freeze, "q\"x".freeze, "f\u00E4".freeze]
  s.files = ["bin/fa]cts".freeze, "bin/facts".freeze, "bin/f\u00E4".freeze, "bin/q\"x".freeze]
  s.rubygems_version = "3.5.22".freeze
  s.summary = "x".freeze

  s.installed_by_version = "3.5.22".freeze
end
'''


def wheel(at, log, name, scripts=(), needs=""):
    """a wheel of name 1.0.0 in the dir at, written by hand (no build tool, no network): a console script `<name>` that
    makes the file log and runs the stub parser, and the files scripts, put in the venv's bin as they are. The
    stub runs on this test's python, never the venv's: the engine it imports may need what only this python has."""
    mod = name.replace("-", "_")
    info = f"{mod}-1.0.0.dist-info/"
    files = {f"{mod}_pkg/__init__.py": "import subprocess, sys\n\n\ndef main():\n"
                                       f"    open({log!r}, 'a').close()\n    sys.exit(subprocess.call("
                                       f"[{sys.executable!r}, '-I', {STUB!r}] + sys.argv[1:]))\n",
             **{f"{mod}-1.0.0.data/scripts/{s}": "#!python\n" for s in scripts},
             info + "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n{needs}",
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: ekit-tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             info + "entry_points.txt": f"[console_scripts]\n{name} = {mod}_pkg:main\n"}
    record = "".join('"' + p.replace('"', '""') + '",,\n' for p in files) + info + "RECORD,,\n"
    with zipfile.ZipFile(os.path.join(at, f"{mod}-1.0.0-py3-none-any.whl"), "w") as z:
        for p, text in {**files, info + "RECORD": record}.items():
            z.writestr(p, text)


class Provenance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.home = parser_home(self)
        self.repo = Repo(os.path.join(self.tmp, "repo"))
        self.base = self.repo.commit({"tests/calc.mini": BASE}, "base")
        self.head = self.repo.commit({"tests/calc.mini": BASE.replace("assertEquals(3,", "assertEquals(4,")}, "head")
        self.log = os.path.join(self.tmp, "ran")

    def put(self, top, rel, text):
        path = os.path.join(top, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w" if isinstance(text, str) else "wb", **({"newline": ""} if isinstance(text, str) else {})) as f:
            f.write(text)
        return path

    def program(self, top, rel, link=None):
        """the stub parser as an installed program at rel in top (link: rel is a link to that path, where it is)."""
        path = os.path.join(top, *rel.split("/"))
        at = os.path.normpath(os.path.join(os.path.dirname(path), link)) if link else path
        self.put(top, os.path.relpath(at, top), f"#!{sys.executable} -I\nimport subprocess, sys\nopen({self.log!r}, 'a')"
                                                f".close()\nsys.exit(subprocess.call([{sys.executable!r}, '-I', {STUB!r}] "
                                                "+ sys.argv[1:]))\n")
        os.chmod(at, 0o755)
        if link:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            os.symlink(link, path)
        return path

    def accepted(self, *declared):
        self.assertEqual(self.r2(*declared), RAN)
        self.assertTrue(os.path.exists(self.log))
        os.unlink(self.log)

    def adapter(self, installer, package, version, command):
        path = os.path.join(self.tmp, "p.toml")
        with open(path, "w") as f:
            f.write(f'format = 1\nname = "mini"\nmanifests = ["mini.json"]\nextensions = [".mini"]\n\n[parser]\n'
                    f'command = "{command}"\ninstaller = "{installer}"\npackage = "{package}"\nversion = "{version}"\n')
        return path

    def r2(self, installer, package, version, command):
        """R2's entries, (check, severity, problem) each, with the parser so declared."""
        r = r2(self.repo, self.base, self.head, adapter=self.adapter(installer, package, version, command))
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        return [(e["check"], e["severity"], e["problem"]) for e in json.loads(r.stdout)["entries"]]

    def refused(self, installer, package, version, command):
        """why the parser is refused: R2's one `CI` entry, one line, after what every refusal starts with; it never ran."""
        got = self.r2(installer, package, version, command)
        self.assertEqual([e[:2] for e in got], [("CI", "fail")], got)
        problem, name = got[0][2], command.split()[0]
        start = (f"the adapter's parser failed: parser `{name}` on tests/calc.mini: not installed by the declared package "
                 f"({installer} {package} {version}): ")
        self.assertEqual(problem[:len(start)], start)
        self.assertNotIn("\n", problem)
        self.assertFalse(os.path.exists(self.log), "a refused program ran")
        return problem[len(start):]


class RealPip(Provenance):
    """a venv and `pip install`, as `parser-install --run` runs them."""

    def setUp(self):
        super().setUp()
        wheels = os.path.join(self.tmp, "wheels")
        os.makedirs(wheels)
        # scripts whose names pip must quote in RECORD: a comma, and a quote, doubled
        wheel(wheels, self.log, "mini-facts", ('odd"name', "a,b"), "Requires-Dist: dep-facts\n")
        wheel(wheels, self.log, "dep-facts")
        env = mock.patch.dict(os.environ, {"PIP_NO_INDEX": "1", "PIP_FIND_LINKS": wheels, "PIP_CONFIG_FILE": os.devnull,
                                           "PIP_DISABLE_PIP_VERSION_CHECK": "1"})
        env.start()
        self.addCleanup(env.stop)
        with open(self.adapter("pip", "mini-facts", "1.0.0", "mini-facts")) as f:
            base = self.repo.commit({".ekit/adapters/mini.toml": f.read()}, "adapter")
        r = _kit.run_cli(["parser-install", "--repo", self.repo.path, "--base", base, "--stack", "mini", "--run"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.top = os.path.join(self.home, "pip", "mini-facts", "1.0.0")

    def test_the_packages_program_runs_and_no_other_in_the_venv_does(self):
        self.accepted("pip", "mini-facts", "1.0.0", "mini-facts")
        for other in ("dep-facts", "pip"):
            with self.subTest(other):
                self.assertTrue(os.access(os.path.join(self.top, "bin", other), os.X_OK))
                why = self.refused("pip", "mini-facts", "1.0.0", other)
                self.assertRegex(why, r"^its install record \S+/site-packages/mini_facts-1\.0\.0\.dist-info/RECORD does "
                                      r"not list `\.\./\.\./\.\./bin/" + other + "`$")


class Pip(Provenance):
    """a hand-made RECORD where a real install is no use: the layouts and rows pip is not here to write."""

    def setUp(self):
        super().setUp()
        self.top = os.path.join(self.home, "pip", "mini-facts", "1.0.0")
        self.program(self.top, "bin/mini-facts")
        self.declared = ("pip", "mini-facts", "1.0.0", "mini-facts")

    def record(self, text, lib="lib/python3.13", info="mini_facts-1.0.0"):
        return self.put(self.top, f"{lib}/site-packages/{info}.dist-info/RECORD", text)

    def test_each_place_a_venv_keeps_its_packages_is_read(self):
        for lib, info in (("lib/python3.13", "mini_facts-1.0.0"), ("lib/python3.13t", "mini_facts-1.0.0"),
                          ("lib/pypy3.10", "mini_facts-1.0.0"), ("lib/python3.9", "Mini.Facts-1.0")):  # any PEP 503 spelling
            with self.subTest(lib=lib, info=info):
                self.record("../../../bin/mini-facts,sha256=x,1\r\n", lib, info)
                self.accepted(*self.declared)
                shutil.rmtree(os.path.join(self.top, "lib"))

    def test_a_venv_remade_by_a_newer_python_keeps_the_old_record_beside_the_new(self):
        self.record("mini_facts/__init__.py,,\r\n", "lib/python3.12")
        self.record("../../../bin/mini-facts,,\r\n", "lib/python3.13")
        self.accepted(*self.declared)

    def test_only_a_whole_first_field_is_the_program(self):
        for name, text in {
            "a longer name": "../../../bin/mini-facts-gui,,\r\n",
            "a longer path": "../../../../bin/mini-facts,,\r\n",
            "a later field": "x,../../../bin/mini-facts,\r\n",
            "in a quoted field, after a bare quote": 'a"b,,\r\n"x\r\n../../../bin/mini-facts\r\n",,\r\n',
            "an empty record": "",
            "a blank line": "\r\n",
        }.items():
            with self.subTest(name):
                path = self.record(text)
                self.assertEqual(self.refused(*self.declared),
                                 f"its install record {path} does not list `../../../bin/mini-facts`")

    def test_a_bare_quote_in_an_earlier_field_hides_no_later_row(self):
        """csv reads a quote inside an unquoted field as itself, as pip does."""
        self.record('a"b,,\r\n../../../bin/mini-facts,,\r\n')
        self.accepted(*self.declared)

    def test_another_packages_record_is_not_the_packages(self):
        for info in ("mini_facts_extra-1.0.0", "facts-1.0.0", "xmini_facts-1.0.0"):
            self.record("../../../bin/mini-facts,,\r\n", info=info)
        self.assertEqual(self.refused(*self.declared), "no install record: no mini-facts dist-info in the venv's "
                                                       f"site-packages under {self.top}")

    def test_a_program_that_leads_to_an_interpreter_or_launcher_is_refused_though_its_record_lists_it(self):
        self.record("../../../bin/mini-facts,,\r\n")
        program = os.path.join(self.top, "bin", "mini-facts")
        for target in ("bash", "python3.13", "setsid", "ld-linux-x86-64.so.2"):
            with self.subTest(target):
                real = self.program(self.top, f"elsewhere/{target}")
                os.unlink(program)
                os.symlink(real, program + ".2")  # a chain of links: the file at its end counts
                os.symlink(program + ".2", program)
                self.assertEqual(self.refused(*self.declared),
                                 f"`mini-facts` resolves to {os.path.realpath(real)}, an interpreter, shell or launcher: "
                                 "it runs what it is given")
                os.unlink(program + ".2")

    def test_eight_records_are_read_and_nine_are_not(self):
        for n in range(7):
            self.record("x,,\r\n", info=f"mini_facts-0.{n}")
        self.record("../../../bin/mini-facts,,\r\n")
        self.accepted(*self.declared)
        path = self.record("x,,\r\n", info="mini_facts-0.8")
        self.assertEqual(self.refused(*self.declared),
                         f"more than 8 install records in {os.path.dirname(os.path.dirname(path))}")


class OtherInstallers(Provenance):
    """the records of npm, cargo and gem as the real tools wrote them, and go, which writes none."""

    def test_the_packages_program_runs_and_another_in_the_install_dir_does_not(self):
        npm = {"node_modules/mocha/package.json": MOCHA, "node_modules/he/package.json": HE}
        # declared package, version; records; its programs; a dependency's (or, for cargo and go, which install no
        # dependency's program, another crate's or command's) and why it is refused, {top} the install dir
        cases = (
            ("npm", "mocha", "10.8.2", npm, {"mocha": "../mocha/bin/mocha.js"},
             ("he", "../he/bin/he"), "its install record {top}/node_modules/mocha/package.json lists no bin `he`"),
            ("npm", "he", "1.2.0", npm, {"he": "../he/bin/he"}, ("mocha", "../mocha/bin/mocha.js"),
             "its install record {top}/node_modules/he/package.json lists no bin `mocha`"),
            # npm 10.9.9 on a packed scoped package: the program is named without the scope, `/d/x.js` is in the package
            ("npm", "@acme/facts", "1.0.0", {"node_modules/@acme/facts/package.json":
                                             '{"name":"@acme/facts","version":"1.0.0","bin":"/d/x.js"}'},
             {"facts": "../@acme/facts/d/x.js"}, ("he", "../he/bin/he"),
             "its install record {top}/node_modules/@acme/facts/package.json lists no bin `he`"),
            ("cargo", "b3sum", "1.5.4", {".crates2.json": CRATES2}, {"b3sum": None}, ("other", None),
             "its install record {top}/.crates2.json lists no bin `other` of crate b3sum"),
            ("gem", "parser", "3.3.14.0", {"specifications/parser-3.3.14.0.gemspec": PARSER_GEMSPEC},
             {"ruby-parse": None, "ruby-rewrite": None}, ("racc", None),
             "its install record {top}/specifications/parser-3.3.14.0.gemspec lists no executable `racc` of gem parser"),
            # `gem install x-facts -v 1.0` installs 1.0.0; the odd names beside `facts` hide it from no one
            ("gem", "x-facts", "1.0", {"specifications/x-facts-1.0.0.gemspec": ODD_GEMSPEC}, {"facts": None},
             ("x", None), "its install record {top}/specifications/x-facts-1.0.0.gemspec lists no executable `x` of gem x-facts"),
            # go 1.27.5: `go install` of these three builds shfmt, yq and v1
            ("go", "mvdan.cc/sh/v3/cmd/shfmt", "3.10.0", {}, {"shfmt": None}, ("sh-other", None),
             "`go install` builds one program from it, `shfmt`, not `sh-other`"),
            ("go", "github.com/mikefarah/yq/v4", "4.44.3", {}, {"yq": None}, ("v4", None),
             "`go install` builds one program from it, `yq`, not `v4`"),
            ("go", "example.com/facts/v10", "10.0.0", {}, {"facts": None}, ("v10", None),
             "`go install` builds one program from it, `facts`, not `v10`"),
            ("go", "example.com/facts/v1", "1.0.0", {}, {"v1": None}, ("facts", None),
             "`go install` builds one program from it, `v1`, not `facts`"),
        )
        for installer, package, version, records, own, (other, link), why in cases:
            top = os.path.join(self.home, installer, *package.split("/"), version)
            where = "node_modules/.bin" if installer == "npm" else "bin"
            for rel, text in records.items():
                self.put(top, rel, text)
            for name, to in {**own, other: link}.items():
                self.program(top, f"{where}/{name}", to)
            for name in own:
                with self.subTest(package=package, own=name):
                    self.accepted(installer, package, version, name)
            with self.subTest(package=package, other=other):
                self.assertEqual(self.refused(installer, package, version, other), why.format(top=top))

    def npm(self, link, bins='{"facts": "bin/facts.js"}'):
        """a program `facts` at .bin/facts, linked to link, beside a package facts whose package.json has that bin."""
        top = os.path.join(self.home, "npm", "facts", "1.0.0")
        shutil.rmtree(top, ignore_errors=True)
        self.put(top, "node_modules/facts/package.json", f'{{"name": "facts", "version": "1.0.0", "bin": {bins}}}')
        return self.program(top, "node_modules/.bin/facts", link), os.path.join(top, "node_modules/facts/package.json")

    def test_npms_program_is_a_link_to_the_packages_own_bin(self):
        declared = ("npm", "facts", "1.0.0", "facts")
        for link, bins in (("../facts/bin/facts.js", '{"facts": "bin/facts.js"}'), ("../facts/x.js", '{"facts": "../../x.js"}')):
            with self.subTest(link=link, bins=bins):  # npm reads a path that leaves the package as one inside it
                self.npm(link, bins)
                self.accepted(*declared)
        for link, bins in (("../dep/bin/facts.js", '{"facts": "bin/facts.js"}'), (None, '{"facts": "bin/facts.js"}'),
                           ("../../x.js", '{"facts": "../../x.js"}')):
            with self.subTest(link=link, bins=bins):
                program, record = self.npm(link, bins)
                self.assertEqual(self.refused(*declared),
                                 f"{program} is not npm's link to the bin its install record {record} lists")
        for bins in ("[]", "null", '{"facts": 1}', '{"other": "bin/facts.js"}', '[1, "bin/other.js"]', '{"facts": ""}',
                     '{"facts": "/"}'):
            with self.subTest(bins=bins):
                _, record = self.npm("../facts/bin/facts.js", bins)
                self.assertEqual(self.refused(*declared), f"its install record {record} lists no bin `facts`")

    def test_a_bin_is_read_as_npm_names_it(self):
        """npm links the names and paths it makes of `bin`; the installed package.json keeps the author's. Each package was
        written for this test, packed and installed by npm 10.9.9 (`npm pack`, `npm install --offline <tgz>`): its
        package.json whole, and a link npm made of it."""
        TAIL = '{"name":"tail","version":"1.0.0","bin":{"tail/":"bin/x.js","factsX":"bin/y.js"}}'
        cases = (
            ("arr", '{"name":"arr","version":"1.0.0","bin":["bin/x.js"]}', "x.js", "../arr/bin/x.js"),
            ("bs", '{"name":"bs","version":"1.0.0","bin":{"bs":"bin\\\\x.js"}}', "bs", "../bs/bin/x.js"),
            ("slashkey", '{"name":"slashkey","version":"1.0.0","bin":{"./slashkey":"bin/x.js"}}', "slashkey",
             "../slashkey/bin/x.js"),
            ("@acme/create", '{"name":"@acme/create","version":"1.0.0","bin":{"@acme/create":"./bin/x.js"}}', "create",
             "../@acme/create/bin/x.js"),
            # two keys of one name: the later wins; a path that is no text, or empty, is no bin
            ("colon", '{"name":"colon","version":"1.0.0","bin":{"a:colon":"bin/x.js","c\\\\colon":"bin/y.js","bad":1,'
             '"none":""}}', "colon", "../colon/bin/y.js"),
            ("tail", TAIL, "tail", "../tail/bin/x.js"),  # a separator at the key's end is no part of the name
            ("tail", TAIL, "factsX", "../tail/bin/y.js"),
        )
        for package, text, name, link in cases:
            with self.subTest(package, name=name):
                top = os.path.join(self.home, "npm", *package.split("/"), "1.0.0")
                self.put(top, f"node_modules/{package}/package.json", text)
                self.program(top, f"node_modules/.bin/{name}", link)
                self.accepted("npm", package, "1.0.0", name)

    def test_a_dependencys_bin_of_that_name_is_not_the_packages(self):
        program, record = self.npm("../@dep/facts/bin/x.js", '{"other": "bin/x.js"}')
        self.put(os.path.dirname(os.path.dirname(program)), "@dep/facts/package.json",
                 '{"name": "@dep/facts", "version": "1.0.0", "bin": {"@dep/facts": "bin/x.js"}}')
        self.assertEqual(self.refused("npm", "facts", "1.0.0", "facts"),
                         f"its install record {record} lists no bin `facts`")

    def test_go_on_windows_builds_name_exe(self):
        """`go install` names the program `<name>.exe` there (the host faked, as test_issue108_parser does)."""
        package = "github.com/mikefarah/yq/v4"
        top = os.path.join(self.home, "go", *package.split("/"), "4.44.3")
        for name in ("yq", "other"):
            self.program(top, f"bin/{name}.exe")
        with mock.patch.object(parser_cmd, "WIN", True):
            self.accepted("go", package, "4.44.3", "yq")
            self.assertEqual(self.refused("go", package, "4.44.3", "other"),
                             "`go install` builds one program from it, `yq`, not `other.exe`")

    def test_only_the_packages_own_entry_counts(self):
        cargo = os.path.join(self.home, "cargo", "facts", "1.0.0")
        self.program(cargo, "bin/facts")
        for installs in ('{"facts-extra 1.0.0 (x)": {"bins": ["facts"]}}', '{"facts 1.0.0 (x)": {"bins": "facts"}}',
                         '{"facts 1.0.0 (x)": ["facts"]}', '["facts"]'):
            with self.subTest(installs=installs):
                path = self.put(cargo, ".crates2.json", f'{{"installs": {installs}}}')
                self.assertEqual(self.refused("cargo", "facts", "1.0.0", "facts"),
                                 f"its install record {path} lists no bin `facts` of crate facts")
        gem = os.path.join(self.home, "gem", "facts", "1.0.0")
        self.program(gem, "bin/run")
        spec = '  s.name = "{}".freeze\n  s.executables = [{}]\n'
        for name, at, text, why in (
                ("another version", "facts-1.0.1", spec.format("facts", '"run".freeze'),
                 "no install record: no facts-1.0.0.gemspec in {where}"),
                ("a gem named after it", "facts-1.0.0-x-2.0", spec.format("facts-1.0.0-x", '"run".freeze'), None),
                ("a name that ends in .freeze", "facts-1.0.0", spec.format("facts", '"run.freeze".freeze'), None),
                ("no list rubygems writes", "facts-1.0.0", spec.format("facts", '"run".freeze] + ["x"'), None)):
            with self.subTest(name):
                path = self.put(gem, f"specifications/{at}.gemspec", text)
                self.assertEqual(self.refused("gem", "facts", "1.0.0", "run"), (
                    why or "its install record {path} lists no executable `run` of gem facts").format(
                        where=os.path.dirname(path), path=path))
                os.unlink(path)
        for at, text in (("facts-1.0.0-x86_64-linux", spec.format("facts", '"run".freeze, "x".freeze')),  # a platform gem
                         ("facts-1.0.0", spec.format("facts", '"run"').replace('.freeze', "").replace("\n", "\r\n"))):
            with self.subTest(at=at):  # and a rubygems that freezes no string, writing Windows' line ends
                path = self.put(gem, f"specifications/{at}.gemspec", text)
                self.put(gem, "specifications/facts-1.0.0-a-1.gemspec", spec.format("facts-1.0.0-a", ""))
                self.accepted("gem", "facts", "1.0.0", "run")
                os.unlink(path)


PIP, SMALL = 8 * 1024 * 1024, 1024 * 1024  # bytes: the largest RECORD read, and the largest of any other record


class HostileRecords(Provenance):
    """a record PR code left in the install dir (red-first): a named refusal, in bounded time and memory."""

    def setUp(self):
        super().setUp()
        self.record = {}  # installer: the path of its record
        for installer, rel in (("pip", "lib/python3.13/site-packages/facts-1.0.0.dist-info/RECORD"),
                               ("npm", "node_modules/facts/package.json"), ("cargo", ".crates2.json"),
                               ("gem", "specifications/facts-1.0.0.gemspec")):
            top = os.path.join(self.home, installer, "facts", "1.0.0")
            self.program(top, "node_modules/.bin/facts" if installer == "npm" else "bin/facts",
                         "../facts/facts.js" if installer == "npm" else None)
            self.record[installer] = self.put(top, rel, "")
            os.unlink(self.record[installer])
        self.good = {"pip": "../../../bin/facts,,\r\n", "npm": '{"bin": "facts.js"}',
                     "cargo": '{"installs": {"facts 1.0.0 (x)": {"bins": ["facts"]}}}',
                     "gem": '  s.name = "facts".freeze\n  s.executables = ["facts".freeze]\n'}

    def bounded(self, call, seconds, peak):
        """call's result, within seconds and peak bytes allocated by this Python (None: not traced)."""
        got = []
        if peak:
            tracemalloc.start()
            self.addCleanup(tracemalloc.stop)
        t = threading.Thread(target=lambda: got.append(call()), daemon=True)
        t.start()
        t.join(seconds)
        self.assertFalse(t.is_alive(), f"not done after {seconds}s")
        if peak:
            self.assertLess(tracemalloc.get_traced_memory()[1], peak)
            tracemalloc.stop()
        self.assertEqual(len(got), 1)
        return got[0]

    def test_a_record_that_does_not_read_is_named(self):
        def sparse(p):
            with open(p, "wb") as f:
                f.truncate(4 * 2 ** 30)

        def write(data):
            return lambda p: self.put(os.path.dirname(p), os.path.basename(p), data)

        def link(p):
            write(self.good[installer])(p + ".good")
            os.symlink(p + ".good", p)

        def cannot(p):
            return "its install record " + p + " cannot be read: "

        json_only = ("npm", "cargo")
        cases = (
            ("missing", lambda p: None, tuple(self.record), lambda p: f"no install record {p}"),
            ("a directory", os.mkdir, tuple(self.record), lambda p: cannot(p) + "not a regular file"),
            ("a FIFO", os.mkfifo, tuple(self.record), lambda p: cannot(p) + "not a regular file"),
            ("a link to a good record", link, tuple(self.record), lambda p: cannot(p) + "a link, not a regular file"),
            ("a link to /dev/zero", lambda p: os.symlink("/dev/zero", p), tuple(self.record),
             lambda p: cannot(p) + "a link, not a regular file"),
            ("4 GiB", sparse, tuple(self.record), lambda p: cannot(p) + (
                "larger than 8388608 bytes" if p.endswith("RECORD") else "larger than 1048576 bytes")),
            ("not CSV", write('../../../bin/facts,,\r\n"a"b,,\r\n'), ("pip",),
             lambda p: f"its install record {p} is no CSV: ',' expected after '\"'"),
            ("CSV cut short in a quoted field", write('../../../bin/facts,,\r\n"a,,\r\n'), ("pip",),
             lambda p: f"its install record {p} is no CSV: unexpected end of data"),
            ("not UTF-8", write(b'../../../bin/facts,,\r\n\xff,,\r\n'), ("pip",),
             lambda p: f"its install record {p} is no CSV: 'utf-8' codec can't decode byte 0xff in position 22: invalid "
                       "start byte"),
            ("not JSON", write("{"), json_only, lambda p: f"its install record {p} is not JSON"),
            ("JSON that is not UTF-8", write(b'{"bin": "\xff"}'), json_only, lambda p: f"its install record {p} is not JSON"),
            ("a number past Python's digit limit", write("1" * 5000), json_only, None),
            ("another JSON value", write("[]"), json_only, lambda p: f"its install record {p} is not a JSON object"),
            ("nested deep", write("[" * SMALL), json_only, None),
            ("binary", write(bytes(range(256)) * 4), ("gem",),
             lambda p: f"its install record {p} lists no executable `facts` of gem facts"),
        )
        for name, make, installers, want in cases:
            for installer in installers:
                with self.subTest(name, installer=installer):
                    path = self.record[installer]
                    make(path)
                    try:
                        if name == "missing" and installer == "gem":  # found by name: none is none of that version
                            want = lambda p: f"no install record: no facts-1.0.0.gemspec in {os.path.dirname(p)}"  # noqa: E731 - one case's text
                        why = self.bounded(lambda: self.refused(installer, "facts", "1.0.0", "facts"), 20, 2 ** 26)
                        if want:
                            self.assertEqual(why, want(path))
                        else:  # how it fails is the Python version's; that it is named is not
                            self.assertRegex(why, rf"^its install record {re.escape(path)} is not (a )?JSON")
                    finally:
                        if os.path.isdir(path) and not os.path.islink(path):
                            os.rmdir(path)
                        elif os.path.lexists(path):
                            os.unlink(path)

    def test_a_record_the_os_does_not_let_the_engine_read_is_named(self):
        for installer, path in self.record.items():
            with self.subTest(installer):
                self.put(os.path.dirname(path), os.path.basename(path), self.good[installer])
                self.accepted(installer, "facts", "1.0.0", "facts")
                real = os.open  # root reads any file: the OS's refusal is faked

                def fake(p, *a, **k):
                    if p == path:
                        raise PermissionError(13, "Permission denied")
                    return real(p, *a, **k)
                with mock.patch.object(os, "open", fake):
                    self.assertEqual(self.refused(installer, "facts", "1.0.0", "facts"),
                                     f"its install record {path} cannot be read: Permission denied")

    def test_a_file_where_the_records_dir_should_be_is_named(self):
        for installer in ("pip", "gem"):
            with self.subTest(installer):
                where = os.path.dirname(self.record[installer])
                if installer == "pip":
                    where = os.path.dirname(where)
                shutil.rmtree(where)
                self.put(os.path.dirname(where), os.path.basename(where), "")
                self.assertEqual(self.refused(installer, "facts", "1.0.0", "facts"),
                                 f"its install records in {where} cannot be read: Not a directory")

    def test_the_largest_record_is_read_in_bounded_time_and_memory(self):
        """each at its cap to the byte, and the dearest its format can hold: fields, objects, strings; one byte more is
        not read."""
        def fill(head, unit, tail, size):
            n, rest = divmod(size - len(head) - len(tail), len(unit))
            return head + unit * n + " " * rest + tail
        gem = '  s.name = "facts".freeze\n'
        cases = (
            ("pip", "rows", fill(self.good["pip"], "a\n", "", PIP), True),
            ("pip", "fields", fill(self.good["pip"], ",", "", PIP), True),
            ("pip", "one field", fill(self.good["pip"], "a", "", PIP), "field larger than field limit (131072)"),
            ("npm", "objects", fill('{"bin": "facts.js", "x": [', "{},", "0]}", SMALL), True),
            ("npm", "a long path", '{"bin": "' + "a/" * (SMALL // 2 - 20) + 'x"}', "is not npm's link to the bin"),
            ("cargo", "objects", fill(self.good["cargo"][:-1] + ', "x": [', "{},", "0]}", SMALL), True),
            ("gem", "lines", fill(self.good["gem"], "\n", "", SMALL), True),
            ("gem", "names", gem + '  s.executables = [' + '"a", ' * (SMALL // 5 - 20) + '"facts"]', None),
            ("gem", "escapes, never closed", fill(gem + "  s.executables = [", '\\"', "]", SMALL), "lists no executable"),
            ("gem", "quotes, never a list", fill(gem + "  s.executables = [", '"', "]", SMALL), "lists no executable"),
        )
        for installer, name, text, want in cases:
            with self.subTest(name, installer=installer):
                path, declared = self.record[installer], (installer, "facts", "1.0.0", "facts")
                peak = None if name == "rows" else 2 ** 28  # tracing 4 million rows costs more than reading them
                self.put(os.path.dirname(path), os.path.basename(path), text)
                if want is True:
                    self.assertEqual(len(text), PIP if installer == "pip" else SMALL)
                    self.bounded(lambda: self.accepted(*declared), 20, peak)
                    self.put(os.path.dirname(path), os.path.basename(path), text + "\n")
                    self.assertIn(" cannot be read: larger than ", self.refused(*declared))
                elif want:
                    self.assertIn(want, self.bounded(lambda: self.refused(*declared), 20, peak))
                else:
                    self.bounded(lambda: self.accepted(*declared), 20, peak)


if __name__ == "__main__":
    unittest.main()
