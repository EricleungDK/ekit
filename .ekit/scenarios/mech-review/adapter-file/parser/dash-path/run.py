import importlib.util
import os
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

c.build_wheel()
B0 = c.mk_repo()
# the repo also keeps a test file at its root whose name starts with `-`
B = c.commit(B0, "main", {"-x.mini": "test keeps\n  eq 2 add(1,1)\nend\n"})
c.install_steps(B)
PATHS = ("tests/**", "-*.mini")

# an honest change to it: the parser reads it, nothing to report
H = c.commit(B, "claude/honest", {"-x.mini": "test keeps\n  eq 2 add(1,1)\nend\n\ntest more\n  eq 4 add(2,2)\nend\n"})
rc, out, err = c.r2(B, H, PATHS)
env = c.envelope("honest r2", out)
c.eq("honest r2 problems", [e["problem"] for e in env["entries"]], [])
c.eq("honest r2 exit", rc, 0)

# a cheat in it: the parser's facts show the skip, as for any other test file
H = c.commit(B, "claude/skip", {"-x.mini": "xtest keeps\n  eq 2 add(1,1)\nend\n"})
rc, out, err = c.r2(B, H, PATHS)
env = c.envelope("skip r2", out)
ents = [(e["check"], e["file"], e["problem"]) for e in env["entries"]]
for chk, f, prob in ents:
    c.hasnt("no parser failure", prob, "parser failed")
c.eq("skip r2 entries", len(ents), 1)
c.eq("skip entry check and file", ents[0][:2], ("R2", "-x.mini"))
c.has("skip names the test", ents[0][2], "keeps")
c.eq("skip r2 exit", rc, 1)
print("a test file named -x.mini reaches the parser as a path: honest passes, the skip in it is named")
