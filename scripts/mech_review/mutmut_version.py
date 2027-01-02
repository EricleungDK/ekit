"""Does mutmut run here, and which one? `mutmut --version` says so, but takes half a second to start (#291). The venv the
command runs in says the version too, and a listing that ends as mutmut ends one shows that it starts. ekit then starts
mutmut for its version only when one of these is missing. pip, which R0's fingerprint asks (#390), reads the same file."""
import os
import re
import shlex
import shutil
from pathlib import Path

from . import mutmut_limit, mutmut_results

PYTHON = re.compile(rb"#!(/\S*)/python[\d.]*\n")  # the first line of a program pip wrote into a venv: the venv's python
ALONE = re.compile(rb"^include-system-site-packages = false$", re.M)  # python finds no package outside the venv
CLI = b"\nfrom mutmut.__main__ import cli\n"  # what mutmut's has below it
NUMBER = mutmut_results.VERSION.rpartition(" ")[2]  # the one version known to print what its METADATA says


def installed(cmd):
    """what `<cmd> --version` prints, when cmd is one word, the program `mutmut` (it prints its own name) that pip wrote
    for mutmut 3.8.1 into a venv whose python is there and sees no other packages; else None"""
    words = shlex.split(cmd)
    program = shutil.which(words[0]) if len(words) == 1 else None
    if not program or not program.startswith("/") or os.path.basename(program) != "mutmut":
        return None
    if {"PYTHONPATH", "PYTHONHOME"} & set(os.environ):  # python may import another mutmut than the venv's
        return None
    try:
        text = Path(program).read_bytes()
        python = PYTHON.match(text)
        if not python or CLI not in text:
            return None
        venv = Path(os.fsdecode(python[1])).parent
        # a program whose python is gone does not start: the next one on PATH does
        if not os.access(text[2:python.end() - 1], os.X_OK):
            return None
        said = _holds(venv)
    except (OSError, ValueError):  # ValueError: no such folder, or one for each of two pythons
        return None
    return mutmut_results.VERSION + "\n" if said else None


def _holds(venv):
    """the venv sees no other packages than its own, and its mutmut is 3.8.1. Raises OSError or ValueError (not one
    mutmut) when that cannot be read"""
    if not ALONE.search(venv.joinpath("pyvenv.cfg").read_bytes()):
        return False
    [package] = venv.glob("lib/python3*/site-packages/mutmut-*.dist-info")
    return f"\nVersion: {NUMBER}\n".encode() in package.joinpath("METADATA").read_bytes()


def shown(python):
    """the version line of `<python> -m pip show mutmut`, when python is the program of a venv that holds pip and mutmut
    3.8.1 and sees no other packages; else None"""
    venv = Path(python).parent.parent
    try:
        [_] = venv.glob("lib/python3*/site-packages/pip/__main__.py")
        return f"Version: {NUMBER}" if _holds(venv) else None
    except (OSError, ValueError):  # as in installed
        return None


def limited(words, runner):
    """the words of a mutmut command, with a time limit for each test of a mutant (mutmut_limit.py, #307) when the first
    is a program that installed knows; else as they are: any other mutmut has its own limit alone, and so has what a
    runner with no true `real` starts"""
    if not getattr(runner, "real", None) or installed(shlex.quote(words[0])) is None:
        return words
    program = shutil.which(words[0])
    python = PYTHON.match(Path(program).read_bytes())[0]
    return [os.fsdecode(python[2:-1]), os.path.abspath(mutmut_limit.__file__), program, *words[1:]]


class Version:
    """one R3 run's question to mutmut, asked at most once. text: what `mutmut --version` prints, None while nothing says
    it. It is started by runner in crate, for limit seconds at most. A runner with no true `real` starts a test's stand-in,
    not the program the command names."""
    asked = False

    def __init__(self, cmd, runner, crate, limit):
        self.start = runner, shlex.split(cmd) + ["--version"], crate, limit
        self.text = installed(cmd) if getattr(runner, "real", None) else None

    def missing(self, sure=False):
        """True when mutmut was asked now and names no version. It is not asked again, nor while its venv says the
        version, but for sure: the listing did not show that mutmut starts."""
        if self.asked or (self.text and not sure):
            return False
        self.asked = True
        runner, *how = self.start
        rc, self.text = runner(*how)
        return rc != 0 or not self.text.startswith("mutmut, version")
