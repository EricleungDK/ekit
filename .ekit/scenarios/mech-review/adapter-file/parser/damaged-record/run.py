import importlib.util
import os
import sys

_spec = importlib.util.spec_from_file_location("common", os.path.join(os.environ["EKIT_PARENT_DIR"], "fixtures", "common.py"))
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

c.build_wheel()
B = c.mk_repo()
rc, out, err = c.install(B)
c.eq("install exit", rc, 0)
c.watch_programs()
c.ran()
H = c.honest_head(B)
RECORD = c.record_path()
with open(RECORD, "rb") as f:
    GOOD = f.read()


def remove():
    if os.path.isdir(RECORD) and not os.path.islink(RECORD):
        os.rmdir(RECORD)
    elif os.path.lexists(RECORD):
        os.remove(RECORD)


def write(data):
    with open(RECORD, "wb") as f:
        f.write(data)


def link():
    good = os.path.join(c.TMP, "RECORD.good")
    with open(good, "wb") as f:
        f.write(GOOD)
    os.symlink(good, RECORD)


def runs(label):
    """With pip's own record in place the parser runs and the honest head passes."""
    rc, out, err = c.r2(B, H)
    c.has("%s: the parser ran" % label, "\n".join(c.ran()), "/bin/mini-facts --lang=mini tests/calc.mini")
    c.eq("%s: r2 entries" % label, c.envelope(label, out)["entries"], [])
    c.eq("%s: r2 exit" % label, rc, 0)


runs("record as pip wrote it")
CASES = [  # (the damage, how, what the entry says is wrong, red too)
    ("gone", lambda: None, "no install record", True),
    ("empty", lambda: write(b""), "does not list", False),
    ("not UTF-8", lambda: write(b"\xff\xfe" + GOOD), "is no CSV", False),
    ("open quote", lambda: write(GOOD + b'"never closed\n'), "is no CSV", False),
    ("too large", lambda: write(GOOD + b"x,,\n" * (8388608 // 4)), "larger than 8388608 bytes", False),
    ("a directory", lambda: os.mkdir(RECORD), "not a regular file", False),
    ("a link", link, "a link", False),
    ("a named pipe", lambda: os.mkfifo(RECORD), "not a regular file", True),
]
kept = []
for label, damage, why, with_red in CASES:
    remove()
    damage()
    for problem in c.refused(label, B, H, RECORD, with_red):
        # the reason stands apart from the record's path, whose words must not count for it
        c.has("%s: the entry says why" % label, problem.replace(RECORD, "<record>"), why)
        kept.append("%s: %s" % (label, problem))
with open(os.path.join(os.environ["EKIT_ARTIFACT_DIR"], "entries.txt"), "w") as f:
    f.write("\n\n".join(kept) + "\n")

remove()
write(GOOD)
runs("record put back")
print("%d missing or damaged install records: the parser never starts, one CI entry names the record and why; "
      "with pip's own record back it runs" % len(CASES))
