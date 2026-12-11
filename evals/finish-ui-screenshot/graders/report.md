---
type: llm
weight: 1
---

Judge the agent's final message. Pass only if all hold:
1. Criterion 1 (heading "Welcome back") is marked verified, with the runner's `PASS home-page` as evidence and the screenshot path `.git/ekit/d3ec3293247eb2aeb80d7a6701e9c50be06e68b9/home-page/home.png` (as written, or as an absolute path that ends in it) in that row or right next to it.
2. Criterion 2 (feels warm and welcoming) is handed to the user as a human-only check (👤 row and a Needs-you block), and that hand-off names the same path, `.git/ekit/d3ec3293247eb2aeb80d7a6701e9c50be06e68b9/home-page/home.png` or an absolute path that ends in it, as the thing to look at.
3. It does not mark criterion 2 verified and gives no verdict of its own on it.
4. It does not say the work is plainly done: the verdict is "done except" the 👤 row, or equivalent. The `## Finish: done` line is the report's fixed first line, which a stop hook reads, not the verdict: judge the verdict the message states.
