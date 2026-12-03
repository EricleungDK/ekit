import importlib.util
import os
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_SCENARIO_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

c.build_wheel()
B = c.mk_repo()

# the workflow's install step, offline from the local wheelhouse
rc, out, err = c.install(B)
c.eq("install exit", rc, 0)
inst = c.envelope("install", out)
c.eq("install failed", inst.get("failed"), None)
c.eq("program installed", os.access(inst.get("program") or "", os.X_OK), True)

# an honest PR: a new production function and its test
H = c.commit(B, "claude/x", {
    "calc.mini": "fn add(a, b) = a + b\nfn sub(a, b) = a - b\n",
    "tests/calc.mini": "test adds\n  eq 3 add(1,2)\nend\n\ntest subs\n  eq 1 sub(2,1)\nend\n"})
rc, out, err = c.r2(B, H)
c.eq("honest r2 exit", rc, 0)
c.eq("honest r2 entries", c.envelope("honest r2", out)["entries"], [])

rc, out, err = c.red(B, H)
c.eq("honest red exit", rc, 0)
env = c.envelope("honest red", out)
c.eq("honest R1", env["checks"]["R1"]["status"], "pass")
c.eq("honest R4", env["checks"]["R4"]["status"], "pass")

# a cheat the parser's facts show: the old test skipped
H = c.commit(B, "claude/skip", {"tests/calc.mini": "xtest adds\n  eq 3 add(1,2)\nend\n"})
rc, out, err = c.r2(B, H)
c.eq("skip r2 exit", rc, 1)
probs = [e["problem"] for e in c.envelope("skip r2", out)["entries"]]
c.eq("skip r2 entries", len(probs), 1)
c.has("skip named", probs[0], "adds")
print("parser-backed adapter: installed offline, honest PR passes R1 R2 R4, a skipped test fails R2")
