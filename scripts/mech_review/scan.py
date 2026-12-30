"""Generic lexical scanner for adapter files (#16): masking, bracket matching, argument splitting and shapes, all driven
by a lexer table. No parser and no regex from the file: the file names comment forms, string forms and words, and this
module does the reading (the same masking the built-in ts adapter does, with its constants turned into data).

Masked text keeps length and newlines; comments and literal contents are blanked, so brackets, words and calls are read
from code only."""
import functools
import re
from collections import namedtuple

Call = namedtuple("Call", "kind name start end skip only args")
Shape = namedtuple("Shape", "elems")
# one shape element: kind word|punct|name|id|group|block|body|run; value: words / literal / opener; opt: may be absent
Elem = namedtuple("Elem", "kind value opt")


class ShapeError(ValueError):
    pass


def norm(s):
    return None if s is None else re.sub(r"\s+", "", s)


UNICODE_ESCAPE = re.compile(r"(\\+)u+([0-9A-Fa-f]{4})")


def unicode_unescape(text):
    """`\\uXXXX` (one or more `u`) decoded, as javac does before it lexes (JLS 3.3): only when the backslash run
    before the `u` is odd, so `\\\\u0040` stays as written. A decoded line break moves the lines after it, as it
    does for javac."""
    def sub(mt):
        run = mt.group(1)
        return mt.group(0) if len(run) % 2 == 0 else run[:-1] + chr(int(mt.group(2), 16))
    return UNICODE_ESCAPE.sub(sub, text)


def escaped_line_break(text):
    """position of the first escape javac decodes to a line break (`\\u000a`, `\\u000d`), or None: it moves the
    lines after it, so the compiler's lines are no longer the file's (#22 final)."""
    for mt in UNICODE_ESCAPE.finditer(text):
        if len(mt.group(1)) % 2 and mt.group(2).lower() in ("000a", "000d"):
            return mt.start() + len(mt.group(1)) - 1
    return None


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


LF = "lf"  # line numbers count LF: line_of, a parser's facts, the diff's hunks (every stack but python)
PYTHON = "python"  # line numbers are ast's (and mutmut's): LF, CRLF and a lone CR each end a line
PYTHON_BREAK = re.compile(r"\r\n|\r|\n")


def source_lines(text, breaks=LF):
    """text's lines as the stack's line numbers count them (#107), so a body cut by its numbers is its own text: LF,
    or PYTHON (LF, CRLF or a lone CR, as ast numbers lines). No other character ends a line in either: not U+2028,
    U+2029, U+0085, VT, FF or the other breaks str.splitlines() knows. With LF a CR before the LF (CRLF) stays on its
    line, and a last break leaves an empty last line: every reader strips the lines."""
    text = text or ""
    return PYTHON_BREAK.split(text) if breaks == PYTHON else text.split("\n")


def lf_line(text, line, breaks=LF):
    """git's line (LF counted, the diff's numbering) of a line `breaks` numbers in text (#107 review N1): the LF line
    that holds its start, so several python lines on one LF line (lone CRs) all map to it. LF numbers are git's
    already. Every place a python-stack line meets the diff's line sets converts it here first."""
    if breaks != PYTHON or line is None:
        return line
    starts = _lf_of_python_lines(text or "")
    return starts[line - 1] if 1 <= line <= len(starts) else line


@functools.lru_cache(maxsize=16)
def _lf_of_python_lines(text):
    """[git's line of python line 1, of line 2, ...]: one pass over text, kept for the few texts a check reads again."""
    out, lf = [1], 1
    for m in PYTHON_BREAK.finditer(text):
        lf += m.group().endswith("\n")
        out.append(lf)
    return out


def line_breaks(adapter):
    """how the adapter's line numbers count lines: its `line_breaks` (stack.PythonAdapter: PYTHON), else LF."""
    return getattr(adapter, "line_breaks", LF)


def _line_string_end(text, j, quote, esc):
    """the end of a single-line string literal whose text starts at j: past its closing quote, else the line end."""
    n = len(text)
    while j < n and not text.startswith(quote, j) and text[j] != "\n":
        j += len(esc) + 1 if esc and text.startswith(esc, j) else 1
    return j + len(quote) if text.startswith(quote, j) else min(j, n)


def _run_end(m, start, stop):
    """where the run that starts there ends: at the first stop character or line end, else at the end of the text."""
    return next((j for j in range(start, len(m)) if m[j] in ("\n", stop)), len(m))


class Lexer:
    """The lexer table of one adapter file, validated (see adapter_file)."""

    def __init__(self, brackets, ident_chars, member, line_comments, block_comments, strings, regex, unicode_escapes):
        self.pairs = {b[0]: b[1] for b in brackets}
        self.opens = "".join(b[0] for b in brackets)
        self.closes = "".join(b[1] for b in brackets)
        self.ident_chars = ident_chars
        self.member = member
        self.line_comments = line_comments
        self.block_comments = block_comments
        self.strings = strings
        self.regex = regex
        self.unicode_escapes = unicode_escapes
        self.word_re = re.compile(r"[\w%s]+" % re.escape(ident_chars))

    def is_ident(self, ch):
        return ch.isalnum() or ch == "_" or ch in self.ident_chars

    # ---- masking ----
    def mask(self, text):
        """(masked, comments [(start, end, body)], errors [(pos, message)])."""
        out = list(text)
        n = len(text)
        comments, errors = [], []

        def blank(a, b):
            for k in range(a, b):
                if out[k] != "\n":
                    out[k] = " "

        prev, word = "", ""  # last significant code char; last identifier when prev is one
        i = 0
        while i < n:
            c = text[i]
            if c.isspace():
                i += 1
                continue
            lc = next((t for t in self.line_comments if text.startswith(t, i)), None)
            if lc:
                j = text.find("\n", i)
                j = n if j < 0 else j
                comments.append((i, j, text[i + len(lc):j]))
                blank(i, j)
                i = j
                continue
            bc = next((b for b in self.block_comments if text.startswith(b[0], i)), None)
            if bc:
                j = text.find(bc[1], i + len(bc[0]))
                if j < 0:
                    errors.append((i, "unterminated block comment"))
                    comments.append((i, n, text[i + len(bc[0]):]))
                    blank(i, n)
                    i = n
                else:
                    comments.append((i, j + len(bc[1]), text[i + len(bc[0]):j]))
                    blank(i, j + len(bc[1]))
                    i = j + len(bc[1])
                continue
            s = next((s for s in self.strings if text.startswith(s["quote"], i)), None)
            if s:
                j, err = self._string_end(text, i, s)
                if err:
                    errors.append((i, err))
                blank(i, j)
                i = j
                prev, word = "x", ""
                continue
            rx = self.regex
            if rx and c == rx["delimiter"] and (prev == "" or prev in rx["after"] or (word and word in rx["after_words"])):
                j = self._regex_end(text, i)
                if j is not None:
                    blank(i, j)
                    i = j
                    prev, word = "x", ""
                    continue
            if self.is_ident(c):
                j = i
                while j < n and self.is_ident(text[j]):
                    j += 1
                word, prev = text[i:j], text[j - 1]
                i = j
                continue
            prev, word = c, ""
            i += 1
        return "".join(out), comments, errors

    @staticmethod
    def _string_end(text, i, s):
        """(end, error or None) of the string literal opening at i. A single-line string ends at the line end, no error."""
        n, q, esc = len(text), s["quote"], s.get("escape") or ""
        j = i + len(q)
        if not s.get("multiline"):
            return _line_string_end(text, j, q, esc), None
        interp = s.get("interpolation")
        depth = 0
        while j < n:
            if esc and text.startswith(esc, j):
                j += len(esc) + 1
                continue
            if depth == 0 and text.startswith(q, j):
                break
            if interp and depth == 0 and text.startswith(interp[0], j):
                depth, j = 1, j + len(interp[0])
                continue
            if depth and text.startswith(interp[1], j):
                depth = 0
            j += 1
        if j >= n:
            return n, f"unterminated {s.get('name') or 'string'}"
        return j + len(q), None

    def _regex_end(self, text, i):
        """end of a regex literal opening at i, or None (no closing delimiter on the line: an operator)."""
        n, d = len(text), self.regex["delimiter"]
        j, in_class = i + 1, False
        while j < n and text[j] != "\n":
            ch = text[j]
            if ch == "\\":
                j += 2
                continue
            if ch == "[":
                in_class = True
            elif ch == "]":
                in_class = False
            elif ch == d and not in_class:
                break
            j += 1
        if j < n and text[j] == d:
            j += 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            return j
        return None

    # ---- brackets and arguments (masked text) ----
    def close_of(self, m, i):
        """index of the bracket closing m[i], or len(m)-1."""
        depth = 0
        for j in range(i, len(m)):
            if m[j] in self.opens:
                depth += 1
            elif m[j] in self.closes:
                depth -= 1
                if depth == 0:
                    return j
        return len(m) - 1

    def args_of(self, text, m, i):
        """top-level comma-separated args of the call whose `(` is m[i]; text supplies the original spelling."""
        end = self.close_of(m, i)
        args, depth, start = [], 0, i + 1
        for j in range(i + 1, end):
            if m[j] in self.opens:
                depth += 1
            elif m[j] in self.closes:
                depth -= 1
            elif m[j] == "," and depth == 0:
                args.append(text[start:j].strip())
                start = j + 1
        last = text[start:end].strip()
        if last:
            args.append(last)
        return args

    def balance(self, text, m):
        """None, or (line, message) for the first bracket that does not balance in masked text m."""
        stack = []
        for i, ch in enumerate(m):
            if ch in self.pairs:
                stack.append((ch, i))
            elif ch in self.closes:
                if not stack or self.pairs[stack[-1][0]] != ch:
                    return line_of(text, i), f"unexpected `{ch}`"
                stack.pop()
        if stack:
            ch, i = stack[-1]
            return line_of(text, i), f"`{ch}` is never closed"
        return None

    # ---- words and calls ----
    def words(self, m, start=0, end=None):
        """identifier tokens of masked m (a word right after the member char is a member, not a word)."""
        end = len(m) if end is None else end
        for w in self.word_re.finditer(m, start, end):
            if self.member and w.start() > start and m[w.start() - 1] == self.member:
                continue
            yield w

    @staticmethod
    def skip_ws(m, k):
        while k < len(m) and m[k].isspace():
            k += 1
        return k

    def open_paren(self, m, k):
        """index of the `(` that follows position k after whitespace, or None."""
        k = self.skip_ws(m, k)
        return k if k < len(m) and m[k] == "(" else None

    def member_after(self, m, k):
        """(name, end) of `.name` after k (whitespace allowed around the member char), or None."""
        if not self.member:
            return None
        k = self.skip_ws(m, k)
        if not m.startswith(self.member, k):
            return None
        w = self.word_re.match(m, self.skip_ws(m, k + len(self.member)))
        return (w.group(), w.end()) if w else None

    def called(self, m):
        """bare names called in masked m: `name(` (a method call is not a call)."""
        return {w.group() for w in self.words(m) if not w.group()[0].isdigit() and self.open_paren(m, w.end()) is not None}

    def literal_value(self, raw):
        """a string literal's value (escapes dropped), else the text whitespace-normalized."""
        r = raw.strip()
        for s in self.strings:
            q, esc = s["quote"], s.get("escape") or ""
            if len(r) >= 2 * len(q) and r.startswith(q) and r.endswith(q):
                inner = r[len(q):len(r) - len(q)]
                return re.sub(re.escape(esc) + "(.)", r"\1", inner) if esc else inner
        return " ".join(r.split())

    # ---- shapes ----
    def parse_shape(self, src):
        """a shape string (see docs) as a Shape; ShapeError names the bad element."""
        elems = []
        toks = src.split()
        for t in toks:
            opt = t.endswith("?") and len(t) > 1
            body = t[:-1] if opt else t
            if body == "NAME":
                elems.append(Elem("name", None, opt))
            elif body == "ID":
                elems.append(Elem("id", None, opt))
            elif body == "BODY":
                elems.append(Elem("body", None, opt))
            elif len(body) == 5 and body[1:4] == "..." and self.pairs.get(body[0]) == body[4]:
                elems.append(Elem("group", body[0], opt))
            elif len(body) == 8 and body.startswith("...") and body[4:7] == "..." and self.pairs.get(body[3]) == body[7]:
                elems.append(Elem("block", body[3], opt))
            elif body.endswith("...") and len(body) > 3 and not any(self.is_ident(ch) for ch in body[:-3]):
                elems.append(Elem("run", body[:-3], opt))
            elif all(self.is_ident(ch) or ch == "|" for ch in body) and all(body.split("|")):
                elems.append(Elem("word", tuple(body.split("|")), opt))
            elif body and not any(self.is_ident(ch) or ch == "." for ch in body):
                elems.append(Elem("punct", body, opt))
            else:
                raise ShapeError(f"unknown element `{t}`")
        if sum(1 for e in elems if e.kind == "name") != 1:
            raise ShapeError("want exactly one NAME")
        if any(e.kind == "name" and e.opt for e in elems):
            raise ShapeError("NAME cannot be optional")
        if not elems or elems[-1].kind not in ("group", "block", "body") or elems[-1].opt:
            raise ShapeError("must end with a body: `{...}`, `...{...}` or BODY")
        first = next((e for e in elems if not e.opt), None)
        if first is None or first.kind != "word":
            raise ShapeError("the first required element must be a word")
        for a, b in zip(elems, elems[1:] + [None]):
            if a.kind == "run" and (b is None or b.kind != "punct"):
                raise ShapeError(f"`{a.value}...` must be followed by a literal")
        return Shape(tuple(elems))

    def _body_after(self, m, j):
        """(start, end) of a body at j: a `{ ... }` block, or an expression to `;`, a line end or a closing bracket."""
        j = self.skip_ws(m, j)
        if j < len(m) and m[j] == "{":
            return j, self.close_of(m, j) + 1
        depth, k = 0, j
        while k < len(m):
            ch = m[k]
            if ch in self.opens:
                depth += 1
            elif ch in self.closes:
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0 and ch in ";\n":
                break
            k += 1
        return j, k

    def _match(self, m, elems, idx, pos, got):
        """(end, name, head end) when elems[idx:] match at pos, else None. Whitespace may sit between elements."""
        if idx == len(elems):
            return pos, got.get("name"), got.get("head", pos)
        e = elems[idx]
        if e.opt:
            r = self._step(m, elems, idx, pos, dict(got))
            return r if r is not None else self._match(m, elems, idx + 1, pos, got)
        return self._step(m, elems, idx, pos, got)

    def _word_at(self, m, k, e):
        """the match of the word at k when it is one that e (a word, name or id element) stands for, else None."""
        w = self.word_re.match(m, k)
        if not w or (e.kind == "word" and w.group() not in e.value) or (e.kind != "word" and w.group()[0].isdigit()):
            return None
        return w

    def _step(self, m, elems, idx, pos, got):
        e = elems[idx]
        k = self.skip_ws(m, pos) if idx else pos
        if e.kind in ("word", "name", "id"):
            w = self._word_at(m, k, e)
            if not w:
                return None
            if e.kind == "name":
                got["name"] = w.group()
            return self._match(m, elems, idx + 1, w.end(), got)
        if e.kind == "punct":
            return self._match(m, elems, idx + 1, k + len(e.value), got) if m.startswith(e.value, k) else None
        if e.kind == "run":
            if not m.startswith(e.value, k):
                return None
            stop = elems[idx + 1].value[0]
            j = k + len(e.value)
            s = j
            j = _run_end(m, j, stop)
            return self._match(m, elems, idx + 1, j, got) if j > s else None
        got.setdefault("head", k)
        if e.kind == "group":
            if k >= len(m) or m[k] != e.value:
                return None
            return self._match(m, elems, idx + 1, self.close_of(m, k) + 1, got)
        if e.kind == "block":
            b = m.find(e.value, k)
            if b < 0:
                return None
            return self._match(m, elems, idx + 1, self.close_of(m, b) + 1, got)
        _, end = self._body_after(m, k)
        return self._match(m, elems, idx + 1, end, got)

    def find_shapes(self, m, shapes):
        """[(name, start, end)] for each shape, in shape order; matches of one shape do not overlap (head)."""
        out = []
        for sh in shapes:
            after = 0
            for w in self.words(m):
                if w.start() < after:
                    continue
                r = self._match(m, sh.elems, 0, w.start(), {})
                if r:
                    end, name, head = r
                    out.append((name, w.start(), end))
                    after = head
        return out
