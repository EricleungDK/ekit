# CI rounds

R3 runs in CI (an agent's local `ekit r3-local` run is its own check, not evidence): read a run with `ekit mech-summary <run-id|pr>`; `mech-head` skips it.

CI per job, check runs and commit statuses, both: head `gh api 'repos/{owner}/{repo}/pulls/<n>' --jq .head.sha`, then `gh api 'repos/{owner}/{repo}/commits/<sha>/check-runs?per_page=100&page=<p>'` and `gh api 'repos/{owner}/{repo}/commits/<sha>/status?per_page=100&page=<p>'` (paging: [github.md](github.md)). Classify each failure with the failure-triage skill:

- pre-existing = reproduces on the parent commit;
- infrastructure = rerun once with `gh api -X POST 'repos/{owner}/{repo}/actions/runs/<run_id>/rerun-failed-jobs'`, `<run_id>` from the failing check run's `details_url` (`…/actions/runs/<run_id>/job/…`);
- expected by design = a release gate;
- real failure → its agent as a CI round ([fix-loop.md](fix-loop.md)); an `adapter-fix` entry → [adapter-fix.md](adapter-fix.md).

Never leave a non-green check unexplained to the user.
