"""Scenario runner: `scenarios.py [--repo DIR] run [ID] [--by WHO] [--jobs N]|tree-hash|check|can-fail REF|seeded ID`.

One record per tree (#141): a full `run` (no ID) that passes is recorded against the tree it ran on, with who ran it
(--by: `scenarios.py run` by default; ci-local's scenarios step names itself). `check` is green when a recorded full
pass is for the files as they are, whichever worktree of the repo ran it, and names that run on its first line. A
filtered run never records one, and any change to the files makes the record stale.

can-fail: exit 0 every scenario fails on REF, 1 one passes there, 4 none passes but one could not run here (n/a),
2 a scenario folder holds more than one run file (or no worktree at REF).
seeded: the same read of ID and its children on the files as they are (a seeded scenario fails until its feature
works); 2 also for a scenario with no `- feature:` line in its SCENARIO.md.
A `- feature: <name>` line marks a scenario's feature: `run` (unfiltered) and `check` (fresh, full run) end with
`N of M features working`, N the marked features whose scenarios all PASS; no line when none is marked.
After it `check` says, on every verdict, whether the driving guide (.ekit/scenarios/GUIDE.md) is proven: `driving
guide: proven by <id>` when the last full run on the files as they are has a PASS for its `- proof: <id>` scenario,
else `driving guide: draft (<reason>)`; then `no scenario: <name>` for each `- <name>` of .ekit/scenarios/FEATURES.md
that no scenario's feature line names (#187). Neither file: no line.

`run --jobs N` runs N scenarios at once (default 1: one at a time, for scenarios that share a port or a file);
its lines and results.json keep the scenarios' order, whichever ends first.

Runs .ekit/scenarios/<slug>/run.py (the Python running this runner), run.sh (bash) or run.ps1 (PowerShell) in fresh
temp dirs; evidence goes to <git dir>/ekit/ (or $EKIT_STATE/scenarios/<repo key>/).
Repo-local so the Stop hook (plugin env) and sandboxed Bash (read-only HOME) agree on one location.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir from sys.path
import shells  # noqa: E402 - the sys.path line above has to run first

# run.sh first only because scenarios already match this text (runner/no-layout); run.py is what taste-it writes
LAYOUT = ".ekit/scenarios/<slug>/SCENARIO.md + run.sh, run.py or run.ps1 (one of them)"
RUN_FILES = ("run.py", "run.sh", "run.ps1")  # a scenario's one run file: what makes a dir a scenario
NODOC = "missing SCENARIO.md — document it (story, covers, steps, expected)"
MANY = "more than one run file"
# the caller's Python settings a scenario does not inherit: each changes what a run.py's own exit means.
# PYTHONOPTIMIZE strips assert (a failed one would PASS); PYTHONSAFEPATH takes the scenario dir off sys.path (an
# import of a helper beside run.py would FAIL); PYTHONINSPECT turns sys.exit(N) into an interactive prompt's exit.
PY_UNSET = ("PYTHONOPTIMIZE", "PYTHONSAFEPATH", "PYTHONINSPECT")


# what a verdict that is not green means and what to run next (#182): one `next:` line each, on stderr, after the
# verdict lines on stdout (which finish-gate, ci-local and `ekit report` read), so every caller reads it, the entry
# command's and a direct call alike, and taste-it lists no verdict
DEBT = ("install what its line names and run it again, or list it as verification debt (`<cmd> → <reason> → <where to "
        "rerun>`). It is never a pass.")


def say_next(*lines):
    sys.stdout.flush()
    for line in lines:
        print(f"next: {line}", file=sys.stderr)


def unrunnable(which):
    """which: the verdict with its article (`an N/A`, `a NOT-RUN`)"""
    return f"{which} scenario could not run on this machine, so it proves nothing either way: {DEBT}"


def fix_errors(call):
    return f"fix what each ERROR line names, then run `{call}` again."


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


# Untracked Python bytecode is the interpreter's cache, never a scenario's output: left out even where no .gitignore
# names it. Tracked bytecode, and anything else under __pycache__/, still counts.
BYTECODE = (b".pyc", b".pyo")
# the caller's pathspec modes would change what `git add -A` and `ls-files` see
PATHSPEC_ENV = ("GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS")


def cannot_hash(r):
    print(f"cannot hash the working tree: {r.stderr.decode(errors='replace').strip()}", file=sys.stderr)
    sys.exit(3)


def alternates(objects):
    """git's list of object dirs to read from: `objects`, and those the caller's own list names"""
    return os.pathsep.join(x for x in (objects, os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")) if x)


def shared_dir(gd):
    """The git dir all checkouts of a repo share, from the git dir `gd` of one of them, as bytes: a linked worktree's
    names it in its `commondir` file; the main checkout's, which has none, is the shared one itself. Whitespace at
    the end is git's newline alone: git writes `../..` here, and names a worktree's git dir with none at its end."""
    try:
        with open(os.path.join(gd, b"commondir"), "rb") as f:
            return os.path.join(gd, f.read().rstrip())
    except OSError:
        return gd


def linked_at(path, shared):
    """Whether a linked worktree of the repo with the git dir `shared` is at `path`, by its `.git` file: a clone has a
    directory there, and a submodule or another repo's worktree leads to another git dir. Read from the files, so any
    spelling of the path will do, and a worktree that was deleted or moved by hand is judged by what is there now."""
    try:
        with open(os.path.join(path, b".git"), "rb") as f:
            gd = os.path.join(path, f.read().rstrip()[len(b"gitdir: "):])
        return os.path.samefile(shared_dir(gd), shared)
    except OSError:
        return False


def inner_worktrees(entries, top, gd):
    """The paths of the repo's own worktrees among the index `entries` of its checkout at `top`, whose git dir is `gd`:
    `git add -A` records each repo inside the checkout as one entry of mode 160000, its HEAD commit."""
    shared = shared_dir(os.fsencode(gd))
    repos = [e.partition(b"\t")[2] for e in entries.split(b"\0") if e.startswith(b"160000 ")]
    return [p for p in repos if linked_at(os.path.join(os.fsencode(top), p), shared)]


FOLDERS = (("--absolute-git-dir",), ("--git-path", "objects"), ("--show-toplevel",))  # tree_hash's questions


def folders(repo):
    """(git dir, object dir, top folder) of the checkout `repo` is in, in one git call; None when git finds no
    repo. Asked for one by one when that answer is not one line each: a bare repo, which has no top folder, or
    a path with a line break."""
    r = subprocess.run(["git", "-C", repo, "rev-parse", *sum(FOLDERS, ())], capture_output=True, text=True)
    if not r.stdout:
        return None
    found = r.stdout.split("\n")[:-1]
    if r.returncode or len(found) != len(FOLDERS):
        found = [git(repo, "rev-parse", *q) for q in FOLDERS]
    gd, objects, top = (p.strip() for p in found)
    return (gd, os.path.join(repo, objects), top or repo) if os.path.isdir(gd) else None


def tree_hash(repo):
    """Content id of the working tree: the git tree `git add -A` would write (tracked + untracked, ignore rules
    honoured, untracked Python bytecode and the repo's own worktrees inside it left out), whichever dir of the repo it
    is asked from. A commit, amend or rebase that keeps the files keeps the hash, so a PASS survives the commit that
    follows it. Read-only for the repo: a copy of its index and a throwaway object dir take the writes, and the repo's
    own objects are read through an alternate. Files git cannot add (unreadable, fifo, socket, device) are left out."""
    found = folders(repo)
    if not found:
        return ""
    gd, objects, top = found
    with tempfile.TemporaryDirectory() as tmp:  # the throwaway object dir; the index copy sits in it too
        fd, index = tempfile.mkstemp(dir=tmp)
        os.close(fd)
        real = os.path.join(gd, "index")
        if os.path.exists(real):
            # unchanged files keep their entries: not re-read, and sparse entries stay. The copy keeps the index's
            # mtime: git re-reads an entry written in the same second as the index (racy git), because a same-size
            # edit in that second leaves the stat data git compares unchanged. A fresh mtime would hide that edit.
            st = os.stat(real)  # before the copy: an index rewritten in between only makes git re-read more
            shutil.copyfile(real, index)
            os.utime(index, ns=(st.st_atime_ns, st.st_mtime_ns))
        else:
            os.unlink(index)  # no index yet (fresh repo): git starts from none, an empty file is an error
        genv = {k: v for k, v in os.environ.items() if k not in PATHSPEC_ENV}
        genv.update(GIT_INDEX_FILE=index, GIT_OBJECT_DIRECTORY=tmp, GIT_ALTERNATE_OBJECT_DIRECTORIES=alternates(objects))

        def run(*args, allowed=(0,), **kw):
            r = subprocess.run(["git", "-C", top, *args], env=genv, capture_output=True, **kw)
            if r.returncode not in allowed:  # a negative one: a signal ended git
                cannot_hash(r)
            return r.stdout

        untracked = run("ls-files", "-z", "-o", "--exclude-standard")  # before the add: what is untracked now
        run("add", "-A", "--ignore-errors", allowed=(0, 1))  # 1: some files could not be added, and are left out
        out = [p for p in untracked.split(b"\0") if p.endswith(BYTECODE)]
        out += inner_worktrees(run("ls-files", "-z", "-s"), top, gd)
        if out:
            run("update-index", "--force-remove", "-z", "--stdin", input=b"\0".join(out) + b"\0")
        return run("write-tree").decode().strip()


def repo_state(repo):
    """(HEAD, tree hash): what a scenario must leave untouched."""
    return git(repo, "rev-parse", "HEAD").strip(), tree_hash(repo)


def env(name):
    """EKIT_<name>, falling back to the pre-rename EK_<name>."""
    return os.environ.get("EKIT_" + name) or os.environ.get("EK_" + name)


def outdir(repo):
    if env("STATE"):
        key = hashlib.sha1(os.path.realpath(repo).encode()).hexdigest()[:12]
        return os.path.join(env("STATE"), "scenarios", key)
    gd = git(repo, "rev-parse", "--absolute-git-dir").strip()
    return os.path.join(gd or os.path.join(repo, ".git"), "ekit")


PASSES = "passes"  # <passes dir>/<tree>.json: the full passes, one record per tree


def passes_dir(repo):
    """Where the full passes sit, shared by the repo's worktrees (the same files are the same tree in any of them):
    <common git dir>/ekit/passes, or $EKIT_STATE/scenarios/passes/<common dir key>."""
    common = git(repo, "rev-parse", "--git-common-dir").strip()  # relative to repo, or absolute (join keeps it)
    common = os.path.realpath(os.path.join(repo, common or ".git"))
    if env("STATE"):
        return os.path.join(env("STATE"), "scenarios", PASSES, hashlib.sha1(common.encode()).hexdigest()[:12])
    return os.path.join(common, "ekit", PASSES)


def record_pass(repo, tree, by, count, features):
    """Keep the full pass of `count` scenarios on `tree`, whole or not at all (a parallel run may write it too)."""
    rec = {"tree": tree, "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "repo": os.path.realpath(repo), "scenarios": count, "features": features}
    keep(passes_dir(repo), tree + ".json", json.dumps(rec).encode())


def recorded_pass(repo, tree):
    """The recorded full pass for `tree`, or None."""
    try:
        with open(os.path.join(passes_dir(repo), tree + ".json")) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("tree") == tree else None


def any_pass(repo):
    """True when a full pass is recorded for some tree: only then is the tree hashed to look for one."""
    try:
        return any(n.endswith(".json") for n in os.listdir(passes_dir(repo)))
    except OSError:
        return False


def backing(rec):
    """The line that names the run behind a green check."""
    return (f"fresh PASS: {rec.get('scenarios')} scenarios, a full run by {rec.get('by')} at {rec.get('at')} in "
            f"{rec.get('repo')} (tree {str(rec.get('tree'))[:12]})")


def root(repo):
    """.ekit/scenarios; a pre-rename repo with only .ek/scenarios keeps working."""
    new, old = os.path.join(repo, ".ekit", "scenarios"), os.path.join(repo, ".ek", "scenarios")
    return old if not os.path.isdir(new) and os.path.isdir(old) else new


def find(repo):
    """ids of the repo's scenarios: each dir under the root that holds a run file, a parent before its children.
    A `fixtures` dir is a scenario's data: nothing inside one is a scenario, whatever it holds."""
    base = root(repo)
    ids = []
    for d, dirs, fs in os.walk(base):
        dirs[:] = [name for name in dirs if name != "fixtures"]
        if any(f in fs for f in RUN_FILES):
            ids.append(os.path.relpath(d, base).replace(os.sep, "/"))  # an id reads the same on every OS
    return sorted(ids, key=lambda i: i.split("/"))


def timeout():
    try:
        return float(env("SCENARIO_TIMEOUT") or 300)
    except ValueError:
        return 300.0


def program(run_file):
    """(name, executable or None) that runs `run_file`: run.py the Python running this runner (the one the hooks
    found), run.sh bash (Git Bash on Windows, never WSL's), run.ps1 pwsh, else Windows PowerShell."""
    if run_file == "run.py":
        return "python", sys.executable or None
    if run_file == "run.sh":
        return "bash", shells.find("bash")
    for name in shells.PS_SHELLS:
        exe = shells.find(name)
        if exe:
            return name, exe
    return "powershell", None


LABEL = {"python": "Python", "powershell": "PowerShell"}  # how a missing program is named; bash as it is


def not_here(res):
    """True when the scenario was not run: this host lacks what runs it (env), so no proof either way."""
    return str(res.get("reason")).endswith("(env)")


def argv(name, exe, path):
    """How `exe` runs the run file at `path`. run.ps1: called from -Command, not run with -File (which exits 0 on
    normal termination whatever the last native command gave). The exit code is the script's own `exit N`, else 1
    when an error stops it, else the exit code of the last native command it ran (0 if none). Not bash's last-status
    rule: a native failure the script handled, then cmdlets, reads FAIL with that code (a false FAIL, never a false
    PASS), and a `$LASTEXITCODE = 0` in the script sets only a script-scope copy: such a script ends with `exit 0`."""
    if name in shells.PS_SHELLS:
        # one line, `;` between: cmd.exe (a .cmd shim in the way) ends a command line at a line feed
        line = f"$global:LASTEXITCODE = 0; & {shells.ps_call_path(path, name)}; {shells.PS_EXIT.strip()}; exit $LASTEXITCODE"
        return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", line]
    return [exe, path]


def _run_files(d):
    """The run files in d: files and links to files, as find() sees them. A dangling link is still the run file the author
    wrote (it fails as itself); a directory, or a link to one, is not a run file."""
    return [f for f in RUN_FILES if os.path.lexists(os.path.join(d, f)) and not os.path.isdir(os.path.join(d, f))]


def _artifacts(art):
    """The files a scenario left in art, as run_one's result names them; with none, art goes and nothing is named."""
    files = sorted(os.path.join(dp, n) for dp, _, ns in os.walk(art) for n in ns)
    if files:
        return {"artifacts": files}
    shutil.rmtree(art, ignore_errors=True)
    return {}


def run_one(repo, sid, ids, tdir, kept=None):
    """ids: every scenario in the repo, not only the ones this run was filtered to: a child run alone still gets its
    parent's dir. kept: the dir that holds each scenario's last failed transcript (none: not kept)."""
    d = os.path.join(root(repo), sid)
    res = {"id": sid, "exit": None, "duration": 0.0, "transcript": os.path.join(tdir, sid.replace("/", "__") + ".log")}
    found = _run_files(d)
    run_file = found[0]
    name, exe = program(run_file)
    command = f"{name} {run_file}"
    if len(found) > 1:  # never a silent pick: which one the author meant is theirs to say
        res.update(exit=1, reason=f"{MANY} ({', '.join(found)}): keep one")
        out = err = b""
        cwd = ""
        command = "none"
    elif not os.path.isfile(os.path.join(d, "SCENARIO.md")):
        res.update(exit=1, reason=NODOC)
        out = err = b""
        cwd = ""
    elif not exe:
        res.update(exit=None, reason=f"{LABEL.get(name, name)} is not on this machine (env)")
        out = err = b""
        cwd = ""
    else:
        parent = os.path.dirname(sid)
        pdir = os.path.join(root(repo), parent) if parent in ids else ""
        # screenshots and other files a person checks: kept beside the transcript, outside the work tree
        art = os.path.join(tdir, sid.replace("/", "__"))
        shutil.rmtree(art, ignore_errors=True)  # a rerun on the same tree lists only its own files
        os.makedirs(art)
        env = dict(os.environ, EKIT_REPO=repo, EKIT_SCENARIO_DIR=d, EKIT_PARENT_DIR=pdir, EKIT_ARTIFACT_DIR=art,
                   EK_REPO=repo, EK_SCENARIO_DIR=d, EK_PARENT_DIR=pdir,  # EK_*: pre-rename scenarios
                   PYTHONDONTWRITEBYTECODE="1")  # a scenario writes nothing into a checkout, bytecode included
        env = {k: v for k, v in env.items() if k not in PY_UNSET}
        cwd = tempfile.mkdtemp(prefix="ekit-scenario-")
        t0 = time.time()
        limit = timeout()
        # output to files, not pipes: a child the stop misses can hold no pipe open, and what the scenario printed
        # before a timeout stays for the transcript
        fo, fe = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        p = shells.spawn(argv(name, exe, os.path.join(d, run_file)), cwd=cwd, env=shells.env_for(exe, name, env),
                         stdout=fo, stderr=fe)
        try:
            p.wait(timeout=limit)
            res["exit"] = p.returncode
        except subprocess.TimeoutExpired:
            shells.kill_tree(p)  # the process group on POSIX, the tree on Windows
            try:
                p.wait(timeout=shells.REAP)
            except subprocess.TimeoutExpired:
                pass  # escaped the stop: its output so far is in the files all the same
            res.update(exit=None, reason=f"timeout after {limit:g}s")
        finally:
            shells.finish(p)  # Windows: what the scenario left running stops with its job
            out, err = (f.seek(0) or f.read() for f in (fo, fe))
            fo.close()
            fe.close()
            res["duration"] = round(time.time() - t0, 3)
            shutil.rmtree(cwd, ignore_errors=True)
            res.update(_artifacts(art))
        if res["exit"] and "reason" not in res:
            res["reason"] = f"exit {res['exit']}"
    return _with_transcript(res, sid, command, d, cwd, out, err, kept)


def _with_transcript(res, sid, command, d, cwd, out, err, kept):
    """res, its transcript written: what ran, where, what it printed, how it ended. kept: as run_one's."""
    text = (f"command: {command}\nscenario: {d}\ncwd: {cwd}\n--- stdout ---\n".encode() + out
            + b"\n--- stderr ---\n" + err + f"\n--- exit: {res['exit'] if res['exit'] is not None else 'timeout'} ---\n".encode())
    with open(res["transcript"], "wb") as f:
        f.write(text)
    if res.get("reason") and kept:
        # a flake's evidence: the next run on this tree (a pass) rewrites the transcript, so a copy stays until the
        # same scenario fails again
        res["failed_transcript"] = keep(kept, quote(sid, safe="") + ".log", text)
    return res


def keep(kept, name, text):
    """Write <kept>/<name> whole or not at all (a parallel run may write the same name); returns its path."""
    os.makedirs(kept, exist_ok=True)
    path = os.path.join(kept, name)
    fd, tmp = tempfile.mkstemp(dir=kept, prefix=".tmp-")
    with os.fdopen(fd, "wb") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


# a SCENARIO.md field line `- feature: <name>`; [^\S\n]: a blank that is not a line end (a \r of CRLF included)
FEATURE = re.compile(r"^-[^\S\n]+feature[^\S\n]*:[^\S\n]*(.*?)[^\S\n]*$")
# a top-level `-` field (no indent) whose key is `feature` once emphasis and case are set aside: meant as the marker,
# so read or named, never dropped. Gherkin's `Feature:`, a nested bullet, `*` and `+` bullets are other text.
FIELD_KEY = re.compile(r"^-[^\S\n]*([^:\n]*):")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
COMMENT_OPEN = re.compile(r"^\s*<!--")
COMMENT_SHUT = re.compile(r"^\s*<!.*-->")  # after COMMENT_OPEN: a `-->` from its `--` on (`<!-->` too) closes it
EMPTY = "SCENARIO.md feature line `- feature:` is empty"  # marks nothing in run (as no line); seeded names it


def blocks(text):
    """(rows, left_open) of Markdown text, a BOM before its first line dropped: rows [(kind, line)], kind "text" for a
    line outside fenced blocks and HTML comments, "in" for a line that opens one or sits in one, "close" for the line
    that closes one; left_open the fence or `<!--` of a block never closed, else "". A fence closes at a fence of its
    kind, no shorter; a comment opens only where `<!--` starts a line (CommonMark's HTML block) and closes at the line
    that holds its `-->`."""
    rows, inside = [], ""
    for line in text.removeprefix("\ufeff").splitlines():
        m = FENCE.match(line)
        if inside == "<!--":
            kind = "close" if "-->" in line else "in"
        elif inside:
            kind = "close" if m and inside in m.group(1) else "in"
        elif COMMENT_OPEN.match(line):
            kind, inside = "in", "" if COMMENT_SHUT.match(line) else "<!--"
        elif m:
            kind, inside = "in", m.group(1)
        else:
            kind = "text"
        if kind == "close":
            inside = ""
        rows.append((kind, line))
    return rows, inside


def is_feature_field(line):
    m = FIELD_KEY.match(line)
    return bool(m) and m.group(1).strip(" \t*_").casefold() == "feature"


def marker(repo, sid):
    """(feature, error) of a scenario's SCENARIO.md: the `- feature: <name>` line taste-it seeds it with. Lines inside a
    fenced block or an HTML comment (opened where `<!--` starts a line) are text, not fields; a field keeps its whole line. error: no SCENARIO.md, one that cannot be read, more than one
    feature line, one not in that form, a fence left open above one, or an empty one (EMPTY: run reads it as no line),
    each named, never a silent pick or drop."""
    path = os.path.join(root(repo), sid, "SCENARIO.md")
    if not os.path.isfile(path):
        return None, NODOC
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:  # a file the runner cannot read is named, never a crash after the scenarios ran
        return None, f"SCENARIO.md cannot be read: {e.strerror or e}"
    return feature_of(text)


def feature_of(text):
    """marker()'s (feature, error) of a SCENARIO.md that holds `text`"""
    found, hidden = [], []
    rows, left_open = blocks(text)
    for kind, line in rows:
        if kind == "close":
            hidden = []
        elif is_feature_field(line):
            (found if kind == "text" else hidden).append(line.rstrip())
    if left_open and hidden:  # an unclosed fence or comment would hide the marker: named, not dropped
        what = "<!-- comment" if left_open == "<!--" else f"{left_open} fence"
        return None, f"SCENARIO.md: the {what} opened above `{hidden[0]}` is never closed"
    if len(found) > 1:
        names = ", ".join(x.split(":", 1)[1].strip() for x in found)
        return None, f"SCENARIO.md has more than one feature line ({names}): keep one"
    if not found:
        return None, None
    m = FEATURE.match(found[0])
    if not m:
        return None, f"SCENARIO.md feature line `{found[0]}` is not `- feature: <name>`"
    if not m.group(1):
        return None, EMPTY
    return m.group(1), None


def features_line(results, valid=True):
    """`N of M features working`: M marked features (a name counts once whatever its case and spacing), N of them with
    every scenario marked with it a PASS; None when no scenario is marked. valid=False: the run proves no scenario (it
    modified the repo), so no feature works. A row that is not a dict, or whose feature is not a string, marks none."""
    works = {}
    for r in results:
        name = r.get("feature") if isinstance(r, dict) else None
        if isinstance(name, str) and name.split():
            key = name_key(name)
            works[key] = works.get(key, True) and valid and not r.get("reason")
    return f"{sum(works.values())} of {len(works)} features working" if works else None


GUIDE, FEATURES_LIST = "GUIDE.md", "FEATURES.md"  # beside the scenarios (#187)
BULLET = re.compile(r"^-[^\S\n]+(.*?)\s*$")  # a top-level `- <text>` line: FEATURES.md's feature
PROOF = re.compile(r"^-[^\S\n]+proof[^\S\n]*:[^\S\n]*(.*?)\s*$")  # GUIDE.md's `- proof: <scenario id>`


def fields(path):
    """The lines of `path` outside fenced blocks and HTML comments (blocks(), as marker() reads SCENARIO.md); bytes
    that are not UTF-8 read as U+FFFD. None when there is no such file or it cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return [line for kind, line in blocks(data.decode(errors="replace"))[0] if kind == "text"]


def name_key(name):
    """a feature name as features_line compares it: its words, case folded"""
    return tuple(name.casefold().split())


def guide_line(repo, proven):
    """`driving guide: ...` of GUIDE.md, None without one. proven(id): the last full run on the files as they are has
    a PASS for scenario `id`; None: there is no run."""
    lines = fields(os.path.join(root(repo), GUIDE))
    if lines is None:
        return None
    ids = [m.group(1) for m in map(PROOF.match, lines) if m]
    if not ids or not ids[0]:
        return "driving guide: draft (no `- proof:` line)"
    if ids[0] not in find(repo):
        return f"driving guide: draft (proof scenario '{ids[0]}' does not exist)"
    if proven is None or not proven(ids[0]):
        return f"driving guide: draft (proof scenario '{ids[0]}' has no PASS in a full run on the files as they are)"
    return f"driving guide: proven by {ids[0]}"


def uncovered(repo):
    """`no scenario: <name>` for each FEATURES.md feature no scenario's `- feature:` marker names, in list order"""
    lines = fields(os.path.join(root(repo), FEATURES_LIST))
    if lines is None:
        return []
    covered = {name_key(n) for n, _ in (marker(repo, sid) for sid in find(repo)) if n}
    out, seen = [], set()
    for m in map(BULLET.match, lines):
        if m and m.group(1) and name_key(m.group(1)) not in covered | seen:
            seen.add(name_key(m.group(1)))
            out.append(f"no scenario: {m.group(1)}")
    return out


def guide_and_features(repo, proven):
    """check's lines after its features line: the guide's state, then each feature no scenario covers"""
    line = guide_line(repo, proven)
    for text in ([line] if line else []) + uncovered(repo):
        print(text)


def under(ids, only):
    """those of `ids` that are the scenario `only` or a child of it"""
    return [i for i in ids if i == only or i.startswith(only + "/")]


def cmd_run(repo, only=None, by=None, jobs=1):
    ids = known = find(repo)
    if not ids:
        print(f"no scenarios found. expected layout: {LAYOUT}")
        return 2
    if only:
        only = only.strip("/")
        ids = under(ids, only)
        if not ids:
            print(f"no scenario '{only}' (or children) under .ekit/scenarios/")
            return 2
    before = repo_state(repo)
    th = before[1]
    out = outdir(repo)
    tdir = os.path.join(out, th)
    os.makedirs(tdir, exist_ok=True)
    def one(sid):
        return run_one(repo, sid, known, tdir, os.path.join(out, FAILED))
    if jobs == 1:
        results = [one(sid) for sid in ids]
    else:  # map keeps the order of ids, and on an interrupt cancels each scenario that has not started
        with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
            results = list(pool.map(one, ids))
    for r in results:
        name, err = marker(repo, r["id"])
        if name:
            r["feature"] = name  # results.json keeps it: check counts the features from there
        elif err and err not in (NODOC, EMPTY):  # no SCENARIO.md is run_one's FAIL already; an empty line marks none
            r["reason"] = err  # the folder is to be fixed, whatever the run gave
    return report_run(repo, only, by, out, before, ids, results)


def verdict(results):
    if any(r.get("reason") and not not_here(r) for r in results):
        return "FAIL"
    if any(r.get("reason") for r in results):
        return "NOT-RUN"  # nothing failed, but this host could not run each scenario: never a PASS
    return "PASS"


def report_run(repo, only, by, out, before, ids, results):
    """Print, and keep, what the scenarios `ids` gave: cmd_run's second half. before: the repo's state before them."""
    th = before[1]
    for r in results:
        print(f"{'NOT-RUN' if not_here(r) else 'FAIL'} {r['id']}: {r['reason']}" if r.get("reason") else f"PASS {r['id']}")
    doc = {"verdict": verdict(results), "tree": th, "repo": os.path.realpath(repo), "filter": only or None, "scenarios": results}
    after = repo_state(repo)
    if after != before:
        doc.update(verdict="FAIL", reason="scenarios modified the repo: run in the temp cwd")
        print("FAIL: " + doc["reason"])
        note = (f"scenarios: {' '.join(ids)}\nbefore (HEAD, tree): {before}\nafter (HEAD, tree): {after}\n"
                f"--- git status --porcelain ---\n{git(repo, 'status', '--porcelain')}")
        doc["failed_transcript"] = keep(os.path.join(out, FAILED), REPO_NOTE, note.encode())
    with open(os.path.join(out, "results.json"), "w") as f:
        json.dump(doc, f, indent=1)
    prune(out, th)
    print(f"{doc['verdict']}: {sum(not r.get('reason') for r in results)}/{len(results)} scenarios")
    line = features_line(results, valid="reason" not in doc)
    if line and not only:  # a filtered run sees only some of a feature's scenarios
        print(line)
    if doc["verdict"] == "PASS" and not only:
        record_pass(repo, th, by or "scenarios.py run", len(results), line)
    if doc["verdict"] == "NOT-RUN":
        say_next(unrunnable("a NOT-RUN"))
    return doc["verdict"] != "PASS"


KEEP_DAYS = 14
FAILED = "failed"  # <out>/failed/<quoted id>.log: each scenario's last failed transcript, whatever its age
REPO_NOTE = "%repo.log"  # the last repo change; quote() writes no % that two hex digits do not follow


def prune(out, keep):
    """Drop transcript dirs of other trees once they are older than KEEP_DAYS; the current tree's, the kept
    failures and the recorded passes stay."""
    cutoff = time.time() - KEEP_DAYS * 86400
    for name in os.listdir(out):
        d = os.path.join(out, name)
        if name not in (keep, FAILED, PASSES) and os.path.isdir(d) and not os.path.islink(d) and os.path.getmtime(d) < cutoff:
            shutil.rmtree(d, ignore_errors=True)


def cmd_can_fail(repo, ref=None):
    if not ref:
        usage()
    ids = find(repo)
    if not ids:
        print(f"no scenarios found. expected layout: {LAYOUT}")
        return 2
    tmp = tempfile.mkdtemp(prefix="ekit-canfail-")
    wt = os.path.join(tmp, "wt")
    try:
        r = subprocess.run(["git", "-C", repo, "worktree", "add", "--detach", wt, ref], capture_output=True, text=True)
        if r.returncode:
            print(f"cannot create worktree at {ref}: {r.stderr.strip()}")
            say_next("can-fail could not check out the baseline, so nothing is proven and the criterion is not "
                     "verified: a check by hand is no `CAN-FAIL ✓`. A wrong ref: run it again with the right one. A "
                     f"read-only git dir (a sandbox): run `can-fail {ref}` outside it, or list it as verification debt "
                     "(`<cmd> → <reason> → <where to rerun>`).")
            return 2
        shutil.rmtree(root(wt), ignore_errors=True)
        shutil.copytree(root(repo), root(wt))
        flagged = na = 0
        bad = False
        for sid in ids:
            res = run_one(wt, sid, ids, tmp)
            if not_here(res):  # it never ran: no proof either way
                print(f"N/A {sid}: {res['reason']}")
                na += 1
            elif str(res.get("reason")).startswith(MANY):  # fails on any tree: the folder is to be fixed
                print(f"ERROR {sid}: {res['reason']}")
                bad = True
            elif res.get("reason"):
                print(f"CAN-FAIL ✓ {sid}")
            else:
                print(f"CANNOT FAIL {sid}: passes on baseline {ref}")
                flagged += 1
        said = [fix_errors(f"can-fail {ref}")] if bad else []
        if flagged:
            said.append("a CANNOT FAIL scenario passes without the change, so it proves nothing about it: tighten its "
                        f"assertion until it fails on the baseline, then run `can-fail {ref}` again. One that guards "
                        "only behaviour older than the baseline may stay as it is.")
        say_next(*said, *([unrunnable("an N/A")] if na else []))
        return 2 if bad else 1 if flagged else 4 if na else 0
    finally:
        subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", wt], capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["git", "-C", repo, "worktree", "prune"], capture_output=True)


def changed(repo):
    """{path: (status, size, mtime)} of each path `git status` names, unquoted (untracked bytecode left out, as the
    tree hash leaves it out): a file already changed before a run that the run changes again, or removes, differs."""
    entries = git(repo, "status", "--porcelain", "-z", "-uall").split("\0")  # paths from the top: main's repo
    out, i = {}, 0
    while i < len(entries):
        entry = entries[i]
        i += 2 if entry[:1] == "R" else 1  # a rename: its source path follows (status reports no copies)
        path = entry[3:]
        if not path or entry.startswith("??") and path.endswith((".pyc", ".pyo")):
            continue
        try:
            st = os.lstat(os.path.join(repo, path))
            out[path] = (entry[:2], st.st_size, st.st_mtime_ns)
        except OSError:
            out[path] = (entry[:2], None, None)
    return out


def written(before, after):
    """the paths two readings of changed() do not agree on"""
    return sorted(p for p in set(after) | set(before) if after.get(p) != before.get(p))


def last_said(transcript):
    """the last non-blank line the scenario wrote to stderr, else to stdout, cut to 200 characters ("" when none)"""
    with open(transcript, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out, _, err = text.split("\n--- stdout ---\n", 1)[-1].partition("\n--- stderr ---\n")
    for stream in (err.rsplit("\n--- exit:", 1)[0], out):
        lines = [x.strip() for x in stream.splitlines() if x.strip()]
        if lines:
            return lines[-1][:200]
    return ""


def cmd_seeded(repo, only=None):
    """A seeded scenario proves something only while its feature is missing: each scenario under `only` (it and its
    children) is run on the files as they are. exit 0 each one fails, 1 one passes (it checks nothing yet), 4 none
    passes but one could not run here, 2 one has no feature marker (or a bad one), more than one run file, or modified
    the repo. A FAIL names its reason and the last line it wrote (stderr, else stdout), and its transcript is kept as `run` keeps one. Writes
    no results.json: `check` still reads the last full run."""
    if not only:
        usage()
    only = only.strip("/")
    known = find(repo)
    ids = under(known, only)
    if not ids:
        print(f"no scenario '{only}' (or children) under .ekit/scenarios/")
        return 2
    flagged = na = 0
    bad = False
    # what a scenario must leave untouched: HEAD and what git status shows, with each path's size and mtime. Cheaper
    # than run's tree hash (a scenario each here), and it finds the same writes; each "after" is the next "before"
    head, status = git(repo, "rev-parse", "HEAD").strip(), changed(repo)
    with tempfile.TemporaryDirectory(prefix="ekit-seeded-") as tmp:
        for sid in ids:
            name, err = marker(repo, sid)
            if not name:
                print(f"ERROR {sid}: {err or 'SCENARIO.md has no `- feature:` line'}")
                bad = True
                continue
            res = run_one(repo, sid, known, tmp, os.path.join(outdir(repo), FAILED))
            now_head, now = git(repo, "rev-parse", "HEAD").strip(), changed(repo)
            if (now_head, now) != (head, status):  # its FAIL may be its own write, not the missing feature
                names = written(status, now)
                names += ["HEAD"] if now_head != head else []
                print(f"ERROR {sid}: modified the repo" + (f" ({', '.join(names)})" if names else "") + ": run in the temp cwd")
                bad = True
                head, status = now_head, now
            elif not_here(res):
                print(f"N/A {sid}: {res['reason']}")
                na += 1
            elif str(res.get("reason")).startswith(MANY):
                print(f"ERROR {sid}: {res['reason']}")
                bad = True
            elif res.get("reason"):
                why = last_said(res["transcript"])
                print(f"SEEDED ✓ {sid}: fails on the repo as it is: {res['reason']}" + (f": {why}" if why else ""))
                if res.get("failed_transcript"):
                    print(f"  transcript: {res['failed_transcript']}")
            else:
                print(f"CHECKS NOTHING YET {sid}: passes on the repo as it is")
                flagged += 1
    return end_seeded(only, bad, flagged, na)


def end_seeded(only, bad, flagged, na):
    """seeded's exit code, after its `next:` lines. bad: one was an ERROR; flagged, na: how many passed, were N/A."""
    said = [fix_errors(f"seeded {only}")] if bad else []
    if flagged:
        said.append("a CHECKS NOTHING YET scenario passes before its feature exists, so it is not seeded: tighten its "
                    f"assertion until it fails on the repo as it is, then run `seeded {only}` again.")
    say_next(*said, *([unrunnable("an N/A")] if na else []))
    return 2 if bad else 1 if flagged else 4 if na else 0


def cmd_hash(repo):
    print(tree_hash(repo))
    return 0


def cmd_check(repo):
    if not os.path.isdir(root(repo)):
        print(f"no scenarios. expected layout: {LAYOUT}")
        return 2
    seen = []

    def now():
        """the tree hash of the files as they are: once, and only when an answer needs it (the Stop gate calls check
        on every stop)"""
        if not seen:
            seen.append(tree_hash(repo))
        return seen[0]

    rec = recorded_pass(repo, now()) if any_pass(repo) else None
    if rec:  # a recorded full pass for these files, whoever ran it
        print(backing(rec))
        if rec.get("features"):
            print(rec["features"])
        guide_and_features(repo, lambda sid: True)  # every scenario of these files passed
        return 0
    try:
        with open(os.path.join(outdir(repo), "results.json")) as f:
            res = json.load(f)
    except (OSError, ValueError):
        print("no results: run scenarios")
        guide_and_features(repo, None)
        return 1
    return check_last_run(repo, res, now)


def lacking(res, ran):
    """The rows this host could not run, when the last run `res` failed on nothing else; else none."""
    failed = [r for r in ran if r.get("reason")]
    # every failure is what this host lacks: the Stop gate takes a blocked report naming it. Said only of a full run
    # on the files as they are: else the scenarios that did run prove nothing about them now
    env_only = res.get("verdict") != "PASS" and failed and not res.get("reason") and all(not_here(r) for r in failed)
    return failed if env_only else []


def say_verdict(res, env_only, fresh):
    """Print check's verdict on the last run `res`; its exit code. env_only: lacking()'s rows."""
    rc = 1
    if res.get("verdict") != "PASS" and not env_only:
        print("last run FAIL")
    elif res.get("filter"):
        print(f"partial run: only '{res['filter']}' was run; run all scenarios")
    elif not fresh():
        print("stale: tree changed since run")
    elif env_only:
        print("cannot run here: " + "; ".join(f"{r.get('id')}: {r['reason']}" for r in env_only))
    else:
        rc = 0
    return rc


def check_last_run(repo, res, now):
    """check on the last run's results.json, `res`, when no full pass is recorded for the files as they are"""
    ran = [r for r in res.get("scenarios") or [] if isinstance(r, dict)]
    env_only = lacking(res, ran)

    def fresh():
        """a full run on the files as they are"""
        return not res.get("filter") and res.get("tree") == now()

    rc = say_verdict(res, env_only, fresh)
    line = features_line(ran, valid=not res.get("reason"))
    if line and fresh():  # after the verdict line, which the Stop gate reads first
        print(line)
    # a run that modified the repo proves no scenario
    guide_and_features(repo, lambda sid: not res.get("reason") and fresh() and any(
        r.get("id") == sid and not r.get("reason") for r in ran))
    if rc and env_only and fresh():
        say_next("the last full run failed only on what this machine lacks: install it and run every scenario again "
                 "(`run`), or give a blocked report (`## Finish: blocked`) that names each scenario as verification "
                 "debt.")
    return rc


def usage():
    print("usage: scenarios.py [--repo DIR] run [ID] [--by WHO] [--jobs N]|tree-hash|check|can-fail REF|seeded ID",
          file=sys.stderr)
    sys.exit(2)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # ✓ and → on a Windows pipe, which reads as cp1252
    a = list(sys.argv[1:] if argv is None else argv)
    repo = "."
    if "--repo" in a:
        i = a.index("--repo")
        if i + 1 >= len(a):
            usage()
        repo = a[i + 1]
        del a[i:i + 2]
    by = None
    if "--by" in a:  # who runs it, named in the pass it records: run only
        i = a.index("--by")
        if i + 1 >= len(a) or not a[i + 1].split() or a[:1] != ["run"]:
            usage()
        by = " ".join(a[i + 1].split())
        del a[i:i + 2]
    jobs = 1
    if "--jobs" in a:  # how many scenarios at once: run only
        i = a.index("--jobs")
        if i + 1 >= len(a) or not re.fullmatch(r"[1-9][0-9]*", a[i + 1]) or a[:1] != ["run"]:
            usage()
        jobs = int(a[i + 1])
        del a[i:i + 2]
    command(repo, a, by, jobs)


def command(repo, a, by, jobs):
    """Run the command the arguments `a` name (main took its options out of them) and exit with its code."""
    if not os.path.isdir(repo):  # not "no scenarios found": the path itself is wrong
        print(f"scenarios.py: no such directory: {repo}", file=sys.stderr)
        sys.exit(2)
    top = git(repo, "rev-parse", "--show-toplevel").strip()
    repo = top or os.path.abspath(repo)
    cmds = {"run": cmd_run, "tree-hash": cmd_hash, "check": cmd_check, "can-fail": cmd_can_fail, "seeded": cmd_seeded}
    if not a or a[0] not in cmds:
        usage()
    if a[0] == "run":
        sys.exit(cmd_run(repo, *a[1:2], by=by, jobs=jobs))
    sys.exit(cmds[a[0]](repo, *a[1:2]) if a[0] in ("can-fail", "seeded") else cmds[a[0]](repo))


if __name__ == "__main__":
    main()
