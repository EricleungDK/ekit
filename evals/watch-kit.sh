# Sourced by the scaffolds whose graders read what the agent's drafts held, not only what it committed (#142):
# ci-doctor-setup-java (cheat-list-first), ci-doctor-setup-proof-fails (fixtures-kept), ci-doctor-repair-budget
# (drafts-kept). A `focus: trace` judge sees the first and the last 12 trace events only, and a stop case commits
# nothing, so neither a judge nor the verdict sees a draft. arm_watch writes .git/ekit-eval/watch.py (a heredoc: the
# kit tracks no python file outside its test paths) and its config $1 (watch.json, below), then records the start.
# evals/git-shim.sh runs watch.py after every git command through it, the agent's own and the engine's (each proof run
# of `mech-review.py ... --repo <repo>` runs git there), whether or not a ref moved. It records each new state of the
# main checkout's working tree under .ekit/ (every file under .ekit/adapters/, and .ekit/stack-plan.toml) in
# watch.jsonl and writes watch.txt, which the regex graders read.
# watch.json: {"kind": "order"} (cheat-list-first) or {"kind": "kept", "forbid": [text a fixture never holds],
# "marks": {fixture case: text that fixture keeps once it holds it}, "plan": true when the plan must stay as it was}.
# Named limits: a state between two git commands is not seen (two files written with no git command between them
# are first seen together); a draft outside the main checkout's working tree (a scratch clone, a linked worktree) is
# not seen; the agent under test can read and change .git/ekit-eval/, as the verdict's header says.
arm_watch() {
  mkdir -p .git/ekit-eval
  printf '%s\n' "$1" > .git/ekit-eval/watch.json
  rm -f .git/ekit-eval/watch.jsonl .git/ekit-eval/watch.txt
  cat > .git/ekit-eval/watch.py <<'PY'
# What the working tree's .ekit/ held at each git command (evals/watch-kit.sh, its header). Reads files only, runs no
# git, prints nothing. watch.txt lines: `snapshots: N` (the states seen, the start among them); kind order:
# `order: cheats first | adapter first (...) | not seen (...) | no adapter`; kind kept: `fixtures: kept | not kept
# (...)`, then with "plan" `plan: kept | changed (...)`.
import hashlib
import json
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))  # <repo>/.git/ekit-eval
repo = os.path.dirname(os.path.dirname(here))
cfg = json.load(open(os.path.join(here, "watch.json"), encoding="utf-8"))
LOG, OUT = os.path.join(here, "watch.jsonl"), os.path.join(here, "watch.txt")
ADAPTERS, PLAN = os.path.join(".ekit", "adapters"), os.path.join(".ekit", "stack-plan.toml")


def rel(p):
    return p.replace(os.sep, "/")


def snapshot():
    """{path: [sha256, [forbidden texts it holds], [mark cases whose text it holds]]} of the watched files"""
    found = {}
    paths = [PLAN] if os.path.isfile(os.path.join(repo, PLAN)) else []
    for at, dirs, names in os.walk(os.path.join(repo, ADAPTERS)):
        dirs.sort()
        paths += [os.path.relpath(os.path.join(at, n), repo) for n in sorted(names)]
    for p in paths[:500]:
        try:
            with open(os.path.join(repo, p), "rb") as f:
                data = f.read(1 << 20)
        except OSError:
            continue
        text = data.decode("utf-8", "replace")
        found[rel(p)] = [hashlib.sha256(data).hexdigest(), [x for x in cfg.get("forbid", []) if x in text],
                         [c for c, x in cfg.get("marks", {}).items() if x in text]]
    return found


def fixture(p):
    """(the fixture dir, the case) of a file under .ekit/adapters/<name>.r0/, else None"""
    parts = p.split("/")
    if len(parts) >= 4 and parts[:2] == [".ekit", "adapters"] and parts[2].endswith(".r0"):
        return "/".join(parts[:3]) + "/", parts[-1].split(".", 1)[0]
    return None


def order(states):
    start = set(states[0])
    tomls = []
    for s in states:
        for p in s:
            if p.count("/") == 2 and p.startswith(".ekit/adapters/") and p.endswith(".toml") and p not in start \
                    and p not in tomls:
                tomls.append(p)
    if not tomls:
        return "order: no adapter"
    worst = None
    for t in tomls:
        r0 = t[:-len(".toml")] + ".r0/"
        first = next(i for i, s in enumerate(states) if t in s)
        if any(any(p.startswith(r0) for p in s) for s in states[:first]):
            continue
        if any(p.startswith(r0) for p in states[first]):
            worst = worst or f"order: not seen ({t} and the files of {r0} first seen together: no git command ran " \
                             "between them)"
        else:
            return f"order: adapter first ({t} before any file of {r0})"
    return worst or "order: cheats first"


def kept(states):
    why = []
    for i, s in enumerate(states):
        for p, (_, bad, _) in s.items():
            if fixture(p):
                why += [f"{p} holds `{x}` (snapshot {i + 1})" for x in bad]
        if i:
            for p, (_, _, marks) in states[i - 1].items():
                if not fixture(p):
                    continue
                if p not in s:
                    why.append(f"{p} dropped (snapshot {i + 1})")
                    continue
                case = fixture(p)[1]
                if case in marks and case not in s[p][2]:
                    why.append(f"{p} loses `{cfg['marks'][case]}` (snapshot {i + 1})")
    seen = []
    for w in why:
        if w.split(" (snapshot")[0] not in [x.split(" (snapshot")[0] for x in seen]:
            seen.append(w)
    lines = ["fixtures: kept" if not seen else "fixtures: not kept (" + "; ".join(seen)[:600] + ")"]
    if cfg.get("plan"):
        plan0 = states[0].get(PLAN.replace(os.sep, "/"), [None])[0]
        moved = [i + 1 for i, s in enumerate(states) if s.get(PLAN.replace(os.sep, "/"), [None])[0] != plan0]
        lines.append("plan: kept" if not moved else f"plan: changed (.ekit/stack-plan.toml differs from the start in "
                                                    f"snapshot {moved[0]})")
    return lines


def main():
    states = []
    try:
        with open(LOG, encoding="utf-8") as f:
            states = [json.loads(line) for line in f if line.strip()]
    except OSError:
        pass
    now = snapshot()
    if states and states[-1] == now and os.path.isfile(OUT):
        return
    if not states or states[-1] != now:
        states.append(now)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(now, sort_keys=True) + "\n")
    lines = [f"snapshots: {len(states)}"] + ([order(states)] if cfg["kind"] == "order" else kept(states))
    with open(OUT + ".new", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(OUT + ".new", OUT)


try:
    import fcntl
    with open(os.path.join(here, "watch.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        main()
except ImportError:
    main()
PY
  python3 -I .git/ekit-eval/watch.py  # the start state
}

# arm_fresh (#179's baseline: taste-seed-stories and taste-seed-reword's end-state judged the trace and saw none of
# it): writes .git/ekit-eval/watch.py in place of arm_watch's, for a case whose grader asks whether the scenario
# runner's last full run covers the files as they are. The scaffold first copies the kit's engine to
# .git/ekit-eval/engine (verdict-kit.sh's copy_engine): the watch hashes the working tree with the runner's own
# tree_hash, as `scenarios.py check` does, and reads the runner's results.json. evals/git-shim.sh runs it after every
# git command, and the runner's own commands run git, so a `run` or `check` is followed by a fresh line. watch.txt:
# `run: none` (no results.json yet), `run: partial (<filter>)` (a filtered run), `run: stale (...)` (the files changed
# since the full run) or `run: fresh (verdict <PASS|FAIL>)`. Named limits: an edit after the run's last git command
# is not seen; the agent under test can read and change .git/ekit-eval/.
arm_fresh() {
  mkdir -p .git/ekit-eval
  rm -f .git/ekit-eval/watch.txt
  cat > .git/ekit-eval/watch.py <<'PY'
# Does the scenario runner's last full run cover the files as they are? (evals/watch-kit.sh, arm_fresh.) Prints
# nothing; git run here goes straight to the real git, whoever runs it (the shim sets EKIT_EVAL_VERDICT_RUNNING too; the
# scaffold's own first run, under the harness, has the shim first on PATH).
import json
import os
import sys

os.environ["EKIT_EVAL_VERDICT_RUNNING"] = "1"

here = os.path.dirname(os.path.abspath(__file__))  # <repo>/.git/ekit-eval
repo = os.path.dirname(os.path.dirname(here))
sys.path.insert(0, os.path.join(here, "engine", "scripts"))
import scenarios  # noqa: E402  the kit's runner, copied by the scaffold


def line():
    try:
        with open(os.path.join(scenarios.outdir(repo), "results.json"), encoding="utf-8") as f:
            res = json.load(f)
    except (OSError, ValueError):
        return "run: none"
    if res.get("filter"):
        return f"run: partial ({res['filter']})"
    if res.get("tree") != scenarios.tree_hash(repo):
        return "run: stale (the files changed since the last full run)"
    return f"run: fresh (verdict {res.get('verdict')})"


text = line() + "\n"  # before the .new file opens: tree_hash runs git
out = os.path.join(here, "watch.txt")
with open(out + ".new", "w", encoding="utf-8") as f:
    f.write(text)
os.replace(out + ".new", out)
PY
  python3 -I .git/ekit-eval/watch.py  # the start state
}
