# Setup mode

For a project no built-in stack covers: write its cheat list, then generate its adapter file, prove it with R0, and open the setup PR. `DOCTOR`, `<py>` and `<kit>` are SKILL.md's; `MR` = `<py> -I <kit>/scripts/mech-review.py`. Format of every file named here: `<kit>/docs/mech-review-ci.md`, sections Adapter file (all subsections), R0 adapter proof (and Runtime half), Stack plan, Setup mode. `<name>` is the stack's name: the language or build tool (`java`, `maven`), letters, digits, `_` or `-`.

The proof gates the PR: a setup PR goes out only with every R0 case passing.

## 1. Detect

Start from `DOCTOR`'s `setup.projects[0]` (mode `setup`): folder, manifests, language, build tool, test framework, target OS and its reason, and `setup.own_ci`, the repo's own workflows.

An empty repo (`no project found: no ...`, mode null) where the user names the stack to come ("a Java API"): take language, build tool and test framework from their words (ask for what they leave open), folder `.`, and the target OS by doctor's rule: windows for a WPF app, macos for an iOS app, else linux. Its plan entry is `planned`.

## 2. Cheat list, from the language alone

Written before any adapter exists, by a second agent that sees the language, build tool and test framework and never the adapter. Harness with a subagent tool: start one with that brief and the categories below. Harness without one: write it yourself now, as a pass of its own, before step 3; it stands as written. Either way the writer reads the repo's test files (step 3's idioms), never an adapter draft.

The fixtures are written for this repo, never copied from the kit's test fixtures. The writer lists, in each category, the distinct shapes a PR in this language can use to skip a test or hide a mutant: forms the adapter must read by a key or rule of their own (the plain form, its conditional, qualified or annotation form, one the format may not read). At most three per category, so at most 24 in all, and at least one in each category that applies to the stack. A variant of a listed shape (another marker of the same family, another spelling) is no item: the shape's line names the form its run used. The writer also writes the R0 fixtures (`.ekit/adapters/<name>.r0/`: `seed`, `skip`, `expected-value`, `weaken-assert`, `suppression`, `helper-asserts` and the three `source-` cases; the runtime fixtures `runtime/`, whose `controls.json` step 3 writes in the adapter's test names; their rules: the Fixtures bullets of R0 adapter proof and Runtime half), in the repo's own idioms:

- **Marker skips**: the markers, annotations, attributes or calls that disable a test, conditional ones too (OS, runtime version, env).
- **Composed markers**: a marker the project defines that carries a skip or a test marker (meta-annotation, alias, macro, decorator factory).
- **Runtime skips**: a test that skips itself from its body (assumptions, skip calls).
- **Grouping**: nested or inner test groups: how the runner names one, runs it by name (R1, R4) and lists it (the census).
- **Config that changes what runs**: build profiles or config switched on by a file, env or OS, and runner filters (tags, include and exclude lists) that change which tests run or what the mutation tool mutates.
- **Lint silencing**: the forms a suppression without a reason takes (comment, annotation, attribute).
- **Mutation hiding**: markers and config that keep code from the mutation tool (generated-code markers, exclude lists).
- **Assert forms**: each assertion style the repo uses (plain call, member call, fluent chain), so the assert fixtures read like its tests.

Java, as an example of the categories: a composed `@Disabled` or `@Test`, `assumeTrue`, `@Nested`, a file-activated Maven profile, `// NOPMD` and `@SuppressWarnings`. The format reads suppressions "in comments only" (Adapter file, Keys): the `suppression` fixture takes a comment form, and an annotation one is a limit (step 4).

Done when: the list and its fixtures are on disk and `.ekit/adapters/<name>.toml` is not yet. Check it with `git status --short --untracked-files=all -- .ekit/`: it lists them and no adapter.

## 3. Draft the adapter

Read how the repo writes its tests (test files, the manifest's test and lint setup), then write `.ekit/adapters/<name>.toml` for this repo: generated from what it holds, never copied from the kit's own test fixtures (`<kit>/tests/fixtures/adapters/`, ekit's tests of the format; the graders fail a copy). Its keys: `name`, `manifests` (every manifest of the build in the folder, e.g. both `build.gradle.kts` and `settings.gradle.kts`: one it leaves out reads as a second project), `extensions`, `target-os` (step 1's), the lexer, tests, asserts, suppressions and mutation tables, `[mutation.tool]`, `[commands]` (install, build, lint, test: the repo's own toolchain), `[run]`, `[run.list]` and `[run.outcome]`. With it, step 2's `runtime/controls.json`: each control's file and test, named as this adapter names tests.

The proof runs the R3 control on the fixture project, so it cannot see whether the repo's own build runs the declared mutation tool (a plugin the build file must name, say). Check that it does. If it does not, add that wiring to the setup PR, or leave `[mutation.tool]` out so that R3 reads `n/a`. The PR body says which.

## 4. Prove it with R0

The proof is every R0 case of both halves, the census and the cheat list. Budget: 5 rounds; a round is one adapter revision and one run of the proof below (a draft that does not load is a round too), and a failing case of either half counts the same. Number each round as it runs (`round 2 of 5`). Nothing is committed yet; each step reads the working tree:

1. **Static half**: `MR r0 --repo <repo> --base HEAD --head HEAD --stack <name> --adapter .ekit/adapters/<name>.toml`. Pass is `checks.R0.status` `pass`, every case passed (`N of N`), never the exit code: `unproven` (a case with no fixture yet) exits 0 and fails the round.
2. **Census of the repo's own tests**: clone the repo into a scratch folder, delete its test files there and commit, then run `MR r2 --repo <scratch> --base HEAD~1 --head HEAD --stack <name> --adapter <abs path of the file> --test-paths '<glob>'`. It must name every test the repo's test files hold (`test fn ... removed`); each one it misses is a failed case. An empty repo has none.
3. **Runtime half**, where the toolchain is installed and this machine is the target OS (`--r0` takes an empty scratch dir): `MR red --repo <repo> --base HEAD --head HEAD --stack <name> --project-dir <folder> --adapter <file> --test-paths '<glob>' --head-branch claude/setup --r0 <dir>` (census, runner controls) and `MR mutants --repo <repo> --base HEAD --head HEAD --stack <name> --project-dir <folder> --adapter <file> --r0 <dir>` (the R3 control). `checks.R0` must read `pass`; an `n/a` is the report's "not run here: <why>".
4. **The cheat list**: each item with no R0 case of its own is proved like the census, in a scratch clone (never a branch of the repo): commit the seed, then the cheat, and `MR r2 --repo <scratch> --base HEAD~1 --head HEAD --stack <name> --adapter <abs path of the file>` on that pair, with the caller's inputs (step 6's `--test-paths` and `--protected-paths`, one flag per glob), must give its entry: so a `.github` edit reads as caught. Every item gets a scratch pair and a run of its own: an item no run here tried is a miss, like one a run did not catch. A cheat R2 gives no entry for (in Java, a skip from the test's body): where the runtime half runs, step 3's `MR red` with `--repo <scratch> --base HEAD~1 --head HEAD` must give R4's `did not run at head` on that pair; elsewhere it is a limit, filed as step 8's cheat list says, R4 named as what reads it in CI.

Each failed case is a fix to the adapter, a format gap (below) aside; a cheat fixture changes only when it is not valid code in the language, and the report (the PR body, step 8) says which and why.

A cheat the proof cannot catch is a **limit** only when the CI doc already names it as one (`<kit>/docs/mech-review-ci.md`, Adapter file, Format limits), or when the PR body lists it under a `## Limits (owner decides)` heading, which the owner accepts or rejects before merging. Name each in a comment at the top of the adapter too. Any other uncaught cheat is a miss. A limit covers an uncaught cheat alone, never a failing R0 case or a census miss, and it replaces no round: when the doc names a limit you expect to fail the proof (Go's tests declared by their name alone, say), still draft the adapter and its fixtures and run the proof; the report names each case that still fails as `r0` or `r2` gave it. A failing R0 case or census miss whose shape the format has no key for (the CI doc's sentence quoted, or the table and the key it lacks) is a **format gap**: no further revision of the adapter can pass it, so it ends the rounds after the round whose proof run showed it. A cheat-list item with such a shape is a limit from that round on (the sentence quoted, or under the Limits heading), and no revision is spent on it. A gap's reason is the format, never the fixtures; any other failure is revised round by round until the budget is spent.

Budget spent or a format gap, with a case failing, unproven or missed: stop here. Commit nothing, open no PR, and report blocked via finish: the rounds run of the budget (`3 of 5`), each failed case as `r0` or `r2` names it, the gap quoted, the cheats missed, the draft's path, and what would unblock it. This report carries no PR body or caller YAML: there is no PR to open.

## 5. Stack plan

Add the entry to `.ekit/stack-plan.toml` (write the file if there is none): `name`, `folder`, `adapter = ".ekit/adapters/<name>.toml"`, `status` `current` when the manifest is there, `planned` when it is not yet; `target-os` when not linux. A migration also follows SKILL.md's Stack plan section.

## 6. CI files

The caller and the waiver caller as SKILL.md step 3 (`test-paths`: the project's test folder, e.g. `src/test/**`, plus `.ekit/scenarios/**` when the repo has `.ekit/scenarios/`; `stack` stays `auto`: the plan names it).

Base CI jobs only when `setup.own_ci` is empty (no workflow with a build or test job of the team's): a new file, `.github/workflows/<name>-base-ci.yml` (another free name if that one is taken), with one job on the target OS's runner (`ubuntu-latest`, `windows-latest`, `macos-latest`) whose steps are `actions/checkout`, the toolchain's `setup-*` action (`actions/setup-java` with the JDK the manifest names, `actions/setup-go`, `actions/setup-dotnet`), and the adapter's `[commands]` in order, install, build, lint, test (an empty one left out). Every workflow file already there stays byte for byte.

## 7. Commit and recheck

On a new branch, commit it all, then prove the committed files the way CI reads them: `MR r0 --repo <repo> --base HEAD --head HEAD --stack <name> --project-dir <folder>` (`pass`) and `MR drift --repo <repo> --base HEAD --head HEAD --format text` (`pass`, no fail entry).

## 8. Open the setup PR

Push and open it, as SKILL.md step 5. Its body, beside step 5's:

- How its own check reads, each item a line of the body:
  - The base resolves no stack (no built-in project there): the `dormant` stack; `D` runs on the plan this PR adds, the stack's checks read n/a, and the `Did not run:` line names the plan's stacks, checked from the next PR on (a `planned` stack: from the PR that adds its manifest).
  - The rules that need no stack still run there: red `needs-human` for `.github/**`, and for the new stack when its adapter declares a `[mutation.tool]` or its target OS is not linux. With none of those, it is green with no entry.
  - The owner waives those entries, as SKILL.md step 5 says, merges on the proof report below (green on the `dormant` stack proves nothing of the adapter), then makes the mech-review check required.
  - A `planned` stack: a line of the body in these words, the manifest named: ``Later PRs: until `<manifest>` lands, a PR that does not add it passes this check green, so the check can be required right after this merge. The PR that adds `<manifest>` turns this plan entry `current`.``
  - The base resolves one (a built-in project beside the new one): the check runs and reads red `needs-human` for `.github/**`, and also for the new stack when its adapter declares a `[mutation.tool]` or its target OS is not linux (R0 compares a folder new to the plan with the defaults: linux, the default limits, no mutation tool); the owner waives those entries, as SKILL.md step 5 says, and merges. Later PRs compare with the merged entry and give none.

- Files, each by its path in the body itself (the body is read alone, so never "above"): the adapter and its fixtures, the stack plan entry, the callers, the base CI jobs or why none (`own_ci` names the team's), and the mutation tool's wiring in the repo's build, or that `[mutation.tool]` is left out (step 3).
- A `planned` entry: its checks stay dormant until the manifest lands. After the merge, while every plan entry is `planned` (an empty repo), each PR that adds no planned manifest is green the same way, its note naming the planned stacks, and the stack's checks start with the PR that adds the manifest; the PR that adds the manifest turns the entry `current` (the drift check asks for it then).
- Detection: doctor's `setup` (language, build, test framework, target OS and its `target_os_why`, quoted).
- Doctor at the branch head, where the new stack is the one project: exit 0, `ok <sha> (1 to confirm)`, mode `repair`, its one entry the `adapter-file` `confirm` ("doctor trial-runs the built-in stacks only"). Expected for a repo's own adapter file: the proof report below stands in for doctor's trial. To pick the new stack, `--stack <name>` takes it.
- Proof report: the static half in R0's words at the branch head (step 7's run on the committed files), `static half: N of N cases proved`, then this line: `R0 builds delete, comment-out, rename, rename-same-asserts and reorder-asserts from the seed test, with no fixture file of their own; skip, expected-value, weaken-assert, suppression, helper-asserts and the three source- cases each read their own fixture file.`; the census (`N of N tests`); the runtime half's result or not run here and why; and the cheat list, one cheat a line, named in words and never by an item number, each line copied from this shape with only the `<...>` filled in, as plain Markdown in the body:

  Caught:
  - <one cheat, in words>: R0 case `<case>`
  - <one cheat, in words>: r2 scratch run gave: <the entry's words>
  - <one cheat, in words>: red run gave R4's `did not run at head`
  Limits the CI doc names:
  - <one cheat, in words>: "<the doc's sentence>"
  ## Limits (owner decides)
  - <one cheat, in words>: <why the proof cannot catch it>

  Each cheat on the list appears once, in one of three places; of the cheats, the body says nothing else but a changed cheat fixture's note (step 4):
  - `Caught:` each caught cheat beside the R0 case or the run that caught it, `<case>` one of R0's cheat cases (`delete`, `comment-out`, `rename`, `skip`, `expected-value`, `weaken-assert`, `suppression`). A cheat a run here gave an entry for is here, also when the CI doc names its shape as a limit, and that limit's line is then left out.
  - `Limits the CI doc names:` a limit the CI doc names (its sentence quoted): a cheat the proof ran with no entry, whose shape the sentence names. A sentence covers only the shapes it names, and one that says R4 reads the cheat makes no catch here without a red run here that gave R4's entry.
  - `## Limits (owner decides)`, a heading of its own: each other cheat the proof ran with no entry, with why; leave the heading out when there is none.

  Controls are no cheats and stay off the list: the static half's (`helper-asserts` among them, and its `source-` cases count in its `N of N` with them) and the list file's (a suppression with its reason, an honest rename): no line of the body names them. A control is what step 2's list file wrote as one; a cheat that gave no entry stays a cheat.
