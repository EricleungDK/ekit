"""runner/driving-guide/draft: a mistyped proof line leaves the guide a draft after a full green run."""
import os
import sys

sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402 - the sys.path line above has to run first

HERE = os.getcwd()
FAILS = []
env = drive.isolated_env(home=True)
SAMPLE = os.path.join(HERE, "sample")
GUIDE = os.path.join(SAMPLE, ".ekit", "scenarios", "GUIDE.md")
SECTIONS = "## Launch\n\nx\n\n## Ready\n\nx\n\n## Doctor\n\nx\n\n## Drive\n\nx\n\n## Cleanup\n\nx\n"


def expect(cond, msg):
    if not cond:
        FAILS.append(msg)


def runner(*args):
    p = drive.ekit(entry, "scenarios", *args, cwd=SAMPLE, env=env)
    print(f"$ <entry command> scenarios {' '.join(args)}  -> exit {p.returncode}\n{p.stdout}{p.stderr}")
    expect("Traceback" not in p.stdout + p.stderr, f"`scenarios {' '.join(args)}` printed a traceback")
    return p


def guide_lines(p):
    return [x for x in (p.stdout + p.stderr).splitlines() if x.startswith("driving guide:")]


entry = drive.launch(SAMPLE, env)
drive.add_scenario(SAMPLE, "tour", "print('tour')")
drive.add_scenario(SAMPLE, "tour/fixtures/kit", "print('not a scenario')")

# no guide at all: never told it is proven
r = runner("run")
expect(r.returncode == 0, f"run with no GUIDE.md: exit {r.returncode}, want 0")
c = runner("check")
expect(c.returncode == 0, f"check with no GUIDE.md: exit {c.returncode}, want 0")
expect(not any("proven" in x for x in guide_lines(c)), f"no GUIDE.md, yet check says {guide_lines(c)}")

CASES = [  # (label, proof text in the guide, an id the reason must name or None)
    ("no proof line", "", None),
    ("empty proof", "- proof:\n\n", None),
    ("fenced proof", "```\n- proof: tour\n```\n\n", None),
    ("missing scenario", "- proof: nosuch\n\n", "nosuch"),
    ("fixtures folder", "- proof: tour/fixtures/kit\n\n", "tour/fixtures/kit"),
    ("outside the scenarios", "- proof: ../..\n\n", "../.."),
]
for label, proof, named in CASES:
    with open(GUIDE, "w", newline="\n") as f:
        f.write(f"# Driving the app\n\n{proof}{SECTIONS}")
    r = runner("run")
    expect(r.returncode == 0 and "PASS tour" in r.stdout.splitlines(), f"{label}: run exit {r.returncode}, want 0 with PASS tour")
    c = runner("check")
    g = guide_lines(c)
    expect(c.returncode == 0, f"{label}: check exit {c.returncode}, want 0 (a fresh green run; the guide line changes no exit)")
    ok = len(g) == 1 and g[0].startswith("driving guide: draft (") and g[0].endswith(")") and len(g[0]) > len("driving guide: draft ()")
    expect(ok, f"{label}: want exactly one `driving guide: draft (<reason>)`, got {g}")
    if named and ok:
        expect(named in g[0], f"{label}: the draft reason does not name `{named}`: {g[0]}")

if FAILS:
    print("\nFAILED CHECKS:", file=sys.stderr)
    for x in FAILS:
        print(" - " + x, file=sys.stderr)
    sys.exit(1)
print("driving-guide/draft ok")
