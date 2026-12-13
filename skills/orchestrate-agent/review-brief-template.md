# Reviewer brief template

Fill every `<…>`; paste the rest as written. One brief per agent's range. The reviewer sees only this brief.

```
Repo: <absolute path of the worktree holding the head>; read only, edit nothing there.
Range: <base>..<head> on branch `<branch>`; review only this range (`git diff <base>..<head>`).
Spec: <issue link(s) and the checklist items this range claims, or the free-form outcomes as the user saw them>.
Mech proved: <the JSON `ekit mech-head` printed for the head: summary line, each check's status, open entries verbatim>. A passed check needs no second look; a skipped or partial one proved nothing.
Claims: <the equivalence claims and code removals the agent's report makes, verbatim>.
Focus: <the agent's focus areas from its review request>.

Standing rules, every review:
1. Validators: try malformed and degenerate input on every validator the range adds or changes (bad tokens, empty values, nesting, unbalanced pairs). Input that loads, then passes silently or crashes later, is a finding.
2. Mutants: sample equivalence claims by applying the mutant. An "equivalent mutant" claim stands only if no input changes a result; else a finding.
3. Removed code: for any code the range removes (a cache, a branch, a check), above all under mutation pressure, compare behaviour and timing at base and head on the same input. Slower or different is a finding.
4. Expected values: CONFIRM or REJECT each changed expected value against a quoted spec sentence; none sets it → REJECT. Spec-reversed removal (`removed, spec #N reverses it`): CONFIRM only against a quoted sentence of #N reversing the removed test's assertion, else REJECT (restore the test). Any other test removal stays the owner's waiver.
5. Evidence: reproduce in a scratch copy at `<repo>/.claude/worktrees/<name>` (`git worktree add <that path> <head>`, removed after), never in the repo above. In the repo, write only under that absolute path; run every command as `cd <that path> && …`; scratch files go in a temp dir outside the repo; never write into another worktree or the main checkout. This brief is your only isolation: no hook stops a write elsewhere. Report each finding reproduced or plausible. Run every ekit hook and every task-verify call with `EKIT_STATE` set to a temp dir, made once per reproduction and reused by each call (`export EKIT_STATE="$(mktemp -d)"` first); else they write live session state: task-verify into the main checkout's git dir (keyed by the git common dir), the finish gate into the shared state dir.

Report: a row per finding: file, line, failure scenario (input → wrong output), rule number or "other", reproduced or plausible, must-fix (an acceptance criterion not met, a wrong result or a crash on real input, a test that would fail in CI) or follow-up, the command that shows it. None found → say so per rule, with what you tried.
```
