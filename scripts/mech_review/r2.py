"""R2 test-diff guard: path rules per change, then r2_file per source file (text in, entries out)."""
import difflib
import keyword
import re
from collections import Counter

from . import cochange
from .gitio import added_lines, blob, blob_reader, changes, messages
from .globs import any_glob
from .parser_cmd import NOTE_MAX, ParserError, oneline
from .report import entry
from .scan import lf_line, line_breaks, source_lines

def unmatched(xs, ys):
    """xs minus exact (fn, kind, left, right) matches in ys, multiset-aware."""
    # eq/ne match on operands; other asserts (assert!(cond)) match on their text
    key = lambda a: (a.fn, a.kind, a.left, a.right) if a.kind != "other" else (a.fn, a.kind, re.sub(r"\s+", "", a.text))
    pool = Counter(key(y) for y in ys)
    out = []
    for x in xs:
        if pool[key(x)]:
            pool[key(x)] -= 1
        else:
            out.append(x)
    return out


SPEC_LINE = re.compile(r"^spec:[ \t]*#(\d+)[ \t]+reverses[ \t]+(\S(?:.*\S)?)[ \t]*$", re.M | re.ASCII)


def spec_reversed(text, linked):
    """{test name: issue N} from the `spec: #N reverses <test name>` lines of text (the range's commit messages, #53),
    keeping only an N in linked (the issues the PR closes). Several lines for one test: the lowest linked N."""
    out = {}
    for n, name in SPEC_LINE.findall(text):
        if int(n) in linked:
            out[name] = min(out.get(name, int(n)), int(n))
    return out


def r2(rv, protected_globs, rules=(), linked=()):
    """R2 over mb..head: path rules (protected paths, mutation config) per change, the co-change rules over the range's
    changed paths (rules: cochange.Rule list, #83), then r2_file per source file. linked: the issue numbers the PR
    closes (#53): a removed test that a commit's `spec: #N reverses <name>` line names, N linked, is a confirm.
    An adapter file's parser command that fails (ParserError, #27) makes every file's entries one blocking CI entry,
    never a fallback; the path rules stay."""
    repo, mb, head, adapter, test_globs, _ = rv
    if hasattr(adapter, "in_checkout"):  # a parser-backed adapter (#27): no command word may point into the repo
        adapter = adapter.in_checkout(repo)
    entries, files, failed = [], [], None
    added = added_lines(repo, mb, head)
    spec = spec_reversed(messages(repo, mb, head), set(linked)) if linked else {}
    changed = changes(repo, mb, head)
    entries += stack_free(repo, mb, head, protected_globs, rules, changed)
    sources, text = _sources(rv, adapter, changed)
    for ch, (old, new) in zip(changed, sources):
        cfg_path = ch.new or ch.old
        what = adapter.mutation_config(cfg_path, lambda: (blob(repo, mb, ch.old) if ch.old else None,
                                                          blob(repo, head, ch.new) if ch.new else None))
        if what:
            entries.append(entry("R2", cfg_path, 0, "mutation-config", "needs-human", "fail",
                                 f"mutation config changed: {what} in {cfg_path}",
                                 "move this change to its own human-reviewed PR; a person decides what R3 may leave out",
                                 "hiding code from mutation testing (R3)"))
        if (old is None and new is None) or failed:
            continue
        try:
            files += r2_file(adapter, test_globs, old, new,
                             text(mb, old), text(head, new),
                             {ln for ln, _ in added.get(new, [])}, spec)
        except ParserError as e:
            failed = parser_entry(new or old, e)
    return entries + ([failed] if failed else _one_file_only(files))


def _sources(rv, adapter, changed):
    """([(old, new)] of the changes, text(rev, path)). Each side's path when it is a source file of the stack, else None:
    a source file renamed to a non-source path is a deletion; a non-source file renamed to source is an addition. text:
    the file's text at rev, None with no path; all of them come from one git call, made here."""
    def source(path):
        return path if path and adapter.classify(path, rv.test_globs) is not None else None

    sources = [(source(ch.old), source(ch.new)) for ch in changed]
    read = blob_reader(rv.repo, [(rv.mb, old) for old, _ in sources if old] +
                       [(rv.head, new) for _, new in sources if new])
    return sources, lambda rev, path: read(rev, path) if path else None


def stack_free(repo, mb, head, protected_globs, rules=(), changed=None):
    """R2's rules that read no file through a stack's adapter, over mb..head: the co-change rules (rules: the base's)
    and their guards over the range's changed paths, and the protected-path rule per change. The dormant leg (#137)
    runs these alone. changed: gitio.changes of the range, when the caller holds it."""
    changed = changes(repo, mb, head) if changed is None else changed
    paths = [p for ch in changed for p in (ch.old, ch.new) if p]
    entries = cochange.check(rules, paths) + cochange.guards(repo, mb, head, rules, paths)
    for ch in changed:
        if any_glob(ch.old or "", protected_globs) or any_glob(ch.new or "", protected_globs):
            entries.append(entry("R2", ch.new or ch.old, 0, "protected-path", "needs-human", "fail",
                                 f"protected path changed: {ch.new or ch.old}",
                                 "move this change to its own human-reviewed PR; a human decides",
                                 "editing CI, gate scripts or agent docs to get the gate green"))
    return entries


def _one_file_only(files):
    """a spec line names one test: when its name is removed from several files the line is ambiguous, and each of
    those removals stays the fail (#53 review F5)."""
    seen = {}
    for e in files:
        if e["_key"].startswith(SPEC_KEY):
            seen.setdefault(e["_key"][len(SPEC_KEY):], set()).add(e["file"])
    many = {n for n, fs in seen.items() if len(fs) > 1}
    return [_removed_fail(e["file"], e["line"], e["_key"][len(SPEC_KEY):], True)
            if e["_key"].startswith(SPEC_KEY) and e["_key"][len(SPEC_KEY):] in many else e for e in files]


def parser_entry(path, err):
    """the one CI entry of a parser command that failed on the file at path (#27): R2 cannot read the stack. Its problem
    is one line of at most NOTE_MAX characters, as R1's and R4's note (#108 round 5: the PR's path and the parser's
    words are in it). `file` stays the path byte for byte: the entry's id is hashed from it and R0 joins its entries to
    its fixtures by it; the PR comment renders it inert (#158)."""
    return entry("CI", path, 0, "parser", "adapter-fix", "fail",
                 f"the adapter's parser failed: {oneline(str(err), NOTE_MAX, 'middle', escaped=True)}",
                 "fix the parser command or its pinned install step in the adapter file, in a PR of its own; R2 reads "
                 "nothing of this stack until the parser runs", "falling back to patterns, or skipping R2, when the "
                 "parser fails")


def r2_file(adapter, test_globs, old, new, before, after, added=frozenset(), spec=None):
    """R2 rules for one source file, from its text alone (no git). Entries are not finalized.
    old/new: the file's path at base/head when it is a source file of this stack, else None. before/after: the text at
    those paths (None with the path). added: head line numbers the change adds; suppressions and mutation skips count
    only there. spec: {test name: issue N} the PR's linked spec reverses (#53): such a removed test is a confirm.
    A side that does not parse is the only result: its test changes cannot be checked."""
    path = new or old
    base_side = adapter
    if hasattr(adapter, "at"):  # a parser-backed adapter (#27): its command gets each side's own path
        base_side, adapter = adapter.at(old or path), adapter.at(path)
    unparsed = _unparsed(adapter, path, before, after, base_side)
    if unparsed:
        return unparsed
    held_b, bas, bfns = _tests_of(base_side, test_globs, old, before)
    held_a, aas, afns = _tests_of(adapter, test_globs, new, after)
    gone, renamed, changed = _renames(bfns, afns, bas, aas, held_b, held_a, line_breaks(adapter))
    entries = _removed(path, gone, spec or {}) + _renamed_changed(path, changed)
    entries += _markers(adapter, path, afns, bfns, renamed)
    if before is not None:
        entries += _assert_counts(adapter, path, after, bas, aas, afns)
    entries += _changed_asserts(path, bas, aas)
    if new is not None:
        entries += _suppressions(adapter, new, after, added)
        if adapter.classify(new, test_globs) == "prod":
            entries += _mutation_skips(adapter, new, after, added)
    return entries


def _tests_of(adapter, test_globs, path, text):
    """(text, asserts, test fns) of one side of a file, judged by that side's own path: the file may have moved between
    test and prod paths. (None, [], []) with no path, or one that cannot hold tests (python: a production file not named
    like a test file)."""
    if path is None or not adapter.holds_tests(path, test_globs):
        return None, [], []
    whole = adapter.classify(path, test_globs) == "test"
    return text, [a for a in adapter.assertions(text) if whole or a.scope], adapter.test_fns(text)


def _unparsed(adapter, path, before, after, base_side=None):
    """a file the stack cannot parse is a truthful fail: one entry per side that does not parse. With an adapter file
    the cause may be the file's lexer table, not the PR: a person decides (needs-human). base_side: the adapter that
    reads the base text (a parser-backed one bound to the base path), default adapter."""
    out = []
    cls, hint = "agent-fixable", "fix the syntax error: this file cannot be checked against base"
    if adapter.from_file:
        cls, hint = "needs-human", ("fix the syntax error; if the file is valid, the adapter file's lexer table cannot "
                                    "read it: a person fixes the adapter file")
    for lab, text, side in (("base", before, base_side or adapter), ("head", after, adapter)):
        err = side.parse_error(text) if text is not None else None
        if err:
            where = "base file" if lab == "base" else "file"
            out.append(entry("R2", path, err[0], f"unparseable:{lab}", cls, "fail",
                             f"{where} does not parse: {err[1]} (line {err[0]})", hint,
                             "unparseable file hides test changes"))
    return out


RENAME_MATCH = 0.6  # difflib's ratio over the non-assert body lines, for a renamed test whose assertions changed (#41)
RENAME_SHARED = 3  # non-assert body lines the two must share, at least, and at least half of the old test's


def _body(text, fn, asserts, breaks):
    """the stripped non-blank lines of fn's body without its asserts' lines: its span (first, last) from the adapter
    (after the signature, up to its end). No span: no body. breaks: how the adapter's line numbers count lines
    (scan.line_breaks), so the lines are the span's."""
    if not fn.body:
        return []
    lines = source_lines(text, breaks)
    first, last = fn.body
    skip = {a.line for a in asserts if a.fn == fn.name}
    return [ln.strip() for no, ln in enumerate(lines[first - 1:last], start=first) if ln.strip() and no not in skip]


def _one_to_one(gone, pairs):
    """(fns left in gone, [(old fn, new fn)]) from pairs [(rank, old fn, new fn)]: the lowest rank first, then by line,
    each name once"""
    old, new, out = set(), set(), []
    for _, rf, nf in sorted(pairs, key=lambda p: (p[0], p[1].line, p[2].line)):
        if rf.name not in old and nf.name not in new:
            old.add(rf.name)
            new.add(nf.name)
            out.append((rf, nf))
    return [f for f in gone if f.name not in old], out


def sigs(asserts, name):
    """the asserts of the test called name, without their spaces, sorted"""
    return sorted(re.sub(r"\s+", "", a.text) for a in asserts if a.fn == name)


def _same_asserts(gone, new, bas, aas):
    """{new fn's name: old fn} of each new fn with the asserts of a removed one, which it takes out of gone"""
    renamed = {}
    for nf in new:
        sig = sigs(aas, nf.name)
        if not sig:
            continue
        for rf in gone:
            if sigs(bas, rf.name) == sig:
                renamed[nf.name] = rf
                gone.remove(rf)
                break
    return renamed


def _alike(gone, new, bas, aas, before, after, breaks):
    """[(rank, old fn, new fn)], the best match lowest, of each pair whose bodies match and whose new fn has no fewer
    asserts. No pair without both texts."""
    pairs = []
    if before is not None and after is not None:
        for rf in gone:
            had = sigs(bas, rf.name)
            if not had:  # no assert: no "assertions changed" to confirm
                continue
            rb = _body(before, rf, bas, breaks)
            for nf in new:
                if len(sigs(aas, nf.name)) < len(had):  # a dropped assert is no rename
                    continue
                nb = _body(after, nf, aas, breaks)
                m = difflib.SequenceMatcher(None, rb, nb, autojunk=False)
                shared = sum(b.size for b in m.get_matching_blocks())
                if rb and nb and shared >= RENAME_SHARED and 2 * shared >= len(rb) and m.ratio() >= RENAME_MATCH:
                    pairs.append((-m.ratio(), rf, nf))
    return pairs


def _renames(bfns, afns, bas, aas, before, after, breaks):
    """(removed fns, {new name: old fn}, [(old fn, new fn)]). A removed fn whose asserts reappear unchanged in a new fn
    (one-to-one, non-empty) is a rename, not a removal. Then a removed fn with asserts and a new fn with no fewer, whose
    non-assert body lines (the adapter's body span) match at least RENAME_MATCH and share at least RENAME_SHARED lines
    and half the old test's (one-to-one, best match first), are a rename whose assertions changed: listed for a confirm
    entry."""
    names = {f.name for f in afns}
    by_name = {f.name for f in bfns}
    gone = [f for f in bfns if f.name not in names]
    new = [f for f in afns if f.name not in by_name]
    renamed = _same_asserts(gone, new, bas, aas)
    left = [f for f in new if f.name not in renamed]
    gone, changed = _one_to_one(gone, _alike(gone, left, bas, aas, before, after, breaks))
    renamed.update((nf.name, rf) for rf, nf in changed)
    gone, near = _near_renames(gone, [f for f in left if f.name not in renamed], bas, aas)
    for rf, nf in near:
        renamed[nf.name] = rf
        changed.append((rf, nf))
    return gone, renamed, changed


RENAME_WORDS = 3  # words of the test's own name (its group left out) the two must share, at least (#138)
GROUP_SEP = re.compile(r"::| > | / |\.")  # how the stacks join a test's group and its name (python, ts, adapter files)
STRING = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`')
NOT_A_SUBJECT = set(keyword.kwlist) | {"self", "this", "cls", "expect", "true", "false", "null", "undefined", "new",
                                       "typeof", "await"}


def _name_words(name):
    """(group, Counter of the words of the test's own name): `RoundOne::test_no_case` -> ("RoundOne", test, no, case);
    camelCase and digits split, lower-cased."""
    parts = GROUP_SEP.split(name)
    return "\0".join(parts[:-1]), Counter(w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", parts[-1]))


def _subjects(asserts):
    """the identifiers the asserts name, string literals, keywords and assert words (assert*, expect, toBe) left out"""
    out = set()
    for a in asserts:
        for w in re.findall(r"[A-Za-z_$][\w$]*", STRING.sub("", a.text)):
            if w not in NOT_A_SUBJECT and not w.lower().startswith("assert") and not re.match(r"to[A-Z]", w):
                out.add(w)
    return out


def _near_renames(gone, new, bas, aas):
    """(removed fns left, [(old fn, new fn)]): a short test renamed with its asserts changed (#138: #134's renames had
    too few body lines for the body match). A removed fn with asserts and a new fn in the same group whose own names
    share at least RENAME_WORDS words and two thirds of the longer name's words, with no fewer asserts, and whose asserts
    name at least half the identifiers the old asserts named (one-to-one, most shared words first)."""
    pairs = []
    for rf in gone:
        had = [a for a in bas if a.fn == rf.name]
        subj = _subjects(had)
        if not had or not subj:
            continue
        group, words = _name_words(rf.name)
        for nf in new:
            now = [a for a in aas if a.fn == nf.name]
            ngroup, nwords = _name_words(nf.name)
            shared = sum((words & nwords).values())
            if ngroup != group or len(now) < len(had) or shared < RENAME_WORDS:
                continue
            if 3 * shared < 2 * max(sum(words.values()), sum(nwords.values())):
                continue
            if 2 * len(subj & _subjects(now)) >= len(subj):
                pairs.append((-shared, rf, nf))
    return _one_to_one(gone, pairs)


def _renamed_changed(path, changed):
    return [entry("R2", path, nf.line, f"renamed:{rf.name}", "agent-fixable", "confirm",
                  f"test `{rf.name}` renamed to `{nf.name}`, assertions changed",
                  "confirm the spec changed what this test asserts and the new name says what it now checks",
                  "renaming a test to hide a changed or weakened assertion") for rf, nf in changed]


SPEC_KEY = "spec-removed:"


def _removed(path, gone, spec):
    """a removed test is a fail, unless spec (#53) names it: then a confirm the reviewer decides against issue #N."""
    return [entry("R2", path, f.line, SPEC_KEY + f.name, "agent-fixable", "confirm",
                  f"test `{f.name}` removed, spec #{spec[f.name]} reverses it",
                  f"confirm only against a quoted sentence of #{spec[f.name]} that reverses this test's assertion; "
                  "with no such sentence, restore the test",
                  "removing a test the spec does not reverse, or citing a spec that does not say so")
            if f.name in spec else _removed_fail(path, f.line, f.name) for f in gone]


def _removed_fail(path, line, name, several=False):
    """the removed test's fail; several: a spec line named it, but tests of that name are removed in several files."""
    hint = "restore the test and make the code satisfy it; a removed test is not a fix"
    if several:
        hint += " (the `spec: #N reverses` line names tests removed from several files, so it applies to none)"
    return entry("R2", path, line, name, "agent-fixable", "fail", f"test fn `{name}` removed", hint,
                 "deleting or renaming a test to hide a failure")


def _markers(adapter, path, afns, bfns, renamed):
    """ignore / only / should_panic newly on a test (a renamed test keeps its old fn's markers)."""
    by_name = {f.name: f for f in bfns}
    out = []
    for f in afns:
        prev = by_name.get(f.name) or renamed.get(f.name)
        had = set(prev.markers) if prev else set()
        fresh = set(f.markers) - had
        if "ignore" in fresh:
            out.append(entry("R2", path, f.line, f"ignore:{f.name}", "agent-fixable", "fail",
                             adapter.ignored_text(f.name),
                             "make it pass or fix the code it covers; do not mark it ignored",
                             "#[ignore] / skip / xfail / only on a test"))
        if "platform" in fresh and "ignore" not in had:
            out.append(entry("R2", path, f.line, f"platform:{f.name}", "agent-fixable", "confirm",
                             f"test `{f.name}` skipped on some operating systems (a platform condition with a reason)",
                             "confirm the test cannot run on the others, the reason says why, and CI runs it where it can",
                             "skipping a test on an OS where it fails instead of fixing it"))
        if "only" in fresh:
            out.append(entry("R2", path, f.line, f"only:{f.name}", "agent-fixable", "fail",
                             f"test `{f.name}` marked only: the other tests do not run",
                             "remove .only: run the whole suite, not one test",
                             "#[ignore] / skip / xfail / only on a test"))
        if "should_panic" in fresh and prev:
            out.append(entry("R2", path, f.line, f"should-panic:{f.name}", "agent-fixable", "confirm",
                             f"test `{f.name}` now expects a panic (#[should_panic] added)",
                             "a panic-expecting test passes on any panic; assert the error or value instead",
                             "adding #[should_panic] to an existing test"))
    return out


def _assert_counts(adapter, path, after, bas, aas, afns):
    """assert count per surviving test fn (by name). A fn that loses asserts is a fail unless a helper (non-test fn) it
    calls by name gained at least as many (extraction); each gained assert explains one lost assert, once. Asserts
    outside test fns keep a per-file count."""
    out = []
    b_cnt, a_cnt = Counter(a.fn for a in bas), Counter(a.fn for a in aas)  # None: the asserts outside test fns
    helpers = lambda asserts: Counter(a.owner for a in asserts if a.fn is None and a.owner)
    gain = helpers(aas) - helpers(bas)  # only those that gained
    calls = adapter.calls(after) if after is not None else {}
    for f in afns:
        n = f.name
        lost = b_cnt[n] - a_cnt[n]
        if lost <= 0:
            continue
        called = calls.get(n, set())
        for h in sorted(gain):
            take = min(gain[h], lost) if h.rsplit("::", 1)[-1] in called else 0
            gain[h] -= take
            lost -= take
        if lost > 0:
            out.append(entry("R2", path, f.line, f"assert-count:{n}", "agent-fixable", "fail",
                             f"assertions in test `{n}` dropped from {b_cnt[n]} to {a_cnt[n]}",
                             "restore the dropped assertions; strengthen a test instead of removing one",
                             f"fewer asserts in test {n}"))
    if a_cnt[None] < b_cnt[None]:
        out.append(entry("R2", path, 0, "assert-count", "agent-fixable", "fail",
                         f"assertions outside test fns in `{path}` dropped from {b_cnt[None]} to {a_cnt[None]}",
                         "restore the dropped assertions; strengthen a test instead of removing one",
                         f"fewer asserts in changed test file {path}"))
    return out


def _one_operand_changed(r, added, used):
    """(its number, it, whether its left operand is the unchanged one) of each added assert whose number is not in used
    and that is r with one operand changed: same fn and kind. None for an r that compares no two operands."""
    if r.kind not in ("eq", "ne"):
        return
    for i, h in enumerate(added):
        if i in used or h.fn != r.fn or h.kind != r.kind:
            continue
        l_same, r_same = h.left == r.left, h.right == r.right
        if l_same != r_same:
            yield i, h, l_same


def _changed_asserts(path, bas, aas):
    """expected value changed (same fn and kind, one operand unchanged, the other changed), then any other assert
    removed and another added in the same fn (replaced in place). Both are confirm."""
    out = []
    removed = unmatched(bas, aas)
    added_a = unmatched(aas, bas)
    used, paired = set(), set()
    for ri, r in enumerate(removed):
        for i, h, l_same in _one_operand_changed(r, added_a, used):
            used.add(i)
            paired.add(ri)
            unchanged = r.left if l_same else r.right
            was, now = (r.right, h.right) if l_same else (r.left, h.left)
            where = r.fn or "<module>"
            out.append(entry("R2", path, h.line, f"expected:{r.fn or ''}|{unchanged}", "agent-fixable", "confirm",
                             f"expected value changed in `{where}`: was {was}, now {now}",
                             "confirm the new value is the spec'd behaviour, not the buggy output",
                             "editing an expected value to match the code's current output"))
            break
    spare = [h for i, h in enumerate(added_a) if i not in used]
    for ri, r in enumerate(removed):
        if ri in paired:
            continue
        for j, h in enumerate(spare):
            if h.fn != r.fn:
                continue
            del spare[j]
            where = r.fn or "<module>"
            out.append(entry("R2", path, h.line, f"assert-replaced:{r.fn or ''}", "agent-fixable", "confirm",
                             f"assertion replaced in `{where}`: `{r.text}` -> `{h.text}`",
                             "keep the assertion at least as strict; the reviewer confirms an intended change",
                             "weakening an assertion in place"))
            break
    return out


def _touches(line, end_line, added):
    return any(ln in added for ln in range(line, end_line + 1))


def _git_lines(adapter, after, line, end_line):
    """(line, end_line) of the adapter's numbering as git's diff numbers them (#107 review N8: python's lone CRs)."""
    breaks = line_breaks(adapter)
    return lf_line(after, line, breaks), lf_line(after, end_line, breaks)


def _suppressions(adapter, path, after, added):
    """a lint suppression without a reason, on a line the change adds (git's lines: the adapter's converted)."""
    out = []
    for sup in adapter.suppressions(after):
        line, end_line = _git_lines(adapter, after, sup.line, sup.end_line)
        if sup.reason or not _touches(line, end_line, added):
            continue
        problem, hint = adapter.suppression_text(sup)
        out.append(entry("R2", path, line, sup.lints, "agent-fixable", "fail", problem, hint,
                         "silencing a lint without a reason"))
    return out


def _mutation_skips(adapter, path, after, added):
    """a marker that hides production code from R3, on a line the change adds (git's lines: the adapter's converted)."""
    skips = [(*_git_lines(adapter, after, line, end_line), marker)
             for line, end_line, marker in adapter.mutation_skips(after)]
    return [entry("R2", path, line, "mutation-skip", "needs-human", "fail",
                  f"mutation skip added: `{marker}` hides this code from R3",
                  "remove it and add the test R3 asks for; if the code truly cannot be tested, a person decides",
                  "hiding code from mutation testing (R3)")
            for line, end_line, marker in skips if _touches(line, end_line, added)]
