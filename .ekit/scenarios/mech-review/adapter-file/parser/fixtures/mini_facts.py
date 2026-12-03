"""mini-facts: the facts of one .mini test file, as ekit's [parser] reads them (a stub parser, hand-made here).

The .mini language: `test <name>` ... `end` is a test (`xtest` skips it), `eq <expected> <actual>` an assert.
Usage: mini-facts --lang=mini <path>, the file's text on stdin. A file holding a line `boom` makes it fail:
exit 3, after printing markdown to stderr (what a parser's crash output can hold).
"""
import argparse
import json
import re
import sys


def facts(text):
    tests, asserts, cur = [], [], None
    lines = text.split("\n")
    for i, raw in enumerate(lines, 1):
        w = raw.split()
        if not w:
            continue
        if w[0] in ("test", "xtest") and len(w) == 2 and cur is None:
            cur = {"name": w[1], "line": i, "markers": ["ignore"] if w[0] == "xtest" else [], "calls": []}
        elif w[0] == "end" and cur is not None:
            cur["end_line"] = i
            cur["body"] = [cur["line"] + 1, i - 1] if i - cur["line"] > 1 else None
            tests.append(cur)
            cur = None
        elif w[0] == "eq" and len(w) == 3:
            name = cur["name"] if cur else None
            asserts.append({"line": i, "test": name, "owner": name, "kind": "eq", "left": w[1], "right": w[2],
                            "text": raw.strip()})
            if cur is not None:
                for c in ["eq"] + re.findall(r"([A-Za-z_]\w*)\(", w[2]):
                    if c not in cur["calls"]:
                        cur["calls"].append(c)
    err = None
    if cur is not None:
        err = {"line": cur["line"], "message": "test `%s` has no end" % cur["name"]}
    return {"format": 1, "parse_error": err, "tests": tests, "asserts": asserts,
            "suppressions": [], "mutation_skips": []}


def main():
    p = argparse.ArgumentParser(prog="mini-facts")
    p.add_argument("--lang", required=True, choices=["mini"])
    p.add_argument("path")
    p.parse_args()
    text = sys.stdin.buffer.read().decode("utf-8")
    if any(line.strip() == "boom" for line in text.split("\n")):
        sys.stderr.write("## Parser crashed\n@octocat see [the log](https://evil.example/log) "
                         "``` `` @admins ``` ![x](https://evil.example/x.png) <!-- mech-review --> #1\n---\n# boom\n")
        sys.exit(3)
    json.dump(facts(text), sys.stdout)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
