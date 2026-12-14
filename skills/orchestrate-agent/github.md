# GitHub

REST only (`gh api 'repos/{owner}/{repo}/…'`, placeholders from the git remote): GraphQL-backed `gh issue view`, `gh pr checks`, `gh run rerun` are refused in cloud sessions. Page every list `per_page=100&page=<p>`, p = 1, 2, … until a page's list (a plain list, or the `.check_runs` / `.statuses` array) holds fewer than 100 (`--paginate` can stop after page 1).

- An issue: `gh api 'repos/{owner}/{repo}/issues/<N>'`, its comments `gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100&page=<p>'`. Its acceptance criteria are the spec; link the issue in every brief, commit and PR.
- A PR's checks and a rerun: [ci-rounds.md](ci-rounds.md).
