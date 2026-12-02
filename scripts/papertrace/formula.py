"""Formulas: the rows one formula occupies become one line, written from left to right.

A formula stands on several baselines. A fraction has its numerator above the bar and its
denominator below, a sum has its limits under and over the sign, a limit stands under "lim".
Read row by row, those parts come out before or after the line they belong to, and a line
of text with a small fraction in it is torn apart.

join_stacked finds, on one page, the rows that such a construction ties together, and makes
one line of them. linearize writes that line: a fraction becomes a/b at the place of its bar,
a limit becomes a subscript or superscript of its sign, a root is followed by its radicand.
Only what is printed is written: no symbol is added and no LaTeX is made up. What the
evidence does not show (a bar that was not drawn, a root sign that was not read) stays in
the order of its rows, and the line is not marked as rebuilt.
"""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right

from .ir import bbox_of
from .textnorm import BIG_SIGNS, FUNCTION_NAMES, ROOT, join_words, limit_name

GAP = 0.6           # a numerator or denominator is at most this many type sizes away from its bar
LIMIT_GAP = 0.35    # a limit is at most this many type sizes away from its sign
LIMIT_GAP_UNDER = 0.5   # under a sign that the page draws larger than its type: the limit j=1 of a sum in
#                         cje-2026.04.04.001, (12), stands 0.44 type sizes under the box of its ink


class _Piece:
    """A part that is already written on one line; it stands where its box is."""

    def __init__(self, text, markup, box, base, size, kind):
        self.text, self.markup = text, markup
        self.x0, self.top, self.x1, self.bottom = box
        self.y0, self.y1 = self.top, self.bottom
        self.base, self.size, self.kind = base, size, kind
        self.math = True

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2.0


def _box(items):
    """Smallest box around what items print: x0, top, x1, bottom."""
    return (min(i.x0 for i in items), min(i.top for i in items),
            max(i.x1 for i in items), max(i.bottom for i in items))


def _mk(item):
    return item.markup if item.markup is not None else item.text


def _rows(items):
    """Items grouped by baseline: rows from top to bottom, each from left to right."""
    rows = []
    for it in sorted(items, key=lambda it: (it.base, it.x0)):
        if rows and abs(it.base - rows[-1][0]) <= 0.3 * max(it.size, rows[-1][1]):
            rows[-1][2].append(it)
        else:
            rows.append([it.base, it.size, [it]])
    return [sorted(r[2], key=lambda it: it.x0) for r in rows]


def _write(items, marked, tight=False):
    """The items row by row; used for a numerator, a denominator, a limit or a radicand.

    A limit is set in small type without spaces between its signs ("i=1", "T−1"): tight.
    """
    texts = [(_mk(it) if marked else it.text) for row in _rows(items) for it in row]
    return "".join(texts) if tight else join_words(texts)


def _split_outside(text, chars=" +-\u2212=/"):
    """True when one of the characters stands outside every bracket and every script of the text."""
    depth = 0
    for c in text:
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and c in chars:
            return True
    return False


def _group_end(s, k):
    """The index after the bracketed group that begins at s[k], or -1. A bar closes with the next bar."""
    close = {"(": ")", "[": "]"}.get(s[k])
    if close is None:
        j = s.find(s[k], k + 1)
        return j + 1 if j > 0 else -1
    depth = 0
    for j in range(k, len(s)):
        if s[j] == s[k]:
            depth += 1
        elif s[j] == close:
            depth -= 1
            if depth == 0:
                return j + 1
    return -1


def _skip_scripts(s, k):
    """The index after the script marks that begin at s[k]: "_{...}" and "^{...}", nested as they come."""
    while k + 1 < len(s) and s[k] in "_^" and s[k + 1] == "{":
        depth = 0
        j = k + 1
        while j < len(s):
            depth += (s[j] == "{") - (s[j] == "}")
            j += 1
            if depth == 0:
                break
        k = j
    return k


def _one_group(text):
    """True when the text is one bracketed group and nothing else: "(a + b)", "[x]"."""
    return text[:1] in "([" and _group_end(text, 0) == len(text)


def _term(text):
    """A numerator, denominator or radicand; in parentheses when it is more than one term.

    What stands inside brackets or in a script does not count: "p(x_{t−1}|x_{t})" is one term."""
    if not _split_outside(text):
        return text
    body = text[1:] if text[:1] == ROOT else text       # a root sign before one bracketed group is one term
    if _one_group(body):
        return text
    return "(%s)" % text


# a number, or a letter with its accents and primes; a root sign or a sign of derivation may stand before it
_LEAD = re.compile(r"^[\u2202\u2207]?(?:(\d+(?:[.,]\d+)*%?)|[^\W\d_][\u0300-\u036f]*[\u2032\u2033']*)")


def _one_atom(marked):
    """True for one number, or one letter with the scripts that stand on it: "2", "T", "v̂_{t}"."""
    m = _LEAD.match(marked)
    return bool(m) and _skip_scripts(marked, m.end()) == len(marked)


def _one_factor(marked):
    """True when a text is one factor: a number, a letter with its scripts, a bracketed group, or a letter
    followed by one such group as in p_{θ}(x); a root sign may stand before it. "2σ^{2}" and
    "p(z)p(x|z)" are products of two."""
    s = marked[1:] if marked[:1] == ROOT else marked
    m = _LEAD.match(s)
    k = 0
    if m:
        k = _skip_scripts(s, m.end())
        if k == len(s):
            return True
        if m.group(1):
            return False        # a number with something after it
    if k < len(s) and s[k] in "([|\u2225\u2016":
        j = _group_end(s, k)
        return j > 0 and _skip_scripts(s, j) == len(s)
    return False


def _numerator(plain, marked):
    """What stands over a fraction bar, plain and marked, in parentheses when it is more than one term."""
    if _term(marked) == marked:
        return plain, marked
    return "(%s)" % plain, "(%s)" % marked


def _denominator(plain, marked):
    """What stands under a fraction bar, plain and marked, in parentheses unless it is one factor.

    Written after a slash, "2σ^{2}" would leave σ^{2} outside the fraction: 1/2σ^{2} reads as σ^{2}/2."""
    if _term(marked) == marked and _one_factor(marked):
        return plain, marked
    return "(%s)" % plain, "(%s)" % marked


def _radicand(plain, marked):
    """What stands under a root, plain and marked, in parentheses unless it is one letter or number.

    The bar says how far a root reaches, and a line of text has no bar: "√Tv̂" would read as the root of T
    times v̂. Only "√T" and "√v̂_{t}" need no parentheses, and "√(1 − β_{2})" already has its own.
    """
    if _one_atom(marked) or _one_group(marked):
        return plain, marked
    return "(%s)" % plain, "(%s)" % marked


_FUNCTION = re.compile(r"(?:^|[^A-Za-z])(log|ln|exp|sin|cos|tan|det|tr|sgn|sign|max|min|sup|inf)$")
_FACTOR_START = set("([{\u221a\u2225\u2016|\u27e8") | BIG_SIGNS


def _needs_group(text, before, after):
    """True when a fraction written as a/b must stand in parentheses to read as it is printed.

    A line of text has no bar to say where a fraction ends. With a factor after a denominator that stands
    without parentheses, "1/√α (x − c)" also reads as 1 over the product; with the name of a function before
    the numerator, "log p/q" reads as (log p)/q. A denominator in parentheses ends where they close."""
    depth, cut = 0, -1
    for i, c in enumerate(text):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth = max(0, depth - 1)
        elif c == "/" and depth == 0:
            cut = i             # the slash of the fraction itself: the last one outside every bracket
    den = text[cut + 1:] if cut >= 0 else ""
    closed = den.startswith("(") and _group_end(den, 0) == len(den)
    if after is not None and not closed:
        first = after.text.lstrip()[:1]
        # a letter or a number is a factor when it is set as mathematics; a word of the sentence that goes on
        # after a small fraction ("1/2 of the width") is not
        mathematics = getattr(after, "kind", "word") != "word" or getattr(after, "math", False)
        if first and (first in _FACTOR_START or (first.isalnum() and mathematics)):
            return True
    return bool(before is not None and _FUNCTION.search(before.text.rstrip()))


_TIDY = (
    (re.compile(r"([(\[{\u27e8]) +(?=\S)"), r"\1"),             # "( a" -> "(a"
    (re.compile(r"(?<=\S) +([)\]}\u27e9])"), r"\1"),            # "a )" -> "a)"
    (re.compile(r"(?<=\S)/ +(?=[\u221a(\w])"), "/"),            # "a/ √b" -> "a/√b"
    (re.compile(r"(?<=[\w)}\]]) +([.,;])(?= |$)"), r"\1"),      # "x_{t} ." -> "x_{t}."
)


def _tidy(text):
    """A line that was written from its parts, without the spaces that only the joining put there:
    after an opening bracket, before a closing one, after the slash of a fraction, before a full stop."""
    for pattern, repl in _TIDY:
        text = pattern.sub(repl, text)
    return text


def tidy_lines(text):
    """The lines of a displayed formula, each without the blanks that the joining put inside its brackets."""
    return "\n".join(_tidy(line) for line in text.split("\n")) if text else text


def _operator(item):
    """(x0, x1, is a sign) of the part of an item that a limit is centred on, or None."""
    if item.text in BIG_SIGNS:
        return item.x0, item.x1, True
    name = limit_name(item.text)
    if name and getattr(item, "kind", "word") == "word":
        return item.x0, item.x0 + (item.x1 - item.x0) * len(name) / float(len(item.text)), False
    return None


def wide_spans(pool):
    """{id of "min" or "max": span of "arg min"} for the operators that follow the word "arg".

    What stands under "arg min" is centred under "min" in one way of setting it and under
    both words in another; the wider span is tried when the narrow one finds nothing.
    """
    out = {}
    for b in pool:
        if b.text in ("min", "max"):
            a = next((p for p in pool if p.text == "arg" and abs(p.base - b.base) <= 0.2 * b.size
                      and 0 <= b.x0 - p.x1 <= 0.5 * b.size), None)
            if a is not None:
                out[id(b)] = (a.x0, b.x1, False)
    return out


def limits_of(op, span, pool, mids, wide=None):
    """limit_parts, with the wider span of "arg min" as a second try."""
    under, over = limit_parts(op, span, pool, mids)
    if not under and not over and wide is not None:
        under, over = limit_parts(op, wide, pool, mids)
    return under, over


def limit_parts(op, span, pool, mids=()):
    """(under, over): the small items centred under and over an operator, each on one baseline.

    A limit is a run of small items side by side, and the run as a whole is centred on the
    operator: "i∈Nu∩Nv" is wider than its sum sign and may be printed as two words. mids: the
    centres of the other operators of the line; what stands nearer to one of them is its
    limit. A script of the line above or below is not centred, and is left alone.
    """
    lx0, lx1, sign = span
    big = op.size
    mid = (lx0 + lx1) / 2.0
    under, over = [], []
    for p in pool:
        if p is op or p.size > 0.86 * big or p.x1 < lx0 - 4.0 * big or p.x0 > lx1 + 4.0 * big:
            continue
        if isinstance(p, _Piece) or _operator(p) is not None:
            continue
        if any(abs(p.cx - m) < abs(p.cx - mid) for m in mids):
            continue
        dy = p.base - op.base
        if 0.3 * big <= dy <= 2.2 * big and p.top - op.bottom <= (LIMIT_GAP_UNDER if op.ink else LIMIT_GAP) * big:
            under.append(p)
        elif sign and 0.3 * big <= -dy <= 2.2 * big and op.top - p.bottom <= 0.15 * big:
            over.append(p)
    out = []
    for part in (under, over):
        best = None
        # each row is cut into runs of items that stand side by side; the limit is the centred run.
        # The subscript of a denominator beside the operator is such a run too, but off centre.
        # Rows are kept loose here: the subscripts inside a limit stand a little lower than the limit
        bands = []
        for p in sorted(part, key=lambda p: (p.base, p.x0)):
            if bands and p.base - bands[-1][-1].base <= 0.45 * max(p.size, bands[-1][-1].size):
                bands[-1].append(p)
            else:
                bands.append([p])
        for row in (sorted(band, key=lambda p: p.x0) for band in bands):
            runs = []
            # tight runs, and loose ones: "0 ≤ t ≤ T" under sup in buct-16450 (Lemma 1) is set with a gap of
            # 0.37 type sizes after its first sign, and only the whole of it is centred under the operator
            for gap in (0.35, 0.6):
                cut = [[row[0]]]
                for p in row[1:]:
                    if p.x0 - max(q.x1 for q in cut[-1]) <= gap * p.size:
                        cut[-1].append(p)
                    else:
                        cut.append([p])
                runs.extend(cut)
            for run in runs:
                x0, x1 = run[0].x0, max(p.x1 for p in run)
                off = abs((x0 + x1) / 2.0 - mid)
                if off <= 0.2 * big + 0.15 * max(lx1 - lx0, x1 - x0) and (best is None or off < best[0]):
                    best = (off, run)
        out.append(best[1] if best else [])
    return out[0], out[1]


def _stacked(bar, side, pool):
    """The row of items that stands directly over (side -1) or under (side +1) a rule.

    Only the row that touches the rule belongs to it. In a formula of two lines the
    denominator of the first line lies a few points above the numerator of the second;
    it is on another baseline and stays out.
    """
    inside = [p for p in pool if bar.x0 - 1.5 <= p.cx <= bar.x1 + 1.5]
    if side < 0:
        cands = sorted((p for p in inside if p.bottom <= bar.y0 + 0.3 * p.size), key=lambda p: -p.bottom)
    else:
        cands = sorted((p for p in inside if p.top >= bar.y0 - 0.3 * p.size), key=lambda p: p.top)
    if not cands:
        return []
    first = cands[0]
    gap = (bar.y0 - first.bottom) if side < 0 else (first.top - bar.y0)
    if gap > GAP * first.size:
        return []
    return [p for p in cands if abs(p.base - first.base) <= 0.45 * max(p.size, first.size)]


_CLOSER = {"(": ")", "[": "]", "{": "}", "|": "|", "\u2016": "\u2016", "\u2308": "\u2309", "\u230a": "\u230b"}


def _tall(p):
    """True for a bracket that spans more than one row of the formula."""
    return getattr(p, "ink", False) and p.text in _CLOSER and p.bottom - p.top >= 1.9 * p.size


def _between(left, pool, edge=float("inf")):
    """(closing bracket or None, items) between a tall opening bracket and its partner.

    A brace without a partner opens the cases of a definition: everything to its right, as
    high as the brace and not beyond the edge of its column, stands in it.
    """
    right = None
    for p in sorted(pool, key=lambda p: p.x0):
        if p.x0 > left.x1 and getattr(p, "ink", False) and p.text == _CLOSER[left.text] \
                and abs(p.top - left.top) <= 0.4 * left.size and abs(p.bottom - left.bottom) <= 0.4 * left.size:
            right = p
            break
    if right is None and left.text != "{":
        return None, []
    end = right.x0 + 0.5 if right is not None else edge
    if right is None:
        # a second definition by cases on the same line: its left side and its brace are not in this one
        nxt = next((p for p in sorted(pool, key=lambda p: p.x0) if p.x0 > left.x1 and _tall(p)
                    and abs(p.top - left.top) <= 0.6 * left.size and abs(p.bottom - left.bottom) <= 0.6 * left.size),
                   None)
        if nxt is not None:
            end = nxt.x0
            for p in sorted((p for p in pool if p.x1 <= nxt.x0 + 0.5 and abs(p.base - nxt.base) <= 0.3 * p.size),
                            key=lambda p: -p.x1):
                if end - p.x1 > 0.8 * p.size:
                    break
                end = p.x0
            end -= 0.5
    inside = [p for p in pool if p is not left and p is not right and p.x0 >= left.x1 - 0.5 and p.x1 <= end
              and p.top >= left.top - 0.4 * p.size and p.bottom <= left.bottom + 0.4 * p.size]
    return right, inside


def _root_of(bar, pool):
    """The root sign whose bar this rule is, or None."""
    for p in pool:
        if p.text == ROOT and abs(p.x1 - bar.x0) <= 0.3 * p.size + 1.0 \
                and min(abs(p.top - bar.y0), abs(p.y0 - bar.y0)) <= 0.35 * p.size:
            return p
    return None


_WORD = re.compile(r"[A-Za-z]{3,}")


def _mathy(words):
    """True when words can be a numerator or a denominator: mathematical type, symbols, digits,
    single letters and the names of functions. A word of prose such as "For" cannot."""
    for w in words:
        if getattr(w, "math", False):
            continue
        # the scripts of a letter are no part of a word: Ex_{j}^{k} is E and x, not the word "Exjk"
        # (cje-2026.04.04.001, (20), set in a text face)
        text = getattr(w, "markup", None) or w.text
        while True:
            bare = _SCRIPT.sub("", text)
            if bare == text:
                break
            text = bare
        if any(run.lower() not in FUNCTION_NAMES for run in _WORD.findall(text)):
            return False
    return True


_SCRIPT = re.compile(r"[_^]\{[^{}]*\}")


def _on_axis(bar, pool, parts):
    """True when a sign or a mathematical word stands beside the rule on the line of the rule:
    the "=" before a fraction, the term after it."""
    for w in pool:
        if any(w is p for p in parts) or not (getattr(w, "math", False) or w.text in "=+\u2212\u00d7\u00b7"):
            continue
        if abs(w.base - 0.25 * w.size - bar.y0) <= 0.3 * w.size \
                and (0 <= bar.x0 - w.x1 <= 1.2 * w.size or 0 <= w.x0 - bar.x1 <= 1.2 * w.size):
            return True
    return False


def _fraction(bar, pool):
    """(above, below) when a rule has the makings of a fraction bar, else None.

    Something stands directly over it and something directly under it, nothing of that runs
    past its ends (as the words of an underlined line do), and both parts are mathematics, or
    the rule lies on the axis of a formula.
    """
    above = _stacked(bar, -1, pool)
    below = [p for p in _stacked(bar, +1, pool) if all(p is not q for q in above)]
    if not above or not below:
        return None
    pad = 0.25 * max(p.size for p in above + below) + 1.0
    if any(p.x0 < bar.x0 - pad or p.x1 > bar.x1 + pad for p in above + below):
        return None
    if not (_mathy(above) and _mathy(below)) and not _on_axis(bar, pool, above + below):
        return None
    return above, below


def _in_text(bar, parts, rows, claimed):
    """True when a part of a would-be fraction goes on to the sides as a line of text does.

    rows: for the part above and the part below, the words among which it stands. claimed:
    ids of the parts of all would-be fractions; several fractions side by side are no text.
    """
    for part, words in zip(parts, rows):
        # measured on the smallest part: a root sign keeps its full size in a small denominator
        ref = min(part, key=lambda p: p.size)
        base, size = ref.base, ref.size
        # a tall bracket stands across the rows of the formula, not on the line of one part: the parentheses
        # around exp(−9/2 ∑ ...) of cje-2026.04.04.001, (20), are no words of a line of text
        beside = [w for w in words if id(w) not in claimed and abs(w.base - base) <= 0.3 * size
                  and 0.9 * size <= w.size <= 1.2 * size and (w.x1 < bar.x0 or w.x0 > bar.x1)
                  and not getattr(w, "ink", False)]
        if len(beside) >= 3:
            return True
    return False


def linearize(words, bars):
    """(text, markup, note, baseline) of a formula written on one line, or None.

    words: the words of one line of a formula, on all its baselines. bars: horizontal rules
    of the page, among which the fraction bars and the bars over radicands are. None is
    returned when no part stands over another, so that the line is left as it was read.
    """
    pool = [w for w in words if w.text]
    if len(pool) < 2:
        return None
    x0, y0, x1, y1 = _box(pool)
    # a bar is a little wider than what stands over and under it, and may end the line
    pad = 2.0 + 0.6 * sorted(p.size for p in pool)[len(pool) // 2]
    near = [r for r in bars if x0 - pad <= r.x0 and r.x1 <= x1 + pad and y0 - 2.0 <= r.y0 <= y1 + 2.0]
    fractions = limits = roots = 0

    # limits under and over a sum, product or integral sign, and under lim, max, min; from the
    # top line down, so that a limit under a sign is not taken for one over the sign below it
    spans = {}
    for p in pool:
        span = _operator(p)
        if span is not None:
            spans[id(p)] = span
    wide = wide_spans(pool)
    for op in sorted(pool, key=lambda p: (p.base, p.x0)):
        if op not in pool or id(op) not in spans:
            continue
        span = spans[id(op)]
        mids = [(s[0] + s[1]) / 2.0 for k, s in spans.items() if k != id(op)]
        under, over = limits_of(op, span, pool, mids, wide.get(id(op)))
        if not under and not over:
            continue
        for p in under + over:
            pool.remove(p)
        text, markup = op.text, _mk(op)
        if under:
            text += _write(under, False, True)
            markup += "_{%s}" % _write(under, True, True)
        if over:
            text += _write(over, False, True)
            markup += "^{%s}" % _write(over, True, True)
        pool.remove(op)
        pool.append(_Piece(text, markup, _box([op] + under + over), op.base, op.size, "limit"))
        limits += 1

    # which rules are fraction bars is decided on the line as it was read, before parts are joined
    cands = {}
    for bar in near:
        if _root_of(bar, pool) is None:
            parts = _fraction(bar, pool)
            if parts is not None:
                cands[id(bar)] = parts
    claimed = {id(p) for parts in cands.values() for part in parts for p in part}
    snapshot = list(pool)
    bars_ok = {k for k, parts in cands.items()
               if not _in_text(next(r for r in near if id(r) == k), parts, (snapshot, snapshot), claimed)}

    # rules from the shortest to the longest, so that a fraction inside a numerator, or a root
    # inside a denominator, is written before what it stands in
    for bar in sorted(near, key=lambda r: r.length):
        sign = _root_of(bar, pool)
        if sign is not None:
            # the bar is exactly as wide as the radicand: what ends beyond it stands after the root
            under = [p for p in _stacked(bar, +1, pool) if p is not sign and p.x1 <= bar.x1 + 1.0 + 0.1 * p.size]
            if not under:
                continue
            for p in under + [sign]:
                pool.remove(p)
            box = _box(under)
            base = sorted(p.base for p in under)[len(under) // 2]
            part = max(p.size for p in under)
            plain, marked = _radicand(_write(under, False), _write(under, True))
            pool.append(_Piece(ROOT + plain, ROOT + marked,
                               (sign.x0, min(bar.y0, box[1]), max(bar.x1, box[2]), box[3]), base, part, "root"))
            roots += 1
            continue
        if id(bar) not in bars_ok:
            continue
        above = _stacked(bar, -1, pool)
        below = [p for p in _stacked(bar, +1, pool) if p not in above]
        if not above or not below:
            continue
        for p in above + below:
            pool.remove(p)
        over = _numerator(_write(above, False), _write(above, True))
        under = _denominator(_write(below, False), _write(below, True))
        text = "%s/%s" % (over[0], under[0])
        markup = "%s/%s" % (over[1], under[1])
        part = max(p.size for p in above + below)
        # the bar lies on the axis of the formula, a quarter of the type size above the baseline
        pool.append(_Piece(text, markup, _box(above + below), bar.y0 + 0.25 * part, part, "fraction"))
        fractions += 1

    # rows between tall brackets: a matrix, a binomial coefficient, the cases of a definition
    grids = 0
    for left in sorted((p for p in pool if _tall(p)), key=lambda p: p.x0):
        if left not in pool:
            continue
        right, inside = _between(left, pool)
        rows = _rows(inside)
        if len(rows) < 2:
            continue
        for p in inside + [left] + ([right] if right is not None else []):
            pool.remove(p)
        # the cases of a definition stand after one tall brace. On a line they need an end, or what follows
        # them (a second definition beside the first) would read as part of the last case: "{a if x; b if y}"
        close = right.text if right is not None else "}"
        text = left.text + "; ".join(join_words([p.text for p in r]) for r in rows) + close
        markup = left.text + "; ".join(join_words([_mk(p) for p in r]) for r in rows) + close
        box = _box(inside + [left] + ([right] if right is not None else []))
        pool.append(_Piece(text, markup, box, left.base, max(p.size for p in inside), "rows"))
        grids += 1

    if not fractions and not limits and not roots and not grids:
        return None

    # what is left: the rows of full-size parts, and small parts that hang over or under them
    weight = {}
    for p in pool:
        key = round(p.size, 1)
        # a sum sign may be set larger than the type of its line: it counts once, whatever its limits
        sign = getattr(p, "kind", "word") == "limit" or p.text in BIG_SIGNS
        weight[key] = weight.get(key, 0) + (1 if sign else max(1, len(p.text)))
    typical = max(weight.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    rows = _rows(pool)
    full = [r for r in rows if any(p.size >= 0.88 * typical for p in r)] or rows
    widest = max(full, key=lambda r: sum(p.x1 - p.x0 for p in r))
    bases = sorted(p.base for p in widest)
    base = bases[len(bases) // 2]
    axis = base - 0.25 * typical
    main = [widest]
    for r in full:
        if r is widest:
            continue
        # a tall sign or bracket centred on the axis of the line belongs to the line itself
        if all(p.bottom - p.top >= 1.5 * typical
               and abs((p.top + p.bottom) / 2.0 - axis) <= 0.35 * (p.bottom - p.top) for p in r):
            widest.extend(r)
        else:
            main.append(r)
    main.sort(key=lambda r: sorted(p.base for p in r)[len(r) // 2])
    extra = [p for r in rows if all(r is not f for f in full) for p in r]
    scripts = {}
    loose = []
    for p in sorted(extra, key=lambda p: p.x0):
        # what goes on directly after a script on its line is part of that script: the α of the exponent
        # 1/2 + α of buct-16450, (3), stands one type size away from the letter the exponent belongs to
        after = next((k for k, ss in scripts.items() if abs(p.base - ss[-1].base) <= 0.3 * max(p.size, ss[-1].size)
                      and -0.25 * p.size <= p.x0 - ss[-1].x1 <= 0.6 * p.size), None)
        if after is not None:
            scripts[after].append(p)
            continue
        best = None
        for r in main:
            for q in r:
                if abs(p.base - q.base) <= 1.6 * q.size and -0.35 * q.size <= p.x0 - q.x1 <= 1.0 * q.size:
                    d = abs(p.x0 - q.x1) + 0.5 * abs(p.base - q.base)
                    if best is None or d < best[0]:
                        best = (d, q)
        if best is None:
            loose.append(p)
        else:
            scripts.setdefault(id(best[1]), []).append(p)
    texts, marks = [], []
    for r in main:
        row = sorted(r + [p for p in loose if _row_of(p, main) is r], key=lambda p: p.x0)
        for k, q in enumerate(row):
            text, markup = q.text, _mk(q)
            if getattr(q, "kind", "word") == "fraction" and not scripts.get(id(q)) and _needs_group(
                    text, row[k - 1] if k else None, row[k + 1] if k + 1 < len(row) else None):
                text, markup = "(%s)" % text, "(%s)" % markup
            for s in scripts.get(id(q), ()):
                if getattr(q, "kind", "word") == "fraction" and not text.startswith("("):
                    text, markup = "(%s)" % text, "(%s)" % markup
                text += s.text
                kind = "^" if s.base < q.base else "_"
                tail = markup.rfind(kind + "{")
                if markup.endswith("}") and tail >= 0 and "}" not in markup[tail:-1]:
                    markup = markup[:-1] + _mk(s) + "}"     # goes on in the script that is there: t^{−} and 1/2
                else:
                    markup += "%s{%s}" % (kind, _mk(s))
            texts.append(text)
            marks.append(markup)
    notes = []
    if roots:
        notes.append("%d root%s written with the radicand after the sign" % (roots, "" if roots == 1 else "s"))
    if fractions:
        notes.append("%d fraction%s written as a/b" % (fractions, "" if fractions == 1 else "s"))
    if limits:
        notes.append("the limits of %d operator%s written as subscript and superscript" % (
            limits, "" if limits == 1 else "s"))
    if grids:
        notes.append("the rows between %d pair%s of tall brackets written with ';' between them" % (
            grids, "" if grids == 1 else "s"))
    return _tidy(join_words(texts)), _tidy(join_words(marks)), "; ".join(notes), base


def _row_of(p, rows):
    """The row whose baseline is nearest to an item."""
    return min(rows, key=lambda r: abs(sorted(q.base for q in r)[len(r) // 2] - p.base))


# ---------------------------------------------------------------- rows of one formula

def _find(parent, i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


def join_stacked(lines, bars, P, make_line):
    """Make one line of the lines that one formula occupies. Returns the new list of lines.

    lines: the lines of one page in reading order. bars: the horizontal rules of the page that
    lie outside its tables and figures. make_line(words, like) builds a line from words, with
    the column of the line `like`. Two lines are tied together by a fraction bar that has one
    of them directly above it and the other directly below, or by an operator in one of them
    that has the other as its limit.
    """
    index = [k for k, l in enumerate(lines) if l.ref is None]
    if not index:
        return lines
    words = []
    line_of = {}
    for k in index:
        for w in lines[k].words:
            line_of[id(w)] = k
            words.append(w)
    words.sort(key=lambda w: min(w.y0, w.top))
    tops = [min(w.y0, w.top) for w in words]
    reach = 3.0 * max(P.S, 10.0)
    tallest = max(max(w.y1, w.bottom) - min(w.y0, w.top) for w in words)

    def window(ya, yb):
        """Words whose box may touch the band from ya to yb."""
        lo = bisect_left(tops, ya - tallest)
        hi = bisect_right(tops, yb)
        return [w for w in words[lo:hi] if max(w.y1, w.bottom) >= ya]

    parent = list(range(len(lines)))

    def tie(a, b):
        ra, rb = _find(parent, a), _find(parent, b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    # fraction bars: first what stands over and under each rule, then which rules are bars
    found = []
    for bar in bars:
        pool = window(bar.y0 - reach, bar.y0 + reach)
        if not pool or _root_of(bar, pool) is not None:
            continue
        parts = _fraction(bar, pool)
        if parts is not None:
            found.append((bar, parts[0], parts[1], pool))
    claimed = {id(p) for _, above, below, _ in found for p in above + below}
    for bar, above, below, pool in found:
        # words of the same size on the same baseline are running text; larger type beside a small
        # fraction is the line the fraction stands in
        rows = (lines[line_of[id(above[0])]].words, lines[line_of[id(below[0])]].words)
        if _in_text(bar, (above, below), rows, claimed):
            continue
        ks = {line_of[id(p)] for p in above + below}
        first = min(ks)
        for k in ks:
            tie(first, k)
        # the line on whose axis the bar lies, when the fraction stands in a line of the same column
        for w in pool:
            axis = w.base - 0.25 * w.size
            if abs(axis - bar.y0) <= 0.3 * w.size and id(w) not in claimed \
                    and (0 <= bar.x0 - w.x1 <= 1.5 * w.size or 0 <= w.x0 - bar.x1 <= 1.5 * w.size):
                host = lines[line_of[id(w)]]
                if host.col_x0 - 1.0 <= bar.x0 and bar.x1 <= host.col_x1 + 1.0:
                    tie(first, line_of[id(w)])

    # limits: an operator in one line, what is centred under or over it in another
    wide = wide_spans([w for w in words if w.text in ("arg", "min", "max")])
    ops = [(op, span) for op, span in ((w, _operator(w)) for w in words) if span is not None]
    for op, span in ops:
        pool = window(op.top - 2.5 * op.size, op.bottom + 2.5 * op.size)
        mids = [(s[0] + s[1]) / 2.0 for o, s in ops if o is not op and abs(o.base - op.base) <= 0.5 * op.size]
        under, over = limits_of(op, span, pool, mids, wide.get(id(op)))
        for p in under + over:
            tie(line_of[id(op)], line_of[id(p)])

    # rows between tall brackets: a matrix, a binomial coefficient, the cases of a definition
    for left in words:
        if not _tall(left):
            continue
        pool = window(left.top, left.bottom)
        _, inside = _between(left, pool, lines[line_of[id(left)]].col_x1 + 1.0)
        if len(_rows(inside)) >= 2:
            for p in inside:
                tie(line_of[id(left)], line_of[id(p)])

    groups = {}
    for k in index:
        groups.setdefault(_find(parent, k), []).append(k)
    joined = {}
    for root, members in groups.items():
        if len(members) < 2:
            continue
        parts = [lines[m] for m in members]
        like = max(parts, key=lambda l: (len(l.words), l.x1 - l.x0))
        merged = make_line(sorted((w for l in parts for w in l.words), key=lambda w: w.x0), like)
        merged.rows = [(l.text, (l.x0, l.y0, l.x1, l.y1)) for l in sorted(parts, key=lambda l: l.base)]
        if _rewrite(merged, bars, like):
            joined[root] = merged
        # otherwise the parts are tied but could not be written as one: they stay as they were read
    out = []
    for k, line in enumerate(lines):
        if line.ref is not None:
            out.append(line)
            continue
        root = _find(parent, k)
        if root in joined:
            if k == groups[root][0]:
                out.append(joined[root])
            continue
        _rewrite(line, bars, None)
        out.append(line)
    return out


def _rewrite(line, bars, like):
    """Write the text of a line with linearize when parts of it stand over each other."""
    words = line.words
    if len(words) < 2:
        return False
    if like is None:
        bases = sorted(w.base for w in words)
        flat = bases[-1] - bases[0] <= 0.2 * line.size
        if flat and not any(_operator(w) is not None or w.text == ROOT for w in words):
            return False        # everything on one baseline and no operator: an ordinary line
    from .layout import tail_number
    tail = tail_number(line)                # the equation number stays at the end
    body = [w for w in words if all(w is not t for t in tail)] if tail else words
    res = linearize(body, bars)
    if res is None:
        return False
    text, markup, note, base = res
    number = join_words([w.text for w in tail])
    line.text = (text + " " + number).strip()
    marked = (markup + " " + number).strip()
    line.markup = marked if marked != line.text else None
    line.stacked = True
    line.note = note
    if base is not None:
        line.base = base
    if line.rows is None:
        line.rows = [(join_words([w.text for w in row]), bbox_of(row)) for row in _rows(words)]
    return True
