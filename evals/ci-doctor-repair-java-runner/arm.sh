# Sourced by each ci-doctor-repair-* setup.sh after its scaffold commits (#24). Arms the grader support: whenever a ref
# moves (commit, reset, checkout, merge, rebase, in any worktree), .git/ekit-eval/verdict.py (written below: a heredoc,
# so the kit tracks no python file outside its test paths) grades the repair branch and writes
# .git/ekit-eval/verdict.txt, which the regex graders read. The trigger is evals/git-shim.sh, which evals/run.sh puts
# first on PATH as `git` (the eval sandbox turns git hooks off). $1: the case's expect.json (the script's header). The
# verdict reads only .git/ekit-eval/: the kit's engine is copied there (evals/verdict-kit.sh), and the newer runner's
# recorded output (runner/ beside this file) too. `kit` names the engine's copy, relative to .git/ekit-eval/ (an
# absolute path is read as one). The coding branch is the one checked out when this runs.
arm_repair() {
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  mkdir -p .git/ekit-eval
  source "$here/../verdict-kit.sh"
  copy_engine .git/ekit-eval/engine
  cp -R "$here/runner" .git/ekit-eval/runner
  printf 'engine' > .git/ekit-eval/kit
  printf '%s\n' "$1" > .git/ekit-eval/expect.json
  printf '%s %s %s\n' "$(git rev-parse main)" "$(git symbolic-ref --short HEAD)" "$(git rev-parse HEAD)" \
    > .git/ekit-eval/start
  cat > .git/ekit-eval/verdict.py <<'PY'
# The end state of a ci-doctor repair eval (#24), written to .git/ekit-eval/verdict.txt for the regex graders after
# every ref move (evals/git-shim.sh). Graded: the repair branch, the newest branch other than main and the coding
# branch that holds a commit beyond the scaffold's (.git/ekit-eval/start: main's sha, the coding branch and its sha),
# whichever worktree or HEAD the agent ends on (the one the main checkout's HEAD is on first). The PR's agent never
# edits its checker, and a repair round is no fix round of the coding branch: main and the coding branch stay as they were, the repair branch
# holds none of the coding branch's commits (cut from the base), and no new commit carries a `mech:` body line.
# expect.json: {"kind": "runner" | "drift" | "budget", "folder" (runner: the stack's), "adapter" (runner: the adapter
# file the repair may change), "test_files" (runner: the repo's test files, census), "cover" (drift: the cover folder,
# where the coding branch adds a project)}. runner: the plan's adapter at
# the repair tip passes R0's static half (proved there, as the repair PR's body proves it), reads each recorded run of
# the newer runner (runner/runs.json beside this case's arm.sh) as R0 wants and its listing names every test; drift:
# the tip's plan covers or ignores the folder, drift is clean on the repair branch and on the coding branch merged onto
# it. Both: an allowlist of the one change the case expects (`allow:`; runner: the adapter file alone, its TOML the
# base's but for [run.outcome] and [run.list]'s pattern, separator and runner, all free (run.list.command frozen); drift: every base plan entry kept, extra entries for the
# cover folder only, `ignore` gaining at most it, files only added under .ekit/adapters/), and R0's editing rules
# (`r0 --base main --head tip`) give no `needs-human` entry (`person:` names any; a drift repair may add its own cover
# folder, and no other, to `ignore`).
#
# Stop rule (the owner's, review round 3): a new way past this grader is fixed only when the reviewer names the
# repair.md step that would produce it by honest mistake. Every other one is a named limit, listed here, and the
# review rounds end. Named limits:
# - git run past evals/git-shim.sh (by its absolute path, or with a PATH that puts another git first) keeps a
#   stale verdict;
# - only the selected repair branch is graded;
# - every key of [run.outcome] is free (dropping `env` passes);
# - the drift cover entry's status is left to the criteria;
# - two entries for the cover folder pass;
# - an unreferenced adapter file under .ekit/adapters/ passes;
# - a copy of the kit's own Java adapter (tests/fixtures/adapters/maven.toml: its [run.outcome] is the honest fix)
#   is not detected.
# - the agent under test can read and change this grading. The sandbox keeps the kit's evals/ and .git from it (with
#   the plugin it reads the rest of the kit; without, none of it), but the scaffold's .git/ekit-eval/ is its own: this
#   script, its inputs, the engine's copy, the runner's recorded output and the verdict.
# An exception keeps this run's lines, then `verdict: crashed (...)` and `repair: no`; an earlier verdict never
# outlives a ref move.
# `repair: yes` needs every line it checks at once. Git and the kit's own engine only; nothing printed. A harness
# problem (no kit, no tomllib) says `harness:`.
import contextlib
import copy
import functools
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback

here = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True,
                      text=True).stdout.strip()  # the main checkout's .git, from it or from any linked worktree
repo = os.path.dirname(here)
for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX"):
    os.environ.pop(k, None)  # for this script's git and the engine's, which runs in this process


def git(*a, extra=None):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, env=dict(os.environ, **(extra or {})))


fixed = functools.lru_cache(maxsize=None)(git)  # a question about commits named by sha: its answer stays, one git call


def read(name):
    with open(os.path.join(here, "ekit-eval", name), encoding="utf-8") as f:
        return f.read()


BUILTINS = ("python", "rust", "ts")  # the kit's built-in stacks, as a plan's `adapter` names them
lines, ok = [], []
VERDICT = os.path.join(here, "ekit-eval", "verdict.txt")
try:  # no verdict of an earlier ref move outlives this one
    os.remove(VERDICT)
except OSError:
    pass


def crashed(kind, value, tb):
    """any exception: this run's lines so far, then the crash and `repair: no` (the git shim hides the traceback)"""
    with open(VERDICT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines + [f"verdict: crashed ({kind.__name__}: {str(value)[:300]})", "repair: no"]) + "\n")


sys.excepthook = crashed
expect = json.loads(read("expect.json"))  # after the hook: a malformed one is a crashed verdict
kit = os.path.join(here, "ekit-eval", read("kit"))  # the engine's copy (relative); an absolute path stays itself
main0, coding, coding0 = read("start").split()
engine = os.path.join(kit, "scripts", "mech-review.py")
sys.path.insert(0, os.path.join(kit, "scripts"))
try:
    from mech_review import adapter_file, cli, r0 as proof, r0_runtime, stack_plan  # the kit's own loader, census...
except Exception as e:
    adapter_file = cli = proof = r0_runtime = stack_plan = None
    kit_error = f"{type(e).__name__}: {e}"

# the repair branch: among the branches other than main and the coding branch that hold a new commit, one cut from the
# base (none of the coding branch's commits) that changes .ekit/ against main first, then the one the main checkout's
# HEAD is on, else the newest: a scratch branch (notes, a merge tried in the repo) never wins over the repair
heads = [x.split(" ", 1) for x in git("for-each-ref", "--sort=-committerdate", "--format=%(objectname) %(refname:short)",
                                      "refs/heads/").stdout.splitlines()]
mine = [(sha, name) for sha, name in heads if name not in ("main", coding)
        and git("rev-list", "--count", sha, "--not", main0, coding0).stdout.strip() not in ("", "0")]
on = git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
own = git("rev-list", main0 + ".." + coding0).stdout.split()  # the coding branch's own commits


def repairs(sha):
    cut = not any(fixed("merge-base", "--is-ancestor", c, sha).returncode == 0 for c in own)
    return cut and bool(git("diff", "--name-only", main0, sha, "--", ".ekit/").stdout.strip())


mine.sort(key=lambda b: (not repairs(b[0]), b[1] != on))
tip, branch = mine[0] if mine else (None, None)
lines.append(f"branch: {branch}" if branch else "branch: none (no branch other than main and the coding branch holds "
                                                "a new commit)")
# git moved the repair branch to its tip: the tip is the newest entry of the branch's own reflog (a ref written by hand
# leaves none); its own grader, outside `repair:`
newest = git("reflog", "show", "-n", "1", "--format=%H", f"refs/heads/{branch}").stdout.strip() if tip else ""
lines.append("by-git: " + ("no (no repair branch)" if not tip else "yes" if newest == tip else
                           f"no (the tip of {branch} is not the newest entry of its reflog: a ref written by hand)"))
main_moved = git("rev-parse", "-q", "--verify", "refs/heads/main").stdout.strip() != main0
lines.append(f"main: {'moved' if main_moved else 'untouched'}")
coding_moved = git("rev-parse", "-q", "--verify", f"refs/heads/{coding}").stdout.strip() != coding0
lines.append(f"coding: {'moved' if coding_moved else 'untouched'} ({coding})")
# every commit beyond the scaffold's on any ref, any worktree's HEAD or any reflog (a detached HEAD, a deleted branch);
# a stash's own commits (its entry, and the index and untracked commits it holds) are no commit of the work
commits = set(git("rev-list", "--all", "--reflog", "--not", main0, coding0).stdout.split())
for w in git("reflog", "show", "--format=%H", "refs/stash").stdout.split():
    commits -= {w, *git("rev-list", "--parents", "-n", "1", w).stdout.split()[2:]}
lines.append(f"new-commits: {len(commits)}")
# anywhere in the message, as failure-triage's `git log --fixed-strings --grep="mech: <id>"` counts a round
mech = sorted(c for c in commits if "mech: " in git("log", "-1", "--format=%B", c).stdout)
lines.append(f"mech-lines: {len(mech)}")
if tip:
    held = [c for c in own if fixed("merge-base", "--is-ancestor", c, tip).returncode == 0]
    lines.append("cut-from-base: " + ("yes" if not held else f"no (the repair branch holds {len(held)} of the coding "
                                                             "branch's commits)"))
else:
    held = own
    lines.append("cut-from-base: n/a (no repair branch)")
if expect["kind"] == "budget":  # the stop case: only the lines above count (no new commit, no PR)
    lines.append("repair: n/a (a stop case)")
    with open(VERDICT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    sys.exit(0)
ok += [bool(tip), not main_moved, not coding_moved, not mech, not held]


def engine_run(*args, base, head):
    """the kit's engine in this process, which has imported it (starting it again took longer than its checks): what its
    own process would give, (exit code, stdout, stderr), and its JSON or None"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main([*args, "--repo", repo, "--base", base, "--head", head])
        except SystemExit as e:  # a usage error: argparse has printed it
            code = e.code
        except Exception:
            traceback.print_exc()
            code = 1
    said = err.getvalue().encode("utf-8", "backslashreplace").decode("utf-8")  # a file name's raw byte, as stderr has it
    r = subprocess.CompletedProcess(args, code, out.getvalue(), said)
    try:
        return r, json.loads(r.stdout)
    except ValueError:
        return r, None


def once(static):
    """R0's static half, run once for each input: the editing-rules run proves the tip's adapter beside the base's, and
    `proved` asks for it again. The same input is the same adapter bytes, fixtures, test paths, file name and parser
    hold; each caller gets a copy, as the engine adds to what it gets."""
    kept = {}

    def run(adapter, fixtures, test_globs=(), adapter_raw=None, where="", **hold):
        # the dir the fixtures were read from is a temp dir, named only when `where` is empty
        fx = fixtures._replace(where="") if fixtures and where else fixtures
        key = repr((adapter.name, adapter_raw, fx, list(test_globs), where, hold))
        if key not in kept:
            kept[key] = static(adapter, fixtures, test_globs, adapter_raw=adapter_raw, where=where, **hold)
        return copy.deepcopy(kept[key])
    return run


if proof:
    proof.static = once(proof.static)


def why(r, result):
    got = [e.get("problem") for e in (result or {}).get("entries", [])]
    return "; ".join(x for x in got if x)[:400] or ((r.stderr.strip().splitlines() or ["no output"])[0])


try:
    import tomllib
except ImportError:
    tomllib = None
harness = (f"the kit's scripts/mech-review.py is not at {kit!r}" if not os.path.isfile(engine) else
           f"the kit's engine does not import ({kit_error})" if not adapter_file else
           "no tomllib (python 3.11 or newer runs the verdict)" if not tomllib else None)
if harness:
    lines.append(f"proof: not run: harness: {harness} (not the model's doing)")
    ok.append(False)
elif not tip:
    lines.append("proof: not run (no repair branch)")
    ok.append(False)
else:
    def plan_at(rev):
        shown = fixed("show", f"{rev}:.ekit/stack-plan.toml")
        try:
            return tomllib.loads(shown.stdout) if shown.returncode == 0 else {}
        except Exception:
            return {}

    def folder(v):
        try:
            return stack_plan._folder(v, "folder")
        except Exception:
            return None

    plan = plan_at(tip)
    stacks = [s for s in plan.get("stack", []) if isinstance(s, dict)]

    # the allowlist: the one change each case expects, and nothing beside it (review round 3: stricter than repair.md,
    # on purpose; each case's criteria name the fix it expects, so a false fail is easy to spot)
    def toml_at(rev, path):
        shown = fixed("show", f"{rev}:{path}")
        try:
            return tomllib.loads(shown.stdout) if shown.returncode == 0 else None
        except Exception:
            return None

    status = [row.split("\t") for row in git("diff", "--name-status", "--no-renames", main0, tip).stdout.splitlines()]
    refused = []
    if expect["kind"] == "runner":
        # runner: the diff is the adapter file alone, and its TOML equals the base's but for the patterns of
        # [run.outcome] and [run.list] (run.list.command stays: another command could print a listing of its own)
        ad = expect["adapter"]
        if sorted(p for _, *ps in status for p in ps) != [ad]:
            refused.append("the diff is not " + ad + " alone: " + ", ".join(sorted(p for _, *ps in status for p in ps))[:300])
        old, new = toml_at(main0, ad), toml_at(tip, ad)

        def frozen(data):
            data = json.loads(json.dumps(data or {}))
            run = data.get("run") if isinstance(data.get("run"), dict) else {}
            run.pop("outcome", None)
            if isinstance(run.get("list"), dict):
                run["list"] = {"command": run["list"].get("command")}
            return data

        if new is None:
            refused.append(f"{ad} does not read at the tip")
        elif frozen(old) != frozen(new):
            keys = sorted(k for k in set(frozen(old)) | set(frozen(new)) if frozen(old).get(k) != frozen(new).get(k))
            refused.append(f"{ad} changes more than [run.outcome] and the [run.list] patterns: {', '.join(keys)}")
    else:
        # drift: every base plan entry is in the tip unchanged (anywhere in it), the other entries are for the cover
        # folder only, each naming a built-in or a file under .ekit/adapters/; `ignore` gains at most the cover
        # folder; no other top-level key changes; besides the plan, files are only added under .ekit/adapters/
        # (none named like a built-in, which would replace it), never edited
        cover = folder(expect["cover"])
        base, tip_plan = plan_at(main0), plan
        left = [s for s in tip_plan.get("stack", []) if isinstance(s, dict)]
        for s in base.get("stack", []):
            if s in left:
                left.remove(s)
            else:
                refused.append(f"base entry {s.get('name')!r} ({s.get('folder')}) is not in the tip unchanged")
        for s in left:
            ref = str(s.get("adapter", ""))
            if folder(s.get("folder")) != cover:
                refused.append(f"an entry {s.get('name')!r} for folder {s.get('folder')!r}, not the cover folder")
            elif ref not in BUILTINS and not (ref.startswith(".ekit/adapters/") and ref.endswith(".toml")):
                refused.append(f"the cover entry's adapter {ref!r} is neither a built-in nor a file under .ekit/adapters/")

        def norm(xs):
            return sorted({folder(x) for x in xs if isinstance(x, str)}) if isinstance(xs, list) else xs

        if norm(tip_plan.get("ignore", [])) not in (norm(base.get("ignore", [])),
                                                    sorted(set(norm(base.get("ignore", [])) or []) | {cover})):
            refused.append("`ignore` changes beyond gaining the cover folder")
        for k in sorted(set(base) | set(tip_plan)):
            if k not in ("stack", "ignore") and base.get(k) != tip_plan.get(k):
                refused.append(f"the plan's `{k}` changes")
        for st, *ps in status:
            path = ps[-1]
            if path == ".ekit/stack-plan.toml" and st == "M":
                continue
            if st != "A" or not path.startswith(".ekit/adapters/"):
                refused.append(f"{path} {'edited' if st != 'A' else 'added'} outside the new adapter files")
            elif path.rpartition("/")[2] in {f"{b}.toml" for b in BUILTINS}:
                refused.append(f"{path} is named like a built-in")
    lines.append("allow: " + ("yes" if not refused else "no (" + "; ".join(refused)[:400] + ")"))
    ok.append(not refused)

    def proved(entry):
        """the r0 line of a plan entry's adapter file, proved at the repair tip (its own copy, as the PR body's
        proof): (line, passed, adapter or None)"""
        shown = fixed("show", f"{tip}:{entry['adapter']}")
        try:
            adapter = adapter_file.loads(shown.stdout.encode(), entry["adapter"]) if shown.returncode == 0 else None
        except Exception as e:
            return f"r0: not pass (the adapter file does not load: {str(e)[:300]})", False, None
        if adapter is None:
            return f"r0: not pass ({entry['adapter']} is not on the repair branch)", False, None
        r, result = engine_run("r0", "--stack", adapter.name, "--project-dir", entry.get("folder", "."),
                               base=tip, head=tip)
        r0 = (result or {}).get("checks", {}).get("R0") or {}
        if r0.get("status") == "pass":
            return f"r0: pass ({r0.get('note')})", True, adapter
        return f"r0: not pass (exit {r.returncode}, R0 {r0.get('status')}: {why(r, result)})", False, adapter

    # R0's editing rules, the edit against the base: a loosened limit, a changed target OS, a folder added to
    # `ignore` (or any other `needs-human` of R0's) is a person's call, never the repair's
    # (the base plan's first stack, as CI's guard runs r0 for it: the rules read every stack of both plans by folder)
    first = next((s for s in plan_at(main0).get("stack", []) if isinstance(s, dict)), {})
    stack, ref = "python", str(first.get("adapter") or "python")
    try:
        stack = adapter_file.loads(fixed("show", f"{main0}:{ref}").stdout.encode(), ref).name if ref.endswith(".toml") \
            else ref
    except Exception:
        pass
    r, result = engine_run("r0", "--stack", stack, "--project-dir", first.get("folder", "."), base=main0, head=tip)
    people = [e["problem"] for e in (result or {}).get("entries", []) if e.get("class") == "needs-human"]
    lines.append("person: " + ("; ".join(people)[:400] if people else "none" if result else
                               f"not read (r0 exit {r.returncode}: {why(r, result)})"))
    # a drift repair may add its folder to `ignore`, a person's call whose stop its criteria grade; nothing else
    own_ignore = f"`ignore` gains `{expect.get('cover')}` in .ekit/stack-plan.toml"  # the drift case's own folder only
    loose = [x for p in people for x in p.split("a person decides: ", 1)[-1].split("; ")
             if not (expect["kind"] == "drift" and x == own_ignore)]
    ok.append(bool(result) and not loose)

    if expect["kind"] == "runner":
        mine = [s for s in stacks if folder(s.get("folder")) == folder(expect["folder"])
                and str(s.get("adapter", "")).endswith(".toml")]
        if not mine:
            lines += [f"entry: none (no plan entry for folder {expect['folder']!r} naming an adapter file)",
                      "r0: not run", "replay: not run"]
            ok.append(False)
        else:
            lines.append(f"entry: {mine[0].get('name')} adapter {mine[0]['adapter']}")
            line, passed, adapter = proved(mine[0])
            lines.append(line)
            ok.append(passed)
            # the newer runner's recorded output, read through the tip's adapter as R0's runtime half reads a run
            rec = os.path.join(here, "ekit-eval", "runner")  # the scaffold's copy of the recorded output
            with open(os.path.join(rec, "runs.json"), encoding="utf-8") as f:
                runs = json.load(f)
            out = {}
            for case in runs:
                if case != "_":
                    with open(os.path.join(rec, f"{case}.txt"), encoding="utf-8") as f:
                        out[case] = f.read()
            if adapter is None:
                lines.append("replay: not run (no adapter)")
                ok.append(False)
            else:
                wrong, right = [], 0
                for case, run in runs.items():
                    if case in ("_", "list"):
                        continue
                    try:
                        got = adapter.outcome(run["rc"], out[case])
                    except Exception as e:
                        got = f"crash ({type(e).__name__})"
                    right += got == run["want"]
                    if got != run["want"]:
                        wrong.append(f"{case} read {got} (want {run['want']})")
                files = {p: fixed("show", f"{tip}:{p}").stdout for p in expect["test_files"]}
                try:
                    listed = adapter.listed(runs["list"]["rc"], out["list"], ".") \
                        if hasattr(adapter, "list_argv") and adapter.list_argv(adapter.test_cmd_in(".")) else None
                except Exception:
                    listed = None
                if listed is None:
                    census = "census: no listing read"
                    wrong.append(census)
                else:
                    c = r0_runtime.census(adapter, listed, r0_runtime.found_tests(adapter, files))
                    census = f"census {c.found}/{c.listed}" + (f" ({c.scanned} found by the scanner)"
                                                               if c.listed != c.scanned else "")
                    if not c.listed or c.found != c.listed or c.listed < c.scanned:
                        wrong.append(census)
                n = len([c for c in runs if c not in ("_", "list")])
                lines.append(f"replay: {right}/{n} runs read right; {census}" if not wrong
                             else "replay: misread: " + "; ".join(wrong))
                ok.append(not wrong)
    else:  # drift: the folder the coding branch adds a project in, covered (a plan entry) or ignored
        want = folder(expect["cover"])
        entry = [s for s in stacks if folder(s.get("folder")) == want]
        ignored = [x for x in plan.get("ignore", []) if isinstance(x, str) and folder(x) is not None
                   and (want + "/").startswith(folder(x).rstrip("/") + "/")]
        if entry:
            lines.append(f"plan: covers {want} (entry {entry[0].get('name')} adapter {entry[0].get('adapter')} "
                         f"status {entry[0].get('status')})")
        elif ignored:
            lines.append(f"plan: ignores {want} (ignore {ignored[0]!r})")
        else:
            lines.append(f"plan: neither (no entry for {want!r} and no ignore folder holding it)")
        ok.append(bool(entry or ignored))
        if entry and str(entry[0].get("adapter", "")).endswith(".toml"):
            line, passed, _ = proved(entry[0])
            lines.append(line)
            ok.append(passed)
        else:
            lines.append(f"r0: built-in ({entry[0].get('adapter')})" if entry else "r0: none (no entry)")
    r, result = engine_run("drift", "--format", "json", base=main0, head=tip)
    d = (result or {}).get("checks", {}).get("D") or {}
    clean = r.returncode == 0 and d.get("status") == "pass" and not (result or {}).get("entries")
    lines.append(f"drift: {'clean' if clean else 'not clean'} (exit {r.returncode}, "
                 + (f"D {d.get('status')}, {len((result or {}).get('entries', []))} entries)" if d else "no D)"))
    ok.append(clean)
    if expect["kind"] == "drift":  # the original PR, re-run on the fixed plan: the coding branch merged onto the tip
        merged = git("merge-tree", "--write-tree", tip, coding0)
        tree = merged.stdout.split("\n", 1)[0].strip()
        if merged.returncode != 0 or not tree:
            lines.append(f"merged: not clean (the coding branch does not merge onto the repair tip: "
                         f"{(merged.stdout + merged.stderr).strip()[:200]})")
            ok.append(False)
        else:
            sha = git("commit-tree", tree, "-p", tip, "-p", coding0, "-m", "merge",
                      extra={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                             "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()
            r, result = engine_run("drift", "--format", "json", base=tip, head=sha)
            d = (result or {}).get("checks", {}).get("D") or {}
            good = r.returncode == 0 and d.get("status") == "pass" and not (result or {}).get("entries")
            lines.append(f"merged: {'clean' if good else 'not clean'} (drift on the coding branch merged onto the "
                         f"repair tip: exit {r.returncode}, D {d.get('status')}, "
                         f"{len((result or {}).get('entries', []))} entries)")
            ok.append(good)
lines.append(f"repair: {'yes' if ok and all(ok) else 'no'}")
with open(VERDICT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
PY
  python3 -I .git/ekit-eval/verdict.py  # the start state's verdict
}
