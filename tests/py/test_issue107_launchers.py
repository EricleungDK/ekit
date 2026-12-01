"""#107 Launchers: a program that runs the program it is given (setsid, stdbuf, unshare, chroot, flock, strace, script,
watch, make, the ld-linux and musl loaders) is refused as an adapter file's parser and as its mutation tool, any case,
`.exe` or not, one test per program for each rule; the owner's decision on it (docs/adr/0002): the mutation tool is one
the engine lists (adapter_file.TOOLS), the parser one its declared package installed (parser_provenance), the deny
list a second check beside both. Through cli.main in this process: the load error, the result's entries, exit codes."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import _kit  # noqa: F401 - the import puts the repo root on sys.path
from scripts.mech_review import adapter_file
from test_adapter_cli import BASE, Repo, r2
from test_adapter_mutation_cli import ELEMENTS, STUB, Case, adapter_text
from test_parser_cli import parser_toml

# the issue's list: each program runs the program (or the make recipe) it is given
LAUNCHERS = ("setsid", "stdbuf", "unshare", "chroot", "flock", "strace", "script", "watch", "make",
             "ld-linux-x86-64.so.2", "ld-linux-aarch64.so.1", "ld-linux.so.2", "ld.so", "ld-musl-x86_64.so.1",
             "ld-musl-aarch64.so.1", "ld-linux-armhf.so.3")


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


class ToolLaunchers(Case):
    """the mutation tool rule: a launcher as [mutation.tool].command's first word is a load error; as what --mutants-cmd
    names, or what a listed name on PATH links to, it is one needs-human fail and nothing runs."""

    def refused(self, prog):
        self.pr()
        for word in forms(prog):
            with self.subTest(load=word):
                path = self.adapter(tool_toml(word))
                r, _ = self.cli("mutants", path)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                self.assertEqual(r.stderr.strip(), f"mech-review: adapter file {path}: " + TOOL_LOAD.format(word=word))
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


def _per_program(cls):
    for prog in LAUNCHERS:
        name = "test_" + prog.replace("-", "_").replace(".", "_") + "_is_refused"
        setattr(cls, name, lambda self, prog=prog: self.refused(prog))
    return cls


_per_program(ParserLaunchers)
_per_program(ToolLaunchers)


if __name__ == "__main__":
    unittest.main()
