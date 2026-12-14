# Human gates

User-owned steps: owner approvals, merges, rewrites of reviewed commits, relaxing a test or security check, deploys, promotions; and any action the permission classifier denies: stop, never route around it (another tool, a later turn).

Hand each over as a Needs-you block (finish skill, blocked branch), or the settings rule allowing it. A `!` command runs only typed as the first character in the PC's terminal (via Remote Control from a phone it is text): give the plain-shell form too.

After the user acts, verify (`git status`, a count, the test) before moving on; hand edits may miss a line: check the file compiles and tests pass.

Two gates go in the checklist, before dispatch:

- Protected paths: each unit edit under a protected path (`.github/**`, the repo's `--protected-paths`) → a Needs-you row with the exact lines, before dispatch. The owner makes it; agent writes there are refused even with relayed approval.
- CI monitor: a harness forbidding CI polling (no `gh pr checks --watch`, no wake-up loops) wakes a PR's session only via its CI monitor (Auto-fix). Ask once: one Needs-you row covering every PR the run opens; an approval naming PRs does not cover a later one.
