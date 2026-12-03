import importlib.util
import os
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

c.build_wheel("1.0")
# the adapter pins a release the wheelhouse does not have: pip's install step fails
B = c.mk_repo(lambda t: t.replace('version = "1.0"', 'version = "2.0"'))

# the workflow's install step: parser-install --run
rc, out, err = c.install(B)
c.eq("install exit", rc, 1)
inst = c.envelope("install", out)
failed = inst.get("failed") or {}
c.eq("failed step", failed.get("step"), 2)
c.eq("failed status", failed.get("status"), 1)
c.has("failed argv", " ".join(failed.get("argv") or []), "pip install mini-facts==2.0")
c.has("failed output tail", failed.get("output"), "mini-facts==2.0")

# a PR's red: R1 and R4 say which install step failed, its exit and pip's last words
H = c.commit(B, "claude/x", {
    "calc.mini": "fn add(a, b) = a + b\nfn sub(a, b) = a - b\n",
    "tests/calc.mini": "test adds\n  eq 3 add(1,2)\nend\n\ntest subs\n  eq 1 sub(2,1)\nend\n"})
rc, out, err = c.red(B, H)
if rc == 2:
    c.fail("red exited 2 (an engine error) on a failed install: [%s]" % err.strip()[-1500:])
env = c.envelope("red", out)
for k in ("R1", "R4"):
    st = env["checks"][k]
    c.eq("%s status" % k, st["status"], "n/a")
    note = st["note"]
    c.has("%s note names the parser" % k, note, "parser `mini-facts`")
    c.has("%s note names the package" % k, note, "pip mini-facts 2.0")
    c.has("%s note names the step and its exit" % k, note, "install step 2 of 2 failed (exit 1)")
    c.has("%s note quotes the step" % k, note, "pip install mini-facts==2.0")
    c.has("%s note quotes pip's output" % k, note, "No matching distribution found for mini-facts==2.0")
    c.hasnt("%s note is no bare no-record message" % k, note, "no install record")
    c.eq("%s note is one line" % k, "\n" in note, False)
c.eq("red exit", rc, 1)

# R2 (the guard job) names the same failed step
rc, out, err = c.r2(B, H)
probs = [e["problem"] for e in c.envelope("r2", out)["entries"] if e["check"] == "CI"]
c.eq("one R2 CI entry", len(probs), 1)
c.has("R2 entry names the step", probs[0], "install step 2 of 2 failed (exit 1)")
print("a failed pip install step is named in R1, R4 and R2: step 2 of 2, exit 1, pip's output tail")
