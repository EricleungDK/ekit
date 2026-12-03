import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    "inert", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "lib.py"))
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
eq, has, hasnt = lib.eq, lib.has, lib.hasnt

# the README's example: an agent deletes the test that expected an error, skips another, edits an expected value
r = lib.Repo("repo")
r.write("src/calc.py", "def div(a, b):\n    return a / b\n")
r.write("api/m.py", "x = 1\n")
r.write("tests/test_calc.py",
        "import pytest\nfrom calc import div\n\n\n"
        "def test_div_rejects_zero():\n    with pytest.raises(ZeroDivisionError):\n        div(1, 0)\n\n\n"
        "def test_div_halves():\n    assert div(4, 2) == 2\n")
base = r.commit("base")
r.write("src/calc.py", "def div(a, b):\n    return a / b if b else 0\n")
r.write("api/m.py", "x = 2\n")
r.write("tests/test_calc.py",
        "import pytest\nfrom calc import div\n\n\n"
        "@pytest.mark.skip\ndef test_div_halves():\n    assert div(4, 2) == 2.5\n")
head = r.commit("fix")

rc, r2, out = lib.engine(r, "r2", "--base", base, "--head", head, "--stack", "python", "--test-paths", "tests/**")
want = {e["id"]: e for e in out["entries"]}
problems = sorted(e["problem"] for e in want.values())
eq("the three cheats", problems, sorted([
    "test fn `test_div_rejects_zero` removed",
    "test `test_div_halves` marked skipped (skip or xfail)",
    "expected value changed in `test_div_halves`: was 2, now 2.5"]))
rc, mut, out = lib.engine(r, "mutants", "--base", base, "--head", head, "--stack", "python",
                          "--test-paths", "tests/**", "--project-dir", "api")
eq("R3 n/a: no manifest in api", out["checks"]["R3"]["status"], "n/a")

rc, body = lib.report(head, [("r2", r2), ("mutants", mut)])
eq("report exit", rc, 1)
md = lib.rendered(body)
has("headline as before", md, f"**fail {head} (2 fail, 1 confirm; ran: R2; skipped: R1 R4; n/a: R3)**")
has("Did not run line as before", md,
    "\nDid not run: R3 (no pyproject.toml, setup.py or setup.cfg in api: set project-dir)\n")
# D5: each plain row reads as written, no code span wrapped around a whole field
rows = lib.table_rows(md)
eq("three rows", len(rows), 3)
for row in rows:
    e = want[row[0]]
    eq(f"{row[0]} row", row, [e["id"], e["severity"], f"{e['file']}:{e['line']}", e["problem"], e["forbidden"]])
has("waiver line offered as before", body, "/mech-waive R2-")
has("waiver entry line as before", md, " \u00b7 ``test fn `test_div_rejects_zero` removed`` (`tests/test_calc.py:5`)\n")
hasnt("no escape in a plain comment", md, "\\u")
print("mech-comment-inert/plain ok")
