"""CLI: parse args, run the engine, print contract JSON, exit 0 (no fail entries) / 1 (any fail entry) / 2 (usage, git)."""
import argparse
import contextlib
import copy
import json
import math
import os
import re
import signal
import sys
import tempfile

from . import (adapter_file, detect, doctor, dormant, engine, gitio, merge, mutation_tool, parser_install, r0, r0_runtime, red,
               report, resolve, stack_plan, sweep)
from .stack import ADAPTERS


HELP = """\
mechanical PR checks over base...head (merge-base diff). Prints the contract JSON.

checks (status in envelope: pass | fail | partial | n/a | skipped; the CI report step may turn fail into waived):
  R2  test-diff guard: removed test fn (a rename with the same asserts is not
      a removal); added #[ignore] or a cfg that disables it or its mod; should_panic added to an
      existing test (confirm); fewer asserts in a surviving test fn, or helper asserts per file;
      assert replaced in place, any kind (confirm); changed expected value (confirm); added
      #[allow]/#[expect] without a non-empty reason= or same-line comment; change under protected
      paths (needs-human); a broken co-change rule of .ekit/co-change.toml at the base (#83: a trigger
      path changed, no required path did; the rule's severity, confirm by default); when the range
      changes that file (#85): a head file that does not read, a new rule whose incident resolves to
      no commit or PR or that lacks a case (fail), a rule that fires and is weakened or removed
      (fail, needs-human).
      Test fns are keyed by mod-qualified name (m1::works). A test that loses asserts is exempt
      only up to the asserts gained by a helper it calls by name (call-site, each gain used once).
  R1  red-first (red subcommand): the tests base..head adds or changes, run on the base's production
      code (a worktree at the merge base with head's test-path files on top), must catch the change:
      at least one fails there (a build failure there is compile-red: red; R4 builds it at head). Tests that pass there are
      guards. Commit order and subjects do not matter: a later commit can fix an R1 fail. R4 runs
      the same tests at head. Skipped unless --head-branch starts with an --agent-prefix (default: agent/ claude/
      codex/ copilot/ cursor/; `*` = every branch) and a production file changed; n/a when the toolchain is absent.
  R4  determinism (red subcommand): each new or changed #[test] runs 5x at head; any failing run
      is a fail. n/a when the toolchain is absent.
  R3  mutation on the diff (`mutants`): cargo-mutants `--in-diff` (rust), mutmut (python), Stryker 10.0.0 (ts: changed
      lines, `--mutate` ranges), run in a worktree at head. `baseline` (#46) runs first, once: rust measures the unmutated
      tree and counts the mutants; the shards then skip the baseline (`--baseline skip`, `--timeout` from the baseline)
      and run round-robin over min(shards, mutants, ceil(estimated min / (budget / 2))) shards. python (#64):
      mutmut's listing (the mutants on changed lines, and its stats run's time for each test; it kept none: the whole
      suite once, its session time from pytest's --junit-xml) gives the same count, no mutant on a changed line runs no
      shard; a baseline that measured nothing keeps one shard per changed file, at most --shards, and its note says why.
      Cap --max-mutants N
      (default 40; rust, python; ts by changed lines, #63): the riskiest N run (branch conditions, returns and booleans, arithmetic, the rest,
      strings and arguments last), dealt round-robin over the shards; the rest are untested: partial. Per-mutant timeout: --mutant-timeout SEC, else derived from the
      measured baseline (cargo-mutants' rule). Budget `--mutation-budget MIN` (default 10, per shard and for the baseline;
      python's baseline gives it to the listing, and again to the suite run a listing with no times needs).
      MISSED in a production file -> fail (agent-fixable), one entry per mutant; TIMEOUT and UNVIABLE ignored. Budget
      hit with no MISSED -> partial (tested/total), not blocking. A baseline that fails -> fail; one that times out ->
      n/a (names mutation-budget). Tool not installed -> n/a (env). No production file -> skipped.
      `--shard K/N` runs one of N shards (K is 0-based).
  R0  adapter proof, static half (`r0`, #20; first in `all`): git and adapter only, in a throwaway repo. Each R2 cheat
      (delete, comment out, rename, skip, expected value, weakened assert, suppression without a reason) must give its
      entry; the negative controls (rename with the same asserts, reordered asserts, asserts moved into a helper, the
      empty diff of every fixture) none; an adapter file with a bad ident_chars, no assert shape or an unbalanced
      bracket pair must fail to load cleanly. A failed case: one `fail` entry of class adapter-fix, and R1 R2 R4 are
      n/a (blocked; their entries kept and still counted). A case with no fixture: R0 unproven (never all pass).
      Each co-change rule at the head (#85) against its `flagged` and `control` cases: a rule missing one, or
      whose case reads wrong, is one `fail` entry (agent-fixable) that blocks nothing.
  R0  runtime half (#21; `red`, `all` and `mutants` with --r0 DIR): run part (red, all): the census (every test the
      runner lists is found by the scanner, found/listed, misses named), assert density (tests with no recognised
      assert over [limits] assert-density, default 10%: needs-human until a person accepts them in
      .ekit/r0-accepted.json at the base) and the runner controls (fixture tests read pass, fail, none, build, none;
      the skipped one carries the skip marker); r3 part (mutants, shard 0): a weak-assert fixture gives a MISSED
      mutant, the strong one none. The runner-dependent cases run only when DIR holds no pass for the part's
      fingerprint (stack, project dir, adapter, fixtures, ekit, target OS, toolchain version lines); density and, in
      red, the census of the changed test files run every time. The hit is read before PR code runs; DIR then holds
      only the verdicts this run decided. A failed case: one adapter-fix entry; run blocks R1 R2 R4, r3 blocks R3
      (a density fail is needs-human and blocks nothing). `r0 --fingerprint run|r3` prints the cache key.
  `r2` runs R2. `red` runs R1 and R4. `all` = R1, R2 and R4, after R0's static half (R3 is not in `all`: run `baseline`,
  then `mutants`). `.ekit/scenarios/**` is a test path for every stack, beside --test-paths.
  `mutants` runs R3; `baseline` prints the R3 baseline step: {run, count, mutants, timeout, checks, entries}. A check a subcommand does not run
  is skipped with `not run by <subcommand>`.
  Test runner: the stack default (rust: `cargo test`), or --test-cmd. Env MECH_TEST_STUB=<exe>
  replaces the executable (arguments kept): the injectable runner for tests.
  Crate dir: --project-dir DIR (repo-root relative, default .): R1, R4, R3 and the baseline run there; paths in results stay repo-root.

summary (one line, text format first line and envelope `summary`):
  `all pass <head sha>`: no entries and every check passed (never while a check is skipped or n/a).
  otherwise `<pass|fail> <head sha> (<F> fail, <C> confirm; ran: <checks>[; partial: R3 (<tested>/<total>)]
  [; skipped: <checks>][; n/a: <checks>])`, e.g. `pass <sha> (0 fail, 1 confirm; ran: R2; skipped: R1 R3 R4)`.
  `pass` = no fail entries; `fail` = at least one fail entry; `n/a` = toolchain absent, not run.

doctor (`doctor [--repo .] [--stack S] [--project-dir D] [--no-trial]`, no base or head): finds the stack and project dir,
  reads .github/workflows, trial-runs the tests and the mutation tool at HEAD in a throwaway worktree, and prints
  {ekit, head, detected, inputs, trial, setup, mode, entries, summary}: `inputs` is what the caller needs, each entry
  names one exact fix. The repo's adapters are read as resolve reads them (the built-ins, .ekit/adapters/<name>.toml,
  the adapter files the stack plan names); one that does not read is an entry. `mode` (#23): adopt (one built-in
  project), setup, repair (a stack of the repo's adapter file, which doctor does not trial; an adapter file or plan that
  does not read; an uncovered project while an own adapter file finds no project and nothing was picked: repair mode,
  #24), ask (several projects: one `ambiguous` entry naming them all; built-in and uncovered share one pool, the
  shallowest wins), or null. `setup` is null unless a project no
  adapter covers is found (pom.xml, build.gradle[.kts], settings.gradle[.kts], *.sln, *.csproj, Package.swift,
  *.xcodeproj, go.mod; outside the plan's ignore folders; a build's manifests in one folder are one project): then {projects: [{project_dir, manifests, language, build, test_framework,
  target_os, target_os_why}], own_ci: [the team's CI workflows: run on push, pull_request, pull_request_target or
  merge_group, with a job that calls no ekit workflow; what it cannot parse counts]}. target_os: windows for a WPF app (UseWPF, the WPF project
  type, PresentationFramework), macos for an Xcode project or a Package.swift naming .iOS, else linux. --stack takes a
  built-in, a stack the repo's adapter files or stack plan declare, or such a project's build (maven, gradle, dotnet,
  swiftpm, xcode, go): every ask has an answer. Exit 0 no fail entry (confirm entries alone: `ok <sha> (N to
  confirm)`, #137), 1 any fail entry, 2 usage or git error. Writes nothing.

resolve (`resolve --base B --head H [--repo .] [--stack auto|S] [--project-dir D] [--adapter FILE]`): the workflow's
  `stack` job. An explicit --stack is printed as given; auto takes the stacks from the base branch's stack plan, else finds
  the one project at base and at head (doctor's detection over the built-ins and the base's .ekit/adapters/<name>.toml,
  tracked files, git only). Prints {stack, project_dir, error, target_os}, and with several stacks from the plan stack null
  and `stacks` [{name, stack, project_dir, adapter, target_os}]: target_os (linux, macos or windows) is the base stack
  plan's entry's target-os, else the adapter's (--adapter or the repo's file: its target-os), else linux; null with no
  stack. Exit 0, 1 when no single project or no planned stack to run (error names them), 2 usage or git. A PR with no
  stack to check yet (#137: a plan of planned stacks only, none with its manifest; or the setup PR, whose base has no
  stack plan and no mech-review caller and whose own plan reads) settles on the stack `dormant`, exit 0: r2, r0, red, all, baseline and
  mutants on it give their checks n/a with the reason, plan answers no run (docs/mech-review-ci.md#stack-resolution).
  r2 and r0 --stack NAME with no --adapter use the repo's adapter file for NAME at --base, when there is one.

r0 (`r0 --base B --head H --stack S [--adapter FILE] [--fixtures DIR] [--repo .] [--test-paths G] [--project-dir D]`): R0's static half
  for the built-in stack or the adapter file (the PR's version: the file as checked out), with its fixtures (the
  built-in's, `<adapter>.r0/` beside an adapter file, or --fixtures). Exit 0 pass or unproven, 1 a fail entry, 2 usage.

drift (`drift --base B --head H [--repo .] [--format json|text]`): the stack plan's drift check (#56), git only. Check D
  only with a plan (.ekit/stack-plan.toml): one adapter-fix entry for the manifests no stack covers, and messages for
  planned, retiring and vanished stacks. Exit 0 clean or messages only, 1 the adapter-fix entry, 2 bad plan, usage or git.

sweep (`sweep --paths G [--repo .] [--head H] [--test-paths G] [--record-in F] [--record-out F] [--open-issues F]
  [--max-mutants N] [--mutation-budget MIN] [--mutant NAME]`): the scheduled R3 sweep on main (#132, python): a batch of
  the mutants no run has tested yet, riskiest first; prints {status, note, head, verdicts, unconfirmed, issues, by_risk,
  record, summary}. Exit 0 a result, 1 nothing tested (n/a or fail), 2 usage or git (`sweep --help`).

parser-install (`parser-install --base B --stack S [--repo .] [--project-dir D] [--home DIR] [--run]`): the workflow's
  install step for a parser-backed adapter file (#27): the install argvs of the [parser] the base's adapter file for the
  stack declares (the file r2 reads; never the head's), as JSON {stack, adapter, steps, program}; steps [] for a
  built-in or a file without [parser]. Git only, runs nothing. Exit 0, 2 usage, git error or a base adapter file that
  does not read. --run (#108) also runs the steps (argv, no shell) and records how they went beside the prefix, so a
  failed step is named where the parser is reported missing; adds `failed` (null or {step, argv, status, output});
  exit 1 when a step failed or left no program.

envelope: ekit (plugin version), base, head (full SHAs), checks, entries, summary.

exit: 0 no fail entries (confirm entries allowed), 1 any fail entry, 2 usage or git error.

Guard exceptions removed (#27): --pr-body is a usage error (exit 2). A fail stays fail until
  the code is fixed; a protected-path change is needs-human. The owner decides with a `/mech-waive <id> <reason>`
  PR comment, which the CI report step applies (mech-comment.py); nothing in the PR's own content can waive.

test paths: a .rs file matching a --test-paths glob is test code; every assert in it (helpers too) counts.
  Other .rs files count asserts inside #[test] fns and #[cfg(test)] mods only, never production code.
  Globs: ** any depth, * one segment.
"""


class Removed(argparse.Action):
    """--pr-body tombstone: guard exceptions are gone (#27). Any use is a usage error."""

    def __call__(self, parser, namespace, values, option_string=None):
        parser.error("--pr-body removed: guard exceptions were removed (#27); a fail stays fail until the code is fixed")


def mutant_timeout_arg(value):
    """--mutant-timeout: `auto` (None: no --timeout is sent) or whole seconds >= 1."""
    if value == "auto":
        return None
    if value.isdigit() and int(value) >= 1:
        return int(value)
    raise argparse.ArgumentTypeError(f"{value!r}: want auto or whole seconds >= 1")


def budget_arg(value):
    """--mutation-budget: minutes, a finite number (nan or inf would reach the shard count and the runner's timeout)."""
    try:
        x = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r}: want minutes, a number") from None
    if not math.isfinite(x):
        raise argparse.ArgumentTypeError(f"{value!r}: want minutes, a finite number")
    return x


def max_mutants_arg(value):
    """--max-mutants: whole number >= 1."""
    if value.isdigit() and int(value) >= 1:
        return int(value)
    raise argparse.ArgumentTypeError(f"{value!r}: want a whole number >= 1")


def issue_arg(value):
    """--linked-issue: an issue number, N or #N (#53)."""
    n = value[1:] if value.startswith("#") else value
    if re.fullmatch(r"[0-9]+", n) and int(n) >= 1:  # ASCII digits only: str.isdigit takes ² and ٥٣
        return int(n)
    raise argparse.ArgumentTypeError(f"{value!r}: want an issue number, N or #N")


def project_dir_arg(value):
    """Crate dir relative to the repo root: no `..`, not absolute; `./` and trailing `/` are dropped."""
    if not value or value.startswith("/") or ".." in value.split("/"):
        raise argparse.ArgumentTypeError(f"{value!r}: want a directory under the repo root (no .., not absolute)")
    return "/".join(p for p in value.split("/") if p not in ("", ".")) or "."


def build_parser():
    p = argparse.ArgumentParser(prog="mech-review.py", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="example: python3 -I scripts/mech-review.py r2 --repo . --base main --head HEAD "
                                       "--stack rust --test-paths 'tests/**' --protected-paths '.github/**'")
    p.add_argument("check", choices=["r2", "red", "all", "mutants", "baseline", "merge", "plan"],
                   help="r2: test-diff guard (R2); red: red-first and determinism (R1, R4); all: R1, R2, R4; "
                        "mutants: mutation on the diff (R3); baseline: the R3 baseline step (run, shard count, derived timeout); "
                        "merge: combine the mutants results (--baseline, --shards, --envelope); plan: does the mutants job run")
    p.add_argument("--repo", default=".", help="git repo (default .)")
    p.add_argument("--base", required=True, help="base ref")
    p.add_argument("--head", required=True, help="head ref")
    p.add_argument("--stack", required=True, metavar="{" + ",".join(sorted(ADAPTERS)) + "}",
                   help="language adapter; with --adapter, the name the adapter file gives")
    p.add_argument("--adapter", metavar="FILE",
                   help="r2, red, all, mutants, baseline, plan: an adapter file (TOML) that describes the stack named by "
                        "--stack, in place of a built-in; red and all need its [run] table, R3 runs its [mutation.tool] "
                        "(none: n/a) (format: docs/mech-review-ci.md#adapter-file)")
    p.add_argument("--test-paths", action="append", default=[], metavar="GLOB", help="test file glob, repeatable")
    p.add_argument("--fixtures", metavar="DIR", help="all, and red or mutants with --r0: R0's fixture dir (default: the "
                                                     "built-in stack's, or the adapter file's)")
    p.add_argument("--r0", metavar="DIR", help="red, all, mutants (#21): run R0's runtime half (red, all: census, assert "
                                               "density, runner controls; mutants, shard 0: the R3 control) unless DIR "
                                               "holds a pass for its fingerprint; a pass is written there")
    p.add_argument("--protected-paths", action="append", default=[], metavar="GLOB", help="protected file glob, repeatable")
    p.add_argument("--pr-body", nargs="?", action=Removed, help=argparse.SUPPRESS)
    p.add_argument("--format", choices=["json", "text"], default="json", help="json (contract, default) or text (summary + entries)")
    p.add_argument("--head-branch", metavar="NAME", help="head branch name (R1 needs it: CI passes github.head_ref)")
    p.add_argument("--agent-prefix", action="append", metavar="PREFIX",
                   help="agent branch prefix for R1, repeatable or comma-separated (default: " + " ".join(red.AGENT_PREFIXES)
                        + "); * matches every branch")
    p.add_argument("--linked-issue", action="append", type=issue_arg, default=[], metavar="N",
                   help="r2, all (#53): an issue the PR closes (N or #N), repeatable; a removed test a commit's "
                        "`spec: #N reverses <test name>` line names, N linked, is a confirm, not a fail")
    p.add_argument("--test-cmd", metavar="CMD", help="test command for R1/R4 (default: the stack's: rust cargo test, python "
                                                       "pytest, ts node_modules/.bin/vitest or jest from package.json)")
    p.add_argument("--project-dir", type=project_dir_arg, default=None, metavar="DIR",
                   help="crate dir under the repo root (default .): R1, R4 and R3 run there; paths stay repo-root; "
                        "merge (#62): the leg's dir, its results must name it (default: unset, the stack alone is compared)")
    p.add_argument("--mutants-cmd", metavar="CMD", help="mutation tool for R3 (default: the stack's: rust cargo mutants, python "
                                                          "mutmut, ts node_modules/.bin/stryker)")
    p.add_argument("--mutation-budget", type=budget_arg, default=10.0, metavar="MIN",
                   help="R3 budget in minutes for this run (default 10); a budget hit is partial, not a failure")
    p.add_argument("--mutant-timeout", type=mutant_timeout_arg, default=None, metavar="SEC|auto",
                   help="R3 per-mutant timeout: auto (default: cargo-mutants' own inline baseline sets it) or whole seconds "
                        "(the shards then skip the baseline: it was measured by `baseline`)")
    p.add_argument("--max-mutants", type=max_mutants_arg, default=40, metavar="N",
                   help="R3 (mutants, baseline): the most mutants tested per PR (default 40), riskiest first; past it R3 "
                        "is partial (rust, python; ts: riskiest changed lines, counted by Stryker's instrumenter)")
    p.add_argument("--shard", metavar="K/N", help="R3 only: run shard K of N (0-based, as cargo-mutants numbers them)")
    p.add_argument("--shards", type=int, default=None, metavar="N",
                   help="baseline: the most mutants shards (default 4; fewer when there are fewer mutants); merge: the number "
                        "of shards that ran (0 only when --baseline says none ran)")
    p.add_argument("--envelope", action="append", metavar="K=FILE",
                   help="merge only: result of shard K (0-based), repeatable; a missing shard fails R3 with a CI entry")
    p.add_argument("--stats-out", metavar="DIR",
                   help="baseline only (#130, python): write mutmut's stats and the key they are valid for to DIR, "
                        "for the shards' --stats-in")
    p.add_argument("--stats-in", metavar="DIR",
                   help="mutants only (#130, python): the baseline's --stats-out DIR; used when its key is this run's "
                        "(no stats run of the shard's own), else the shard runs its own and its note says why")
    p.add_argument("--baseline", metavar="FILE", help="merge only: the baseline step's result (`baseline` output)")
    p.add_argument("--baseline-reason", metavar="WHY",
                   help="merge only: why there is no baseline result (its job produced none): R3 fails with a CI entry")
    return p


def render_text(env):
    lines = [env["summary"]] + [f"note: {n}" for n in env.get("notes", [])]
    for e in env["entries"]:
        lines.append(f"{e['severity']} {e['id']} {e['file']}:{e['line']} {e['problem']}")
        lines.append(f"  hint: {e['hint']}")
        lines.append(f"  forbidden: {e['forbidden']}")
    return "\n".join(lines)


SHARD = re.compile(r"^(\d+)/(\d+)$")


R3_SIDE = ("mutants", "baseline", "plan")
R0_SIDE = ("red", "all", "mutants")  # the subcommands that run R0's runtime half with --r0 (#21)


def _with_plan_os(args, adapter):
    """the repo's adapter with the stack's target OS as resolve settles it (#58, #19): the plan entry's target-os
    first (its own, else its adapter file's), so R3's mutation.tool.os check reads the OS the jobs run on."""
    plan, _ = stack_plan.target_plan(args.repo, args.base, args.head)
    entry = stack_plan.entry_for(plan, args.stack, args.project_dir)
    if entry is None or not entry.target_os or entry.target_os == adapter.target_os:
        return adapter
    adapter = copy.copy(adapter)
    adapter.target_os = entry.target_os
    return adapter


def _r0_inputs(args, adapter, stack, keep=None):
    """the runtime half's inputs (#21) for `--r0`, or None without it: r0_runtime.sources and the cache dir. adapter:
    an adapter file's, or None for the built-in of that name. keep: the ExitStack that removes the base copy of the
    repo's own adapter file (only _not_built and _mutants_file read one)."""
    if args.r0 is None:
        return None
    got = r0_runtime.sources(args.repo, args.base, args.head, stack, args.project_dir, adapter or ADAPTERS[stack](),
                             args.adapter, args.fixtures, keep)
    return dict(got, dir=os.path.abspath(args.r0))


def _review(args, adapter):
    """(base, head, Review) of the PR with an adapter file's adapter (engine.plan and engine.baseline take a built-in)."""
    base, head, mb = gitio.merge_base(args.repo, args.base, args.head)
    return base, head, gitio.Review(args.repo, mb, head, adapter, engine.test_paths(args.test_paths), args.project_dir)


def _mutants_file(args, adapter):
    """R3 through an adapter file (#19): mutation_tool.run (its declared tool, or n/a) in the envelope engine.run gives
    the built-ins' mutants: the other checks skipped, the shard and its cap, the stack and project dir (#62). Exit 1 on a fail entry, 2 on a git error."""
    try:
        base, head, rv = _review(args, adapter)
        with contextlib.ExitStack() as keep:  # --r0 (#21): R0's R3 control on shard 0
            got, ents = engine.mutants_file(rv, args.mutants_cmd, args.mutation_budget, args.shard,
                                            args.mutant_timeout, _r0_inputs(args, adapter, args.stack, keep))
    except (gitio.Die, r0.FixtureError) as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    checks = {c: {"status": "skipped", "note": "not run by mutants"} for c in report.CHECKS}
    checks.update(got)
    env = report.envelope(base, head, sorted(ents, key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"])), checks)
    k, _, n = (args.shard or "0/1").partition("/")
    env["shard"] = {"k": int(k), "n": int(n), "max_mutants": args.max_mutants}
    env["stack"] = {"stack": args.stack, "project_dir": args.project_dir}  # merge counts only its leg's (#62)
    print(json.dumps(env, indent=2) if args.format == "json" else render_text(env))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0


def _plan(args, adapter=None):
    """Print {run}: whether the mutants job runs (the baseline step sets the shard count, #46). Exit 0 (2 on a git error).
    adapter: an adapter file's (#19), whose test paths and extensions say what a production change is."""
    try:
        if adapter is None:
            out = engine.plan(args.repo, args.base, args.head, args.stack, args.test_paths)
        else:
            out = {"run": bool(red.prod_changes(_review(args, adapter)[2]))}
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    print(json.dumps(out))
    return 0


def _baseline(parser, args, adapter=None):
    """Print the baseline step's result (#46): run, count, mutants, timeout and the R3 check. Exit 0 (2 on usage or git
    error). A baseline that fails or times out is a result here, not an exit code: the merge reports it."""
    if args.mutant_timeout is not None:
        parser.error("baseline takes no --mutant-timeout: the baseline is measured once and no per-mutant setting caps it")
    shards = 4 if args.shards is None else args.shards
    if shards < 1:
        parser.error("--shards N: want N >= 1")
    try:
        if adapter is None:
            env = engine.baseline(args.repo, args.base, args.head, args.stack, args.test_paths, args.mutants_cmd,
                                  args.mutation_budget, shards, project_dir=args.project_dir, max_mutants=args.max_mutants,
                                  stats_out=args.stats_out)
        else:  # an adapter file's (#19): its declared tool's baseline, or n/a with no tool
            base, head, rv = _review(args, adapter)
            p = mutation_tool.baseline(rv, args.mutants_cmd, args.mutation_budget, shards, max_mutants=args.max_mutants)
            checks = {c: {"status": "skipped", "note": "not run by baseline"} for c in report.CHECKS}
            checks["R3"] = p["check"]
            env = report.envelope(base, head, p["entries"], checks)
            env.update({k: p[k] for k in ("run", "count", "mutants", "timeout")})
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    print(json.dumps(env, indent=2))
    return 0


def _sha(repo, ref):
    """A full SHA is taken as is (the merge job has no checkout); any other ref is resolved in repo."""
    return ref if re.fullmatch(r"[0-9a-f]{40}", ref) else gitio.resolve(repo, ref)


def _merge(parser, args):
    """Combine the baseline result and the mutants shard envelopes into one R3 envelope on stdout. Exit 1 on any fail entry.
    Only the results of this leg count (#62): --stack, and --project-dir when given (merge.stack_problem)."""
    n = 1 if args.shards is None else args.shards
    if n < 0:
        parser.error("--shards N: want N >= 0")
    try:
        base = _sha(args.repo, args.base)
        head = _sha(args.repo, args.head)
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    baseline, reason = None, args.baseline_reason
    if args.baseline:
        baseline = merge.load_envelope(args.baseline)
        if baseline is None:
            baseline, reason = None, "no usable result file"
        elif baseline["head"] != head:
            baseline, reason = None, f"result is for an older head, not {head}"
        elif "checks" not in baseline or "R3" not in baseline["checks"]:
            baseline, reason = None, "result has no R3 check"
    if baseline is not None and baseline.get("run") and n < 1:
        parser.error("--shards N: want N >= 1 when the baseline runs the shards")
    return _merge_shards(parser, args, n, (base, head), baseline, reason)


def _merge_shards(parser, args, n, ends, baseline, reason):
    """merge, once its baseline is read (reason: why it does not count). ends: the (base, head) commits"""
    base, head = ends
    shards, reasons = {}, {}
    for item in args.envelope or []:
        k, sep, path = item.partition("=")
        if not sep or not k.isdigit() or int(k) >= n:
            parser.error(f"--envelope {item}: want K=FILE with 0 <= K < {n}")
        k = int(k)
        if k in shards or k in reasons:
            parser.error(f"--envelope {k} given twice: one result file per shard")
        env = merge.load_envelope(path)
        if env is None:
            reasons[k] = "no usable result file"
        elif env["head"] != head:
            reasons[k] = f"result is for an older head, not {head}"
        else:
            shards[k] = env
    # a result for another stack or folder (#62) is not this leg's: it fails its shard, named, and is not counted
    for k in list(shards):
        why = merge.stack_problem(shards[k], args.stack, args.project_dir)
        if why is not None:
            del shards[k]
            reasons[k] = why
    for k in range(n):
        shards.setdefault(k, None)
        reasons.setdefault(k, "no result file given")
    env = merge.combine_mutants(base, head, n, shards, reasons, baseline=baseline, baseline_reason=reason)
    print(json.dumps(env, indent=2))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0


def _doctor(argv):
    p = argparse.ArgumentParser(prog="mech-review.py doctor", description="find a repo's mech-review setup; see the main --help")
    p.add_argument("--repo", default=".", help="git repo (default .)")
    p.add_argument("--stack", metavar="STACK",
                   help="settles several candidate projects: a built-in (" + ", ".join(sorted(ADAPTERS)) + "), a stack "
                        "the repo's adapter files or stack plan declare, or the build of a project no adapter covers ("
                        + ", ".join(sorted(detect.BUILDS)) + ")")
    p.add_argument("--project-dir", type=project_dir_arg, metavar="DIR", help="settles several candidate projects")
    p.add_argument("--no-trial", action="store_true", help="read the tree only; run nothing")
    args = p.parse_args(argv)
    if args.stack is not None:  # #137: the repo's own stacks too, read at HEAD as doctor reads them
        try:
            names = sorted({*ADAPTERS, *detect.BUILDS, *doctor.declared_stacks(args.repo)})
        except gitio.Die:
            names = None  # not a git repo, no commit: doctor names that below
        if names is not None and args.stack not in names:
            p.error(f"argument --stack: invalid choice: {args.stack!r} (choose from "
                    + ", ".join(repr(s) for s in names) + ")")

    def stop(*_):  # unwinds through the trial worktree's cleanup, like Ctrl-C
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, stop)
    try:
        env = doctor.run(args.repo, stack=args.stack, project_dir=args.project_dir, run_trial=not args.no_trial)
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    print(json.dumps(env, indent=2))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0  # #137: confirm entries alone exit 0


def _dormant(args):
    """a step on the dormant leg (#137): plan answers no R3 run; every other check prints a result whose checks that
    need a stack are n/a with the reason, and the rules that need none judge (engine.dormant): exit 1 on a fail entry,
    else 0. None when the PR is not one with no stack to check yet: --stack dormant is then the usage error any unknown
    stack is. Exit 2 on a git error or a rule file that does not read."""
    try:
        note = dormant.why(args.repo, args.base, args.head)
        if note is None:
            return None
        if args.check == "plan":
            print(json.dumps({"run": False}))
            return 0
        env = engine.dormant(args.repo, args.base, args.head, note, args.check, getattr(args, "protected_paths", ()))
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    if args.check == "baseline":
        env.update({"run": False, "count": 0, "mutants": 0, "timeout": None})
    print(json.dumps(env, indent=2) if args.format == "json" else render_text(env))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0


def _tracked(repo, ref):
    """The tracked paths at ref from the repo root (also when repo is a subdir), raw (-z: a name is never quoted or split)."""
    return [p for p in gitio.git(repo, "ls-tree", "-r", "-z", "--full-tree", "--name-only", gitio.resolve(repo, ref)).split("\0")
            if p]


def _is_repo(path):
    """True when path is in a git repo (a directory that is not, or none at all: False)."""
    try:
        gitio.git(path, "rev-parse", "--git-dir")
    except gitio.Die:
        return False
    return True


def _detect(args):
    """auto with no plan (#17): (result, {stack: adapter} of the repo's adapter files at the base), detection over the
    built-ins and those files, a file named like a built-in in its place."""
    base_paths = _tracked(args.repo, args.base)
    try:
        repo = stack_plan.repo_adapters(args.repo, gitio.resolve(args.repo, args.base), base_paths)
    except adapter_file.AdapterFileError as e:
        return resolve.fail(args.project_dir, str(e)), {}
    return resolve.pick_pr(base_paths, _tracked(args.repo, args.head), args.stack, args.project_dir,
                           {**ADAPTERS, **repo}), repo


def _named(args):
    """an explicit stack in a git repo (#17): (result, {stack: adapter}) with the adapter the repo defines for that name
    at the base (a plan entry's adapter file, or .ekit/adapters/<name>.toml), else the built-in."""
    base = gitio.resolve(args.repo, args.base)
    try:
        found = stack_plan.repo_adapter(args.repo, base, args.stack, args.project_dir)
    except adapter_file.AdapterFileError as e:
        return {"stack": None, "project_dir": args.project_dir, "error": f"stack {args.stack}: {e}"}, {}
    repo = {args.stack: found} if found is not None else {}
    names = {p.rpartition("/")[2][:-len(".toml")]: None for p in _tracked(args.repo, base)
             if p.rpartition("/")[0] == stack_plan.ADAPTERS_DIR and p.endswith(".toml")
             and stack_plan.valid_name(p.rpartition("/")[2][:-len(".toml")])}
    return resolve.pick_pr([], [], args.stack, args.project_dir, {**ADAPTERS, **names, **repo}), repo


RUN_SIDE = {"red": ("R1", "R4"), "all": ("R1", "R4")}


def _not_built(args, adapter):
    """red or all on a stack the repo's adapter file describes (#17). R1 and R4 run through the file when it has [run]
    (#18: all runs R2 and them through it); without [run] they are n/a with the reason, never a usage error or the
    built-in of that name run in its place. (R3, plan and baseline go through the file's [mutation.tool], #19.)"""
    runs = adapter.run is not None
    try:
        base, head, _ = gitio.merge_base(args.repo, args.base, args.head)
        if args.check == "all":
            env = engine.run(args.repo, args.base, args.head, args.stack, args.test_paths, args.protected_paths,
                             which="r2", project_dir=args.project_dir, adapter=adapter,
                             linked_issues=args.linked_issue)
            checks, entries = env["checks"], env["entries"]
            checks["R3"] = {"status": "skipped", "note": "not run by all: R3 runs only in the mutants subcommand (CI job "
                                                         "mutants)"}
            checks["R0"] = {"status": "skipped", "note": "not run by all on the repo's adapter file: r0 proves it"}
        else:
            checks, entries = {c: {"status": "skipped", "note": f"not run by {args.check}"} for c in report.CHECKS}, []
        if runs:
            with contextlib.ExitStack() as keep:
                red_env = engine.run(args.repo, args.base, args.head, args.stack, args.test_paths, which="red",
                                     agent_prefix=args.agent_prefix, head_branch=args.head_branch,
                                     test_cmd=args.test_cmd, project_dir=args.project_dir, adapter=adapter,
                                     r0=_r0_inputs(args, adapter, args.stack, keep))
            # R0 only when --r0 ran red's runtime half (#21): red's envelope has no R0 otherwise
            checks.update({c: red_env["checks"][c] for c in RUN_SIDE[args.check] + ("R0",) if c in red_env["checks"]})
            entries = sorted(entries + red_env["entries"], key=lambda e: (e["file"], e["line"] == 0, e["line"], e["id"]))
    except (gitio.Die, r0.FixtureError) as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    for c in () if runs else RUN_SIDE[args.check]:
        checks[c] = {"status": "n/a", "note": f"stack `{args.stack}` is the repo's adapter file, which has no [run] "
                                              f"table: {c} runs through [run] (#18)"}
    env = report.envelope(base, head, entries, checks)
    if runs:
        env["notes"] = adapter.notes()
    print(json.dumps(env, indent=2) if args.format == "json" else render_text(env))
    return 1 if any(e["severity"] == "fail" for e in entries) else 0


def _resolve(argv):
    """`stack: auto` (the workflow's stack job): print {stack, project_dir, error, target_os} (several stacks: `stacks`).
    Exit 0, 1 on error, 2 usage or git."""
    p = argparse.ArgumentParser()  # no help text of its own (#29): the main --help describes resolve
    p.add_argument("--repo", default=".")
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--stack", default=resolve.AUTO)
    p.add_argument("--project-dir", type=project_dir_arg, default=".")
    p.add_argument("--adapter")
    args = p.parse_args(argv)
    adapter = None
    if args.adapter is not None:
        try:
            adapter = adapter_file.load(args.adapter)
        except adapter_file.AdapterFileError as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
        if adapter.name != args.stack:
            print(f"mech-review: adapter file {args.adapter} describes stack `{adapter.name}`, not `{args.stack}`",
                  file=sys.stderr)
            return 2
    return _resolved(args, adapter)


def _no_stack_yet(args, got):
    """why no stack is to be checked yet, when auto found none (dormant.why); falsy: one is, or that is an error"""
    return args.stack == resolve.AUTO and got["error"] and dormant.why(args.repo, args.base, args.head)


def _resolved(args, adapter):
    """resolve, once its arguments are read. adapter: the --adapter file's, or None"""
    try:
        # #56: the base branch's plan (a PR cannot pick its own stacks or runner); a base plan that does not read never
        # blocks the run (its drift check fails D): see stack_plan.target_plan. An explicit stack with no git repo there
        # reads no plan. #17: with a plan, auto takes its stacks from it, and detection is not used.
        bad = plan = None
        repo = {}  # the repo's adapter files in play, by stack
        if args.stack == resolve.AUTO or _is_repo(args.repo):
            plan, bad = stack_plan.target_plan(args.repo, args.base, args.head)
        if adapter is not None:
            got = {"stack": adapter.name, "project_dir": args.project_dir, "error": None}
        elif args.stack == resolve.AUTO and plan is not None and bad is None:
            # only a base plan that reads picks stacks and adapters: the head plan of a PR that fixes a bad one sets
            # target_os at most (#56), and the PR is detected on its base tree with the base's adapter files
            got = resolve.from_plan(stack_plan.to_run(plan, _tracked(args.repo, args.base) + _tracked(args.repo, args.head)),
                                    args.project_dir)
        elif args.stack == resolve.AUTO:
            got, repo = _detect(args)
        elif _is_repo(args.repo):
            got, repo = _named(args)
        else:
            got = resolve.pick_pr([], [], args.stack, args.project_dir)
        # #137: the setup PR and a PR on a planned-only plan have no stack to check yet: the dormant leg, whose steps
        # give a named result, in place of an error that leaves the report with none
        quiet = _no_stack_yet(args, got)
        if quiet:
            got = {"stack": dormant.STACK, "project_dir": ".", "error": None}
        entry = stack_plan.entry_for(plan, got["stack"], got["project_dir"])  # none for no stack
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    if quiet:
        got["target_os"] = "linux"
    else:
        got["target_os"] = entry.target_os if entry else resolve.target_os(got, adapter or repo.get(got["stack"]))
    return _say_stack(got, plan, bad)


def _say_stack(got, plan, bad):
    """print resolve's answer. plan: the one that may set its target_os, or None; bad: why the base's does not read, or None"""
    if bad is not None and got["stack"] is not None:  # named, so a bad plan never moves the runner silently
        print(f"mech-review: {bad}", file=sys.stderr)
        print("mech-review: the base branch's stack plan does not read: " + (
            "this PR fixes it (it edits the plan or an adapter file and adds no manifest), so its own plan sets target_os"
            if plan is not None else f"no entry sets target_os, the adapter's ({got['target_os']}) applies; the drift "
                                     f"check fails D until a PR fixes the plan"), file=sys.stderr)
    print(json.dumps(got))
    return 1 if got["error"] else 0


def _drift(argv):
    """The drift check (#56): the stack plan against the tracked manifests, git only. Exit 0 clean or messages only,
    1 a fail entry, 2 usage (a bad plan names the entry and the field) or git error."""
    p = argparse.ArgumentParser(prog="mech-review.py drift",
                                description="compare .ekit/stack-plan.toml with the tracked manifests (git only); the "
                                            "base branch's plan judges, a PR that only edits the plan or its adapter "
                                            "files and adds no manifest is judged by its own")
    p.add_argument("--repo", default=".", help="git repo (default .)")
    p.add_argument("--base", required=True, help="base ref")
    p.add_argument("--head", required=True, help="head ref")
    p.add_argument("--format", choices=["json", "text"], default="json", help="json (contract, default) or text")
    args = p.parse_args(argv)
    rc = None
    try:
        env = engine.drift(args.repo, args.base, args.head)
    except gitio.Die as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    except stack_plan.PlanError as e:  # a usage error, and a failing result beside it: never read as no plan
        print(f"mech-review: {e}", file=sys.stderr)
        env, rc = engine.drift_error(args.repo, args.base, args.head, e), 2
    if args.format == "json":
        print(json.dumps(env))  # compact: every reader parses it
    else:
        print(render_text(env))
        for m in env["checks"].get("D", {}).get("messages", []):
            print(f"message: {m}")
    return rc or (1 if any(e["severity"] == "fail" for e in env["entries"]) else 0)


def _load_adapter(path, stack):
    """(the adapter file's Adapter, None), or (None, usage error text)."""
    try:
        adapter = adapter_file.load(path)
    except adapter_file.AdapterFileError as e:
        return None, str(e)
    if adapter.name != stack:
        return None, f"adapter file {path} describes stack `{adapter.name}`, not `{stack}`"
    return adapter, None


def _r0_repo(args, adapter, path):
    """r0 on the repo's adapter file (#17): the file and its fixtures as they are at the base, written to a throwaway
    dir that r0 runs from, so the file keeps its repo path (in the proof's messages, and for R0's editing rules, which
    read its change in the PR from git)."""
    repo = os.path.abspath(args.repo)
    fixtures = os.path.abspath(args.fixtures) if args.fixtures else None
    here = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as mine:
        try:
            stack_plan.write_adapter(repo, gitio.resolve(repo, args.base), path, tmp)
            # #136: a PR that changes the file or its fixtures has its own copy proved too, written apart
            _, head, mb = gitio.merge_base(repo, args.base, args.head)
            copy = r0.head_copy(repo, mb, head, args.stack, path, mine)
            os.chdir(tmp)
            env = engine.r0(repo, args.base, args.head, args.stack, args.test_paths, adapter=adapter, adapter_path=path,
                            fixtures_dir=fixtures, head_copy=copy)
        except (gitio.Die, r0.FixtureError) as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
        except Exception as e:  # never exit 1 with no result: the guard keeps an exit-1 result
            print(f"mech-review: r0 crashed: {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        finally:
            os.chdir(here)
    print(json.dumps(env, indent=2) if args.format == "json" else render_text(env))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0


def _fingerprint(p, args):
    """`r0 --fingerprint PART`: the part's fingerprint with the adapter, fixtures and target OS red and mutants use."""
    try:
        if args.adapter is not None:
            adapter, err = _load_adapter(args.adapter, args.stack)
            if err:
                print(f"mech-review: {err}", file=sys.stderr)
                return 2
        else:
            adapter = stack_plan.repo_adapter(args.repo, gitio.resolve(args.repo, args.base), args.stack, args.project_dir)
            if adapter is None and args.stack not in ADAPTERS:
                p.error(f"argument --stack: invalid choice: {args.stack!r}")
        with contextlib.ExitStack() as keep:
            adapter = adapter or ADAPTERS[args.stack]()
            inputs = r0_runtime.sources(args.repo, args.base, args.head, args.stack, args.project_dir, adapter,
                                        args.adapter, args.fixtures, keep)
            _, head, mb = gitio.merge_base(args.repo, args.base, args.head)
            # the fingerprint reads no test path: Review's default for them
            built = engine._on_os(adapter, inputs["target_os"])
            rv = gitio.Review(args.repo, mb, head, built, project_dir=args.project_dir)
            fp, lines = r0_runtime.part_fingerprint(rv, args.fingerprint, args.test_cmd, args.mutants_cmd,
                                                    inputs["fixtures"], inputs["raw"])
    except (gitio.Die, adapter_file.AdapterFileError, r0.FixtureError) as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    print(json.dumps({"part": args.fingerprint, "fingerprint": fp, "key": f"ekit-r0-{args.fingerprint}-{fp}",
                      "probes": lines}))
    return 0


def _r0(argv):
    """R0's static half (#20): the adapter against the cheat suite and the controls, git and adapter only. Exit 0 pass
    or unproven, 1 a fail entry, 2 usage or git error."""
    p = argparse.ArgumentParser(prog="mech-review.py r0",
                                description="prove the stack adapter (R0, static half): every R2 cheat caught, every "
                                            "negative control clean, malformed adapter tables refused; git and adapter "
                                            "only, in a throwaway repo")
    p.add_argument("--repo", default=".", help="git repo (default .)")
    p.add_argument("--base", required=True, help="base ref")
    p.add_argument("--head", required=True, help="head ref")
    p.add_argument("--stack", required=True, help="a built-in (" + ", ".join(sorted(ADAPTERS)) + ") or, with --adapter, "
                                                  "the adapter file's name")
    p.add_argument("--adapter", metavar="FILE", help="an adapter file (TOML) in place of the built-in: R0 proves it")
    p.add_argument("--fixtures", metavar="DIR", help="the fixture dir (default: the built-in's, or `<adapter>.r0/` beside "
                                                     "the adapter file)")
    p.add_argument("--test-paths", action="append", default=[], metavar="GLOB", help="test file glob, repeatable")
    p.add_argument("--project-dir", type=project_dir_arg, default=".", metavar="DIR",
                   help="the stack's dir (default .): the plan entry whose adapter file r0 proves (#17)")
    p.add_argument("--format", choices=["json", "text"], default="json", help="json (contract, default) or text")
    p.add_argument("--fingerprint", choices=r0_runtime.PARTS,
                   help="print the fingerprint of the runtime half's part (#21: run, as red --r0 computes it; r3, as "
                        "mutants --r0 does) and its cache key, {part, fingerprint, key, probes}; nothing is proved")
    p.add_argument("--test-cmd", metavar="CMD", help="--fingerprint run: the test command red is given")
    p.add_argument("--mutants-cmd", metavar="CMD", help="--fingerprint r3: the mutation tool mutants is given")
    args = p.parse_args(argv)
    if args.fingerprint:
        return _fingerprint(p, args)
    adapter = None
    if args.adapter is not None:
        adapter, err = _load_adapter(args.adapter, args.stack)
        if err:
            print(f"mech-review: {err}", file=sys.stderr)
            return 2
    else:
        try:  # #17: the repo's adapter file for this stack at the base, as r2 takes it
            found, path = stack_plan.repo_adapter_at(args.repo, gitio.resolve(args.repo, args.base), args.stack,
                                                     args.project_dir)
        except (gitio.Die, adapter_file.AdapterFileError) as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
        if found is not None:
            return _r0_repo(args, found, path)
        if args.stack == dormant.STACK:
            args.check = "r0"
            got = _dormant(args)
            if got is not None:
                return got
        if args.stack not in ADAPTERS:
            p.error(f"argument --stack: invalid choice: {args.stack!r} (choose from "
                    + ", ".join(repr(s) for s in sorted(ADAPTERS)) + ")")
    try:
        env = engine.r0(args.repo, args.base, args.head, args.stack, args.test_paths, adapter=adapter,
                        adapter_path=args.adapter, fixtures_dir=args.fixtures)
    except (gitio.Die, r0.FixtureError) as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # never exit 1 with no result: the guard keeps an exit-1 result
        print(f"mech-review: r0 crashed: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    print(json.dumps(env, indent=2) if args.format == "json" else render_text(env))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0


def main(argv):
    gitio.forget()
    if argv[:1] == ["r0"]:
        return _r0(argv[1:])
    if argv[:1] == ["drift"]:
        return _drift(argv[1:])
    if argv[:1] == ["doctor"]:
        return _doctor(argv[1:])
    if argv[:1] == ["resolve"]:
        return _resolve(argv[1:])
    if argv[:1] == ["parser-install"]:
        return parser_install.main(argv[1:], project_dir_arg)
    if argv[:1] == ["sweep"]:  # #132: the scheduled R3 sweep on main (python)
        return sweep.main(argv[1:], project_dir_arg, budget_arg, max_mutants_arg)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.project_dir is None and args.check != "merge":  # merge alone tells an unset --project-dir from . (#62)
        args.project_dir = "."
    adapter = None
    if args.adapter is None and args.check != "merge":
        try:  # #17: the repo's adapter file for this stack at the base, in place of a built-in of that name
            adapter = stack_plan.repo_adapter(args.repo, gitio.resolve(args.repo, args.base), args.stack, args.project_dir)
        except (gitio.Die, adapter_file.AdapterFileError) as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
    if adapter is None and args.adapter is None and args.stack == dormant.STACK and args.check != "merge":
        got = _dormant(args)
        if got is not None:
            return got
    # merge reads no tree (the report job has no checkout) and R3 comes from the results it merges: any stack name
    if adapter is None and args.adapter is None and args.stack not in ADAPTERS and not (
            args.check == "merge" and stack_plan.valid_name(args.stack)):
        parser.error(f"argument --stack: invalid choice: {args.stack!r} (choose from "
                     + ", ".join(repr(s) for s in sorted(ADAPTERS)) + ")")
    if args.adapter is not None:
        if args.check == "merge":
            parser.error("--adapter applies to r2, red, all, mutants, baseline and plan (merge reads no tree)")
        try:
            adapter = adapter_file.load(args.adapter)
        except adapter_file.AdapterFileError as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
        if args.check in ("red", "all") and adapter.run is None:
            parser.error(f"--adapter applies to r2 only for {args.adapter}: it has no [run] table, and {args.check} runs "
                         "R1 and R4 through [run] and [commands] (format: docs/mech-review-ci.md#adapter-file)")
        if adapter.name != args.stack:
            print(f"mech-review: adapter file {args.adapter} describes stack `{adapter.name}`, not `{args.stack}`",
                  file=sys.stderr)
            return 2
    if args.fixtures is not None and args.check != "all" and not (args.r0 and args.check in R0_SIDE):
        parser.error("--fixtures applies to all and r0, and to red and mutants with --r0 (R0's fixture dir)")
    if args.r0 is not None and args.check not in R0_SIDE:
        parser.error("--r0 applies to red, all and mutants (R0's runtime half)")
    if args.stats_out is not None and args.check != "baseline":
        parser.error("--stats-out applies to baseline only (mutmut's stats for the shards)")
    if args.stats_in is not None and args.check != "mutants":
        parser.error("--stats-in applies to mutants only (the baseline's --stats-out dir)")
    if args.stats_out is not None and (not args.stats_out or os.path.lexists(args.stats_out)
                                       and not os.path.isdir(args.stats_out)):
        parser.error(f"--stats-out: want a directory path (one that does not exist yet is made), not {args.stats_out!r}")
    # a path that is not there (or a dangling link) is a missing artifact: the shard's note says so; a file is a mistake
    if args.stats_in is not None and (not args.stats_in or os.path.exists(args.stats_in)
                                      and not os.path.isdir(args.stats_in)):
        parser.error(f"--stats-in: want a directory path (the baseline's --stats-out), not {args.stats_in!r}")
    if args.linked_issue and args.check not in ("r2", "all"):
        parser.error("--linked-issue applies to r2 and all (the subcommands that run R2)")
    if args.check == "merge":
        return _merge(parser, args)
    if (adapter is not None and args.adapter is None and args.check != "r2" and args.stack in ADAPTERS
            and not (adapter.run is not None and args.check in ("red", "all"))
            and not (adapter.mutation_tool is not None and args.check in R3_SIDE)):
        # a repo file named like a built-in with no [run] (#18), or no [mutation.tool] for R3 (#19): R2 only there. R1,
        # R3 and R4 run the built-in, so adding the file turns no check off. `all` runs one adapter for all its checks
        if args.check == "all":
            parser.error(f"all on stack `{args.stack}`, which the repo's adapter file overrides: R2 is the file's, R1 "
                         f"and R4 the built-in's; run r2 and red apart")
        adapter = None
    if adapter is not None and args.adapter is None and args.check in ("mutants", "baseline"):
        try:
            adapter = _with_plan_os(args, adapter)
        except gitio.Die as e:
            print(f"mech-review: {e}", file=sys.stderr)
            return 2
    if args.check == "plan":
        return _plan(args, adapter)
    if args.check == "baseline":
        return _baseline(parser, args, adapter)
    if args.shard is not None:
        m = SHARD.match(args.shard)
        if args.check != "mutants":
            parser.error("--shard applies to the mutants check only")
        if not m or int(m.group(1)) >= int(m.group(2)) or int(m.group(2)) < 1:
            parser.error(f"--shard {args.shard}: want K/N with 0 <= K < N")
    if adapter is not None and args.adapter is None and args.check in ("red", "all"):
        return _not_built(args, adapter)
    if adapter is not None and args.check == "mutants":
        return _mutants_file(args, adapter)
    try:  # a built-in or an --adapter file here: no repo adapter file to write out (_not_built, _mutants_file do)
        env = engine.run(args.repo, args.base, args.head, args.stack, args.test_paths, args.protected_paths,
                         which=args.check, agent_prefix=args.agent_prefix, head_branch=args.head_branch,
                         test_cmd=args.test_cmd, mutants_cmd=args.mutants_cmd,
                         mutation_budget=args.mutation_budget, shard=args.shard, mutant_timeout=args.mutant_timeout,
                         project_dir=args.project_dir, adapter=adapter, max_mutants=args.max_mutants,
                         fixtures_dir=args.fixtures, r0=_r0_inputs(args, adapter, args.stack),
                         linked_issues=args.linked_issue, stats_in=args.stats_in)
    except (gitio.Die, r0.FixtureError) as e:
        print(f"mech-review: {e}", file=sys.stderr)
        return 2
    if adapter is not None and args.check in ("red", "all"):  # #18: a command the file declares as none is named;
        env["notes"] = adapter.notes()  # r2 and R3 through a file print what the built-in prints
    if args.format == "json":
        print(json.dumps(env, indent=2))
    else:
        print(render_text(env))
    return 1 if any(e["severity"] == "fail" for e in env["entries"]) else 0
