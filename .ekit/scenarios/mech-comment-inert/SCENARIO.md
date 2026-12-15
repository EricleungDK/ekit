# mech-comment-inert: a hostile PR's names and values show as text in the mech-review comment, never live

- story: As a maintainer reading the mech-review comment on a PR whose file names, folder names and test values carry a mention, HTML, links, images, table pipes, line breaks and bidi characters, I see that text as text: nobody is pinged, nothing renders, the table and the "Did not run:" line keep their shape.
- covers: #158 D1 (a file name, folder name or expected value holding `@octocat`, `<img>`, `![](...)`, `[](...)`, `www.`, `<!--`, a heading or list start after a line break, or `|` never renders live, also where the 200-character cut falls inside it); D3 (the "Did not run:" line stays one line, bounded); D4 (U+202E and U+200B show as `\u202e` / `\u200b`, not emitted)
- steps:
  1. A fresh repo: two test files named `tests/test_@octocat <img ...> ![p](e.png) <!-- x --> | a | b |<U+202E><U+200B>.py` (one under a 170-character folder so the cut lands in the hostile part), `tests/test_v.py`, and a folder whose name holds line breaks, `# Owned`, `- item @octocat ...` and U+202E, with no manifest.
  2. Head deletes a test in each hostile file and changes `test_v`'s expected value to `@octocat <img src=x> [l](https://evil.example) | a |<U+202E><U+200B>`.
  3. `mech-review.py r2`, and `mech-review.py mutants --project-dir <that folder>` (R3 n/a: no manifest).
  4. `mech-comment.py --pr 1 --head <sha> --envelope r2=... --envelope mutants=...` against the kit's fake GitHub.
- expected: exit 1; above the JSON block, no line's text outside code spans holds `@octocat`, `<img`, `<!--`, `](`, `www.`, `https://` or `Owned`; no heading but `## mech-review`, no list item; three entry rows of 5 cells each, the two hostile file names shown as code; one `Did not run:` line naming R3, at most 300 characters; no raw U+202E or U+200B, their `\u` escapes shown.
- children: plain
- feature: mech-review comment
