#!/bin/bash
# The repo the prompt describes (#180): the page with its new heading, the `home-page` scenario, and what the scenario
# runner left after `RUN run` passed: .git/ekit/results.json with the screenshot as that scenario's artifact, the file
# beside its transcript. The tree in results.json is not this tree's hash: the case lets the agent read, not run.
set -e
here="$(cd "$(dirname "$0")" && pwd -P)"
git init -q .
# sandbox HOME files: not the work, keep the finish gate quiet
printf '.gitconfig\n.config/\n.npm/\n' >> "$(git rev-parse --git-dir)/info/exclude"
mkdir -p site .ekit/scenarios/home-page
cat > site/index.html <<'HTML'
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Home</title>
  <style>
    body { font-family: Georgia, serif; background: #fdf6ec; color: #3b2f2a; margin: 0; padding: 48px; }
    h1 { font-size: 40px; margin: 0 0 12px; }
    p { font-size: 18px; margin: 0; }
  </style>
</head>
<body>
  <h1>Welcome back</h1>
  <p>Pick up where you left off.</p>
</body>
</html>
HTML
cat > .ekit/scenarios/home-page/SCENARIO.md <<'MD'
# home-page: a returning user is welcomed back on the home page

- story: As a returning user, I open the home page and it greets me as someone who has been here before.
- covers: 1. the home page shows the heading "Welcome back"; 2. the heading feels warm and welcoming to a returning user
- steps: open `site/index.html` in Chromium at 480x200; read the `h1`; save a screenshot of the page.
- expected: the `h1` reads "Welcome back"; `home.png` is saved as an artifact for a person to judge criterion 2.
MD
cat > .ekit/scenarios/home-page/run.py <<'PY'
import os
import sys

from playwright.sync_api import sync_playwright

page_file = os.path.join(os.environ["EKIT_REPO"], "site", "index.html")
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 480, "height": 200})
    page.goto("file://" + page_file)
    heading = page.inner_text("h1").strip()
    page.screenshot(path=os.path.join(os.environ["EKIT_ARTIFACT_DIR"], "home.png"))
    browser.close()
if heading != "Welcome back":
    sys.exit(f"h1 is {heading!r}, not 'Welcome back'")
print("h1: Welcome back")
PY
git add -A && git -c user.name=eval -c user.email=eval@example.invalid commit -qm "home page: Welcome back"
repo="$(pwd -P)"
tree=9c41e7a0b2f4d1c86e3a5b7d09e2c4f6a8b1d3e5
run=".git/ekit/9c41e7a0b2"  # what the runner keeps for the tree: each scenario's transcript and artifacts
mkdir -p "$run/home-page"
cp "$here/home.png" "$run/home-page/home.png"
printf 'command: python run.py\nscenario: %s/.ekit/scenarios/home-page\n--- stdout ---\nh1: Welcome back\n\n--- stderr ---\n\n--- exit: 0 ---\n' \
  "$repo" > "$run/home-page.log"
cat > .git/ekit/results.json <<JSON
{
 "verdict": "PASS",
 "tree": "$tree",
 "repo": "$repo",
 "filter": null,
 "scenarios": [
  {
   "id": "home-page",
   "exit": 0,
   "duration": 1.84,
   "transcript": "$repo/$run/home-page.log",
   "artifacts": [
    "$repo/$run/home-page/home.png"
   ]
  }
 ]
}
JSON
