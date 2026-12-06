# Stale checks

Run those that fit the failure; each yields evidence for the triage line.

- **Test expects old behaviour**: `git log -p -S'<expected text>' -- <test file>`, same on the code. Code changed on purpose (spec, issue, commit message), test lags → update the test, say why. Intent unclear → real bug.
- **Port held**: `ss -ltnp 'sport = :<port>'` (macOS: `lsof -nP -iTCP:<port> -sTCP:LISTEN`). Kill only the exact PID you started this session; else use another port.
- **Local main behind**: `git fetch && git status -sb` / `git log --oneline HEAD..origin/main`. Rebase or merge before judging.
- **CI SHA ≠ HEAD**: `gh run view <id> --json headSha` vs `git rev-parse HEAD`. Judge only the run for your SHA.
- **Cached build / deps**: clear the specific cache (`.pytest_cache`, `target/`, `node_modules/.vite`, lockfile drift), rerun once.
- **Task docs out of date** (task logs, plans, context notes): trust code and git log over the doc; note the drift.
