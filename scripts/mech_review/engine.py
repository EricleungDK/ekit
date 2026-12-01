"""Mechanical review engine: runs the checks a subcommand asks for and builds the contract envelope."""
import os

import copy

from . import adapter_file, cochange, dormant as dormant_mod, mutants, mutation_tool, r0 as r0_mod, r0_runtime, red, report, stack_plan
from . import gitio
from .gitio import Review, merge_base
from .r2 import r2, stack_free
from .report import CHECKS, envelope, finalize
from .stack import ADAPTERS

# test paths the core adds for every stack (#20): scenarios are test code whatever the caller's test-paths say
CORE_TEST_PATHS = (".ekit/scenarios/**",)


def test_paths(globs):
    """the caller's test globs plus CORE_TEST_PATHS (once each)."""
    globs = list(globs)
    return globs + [g for g in CORE_TEST_PATHS if g not in globs]


def prove(stack, test_globs, adapter=None, adapter_path=None, fixtures_dir=None, parser_hold=r0_mod.NO_BASE):
    """R0's static half for one adapter: (check, raw entries). adapter: an adapter file's Adapter (adapter_path its file,
    read again as bytes for the malformed cases), else the built-in ADAPTERS[stack]. fixtures_dir: the fixture dir, else
    the adapter file's (beside it) or the built-in's. r0.FixtureError: a fixture dir that does not read."""
    raw = None
    if adapter is not None and adapter_path is not None:
        with open(adapter_path, "rb") as f:
            raw = f.read()
    if fixtures_dir is None:
        fixtures_dir = r0_mod.adapter_fixtures(adapter_path) if adapter_path else r0_mod.builtin_fixtures(stack)
    return r0_mod.static(adapter or ADAPTERS[stack](), r0_mod.load_fixtures(fixtures_dir), test_paths(test_globs),
                         adapter_raw=raw, where=adapter_path or "", parser_hold=parser_hold)


def r0(repo, base_ref, head_ref, stack, test_globs, adapter=None, adapter_path=None, fixtures_dir=None, head_copy=None):
    """The `r0` subcommand: R0's static half as an envelope (the other checks skipped, `not run by r0`). head_copy
    (#136): a dir holding the PR's copy of the repo's adapter file and fixtures at adapter_path (the cwd holds the
    base's): the PR changed them, so that copy is proved too (r0_mod.with_head)."""
    base, head, mb = merge_base(repo, base_ref, head_ref)
    # a parser-backed adapter's command runs only when it is the base branch's (#27): never one the PR wrote, and
    # never with a word inside the reviewed checkout, in R0's own throwaway repos too
    if hasattr(adapter, "in_checkout"):
        adapter = adapter.in_checkout(repo)
    check, raw = prove(stack, test_globs, adapter, adapter_path, fixtures_dir,
                       r0_mod.parser_hold(repo, mb, adapter, adapter_path))
    if head_copy is not None:
        check, raw = _head_proof(repo, mb, head, stack, test_globs, adapter_path, head_copy, fixtures_dir, (check, raw))
    raw += _edit_rules(repo, mb, head, check, [adapter_path] if adapter_path else []) + _rule_proof(repo, head, check)
    checks = {c: {"status": "skipped", "note": "not run by r0"} for c in CHECKS}
    checks["R0"] = check
    return envelope(base, head, finalize(raw), checks)


def _head_proof(repo, mb, head, stack, test_globs, path, root, fixtures_dir, base):
    """(check, raw entries): R0's static half of the base's copy (base) and of the PR's copy of the repo's adapter file
    (path, written under root with its fixtures), joined by r0_mod.with_head, plus the fixture-loosening entry
    (r0_mod.loosened). A PR copy that does not load, names another stack or whose fixture dir does not read fails its
    proof, never R0. --fixtures (fixtures_dir) proves the base copy only: the PR's copy is proved on its own fixtures."""
    full = os.path.join(root, *path.split("/"))
    base_fx = os.path.abspath(fixtures_dir or r0_mod.adapter_fixtures(path))
    try:
        with open(full, "rb") as f:
            raw = f.read()
        mine = adapter_file.loads(raw, path)
        if mine.name != stack:
            raise adapter_file.AdapterFileError(f"adapter file {path} describes stack `{mine.name}`, not `{stack}`")
        fx = r0_mod.load_fixtures(r0_mod.adapter_fixtures(full))
    except OSError:
        got, loose = (r0_mod.head_failed(f"the PR deletes {path}", stack), []), []
    except (adapter_file.AdapterFileError, r0_mod.FixtureError) as e:
        got, loose = (r0_mod.head_failed(f"the PR's copy does not read: {e}", stack), []), []
    else:
        if hasattr(mine, "in_checkout"):
            mine = mine.in_checkout(repo)
        hold = r0_mod.head_parser_hold(repo, mb, mine, path, raw)
        globs = test_paths(test_globs)
        got = r0_mod.static(mine, fx, globs, adapter_raw=raw, where=path, parser_hold=hold)
        loose = []
        try:
            base_fixtures = r0_mod.load_fixtures(base_fx)
        except r0_mod.FixtureError:
            base_fixtures = None
        if hold is None and base_fixtures is not None and fx is not None and fx != base_fixtures._replace(where=fx.where):
            on_base = r0_mod.static(mine, base_fixtures, globs, adapter_raw=raw, where=path)[0]
            loose = r0_mod.loosened(got[0], on_base, fx, base_fixtures, r0_mod.adapter_fixtures(path))
    sole = r0_mod.adapter_only(r0_mod.pr_paths(repo, mb, head), path)
    check, raw_entries = r0_mod.with_head(base, got, sole, path)
    if loose:
        check["status"] = "fail"
        check["note"] += "; a person decides: " + r0_mod.FIXTURE
    return check, raw_entries + loose


def _rule_proof(repo, head, check):
    """R0's co-change part (#85, cochange.prove) folded into the static half's check: the worse status, its note and
    cases (under `co-change`); its entries, raw. It sets no `blocks`: a rule's proof is not the adapter's."""
    part, raw = cochange.prove(repo, head)
    if part is not None:
        check["status"] = min(check["status"], part["status"], key=r0_mod.ORDER.index)
        check["note"] += "; " + part["note"]
        check["co-change"] = part["cases"]
    return raw


def _edit_rules(repo, mb, head, check, adapter_paths):
    """R0's editing rules on mb..head: the needs-human entry, if any; it fails the R0 check (it blocks nothing)."""
    out = r0_mod.editing(repo, mb, head, [p for p in adapter_paths if not os.path.isabs(p)])
    if out:
        check["status"] = "fail"
        check["note"] += "; a person decides: " + "; ".join(r0_mod.reasons(out[0]))
    return out


def dormant(repo, base_ref, head_ref, note, step, protected_globs=()):
    """A step on the dormant leg (#137): the checks that need a stack n/a with note (dormant.checks), and the rules
    that need none judging as on any stack: R2's protected-path and co-change rules (the base's) when the step runs R2,
    R0's editing rules and co-change proof when it runs R0."""
    base, head, mb = merge_base(repo, base_ref, head_ref)
    checks = dormant_mod.checks(note, step)
    raw = []
    if "R0" in dormant_mod.OWNS[step]:
        raw += _edit_rules(repo, mb, head, checks["R0"], []) + _rule_proof(repo, head, checks["R0"])
    if "R2" in dormant_mod.OWNS[step]:
        own = stack_free(repo, mb, head, list(protected_globs), cochange.at(repo, base))
        if own:
            fails = sum(1 for e in own if e["severity"] == "fail")
            checks["R2"] = {"status": "fail" if fails else "n/a",
                            "note": f"{fails} fail, {len(own) - fails} confirm from the rules that need no stack; {note}"}
        raw += own
    return envelope(base, head, finalize(raw), checks)


def plan(repo, base_ref, head_ref, stack, test_globs):
    """Does the mutants job run (git only, no toolchain): only when a production file changed. How many shards is the
    baseline step's answer (#46)."""
    base, head, mb = merge_base(repo, base_ref, head_ref)
    return {"run": bool(red.prod_changes(Review(repo, mb, head, ADAPTERS[stack](), test_paths(test_globs))))}


def baseline(repo, base_ref, head_ref, stack, test_globs, mutants_cmd=None, mutation_budget=None, shards=4, project_dir=".",
             max_mutants=mutants.DEFAULT_MAX_MUTANTS, stats_out=None):
    """The baseline step (#46): the mutants job's plan and its one baseline run. Envelope with the R3 check and the
    run decision: run, count (shards), mutants, timeout (the derived per-mutant seconds). Git only for the file-sharded
    stacks; rust runs cargo-mutants' unmutated baseline once."""
    base, head, mb = merge_base(repo, base_ref, head_ref)
    p = mutants.baseline(Review(repo, mb, head, ADAPTERS[stack](), test_paths(test_globs), project_dir), mutants_cmd,
                         mutation_budget, shards, max_mutants=max_mutants, stats_out=stats_out)
    checks = {c: {"status": "skipped", "note": "not run by baseline"} for c in CHECKS}
    checks["R3"] = p["check"]
    env = envelope(base, head, p["entries"], checks)
    env.update({"run": p["run"], "count": p["count"], "mutants": p["mutants"], "timeout": p["timeout"]})
    return env


# which checks each subcommand runs; the rest are reported skipped with the subcommand named
WHICH = {"r2": ("R2",), "red": ("R1", "R4"), "all": ("R0", "R1", "R2", "R4"), "mutants": ("R3",)}


def run(repo, base_ref, head_ref, stack, test_globs, protected_globs=(), which="r2", agent_prefix=None,
        head_branch=None, test_cmd=None, runner=None, mutants_cmd=None, mutation_budget=None, shard=None,
        mutant_timeout=None, mutant_runner=None, project_dir=".", adapter=None,
        max_mutants=mutants.DEFAULT_MAX_MUTANTS, fixtures_dir=None, r0=None, linked_issues=(), stats_in=None):
    """stats_in (#130): mutants, python: the baseline's stats dir (mutants.run).
    linked_issues: the issue numbers the PR closes, for R2's spec-reversed removal (#53).
    adapter: an Adapter instance (from an adapter file, --adapter) used in place of the built-in ADAPTERS[stack].
    `all` runs R0's static half first (#20); when it fails, the checks it blocks (r0.BLOCKS) that ran are n/a (their
    entries kept, marked `blocked`). r0 (#21, `--r0`): {dir, fixtures, raw, path, target_os}: red and all also run the
    runtime half's run part, mutants (shard 0) its R3 control, each unless dir holds a pass for its fingerprint; a
    failed part blocks the checks it proves (r0_runtime.BLOCKS) as the static half does."""
    if adapter is not None and adapter.name != stack:  # the stack a result names is the adapter that judged it
        raise ValueError(f"stack `{stack}` is not the adapter's (`{adapter.name}`)")
    cache = r0_runtime.Cache(r0["dir"] if r0 else None)
    try:
        return _run(repo, base_ref, head_ref, stack, test_globs, protected_globs, which, agent_prefix, head_branch,
                    test_cmd, runner, mutants_cmd, mutation_budget, shard, mutant_timeout, mutant_runner, project_dir,
                    adapter, max_mutants, fixtures_dir, r0, cache, linked_issues, stats_in)
    finally:
        cache.close()  # only the verdicts this run decided stay in the cache dir (#21 review B1)


def _run(repo, base_ref, head_ref, stack, test_globs, protected_globs, which, agent_prefix, head_branch, test_cmd,
         runner, mutants_cmd, mutation_budget, shard, mutant_timeout, mutant_runner, project_dir, adapter, max_mutants,
         fixtures_dir, r0, cache, linked_issues=(), stats_in=None):
    base, head, mb = merge_base(repo, base_ref, head_ref)
    rv = Review(repo, mb, head, adapter or ADAPTERS[stack](), test_paths(test_globs), project_dir)
    want = WHICH[which]
    rt_part = head_rt = None
    if r0 is not None and (which in ("red", "all") or (which == "mutants" and mutants.shard_index(shard)[0] == 0)):
        # the part's cache hit is read here, before R1, R4 or R3 run any PR code (#21 review B1)
        rt_rv = rv._replace(adapter=_on_os(rv.adapter, r0["target_os"]))
        rt_part = "r3" if which == "mutants" else "run"
        prepared = r0_runtime.prepare(rt_rv, rt_part, cache, test_cmd, mutants_cmd, r0["fixtures"], r0["raw"])
        head_rt = _head_prepare(rt_rv, rt_part, cache, test_cmd, mutants_cmd, r0)
    checks = {c: {"status": "skipped", "note": f"not run by {which}"} for c in CHECKS}
    raw = []
    if "R0" in want:
        # an --adapter file is proved as `r0 --adapter` proves it (#22): its bytes, its fixtures beside it unless a
        # built-in of its name ships some (ts.toml keeps the ts fixtures)
        checks["R0"], more = prove(stack, test_globs, adapter, getattr(adapter, "source_path", None),
                                   fixtures_dir or r0_mod.builtin_fixtures(stack))
        raw += more + _edit_rules(repo, mb, head, checks["R0"], []) + _rule_proof(repo, head, checks["R0"])
    if "R2" in want:
        own = r2(rv, list(protected_globs), cochange.at(repo, base), linked_issues)  # the base branch's rules judge the PR (#83)
        fails = sum(1 for e in own if e["severity"] == "fail")  # R2's own: R0's entries before it are not R2's (#85)
        checks["R2"] = {"status": "fail" if fails else "pass", "note": f"{fails} fail, {len(own) - fails} confirm"}
        raw += own
    if "R1" in want or "R4" in want:
        cmd = test_cmd  # None: each checkout resolves its stack's command (red.r1/r4)
        run_test = runner or red.default_runner()
    if "R1" in want:
        checks["R1"], more = red.r1(rv, head_branch, agent_prefix, cmd, run_test)
        raw += more
    if "R4" in want:
        checks["R4"], more = red.r4(rv, cmd, run_test)
        raw += more
    if which == "all":
        checks["R3"] = {"status": "skipped", "note": "not run by all: R3 runs only in the mutants subcommand (CI job mutants)"}
    r3 = []
    if "R3" in want:
        r3_of = mutation_tool if getattr(rv.adapter, "from_file", False) else mutants  # a file's own tool (#107)
        kw = {} if r3_of is mutation_tool else {"stats_in": stats_in}  # a declared tool keeps no mutmut stats (#130)
        checks["R3"], r3 = r3_of.run(rv, mutants_cmd, mutation_budget, shard, mutant_timeout, mutant_runner,
                                     max_mutants=max_mutants, **kw)
    if rt_part is not None:
        if rt_part == "r3":
            part, more = r0_runtime.r3_part(rt_rv, mutants_cmd, mutation_budget, r0["fixtures"], r0["raw"], prepared,
                                            r0["path"])
        else:
            part, more = r0_runtime.run_part(rt_rv, runner or red.default_runner(), test_cmd, r0["fixtures"],
                                             r0["raw"], prepared, r0["path"])
        part, more = _head_part(head_rt, (part, more), rt_part, runner or red.default_runner(), test_cmd, mutants_cmd,
                                mutation_budget, r0["path"])
        checks["R0"] = r0_mod.combine([checks["R0"], part]) if "R0" in want else part
        raw += more
    entries = sorted(finalize(raw) + r3, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"]))
    if "R0" in checks:  # a failed R0 makes the checks it blocks n/a; their entries stay, marked, and still count
        stop = r0_mod.blocked(checks["R0"], checks)
        checks.update(stop)
        entries = r0_mod.mark(entries, stop)
    env = envelope(base, head, entries, checks)
    if "R3" in want:  # which shard this result is, and its cap (#42), and which stack and folder it ran for (#62)
        k, _, n = (shard or "0/1").partition("/")
        env["shard"] = {"k": int(k), "n": int(n), "max_mutants": max_mutants}
        env["stack"] = {"stack": stack, "project_dir": project_dir}
    return env


def mutants_file(rv, mutants_cmd, budget, shard, mutant_timeout, r0=None):
    """R3 through an adapter file (#19, mutation_tool.run) and, with r0 on shard 0, R0's R3 control (#21): its cache hit
    read before the tool runs PR code, a failed control blocking R3. ({check: result}, finalized entries). A declared
    tool lists no mutant before its run, so max-mutants does not apply (mutation_tool's note says so)."""
    cache = r0_runtime.Cache(r0["dir"] if r0 else None)
    try:
        own = r0 is not None and mutants.shard_index(shard)[0] == 0
        rt_rv = rv._replace(adapter=_on_os(rv.adapter, r0["target_os"])) if own else None
        prepared = r0_runtime.prepare(rt_rv, "r3", cache, None, mutants_cmd, r0["fixtures"], r0["raw"]) if own else None
        head_rt = _head_prepare(rt_rv, "r3", cache, None, mutants_cmd, r0) if own else None
        check, ents = mutation_tool.run(rv, mutants_cmd, budget, shard, mutant_timeout)
        checks = {"R3": check}
        if own:
            checks["R0"], more = r0_runtime.r3_part(rt_rv, mutants_cmd, budget, r0["fixtures"], r0["raw"], prepared,
                                                    r0["path"])
            checks["R0"], more = _head_part(head_rt, (checks["R0"], more), "r3", None, None, mutants_cmd, budget,
                                            r0["path"])
            stop = r0_mod.blocked(checks["R0"], checks)
            checks.update(stop)
            ents = r0_mod.mark(ents + finalize(more), stop)
        return checks, ents
    finally:
        cache.close()


def _head_prepare(rt_rv, part, cache, test_cmd, mutants_cmd, r0):
    """the head proof's runtime inputs (#136): (r0["head"], its Review or None, its prepared part or None), read before
    any PR code runs as the base's part is; None when the PR changes neither the adapter file nor its fixtures. A PR
    copy that does not read, or whose [parser] is not the base's, runs nothing."""
    h = r0.get("head")
    if h is None:
        return None
    if h.get("adapter") is None or h.get("held"):
        return h, None, None
    hrv = rt_rv._replace(adapter=_on_os(h["adapter"], r0["target_os"]))
    return h, hrv, r0_runtime.prepare(hrv, part, cache, test_cmd, mutants_cmd, h["fixtures"], h["raw"])


def _head_part(head_rt, base, part, runner, test_cmd, mutants_cmd, budget, path):
    """(check, raw entries) of a runtime part proved on the base's copy (base) and, with head_rt, on the PR's copy,
    joined by r0_mod.with_head as the static half's are."""
    if head_rt is None:
        return base
    h, hrv, prepared = head_rt
    if h.get("held"):
        mine = ({"status": "unproven", "note": f"runtime half ({part}): not run: {h['held']}", "half": "runtime",
                 "part": part, "cases": [], "held": h["held"]}, [])
    elif hrv is None:
        mine = ({"status": "fail", "note": f"runtime half ({part}): {h['error']}", "half": "runtime", "part": part,
                 "cases": []}, [])
    elif part == "r3":
        mine = r0_runtime.r3_part(hrv, mutants_cmd, budget, h["fixtures"], h["raw"], prepared, path)
    else:
        mine = r0_runtime.run_part(hrv, runner, test_cmd, h["fixtures"], h["raw"], prepared, path)
    return r0_mod.with_head(base, mine, h["sole"], path)


def _on_os(adapter, target_os):
    """the adapter with the stack's target OS as resolve settles it (the plan entry's first): R0's runtime half runs
    only there (#21)."""
    if not target_os or adapter.target_os == target_os:
        return adapter
    adapter = copy.copy(adapter)
    adapter.target_os = target_os
    return adapter


def drift(repo, base_ref, head_ref, now=None):
    """The drift check (#56) as an envelope: check D and at most one `fail` entry (class adapter-fix) naming every
    manifest no plan entry covers; D's messages (planned, retiring and vanished stacks) ride in checks.D.messages.
    No plan on base or head: no D at all, nothing else changes. stack_plan.PlanError: a bad plan (usage error)."""
    base = gitio.resolve(repo, base_ref)
    head = gitio.resolve(repo, head_ref)
    checks = {c: {"status": "skipped", "note": "not run by drift"} for c in CHECKS}
    has_plan, note, uncovered, messages = stack_plan.check_pr(repo, base, head, now)
    entries = finalize([stack_plan.drift_entry(uncovered)]) if uncovered else []
    if has_plan:
        checks["D"] = {"status": "fail" if uncovered else "pass", "note": note, "messages": messages}
    return envelope(base, head, entries, checks)


def drift_error(repo, base_ref, head_ref, error):
    """The drift result of a plan that does not read (stack_plan.PlanError, e.g. no tomllib): D fails with one CI entry
    naming the error. A CI entry is not waivable: the plan is fixed in a PR of its own, which its own plan judges. Written
    beside the usage error (exit 2), so no reader takes a missing result for a repo with no plan."""
    base = gitio.resolve(repo, base_ref)
    head = gitio.resolve(repo, head_ref)
    checks = {c: {"status": "skipped", "note": "not run by drift"} for c in CHECKS}
    checks["D"] = {"status": "fail", "note": f"the stack plan does not read: {error}", "messages": []}
    e = report.entry("CI", stack_plan.PATH, 0, "drift:bad-plan", "adapter-fix", "fail",
                     f"the stack plan does not read: {error}",
                     f"fix the named entry and field in {stack_plan.PATH}, in a PR that edits only the plan or its adapter "
                     f"files (its own plan judges it)", "deleting the plan or the entry to make the check pass")
    return envelope(base, head, finalize([e]), checks)
