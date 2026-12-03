import importlib.util
import os
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

c.build_wheel()
B = c.mk_repo()
c.install_steps(B)

# a PR whose changed test file makes the parser crash: exit 3, markdown on its stderr
H = c.commit(B, "claude/x", {
    "calc.mini": "fn add(a, b) = a + b\nfn sub(a, b) = a - b\n",
    "tests/calc.mini": "test adds\n  eq 3 add(1,2)\nend\n\ntest subs\n  eq 1 sub(2,1)\nboom\nend\n"})
rc, out, err = c.red(B, H)
if rc == 2:
    c.fail("red exited 2 (an engine error) on a parser that exits 3: [%s]" % err.strip()[-1500:])
env = c.envelope("red", out)
for k in ("R1", "R4"):
    st = env["checks"][k]
    c.eq("%s status" % k, st["status"], "n/a")
    c.has("%s note names the parser" % k, st["note"], "parser `mini-facts`")
    c.has("%s note names the exit code" % k, st["note"], "exited with status 3")
    c.has("%s note holds the parser's stderr" % k, st["note"], "Parser crashed")
    c.eq("%s note is one line" % k, "\n" in st["note"], False)
ci = [e for e in env["entries"] if e["check"] == "CI"]
c.eq("one CI entry", len(ci), 1)
c.eq("CI entry class", ci[0]["class"], "env")
c.has("CI entry names the parser", ci[0]["problem"], "parser `mini-facts`")
c.has("CI entry names the exit code", ci[0]["problem"], "exited with status 3")
c.eq("red exit", rc, 1)

# the PR comment rendered from that result: the parser's output is inert
red_json = os.path.join(c.TMP, "red.json")
open(red_json, "w").write(out)
body = c.render_comment(red_json, H)
open(os.path.join(os.environ["EKIT_ARTIFACT_DIR"], "comment.md"), "w").write(body)
text = body.split("```json")[0]  # the comment's JSON block is a fenced code block: never rendered
shown = [ln for ln in text.splitlines() if "Parser crashed" in ln]
if not shown:
    c.fail("the comment does not show the parser's failure: [%s]" % text)
for ln in shown:
    plain = c.outside_spans(ln)
    for bad in ("@", "](", "http", "<!--", "Parser crashed"):
        c.hasnt("the parser's text outside a code span", plain, bad)
dnr = [ln for ln in text.splitlines() if ln.startswith("Did not run:")]
c.eq("one Did not run line", len(dnr), 1)
c.has("Did not run names R1 and the parser", dnr[0], "R1 (")
c.has("Did not run names the exit code", dnr[0], "exited with status 3")
heads = [ln for ln in text.splitlines() if ln.lstrip().startswith("#")]
c.eq("headings outside the JSON block", heads, ["## mech-review", "### JSON"])
for ln in text.splitlines():
    c.eq("a rule line from the parser's output", ln.strip() in ("---", "***", "___"), False)
    c.eq("a mention outside a code span", "@" in c.outside_spans(ln), False)
print("a parser that exits 3: R1 and R4 n/a with one CI env entry naming it and its exit; the comment shows it inert")
