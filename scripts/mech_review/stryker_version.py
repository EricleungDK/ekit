"""Does Stryker run here? `stryker --version` says so, but takes half a second and more to start (#285). The install the
command names says the same in its package.json, and a run that gives a listing and a report shows that it starts. ekit
then starts Stryker for its version only when one of these is missing."""
import json
import os
import re
import shlex

PLAIN = "10.0.0"  # the one version known to print its package.json's version: the one the workflow installs
SAID = re.compile(r"^\d+\.\d+\.\d+$", re.M)
PROGRAM = os.path.join(os.sep, "@stryker-mutator", "core", "bin", "stryker.js")


def installed(cmd):
    """the command is one absolute path that leads to the program of a @stryker-mutator/core install (as npm's link
    node_modules/.bin/stryker does) and the package.json of that install says version PLAIN."""
    words = shlex.split(cmd)
    if len(words) != 1 or not os.path.isabs(words[0]):
        return False
    program = os.path.realpath(words[0])
    if not program.endswith(PROGRAM):
        return False
    try:
        with open(os.path.join(os.path.dirname(program), os.pardir, "package.json"), encoding="utf-8") as f:
            package = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(package, dict) and package.get("version") == PLAIN


class Version:
    """one R3 run's question to Stryker, asked at most once. ask() is `stryker --version`: (exit code, output)."""

    def __init__(self, cmd, ask):
        self.ask, self.asked, self.installed = ask, False, installed(cmd)

    def missing(self, sure):
        """True when Stryker was asked now and names no version. It is not asked again, nor while its install says the
        version, but for sure: the caller has nothing else that shows Stryker starts."""
        if self.asked or (self.installed and not sure):
            return False
        self.asked = True
        rc, text = self.ask()
        return rc != 0 or not SAID.search(text or "")
