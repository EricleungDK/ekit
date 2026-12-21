# Human gates

User-owned steps: owner approvals, merges, rewrites of reviewed commits, relaxing a test or security check, deploys, promotions; and any action the permission classifier denies: stop, never route around it (another tool, a later turn).

Hand each over as a Needs-you block (finish skill, blocked branch), or the settings rule allowing it; each is a row in [decision-log.md](decision-log.md). A `!` command runs only typed as the first character in the PC's terminal (via Remote Control from a phone it is text): give the plain-shell form too.

After the user acts, verify (`git status`, a count, the test) before moving on; hand edits may miss a line: check the file compiles and tests pass.

Dispatch waits for the user only on a choice that is theirs: an item past the spec (work beyond the issue's acceptance criteria or the task's outcomes) or a gap that changes what gets built ([free-form.md](free-form.md)). Else dispatch at once, with the checklist, its units (name, files, items, verify command, depends on), seams, verify commands and Needs-you rows in that same message; the user redirects while units run. A Needs-you row holds its own step, never the dispatch. A push waits for the answers to the rows asked at dispatch; dispatch never does.

One gate goes in the checklist, asked at dispatch (protected paths: the router's step 3):

- CI monitor: a harness forbidding CI polling (no `gh pr checks --watch`, no wake-up loops) wakes a PR's session only via its CI monitor (Auto-fix). Ask once: one Needs-you row covering every PR the run opens; an approval naming PRs does not cover a later one.
