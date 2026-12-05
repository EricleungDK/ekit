#!/bin/bash
# Structural test of the mech-review reusable workflow and ekit's self caller.
# Stdlib line-based parse (no PyYAML): top-level blocks, child keys, scalar values.
source "$(dirname "$0")/lib.sh"
python3 -I - "$ROOT" <<'PY'
import json
import os
import re
import sys
import tempfile

ROOT = sys.argv[1]
FAILS = 0


def check(name, cond, detail=""):
    global FAILS
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS += 1
        print(f"  FAIL {name}")
        if detail:
            print(f"       {detail}")


def read(rel):
    path = os.path.join(ROOT, rel)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return f.read().splitlines()


def indent(line):
    return len(line) - len(line.lstrip(" "))


def meaningful(line):
    s = line.strip()
    return bool(s) and not s.startswith("#")


def block(lines, key, at=None):
    """Raw lines under the first mapping key `key` (optionally at indent `at`). None if absent."""
    if lines is None:
        return None
    for n, line in enumerate(lines):
        if meaningful(line) and line.strip().startswith(key + ":") and (at is None or indent(line) == at):
            base = indent(line)
            out = []
            for later in lines[n + 1:]:
                if meaningful(later) and indent(later) <= base:
                    break
                out.append(later)
            return out
    return None


def child_lines(blk):
    lines = [l for l in (blk or []) if meaningful(l)]
    if not lines:
        return []
    base = min(indent(l) for l in lines)
    return [l for l in lines if indent(l) == base]


def child_keys(blk):
    return {l.strip().split(":")[0] for l in child_lines(blk) if not l.strip().startswith("-")}


def value(blk, key):
    for l in child_lines(blk):
        if l.strip().startswith(key + ":"):
            return l.strip()[len(key) + 1:].strip().strip("'\"")
    return None


def text(lines):
    return "\n".join(lines or [])


# ---- reusable workflow ----
RW = ".github/workflows/mech-review.yml"
W = read(RW)
check("reusable: file exists", W is not None, RW)
W = W or []

on = block(W, "on", 0) or []
check("reusable: on is workflow_call only", child_keys(on) == {"workflow_call"}, str(child_keys(on)))
wc = block(on, "workflow_call") or []
inputs = block(wc, "inputs") or []
want_inputs = {"stack", "test-paths", "protected-paths", "agent-branch-prefix", "mutation-budget", "extra-apt-packages",
               "project-dir", "setup-command", "mutant-timeout", "rust-toolchain", "max-mutants"}
check("reusable: exactly the 11 inputs", child_keys(inputs) == want_inputs, str(sorted(child_keys(inputs))))
check("reusable: max-mutants defaults to 40 (#26)", value(block(inputs, "max-mutants") or [], "default") == "40",
      str(block(inputs, "max-mutants")))
check("reusable: stack defaults to auto", value(block(inputs, "stack") or [], "default") == "auto")
check("reusable: mutant-timeout defaults to empty (auto: no --timeout, baseline unlimited)",
      value(block(inputs, "mutant-timeout") or [], "default") == "", str(block(inputs, "mutant-timeout")))
check("reusable: rust-toolchain defaults to stable", value(block(inputs, "rust-toolchain") or [], "default") == "stable",
      str(block(inputs, "rust-toolchain")))

perm = block(W, "permissions", 0) or []
perm_map = {k: value(perm, k) for k in child_keys(perm)}
check("reusable: top permissions exactly contents read + pull-requests write",
      perm_map == {"contents": "read", "pull-requests": "write"}, str(perm_map))
check("reusable: no pull_request_target", "pull_request_target" not in text(W))

jobs = block(W, "jobs", 0) or []
job_perm_lines = [n for n, l in enumerate(W) if re.match(r"\s+permissions:", l)]
red_has_perm = any(l.strip() == "permissions:" for l in (block(jobs, "red-first") or []))
mut_job = block(jobs, "mutants") or []
mut_has_perm = any(l.strip() == "permissions:" for l in mut_job)
base_has_perm = any(l.strip() == "permissions:" for l in (block(jobs, "baseline") or []))
guard_has_perm = any(l.strip() == "permissions:" for l in (block(jobs, "guard") or []))
# #109: guard runs PR-steered code (the parser install, #27) and gets its own contents: read block
check("reusable: job-level permissions only on guard, red-first, baseline and mutants (PR code jobs, #109; plan and "
      "report inherit top-level)",
      guard_has_perm and red_has_perm and mut_has_perm and base_has_perm and len(job_perm_lines) == 4,
      f"job-level permissions lines: {job_perm_lines}")
_gperm = block(block(jobs, "guard") or [], "permissions") or []
check("guard: job-level permissions exactly contents read (#109: it runs the PR-steered parser install)",
      {k: value(_gperm, k) for k in child_keys(_gperm)} == {"contents": "read"},
      str({k: value(_gperm, k) for k in child_keys(_gperm)}))
check("reusable: jobs are exactly stack + guard + red-first + report + plan + baseline + shards + mutants (#46, #17)",
      child_keys(jobs) == {"stack", "guard", "red-first", "report", "plan", "baseline", "shards", "mutants"},
      str(child_keys(jobs)))
guard = block(jobs, "guard") or []
red = block(jobs, "red-first") or []
report = block(jobs, "report") or []

needs = (value(report, "needs") or "").strip("[]")
check("reusable: report needs guard", "guard" in re.split(r"[\s,]+", needs), f"needs={needs!r}")
check("reusable: report needs red-first", "red-first" in re.split(r"[\s,]+", needs), f"needs={needs!r}")
check("reusable: report runs even if guard fails", "always()" in (value(report, "if") or ""),
      f"if={value(report, 'if')!r}")

gt = text(guard)
check("guard: checks out ekit at job.workflow_sha",
      re.search(r"ref:\s*\$\{\{\s*job\.workflow_sha\s*\}\}", gt) is not None)
check("guard: ekit repo from job.workflow_repository", "job.workflow_repository" in gt)
check("guard: no language toolchain (no setup-*, toolchain, cargo, rustup)",
      re.search(r"setup-|toolchain|cargo|rustup", gt) is None)
check("guard: runs mech-review.py r2", "mech-review.py" in gt and " r2" in gt)
check("guard: uploads the JSON artifact", "upload-artifact" in gt)
check("guard: artifact overwrites on re-run", re.search(r"overwrite:\s*true", gt) is not None)
check("report: downloads the JSON artifact", "download-artifact" in text(report))
check("report: posts via mech-comment.py", "mech-comment.py" in text(report))
check("report: downloads the guard, drift, red-first, baseline and mutants artifacts (#46, #56), and every stack's (#17)",
      text(report).count("download-artifact@v4") == 6 and "mech-review-red-json" in text(report)
      and "mech-review-baseline-json" in text(report) and "mech-review-drift-json" in text(report), text(report))
check("report: named envelopes, guard as r2 and red-first as red",
      "--envelope r2=" in text(report) and "--envelope red=" in text(report), text(report))

rt = text(red)
check("red-first: checks out ekit at job.workflow_sha",
      re.search(r"ref:\s*\$\{\{\s*job\.workflow_sha\s*\}\}", rt) is not None)
check("red-first: ekit repo from job.workflow_repository", "job.workflow_repository" in rt)
check("red-first: caller checkout with full history (base..head needs it)",
      re.search(r"fetch-depth:\s*0", rt) is not None)
check("red-first: runs mech-review.py red", "mech-review.py" in rt and " red" in rt)
check("red-first: head branch from github.head_ref", "github.head_ref" in rt)
check("red-first: agent prefix from the agent-branch-prefix input", "inputs.agent-branch-prefix" in rt)
check("red-first: one --agent-prefix per line of the input", 'args+=(--agent-prefix "$g")' in rt and '<<< "$AGENT_PREFIX"' in rt)
_pref = " ".join(block(inputs, "agent-branch-prefix") or [])
check("inputs: agent-branch-prefix defaults to the harness prefixes",
      all(p in _pref for p in ("agent/", "claude/", "codex/", "copilot/", "cursor/")), _pref)
check("red-first: toolchain set up for the rust stack", "rust-toolchain" in rt and "matrix.stack == 'rust'" in rt)
# the step is a list item: its lines run from "- name: Rust toolchain" to the next "- name:"
_i = next((n for n, l in enumerate(red) if l.strip() == "- name: Rust toolchain"), None)
tc = []
if _i is not None:
    for l in red[_i + 1:]:
        if l.strip().startswith("- name:"):
            break
        tc.append(l)
tc = [l.strip() for l in tc]
uses_line = next((l.split("uses:", 1)[1].split("#")[0].strip() for l in tc if l.startswith("uses:")), "")
check("red-first: rust-toolchain pinned to a full 40-hex commit SHA",
      re.fullmatch(r"dtolnay/rust-toolchain@[0-9a-f]{40}", uses_line) is not None, uses_line)
check("red-first: rust-toolchain passes toolchain from the rust-toolchain input (required when pinned by SHA)",
      any(l == "toolchain: ${{ inputs.rust-toolchain }}" for l in tc), str(tc))
check("red-first: honours extra-apt-packages", "inputs.extra-apt-packages" in rt and "apt-get" in rt)
check("red-first: uploads its JSON artifact", "mech-review-red-json" in rt and "upload-artifact" in rt)
red_perm = block(red, "permissions") or []
check("red-first: job-level permissions exactly contents read",
      {k: value(red_perm, k) for k in child_keys(red_perm)} == {"contents": "read"},
      str({k: value(red_perm, k) for k in child_keys(red_perm)}))
check("red-first: no pull_request_target", "pull_request_target" not in rt)
check("inputs: agent-branch-prefix is used now, not UNUSED",
      "UNUSED" not in " ".join(block(inputs, "agent-branch-prefix") or []), str(block(inputs, "agent-branch-prefix")))
check("inputs: extra-apt-packages is used now, not UNUSED",
      "UNUSED" not in " ".join(block(inputs, "extra-apt-packages") or []), str(block(inputs, "extra-apt-packages")))

# ---- R3 mutants: plan, shard matrix, merge ----
pl = block(jobs, "plan") or []
mu = block(jobs, "mutants") or []
pt = text(pl)
mt = text(mu)
check("plan: job present", bool(pl))
check("plan: runs mech-review.py plan", "mech-review.py" in pt and " plan" in pt, pt)
check("plan: caller checkout at PR head with full history",
      "github.event.pull_request.head.sha" in pt and re.search(r"fetch-depth:\s*0", pt) is not None)
check("plan: ekit checkout at job.workflow_sha", re.search(r"ref:\s*\$\{\{\s*job\.workflow_sha\s*\}\}", pt) is not None)
check("plan: exposes the run output only (#46: the shard count comes from baseline)",
      re.search(rf"^\s+run:\s*\$\{{\{{\s*steps\.\w+\.outputs\.run\s*\}}\}}", pt, re.M) is not None
      and "count:" not in pt and "shards:" not in pt, pt)
check("plan: no language toolchain", re.search(r"setup-|toolchain|cargo|rustup", pt) is None)
check("plan: no --shards (no mutant count in git)", "--shards" not in pt, pt)

bl = block(jobs, "baseline") or []
bt = text(bl)
check("baseline: job present", bool(bl))
check("baseline: needs stack and plan", (value(bl, "needs") or "").strip("[]") == "stack, plan", str(value(bl, "needs")))
check("baseline: runs only when the plan says so", "needs.plan.outputs.run == 'true'" in (value(bl, "if") or ""),
      str(value(bl, "if")))
check("baseline: job-level permissions exactly contents read (it runs PR code for rust)",
      {k: value(block(bl, "permissions") or [], k) for k in child_keys(block(bl, "permissions") or [])} == {"contents": "read"},
      str(block(bl, "permissions")))
check("baseline: caller checkout at PR head with full history",
      "github.event.pull_request.head.sha" in bt and re.search(r"fetch-depth:\s*0", bt) is not None)
check("baseline: ekit checkout at job.workflow_sha", re.search(r"ref:\s*\$\{\{\s*job\.workflow_sha\s*\}\}", bt) is not None)
check("baseline: runs mech-review.py baseline", "mech-review.py" in bt and " baseline" in bt, bt)
check("baseline: shard count from the shards setting (4)", "MUTATION_SHARDS" in bt or "--shards" in bt, bt)
check("baseline: budget from the mutation-budget input", "inputs.mutation-budget" in bt and "--mutation-budget" in bt, bt)
check("baseline: the cap from the max-mutants input, via env (#26)",
      "MAX_MUTANTS: ${{ inputs.max-mutants }}" in bt and '--max-mutants "$MAX_MUTANTS"' in bt, bt)
check("baseline: does not read mutant-timeout (a set value never caps the baseline)", "mutant-timeout" not in bt, bt)
check("baseline: outputs run, count, shards and timeout",
      all(re.search(rf"^\s+{k}:\s*\$\{{\{{\s*steps\.\w+\.outputs\.{k}\s*\}}\}}", bt, re.M)
          for k in ("run", "count", "shards", "timeout")), bt)
check("baseline: rust toolchain pinned to a full SHA, for the rust stack",
      "dtolnay/rust-toolchain@" in bt and "matrix.stack == 'rust'" in bt, bt)
check("baseline: cargo-mutants pinned to 27.1.0, install failure is not a stop", "cargo-mutants@27.1.0" in bt
      and "continue-on-error: true" in bt, bt)
check("baseline: uploads its JSON artifact", "mech-review-baseline-json" in bt and "upload-artifact" in bt, bt)
check("baseline: no pull_request_target", "pull_request_target" not in bt)

check("mutants: needs plan and baseline", {"plan", "baseline"} <= set(re.split(r"[\s,\[\]]+", (value(mu, "needs") or ""))),
      str(value(mu, "needs")))
check("mutants: runs only when the baseline says shards run (#46)", "needs.baseline.outputs.run == 'true'" in (value(mu, "if") or ""),
      str(value(mu, "if")))
strategy = block(mu, "strategy") or []
check("mutants: shard matrix from the shards job (several stacks), else the baseline's output (#17)",
      "include: ${{ fromJSON(needs.shards.outputs.include || needs.baseline.outputs.include) }}" in text(strategy), text(strategy))
check("mutants: fail-fast off (one shard's failure does not cancel the others)", value(strategy, "fail-fast") == "false",
      str(value(strategy, "fail-fast")))
mperm = block(mu, "permissions") or []
check("mutants: job-level permissions exactly contents read (runs PR code)",
      {k: value(mperm, k) for k in child_keys(mperm)} == {"contents": "read"}, str({k: value(mperm, k) for k in child_keys(mperm)}))
check("mutants: no pull_request_target", "pull_request_target" not in mt)
check("mutants: caller checkout at PR head with full history",
      "github.event.pull_request.head.sha" in mt and re.search(r"fetch-depth:\s*0", mt) is not None)
check("mutants: ekit checkout at job.workflow_sha", re.search(r"ref:\s*\$\{\{\s*job\.workflow_sha\s*\}\}", mt) is not None)


def step(lines, name):
    """Lines of the step `- name: <name>` (to the next `- name:`), stripped. [] if absent."""
    start = next((n for n, l in enumerate(lines) if l.strip() == f"- name: {name}" or l.strip().startswith(f"- name: {name} ")), None)
    if start is None:
        return []
    out = []
    for l in lines[start + 1:]:
        if l.strip().startswith("- name:"):
            break
        out.append(l.strip())
    return out

py_bl = text(step(bl, "Python toolchain"))
check("baseline: python venv with pytest and mutmut pinned, for the python stack (#64)",
      py_bl.startswith("if: matrix.stack == 'python'") and '"pytest==9.2.0" "mutmut==3.8.1"' in py_bl
      and 'echo "$RUNNER_TEMP/py-venv/bin" >> "$GITHUB_PATH"' in py_bl, py_bl)
bl_names = [l.strip()[len("- name: "):] for l in bl if l.strip().startswith("- name: ")]
check("baseline: the python venv after the checkouts, before the baseline runs (#64)",
      "Python toolchain" in bl_names and bl_names.index("Python toolchain") == 2
      and bl_names.index("Python toolchain") < bl_names.index("R3 baseline (once; shard count, derived timeout)"), str(bl_names))
RUST_OR_PY = "(matrix.stack == 'rust' || matrix.stack == 'python')"
check("baseline: extra apt packages and setup command run for rust and python (#64)",
      RUST_OR_PY in text(step(bl, "extra apt packages")) and RUST_OR_PY in text(step(bl, "setup command")),
      text(step(bl, "extra apt packages")) + " | " + text(step(bl, "setup command")))


tcs = step(mu, "Rust toolchain")
tc_uses = next((l.split("uses:", 1)[1].split("#")[0].strip() for l in tcs if l.startswith("uses:")), "")
check("mutants: rust-toolchain pinned to a full 40-hex commit SHA",
      re.fullmatch(r"dtolnay/rust-toolchain@[0-9a-f]{40}", tc_uses) is not None, tc_uses)
check("mutants: rust-toolchain passes toolchain from the rust-toolchain input",
      "toolchain: ${{ inputs.rust-toolchain }}" in tcs, str(tcs))

ins = step(mu, "install cargo-mutants (pinned)")
ins_uses = next((l.split("uses:", 1)[1].split("#")[0].strip() for l in ins if l.startswith("uses:")), "")
check("mutants: cargo-mutants installed by a SHA-pinned action",
      re.fullmatch(r"taiki-e/install-action@[0-9a-f]{40}", ins_uses) is not None, ins_uses)
check("mutants: cargo-mutants pinned to 27.1.0", any(l == "tool: cargo-mutants@27.1.0" for l in ins), str(ins))
check("mutants: install failure does not stop the run (engine reports n/a env)",
      "continue-on-error: true" in ins, str(ins))

run_step = step(mu, "R3 mutation on the diff (shard)")
rs = "\n".join(run_step)
check("mutants: runs mech-review.py mutants", "mech-review.py" in rs and " mutants" in rs, rs)
check("mutants: shard flag from the matrix and its stack's shard count (#17: the count rides in the matrix)",
      "SHARD: ${{ matrix.shard }}" in rs and "SHARD_COUNT: ${{ matrix.count }}" in rs, rs)
check("mutants: budget from the mutation-budget input", "inputs.mutation-budget" in mt and "--mutation-budget" in rs, rs)
check("mutants: mutant-timeout from the input, else the baseline's derived one (#46), via env, passed only when set",
      "MUTANT_TIMEOUT: ${{ inputs.mutant-timeout || matrix.timeout }}" in mt
      and '--mutant-timeout "$MUTANT_TIMEOUT"' in rs and 'if [ -n "$MUTANT_TIMEOUT" ]' in rs, rs)
check("mutants: the cap from the max-mutants input, via env (#26)",
      "MAX_MUTANTS: ${{ inputs.max-mutants }}" in rs and '--max-mutants "$MAX_MUTANTS"' in rs, rs)
check("mutants: rc above 1 is no result (crash surfaces at report)", "rc -gt 1" in rs or "-gt 1" in rs, rs)
up = step(mu, "upload mutants result")
check("mutants: uploads its JSON artifact per stack and shard", "mech-review-mutants${{ matrix.key }}-${{ matrix.shard }}" in "\n".join(up)
      and "upload-artifact" in mt and any(l == "if: always()" for l in up), str(up))

# ---- R0's runtime half (#21): red-first runs its run part, mutants shard 0 its R3 control, each skipped by a
# passed fingerprint the workflow cache remembers. A miss only re-runs the proof; the engine writes the pass file
# only on a pass and reads it only when it names the fingerprint it computed itself, so a hit never turns fail to pass
R0_DIR = '"$HOME/.cache/ekit-r0"'
# #109, the warm cache: GitHub lets a pull_request run read the default branch's caches but write only its own (the
# PR's) scope. So a push to the default branch writes the warm key, which every PR reads; a PR run saves only under
# its own key (the warm key plus -pr), so it never writes the warm entry. The restore names both keys; GitHub searches
# the run's own scope first, so a PR reads its own -pr entry when it has one, else main's warm one: either is a pass
# of the same fingerprint
R0_WARM_KEY = "${{ steps.r0fp.outputs.key }}"
R0_PR_KEY = "${{ steps.r0fp.outputs.key }}-pr"
R0_ON_DEFAULT_PUSH = ("github.event_name == 'push'",
                      "github.ref == format('refs/heads/{0}', github.event.repository.default_branch)")
R0_ON_PR = ("github.event_name == 'pull_request'",)


def if_terms(st):
    """the && terms of a step's (stripped lines') one-line if:, or None when it is anything but a plain && of terms
    (an ||, a status function such as always(), a block scalar, two if: lines, none): those can run it on any event."""
    ifs = [l[len("if:"):].strip() for l in st if l.startswith("if:")]
    if len(ifs) != 1:
        return None
    c = ifs[0]
    if c.startswith("${{") and c.endswith("}}"):
        c = c[3:-2].strip()
    if not c or "||" in c or c[0] in "|>" or re.search(r"\b(always|cancelled|failure|success)\s*\(", c):
        return None
    return [t.strip() for t in c.split("&&")]


def all_steps(lines):
    """every step (named or not) of every steps: list in lines, each as its stripped lines (the `- ` dropped)."""
    out, cur, at = [], None, None
    for l in lines:
        if not meaningful(l):
            if cur is not None:
                cur.append(l.strip())
            continue
        i, s = indent(l), l.strip()
        if s == "steps:":
            at, cur = i, None
            continue
        if at is not None and i <= at:
            at, cur = None, None
            continue
        if at is not None and i == at + 2 and s.startswith("- "):
            cur = [s[2:].strip()]
            out.append(cur)
        elif cur is not None:
            cur.append(s)
    return out


def r0_cache_misuse(lines):
    """[(why, step's first line)] for each cache step of lines that could write the warm R0 key from a run other than a
    push to the default branch (#109): a combined actions/cache (it saves on every event), a save whose key is neither
    the warm key nor the PR's, a warm save whose if: is not a plain && naming that push, a PR save not gated on PRs."""
    out = []
    for st in all_steps(lines):
        uses = next((l.split("uses:", 1)[1].split("#")[0].strip() for l in st if l.startswith("uses:")), "")
        if not uses.startswith("actions/cache"):
            if uses and any("steps.r0fp.outputs.key" in l for l in st):  # another action handed the R0 key
                out.append(("an action other than actions/cache/restore or save given the R0 key", st[0]))
            continue
        what = uses.split("@", 1)[0]
        if what == "actions/cache/restore":
            continue
        if what != "actions/cache/save":
            out.append(("not restore or save only (a combined cache saves from every run)", st[0]))
            continue
        keys = [l[len("key:"):].strip() for l in st if l.startswith("key:")]
        terms = set(if_terms(st) or [])
        if keys == [R0_WARM_KEY]:
            if if_terms(st) is None or not set(R0_ON_DEFAULT_PUSH) <= terms:
                out.append(("a warm-key save not gated on a push to the default branch", st[0]))
        elif keys == [R0_PR_KEY]:
            if if_terms(st) is None or not set(R0_ON_PR) <= terms:
                out.append(("a PR-key save not gated on pull_request", st[0]))
        else:
            out.append((f"a save of a key neither warm nor the PR's: {keys}", st[0]))
    return out

_at = next(i for i, l in enumerate(red) if l.strip() == "- name: R1 red-first, R4 determinism")
red_run_at = next(i for i in range(_at, len(red)) if red[i].strip().startswith("STACK:"))  # the run step's STACK line


def stack_env(lines):
    """{STACK, PROJECT_DIR: expression} of a step's env lines."""
    return {l.split(":", 1)[0]: l.split(":", 1)[1].strip() for l in lines if l.startswith(("STACK:", "PROJECT_DIR:"))}

for job, lines, part, shard0 in (("red-first", red, "run", False), ("mutants", mu, "r3", True)):
    fp = step(lines, f"R0 runtime fingerprint ({part})")
    cache = step(lines, f"R0 runtime cache ({part})")
    names = [l.strip()[len("- name: "):] for l in lines if l.strip().startswith("- name: ")]
    run_name = "R1 red-first, R4 determinism" if job == "red-first" else "R3 mutation on the diff (shard)"
    run = text(step(lines, run_name))
    check(f"{job}: the R0 {part} fingerprint step prints the cache key (r0 --fingerprint {part}), never stops the job",
          "id: r0fp" in fp and f"--fingerprint {part}" in text(fp) and "|| exit 0" in text(fp)
          and 'key={key}' in text(fp), text(fp))
    # #109: restore only (a combined actions/cache saves from every run), naming the warm key (main's push run writes
    # it) and this PR's own; whichever GitHub finds is a pass of the same fingerprint
    check(f"{job}: the R0 {part} cache is actions/cache/restore (#109), keyed by the fingerprint step, at the dir the "
          "engine gets, and this PR's own key",
          "uses: actions/cache/restore@0057852bfaa89a56745cba8c7296529d2fc39830 # v4.3.0" in cache
          and "key: ${{ steps.r0fp.outputs.key }}" in cache and f"restore-keys: {R0_PR_KEY}" in cache
          and "id: r0cache" in cache
          and "path: ~/.cache/ekit-r0" in cache and any(l.startswith("if:") and "steps.r0fp.outputs.key != ''" in l
                                                        for l in cache), str(cache))
    for who, key, gate in (("default branch", R0_WARM_KEY, R0_ON_DEFAULT_PUSH), ("this PR", R0_PR_KEY, R0_ON_PR)):
        sv = step(lines, f"R0 runtime cache save ({part}, {who})")
        terms = if_terms(sv)
        want = set(gate) | {"steps.r0fp.outputs.key != ''", "steps.r0cache.outputs.cache-matched-key == ''"}
        if shard0:
            want.add("matrix.shard == 0")
        check(f"{job}: the R0 {part} save for {who} (#109): actions/cache/save of key {key}, after the run, only on a miss"
              + (" and shard 0" if shard0 else "") + ", its if: exactly && of " + " and ".join(gate) + " and the miss",
              "uses: actions/cache/save@0057852bfaa89a56745cba8c7296529d2fc39830 # v4.3.0" in sv
              and [l for l in sv if l.startswith("key:")] == [f"key: {key}"] and "path: ~/.cache/ekit-r0" in sv
              and terms is not None and set(terms) == want  # exact: an extra term (`&& false`) turns it off
              and f"R0 runtime cache save ({part}, {who})" in names
              and names.index(f"R0 runtime cache save ({part}, {who})") > names.index(run_name), str((sv, terms)))
    clear = step(lines, f"R0 runtime cache dir cleared ({part})")
    check(f"{job}: fingerprint, cleared dir, cache, then the run that passes --r0 (review B1: nothing a setup command "
          "or install script planted survives a miss)",
          f"R0 runtime cache dir cleared ({part})" in names
          and names.index(f"R0 runtime fingerprint ({part})") < names.index(f"R0 runtime cache dir cleared ({part})")
          == names.index(f"R0 runtime cache ({part})") - 1 < names.index(run_name)
          and 'rm -rf "$HOME/.cache/ekit-r0"' in text(clear)
          and (not shard0 or any(l == "if: matrix.shard == 0" for l in clear)), str(names) + text(clear))
    check(f"{job}: the run passes the cache dir as --r0" + (" on shard 0 only" if shard0 else ""),
          f"--r0 {R0_DIR}" in run and (not shard0 or 'if [ "$SHARD" = "0" ]' in run), run)
    # review S3: the fingerprint takes the stack and project dir from the same expressions as the run (#74 moves the
    # run to matrix legs: a fingerprint step left on needs.stack.* would key every leg's cache wrongly)
    check(f"{job}: the R0 {part} fingerprint reads STACK and PROJECT_DIR as the run step does",
          set(stack_env(fp)) == {"STACK", "PROJECT_DIR"} and stack_env(fp) == stack_env(step(lines, run_name)),
          f"{stack_env(fp)} vs {stack_env(step(lines, run_name))}")
    if shard0:
        check("mutants: the R0 r3 fingerprint and cache steps run on shard 0 only",
              all(any(l == "if: matrix.shard == 0" or (l.startswith("if:") and "matrix.shard == 0" in l) for l in st)
                  for st in (fp, cache)), str(fp) + str(cache))
        check("mutants: the r3 fingerprint probes the tool the shard runs (ts: the pinned Stryker)",
              '--mutants-cmd "$STRYKER_BIN"' in text(fp), text(fp))

# live: a run step moved to matrix legs while its fingerprint step is not fails that check
_moved = [l.split("STACK:")[0] + "STACK: ${{ matrix.moved }}" if i == red_run_at else l for i, l in enumerate(red)]
check("R0 fingerprint expressions check is live: a run step's STACK that moved alone is caught",
      _moved != red and stack_env(step(_moved, "R0 runtime fingerprint (run)"))
      != stack_env(step(_moved, "R1 red-first, R4 determinism")))

# ---- #109: only a push to the default branch writes the warm R0 key; that push run reaches red-first ----
check("R0 cache (#109): no cache step anywhere in the workflow can write the warm key from a pull_request run",
      r0_cache_misuse(W) == [], str(r0_cache_misuse(W)))
_SHA = "0057852bfaa89a56745cba8c7296529d2fc39830"
_PUSH = "github.event_name == 'push' && github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"


def cache_step(cond, key, uses=f"actions/cache/save@{_SHA} # v4.3.0"):
    """one cache step's lines, under a steps: line: its if: (None: none), the action and the key it saves."""
    return (["    steps:", "      - name: s"] + ([f"        if: {cond}"] if cond is not None else [])
            + [f"        uses: {uses}", "        with:", "          path: ~/.cache/ekit-r0", f"          key: {key}"])


for name, bad in {
    "a combined actions/cache on the R0 dir": cache_step(_PUSH, R0_WARM_KEY, f"actions/cache@{_SHA} # v4.3.0"),
    "a warm save with if: always()": cache_step("always()", R0_WARM_KEY),
    "a warm save with no if:": cache_step(None, R0_WARM_KEY),
    "a warm save gated on push || a PR": cache_step(_PUSH + " || github.event_name == 'pull_request'", R0_WARM_KEY),
    "a warm save on push && always()": cache_step(_PUSH + " && always()", R0_WARM_KEY),
    "a warm save on any push (no default-branch ref)": cache_step("github.event_name == 'push'", R0_WARM_KEY),
    "a second save of the warm key, gated on a PR": cache_step("github.event_name == 'pull_request'", R0_WARM_KEY,
                                                               f"actions/cache/save@{_SHA}"),
    "a save of another spelling of the key": cache_step(_PUSH, "${{ steps.r0fp.outputs.key}}"),
    "another action given the warm key": cache_step(_PUSH, R0_WARM_KEY, f"someone/cache@{_SHA}"),
    "a PR-key save on every event": cache_step("steps.r0fp.outputs.key != ''", R0_PR_KEY),
}.items():
    check(f"R0 cache check is live (#109): {name} is caught", len(r0_cache_misuse(bad)) == 1, str(r0_cache_misuse(bad)))
_good = (cache_step(f"matrix.shard == 0 && {_PUSH} && steps.r0fp.outputs.key != ''", R0_WARM_KEY)
         + cache_step("github.event_name == 'pull_request' && steps.r0fp.outputs.key != ''", R0_PR_KEY)[1:])
check("R0 cache check (#109): a warm save gated on the default-branch push and a PR-key save gated on PRs pass",
      r0_cache_misuse(_good) == [], str(r0_cache_misuse(_good)))
# the push run: ekit's caller triggers on a push to main; the jobs that need a PR (its base for R2 and the plan, its
# number for the comment) are skipped there; stack and red-first take the pushed commit as base and head (an empty diff:
# R4 has no changed test, R1 is off for a non-agent branch, R0's run part proves the head's fingerprint and saves it)
_son = block(read(".github/workflows/mech-review-self.yml") or [], "on", 0) or []
_spush = block(_son, "push") or []
check("self (#109): on push to main too, so main's run writes the warm R0 cache",
      "push" in child_keys(_son) and value(_spush, "branches") == "[main]", str(_spush))
for job_name in ("guard", "plan", "report"):
    _jif = next((l.strip()[len("if:"):].strip() for l in child_lines(block(jobs, job_name)) if l.strip().startswith("if:")),
                "")  # raw: value() strips a closing quote
    check(f"{job_name} (#109): skipped on a push run (it needs a PR)", "github.event_name == 'pull_request'" in _jif
          and "||" not in _jif, _jif)
PUSH_SHAS = {"BASE_SHA": "${{ github.event.pull_request.base.sha || github.sha }}",
             "HEAD_SHA": "${{ github.event.pull_request.head.sha || github.sha }}"}


def sha_env(st):
    return {l.split(":", 1)[0]: l.split(":", 1)[1].strip() for l in st if l.startswith(("BASE_SHA:", "HEAD_SHA:"))}


for job_name, step_name in (("stack", "resolve stack and project-dir"), ("red-first", "R0 runtime fingerprint (run)"),
                            ("red-first", "R1 red-first, R4 determinism")):
    _se = sha_env(step(block(jobs, job_name) or [], step_name))
    check(f"{job_name}: {step_name} takes the PR's base and head, else the pushed commit for both (#109)",
          _se == PUSH_SHAS, str(_se))
for job_name, run_name in (("red-first", "R1 red-first, R4 determinism"), ("mutants", "R3 mutation on the diff (shard)")):
    jl = block(jobs, job_name) or []
    part = "run" if job_name == "red-first" else "r3"
    check(f"{job_name}: the R0 {part} fingerprint reads BASE_SHA and HEAD_SHA as the run step does (#109: the key names "
          "what the run proves)",
          sha_env(step(jl, f"R0 runtime fingerprint ({part})")) == sha_env(step(jl, run_name)) != {},
          f"{sha_env(step(jl, f'R0 runtime fingerprint ({part})'))} vs {sha_env(step(jl, run_name))}")



# The steps the warm save depends on, by name, with their exact if: (None: none), and the if: values the other steps of
# red-first and the jobs it needs hold today: a new condition on the push path is added here on purpose, never by a
# workflow edit alone (review 2, N1: an if: on a PR-only context, `1 == 2`, an actor test, each skips the save on push)
PUSH_PATH_IFS = {
    "R0 runtime fingerprint (run)": None,
    "R0 runtime cache dir cleared (run)": None,
    "R0 runtime cache (run)": "steps.r0fp.outputs.key != ''",
    "R1 red-first, R4 determinism": None,
    "R0 runtime cache save (run, default branch)": "github.event_name == 'push' && github.ref == format('refs/heads/{0}', "
                                                   "github.event.repository.default_branch) && steps.r0fp.outputs.key "
                                                   "!= '' && steps.r0cache.outputs.cache-matched-key == ''",
    "R0 runtime cache save (run, this PR)": "github.event_name == 'pull_request' && steps.r0fp.outputs.key != '' && "
                                            "steps.r0cache.outputs.cache-matched-key == ''",
}
PUSH_PATH_OTHER_IFS = {None, "matrix.stack == 'rust'", "matrix.stack == 'python'", "matrix.stack == 'ts'",
                       "runner.os == 'Linux' && inputs.extra-apt-packages != ''", "inputs.setup-command != ''",
                       "steps.resolve.outputs.error != ''", "always()"}
TIMEOUT_FLOOR = 10  # minutes: a timeout-minutes on the push path below it can stop the run before the save
# The engine call each script step makes, which nothing may exit before (an early `exit 0` skips the key or the proof)
PUSH_PATH_CALLS = {"R0 runtime fingerprint (run)": 'python3 -I -S "$GITHUB_WORKSPACE/ekit/scripts/mech-review.py" r0 ',
                   "R1 red-first, R4 determinism": 'python3 -I -S "$GITHUB_WORKSPACE/ekit/scripts/mech-review.py" red '}


def push_path(lines):
    """[why] the push run cannot reach red-first's warm save (#109): a job red-first needs, or red-first itself, with a
    job-level if: (guard, plan and report have one, so needing them skips red-first on push); red-first's needs other
    than [stack]; a step the save depends on missing or with an if: other than its pinned one; any other step there
    with an if: not in today's set; a timeout-minutes under the floor; an exit before the fingerprint's or the red
    step's engine call, or a fingerprint step that no longer writes key= to GITHUB_OUTPUT. Known limits (a text check):
    a script that stops another way before its engine call (kill, a failing command under set -e), and an added step
    that fails the job before the save, which turns the push run red where anyone sees it."""
    out, js = [], block(lines, "jobs", 0) or []
    rf_needs = value(block(js, "red-first") or [], "needs") or ""
    if rf_needs != "[stack]":
        out.append(f"red-first needs {rf_needs!r}, not [stack]")
    seen, todo = set(), ["red-first"]
    while todo:
        j = todo.pop()
        if j in seen:
            continue
        seen.add(j)
        jl = block(js, j) or []
        if any(l.strip().startswith("if:") for l in child_lines(jl)):
            out.append(f"{j}: a job-level if: (the push run needs it)")
        todo += [n for n in re.split(r"[\s,\[\]]+", value(jl, "needs") or "") if n]
        for l in jl:
            m = re.match(r"\s*(?:- +)?timeout-minutes:\s*(.*)$", l)
            if m and not (m.group(1).strip().isdigit() and int(m.group(1)) >= TIMEOUT_FLOOR):
                out.append(f"{j}: {l.strip()!r} (under {TIMEOUT_FLOOR} minutes, or not a number)")
        for st in all_steps(jl):
            name = st[0][len("name: "):] if st[0].startswith("name: ") else None
            ifs = [l[len("if:"):].strip() for l in st if l.startswith("if:")]
            cond = ifs[0] if len(ifs) == 1 else (None if not ifs else "\n".join(ifs))
            if j == "red-first" and name in PUSH_PATH_IFS:
                if cond != PUSH_PATH_IFS[name]:
                    out.append(f"red-first: step {name!r} has if: {cond!r}, pinned {PUSH_PATH_IFS[name]!r}")
            elif cond not in PUSH_PATH_OTHER_IFS:
                out.append(f"{j}: step {st[0]!r} has if: {cond!r}, not one of today's")
    rf = block(js, "red-first") or []
    names = {l.strip()[len("- name: "):] for l in rf if l.strip().startswith("- name: ")}
    out += [f"red-first: no step {n!r}" for n in PUSH_PATH_IFS if n not in names]
    for name, call in PUSH_PATH_CALLS.items():
        st = step(rf, name)
        at = next((i for i, l in enumerate(st) if l.startswith(call)), None)
        if at is None:
            out.append(f"red-first: {name!r} makes no {call.strip()!r} call")
        elif any(re.search(r"\bexit\b", l) for l in st[:at]):
            out.append(f"red-first: {name!r} can exit before its engine call")
    fp = step(rf, "R0 runtime fingerprint (run)")
    if not (any(l.endswith('"$GITHUB_OUTPUT" <<\'PY\' || exit 0') for l in fp) and 'f.write(f"key={key}\\n")' in fp):
        out.append("red-first: the fingerprint step no longer writes key= to GITHUB_OUTPUT")
    return out


check("push run (#109): stack -> red-first -> the warm save runs on a push (no job if: on the way, red-first needs "
      "[stack] only, each step's if: pinned or one of today's, no short timeout, no exit before the engine calls)", push_path(W) == [], str(push_path(W)))
_rf = W.index("  red-first:") + 1
_st = W.index("  stack:") + 1
_ws = next((i for i, l in enumerate(W) if l.strip() == "- name: R0 runtime cache save (run, default branch)"), None)
_wsif = next((i for i in range(_ws, len(W)) if W[i].strip().startswith("if:")), None) if _ws is not None else None
_rfneeds = next((i for i in range(_rf, len(W)) if W[i] == "    needs: [stack]"), None)
_fp = next((i for i, l in enumerate(W) if l.strip() == "- name: R0 runtime fingerprint (run)"), None)
_red = next((i for i, l in enumerate(W) if l.strip() == "- name: R1 red-first, R4 determinism"), None)
_fpset = next((i + 1 for i in range(_fp, len(W)) if W[i].strip() == "set -uo pipefail"), None) if _fp is not None else None
_fpkey = next((i for i in range(_fp, len(W)) if W[i].strip() == 'f.write(f"key={key}\\n")'), None) \
    if _fp is not None else None
_rs = next((i for i, l in enumerate(W) if l.strip() == "- name: R0 runtime cache (run)"), None)
_rsif = next((i for i in range(_rs, len(W)) if W[i].strip().startswith("if:")), None) if _rs is not None else None
_sc = next((i for i in range(_rf, len(W)) if W[i].strip() == "- name: setup command"), None)
_rf_sc = next((i for i in range(_sc, len(W)) if W[i].strip().startswith("if:")), None) if _sc is not None else None


def _with(i, line, replace=False):
    if i is None:
        return W
    return W[:i] + [line] + W[i + (1 if replace else 0):]


for name, mutant in {
    "a pull_request if: on red-first": _with(_rf, "    if: github.event_name == 'pull_request'"),
    "a pull_request if: on stack": _with(_st, "    if: github.event_name == 'pull_request'"),
    "&& false on the warm save": _with(_wsif, (W[_wsif] + " && false") if _wsif else "", True),
    "&& a PR on the warm save": _with(_wsif, (W[_wsif] + " && github.event_name == 'pull_request'") if _wsif else "",
                                      True),
    "red-first needs guard": _with(_rfneeds, "    needs: [stack, guard]", True),
    "the fingerprint step skipped on push": _with((_fp + 1) if _fp is not None else None,
                                                  "        if: github.event_name == 'pull_request'"),
    "if: github.head_ref != '' on the fingerprint step": _with((_fp + 1) if _fp is not None else None,
                                                              "        if: github.head_ref != ''"),
    "if: github.base_ref != '' on the red step": _with((_red + 1) if _red is not None else None,
                                                      "        if: github.base_ref != ''"),
    "if: 1 == 2 on the fingerprint step": _with((_fp + 1) if _fp is not None else None, "        if: 1 == 2"),
    "if: github.actor == 'x' on the red step": _with((_red + 1) if _red is not None else None,
                                                    "        if: github.actor == 'x'"),
    "an exit 0 before the fingerprint's engine call": _with(_fpset, "          exit 0") if _fpset else W,
    "the fingerprint writes no key": _with(_fpkey, '              f.write("nokey\\n")', True) if _fpkey else W,
    "an if: on the restore that is not pinned": _with(_rsif, "        if: steps.r0fp.outputs.key != '' && 1 == 2", True)
    if _rsif else W,
    "a new condition on another red-first step": _with(_rf_sc, "        if: github.head_ref != ''", True) if _rf_sc else W,
    "timeout-minutes: 0 on red-first": _with(_rf, "    timeout-minutes: 0"),
    "timeout-minutes: 1 on the red step": _with((_red + 1) if _red is not None else None, "        timeout-minutes: 1"),
}.items():
    check(f"push run check is live (#109): {name} is caught", push_path(W) == [] and mutant != W and push_path(mutant) != [],
          str(push_path(mutant)))

check("mutation-budget: used by the mutants job, not UNUSED",
      "UNUSED" not in " ".join(block(inputs, "mutation-budget") or []) and value(block(inputs, "mutation-budget") or [], "default") == "10",
      str(block(inputs, "mutation-budget")))

check("report: needs plan, baseline and mutants",
      {"plan", "baseline", "mutants"} <= set(re.split(r"[\s,\[\]]+", needs)), f"needs={needs!r}")
check("report: downloads the mutants shard artifacts (pattern)", "mech-review-mutants-*" in text(report), text(report))
check("report: merges the shards with the merge subcommand", "mech-review.py" in text(report) and " merge" in text(report), text(report))
check("report: mutants envelope only when the plan ran it, a crash is still reported",
      "mutants=" in text(report) and "PLAN_RESULT" in text(report) and "needs.plan.result" in text(report), text(report))

check("all third-party actions pinned to a full SHA (actions/* are GitHub's own, tag-pinned)",
      all(re.fullmatch(r"[0-9a-f]{40}", l.split("uses:", 1)[1].split("#")[0].strip().split("@", 1)[1])
          for l in W if l.strip().startswith("uses:") and not l.split("uses:", 1)[1].strip().startswith("actions/")),
      str([l for l in W if "uses:" in l]))

# ---- project-dir and setup-command: a crate in a subdirectory, a setup step (sysctl) before the tests ----
check("project-dir: default is the repo root", value(block(inputs, "project-dir") or [], "default") == ".",
      str(block(inputs, "project-dir")))
check("setup-command: default is empty", value(block(inputs, "setup-command") or [], "default") == "",
      str(block(inputs, "setup-command")))
docs_text = text(read("docs/mech-review-ci.md"))
check("docs: an Inputs row for every input", all(f"| `{k}` |" in docs_text for k in want_inputs),
      str(sorted(k for k in want_inputs if f"| `{k}` |" not in docs_text)))
check("project-dir and setup-command: never interpolated into a run: line",
      all(("inputs.setup-command" not in l or "if:" in l or "SETUP_COMMAND:" in l)
          and ("inputs.project-dir" not in l or "PROJECT_DIR:" in l) for l in W),
      str([l for l in W if "inputs.setup-command" in l or "inputs.project-dir" in l]))
# ---- stack: auto (the default) settled once, git only; later jobs read it through env or if:, never a run: line ----
st = block(jobs, "stack") or []
stt = text(st)
check("stack: runs mech-review.py resolve with the stack and project-dir inputs via env",
      "mech-review.py\" resolve" in stt and "STACK: ${{ inputs.stack }}" in stt
      and "PROJECT_DIR: ${{ inputs.project-dir }}" in stt and '--project-dir "$PROJECT_DIR"' in stt, stt)
check("stack: no language toolchain, no PR code (git only)", re.search(r"setup-|toolchain|cargo|rustup|\bnpm\b|\bpip\b", stt) is None, stt)
check("stack: caller checkout for every stack (a plan's target-os reaches explicit-stack callers, #58)",
      "inputs.stack == 'auto'" not in stt and "caller checkout (full history, PR head)" in stt, stt)
check("stack: exposes stack, project-dir, target-os, error and legs (#17) outputs",
      child_keys(block(st, "outputs")) == {"stack", "project-dir", "target-os", "error", "legs"}, str(block(st, "outputs")))
check("stack: target-os from resolve's target_os",
      "target-os: ${{ steps.resolve.outputs.target-os }}" in stt and '"target-os": r.get("target_os") or ""' in stt, stt)
RUNS_ON_OS = ("runs-on: ${{ fromJSON('{\"linux\":\"ubuntu-latest\",\"macos\":\"macos-latest\","
              "\"windows\":\"windows-latest\"}')[matrix.target-os] }}")
for job_name in ("red-first", "baseline", "mutants"):
    check(f"{job_name}: runs on the target OS (#58)", value(block(jobs, job_name) or [], "runs-on") == RUNS_ON_OS[len("runs-on: "):],
          str(value(block(jobs, job_name) or [], "runs-on")))
for job_name in ("stack", "guard", "plan", "report"):
    check(f"{job_name}: stays on ubuntu-latest (git only, #58)", value(block(jobs, job_name) or [], "runs-on") == "ubuntu-latest",
          str(value(block(jobs, job_name) or [], "runs-on")))
apt_ifs = [step(block(jobs, j) or [], "extra apt packages") for j in ("red-first", "baseline", "mutants")]
check("extra apt packages: Linux only (#58)", all(s and s[0].startswith("if: runner.os == 'Linux' && ") for s in apt_ifs),
      str([s[:1] for s in apt_ifs]))
g_names = [l.strip()[len("- name: "):] for l in (block(jobs, "guard") or []) if l.strip().startswith("- name: ")]
INSTALL = "install the declared parser (the base's adapter file, #27)"
check("guard: the drift step (D) right after the checkouts, then the parser install, before R2 guard (#56, #27)",
      g_names[2:6] == ["drift check (stack plan, D)", "upload drift result", INSTALL, "R2 guard"], str(g_names))
dt = text(step(block(jobs, "guard") or [], "drift check (stack plan, D)"))
check("guard: drift runs mech-review.py drift, no result stops the job",
      "mech-review.py\" drift" in dt and "[ -s mech-review-drift.json ] || rm -f mech-review-drift.json" in dt
      and 'exit "$(( rc > 0 ? rc : 2 ))"' in dt, dt)
check("report: the drift envelope only when its file is there (#56)",
      "if [ -f drift-result/mech-review-drift.json ]; then" in text(report)
      and "extra+=(--envelope drift=drift-result/mech-review-drift.json)" in text(report), text(report))
check("guard: R0's static half right after R2 guard, before the upload (#20)",
      g_names[5:8] == ["R2 guard", "R0 static half (adapter proof)", "upload result"], str(g_names))
r0t = text(step(block(jobs, "guard") or [], "R0 static half (adapter proof)"))
check("guard: R0 runs mech-review.py r0 on the settled stack and the test paths, git only",
      "mech-review.py\" r0 \"${args[@]}\" > mech-review-r0.json" in r0t and "STACK: ${{ matrix.stack }}" in r0t
      and "TEST_PATHS: ${{ inputs.test-paths }}" in r0t and "--test-cmd" not in r0t, r0t)
check("guard: an R0 usage or git error, or an empty result, leaves no result and stops the job",
      'if [ "$rc" -gt 1 ] || [ ! -s mech-review-r0.json ]; then' in r0t and "rm -f mech-review-r0.json" in r0t
      and 'exit "$(( rc > 0 ? rc : 2 ))"' in r0t, r0t)
gu = text(step(block(jobs, "guard") or [], "upload result"))
check("guard: the R0 result rides in the guard's artifact beside R2's, uploaded always",
      "if: always()" in gu and "name: mech-review-json" in gu and "mech-review.json" in gu and "mech-review-r0.json" in gu, gu)
check("report: always names the R0 result, so a missing one fails R0 with a CI entry (#20)",
      "--envelope r0=r2-result/mech-review-r0.json" in text(report), text(report))
check("stack: an error fails the job", "steps.resolve.outputs.error != ''" in stt and "exit 1" in stt, stt)
for step_name in ("R2 guard", "R0 static half (adapter proof)"):  # #17: the plan entry for the stack's own folder
    gs = text(step(block(jobs, "guard") or [], step_name))
    check(f"guard: {step_name} gets its leg's project-dir through env",
          "PROJECT_DIR: ${{ matrix.project-dir }}" in gs and '--project-dir "$PROJECT_DIR"' in gs, gs)


def stack_outputs(result):
    """run the stack job's output step (its python heredoc) on a resolve result: the outputs it writes."""
    import json
    import subprocess
    import tempfile
    import textwrap
    lines = st  # raw lines: the heredoc keeps its indentation
    start = next((i for i, l in enumerate(lines) if "<<'PY'" in l), None)
    if start is None:
        return None
    end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == "PY")
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "stack.json"), "w") as f:
            json.dump(result, f)
        out = os.path.join(d, "out")
        r = subprocess.run([sys.executable, "-I", "-S", "-c", textwrap.dedent("\n".join(lines[start + 1:end])), out], cwd=d,
                           capture_output=True, text=True)
        if r.returncode:
            return r.stderr
        with open(out) as f:
            return dict(l.split("=", 1) for l in f.read().splitlines())


one = stack_outputs({"stack": "python", "project_dir": "api", "error": None, "target_os": "macos"})
ONE_LEG = [{"key": "", "label": "", "name": "python", "stack": "python", "project-dir": "api", "target-os": "macos",
            "drift": True}]
check("stack: one stack gives its outputs as before, and one leg with no key or label (names unchanged)",
      isinstance(one, dict) and {k: v for k, v in one.items() if k != "legs"}
      == {"stack": "python", "project-dir": "api", "error": "", "target-os": "macos"}
      and json.loads(one.get("legs", "null")) == ONE_LEG, str(one))
several = stack_outputs({"stack": None, "project_dir": ".", "error": None, "target_os": None, "stacks": [
    {"name": "api", "stack": "python", "project_dir": "api", "adapter": "python", "target_os": "linux"},
    {"name": "web", "stack": "ts", "project_dir": "web", "adapter": "ts", "target_os": "windows"}]})
check("stack: several stacks from the plan (#17) give one leg each: key and label by stack, drift on the first only",
      isinstance(several, dict) and {k: v for k, v in several.items() if k != "legs"}
      == {"stack": "", "project-dir": ".", "target-os": "", "error": ""}
      and json.loads(several.get("legs", "null")) == [
          {"key": "-0-api", "label": " [api]", "name": "api", "stack": "python", "project-dir": "api",
           "target-os": "linux", "drift": True},
          {"key": "-1-web", "label": " [web]", "name": "web", "stack": "ts", "project-dir": "web",
           "target-os": "windows", "drift": False}], str(several))
none = stack_outputs({"stack": None, "project_dir": ".", "error": "stack auto: no project found", "target_os": None})
check("stack: no stack gives no leg and the error", isinstance(none, dict) and none.get("legs") == "[]"
      and none.get("error") == "stack auto: no project found", str(none))
check("stack: inputs.stack and inputs.project-dir are read in the stack job only",
      "inputs.stack" not in text(W[W.index("  guard:"):]) and "inputs.project-dir" not in text(W[W.index("  guard:"):]))
for job_name in ("guard", "red-first", "plan", "baseline", "mutants", "report"):
    check(f"{job_name}: needs stack", "stack" in re.split(r"[\s,\[\]]+", value(block(jobs, job_name) or [], "needs") or ""),
          str(value(block(jobs, job_name) or [], "needs")))
check("stack outputs: only in env values or if: conditions, never interpolated into a run: line",
      all(re.match(r"\s*(-\s+)?(if:|[A-Z_]+:|\w[\w-]*: \$\{\{ steps\.resolve)", l) or l.strip() == RUNS_ON_OS
          or l.strip() == "include: ${{ fromJSON(needs.stack.outputs.legs) }}"  # the legs matrix (#17)
          for l in W if "needs.stack.outputs" in l
          or "steps.resolve.outputs" in l),
      str([l for l in W if "needs.stack.outputs" in l or "steps.resolve.outputs" in l]))
check("report: no stack posts the stack job's error as the reason",
      "STACK_ERROR: ${{ needs.stack.outputs.error }}" in text(report) and '--reason "${STACK_ERROR:-' in text(report),
      text(report))
check("report: mutants merge only when a stack was settled", "needs.stack.result == 'success'" in text(report), text(report))
for job_name, run_name in (("red-first", "R1 red-first, R4 determinism"), ("mutants", "R3 mutation on the diff (shard)")):
    jl = block(jobs, job_name) or []
    names = [l.strip()[len("- name: "):] for l in jl if l.strip().startswith("- name: ")]
    run_st = step(jl, run_name)
    check(f"{job_name}: passes --project-dir from the input via env",
          '--project-dir "$PROJECT_DIR"' in text(run_st) and "PROJECT_DIR: ${{ matrix.project-dir }}" in text(run_st),
          str(run_st))
    sc = step(jl, "setup command")
    check(f"{job_name}: setup-command step runs only when set", "if: inputs.setup-command != ''" in sc, str(sc))
    check(f"{job_name}: setup-command passed through env, run with bash, not interpolated",
          "SETUP_COMMAND: ${{ inputs.setup-command }}" in sc and "shell: bash" in sc
          and 'run: bash -c "$SETUP_COMMAND"' in sc and not any("${{" in l for l in sc if l.startswith("run:")), str(sc))
    order = [n for n in names if n in ("extra apt packages", "setup command", run_name)]
    check(f"{job_name}: setup-command after extra apt packages, before the tests",
          order == ["extra apt packages", "setup command", run_name], str(names))

# ---- #17: one set of checks per stack (a matrix over the stack job's legs), one report ----


def heredoc(lines, from_line=None, nth=0):
    """the python of a run: heredoc (<<'PY' ... PY) in lines, dedented: the nth one after the line holding from_line."""
    import textwrap
    start = 0 if from_line is None else next((i for i, l in enumerate(lines) if from_line in l), None)
    if start is None:
        return None
    marks = [i for i in range(start, len(lines)) if "<<'PY'" in lines[i]]
    if len(marks) <= nth:
        return None
    a = marks[nth]
    b = next(i for i in range(a + 1, len(lines)) if lines[i].strip() == "PY")
    return textwrap.dedent("\n".join(lines[a + 1:b]))


def run_py(code, cwd, env, *argv):
    import subprocess
    return subprocess.run([sys.executable, "-I", "-S", "-c", code or "raise SystemExit('no heredoc')", *argv], cwd=cwd,
                          env=dict(os.environ, **env), capture_output=True, text=True)


def outputs(path):
    with open(path) as f:
        return dict(l.split("=", 1) for l in f.read().splitlines())


LEG_API = {"key": "-0-api", "label": " [api]", "name": "api", "stack": "python", "project-dir": "api",
           "target-os": "linux", "drift": True}
LEG_WEB = {"key": "-1-web", "label": " [web]", "name": "web", "stack": "ts", "project-dir": "web",
           "target-os": "windows", "drift": False}
OLD_NAMES = {"guard": "mech-review guard (R2)", "red-first": "mech-review red-first (R1, R4)",
             "baseline": "mech-review baseline (R3, once)", "mutants": "mech-review mutants (R3 shard ${{ matrix.shard }})"}
for job_name, old in OLD_NAMES.items():
    jl = block(jobs, job_name) or []
    check(f"{job_name}: one leg per stack, its name the old one plus the leg's label (empty for one stack, #17)",
          value(jl, "name") == old + "${{ matrix.label }}", str(value(jl, "name")))
    stg = block(jl, "strategy") or []
    check(f"{job_name}: fail-fast off (one stack's crash never cancels another's)", value(stg, "fail-fast") == "false",
          text(stg))
for job_name, source in (("guard", "needs.stack.outputs.legs"), ("red-first", "needs.stack.outputs.legs"),
                         ("baseline", "needs.plan.outputs.legs")):
    stg = text(block(block(jobs, job_name) or [], "strategy") or [])
    check(f"{job_name}: the matrix is the legs ({source})", f"include: ${{{{ fromJSON({source}) }}}}" in stg, stg)
for job_name, art in (("guard", "mech-review-json"), ("red-first", "mech-review-red-json"),
                      ("baseline", "mech-review-baseline-json")):
    jt = text(block(jobs, job_name) or [])
    check(f"{job_name}: its artifact is named per stack (the leg's key, empty for one stack)",
          f"name: {art}${{{{ matrix.key }}}}" in jt, jt)
gj = block(jobs, "guard") or []
check("guard: the drift check (the repo's) runs in the first leg only, its artifact name unchanged",
      step(gj, "drift check (stack plan, D)")[1:2] == ["if: matrix.drift"]
      and "if: always() && matrix.drift" in step(gj, "upload drift result")
      and "name: mech-review-drift-json" in step(gj, "upload drift result"), str(step(gj, "upload drift result")))
check("no ${{ }} inside any run: line (matrix and stack values reach run: only through env)",
      not any(l.strip().startswith("run:") and "${{" in l and not re.fullmatch(r"run: \$\{\{ steps\.\w+\.outputs\.run \}\}", l.strip())
              for l in W), str([l for l in W if "run:" in l and "${{" in l]))
check("matrix values only in env, if:, name:, runs-on: and with: values, never a run: body",
      all(re.match(r"\s*(-\s+)?(if:|[A-Z_]+:|name:|runs-on:|include:)", l) for l in W if "matrix." in l and "${{" in l
          or l.strip().startswith("if:") and "matrix." in l), str([l for l in W if "matrix." in l]))

with tempfile.TemporaryDirectory() as d:  # the plan job: one plan per leg
    stub = os.path.join(d, "ekit", "scripts")
    os.makedirs(stub)
    os.makedirs(os.path.join(d, "caller"))
    with open(os.path.join(stub, "mech-review.py"), "w") as f:
        # each stack is planned in its own folder (its adapter file is found by it); a stack `mini` fails, as an
        # engine error (exit 2) would
        f.write("import json, sys\na = sys.argv\nstack, folder = a[a.index('--stack') + 1], a[a.index('--project-dir') + 1]\n"
                "if stack == 'mini':\n    sys.exit(2)\nprint(json.dumps({'run': stack == 'python' and folder == 'api'}))\n")
    out = os.path.join(d, "out")
    plan_py = heredoc(block(jobs, "plan") or [], "R3 plan")
    plan_env = {"GITHUB_WORKSPACE": d, "BASE_SHA": "b", "HEAD_SHA": "h", "TEST_PATHS": "tests/**\n"}
    r = run_py(plan_py, d, dict(plan_env, LEGS=json.dumps([LEG_API, LEG_WEB])), out)
    got = outputs(out) if r.returncode == 0 else r.stderr
    check("plan: one plan per stack in its project dir; run when any runs, the baseline's legs are those whose R3 runs (#17)",
          isinstance(got, dict) and got.get("run") == "true" and json.loads(got.get("legs", "null")) == [LEG_API]
          and json.loads(got.get("runs", "null")) == {"-0-api": True, "-1-web": False}, str(got))
    LEG_MINI = dict(LEG_WEB, key="-1-lib", name="lib", stack="mini", **{"project-dir": "lib"})
    r = run_py(plan_py, d, dict(plan_env, LEGS=json.dumps([LEG_API, LEG_MINI])), out + "2")
    got = outputs(out + "2") if r.returncode == 0 else r.stderr
    check("plan: a stack whose plan fails reads unknown (its R3 a CI entry); the other stacks keep theirs (review 1)",
          isinstance(got, dict) and got.get("run") == "true" and json.loads(got.get("legs", "null")) == [LEG_API]
          and json.loads(got.get("runs", "null")) == {"-0-api": True, "-1-lib": None}
          and "::error::" in r.stdout, str((got, r.stdout)))
    r = run_py(plan_py, d, dict(plan_env, LEGS=json.dumps([dict(LEG_MINI, key="", label="")])), out + "3")
    check("plan: no stack planned at all fails the job, as a failed plan did for one stack", r.returncode != 0,
          str((r.returncode, r.stdout)))
pl_out = child_keys(block(block(jobs, "plan") or [], "outputs"))
check("plan: outputs run, legs and runs", pl_out == {"run", "legs", "runs"}, str(pl_out))

with tempfile.TemporaryDirectory() as d:  # the baseline step's outputs: one stack's mutants matrix
    with open(os.path.join(d, "mech-review-baseline.json"), "w") as f:
        json.dump({"run": True, "count": 2, "timeout": 30}, f)
    out = os.path.join(d, "out")
    one_leg = dict(LEG_API, key="", label="")
    r = run_py(heredoc(bl, "R3 baseline (once"), d, {"LEG": json.dumps(one_leg)}, out)
    got = outputs(out) if r.returncode == 0 else r.stderr
    check("baseline: outputs as before, and include: the leg with each shard, its count and timeout",
          isinstance(got, dict) and {k: got[k] for k in ("run", "count", "shards", "timeout")}
          == {"run": "true", "count": "2", "shards": "[0, 1]", "timeout": "30"}
          and json.loads(got["include"]) == [dict(one_leg, shard=0, count=2, timeout="30"),
                                             dict(one_leg, shard=1, count=2, timeout="30")], str(got))
check("baseline: the leg reaches the step through env", "LEG: ${{ toJSON(matrix) }}" in bt, bt)

sh = block(jobs, "shards", 2) or []  # at the jobs' indent: baseline has a shards output
sht = text(sh)
check("shards: several stacks only, after every baseline leg, even when one failed",
      value(sh, "if") == "${{ !cancelled() && needs.stack.result == 'success' && needs.stack.outputs.stack == '' "
                         "&& needs.plan.outputs.run == 'true' }}" and value(sh, "needs") == "[stack, plan, baseline]",
      str((value(sh, "if"), value(sh, "needs"))))
check("shards: git and JSON only, on ubuntu, no checkout of PR code",
      value(sh, "runs-on") == "ubuntu-latest" and "actions/checkout" not in sht and "mech-review.py" not in sht, sht)
check("shards: reads every baseline leg's artifact", 'pattern: "mech-review-baseline-json-*"' in sht, sht)
with tempfile.TemporaryDirectory() as d:
    for leg, b in ((LEG_API, {"head": "h", "run": True, "count": 2, "timeout": 12.5}),
                   (LEG_WEB, {"head": "h", "run": True, "count": 1, "timeout": None}),
                   (dict(LEG_WEB, key="-2-old"), {"head": "old", "run": True, "count": 3, "timeout": None}),
                   (dict(LEG_WEB, key="-3-cli"), {"head": "h", "run": True, "count": True, "timeout": None})):
        os.makedirs(os.path.join(d, "baseline-result", f"mech-review-baseline-json{leg['key']}"))
        with open(os.path.join(d, "baseline-result", f"mech-review-baseline-json{leg['key']}",
                               "mech-review-baseline.json"), "w") as f:
            json.dump(b, f)
    out = os.path.join(d, "out")
    legs = [LEG_API, LEG_WEB, dict(LEG_WEB, key="-2-old"), dict(LEG_WEB, key="-3-cli"), dict(LEG_WEB, key="-4-gone")]
    r = run_py(heredoc(sh), d, {"LEGS": json.dumps(legs), "HEAD_SHA": "h"}, out)
    got = outputs(out) if r.returncode == 0 else r.stderr
    check("shards: each stack's shards from its own baseline; an old, malformed or missing one runs none",
          isinstance(got, dict) and got.get("run") == "true" and json.loads(got.get("include", "null")) == [
              dict(LEG_API, shard=0, count=2, timeout="12.5"), dict(LEG_API, shard=1, count=2, timeout="12.5"),
              dict(LEG_WEB, shard=0, count=1, timeout="")], str(got))
    r = run_py(heredoc(sh), d, {"LEGS": json.dumps([dict(LEG_WEB, key="-4-gone")]), "HEAD_SHA": "h"}, out + "2")
    got = outputs(out + "2") if r.returncode == 0 else r.stderr
    check("shards: no shard to run reads run false", got == {"run": "false", "include": "[]"}, str(got))
check("mutants: several stacks from the shards job, one stack from the baseline, never both",
      value(mu, "if") == "${{ !cancelled() && ((needs.shards.result == 'success' && needs.shards.outputs.run == 'true') "
                         "|| (needs.shards.result == 'skipped' && needs.baseline.result == 'success' "
                         "&& needs.baseline.outputs.run == 'true')) }}"
      and value(mu, "needs") == "[stack, plan, baseline, shards]", str(value(mu, "if")))
check("report: needs the shards job", "shards" in re.split(r"[\s,\[\]]+", needs), needs)

rp = text(report)
check("report: several stacks fetch every artifact, one stack's fetches are skipped then",
      'pattern: "mech-review-*"' in rp and rp.count("if: needs.stack.outputs.stack != ''") == 4, rp)
check("report: several stacks post one comment with --stacks, the drift result the repo's",
      'if [ -z "$STACK" ]; then' in rp and "--stacks stacks.json" in rp
      and "STACK: ${{ needs.stack.outputs.stack }}" in rp, rp)
with tempfile.TemporaryDirectory() as d:  # the report's per-stack merge, on the real engine
    os.symlink(ROOT, os.path.join(d, "ekit"))
    R = os.path.join(d, "stacks-result")
    head, base = "a" * 40, "b" * 40
    env_r3 = {"ekit": "0", "base": base, "head": head, "entries": [], "summary": "",
              "checks": {"R3": {"status": "pass", "note": "1/1 tested", "tested": 1, "total": 1}},
              "shard": {"k": 0, "n": 1, "max_mutants": 40},
              "stack": {"stack": "python", "project_dir": "api"}}  # merge counts only its stack's results (#62)
    baseline = {"ekit": "0", "base": base, "head": head, "entries": [], "summary": "", "run": True, "count": 1,
                "mutants": 1, "timeout": None, "checks": {"R3": {"status": "pass", "note": ""}}}
    for rel, obj in ((f"mech-review-baseline-json-0-api/mech-review-baseline.json", baseline),
                     (f"mech-review-mutants-0-api-0/mech-review-mutants.json", env_r3)):
        os.makedirs(os.path.dirname(os.path.join(R, rel)), exist_ok=True)
        with open(os.path.join(R, rel), "w") as f:
            json.dump(obj, f)
    r = run_py(heredoc(report, "merge each stack's mutants"), d,
               {"LEGS": json.dumps([LEG_API, LEG_WEB]), "RUNS": json.dumps({"-0-api": True, "-1-web": False}),
                "PLAN_RESULT": "success", "BASE_SHA": base, "HEAD_SHA": head})
    try:
        with open(os.path.join(d, "stacks.json")) as f:
            got = json.load(f)
        with open(os.path.join(d, "mutants-merged-0-api.json")) as f:
            merged_r3 = json.load(f)["checks"]["R3"]
    except (OSError, ValueError) as e:
        got, merged_r3 = f"{e}: {r.stderr}", None
    S = "stacks-result"
    check("report: each stack's results by its key, R3 merged where the plan ran it (#17)",
          got == [{"name": "api", "stack": "python", "project_dir": "api", "envelopes": {
                       "r2": f"{S}/mech-review-json-0-api/mech-review.json",
                       "r0": f"{S}/mech-review-json-0-api/mech-review-r0.json",
                       "red": f"{S}/mech-review-red-json-0-api/mech-review-red.json",
                       "mutants": "mutants-merged-0-api.json"}},
                  {"name": "web", "stack": "ts", "project_dir": "web", "envelopes": {
                       "r2": f"{S}/mech-review-json-1-web/mech-review.json",
                       "r0": f"{S}/mech-review-json-1-web/mech-review-r0.json",
                       "red": f"{S}/mech-review-red-json-1-web/mech-review-red.json"}}]
          and (merged_r3 or {}).get("status") == "pass" and (merged_r3 or {}).get("tested") == 1, str((got, merged_r3)))
    r = run_py(heredoc(report, "merge each stack's mutants"), d,
               {"LEGS": json.dumps([LEG_WEB]), "RUNS": "", "PLAN_RESULT": "failure", "BASE_SHA": base, "HEAD_SHA": head})
    try:
        with open(os.path.join(d, "mutants-merged-1-web.json")) as f:
            web_r3 = json.load(f)
    except (OSError, ValueError) as e:
        web_r3 = f"{e}: {r.stderr}"
    check("report: a plan job with no answer still merges R3, a missing baseline fails it with a CI entry",
          isinstance(web_r3, dict) and web_r3["checks"]["R3"]["status"] == "fail"
          and [e["problem"] for e in web_r3["entries"]]
          == ["baseline job produced no result: no JSON from the baseline job (see its log)"], str(web_r3))
    for runs, why in (("{not json", "the plan job's answers do not read (see its log)"),
                      (json.dumps({"-1-web": None}), "the plan job could not plan this stack (see its log)"),
                      (json.dumps({"-0-api": True}), "the plan job gave no answer for this stack (see its log)")):
        if os.path.exists(os.path.join(d, "mutants-merged-1-web.json")):
            os.remove(os.path.join(d, "mutants-merged-1-web.json"))
        r = run_py(heredoc(report, "merge each stack's mutants"), d,
                   {"LEGS": json.dumps([LEG_WEB]), "RUNS": runs, "PLAN_RESULT": "success", "BASE_SHA": base,
                    "HEAD_SHA": head})
        try:
            with open(os.path.join(d, "mutants-merged-1-web.json")) as f:
                web_r3 = json.load(f)
        except (OSError, ValueError) as e:
            web_r3 = f"{e}: {r.stderr}"
        check(f"report: a plan answer that is not true or false fails that stack's R3, named (review 1: {runs})",
              isinstance(web_r3, dict) and web_r3["checks"]["R3"]["status"] == "fail"
              and [e["problem"] for e in web_r3["entries"]] == [f"baseline job produced no result: {why}"], str(web_r3))


# ---- #18 trust: an adapter file's commands ([commands], [run]) run only through the subcommands that run tests (red,
# all, mutants, baseline), and those run only in red-first, baseline and mutants (their contents: read token is checked
# above). Workflow values (inputs, an adapter's, any job's or step's output) reach a shell only through env ----
RUNS_PR_CODE = ("red-first", "baseline", "mutants")
for job_name in sorted(child_keys(jobs)):
    subs = re.findall(r'mech-review\.py"?\s+(\w+)', text(block(jobs, job_name) or []))
    if job_name not in RUNS_PR_CODE:
        check(f"{job_name}: runs no subcommand that runs an adapter's commands (red, all, mutants, baseline)",
              not {"red", "all", "mutants", "baseline"} & set(subs), str(subs))

# An allowlist over EVERY line that holds `${{`, fail closed: such a line passes only as a plain `key: value` line (an
# optional `- `, a bare unquoted key, a value that is no flow mapping or sequence), outside any block scalar (a run: |
# body, or any other `|` / `>` value), with a key its parent allows. The keys are the non-shell ones the workflows use
# today (derived from the files; a new one is added here on purpose). Any other form, a quoted key, a flow mapping, a
# `run:` that is not a job output, is a fail: so no YAML spelling gets a value into a shell without env.
WF_KEY = re.compile(r"^( *)(- +)?([A-Za-z_][A-Za-z0-9_-]*):(?: (.*))?$")
WF_BLOCK = re.compile(r"^[|>][-+0-9]*\s*(#.*)?$")
WF_ENV = re.compile(r"^[A-Z_][A-Z0-9_]*$")
WF_ALLOWED = {
    "env": WF_ENV,                                                          # an env var: the only way into a shell
    # action inputs (checkout, toolchain, artifacts); key: actions/cache's key, the R0 fingerprint step's output (#21),
    # read by the cache action only, never a shell; restore-keys: the restore's fallback keys (#109: this PR's own R0
    # key after the warm one; the tests workflow's Maven cache)
    "with": {"ref", "repository", "toolchain", "name", "key", "restore-keys"},
    "outputs": {"stack", "project-dir", "error", "target-os", "run", "count", "shards", "timeout",  # job outputs
                "legs",     # #17: the stack job's one leg per stack, and the plan job's legs whose R3 runs: matrix input
                "runs",     # #17: the plan job's answer per stack (key -> true, false or null), read by the report
                "include"},  # #17: the baseline's (one stack) and the shards job's (several) mutants matrix
    "matrix": {"shard", "include"},  # include: only a whole `${{ fromJSON(...) }}` (WF_INCLUDE; #17's multi-stack legs)
    "concurrency": {"group"},
    None: {"if", "runs-on", "name", "timeout-minutes"},  # job and step keys; timeout-minutes: #17's follow-up job limits
}
WF_INCLUDE = re.compile(r"^\$\{\{ fromJSON\([^{}]*\) \}\}$")  # a matrix include that is one fromJSON(...), nothing else
# YAML anchors (&a), aliases (*a) and merge keys (<<:) are refused anywhere outside comments, quoted strings and block
# scalars: an anchored env value (`X: &a ${{ inputs.x }}`) aliased into `run: *a` would reach a shell with no `${{`
WF_ANCHOR = re.compile(r"(^|[\s\[{,:])[&*][A-Za-z0-9_]")
WF_QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")


def interpolations(lines):
    """[(line no, why, line)] for each `${{` line the allowlist above refuses."""
    out, stack, block_at = [], [], None
    for n, line in enumerate(lines, 1):
        ind, s = indent(line), line.strip()
        if block_at is not None:
            if not s or ind > block_at:
                if "${{" in line:
                    out.append((n, "inside a block scalar", s))
                continue
            block_at = None
        if not s or s.startswith("#"):
            continue
        bare = WF_QUOTED.sub("''", line).split(" #", 1)[0]
        if WF_ANCHOR.search(bare) or re.match(r"\s*(- +)?<<\s*:", bare):
            out.append((n, "a YAML anchor, alias or merge key", s))
            continue
        m = WF_KEY.match(line)
        if not m:
            if "${{" in line:
                out.append((n, "not a plain key: value line", s))
            continue
        col, key, val = len(m.group(1)) + len(m.group(2) or ""), m.group(3), m.group(4) or ""
        while stack and stack[-1][0] >= col:
            stack.pop()
        parent = stack[-1][1] if stack else None
        stack.append((col, key))
        if WF_BLOCK.match(val):
            block_at = col
        if "${{" not in line:
            continue
        rule = WF_ALLOWED.get(parent, WF_ALLOWED[None])
        ok = rule.match(key) is not None if hasattr(rule, "match") else key in rule
        if parent == "matrix" and key == "include" and not WF_INCLUDE.match(val.strip()):
            ok = False
        if val.lstrip().startswith(("{", "[")):
            ok = False
        if not ok:
            out.append((n, f"`{key}` under `{parent}`", s))
    return out


# every workflow file: mech-review.yml runs PR code (red-first, baseline, mutants); mech-waive.yml runs none (its only
# checkout is the ekit engine) but holds the same rule; the self callers, tests.yml and release.yml hold no `${{` line
for wf in sorted(os.listdir(os.path.join(ROOT, ".github", "workflows"))):
    if wf.endswith((".yml", ".yaml")):
        got = interpolations(read(f".github/workflows/{wf}"))
        check(f"{wf}: every ${{{{ }}}} line is an allowed non-shell key (values reach a shell only through env)",
              got == [], str(got))
# live: each escaping form is caught, one at a time, spliced into red-first's steps
red_line = next(l for l in W if 'mech-review.py" red' in l)
at = W.index("  red-first:")
at = next(k for k in range(at, len(W)) if W[k] == "    steps:") + 1
BAD = {
    "an input appended in the red command's run block": ("replace", red_line + ' --test-command "${{ inputs.test-command }}"'),
    "an undeclared input inside the red command": ("replace", red_line.replace("red", "red --stack ${{ inputs.stack-def }}", 1)),
    "a one-line run:": ("insert", ["      - name: x", "        run: echo ${{ inputs.adapter }}"]),
    "a run: after two spaces": ("insert", ["      -  run: echo ${{ inputs.setup-command }}"]),
    "a flow-mapping step": ("insert", ['      - {name: y, run: "echo ${{ inputs.setup-command }}"}']),
    "a quoted run key": ("insert", ['      - "run": echo ${{ inputs.setup-command }}']),
    "a flow-mapping env": ("insert", ["      - name: z", "        env: {X: ${{ inputs.setup-command }}}", "        run: echo"]),
    "a script input": ("insert", ["      - uses: actions/github-script@v7", "        with:",
                                  "          script: console.log('${{ inputs.setup-command }}')"]),
    "a folded run block": ("insert", ["      - name: f", "        run: >", "          echo ${{ inputs.adapter }}"]),
    "a merge key": ("insert", ["      - name: m", "        <<: {run: echo}"]),
    "an alias in a list": ("insert", ["      - *step"]),
    "a matrix include that is not one fromJSON": ("insert", ["      - name: i", "        strategy:", "          matrix:",
                                                             "            include: ${{ inputs.legs }}"]),
}
for name, (how, bad) in BAD.items():
    mutated = [bad if l == red_line else l for l in W] if how == "replace" else W[:at] + bad + W[at:]
    check(f"workflow values check is live: {name} is caught", len(interpolations(mutated)) == 1,
          str(interpolations(mutated)))
# an anchored env value aliased into run: (the run: line holds no ${{): the anchor and the alias are each named, by line
anchored = interpolations(W[:at] + ["      - name: a", "        env:", "          SETUP_COMMAND: &cmd ${{ inputs.setup-command }}",
                                    "        run: *cmd"] + W[at:])
check("workflow values check is live: an anchored env value aliased into run: is caught, both lines named",
      [r[1:] for r in anchored] == [("a YAML anchor, alias or merge key", "SETUP_COMMAND: &cmd ${{ inputs.setup-command }}"),
                                    ("a YAML anchor, alias or merge key", "run: *cmd")]
      and anchored[1][0] == anchored[0][0] + 1, str(anchored))
alias_only = interpolations(W[:at] + ["      - name: a", "        run: *cmd"] + W[at:])
check("workflow values check names an alias with no ${{ on its line", [r[1:] for r in alias_only] == [
    ("a YAML anchor, alias or merge key", "run: *cmd")], str(alias_only))
# #17 review 1: a ${{ }} inside a run: body's heredoc (the shards job's python) is caught as inside a block scalar
_sh_at = next(n for n, l in enumerate(W) if l.strip() == "import json" and n > W.index("  shards:"))
_probe = interpolations(W[:_sh_at] + [W[_sh_at].replace("import json", 'print("${{ needs.plan.outputs.legs }}")')]
                        + W[_sh_at:])
check("workflow values check is live: a ${{ }} in the shards job's python heredoc is caught",
      [r[1:] for r in _probe] == [("inside a block scalar", 'print("${{ needs.plan.outputs.legs }}")')], str(_probe))
# allowed on purpose: the #17 follow-up's matrix include and timeout-minutes (and && in an if:, a glob in quotes)
fine = ["      - name: ok", "        if: ${{ a && !b }}", "        timeout-minutes: 30", "        strategy:", "          matrix:",
        "            include: ${{ fromJSON(needs.shards.outputs.include || needs.baseline.outputs.include) }}",
        "        with:", "          path: 'tests/**'"]
check("workflow values check allows a fromJSON matrix include, timeout-minutes, && and a quoted glob",
      interpolations(W[:at] + fine + W[at:]) == [], str(interpolations(W[:at] + fine + W[at:])))

# ---- #109: every engine call runs `python3 -I -S` (no .pth in the runner's site-packages runs before the engine) ----
# An engine call: any python3 or sys.executable on a code line of any workflow (a script of the engine checkout, an inline
# heredoc or -c program, a subprocess an inline program starts); a bare `python` followed by an option, a quote or a
# .py file; and any line naming ekit/scripts/ or a script of the repo's scripts/ dir (mech-review.py, mech-comment.py,
# ...), however it is started ($PY, uv run, a venv's bin/python), which must start it with python3 -I -S on that line.
# Spelled one way (python3 -I -S, or sys.executable, "-I", "-S" in an argv list), on the call's own line: any other
# spelling (-S -I, -IS, a call split over lines, python3.12, a venv's python) fails closed. Not engine calls, by name:
# `python3 -m venv` (it makes the PR's test venv, before any PR code or setup command runs, and the tests need that
# venv's site-packages), the tests workflow's ci-local (ekit's own dev harness on ekit's own PR checkout, its token
# contents: read) and release.yml's plugin.json read (a tag push, no PR). An interpreter held in a variable as the
# command word running -c or `- <<` is flagged too. Known limits: such an interpreter given a script under another
# name, or a call built across lines, is not seen.
PY_CALL = re.compile(r"(?<![\w.])(python(?:3(?:\.\d+)*)?|sys\.executable)(?![\w])")
PY_ISOLATED = re.compile(r'python3 -I -S |sys\.executable, "-I", "-S", ')
ENGINE_SCRIPT = re.compile(r"(?<![\w-])(?:" + "|".join(
    re.escape(f) for f in sorted(os.listdir(os.path.join(ROOT, "scripts"))) if f.endswith(".py")) + r")\b")
# an interpreter held in a variable as the command word, running an inline program (-c, or - and a heredoc)
VAR_PROGRAM = re.compile(r"""(?:^|[;&|(`]\s*|\$\(\s*|\bexec\s+)"?\$\{?[A-Za-z_]\w*\}?"?(?:\s+-[A-Za-z]+)*\s+(?:-c\b|-\s+(?:"[^"]*"\s+)*<<|-\s*<<)""")
NOT_ENGINE = {("tests.yml", "run: python3 -I scripts/ci-local.py --step scenarios --unrunnable-ok"),
              ("release.yml", "version=$(python3 -c \"import json; print(json.load(open('.claude-plugin/plugin.json'))"
                              "['version'])\")")}


def unisolated(lines, wf):
    """[(line no, line)] for each engine call in lines (of workflow file wf) not started as python3 -I -S."""
    out = []
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#") or (wf, s) in NOT_ENGINE:
            continue
        code = s.split(" # ", 1)[0]  # a trailing comment names, never calls
        calls = [code[m.start():] for m in PY_CALL.finditer(code)]
        # a bare `python` is a call only before an option, a quote or a .py file (not prose: "python (pytest, ...)")
        calls = [c for c in calls if not c.startswith("python") or c.startswith("python3")
                 or re.match(r"python\s+(-|\"|'|\S+\.py\b)", c)]
        bad = [c for c in calls if not c.startswith("python3 -m venv ") and not PY_ISOLATED.match(c)]
        names_engine = "ekit/scripts/" in code or ENGINE_SCRIPT.search(code)
        if bad or (names_engine and not any(PY_ISOLATED.match(c) for c in calls)) or VAR_PROGRAM.search(code):
            out.append((n, s))
    return out


for wf in sorted(os.listdir(os.path.join(ROOT, ".github", "workflows"))):
    if wf.endswith((".yml", ".yaml")):
        got = unisolated(read(f".github/workflows/{wf}"), wf)
        check(f"{wf}: every engine call runs python3 -I -S (#109)", got == [], str(got))
_eng = sum(1 for l in W if PY_CALL.search(l.strip().split(" # ", 1)[0]) and not l.strip().startswith("#"))
check("engine calls (#109): the scan sees the reusable workflow's calls (script, heredoc, -c and argv-list ones)",
      _eng >= 20 and any("sys.executable" in l for l in W) and any("python3 -I -S -c" in l for l in W)
      and any("python3 -I -S - " in l for l in W), str(_eng))
_ok = '          python3 -I -S "$GITHUB_WORKSPACE/ekit/scripts/mech-review.py" r2 "${args[@]}" > mech-review.json'
for name, bad in {
    "-S -I": _ok.replace("python3 -I -S ", "python3 -S -I "),
    "-IS": _ok.replace("python3 -I -S ", "python3 -IS "),
    "-I alone": _ok.replace("python3 -I -S ", "python3 -I "),
    "no flags": _ok.replace("python3 -I -S ", "python3 "),
    "python3.12": _ok.replace("python3 -I -S ", "python3.12 -I -S "),
    "a venv's python on an engine script": _ok.replace("python3 -I -S ", '"$RUNNER_TEMP/py-venv/bin/python" -I -S '),
    "an argv list with -I alone": '              p = subprocess.run([sys.executable, "-I", f"{ws}/ekit/scripts/mech-review.py"])',
    "an argv list split over lines": '              p = subprocess.run([sys.executable,',
    "a call split over two lines": '          python3 \\',
    "a heredoc with -I alone": '          python3 -I - "$GITHUB_OUTPUT" <<\'PY\'',
    "a -c program with no flags": "          linked=$(python3 -c 'print(1)')",
    "a second call on an isolated call's line": _ok + " && python3 -I x.py",
    "a bare python on an engine script after a cd": '          cd "$GITHUB_WORKSPACE/ekit" && python scripts/mech-review.py r2',
    "an interpreter in a variable": '          "$PY" -I -S "$W/mech-comment.py" --pr "$PR_NUMBER"',
    "uv run": "          uv run scripts/mech-rerun.py --pr 1",
    "a venv python on a script path without ekit/scripts/": '          x/bin/python -I "$W/mech-review.py" red',
    "an interpreter in a variable running -c": "          \"$PY\" -c 'import json'",
    "an interpreter in a variable running a heredoc": '          ${PY} -I - "$GITHUB_OUTPUT" <<\'PY\'',
    "an interpreter in a variable after a $(": "          x=$($PY -c 'print(1)')",
}.items():
    check(f"engine call check is live (#109): {name} is caught",
          unisolated([_ok], "mech-review.yml") == [] and unisolated([_ok, bad], "mech-review.yml") == [(2, bad.strip())],
          str(unisolated([_ok, bad], "mech-review.yml")))
check("engine call check (#109): python3 -m venv, the venv's pip, prose and a comment naming python3 are not engine calls",
      unisolated(["          python3 -m venv \"$RUNNER_TEMP/py-venv\"", "  # python3 -I x.py", "  x  # python3 x",
                  '          "$RUNNER_TEMP/py-venv/bin/python" -m pip install --quiet "pytest==9.2.0"',
                  '        description: "python (pytest, mutmut 3.8.1 in a venv)"', '        run: bash -c "$SETUP_COMMAND"',
                  '          "$RUNNER_TEMP/py-venv/bin/python" -m pip install --quiet -r "$f"'],
                 "mech-review.yml") == [])
import subprocess
for script in ("mech-review.py", "mech-comment.py", "mech-rerun.py"):
    _h = subprocess.run([sys.executable, "-I", "-S", os.path.join(ROOT, "scripts", script), "--help"],
                        capture_output=True, text=True)
    check(f"engine calls (#109): {script} starts under -I -S (stdlib only, no site)", _h.returncode == 0
          and "usage:" in _h.stdout, _h.stdout + _h.stderr)

# ---- an adapter's parser command (#27) never reaches a run: script; it runs as argv inside the engine ----
# The parser's install step (#27 follow-up): `parser-install` prints the base adapter file's install argvs, and a step
# in each job whose engine call reads source with the adapter (guard: R2, R0; red-first: R1 and R4 name the changed
# tests) runs them as argv. plan, baseline and mutants read no source with it (changed paths, the tool's report).
# No expression that names a parser may appear in the workflow except as an env value.
# In red-first it runs before R0's runtime cache steps (#21): PR code can steer that install, and the cache dir is
# cleared after it, so nothing the install plants there survives to read as a pass.
for job_name, before in (("guard", "R2 guard"), ("red-first", "R0 runtime fingerprint (run)")):
    jl = block(jobs, job_name) or []
    names = [l.strip()[len("- name: "):] for l in jl if l.strip().startswith("- name: ")]
    check(f"{job_name}: the parser install step right before {before} (#27)",
          INSTALL in names and names.index(INSTALL) + 1 == names.index(before), str(names))
    ist = step(jl, INSTALL)
    # #109: a push run has no PR; the pushed commit is the base whose adapter file declares the parser
    check(f"{job_name}: the parser install step takes base (#109: else the pushed commit), stack and project-dir through env only, "
          "no head",
          "BASE_SHA: ${{ github.event.pull_request.base.sha || github.sha }}" in ist and "STACK: ${{ matrix.stack }}" in ist
          and "PROJECT_DIR: ${{ matrix.project-dir }}" in ist and "HEAD" not in text(ist), str(ist))
    check(f"{job_name}: the parser install's BASE_SHA falls back to the pushed commit (#109: a push run installs the "
          "parser main declares, so its R0 run part can pass and warm the cache)",
          sha_env(ist).get("BASE_SHA") == PUSH_SHAS["BASE_SHA"], str(sha_env(ist)))
    check(f"{job_name}: a failed parser install is not a stop (the engine reports it)", "continue-on-error: true" in ist,
          str(ist))
check("parser install: one step text in guard and red-first",
      step(block(jobs, "guard") or [], INSTALL) == step(block(jobs, "red-first") or [], INSTALL) != [], "")
for job_name in ("stack", "plan", "baseline", "mutants", "report"):
    check(f"{job_name}: no parser install step (it reads no source with the adapter)",
          INSTALL not in text(block(jobs, job_name, 2) or []), job_name)
_ins = text(step(block(jobs, "guard") or [], INSTALL))
check("parser install: no shell string (no bash -c, eval, shell=True, os.system), and the engine runs the steps "
      "(parser-install --run, #108): the step runs none itself",
      not re.search(r"bash -c|\beval\b|shell=True|os\.system|os\.popen", _ins)
      and '"--home", home, "--run"]' in _ins and "for argv in steps" not in _ins,
      _ins)
check("parser install (#108): the program check asks for a file the OS may run, not os.access alone",
      "os.path.isfile(program) and os.access(program, os.X_OK)" in _ins, _ins)
parser_lines = [l for l in W if "${{" in l and "parser" in l.lower()]
check("parser: the command or install step is never interpolated into a run: line (only env values)",
      all(re.match(r"\s*[A-Z_]+: \$\{\{", l) for l in parser_lines), str(parser_lines))

install_py = heredoc(block(jobs, "guard") or [], INSTALL)
RECORD = "import json, os, sys\nwith open(os.environ['STEP_LOG'], 'a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
# the stub engine also records the TMPDIR it was given: where `--run` makes the steps' fresh dir
TMPDIR_LOG = "with open(os.environ['ENGINE_LOG'] + '.tmpdir', 'w') as f:\n    f.write(os.environ.get('TMPDIR', ''))\n"


def install_run(d, printed=None, rc=0, extra_env=None, caller=None):
    """run the install step's python in d (its workspace), with a stub engine printing `printed` (raw text when a str)
    and exiting rc (None: the real engine), caller(dir) building the caller checkout: (exit code, stdout, GITHUB_ENV
    lines, the stub engine's argv, the TMPDIR the stub engine was given)."""
    import shutil
    ws = os.path.join(d, "ws")
    for sub in ("ws", "tmp"):
        shutil.rmtree(os.path.join(d, sub), ignore_errors=True)
    os.makedirs(os.path.join(ws, "caller"), exist_ok=True)
    os.makedirs(os.path.join(d, "tmp"))
    extra_env = dict(extra_env or {}, **(caller(os.path.join(ws, "caller")) if caller else {}))
    if printed is None:
        os.symlink(ROOT, os.path.join(ws, "ekit"))
    else:
        os.makedirs(os.path.join(ws, "ekit", "scripts"))
        out = printed if isinstance(printed, str) else json.dumps(printed)
        with open(os.path.join(ws, "ekit", "scripts", "mech-review.py"), "w") as f:
            f.write(RECORD.replace("STEP_LOG", "ENGINE_LOG") + TMPDIR_LOG + f"print({out!r})\nsys.exit({rc})\n")
    for name in ("env", "engine.log", "engine.log.tmpdir"):
        open(os.path.join(d, name), "w").close()
    env = {"GITHUB_WORKSPACE": ws, "RUNNER_TEMP": os.path.join(d, "tmp"), "GITHUB_ENV": os.path.join(d, "env"),
           "BASE_SHA": "b" * 40, "STACK": "mini", "PROJECT_DIR": ".", "ENGINE_LOG": os.path.join(d, "engine.log"),
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, **extra_env}
    r = run_py(install_py, d, env)
    got = []
    for name in ("env", "engine.log", "engine.log.tmpdir"):
        with open(os.path.join(d, name)) as f:
            got.append(f.read())
    return (r.returncode, r.stdout + r.stderr, got[0].splitlines(), [json.loads(l) for l in got[1].splitlines()],
            got[2])


with tempfile.TemporaryDirectory() as d:
    d = os.path.realpath(d)
    home = os.path.join(d, "tmp", "ekit-parsers")
    prog = os.path.join(home, "pip", "p", "1", "bin", "p")

    # install_run clears tmp/ (the home) before each run: the program, where a case needs one, is put back by a
    # caller() hook, which runs after the clear
    def with_prog(kind="file"):
        def make(_caller):
            os.makedirs(os.path.dirname(prog), exist_ok=True)
            if kind == "dir":
                os.makedirs(prog, exist_ok=True)
            else:
                with open(prog, "w") as f:
                    f.write("#!/bin/sh\n")
                os.chmod(prog, 0o755)
            return {}
        return make

    ok = {"stack": "mini", "adapter": "a.toml", "steps": [["x"]], "program": prog, "failed": None}
    rc, out, genv, engine, tmpdir = install_run(d, ok, 0, caller=with_prog())
    check("parser install (#108): the engine runs the steps (`--run`), asked about the base only, with the home and "
          "TMPDIR under the runner's temp dir; EKIT_PARSER_HOME reaches the later steps through GITHUB_ENV",
          rc == 0 and genv == [f"EKIT_PARSER_HOME={home}"] and tmpdir == os.path.join(d, "tmp")
          and engine == [["parser-install", "--repo", f"{d}/ws/caller", "--base", "b" * 40, "--stack", "mini",
                          "--project-dir", ".", "--home", home, "--run"]], str((rc, out, genv, engine, tmpdir)))
    rc, out, genv, _, _ = install_run(d, {"steps": [], "program": None, "failed": None})
    check("parser install: nothing to install (a built-in, a pattern file) passes",
          rc == 0 and genv == [f"EKIT_PARSER_HOME={home}"], str((rc, out)))
    failed = {"step": 2, "argv": ["pip", "install", "x==1"], "status": 3, "output": "no such wheel"}
    rc, out, genv, _, _ = install_run(d, dict(ok, failed=failed), 1)
    check("parser install (#108): a failed step (exit 1, `failed` set) fails the step (continue-on-error) naming its "
          "number, status and argv",
          rc == 1 and "::error::parser install step 2 failed (3): pip install x==1: " in out
          and "not installed by the declared package" in out and genv == [f"EKIT_PARSER_HOME={home}"], out)
    rc, out, _, _, _ = install_run(d, dict(ok, failed=dict(failed, status="cannot run: No such file or directory",
                                                               argv=["a\nb", "c%d", "e\rf"])), 1)
    check("parser install: an installer missing on the runner fails the step, named, its text kept one command line "
          "(LF, CR and % escaped as workflow-command data)",
          rc == 1 and "::error::parser install step 2 failed (cannot run: No such file or directory): "
                      "'a%0Ab' c%25d 'e%0Df': " in out, out)
    rc, out, _, _, _ = install_run(d, ok, 1)
    check("parser install (#108): exit 1 with no failed step is no program", rc == 1
          and f"::error::the install steps left no program at {prog}" in out, out)
    rc, out, _, _, _ = install_run(d, ok, 0)
    check("parser install: steps that leave no program fail the step", rc == 1
          and f"::error::the install steps left no program at {prog}" in out, out)
    rc, out, _, _, _ = install_run(d, ok, 0, caller=with_prog("dir"))
    check("parser install (#108): a dir at the program path is no program", rc == 1
          and f"::error::the install steps left no program at {prog}" in out, out)
    rc, out, _, _, _ = install_run(d, "", 1)
    check("parser install (#108): the engine's exit 1 with nothing printed (it could not write its install record) is "
          "named so, never a JSON error", rc == 1 and "::error::mech-review parser-install could not write its install "
          "record" in out and "Expecting value" not in out, out)
    deep = "[" * 100000  # json's error for it differs by Python (RecursionError to 3.13; 3.14: its own stack check or
    try:                 # a ValueError): the step names whichever this one raises, as printed (a line break after it)
        json.loads(deep + "\n")
        deep_why = "parsed"
    except (ValueError, RecursionError) as e:
        deep_why = str(e).split(" (")[0]  # up to any "(used N kB)" or "(char N)": the stack use varies per run
    for printed, rc_engine, why in ((ok, 2, "exit 2"), ("not json", 0, "Expecting value"), ({"steps": []}, 0, "'failed'"),
                                    (deep, 1, deep_why),
                                    (dict(ok, failed="x"), 1, "failed: want null or"),
                                    (dict(ok, failed=dict(failed, argv="pip")), 1, "failed: want null or"), ([], 0, "list indices")):
        rc, out, _, _, _ = install_run(d, printed, rc_engine)
        check(f"parser install: an engine error or output that does not read fails the step ({why})",
              rc == 1 and "::error::mech-review parser-install: " in out and why in out, out)

    # the real engine on a fixture repo: the base's [parser] installs, the PR's changed one never does
    import subprocess
    PARSER = ('format = 1\nname = "mini"\nextensions = [".mini"]\n\n[parser]\ncommand = "mini-facts"\n'
              'installer = "pip"\npackage = "mini-facts"\nversion = "{v}"\n')
    fake = os.path.join(d, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "python3"), "w") as f:  # `python3 -m venv P`: a venv whose pip writes the program
        f.write(f"#!{sys.executable} -I\nimport os, sys\nassert sys.argv[1:3] == ['-m', 'venv'], sys.argv\n"
                "os.makedirs(sys.argv[3] + '/bin')\nopen(sys.argv[3] + '/venv-cwd', 'w').write(os.getcwd() + '|' + "
                "','.join(os.listdir('.')))\nwith open(sys.argv[3] + '/bin/python', 'w') as f:\n"
                f"    f.write('#!{sys.executable} -I\\nimport os, sys\\nd = os.path.dirname(os.path.dirname(sys.argv[0]))\\n"
                "open(d + \"/pip.log\", \"w\").write(\" \".join(sys.argv[1:]))\\n"
                "open(d + \"/bin/mini-facts\", \"w\").close()\\nos.chmod(d + \"/bin/mini-facts\", 0o755)\\n')\n"
                "os.chmod(sys.argv[3] + '/bin/python', 0o755)\n")
    os.chmod(os.path.join(fake, "python3"), 0o755)

    def fixture(repo):
        """a base with the parser-backed mini.toml at 1.0.0 and a head (checked out) that bumps it to 6.6.6."""
        def git(*a):
            return subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "-c",
                                   "commit.gpgsign=false", *a], check=True, capture_output=True, text=True,
                                  env=dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)).stdout
        git("init", "-q", "-b", "main")
        os.makedirs(os.path.join(repo, ".ekit", "adapters"))
        shas = []
        for v in ("1.0.0", "6.6.6"):
            with open(os.path.join(repo, ".ekit", "adapters", "mini.toml"), "w") as f:
                f.write(PARSER.format(v=v))
            git("add", "-A")
            git("commit", "-q", "-m", v)
            shas.append(git("rev-parse", "HEAD").strip())
        return {"BASE_SHA": shas[0]}

    rc, out, genv, _, _ = install_run(d, None, extra_env={"PATH": fake + os.pathsep + os.environ["PATH"]}, caller=fixture)
    prefix = os.path.join(home, "pip", "mini-facts")
    try:
        with open(os.path.join(prefix, "1.0.0", "pip.log")) as f:
            pip_log = f.read()
        with open(os.path.join(prefix, "1.0.0", "venv-cwd")) as f:
            venv_cwd, cwd_files = f.read().split("|")
    except (OSError, ValueError) as e:
        pip_log, venv_cwd, cwd_files = str(e), "", "?"
    check("parser install: on the real engine, the base's [parser] installs (the PR's changed version never does)",
          rc == 0 and pip_log == "-m pip install mini-facts==1.0.0" and genv == [f"EKIT_PARSER_HOME={home}"]
          and os.access(os.path.join(prefix, "1.0.0", "bin", "mini-facts"), os.X_OK)
          and sorted(os.listdir(prefix)) == ["1.0.0", "1.0.0.install.json"], str((rc, out, pip_log)))
    check("parser install: on the real engine, each step runs in a fresh empty dir under the runner's temp dir (not the "
          "checkout)", os.path.dirname(venv_cwd) == os.path.join(d, "tmp") and cwd_files == ""
          and os.path.basename(venv_cwd).startswith("ekit-parser-install-"), str((venv_cwd, cwd_files)))
    rc, out, _, _, _ = install_run(d, None, extra_env={"STACK": "python"}, caller=fixture)
    check("parser install: on the real engine, a built-in stack installs nothing", rc == 0 and not os.path.exists(home)
          and "install:" not in out, str((rc, out)))

# ---- ekit's own caller ----
SW = ".github/workflows/mech-review-self.yml"
S = read(SW)
check("self: file exists", S is not None, SW)
S = S or []
son = block(S, "on", 0) or []
check("self: on pull_request", "pull_request" in child_keys(son), str(child_keys(son)))
check("self: no pull_request_target", "pull_request_target" not in child_keys(son))
sperm = block(S, "permissions", 0) or []
sperm_map = {k: value(sperm, k) for k in child_keys(sperm)}
check("self: permissions exactly contents read + pull-requests write",
      sperm_map == {"contents": "read", "pull-requests": "write"}, str(sperm_map))
sjobs = block(S, "jobs", 0) or []
local = [k for k in child_keys(sjobs) if value(block(sjobs, k) or [], "uses") == "./.github/workflows/mech-review.yml"]
check("self: exactly one job calls the local reusable workflow", len(local) == 1, str(local))
if local:
    w = block(block(sjobs, local[0]) or [], "with") or []
    # ekit's own code is python: on the rust stack no file of it was production code, so R1 and R3 never ran
    check("self: stack python (the kit's own language)", value(w, "stack") == "python", str(value(w, "stack")))
    # the scenarios' fixtures are test support, not production code (#26: a fake tool there took R3's 40 slots)
    tp = [l.strip() for l in (block(w, "test-paths") or []) if l.strip()]
    check("self: test-paths tests/** and .ekit/scenarios/**",
          value(w, "test-paths") == "|" and tp == ["tests/**", ".ekit/scenarios/**"], str((value(w, "test-paths"), tp)))
    check("self: protected-paths .github/**", value(w, "protected-paths") == ".github/**",
          str(value(w, "protected-paths")))

# ---- #46 docs: the baseline runs once; a set mutant-timeout does not cap it ----
check("workflow text: a set mutant-timeout no longer caps the baseline", "also caps the baseline" not in text(W),
      [l for l in W if "caps the baseline" in l])
check("docs: the baseline job is named in the jobs list", "`baseline`" in docs_text, "")
check("docs: a set mutant-timeout does not cap the baseline", "also caps the baseline" not in docs_text, "")

# ---- #53: the R2 guard passes the issues the PR body closes as --linked-issue ----
import subprocess
import textwrap
wf = "\n".join(W)
gi = wf.index("      - name: R2 guard")
gj = wf.index("        run: |\n", gi) + len("        run: |\n")
step = textwrap.dedent(wf[gj:wf.index("\n      - name: ", gj)])
genv = wf[gi:gj]
check("guard: PR_BODY comes through env, never into run:", "PR_BODY: ${{ github.event.pull_request.body }}" in genv
      and "github.event.pull_request.body" not in step, genv)
check("guard: no new permission (the body is in the event payload)", "issues:" not in text(W)[:text(W).index("jobs:")], "")
with tempfile.TemporaryDirectory() as ws:
    os.makedirs(os.path.join(ws, "ekit", "scripts"))
    with open(os.path.join(ws, "ekit", "scripts", "mech-review.py"), "w") as f:  # stub engine: prints its linked issues
        f.write("import sys\na = sys.argv[1:]\nprint(' '.join(a[i + 1] for i, x in enumerate(a) if x == '--linked-issue'))\n")
    def linked(body):
        env = dict(os.environ, GITHUB_WORKSPACE=ws, BASE_SHA="b", HEAD_SHA="h", STACK="python", PROJECT_DIR=".",
                   TEST_PATHS="tests/**", PROTECTED_PATHS=".github/**", REPO="o/r", PR_BODY=body)
        subprocess.run(["bash", "-c", step], cwd=ws, env=env, capture_output=True, text=True)
        out = os.path.join(ws, "mech-review.json")
        return open(out).read().strip() if os.path.exists(out) else None
    for body, want in (("Closes #53", "53"), ("Fixes #53\nresolves: #61\nCLOSED #53", "53 61"),
                       ("closes o/r#7, fixes https://github.com/o/r/issues/8", "7 8"),
                       ("closes x/y#9, fixes https://github.com/x/y/issues/10", ""),
                       ("See #53; disclose #6; closes #0", ""), ("", ""), ("Closes #5 $(echo pwned) `echo pwned`", "5"),
                       # GitHub reads no closing keyword in code or a comment: an example in the body links nothing
                       ("Closes #1\n`Fixes #53` / `resolves: #61`\n```\ncloses #7\n```\n~~~\nfixes #8\n~~~\n<!-- closes #9 -->",
                        "1"), ("``closes #3`` and `` fixes #4 ``", "")):
        got = linked(body)
        check(f"guard: body {body!r} links {want or 'nothing'}", got == want, repr(got))

# ---- #116: the tests workflow runs ci-local's scenarios step on every PR ----
# EKIT_TESTS_WORKFLOW: another copy of tests.yml to check (a proposed edit, before it lands); default the repo's
TWP = os.environ.get("EKIT_TESTS_WORKFLOW") or os.path.join(ROOT, ".github", "workflows", "tests.yml")
with open(TWP) as f:
    T = f.read().splitlines()
ton = block(T, "on", 0) or []
check("tests: on pull_request", "pull_request" in child_keys(ton), str(child_keys(ton)))
tjobs = block(T, "jobs", 0) or []
sc = block(tjobs, "scenarios", 2)
check("tests: a scenarios job", sc is not None, f"jobs: {sorted(child_keys(tjobs))} in {TWP}")
sc = sc or []
sct = text(sc)
check("tests scenarios: on ubuntu-latest", value(sc, "runs-on") == "ubuntu-latest", str(value(sc, "runs-on")))
check("tests scenarios: no continue-on-error (a failed scenario is a red job)", "continue-on-error" not in sct, sct)
check("tests scenarios: checks out the PR", "uses: actions/checkout@v4" in sct, sct)
# an `if:` on the job or on any of its steps can skip the scenarios on a PR and leave the check green
check("tests scenarios: no `if:` on the job or any step (nothing skips it on a PR)",
      not [l for l in sc if re.match(r"\s*(- )?if\s*:", l)], str([l for l in sc if "if" in l]))
# ci-local resolves --base origin/main: a shallow checkout has no such ref (exit 2, a false red)
cko = next((n for n, l in enumerate(sc) if l.strip().lstrip("- ") == "uses: actions/checkout@v4"), None)
ckw = block(sc[cko:] if cko is not None else [], "with") or []
check("tests scenarios: checkout fetch-depth 0 (ci-local resolves origin/main)", value(ckw, "fetch-depth") == "0",
      str(ckw))
check("tests scenarios: installs strace", re.search(r"apt-get install -y( -qq)? strace\b", sct) is not None, sct)
check("tests scenarios: unshare -n for the runner's user (a user namespace, its own uid mapped)",
      "kernel.apparmor_restrict_unprivileged_userns=0" in sct and "unshare --map-current-user" in sct
      and '>> "$GITHUB_PATH"' in sct, sct)
check("tests scenarios: installs a pinned uv and uv's Python 3.9",
      re.search(r"pipx install uv==\d+\.\d+\.\d+\n", sct + "\n") is not None and "uv python install 3.9" in sct, sct)
runs = [l.strip() for l in sc if l.strip().startswith(("run:", "- run:"))]
want_run = "run: python3 -I scripts/ci-local.py --step scenarios --unrunnable-ok"
check("tests scenarios: its last step runs ci-local's scenarios step, a missing tool alone not red",
      runs[-1:] == [want_run], str(runs))
check(f"{os.path.basename(TWP)}: every ${{{{ }}}} line is an allowed non-shell key", interpolations(T) == [],
      str(interpolations(T)))

# ---- #109: the suite job caches Maven's downloads (~/.m2), keyed on the Java fixture poms (#22's reference tests) ----
suite = block(tjobs, "suite", 2) or []
s_steps = all_steps(suite)
m2 = [st for st in s_steps if any(l.startswith("uses: actions/cache") for l in st)]
m2s = m2[0] if len(m2) == 1 else []
check("tests suite (#109): one cache step, actions/cache pinned as the reusable workflow pins it",
      len(m2) == 1 and "uses: actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830 # v4.3.0" in m2s, str(m2))
check("tests suite (#109): the cache holds ~/.m2/repository, Maven's download dir",
      [l for l in m2s if l.startswith("path:")] == ["path: ~/.m2/repository"], str(m2s))
_m2key = next((l[len("key:"):].strip() for l in m2s if l.startswith("key:")), "")
_hf = re.fullmatch(r"\$\{\{ runner\.os \}\}-m2-\$\{\{ hashFiles\(((?:'[^']+'(?:, )?)+)\) \}\}", _m2key)
_globs = re.findall(r"'([^']+)'", _hf.group(1)) if _hf else []


def glob_re(g):
    """an actions/glob pattern as a regex: ** any number of folders, * and ? within one."""
    out, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            out, i = out + "(?:[^/]+/)*", i + 3
        elif g[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif g[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(g[i]), i + 1
    return re.compile(out)


_tracked = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True).stdout.splitlines()
_poms = [p for p in _tracked if p.startswith("tests/fixtures/") and re.fullmatch(r"pom\.xml(\.r0)?", p.rsplit("/", 1)[-1])]
check("tests suite (#109): the Maven cache key is the runner OS and a hash of the Java fixture poms, every one of them "
      "(the .r0 ones too) and nothing but poms",
      _hf is not None and len(_poms) >= 4 and all(any(glob_re(g).fullmatch(p) for g in _globs) for p in _poms)
      and all(re.fullmatch(r"pom\.xml(\.r0)?", g.rsplit("/", 1)[-1]) for g in _globs)
      and all(g.startswith("tests/fixtures/") for g in _globs), str((_m2key, _globs, _poms)))
check("tests suite (#109): an older Maven cache is restored when the poms changed (restore-keys by OS)",
      "restore-keys: ${{ runner.os }}-m2-" in m2s, str(m2s))
_snames = [st[0] for st in s_steps]
check("tests suite (#109): the Maven cache step has no if: (nothing skips it)",
      m2s != [] and not [l for l in m2s if re.match(r"if\s*:", l)], str(m2s))
check("tests suite (#109): the Maven cache before the suite runs",
      m2s != [] and "name: tests/run.sh" in _snames and _snames.index(m2s[0]) < _snames.index("name: tests/run.sh"),
      str(_snames))
check("tests suite (#109): the pom glob matcher is live (a pom outside the globs is not matched)",
      glob_re("tests/fixtures/**/pom.xml").fullmatch("tests/fixtures/java/base/pom.xml") is not None
      and glob_re("tests/fixtures/**/pom.xml").fullmatch("tests/fixtures/pom.xml") is not None
      and glob_re("tests/fixtures/**/pom.xml").fullmatch("tests/fixtures/a/pom.xml.r0") is None
      and glob_re("tests/fixtures/*/pom.xml").fullmatch("tests/fixtures/a/b/pom.xml") is None)
import subprocess
helped = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "scripts", "ci-local.py"), "--help"],
                        capture_output=True, text=True)
check("tests scenarios: ci-local takes the job's options", helped.returncode == 0 and "--step" in helped.stdout
      and "--unrunnable-ok" in helped.stdout and "scenarios" in helped.stdout, helped.stdout + helped.stderr)

print("")
sys.exit(1 if FAILS else 0)
PY
