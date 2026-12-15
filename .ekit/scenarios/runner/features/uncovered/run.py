"""runner/features/uncovered: `no scenario: <name>` on check for each FEATURES.md feature no scenario names."""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402 - the sys.path line above has to run first

HERE = os.getcwd()
FAILS = []
env = drive.isolated_env(home=True)
# two samples driven alike: LISTED has FEATURES.md, PLAIN has none (the user's repo before the list)
LISTED = os.path.join(HERE, "listed")
PLAIN = os.path.join(HERE, "plain")


def expect(cond, msg):
    if not cond:
        FAILS.append(msg)


def runner(sample, *args):
    p = drive.ekit(entry, "scenarios", *args, cwd=sample, env=env)
    print(f"[{os.path.basename(sample)}] $ <entry command> scenarios {' '.join(args)}  -> exit {p.returncode}\n{p.stdout}{p.stderr}")
    expect("Traceback" not in p.stdout + p.stderr, f"`scenarios {' '.join(args)}` printed a traceback")
    return p


def said(p):
    return (p.stdout + p.stderr).splitlines()


def uncovered(p):
    return [x for x in said(p) if x.startswith("no scenario:")]


def same(line):
    """a line as it reads in either sample: no time, path or tree hash"""
    return re.sub(r" at \S+ in .* \(tree \w+\)$", "", line)


def both(*args):
    """the same runner call in both samples"""
    return runner(LISTED, *args), runner(PLAIN, *args)


def check_both(state, want_exit, want=("no scenario: sync", "no scenario: share")):
    """check in both: the uncovered lines only with FEATURES.md; same exit, same other lines"""
    with_list, without = both("check")
    expect(uncovered(with_list) == list(want), f"{state}: want exactly {list(want)}, got {uncovered(with_list)}")
    expect(uncovered(without) == [], f"{state}: no FEATURES.md, yet {uncovered(without)}")
    expect(with_list.returncode == without.returncode == want_exit,
           f"{state}: check exit {with_list.returncode} with FEATURES.md, {without.returncode} without, want {want_exit} both")
    rest = [same(x) for x in said(with_list) if not x.startswith("no scenario:")]
    expect(rest == [same(x) for x in said(without)], f"{state}: the other lines differ with FEATURES.md: {rest} vs {said(without)}")


def scenarios(*a, **k):
    for sample in (LISTED, PLAIN):
        drive.add_scenario(sample, *a, **k)


entry = drive.launch(LISTED, env)
drive.launch(PLAIN, env)
scenarios("exports", "print('export')", feature="export")
scenarios("imports/csv", "print('import')", feature=" Import ")
scenarios("tools", "print('tools')")
scenarios("tools/fixtures/fake", "print('not a scenario')", feature="sync")
scenarios("fenced", "print('fenced')", md="\n```\n- feature: share\n```\n")
with open(os.path.join(LISTED, ".ekit", "scenarios", "FEATURES.md"), "w", newline="\n") as f:
    f.write("# Features\n\nWhat the app does - one bullet each.\n\n- Export\n- import\n  - sub-item\n- sync\n- share\n\n"
            "```\n- fenced-thing\n```\n\n<!-- - hidden -->\n")

check_both("before any run", 1)
for r in both("run"):
    expect(r.returncode == 0, f"full run: exit {r.returncode}, want 0")
check_both("after a full green run", 0)
for sample in (LISTED, PLAIN):
    with open(os.path.join(sample, "app.py"), "a", newline="\n") as f:
        f.write("# later\n")
check_both("after an edit (stale)", 1)
scenarios("tools", "import sys\nsys.exit(1)")
for r in both("run"):
    expect(r.returncode == 1, f"run with tools failing: exit {r.returncode}, want 1")
check_both("after a run with a FAIL", 1)

# a scenario now names sync: only share is left
scenarios("tools", "print('tools')")
scenarios("syncs", "print('sync')", feature="sync")
for r in both("run"):
    expect(r.returncode == 0, f"run with syncs: exit {r.returncode}, want 0")
check_both("with sync covered", 0, want=("no scenario: share",))

drive.keep(os.path.join(LISTED, ".ekit", "scenarios", "FEATURES.md"))
if FAILS:
    print("\nFAILED CHECKS:", file=sys.stderr)
    for x in FAILS:
        print(" - " + x, file=sys.stderr)
    sys.exit(1)
print("features/uncovered ok")
