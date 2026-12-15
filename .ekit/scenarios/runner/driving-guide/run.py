"""runner/driving-guide: the installed runner's `driving guide:` line on `check`, proven vs draft."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.environ["EKIT_REPO"], ".ekit", "scenarios"))
import drive  # noqa: E402 - the sys.path line above has to run first

HERE = os.getcwd()
FAILS = []
env = drive.isolated_env(home=True)
SAMPLE = os.path.join(HERE, "sample")
SCN = os.path.join(SAMPLE, ".ekit", "scenarios")
GUIDE = os.path.join(SCN, "GUIDE.md")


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


def check_says(step, want_proven):
    """check, then: exactly one guide line, `proven by tour` or a draft with a reason"""
    c = runner("check")
    g = guide_lines(c)
    expect(len(g) == 1, f"{step}: want one `driving guide:` line, got {g}")
    if want_proven:
        expect(g == ["driving guide: proven by tour"], f"{step}: want `driving guide: proven by tour`, got {g}")
    else:
        expect(len(g) == 1 and g[0].startswith("driving guide: draft (") and g[0].endswith(")")
               and len(g[0]) > len("driving guide: draft ()"), f"{step}: want `driving guide: draft (<reason>)`, got {g}")
    return c


def scenario_exits(sid, code):
    drive.add_scenario(SAMPLE, sid, f"import sys\nprint('{sid}')\nsys.exit({code})")


# 1. Launch, Ready, Doctor
entry = drive.launch(SAMPLE, env)

# 2. a driving guide whose proof is `tour`, and two scenarios
os.makedirs(SCN, exist_ok=True)
with open(GUIDE, "w", newline="\n") as f:
    f.write("# Driving the app\n\n- proof: tour\n\n## Launch\n\n`python3 app.py`\n\n## Ready\n\nIt prints hi.\n\n"
            "## Doctor\n\nPython 3.9+.\n\n## Drive\n\nRun it.\n\n## Cleanup\n\nNothing to stop.\n")
scenario_exits("tour", 0)
scenario_exits("other", 0)
for args in (["add", "-A"], ["commit", "-qm", "guide and scenarios"]):
    subprocess.run(["git", "-C", SAMPLE, *args], check=True, capture_output=True, env=env)

# 3. never run: draft
check_says("before any run", False)

# 4. the proof alone, filtered: still no full run
r = runner("run", "tour")
expect(r.returncode == 0 and "PASS tour" in r.stdout.splitlines(), f"`run tour`: exit {r.returncode}, want 0 with PASS tour")
check_says("after `run tour` only", False)

# 5. full run: proven
r = runner("run")
expect(r.returncode == 0, f"full run: exit {r.returncode}, want 0")
c = check_says("after a full green run", True)
expect(c.returncode == 0, f"check after a full green run: exit {c.returncode}, want 0")

# 6. stale: an edit to the guide, then to another file
with open(GUIDE, "a", newline="\n") as f:
    f.write("\nOne more note.\n")
check_says("after editing GUIDE.md", False)
runner("run")
check_says("after a full run on the edited guide", True)
with open(os.path.join(SAMPLE, "app.py"), "a", newline="\n") as f:
    f.write("# later\n")
check_says("after editing app.py", False)

# 7. the proof fails: draft; the proof passes while another scenario fails: proven (the proof's own PASS counts)
scenario_exits("tour", 1)
r = runner("run")
expect(r.returncode == 1 and any(x.startswith("FAIL tour") for x in r.stdout.splitlines()), f"run with tour failing: exit {r.returncode}, want 1 with FAIL tour")
check_says("after a full run where tour fails", False)
scenario_exits("tour", 0)
scenario_exits("other", 1)
r = runner("run")
expect(r.returncode == 1 and "PASS tour" in r.stdout.splitlines(), f"run with other failing: exit {r.returncode}, want 1 with PASS tour")
c = check_says("after a full run where tour passes and other fails", True)
expect(c.returncode == 1, f"check after `other` failed: exit {c.returncode}, want 1 (the guide line leaves the exit as it was)")

drive.keep(GUIDE)
if FAILS:
    print("\nFAILED CHECKS:", file=sys.stderr)
    for x in FAILS:
        print(" - " + x, file=sys.stderr)
    sys.exit(1)
print("driving-guide ok")
