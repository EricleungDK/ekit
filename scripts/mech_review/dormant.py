"""The `dormant` stack (#137): a PR with no stack to check yet gets a named result, never `no result`.

Two PRs have no stack to check, through no fault of their own, and `resolve` (stack auto) settles them on the leg
STACK instead of an error, which would leave the workflow's report with no result:

- the setup PR: the base branch has no mech-review caller workflow (the PR adds it), no stack plan and no stack that
  resolves there, and
  the PR's own stack plan reads (ci-doctor's setup mode writes one). Its stacks are checked from the next PR on, against
  the base this PR makes;
- a PR on a stack plan whose stacks are all `planned`, none with its manifest in the base or the head tree: the base
  branch's plan judges, as for every PR.

Every engine step on that leg (r2, r0, red, all, plan, baseline, mutants, parser-install) gives a result whose checks
that need a stack are n/a with why(), so the merged check says what ran (the drift check, D, in its own step) and what
did not. The rules that need no stack still judge (engine.dormant): R2's protected-path and co-change rules, R0's
editing rules and co-change proof; a PR they flag is red as on any stack. Anywhere else `--stack dormant` stays the usage error any unknown stack is. A repo adapter file named `dormant`
wins over this leg (it is the repo's stack). Git only: no PR code runs."""
from . import doctor, gitio, report, stack_plan

STACK = "dormant"


def _listed(entries):
    return ", ".join(f"`{e.name}` in `{e.folder}`" for e in entries)


def _has_caller(repo, sha):
    return any(doctor.is_caller(gitio.blob(repo, sha, p)) for p in stack_plan.tracked(repo, sha)
               if doctor.WORKFLOW.match(p))


BAD = object()  # a plan that does not read: the drift check's to name (D fails), never a dormant leg


def _plan(repo, sha):
    """the stack plan at sha: None when there is none, BAD when it does not read."""
    try:
        return stack_plan.at(repo, sha)
    except stack_plan.PlanError:
        return BAD


def why(repo, base_ref, head_ref):
    """The reason the PR has no stack to check yet (one line), or None when it should have one."""
    base, head, _ = gitio.merge_base(repo, base_ref, head_ref)
    plan = _plan(repo, base)
    if plan is BAD:
        return None
    if plan is not None:  # the base plan judges: dormant only when it holds planned stacks alone, none started
        if plan.entries and all(e.status == "planned" for e in plan.entries) and not \
                stack_plan.to_run(plan, stack_plan.tracked(repo, base) + stack_plan.tracked(repo, head)):
            return (f"no stack to check yet: the stack plan's stacks are all planned, not yet checked: "
                    f"{_listed(plan.entries)} (each starts with the PR that adds its manifest)")
        return None
    if _has_caller(repo, base):
        return None
    own = _plan(repo, head)
    if own is None or own is BAD or not own.entries:
        return None
    return (f"this PR adds the mech-review caller (the base branch has none), so no stack is checked on it: the stacks "
            f"of the stack plan it adds, {_listed(own.entries)}, are checked from the next PR on")


OWNS = {"r2": ("R2",), "red": ("R1", "R4"), "all": ("R0", "R1", "R2", "R4"), "mutants": ("R3",),
        "baseline": ("R3",), "r0": ("R0",)}


def checks(note, step):
    """the checks of a step on the dormant leg: those the step runs n/a, with note; the others skipped. The rules that
    need no stack (engine.dormant) then judge on top of them."""
    own = OWNS[step]
    out = {c: {"status": "n/a", "note": note} if c in own else {"status": "skipped", "note": f"not run by {step}"}
           for c in report.CHECKS}
    out.update({c: {"status": "n/a", "note": note} for c in own if c not in out})
    return out
