import importlib.util
import os
import subprocess
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

# my parser's package, and the package it requires, which installs a program of its own beside it
c.build_wheel(requires=["mini-facts-core"])
c.build_wheel(name="mini-facts-core")
B0 = c.mk_repo()


def declare(program):
    """A base whose adapter's command names `program`, installed as the workflow does. Returns the base sha."""
    with open(os.path.join(c.FX, "mini.toml")) as f:
        text = f.read().replace('command = "mini-facts ', 'command = "%s ' % program)
    c.has("setup: the adapter names %s" % program, text, 'command = "%s --lang=mini"' % program)
    with open(c.AD, "w") as f:
        f.write(text)
    base = c.commit(B0, "main", {".ekit/adapters/mini.toml": text, "PARSER": program + "\n"})
    rc, out, err = c.install(base)
    c.eq("%s: install exit" % program, rc, 0)
    path = c.envelope("%s: install" % program, out)["program"]
    c.eq("%s: a program at that name" % program, os.access(path, os.X_OK), True)
    # the mark works for this very program: started by hand, it leaves its command line
    c.watch_programs()
    c.ran()
    subprocess.run([path, "--help"], env=c.ENV, stdout=subprocess.DEVNULL, check=True, cwd=c.TMP)
    marks = c.ran()
    # a set: some Pythons read a venv's startup hooks twice in one start
    c.eq("%s: the mark it leaves" % program, {m.split(" ", 1)[1] for m in marks}, {path + " --help"})
    return base


# T1: the package's own program runs and reads my tests
B = declare("mini-facts")
H = c.honest_head(B)
rc, out, err = c.r2(B, H)
c.has("mini-facts: ran in r2", "\n".join(c.ran()), "/bin/mini-facts --lang=mini tests/calc.mini")
c.eq("mini-facts: honest r2 entries", c.envelope("honest r2", out)["entries"], [])
c.eq("mini-facts: honest r2 exit", rc, 0)
rc, out, err = c.red(B, H)
c.has("mini-facts: ran in red", "\n".join(c.ran()), "/bin/mini-facts --lang=mini tests/calc.mini")
env = c.envelope("honest red", out)
c.eq("mini-facts: honest R1", env["checks"]["R1"]["status"], "pass")
c.eq("mini-facts: honest R4", env["checks"]["R4"]["status"], "pass")
c.eq("mini-facts: honest red exit", rc, 0)
H = c.commit(B, "claude/skip", {"tests/calc.mini": "xtest adds\n  eq 3 add(1,2)\nend\n"})
rc, out, err = c.r2(B, H)
ents = c.envelope("skip r2", out)["entries"]
c.eq("mini-facts: skip r2 entries", [e["check"] for e in ents], ["R2"])
c.has("mini-facts: the skip is named", ents[0]["problem"], "adds")
c.eq("mini-facts: skip r2 exit", rc, 1)

# T2: a program something else put in the same install dir is not run
kept = []
for program in ("mini-facts-core", "pip"):
    B = declare(program)
    H = c.honest_head(B)
    for problem in c.refused(program, B, H, c.record_path(), with_red=True):
        c.has("%s: the entry says the package did not install it" % program, problem,
              "not installed by the declared package (pip mini-facts 1.0)")
        c.has("%s: the entry names the program" % program, problem, "parser `%s`" % program)
        kept.append(problem)
with open(os.path.join(os.environ["EKIT_ARTIFACT_DIR"], "entries.txt"), "w") as f:
    f.write("\n\n".join(kept) + "\n")
print("the package's own program runs and reads the tests; its dependency's program and pip never start, "
      "one CI entry each names the install record")
