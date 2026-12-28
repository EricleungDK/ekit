"""Merge the job results into one envelope for the sticky comment, and the mutants shards into the mutants job result.

Each job owns its checks: r2 owns R2, red owns R1 and R4, mutants owns R3, drift owns D (#56: there only when the repo
has a stack plan, so a drift result without it adds nothing), r0 owns R0 (#20: a failed R0 makes the checks it blocks
n/a; their entries stay, marked `blocked`, and still count); a CI entry in a job's result is kept too. A job with no usable result (missing,
unreadable, or for another head) fails the checks it owns and adds one CI entry naming it, so a crash in one job
never hides the other job's entries. A job that was not run (no production file changed) is simply absent: its
checks stay skipped. Several stacks (#17): each stack's results merge apart, then combine_stacks reports them as one.
R0's runtime half (#21) rides in the red and mutants results beside their own checks: each part is combined with the
guard's static half into one R0 (r0.combine), and its entries are kept.
"""
import hashlib
import json

from .report import ALL, CHECKS, entry, envelope, finalize
from .mutants import RISK_KEYS, partial_entry, risk_note, risk_of
from .r0 import blocked, combine, mark

OWNS = {"r2": ("R2",), "red": ("R1", "R4"), "mutants": ("R3",), "drift": ("D",), "r0": ("R0",)}
RUNTIME = ("red", "mutants")  # the jobs whose result may hold a part of R0's runtime half (#21)


def _own(env, owned, runtime):
    """A job's entries that reach the merged result: those of its checks, and R0's when it ran the runtime half."""
    # a job's own CI entries (the mutants merge: a missing or mismatched shard, #42) reach the comment too
    return [e for e in env["entries"] if e["check"] in owned or e["check"] == "CI"
            or (runtime and e["check"] == "R0")]


def merge(parts, reasons):
    """parts: {job: envelope or None}, reasons: {job: why it has no envelope}. At least one envelope is present."""
    present = [env for env in parts.values() if env is not None]
    if not present:
        raise ValueError("merge needs at least one envelope")
    first = present[0]
    checks = {c: {"status": "skipped", "note": "not run by any job"} for c in CHECKS}
    checks["R3"] = {"status": "skipped", "note": "not run: no production file changed"}
    kept, ci, rt_parts = [], [], []
    for job, env in parts.items():
        owned = OWNS[job]
        if env is None:
            why = reasons.get(job, "no usable result")
            for c in owned:
                checks[c] = {"status": "fail", "note": f"no result from {job} job: {why}"}
            ci.append(entry("CI", "", 0, f"no-result:{job}", "env", "fail",
                            f"{job} job produced no result: {why}",
                            "see the job log; the checks it owns did not run", "a merged result without that job"))
            continue
        for c in owned:
            if c in CHECKS or c in env["checks"]:  # an optional check (D) a job did not report stays out
                checks[c] = env["checks"][c]
        runtime = job in RUNTIME and "R0" in env["checks"]  # R0's runtime half, from the jobs that run it (#21)
        if runtime:
            rt_parts.append(env["checks"]["R0"])
        kept += _own(env, owned, runtime)
    if rt_parts:
        checks["R0"] = combine([checks.get("R0")] + rt_parts)
    # a failed R0 (#20) blocks the checks that read tests through the adapter, whichever job ran them: n/a, cause named
    # (one no job ran stays skipped); their entries stay and count, marked
    stop = blocked(checks.get("R0") or {}, checks)
    checks.update(stop)
    kept = mark(kept, stop)
    ci = finalize(ci)
    entries = sorted(kept + ci, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"]))
    return envelope(first["base"], first["head"], entries, checks)


def load_envelope(path):
    """The envelope dict at path, or None if missing, unreadable or not an envelope."""
    try:
        with open(path) as fh:
            env = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(env, dict) or not all(k in env for k in ("head", "summary", "entries", "checks")):
        return None
    return env


MUT_SUMS = ("mutant_build_s", "mutant_test_s")  # summed over the shards
BASE_KEYS = ("baseline_build_s", "baseline_test_s")  # measured once, by the baseline step (#46)
FIXED = "listing_s"  # each shard's listing step, its stats run in it when it had none handed over (#130): summed


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _values(reported, key, untested=None):
    """The key's seconds, one per shard, or none at all when a shard did not report them. untested: what a shard that
    tested nothing counts as when it does not."""
    vals = [(t or {}).get(key, untested if n == 0 else None) for _, t, n in reported]
    return vals if all(_num(v) for v in vals) else []


def _sums(items, reported, tested):
    """combine_timing's numbers over the shards: none unless every shard reported."""
    out = {}
    if reported and len(reported) == len(items):
        for key in MUT_SUMS:
            vals = _values(reported, key, 0.0)
            if vals:
                out[key] = round(sum(vals), 2)
        fixed = _values(reported, FIXED)
        if fixed:  # a shard that does not report it (an older engine, rust) leaves it out
            out[FIXED] = round(sum(fixed), 2)
        walls = _values(reported, "wall_s")
        if walls:
            out["wall_s"] = max(walls)
        if "mutant_build_s" in out and "mutant_test_s" in out and tested:
            out["avg_s_per_mutant"] = round((out["mutant_build_s"] + out["mutant_test_s"]) / tested, 2)
    return out


def combine_timing(items, tested, baseline_timing=None):
    """Timing of the merged R3. items: [(shard label, timing dict or None, shard tested or None)] for every shard.
    Mutant build and test sums and the average are kept when every shard reported them. A shard that tested nothing
    counts as zero for the sums (it has no mutant time to report). A crashed shard (no timing, tested unknown) drops them,
    so a missing shard never shrinks a total silently. Baseline seconds come once, from the baseline step, never summed
    over the shards. The listing seconds (#130) are summed when every shard reported them. Wall is the
    slowest shard (they run in parallel); per-shard wall is kept; top five slowest."""
    reported = [(lab, t, n) for lab, t, n in items if t or n == 0]
    out = _sums(items, reported, tested)
    for key in BASE_KEYS:
        if baseline_timing and _num(baseline_timing.get(key)):
            out[key] = round(baseline_timing[key], 2)
    if not reported:
        return out
    out["shards"] = [{"shard": lab, "wall_s": t["wall_s"]} for lab, t, _ in reported if t and "wall_s" in t]
    per = [x for _, t, _ in reported if t for x in t.get("slowest", [])]
    if per:
        out["slowest"] = sorted(per, key=lambda x: -x["s"])[:5]
    return out


def _add_unique(kept, seen, e, label):
    """One entry per id across shards. An exact repeat (same id, same content) collapses. A different entry that shares
    an id (two mutants with one description in one file, split across shards) gets a new id derived from its own id and
    its shard, so neither is lost: a fail must not vanish in a merge."""
    cur = seen.get(e["id"])
    if cur is None:
        seen[e["id"]] = e
        kept.append(e)
        return
    if cur == e:
        return
    n = 0
    while True:
        n += 1
        new = f"{e['check']}-" + hashlib.sha1(f"{e['id']}|{label}|{n}".encode("utf-8")).hexdigest()[:8]
        if new not in seen:
            break
    e = dict(e, id=new)
    seen[new] = e
    kept.append(e)


def _count(x):
    """a whole number >= 0, not a bool (JSON true is no shard index)"""
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def stack_problem(env, stack, project_dir):
    """Why a shard envelope is not this leg's result (#62), or None when it is. Each envelope names the stack and project
    dir it ran for (`stack: {stack, project_dir}`, set by `mutants`). A result for another stack, or for another project
    dir when project_dir is given (None: the stack alone is compared), is not this leg's. One with no field is not this
    leg's either (the mutants and merge steps run one engine, so there is no older one to read), and a field that is not
    {stack, project_dir} of non-empty strings is malformed: each named, never a crash."""
    if "stack" not in env:
        return "result has no stack field"
    st = env["stack"]
    if not (isinstance(st, dict) and all(isinstance(st.get(x), str) and st[x] for x in ("stack", "project_dir"))):
        return f"result has a malformed stack field {json.dumps(st)}"  # a JSON value: it came from a JSON file
    if st["stack"] != stack or (project_dir is not None and st["project_dir"] != project_dir):
        leg = stack if project_dir is None else f"{stack} in {project_dir}"
        return f"result is for stack {st['stack']} in {st['project_dir']}, not {leg}"
    return None


def _well_formed(sh):
    """whether a shard field is {k, n, max_mutants} of whole numbers, of at least one shard and one mutant"""
    return (isinstance(sh, dict) and all(_count(sh.get(x)) for x in ("k", "n", "max_mutants"))
            and sh["n"] >= 1 and sh["max_mutants"] >= 1)


def _read_slots(n, shards):
    """(problems, {slot: shard field}): what the envelopes' shard fields say, against the n slots they were given in."""
    out, carried, slots = [], {}, {}
    given = {k: shards.get(k) for k in range(n) if shards.get(k) is not None}
    any_field = any("shard" in env for env in given.values())
    for k, env in given.items():
        if "shard" not in env:
            if any_field:  # dropping the field must not skip the checks the others get
                out.append(f"--envelope {k}: no shard field")
            continue
        sh = env["shard"]
        if not _well_formed(sh):
            out.append(f"--envelope {k}: malformed shard {json.dumps(sh, default=str)}")
            continue
        lab = f"{sh['k']}/{sh['n']}"
        if sh["k"] >= sh["n"]:
            out.append(f"shard {lab} out of range")
        if sh["n"] != n:
            msg = f"shard {lab} ran as one of {sh['n']} shards, not {n}"
            if msg not in out:
                out.append(msg)
        carried.setdefault((sh["k"], sh["n"]), []).append(k)
        slots[k] = sh
    for (k, m), at in carried.items():
        if len(at) > 1:
            out.append(f"shard {k}/{m} given {len(at)} times (--envelope {', '.join(map(str, at))})")
    out += [f"shard {k}/{n} missing" for k in slots if (k, n) not in carried]
    return out, slots


def shard_problems(base, head, n, shards):
    """Why the given shard envelopes are not the n shards of one run (#42), in a fixed order: [] when they are. Each
    envelope names the shard it ran as and its cap (`shard: {k, n, max_mutants}`, set by `mutants`); one without it (an
    older engine's) is checked on base and head only, unless another carries it: then its missing field is a problem.
    A field that is not {k, n, max_mutants} of whole numbers is malformed, named, never a crash. A slot with no
    envelope is the missing-shard CI entry's, not this."""
    out, slots = _read_slots(n, shards)
    for k in range(n):
        env = shards.get(k)
        if env is None:
            continue
        lab = f"{k}/{n}"
        if env.get("base") != base:
            out.append(f"shard {lab} ran on base {env.get('base')}, not {base}")
        if env.get("head") != head:
            out.append(f"shard {lab} ran on head {env.get('head')}, not {head}")
    caps = sorted({sh["max_mutants"] for sh in slots.values()})
    if len(caps) > 1:
        out.append(f"shards ran with different caps (max-mutants {', '.join(map(str, caps))})")
    return out


def sum_risk(shards, n):
    """The run's per-class counts (#122): each class's tested and total summed over the n shards (each shard counts
    its own share, shard 0 also those past the cap, so a sum counts each mutant once). None unless every shard is
    there and carries counts that are its own count split by class (risk_of): a missing one, one from an older
    engine, or one whose counts do not add up to its tested/total would make the sum wrong."""
    got = [risk_of(((shards.get(k) or {}).get("checks") or {}).get("R3")) for k in range(n)]
    if any(g is None for g in got):
        return None
    return {key: {f: sum(g[key][f] for g in got if key in g) for f in ("tested", "total")}
            for key in RISK_KEYS if any(key in g for g in got)}


def _keep_shard(kept, seen, env, label):
    """Keep a shard's R3 entries, and R0's from the shard that ran its control."""
    # a shard's own partial confirm is replaced by the one for the merged run
    guard_id = partial_entry({})["id"]
    for e in env["entries"]:
        if (e["check"] == "R3" and e["id"] != guard_id) or (e["check"] == "R0" and "R0" in env["checks"]):
            _add_unique(kept, seen, e, label)


def _shard_status(statuses):
    """fail > n/a > partial > skipped > pass, skipped only when every shard is"""
    for status in ("fail", "n/a", "partial"):
        if status in statuses:
            return status
    return "skipped" if statuses and all(s == "skipped" for s in statuses) else "pass"


def combine_shards(base, head, n, shards, reasons, baseline_timing=None):
    """The mutants job: R3 from n shard envelopes (0-based shard k of n). shards: {k: envelope or None},
    reasons: {k: why there is no envelope}. A missing shard fails R3 with a CI entry naming it; the other shards'
    entries stay. R3 status: fail > n/a > partial > skipped > pass; tested/total are summed over the shards.
    Partial: exactly one partial confirm for the merged run, however many shards hit the budget.
    Entries: one per id (see _add_unique)."""
    checks = {c: {"status": "skipped", "note": "not run by mutants"} for c in CHECKS}
    kept, ci, notes, statuses, timings, r0_parts = [], [], [], [], [], []
    seen = {}
    tested = total = 0
    counted = unknown = False
    for k in range(n):
        label = f"{k}/{n}"
        env = shards.get(k)
        if env is None:
            why = reasons.get(k, "no usable result")
            statuses.append("fail")
            notes.append(f"shard {label}: no result ({why})")
            timings.append((label, None, None))
            ci.append(entry("CI", "", 0, f"no-result:mutants:{k}", "env", "fail",
                            f"mutants shard {label} produced no result: {why}",
                            "see the job log; the mutants of this shard did not run", "a merged result without that shard"))
            continue
        c = env["checks"]["R3"]
        statuses.append(c["status"])
        notes.append(f"shard {label}: {c['note']}")
        timings.append((label, c.get("timing"), c.get("tested")))
        _keep_shard(kept, seen, env, label)
        if "R0" in env["checks"]:  # R0's R3 control (#21): shard 0 runs it
            r0_parts.append(env["checks"]["R0"])
        if c.get("tested") is not None:
            counted = True
            tested += c["tested"]
            if c.get("total") is None:
                unknown = True
            else:
                total += c["total"]
    problems = shard_problems(base, head, n, shards)
    if problems:
        statuses.append("fail")
        notes.append("shards do not match")
        ci.append(entry("CI", "", 0, "shards-mismatch", "env", "fail",
                        "mutants shards do not match: " + "; ".join(problems),
                        "re-run the mutants job: every shard of one run, at one head, base and max-mutants",
                        "a merged result from shards of different runs"))
    status = _shard_status(statuses)
    check = {"status": status, "note": "; ".join(notes)}
    if counted:
        check["tested"] = tested
        check["total"] = None if unknown else total
    risk = sum_risk(shards, n)  # every shard's counts add up to its own count, so the sum adds up to this one
    if risk is not None:
        check["by_risk"] = risk
        if n > 1:
            check["note"] += risk_note(risk, "all shards, ")
    timing = combine_timing(timings, check.get("tested"), baseline_timing)
    if timing:
        check["timing"] = timing
    checks["R3"] = check
    if r0_parts:
        checks["R0"] = combine(r0_parts)
    if status == "partial":
        kept.append(partial_entry(check, kept))
    ci = finalize(ci)
    entries = sorted(kept + ci, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"]))
    return envelope(base, head, entries, checks)


def combine_mutants(base, head, n, shards, reasons, baseline=None, baseline_reason=None):
    """The R3 result of the mutants job (#46). baseline: the baseline step's envelope (checks.R3, run, entries), or None when
    that job produced no result (baseline_reason says why): then R3 fails with one CI entry naming it. Neither given: the
    shards merge alone. A baseline that did not run the shards is the R3 result (fail, n/a, or pass with no mutant).
    Otherwise the shards merge, and the baseline's timing (its seconds, once) is added."""
    if baseline is None and baseline_reason is None:
        return combine_shards(base, head, n, shards, reasons)  # shards only: no baseline step was given
    if baseline is None:
        why = baseline_reason
        checks = {c: {"status": "skipped", "note": "not run by mutants"} for c in CHECKS}
        checks["R3"] = {"status": "fail", "note": f"no result from baseline job: {why}"}
        ci = [entry("CI", "", 0, "no-result:baseline", "env", "fail", f"baseline job produced no result: {why}",
                    "see the job log; the mutants shards did not run", "a merged result without the baseline step")]
        return envelope(base, head, finalize(ci), checks)
    if not baseline.get("run"):
        checks = {c: {"status": "skipped", "note": "not run by mutants"} for c in CHECKS}
        checks["R3"] = baseline["checks"]["R3"]
        ents = [e for e in baseline.get("entries", []) if e.get("check") == "R3"]
        return envelope(base, head, sorted(ents, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"])), checks)
    timing = (baseline["checks"]["R3"].get("timing") or {}) if isinstance(baseline.get("checks"), dict) else {}
    return combine_shards(base, head, n, shards, reasons, baseline_timing=timing)


def _stack_id(e, leg):
    """An entry's id in a result of several stacks (#17): derived from its own id and its stack's adapter and project
    dir (one plan entry each), so the same rule broken in two stacks keeps two ids, each stable across runs."""
    seed = f"{leg['stack']}|{leg['project_dir']}|{e['id']}"
    return f"{e['check']}-" + hashlib.sha1(seed.encode("utf-8", "surrogateescape")).hexdigest()[:8]


def label_stack(env, leg):
    """The stack's envelope with each entry labelled `stack: <name>` and its id made distinct by stack (_stack_id), so
    a waiver names one stack's entry."""
    return dict(env, entries=[dict(e, id=_stack_id(e, leg), stack=leg["name"]) for e in env["entries"]])


# the worst first: a check of several stacks reads the worst of theirs, so a stack that failed or could not run is never
# hidden by one that passed; skipped only when no stack ran it
WORST = ("fail", "n/a", "unproven", "partial", "waived", "pass", "skipped")


def _no_stack_result(leg, head, base):
    """The result of a stack whose jobs left nothing (not even a CI entry): every check fails, one CI entry names it."""
    what = f"stack {leg['name']} ({leg['stack']} in {leg['project_dir']})"
    checks = {c: {"status": "fail", "note": f"no result from {what}"} for c in CHECKS}
    ci = entry("CI", "", 0, f"no-result:stack:{leg['name']}", "env", "fail", f"{what} produced no result",
               "see the logs of its jobs; its checks did not run", "a merged result without that stack")
    return envelope(base, head, finalize([ci]), checks)


def _worst(named):
    """One check from [(stack name, check)]: the worst status; the note names each stack's status (and note). A status
    this engine does not know fails the check, named: it never reads as a pass."""
    unknown = [f"{name}: unknown status `{c.get('status')}`" for name, c in named if c.get("status") not in WORST]
    status = "fail" if unknown else min((c["status"] for _, c in named), key=WORST.index)
    note = "; ".join(unknown + [f"{name}: {c.get('status')}" + (f" ({c['note']})" if c.get("note") else "")
                                for name, c in named if c.get("status") in WORST])
    return {"status": status, "note": note}


def _what(leg):
    return f"stack {leg['name']} ({leg['stack']} in {leg['project_dir']})"


def _distinct(legs):
    """(legs with each stack once, CI entries): a leg whose name, or stack and project dir, an earlier leg has (#62) is
    not counted (its ids would be the earlier one's). Each stack given more than once is one CI fail entry, however
    many repeats, naming the stack and each repeat that reads differently; never a crash."""
    kept, again = [], {}
    for leg, env in legs:
        first = next((k for k, _ in kept if k["name"] == leg["name"]
                      or (k["stack"], k["project_dir"]) == (leg["stack"], leg["project_dir"])), None)
        if first is None:
            kept.append((leg, env))
        else:
            again.setdefault(id(first), (first, []))[1].append(leg)
    ci = []
    for first, repeats in again.values():
        n = len(repeats) + 1
        other = list(dict.fromkeys(_what(r) for r in repeats if _what(r) != _what(first)))
        problem = (f"{_what(first)} given {'twice' if n == 2 else f'{n} times'}"
                   + (f": again as {', '.join(other)}" if other else "")
                   + ("; the second is not counted" if n == 2 else "; only the first is counted"))
        ci.append(dict(entry("CI", "", 0, f"duplicate-stack:{_what(first)}", "env", "fail", problem,
                             "list each stack of the plan once: one row per stack in the --stacks file",
                             "a merged result that reads one stack's results twice"), stack=first["name"]))
    return kept, finalize(ci)


def _drift_part(drift, reason, waive):
    """({D: check}, entries) from the repo's drift result, waived; with none, from reason: why there is none, or None
    when nothing is to be said of it."""
    if drift is not None:
        drift = waive(drift)
        return ({"D": drift["checks"]["D"]} if "D" in drift["checks"] else {},
                [e for e in drift["entries"] if e["check"] in ("D", "CI")])
    if reason is None:
        return {}, []
    return ({"D": {"status": "fail", "note": f"no result from drift job: {reason}"}},
            finalize([entry("CI", "", 0, "no-result:drift", "env", "fail",
                            f"drift job produced no result: {reason}",
                            "see the job log; the checks it owns did not run", "a merged result without that job")]))


def combine_stacks(legs, drift=None, waive=None, drift_reason=None):
    """One result from the results of several stacks (#17). legs: [(leg {name, stack, project_dir}, envelope or None)]
    in the plan's order, at least one envelope present; None is a stack with no result at all (it fails, named). Each
    envelope is labelled (label_stack), then waive(envelope) applies the PR's waivers to it, so each stack's own checks
    read them too. drift: the repo's drift result (D is one for the repo, not per stack), waived the same way; with
    none, drift_reason (why there is none) fails D with a CI entry, as merge does for a job with no result.
    The whole: `stacks` [{name, stack, project_dir, summary, checks}], every entry, and per check the worst of the
    stacks that report it (R0 only where it ran); the summary from those. A stack given twice counts once, with one CI
    entry naming it (_distinct)."""
    # base and head from any result given, a repeat's too: a stack given twice always reports its entry (#62)
    present = [env for _, env in legs if env is not None] + ([drift] if drift is not None else [])
    legs, dups = _distinct(legs)
    if not present:
        raise ValueError("combine_stacks needs at least one envelope")
    base, head = present[0]["base"], present[0]["head"]
    waive = waive or (lambda env: env)
    envs = [waive(label_stack(env if env is not None else _no_stack_result(leg, head, base), leg)) for leg, env in legs]
    stacks = [{"name": leg["name"], "stack": leg["stack"], "project_dir": leg["project_dir"], "summary": env["summary"],
               "checks": env["checks"]} for (leg, _), env in zip(legs, envs)]
    checks = {}
    for c in ALL:
        named = [(s["name"], s["checks"][c]) for s in stacks if c in s["checks"]]
        if named:
            checks[c] = _worst(named)
    drift_checks, drift_entries = _drift_part(drift, drift_reason, waive)
    checks.update(drift_checks)
    entries = [e for env in envs for e in env["entries"]] + dups + drift_entries
    entries = sorted(entries, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"]))
    return dict(envelope(base, head, entries, checks), stacks=stacks)
