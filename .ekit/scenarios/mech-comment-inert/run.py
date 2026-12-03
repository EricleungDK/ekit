import importlib.util
import os

_spec = importlib.util.spec_from_file_location(
    "inert", os.path.join(os.environ["EKIT_SCENARIO_DIR"], "fixtures", "lib.py"))
lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lib)
eq, has, hasnt, fail = lib.eq, lib.has, lib.hasnt, lib.fail

# text a hostile PR puts in names and values: a mention, HTML, an image, a link, a comment marker, table pipes,
# a bidi override and a zero-width space
BAD = "@octocat <img src=x onerror=alert(1)> ![p](e.png) <!-- x --> | a | b |\u202e\u200b"
NAME = f"tests/test_{BAD}.py"
LONG = f"tests/{'d' * 170}/test_{BAD}.py"       # cut at 200 characters, inside `<img src=x ...>`
VALUE = "@octocat <img src=x> [l](https://evil.example) | a |\u202e\u200b"
# a folder whose name starts a heading and a list after line breaks: it reaches the "Did not run:" line
DIR = "api\n# Owned\n- item @octocat <img src=x> [l](www.evil.example) | a |\u202e" + "z" * 150

T2 = "def test_adds():\n    assert 1 + 1 == 2\n\n\ndef test_keeps():\n    assert 2 + 2 == 4\n"
T1 = "def test_adds():\n    assert 1 + 1 == 2\n"

r = lib.Repo("repo")
r.write(NAME, T2)
r.write(LONG, T2)
r.write("tests/test_v.py", 'def test_v():\n    assert v() == "plain"\n')
r.write(DIR + "/m.py", "x = 1\n")
base = r.commit("base")
r.write(NAME, T1)                                  # deletes test_keeps: an R2 fail entry whose file is NAME
r.write(LONG, T1)
r.write(DIR + "/m.py", "x = 2\n")                 # a production change under the folder: R3 would run
r.write("tests/test_v.py", f"def test_v():\n    assert v() == {VALUE!r}\n")   # expected value changed: confirm
head = r.commit("head")

rc, r2, out = lib.engine(r, "r2", "--base", base, "--head", head, "--stack", "python", "--test-paths", "tests/**")
files = sorted(e["file"] for e in out["entries"])
eq("r2 sees both deletions and the value change", files, sorted([NAME, LONG, "tests/test_v.py"]))
rc, mut, out = lib.engine(r, "mutants", "--base", base, "--head", head, "--stack", "python",
                          "--test-paths", "tests/**", "--project-dir", DIR)
eq("R3 did not run: no manifest in the folder", out["checks"]["R3"]["status"], "n/a")
has("the n/a note names the folder", out["checks"]["R3"]["note"], "# Owned")

rc, body = lib.report(head, [("r2", r2), ("mutants", mut)])
eq("report exit (R2 fail entries)", rc, 1)
md = lib.rendered(body)
has("comment rendered above the JSON", md, "## mech-review")

# D1: nothing the PR wrote renders live: every hostile token sits inside a code span, wherever the cut fell
for line in md.splitlines():
    if line == "<!-- mech-review -->":
        continue
    text = lib.live(line)
    for tok in ("@octocat", "<img", "<!--", "](", "www.", "https://", "Owned"):
        hasnt(f"live text of line {line[:60]!r}", text, tok)
    if line.startswith("#"):
        if line not in ("## mech-review", "### JSON"):
            fail(f"a heading rendered from PR text: {line!r}")
    if line.startswith(("- ", "* ", "+ ")):
        fail(f"a list item rendered from PR text: {line!r}")
rows = lib.table_rows(md)
eq("three entry rows", len(rows), 3)
for row in rows:
    eq(f"row {row[0]} keeps 5 cells (pipes escaped)", len(row), 5)
cells = [row[2] for row in rows if row[2].startswith("`")]
eq("both hostile file names shown as code", len(cells), 2)
for c in cells:
    has("the file name is shown, as text", c, "octocat")

# D3: the "Did not run:" line is one line, bounded, and its text shows as text
dnr = [line for line in md.splitlines() if line.startswith("Did not run:")]
eq("one Did not run line", len(dnr), 1)
has("names R3", dnr[0], "R3")
has("the folder shown as text", dnr[0], "octocat")
if len(dnr[0]) > 300:
    fail(f"Did not run line not bounded: {len(dnr[0])} characters")

# D4: bidi and zero-width characters show as escapes, never emitted, in the rendered part
for ch, esc in (("\u202e", "\\u202e"), ("\u200b", "\\u200b")):
    hasnt(f"{esc} not emitted", md, ch)
has("bidi override shown as an escape", md, "\\u202e")
has("zero-width space shown as an escape", md, "\\u200b")
print("mech-comment-inert ok")
