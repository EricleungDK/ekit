"""Git access for one review of base...head: refs, the merge base, changed files, added lines, blobs."""
import re
import subprocess
from collections import namedtuple

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
Change = namedtuple("Change", "status old new")
# one review of mb..head: what every check needs. mb: merge base sha; project_dir: crate dir under the repo root
Review = namedtuple("Review", "repo mb head adapter test_globs project_dir", defaults=((), "."))


class Die(Exception):
    """usage or git error: CLI exits 2."""


def git(repo, *args, data=None):
    """git's stdout; data: bytes for its stdin (#85: update-index --index-info). Die: git failed, its stderr."""
    r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", repo, *args], input=data, capture_output=True)
    if r.returncode:
        raise Die(r.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return r.stdout.decode("utf-8", "surrogateescape")  # non-utf8 names/content survive; re-encoded on the way back to git


# What git said in this run of the engine about commits it named by their full sha (#370): their content never changes, so
# it is asked once. A name (`HEAD`) can move, and a failed question can have an answer later: neither is kept.
_commits = set()  # (repo, full sha)
_answers = {}  # (question, repo, shas or sha and path): the answer


def forget():
    """a new run of the engine asks everything itself, also in a process that ran it before"""
    _commits.clear()
    _answers.clear()


def _once(question, repo, shas, *path):
    """question(repo, *shas, *path), kept when git named each sha as a commit; None (no file, or git failed) is asked
    again"""
    key = (question, repo, *shas, *path)
    got = _answers.get(key)
    if got is None:
        got = question(repo, *shas, *path)
        if all((repo, sha) in _commits for sha in shas):
            _answers[key] = got
    return got


def resolve(repo, ref):
    """the full sha of the commit ref names"""
    if (repo, ref) not in _commits:
        ref = _resolve(repo, ref)
        _commits.add((repo, ref))
    return ref


def _resolve(repo, ref):
    try:
        return git(repo, "rev-parse", "--verify", "-q", ref + "^{commit}").strip()
    except Die:
        raise Die(f"unknown ref: {ref}")


# a ref that means the same beside a second one: no option, no range
PLAIN = re.compile(r"(?!.*\.\.)\w[\w./~^-]*")
SHA = r"[0-9a-f]{40}|[0-9a-f]{64}"
SYMMETRIC = re.compile(rf"({SHA})\n({SHA})\n\^({SHA})\n(?:\^.*\n)*")  # `rev-parse A...B`: B, A, each merge base


def merge_base(repo, base_ref, head_ref):
    """(base sha, head sha, merge base sha) of two refs: in one git call when it answers plainly, else ref by ref, which
    names the ref that is wrong."""
    if PLAIN.fullmatch(base_ref) and PLAIN.fullmatch(head_ref):
        try:
            found = SYMMETRIC.fullmatch(git(repo, "rev-parse", f"{base_ref}^{{commit}}...{head_ref}^{{commit}}"))
            if found:
                _commits.update((repo, sha) for sha in found.groups())
                return found[2], found[1], found[3]
        except Die:
            pass  # asked again below, ref by ref
    base = resolve(repo, base_ref)
    head = resolve(repo, head_ref)
    try:
        return base, head, git(repo, "merge-base", base, head).strip()
    except Die:
        raise Die(f"no merge base for {base_ref} and {head_ref}")


def changes(repo, mb, head):
    """[Change] of mb..head, two commits or trees"""
    return list(_once(_changes, repo, (mb, head)))


def _changes(repo, mb, head):
    toks = git(repo, "diff", "--no-ext-diff", "--no-textconv", "-z", "--name-status", "-M", mb, head).split("\0")
    out, i = [], 0
    while i < len(toks) and toks[i]:
        st = toks[i][0]
        if st in "RC":
            old, new, i = toks[i + 1], toks[i + 2], i + 3
        else:
            old = new = toks[i + 1]
            i += 2
        out.append(Change(st, None if st == "A" else old, None if st == "D" else new))
    return out


ESC = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def unquote(s):
    """git C-style quoted path body -> str (octal escapes are utf-8 bytes)."""
    b, i = bytearray(), 0
    while i < len(s):
        if s[i] == "\\" and re.match(r"[0-7]{3}", s[i + 1:i + 4]):
            b.append(int(s[i + 1:i + 4], 8))
            i += 4
        elif s[i] == "\\":
            b.append(ESC.get(s[i + 1], ord(s[i + 1])))
            i += 2
        else:
            b.extend(s[i].encode("utf-8", "surrogateescape"))
            i += 1
    return b.decode("utf-8", "surrogateescape")


def _new_path(line):
    """the path a diff's `+++ ` line names; None for /dev/null (the file is deleted)"""
    p = line[4:]
    if p.endswith("\t"):  # git ends names containing spaces with a tab
        p = p[:-1]
    if p.startswith('"') and p.endswith('"'):
        p = unquote(p[1:-1])
    return p[2:] if p.startswith("b/") else None


def added_lines(repo, mb, head):
    """{new path: [(head line no, text)]} for lines added in mb..head (hunk counts, so '---'/'+++' content is safe)."""
    out, cur, ln, rem_old, rem_new = {}, None, 0, 0, 0
    text = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--text", "-U0", "-M", "--src-prefix=a/", "--dst-prefix=b/", mb, head)
    for line in text.split("\n"):
        if rem_old or rem_new:
            if line.startswith("+"):
                out[cur].append((ln, line[1:]))
                ln, rem_new = ln + 1, rem_new - 1
            elif line.startswith("-"):
                rem_old -= 1
            elif line.startswith(" "):
                ln, rem_old, rem_new = ln + 1, rem_old - 1, rem_new - 1
            continue
        if line.startswith("+++ "):
            cur = _new_path(line)
            if cur:
                out.setdefault(cur, [])
        elif line.startswith("@@"):
            m = HUNK.match(line)
            rem_old = int(m.group(2)) if m.group(2) is not None else 1
            rem_new = int(m.group(4)) if m.group(4) is not None else 1
            ln = int(m.group(3))
    return out


def blob(repo, rev, path):
    return _once(_blob, repo, (rev,), path)


def _blob(repo, rev, path):
    return git(repo, "cat-file", "blob", f"{rev}:{path}")


# `git cat-file --batch`'s line before an object's content; the line for a path that is not there never reads so
FOUND = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64}) (\w+) (\d+)\n")
SPLIT = re.compile(r"[\0\n]|\r\Z")  # in a path: git's input would not hold it as one whole line


def batch(repo, wanted):
    """{(rev, path): the file's bytes, None when no file is there} of wanted, in one git call. Left out, for the caller
    to ask for alone: a path SPLIT finds, and all of them when the call fails or its output is not what the sizes in it
    say (a damaged object)."""
    asked = [(rev, path) for rev, path in wanted if not SPLIT.search(path)]
    if not asked:
        return {}
    lines = "".join(f"{rev}:{path}\n" for rev, path in asked)
    try:
        text = git(repo, "cat-file", "--batch", data=lines.encode(errors="surrogateescape"))
    except Die:
        return {}
    out = text.encode(errors="surrogateescape")  # the sizes in it count bytes
    got, at = {}, 0
    for key in asked:
        line = out[at:out.find(b"\n", at) + 1]
        if not line:
            return {}
        found, at = FOUND.fullmatch(line), at + len(line)
        got[key] = None
        if found:
            start, at = at, at + int(found.group(2)) + 1
            if out[at - 1:at] != b"\n":
                return {}
            if found.group(1) == b"blob":
                got[key] = out[start:at - 1]
    return got if at == len(out) else {}


def _alone(repo, rev, path):
    """file_at in two git calls, one for the kind and one for the content: for what `batch` leaves out."""
    try:
        kind = git(repo, "cat-file", "-t", f"{rev}:{path}").strip()
    except Die:
        return None
    return blob(repo, rev, path).encode(errors="surrogateescape") if kind == "blob" else None


def files_at(repo, rev, paths):
    """{path: the file's bytes at rev, None when it is not a file there}, in one git call"""
    got = batch(repo, [(rev, p) for p in paths])
    return {p: got[rev, p] if (rev, p) in got else _alone(repo, rev, p) for p in paths}


def file_at(repo, rev, path):
    """the file's bytes at rev, or None when it is not a file there"""
    return _once(_file, repo, (rev,), path)


def _file(repo, rev, path):
    return files_at(repo, rev, [path])[path]


def blob_reader(repo, wanted):
    """`blob` for this repo, as read(rev, path): wanted [(rev, path)] are read here, in one git call. One of them that
    is no file is no error here: it is `blob`'s, once it is asked for."""
    got = batch(repo, wanted)

    def read(rev, path):
        raw = got.get((rev, path))
        return blob(repo, rev, path) if raw is None else raw.decode(errors="surrogateescape")
    return read


def messages(repo, mb, head):
    """the full commit messages of mb..head, joined (#53: R2 reads its `spec: #N reverses <test>` lines)."""
    return git(repo, "log", "--format=%B", f"{mb}..{head}")
