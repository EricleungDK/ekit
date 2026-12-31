"""PreToolUse hook (matcher Bash): refuse a push or a PR merge while the checkout it runs in has work left unhandled.

A command that pushes is `git push` in any spelling a shell line gives it (after `&&`, `||`, `;`, `|`, a line break or
`(`; behind `NAME=value` words and the wrappers that run a command, such as env, timeout, nice and sudo, with their
options; inside a `sh -c`/`bash -lc` string; across a backslash-newline; with git's own options before `push`:
`-C <dir>`, `-c <key=value>`); one that merges is `gh pr merge` or `gh api` with `-X PUT` on a `pulls/<n>/merge` path.
A heredoc's body is data, never a command; a `<<` in quotes or in $(( )) starts none. Every other command is let
through at once, with no git call. A push is judged in the checkout it runs in: the hook's cwd, moved by `cd <dir>`
and `git -C <dir>` as the shell would move it.

Refused (exit 2, the reason on stderr, as Claude Code's PreToolUse protocol reads a block) while, at that checkout:
- a `Mistake:` entry of the mistake log (.ekit/mistakes), new on the branch, is open: no mistake-to-check result
  committed at HEAD cites it (ekit.py's open_mistakes, as `ekit mech-head --pre-push` asks it). A result not committed
  closes none. A `Mistake:` entry that a merge on HEAD's first-parent chain since the merge-base brought in through
  another parent (main's entries, through a merge of main) is not the branch's, however stale origin/main is here; one
  only the merge result holds, or one HEAD does not hold yet, is.
- the repo's `.ekit/pre-push.toml`, as HEAD holds it, names a command with no passing `task-verify run` on the files
  at HEAD (HEAD's tree; task-verify's records and its `covers` declarations), or does not read. A pass counts only
  when HEAD was a commit of those same files when it ran (task-verify's `head_tree`): a command may judge the commit
  (R2's --head HEAD), so a pass on files not committed yet says nothing of the commit that holds them later.
  No file: nothing to run.
The message names each one and ends with one `[ekit] Next:` line: what to run, then push again.

Fails open, loudly: not a git checkout, a folder that does not exist, no mistake log, no file: let through. An error of
the kit itself lets the command through with one line on stderr, never a traceback that would stop every push.

.ekit/pre-push.toml:
    format = 1
    [[command]]
    run = "<a shell command, run from the repo top>"
    why = "<the mistake it catches before a push: incident sha or #N>"
Read with tomllib (python 3.11+); an older python reads this shape only: `key = value` lines (a whole number, a
"basic" or 'literal' string), `[[command]]` headers and `#` comments.
"""
import json
import os
import re
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # -I drops the script dir from sys.path

import ekit  # noqa: E402 - the mistake log's reader and the entry command
import launcher  # noqa: E402 - imported after the sys.path line above, like the one before it

try:
    import tomllib
except ImportError:  # python 3.9 and 3.10: toml_lite reads the file's own shape
    tomllib = None

REFUSE = 2
PRE_PUSH = ".ekit/pre-push.toml"
PUNCT = "();<>|&\n"  # shlex's punctuation: separators and redirections come out as words of their own
KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{"}
# a program that runs the rest of its words as a command: {name: (its options that take a value, the words it takes
# after its options before the command)}; timeout takes its duration
WRAPPERS = {"env": ({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}, 0), "command": (set(), 0),
            "exec": ({"-a"}, 0), "nohup": (set(), 0), "time": ({"-f", "-o"}, 0), "nice": ({"-n", "--adjustment"}, 0),
            "timeout": ({"-s", "--signal", "-k", "--kill-after"}, 1), "stdbuf": ({"-i", "-o", "-e"}, 0),
            "sudo": ({"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "--user", "--group", "--host", "--prompt",
                      "--chdir", "--role", "--type", "--other-user", "--close-from"}, 0)}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SHELL_VALUE = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
NESTING = 3  # shell strings inside shell strings read, at most
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.S)
GIT_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"}
PULL_MERGE = re.compile(r"(?:^|/)pulls/\d+/merge/?")
# what a line holds that the shell reads no `<<` in: a quoted string, an arithmetic $(( ))
NO_HEREDOC = re.compile(r"\$\(\(.*?\)\)|'[^']*'|\"(?:\\.|[^\"\\])*\"")
HEREDOC_OP = re.compile(r"(?<!<)<<(?!<)")
DELIMITER = re.compile(r"-?\s*(['\"]?)([A-Za-z0-9_.-]+)\1")


def heredoc_end(line):
    """the word that ends the heredoc a line starts, None when it starts none: a `<<WORD` the shell reads as one,
    outside quotes and $(( )), never a here-string `<<<`"""
    masked = NO_HEREDOC.sub(lambda m: " " * len(m.group()), line)
    op = HEREDOC_OP.search(masked)
    m = DELIMITER.match(line, op.end()) if op else None
    return m.group(2) if m else None


def without_heredocs(command):
    """command with each heredoc's body taken out (its lines are data), its `<<WORD` line kept"""
    kept, end = [], None
    for line in command.split("\n"):
        if end is not None:
            end = None if line.strip() == end else end
            continue
        kept.append(line)
        end = heredoc_end(line)
    return "\n".join(kept)


def words(command):
    """the shell words of command, each separator a word of its own, line continuations joined; split at whitespace
    when quotes do not pair"""
    text = without_heredocs(command.replace("\\\n", ""))
    lex = shlex.shlex(text, posix=True, punctuation_chars=PUNCT)
    lex.whitespace, lex.whitespace_split = " \t\r", True
    try:
        return list(lex)
    except ValueError:
        return re.findall(r"[();|&\n]+|[^\s();|&]+", text)


def segments(ws):
    """the simple commands of a word list: the runs of words between separators (`;`, `&&`, `|`, `(`, a line break)"""
    out, cur = [], []
    for w in ws:
        if w and set(w) <= set("();|&\n"):
            out.append(cur)
            cur = []
        else:
            cur.append(w)
    return [s for s in out + [cur] if s]


def after_wrapper(seg, i, takes, positional):
    """the index of the command a wrapper (WRAPPERS) runs, its words starting at i: its options, each value of one in
    takes, a `--`, then `positional` words skipped"""
    while i < len(seg) and seg[i].startswith("-") and seg[i] != "--":
        i += 2 if seg[i] in takes else 1
    i += seg[i:i + 1] == ["--"]
    return i + positional


def program(seg):
    """the words of a simple command from its program on: `NAME=value` words, shell keywords and the wrappers that run
    a command (env, timeout, nice, sudo...) with their options left out"""
    i = 0
    while i < len(seg):
        if seg[i] in KEYWORDS or ASSIGN.fullmatch(seg[i]):
            i += 1
        elif name(seg[i]) in WRAPPERS:
            i = after_wrapper(seg, i + 1, *WRAPPERS[name(seg[i])])
        else:
            break
    return seg[i:]


def shell_string(ws):
    """the command string of `sh -c STRING` (also -lc, -ec, after -o VALUE and other options); None for a shell that
    runs a script file or reads its input"""
    i = 1
    while i < len(ws) and ws[i][:1] in "-+" and ws[i] != "--":
        if ws[i][:2] != "--" and "c" in ws[i][1:]:
            return ws[i + 1] if i + 1 < len(ws) else None
        i += 2 if ws[i] in SHELL_VALUE else 1
    return None


def name(word):
    """a program's name, without its folder and a Windows `.exe`"""
    base = re.split(r"[\\/]", word)[-1].lower()
    return base[:-4] if base.endswith(".exe") else base


def git_push(ws, cwd):
    """the folder a `git ... push` runs in, after its -C options; None when the git command is another"""
    i = 1
    while i < len(ws) and ws[i].startswith("-"):
        if ws[i] == "-C" and i + 1 < len(ws):
            cwd = os.path.join(cwd, os.path.expanduser(ws[i + 1]))
        i += 2 if ws[i] in GIT_VALUE else 1
    return cwd if ws[i:i + 1] == ["push"] else None


def gh_merge(ws):
    """True for `gh pr merge` and for `gh api` with PUT on a pull request's merge path"""
    if ws[1:3] == ["pr", "merge"]:
        return True
    put = any(a in ("-X", "--method") and b.upper() == "PUT" for a, b in zip(ws, ws[1:])) or any(
        w.upper() in ("-XPUT", "--METHOD=PUT") for w in ws)
    return ws[1:2] == ["api"] and put and any(PULL_MERGE.search(w) for w in ws[2:])


def targets(command, cwd, depth=0):
    """the folders the pushes and merges of command run in, in order, each once; a `cd <dir>` moves the ones after it;
    a shell's -c string is read as a command of its own"""
    found = []
    for seg in segments(words(command)):
        ws = program(seg)
        if not ws:
            continue
        prog, at = name(ws[0]), []
        if prog == "cd" and len(ws) > 1 and ws[1] != "-":
            cwd = os.path.join(cwd, os.path.expanduser(ws[1]))
        elif prog == "git":
            at = [git_push(ws, cwd)]
        elif prog == "gh" and gh_merge(ws):
            at = [cwd]
        elif prog in SHELLS and depth < NESTING and shell_string(ws) is not None:
            at = targets(shell_string(ws), cwd, depth + 1)
        found += [d for d in at if d and d not in found]
    return found


def git(top, *args):
    """git's stdout, stripped; None when git fails (no repo, no such folder, no such object)"""
    try:
        r = subprocess.run(["git", "-C", top, *args], capture_output=True)
    except OSError:  # no such folder on Windows, no git
        return None
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def checkout(folder):
    """the top folder of the checkout folder is in, as the OS spells it; None outside any"""
    top = git(folder, "rev-parse", "--show-toplevel")  # None for a folder that is not there
    return os.path.normpath(top) if top else None


def toml_value(text, n):
    """the value of a `key = value` line of toml_lite: a whole number or a string, a `#` comment after it"""
    m = re.fullmatch(r"(\d+)\s*(#.*)?", text)
    if m:
        return int(m.group(1))
    if text[:1] == '"':
        try:
            v, end = json.JSONDecoder().raw_decode(text)
        except ValueError:
            v, end = None, 0
    else:
        end = text.find("'", 1) + 1 if text[:1] == "'" else 0
        v = text[1:end - 1]
    if not isinstance(v, str) or not end or not re.fullmatch(r"\s*(#.*)?", text[end:]):
        raise ValueError(f"line {n}: `{text}` is no whole number or one-line string")
    return v


def toml_lite(text):
    """the file's shape as tomllib reads it, on a python without tomllib"""
    data, table = {}, None
    for n, line in enumerate(text.split("\n"), 1):
        if re.fullmatch(r"\s*(#.*)?", line):
            continue
        if re.fullmatch(r"\s*\[\[\s*command\s*\]\]\s*(#.*)?", line):
            table = {}
            if not isinstance(data.setdefault("command", []), list):
                raise ValueError(f"line {n}: `command` is a key and a table")
            data["command"].append(table)
            continue
        m = re.fullmatch(r"\s*([A-Za-z0-9_-]+)\s*=\s*(.*?)\s*", line)
        if not m:
            raise ValueError(f"line {n}: not `key = value` or `[[command]]` (python 3.11+ reads any TOML)")
        into = data if table is None else table
        if m.group(1) in into:
            raise ValueError(f"line {n}: `{m.group(1)}` is given twice")
        into[m.group(1)] = toml_value(m.group(2), n)
    return data


def checked(data):
    """([(run, why)], None) of a read file, else (None, what is wrong)"""
    fmt = data.get("format")
    if type(fmt) is not int or fmt != 1:
        return None, "it has no `format = 1`" if fmt is None else f"`format = {fmt!r}`: this ekit reads format 1"
    extra = sorted(set(data) - {"format", "command"})
    if extra:
        return None, f"unknown key `{extra[0]}`: a file holds `format` and `[[command]]` tables"
    tables = data.get("command", [])
    if not (isinstance(tables, list) and all(isinstance(t, dict) for t in tables)):
        return None, "`command` is not a list of `[[command]]` tables"
    found = []
    for n, t in enumerate(tables, 1):
        bad = sorted(set(t) - {"run", "why"})
        if bad:
            return None, f"command {n}: unknown key `{bad[0]}`: a command has `run` and `why`"
        for key in ("run", "why"):
            if not (isinstance(t.get(key), str) and t[key].strip()):
                return None, f"command {n}: `{key}` is no text (a command has `run` and `why`, each a string)"
        found.append((t["run"], t["why"]))
    return found, None


def commands_of(raw):
    """([(run, why)], None) of the file's bytes, else (None, what is wrong)"""
    try:
        text = raw.decode("utf-8-sig")
        data = tomllib.loads(text) if tomllib else toml_lite(text)
    except (ValueError, RecursionError) as e:  # TOMLDecodeError and UnicodeDecodeError are ValueErrors
        return None, str(e) or type(e).__name__
    return checked(data)


def quoted(cmd):
    return f"'{cmd}'" if "'" not in cmd else shlex.quote(cmd)


def why_red(tv, top, cmd, head_tree):
    """None when cmd passed on HEAD's files while HEAD was a commit of those files (its own run or a covering
    command's), else why not. A pass on files not committed then judged another commit: a command may read the commit
    (R2's --head HEAD), not the files. A run task-verify recorded with no head_tree (an older ekit) does not count."""
    covers = tv.covering(top, cmd, tv.checkout(top))
    runs = [r for r in tv.runs_of(top) if r.get("cmd") in (cmd, *covers)]
    here = [r for r in runs if r.get("tree") == head_tree]
    answer = tv.on_these_files([r for r in here if r.get("head_tree") == head_tree], cmd, covers)
    if answer:
        return answer[0]
    if any(r.get("rc") == 0 for r in here):
        return "its pass ran on files HEAD did not hold then (they were not committed yet): run it again on this commit"
    return "no run on the files at HEAD" if any(r.get("cmd") == cmd for r in runs) else "no run recorded"


def pre_push(tv, top, entry):
    """(lines, next steps) for .ekit/pre-push.toml as HEAD holds it"""
    held = subprocess.run(["git", "-C", top, "show", f"HEAD:{PRE_PUSH}"], capture_output=True)
    if held.returncode:
        return [], []
    cmds, wrong = commands_of(held.stdout)
    if wrong:
        return ([f"{PRE_PUSH} at HEAD does not read: {wrong}"],
                [f"fix {PRE_PUSH} (its format: docs/reference.md, Push gate) and commit it"])
    head_tree = git(top, "rev-parse", "HEAD^{tree}")
    lines, steps = [], []
    for run, why in cmds:
        cmd = " ".join(run.split())  # as task-verify keeps a one-word command line
        red = why_red(tv, top, cmd, head_tree)
        if red:
            lines.append(f"Pre-push command not passed on the files at HEAD: `{cmd}`: {red} (it catches: {why})")
            steps.append(f"run `{entry} task-verify --repo {launcher.shown(top)} run -- {quoted(cmd)}`")
    return lines, steps


def merged_in(top, base):
    """the names of the mistake log's files that a parent other than the first of a merge on HEAD's first-parent chain
    since base holds: what such a merge brought in (main's entries) is not the branch's work. One ls-tree per parent"""
    names = set()
    for row in ekit.git_bytes(top, "rev-list", "--first-parent", "--merges", "--parents", f"{base}..HEAD").split(b"\n"):
        for parent in row.split()[2:]:
            names |= set(ekit.log_at(top, os.fsdecode(parent)))
    return names


def branch_mistakes(tv, top):
    """ekit.open_mistakes, its `Mistake:` entries narrowed to the branch's own: of HEAD's and the working tree's, those
    that no merge on HEAD's first-parent chain since the merge-base brought in through another parent (the merge-base's
    own open_mistakes leaves out). An entry only the merge result holds stays the branch's. No ref is read for it: a
    remote one may be stale, a local one moved. With no default branch, every entry stays, as open_mistakes has it.
    With no entry at all, git is not asked where the branch starts"""
    tree, head = ekit.entries(top), ekit.entries(top, at_head=True)
    if not (tree or head):
        return []
    tv = ekit.Once(tv)
    base = ekit.branch_base(tv, top)
    if base:
        mains = merged_in(top, base)
        tree, head = ({n: e for n, e in d.items() if n not in mains or not e["result"].startswith("Mistake: ")}
                      for d in (tree, head))
    return ekit.open_mistakes(tv, top, tree, head)


def reasons(top):
    """(lines, next steps): what is left unhandled in the checkout at top"""
    tv = ekit.script("task-verify")
    entry = ekit.entry()
    found = branch_mistakes(tv, top)
    lines = [f"{ekit.OPEN}{sha}: {text}" for sha, text in found]
    steps = []
    if found:
        records = " and ".join(f"`{entry} rule-line --repo {launcher.shown(top)} --round {sha} '<result>'`"
                               for sha, _ in found)
        steps.append(f"run the mistake-to-check skill on each open mistake, record each result with {records}, "
                     "and commit them")
    more, then = pre_push(tv, top, entry)
    return lines + more, steps + then


def gate(text):
    try:
        data = json.loads(text)
    except ValueError:
        print("[ekit] push gate: the hook's input is no JSON: the command is let through unchecked", file=sys.stderr)
        return 0
    tool_input = data.get("tool_input") if isinstance(data, dict) and data.get("tool_name") == "Bash" else None
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0
    lines, steps = [], []
    for top in dict.fromkeys(filter(None, map(checkout, targets(command, data.get("cwd") or os.getcwd())))):
        more, then = reasons(top)
        lines += [f"  {ln}" for ln in more]
        steps += then
        if more:
            lines.insert(len(lines) - len(more), f"[ekit] push gate: refused, {launcher.shown(top)} has work left "
                                                 "unhandled before a push or merge:")
    if not lines:
        return 0
    print("\n".join(lines), file=sys.stderr)
    print(f"[ekit] Next: {'; '.join(steps)}; then push again.", file=sys.stderr)
    return REFUSE


def main():
    try:
        return gate(sys.stdin.read())
    except Exception as e:  # the kit's own error: never a block on every push
        print(f"[ekit] push gate: an error of the kit ({type(e).__name__}: {e}): the command is let through "
              "unchecked", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
