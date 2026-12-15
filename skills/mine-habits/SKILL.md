---
name: mine-habits
description: Mine this workspace's past sessions for what the user keeps correcting, and turn each repeat into a check (through mistake-to-check) or a line of the user's own `<name>-mode` skill. Use when the user wants to find what they keep correcting the agent on, or to make repeated corrections stick.
---

Past sessions in, a short list out: each correction the user made in two or more time slices, sorted into a **check** or a **preference**. Nothing is written until the user picks.

This skill runs no kit tool; mistake-to-check does, through `ekit`, the command on the `[ekit] Entry command:` session line; no such line → [entry.md](entry.md).

## 1. Find this workspace's sessions

Claude Code keeps each session as `<config>/projects/<slug>/<session id>.jsonl`:

- `<config>`: `$CLAUDE_CONFIG_DIR`, else `~/.claude`. Try both; use the first that has the folder.
- `<slug>`: the working directory's absolute path, each character not a letter or digit replaced by `-` (`/home/me/my.app` → `-home-me-my-app`).

List its files by absolute path, `ls -d "${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/<slug>"/*.jsonl`, else the same with `$HOME/.claude`: the shell expands the variables, never you. Read that folder only. Never another workspace's folder, and never the whole `projects/` folder (no `grep -r` over it). No folder, or no session in it → say so and stop.

Each line is one JSON record. A `"type":"user"` record whose content is a string is what the user typed; `timestamp` dates it.

## 2. Mine: one subagent per time slice

Date each session by its first `timestamp`. One slice per calendar month; all in one month → one per week; more than 8 slices → merge neighbours down to 8.

Brief one subagent per slice, in parallel, with its files' paths only, copied from that list, however small the files; never read them yourself. Each reads its slice blind to the others, so a repeat across slices is not one reader's bias. It writes nothing. It returns each moment the user corrected the agent: the user's words quoted, what the agent had done, what the user wanted instead, the file. A new request, praise or a question is not a correction.

## 3. Keep what repeats

Group the corrections by what the user wanted, whatever the wording. A pattern counts when two or more slices show it. Seen in one slice only → dropped: name the dropped ones in one line, and offer none of them as a choice.

## 4. Sort

Ask mistake-to-check's first question of each pattern: can a machine decide it, yes or no, from files, the diff or an exit code, with no judgment?

- **Yes: a check.** It goes to mistake-to-check, one pattern per run. Its sessions are the evidence; its second slice is the second example.
- **No: a preference.** One imperative line in the user's own `<name>-mode` skill (`<config>/skills/<name>-mode/SKILL.md`, made if missing), outside this kit and the repo. Keep that skill short: a line per preference.

## 5. Confirm, then write

Show one row per pattern: what the user wants, its slices, check or preference, and the line or the check. Then ask by multiple choice (AskUserQuestion where there is one, else one numbered option per line, such as all, each alone, none; end the turn): which to write, and `<name>` if unknown.

Nothing is written before the answer: no file, no mistake-to-check run, no scratch file. A go-ahead given before the user saw the list is not an answer: ask anyway.

Then, for each pattern picked: a check → run mistake-to-check with it and give back its result line; a preference → add its line, and give back `Preference added: <line> (<name>-mode)`.
