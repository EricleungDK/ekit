"""The repo's test runner for .mini files: python3 minirun.py <file> <test name>."""
import re
import sys

# the production code: calc.mini, one `fn name(args) = expr` per line
ns = {}
for line in open("calc.mini", encoding="utf-8"):
    m = re.match(r"fn (\w+)\(([^)]*)\) = (.+)$", line.strip())
    if m:
        exec("def %s(%s):\n    return %s\n" % m.groups(), ns)

path, name = sys.argv[1], sys.argv[2]
ok, found, cur = True, False, None
for line in open(path, encoding="utf-8"):
    w = line.split()
    if w[:1] == ["test"] and len(w) == 2:
        cur = w[1]
        found = found or cur == name
    elif w[:1] == ["end"]:
        cur = None
    elif w[:1] == ["eq"] and cur == name:
        try:
            ok = ok and eval(w[1]) == eval(w[2], ns)
        except Exception as e:  # a function the code lacks fails the test
            print("error: %s" % e)
            ok = False
if not found:
    print("no test named %s" % name)
    sys.exit(1)
print("1 passed" if ok else "1 failed")
sys.exit(0 if ok else 1)
