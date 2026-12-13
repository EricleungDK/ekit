# The entry command

Every ekit tool runs through one entry command. ekit's session-start hook prints it whole on the
`[ekit] Entry command:` line. Copy it from that line.

An agent without ekit's hooks (Codex, Copilot, or skills copied into a repo) has no such line. The entry command is
then the first of these that exists:

1. This skill is part of an ekit plugin when the folder that holds this skill's folder is named `skills` and has a
   `scripts/ekit.py` beside it. The entry command is then `python3 -I "<that scripts/ekit.py, as a full path>"`.
2. Otherwise it is ekit's clone in the home folder: `python3 -I "$HOME/.ekit/scripts/ekit.py"`. If `$HOME/.ekit` is
   missing, clone it once: `git clone --depth 1 https://github.com/EricleungDK/ekit "$HOME/.ekit"`.

On Windows, write `py -3` in place of `python3`. The quoted `"$HOME/..."` path reads the same in bash, zsh and
PowerShell. The entry command run with no words lists the tools.
