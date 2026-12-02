"""Turn positioned characters into words, keeping superscripts and subscripts.

Used by every backend that reports single characters (PyMuPDF, pdfplumber, pdfminer).
A raised or lowered run of smaller characters is attached to the word it follows:
the plain text stays verbatim ("x2", "H2O") and the markup records the structure
("x^{2}", "H_{2}O"), so formulas keep their indexes without changing the wording.

Three things are put right before the words are built, because a typesetting system prints
them as separate glyphs that a plain reading returns in the wrong place:

- an accent printed over its letter (a hat, a bar, the acute of "é") joins that letter;
- a root sign of a TeX font, whose origin is at its top, is seated on the line of what
  stands under its bar;
- the pieces of a tall bracket, stacked one over the other, become one bracket.
"""
from __future__ import annotations

import unicodedata
from bisect import bisect_left, bisect_right

from ..formula import limits_of, wide_spans
from ..ir import Word
from ..textnorm import (ACCENTS, BIG_SIGNS, PIECE_CHARS, ROOT, bracket_of, clean_char, compose, ends_name,
                        font_facts, founder_char, is_extension_font, is_founder_font, is_piece_font, is_symbol_font,
                        is_tex_font, limit_name, math_char, math_ratio, symbol_piece, symbol_pua)

SCRIPT_RATIO = 0.86      # a script is at most this share of the main size
RAISE = 0.12             # baseline shift, in main sizes, that makes a superscript
LOWER = 0.08             # baseline shift that makes a subscript

# fields of a character record; END marks the last character under the bar of a root
RY, X0, Y0, X1, Y1, SIZE, FONT, TEXT, INK, END = range(10)

# signs that TeX and other systems set with the same space on both sides when they stand between two
# terms; text extraction keeps the space before them and loses the one after ("x −xa")
OPERATORS = set("+\u2212\u00b1\u2213\u00d7\u00b7\u22c5\u00f7=<>\u2264\u2265\u2248\u2260\u2261\u223c\u221d\u2190\u2192"
                "\u2194\u21d2\u21d4\u2208\u2209\u2282\u2286\u2283\u2287\u222a\u2229\u2227\u2228\u225c\u226a\u226b")
_APART = set("+\u00b1\u2213\u00d7\u00f7=<>\u2264\u2265\u2248\u2260\u2261\u221d\u2190\u2192\u2194\u21d2\u21d4\u225c"
             "\u226a\u226b") | BIG_SIGNS | {ROOT}
# signs that are often printed larger than the type of their line
_OVERSIZE = BIG_SIGNS | set("()[]{}|\u2016\u27e8\u27e9") | {ROOT}
_SLANTED = set("\u222b\u222c\u222d\u222e\u222f\u2230")      # integral signs: they lean to the right
# signs that refer to a note: dagger, double dagger, section and paragraph sign, double bar, asterisk
_NOTE_SIGNS = frozenset("\u2020\u2021\u00a7\u00b6\u2016\u2217*")
# a slash printed over one of these signs negates it
_SLASHES = ("/", "\u0338", "\u2215", "\u2044")
_NEGATABLE = set("=\u2261<>\u2264\u2265\u223c\u2243\u2245\u2248\u2208\u220b\u2282\u2283\u2286\u2287\u2223\u2225\u227a\u227b"
                 "\u2203")


def _ligature_part(t):
    """False for the glyphs that are printed without width on purpose: accents and the stroke of a negation."""
    return not (t in ACCENTS or t in _SLASHES or unicodedata.combining(t[0]))


def _dominant(values):
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]


def chars_to_words(chars, page, bars=None, notes=None):
    """chars: iterable of (c, x0, y0, x1, y1, size, font, base or None). Returns Words.

    bars: the horizontal rules of the page, when the backend has them; the bar over a
    radicand tells on which line its root sign stands. notes: a list that receives one
    line for each step that failed; the words are then built without that step.
    """
    def failed(name, exc):
        if notes is not None:
            notes.append("formula glyphs: %s failed and was skipped: %s: %s" % (name, type(exc).__name__, exc))

    recs = []
    tex = {}
    founder = {}
    pieces = {}
    founder_signs = [0]
    chars = list(chars)
    # a face that gives most of its glyphs on this page as control characters has no map: the Latin letters
    # it gives as well are guesses ("MO" among the panel labels of buct-16450, page 5), not its text
    controls, totals = {}, {}
    for rec in chars:
        f = rec[6] or ""
        totals[f] = totals.get(f, 0) + 1
        if len(rec[0]) == 1 and ord(rec[0]) < 32 and rec[0] not in "\t\n\r":
            controls[f] = controls.get(f, 0) + 1
    mapless = {f for f, n in controls.items() if n >= 3 and n >= 0.3 * totals[f] and not is_tex_font(f)}
    for rec in chars:
        c, x0, y0, x1, y1, size, font, base = rec[:8]
        font = font or ""
        if font not in tex:
            tex[font] = is_tex_font(font)
            founder[font] = is_founder_font(font)
            pieces[font] = is_piece_font(font)
        if font in mapless and len(c) == 1 and c.isascii() and c.isalnum():
            c = "\x00"
        if len(c) == 1 and ord(c) < 32 and c not in "\t\n\r" and not tex[font]:
            # a face without a map gives its glyphs as control characters (the panel labels of buct-16450,
            # page 5, in an embedded GBK face): the sign of an unreadable glyph, counted and reported, where
            # dropping it made "MO B" pass for text. The TeX faces keep ligatures at these codes
            c = "\ufffd"
        elif len(c) == 1 and ord(c) >= 0xF0000:
            c = "\ufffd"    # a code of the private planes is the number of a glyph in its face (hgxb-44591, page 1)
        t = clean_char(c)
        if t == "":
            continue
        if tex[font] and t != " ":
            t = "".join(math_char(ch, font) for ch in t)
        elif founder[font] and t != " ":
            # a sign of a Founder Western face that the file reports as a Chinese character: 郾 for the point
            put_back = "".join(founder_char(ch) for ch in t)
            if put_back != t:
                founder_signs[0] += 1
                t = put_back
        elif pieces[font]:
            t = "".join(symbol_piece(ch) for ch in t)
        elif "\uf020" <= t[:1] <= "\uf0fe":
            t = "".join(symbol_pua(font, ch) for ch in t)
        size = float(size) if size else max(1.0, y1 - y0)
        ry = float(base) if base is not None else float(y1)
        if t == "\u2043" and recs and recs[-1][TEXT][-1:].isalnum() and abs(recs[-1][RY] - ry) <= 0.2 * size \
                and float(x0) - recs[-1][X1] <= 0.3 * size:
            # Founder typesetting prints the hyphen of "Yamada-Watanabe" and of a word broken at a line end
            # as U+2043; at the start of a line it is the bullet of a list and stays
            t = "-"
        if recs and float(x1) - float(x0) <= 0.02 * size and t != " " and _ligature_part(t):
            # a ligature that the PDF maps to two letters is reported as its first letter with the whole
            # width and the others with none, at its right edge: there the next letter begins as well,
            # and sorting by position would put it in between ("fri st" for "first")
            last = recs[-1]
            if (last[TEXT] != " " and last[FONT] == font and abs(last[RY] - ry) <= 0.05 * size
                    and abs(float(x0) - last[X1]) <= 0.05 * size):
                last[TEXT] += t
                continue
        # a ninth field says that the box is the height of the glyph itself (a tall sign seated by the backend)
        recs.append([ry, float(x0), float(y0), float(x1), float(y1), size, font, t,
                     len(rec) > 8 and bool(rec[8]), False])
    if founder_signs[0] and notes is not None:
        notes.append("%d signs of the Founder Western faces were reported by the file as Chinese characters "
                     "and put back (the decimal point for \u90fe, the hyphen for \u9104, \u2103 for \u76ca, "
                     "\u03bc for \u6ecb and so on)" % founder_signs[0])
    if not recs:
        return []
    # each of these puts glyphs of formulas right; none of them may cost the page its text
    for name, step in (("negated signs", _compose_negations), ("accents", _compose_accents),
                       ("root signs", lambda rs: _seat_roots(rs, bars or ())), ("bracket pieces", _join_pieces),
                       ("underscores drawn as rules", lambda rs: _underscores(rs, bars or ()))):
        try:
            step(recs)
        except Exception as exc:
            failed(name, exc)
    recs = [r for r in recs if r is not None]
    recs.sort(key=lambda r: (r[RY], r[X0]))
    try:
        starts = _limit_starts(recs)
    except Exception as exc:
        failed("limits of neighbouring signs", exc)
        starts = set()

    # 1. rows of characters that share a baseline
    rows = []
    cur = []
    anchor = None
    anchor_size = 0.0
    for r in recs:
        if cur and abs(r[RY] - anchor) <= 0.28 * max(r[SIZE], anchor_size):
            cur.append(r)
        else:
            if cur:
                rows.append(cur)
            cur = [r]
            anchor = r[RY]
            anchor_size = r[SIZE]
    if cur:
        rows.append(cur)

    # 2. words inside each row
    words = []
    row_of = []
    row_ry = []
    row_size = []
    closed = set()      # words after which the radicand of a root ends: nothing is joined to them
    for ri, row in enumerate(rows):
        row.sort(key=lambda r: r[X0])
        visible = [r for r in row if r[TEXT] != " "]
        if not visible:
            row_ry.append(row[0][RY])
            row_size.append(row[0][SIZE])
            continue
        has_space = len(visible) != len(row)
        sizes = [round(r[SIZE], 1) for r in visible]
        dom = _dominant(sizes)
        # the type of the line: the largest size that is used more than once. In a short formula the small
        # type of the scripts can be the most frequent, and a single large initial is not the type of its line
        full = max([s for s in set(sizes) if sizes.count(s) >= 2] or [dom])
        row_ry.append(sorted(r[RY] for r in visible)[len(visible) // 2])
        row_size.append(dom)
        small_caps = _small_cap_sizes(row)
        thr_ratio = 0.30 if has_space else 0.18
        group = []
        inner = 0.0         # the widest gap between two characters of the word being built
        prev = None
        after_op = False    # the character before is an operator that stands between two terms
        for idx, r in enumerate(row):
            if r[TEXT] == " ":
                if group:
                    if group[-1][END]:
                        closed.add(len(words))
                    words.append(_make_word(group, page, small_caps))
                    row_of.append(ri)
                    group = []
                    inner = 0.0
                prev = None
                after_op = False
                continue
            between = False
            if r[TEXT] in OPERATORS:
                # the same space on both sides: the sign of an operation, not of a negative number.
                # Small type has no such spaces, only the side bearings of its glyphs
                small = 0.17 * r[SIZE]
                nxt = row[idx + 1] if idx + 1 < len(row) else None
                before = prev is None or r[X0] - prev[X1] >= small
                after = nxt is not None and (nxt[TEXT] == " " or nxt[X0] - r[X1] >= small)
                between = before and after
            if prev is not None:
                gap = r[X0] - prev[X1]
                size = max(r[SIZE], prev[SIZE])
                same = (r[TEXT] == prev[TEXT] and abs(r[X0] - prev[X0]) < 0.2 * size
                        and abs(r[RY] - prev[RY]) < 0.1 * size)
                if same:
                    continue  # the same glyph printed twice, a common way to fake bold
                script_step = (min(r[SIZE], prev[SIZE]) <= SCRIPT_RATIO * size
                               and abs(r[RY] - prev[RY]) >= LOWER * size)
                # the superscript of a subscript stands on the line of the text again, in much smaller type:
                # "(k)" before "(x" in BN_{β^{(k)}}(x). A large initial before a word of the line is no such step
                small = min(r[SIZE], prev[SIZE])
                script_step = script_step or (small <= 0.6 * size and small <= SCRIPT_RATIO * full)
                # a sum or integral sign is a word of its own: its limits are attached to it later; so is
                # every tall sign seated on its line (a root, a large bracket), and what follows a radicand
                big_sign = (r[TEXT] in BIG_SIGNS or prev[TEXT] in BIG_SIGNS or r[INK] or prev[INK] or prev[END]
                            or id(r) in starts)
                # "min max V" is printed with thin spaces that no word gap would catch
                name_end = (gap >= max(0.1 * size, 3.0 * inner + 0.3)
                            and ends_name("".join(g[TEXT] for g in group)))
                if gap > max(0.8, thr_ratio * size) or script_step or big_sign or name_end or between or after_op:
                    if group:
                        if group[-1][END]:
                            closed.add(len(words))
                        words.append(_make_word(group, page, small_caps))
                        row_of.append(ri)
                    group = []
                    inner = 0.0
                elif group:
                    inner = max(inner, gap)
            group.append(r)
            prev = r
            after_op = between
        if group:
            if group[-1][END]:
                closed.add(len(words))
            words.append(_make_word(group, page, small_caps))
            row_of.append(ri)

    if not words:
        return []
    try:
        parts = _fraction_parts(words, bars or ())
    except Exception as exc:
        failed("fraction parts", exc)
        parts = {}
    _attach_scripts(words, row_of, row_ry, row_size, parts, closed, list(bars or ()))
    return [w for w in words if w is not None]


def _limit_starts(recs):
    """Characters at which the limit of the next operator begins, as a set of ids.

    Two sums side by side have their limits side by side, a thin space apart: "i=1" and
    "j=1" are printed as "i=1j=1". Between the centres of two neighbouring signs, the widest
    gap in the row under them, and in the row over them, is where one limit ends.
    """
    signs = sorted((r for r in recs if r[TEXT] in BIG_SIGNS), key=lambda r: (round(r[RY]), r[X0]))
    starts = set()
    for a, b in zip(signs, signs[1:]):
        size = max(a[SIZE], b[SIZE])
        if abs(a[RY] - b[RY]) > 0.3 * size or not 0 <= b[X0] - a[X1] <= 6.0 * size:
            continue
        lo, hi = (a[X0] + a[X1]) / 2.0, (b[X0] + b[X1]) / 2.0
        near = sorted((r for r in recs if r[TEXT] != " " and r[SIZE] <= SCRIPT_RATIO * size
                       and 0.3 * size <= abs(r[RY] - a[RY]) <= 2.2 * size
                       and lo - 3.0 * size <= r[X0] and r[X1] <= hi + 3.0 * size), key=lambda r: (r[RY], r[X0]))
        row = []
        for r in near + [None]:
            if r is not None and (not row or abs(r[RY] - row[0][RY]) <= 0.3 * r[SIZE]):
                row.append(r)
                continue
            best = None
            row.sort(key=lambda c: c[X0])
            for p, q in zip(row, row[1:]):
                gap = q[X0] - p[X1]
                if lo <= (p[X1] + q[X0]) / 2.0 <= hi and gap >= 0.1 * q[SIZE] and (best is None or gap > best[0]):
                    best = (gap, q)
            if best is not None:
                starts.add(id(best[1]))
            row = [r] if r is not None else []
    return starts


def _fraction_parts(words, bars):
    """{index of a word: (rule, side)} for the words that stand directly over or under a rule
    which has words on both sides: numerators and denominators. A small numerator next to a
    full-size word is no superscript of that word."""
    if not bars:
        return {}
    xs = sorted((w.cx, i) for i, w in enumerate(words))
    keys = [c for c, _ in xs]
    out = {}
    roots = [w for w in words if w.text == ROOT]
    # from the longest rule to the shortest: the denominator of a fraction that stands in a numerator is under
    # its own short bar and over the long one, and belongs to the short one
    for n, b in sorted(enumerate(bars), key=lambda nb: nb[1].x0 - nb[1].x1):
        if any(abs(r.x1 - b.x0) <= 0.3 * r.size + 1.0 and abs(r.top - b.y0) <= 0.35 * r.size for r in roots):
            continue        # the bar over a radicand
        above, below = [], []
        for _, i in xs[bisect_left(keys, b.x0 - 1.5):bisect_right(keys, b.x1 + 1.5)]:
            w = words[i]
            pad = 0.25 * w.size + 1.0
            if w.x0 < b.x0 - pad or w.x1 > b.x1 + pad:
                continue
            if -0.3 * w.size <= b.y0 - w.bottom <= 0.6 * w.size:
                above.append(i)
            elif -0.3 * w.size <= w.top - b.y0 <= 0.6 * w.size:
                below.append(i)
        if above and below:
            for i in above:
                out[i] = (n, -1)
            for i in below:
                out[i] = (n, 1)
    return out


def _compose_negations(recs):
    """A slash printed over a relation sign negates it: "∈" and the slash become "∉"; in place."""
    slashes = [k for k, r in enumerate(recs) if r[TEXT] in _SLASHES]
    if not slashes:
        return
    signs = sorted((k for k, r in enumerate(recs) if r[TEXT] in _NEGATABLE), key=lambda k: recs[k][X0])
    if not signs:
        return
    xs = [recs[k][X0] for k in signs]
    for k in slashes:
        s = recs[k]
        width = s[X1] - s[X0]
        for j in signs[bisect_left(xs, s[X0] - 1.5 * s[SIZE]):bisect_right(xs, s[X1] + 0.6 * s[SIZE])]:
            b = recs[j]
            if b is None or abs(s[RY] - b[RY]) > 0.15 * b[SIZE] or not 0.7 <= s[SIZE] / b[SIZE] <= 1.4:
                continue
            if s[TEXT] == "\u0338":
                # the negation sign of TeX has no width and stands at the left edge of what it negates
                over = b[X0] - 0.3 * b[SIZE] <= s[X0] <= b[X1]
            else:
                over = min(s[X1], b[X1]) - max(s[X0], b[X0]) >= 0.6 * min(width, b[X1] - b[X0]) > 0
            if over:
                b[TEXT] = unicodedata.normalize("NFC", b[TEXT] + "\u0338")
                recs[k] = None
                break


def _compose_accents(recs):
    """Put each accent on the letter it is printed over, in place; the accent record becomes None."""
    marks = [k for k, r in enumerate(recs) if r is not None and r[TEXT] in ACCENTS]
    if not marks:
        return
    letters = sorted((k for k, r in enumerate(recs)
                      if r is not None and r[TEXT] not in ACCENTS and r[TEXT][-1:].isalpha()),
                     key=lambda k: recs[k][X0])
    xs = [recs[k][X0] for k in letters]
    done = {}
    for k in marks:
        a = recs[k]
        acx = (a[X0] + a[X1]) / 2.0
        lo = bisect_left(xs, acx - 2.5 * a[SIZE])
        hi = bisect_right(xs, acx + 0.3 * a[SIZE])
        best = None
        for j in letters[lo:hi]:
            b = recs[j]
            width = b[X1] - b[X0]
            if not (b[X0] - 0.15 * width <= acx <= b[X1] + 0.15 * width):
                continue
            if not 0.6 <= a[SIZE] / b[SIZE] <= 1.5:
                continue
            # the accent has its origin on the baseline of the letter, or above it for a tall letter
            if not (-0.15 * b[SIZE] <= b[RY] - a[RY] <= 0.6 * b[SIZE]):
                continue
            d = abs(acx - (b[X0] + b[X1]) / 2.0)
            if best is None or d < best[0]:
                best = (d, j)
        if best is None:
            continue
        j = best[1]
        mark = ACCENTS[a[TEXT]]
        if mark not in done.setdefault(j, set()):      # an accent printed twice to look bold counts once
            done[j].add(mark)
            recs[j][TEXT] = compose(recs[j][TEXT], a[TEXT])
        recs[k] = None


def _seat_roots(recs, bars):
    """Give each root sign that hangs from the bar over its radicand the baseline of the radicand."""
    roots = [r for r in recs if r is not None and r[TEXT] == ROOT]
    if not roots:
        return
    by_x = sorted(((c[X0] + c[X1]) / 2.0, k) for k, c in enumerate(recs) if c is not None and c[TEXT] != " ")
    centres = [c for c, _ in by_x]
    for r in roots:
        size = r[SIZE]
        # a tall root of the extension font: its place follows from its height, and only the end of its
        # radicand is still to be marked
        tall = is_extension_font(r[FONT]) and r[Y1] - r[Y0] > 1.3 * size
        seated = tall or r[INK]
        bar = None
        for top in (r[RY], r[Y0]):
            for b in bars:
                if abs(b.x0 - r[X1]) <= 0.3 * size + 1.0 and abs(b.y0 - top) <= 0.2 * size:
                    bar = b
                    break
            if bar is not None:
                break
        if bar is None:
            # no bar was drawn or read: the symbol fonts of TeX are known to hang their root sign
            if not seated and is_symbol_font(r[FONT]) and not is_extension_font(r[FONT]):
                top = r[RY]
                r[Y0], r[Y1], r[RY], r[INK] = top, top + size, top + 0.8 * size, True
            continue
        span = by_x[bisect_left(centres, bar.x0 - 0.5):bisect_right(centres, bar.x1 + 0.5)]
        if seated:
            # the sign is as high as what it holds: everything between its top and its foot is under the bar
            foot = max(r[Y1], bar.y0 + size)
            under = [c for c in (recs[k] for _, k in span) if c is not r and bar.y0 < c[RY] <= foot + 0.3 * c[SIZE]]
        else:
            below = [c for c in (recs[k] for _, k in span)
                     if c is not r and bar.y0 < c[RY] <= bar.y0 + 1.7 * max(size, c[SIZE])]
            # the radicand touches the bar: its letters reach up to it, and its subscripts hang a little below
            # them. The line of text under a small root is as near as that, but does not reach the bar
            touch = [c for c in below if c[RY] - 0.75 * c[SIZE] - bar.y0 <= 0.5 * c[SIZE]]
            low = max(c[RY] for c in touch) + 0.35 * max(c[SIZE] for c in touch) if touch else bar.y0
            under = [c for c in below if c[RY] <= low]
        if under:
            top_size = max(c[SIZE] for c in under)
            bases = sorted(c[RY] for c in under if c[SIZE] >= 0.9 * top_size)
            base = bases[len(bases) // 2]
            inside = [c for c in under if c[X1] <= bar.x1 + 0.8]
            if inside:
                max(inside, key=lambda c: c[X1])[END] = True    # the radicand ends here, however close the next sign
            # the sign of a small root (in a denominator, in an exponent) is printed in full size; for the
            # line it stands on it counts as small as its radicand
            if top_size < 0.9 * size and not seated:
                r[SIZE] = top_size
        else:
            base = bar.y0 + 0.8 * size
        if seated:
            continue
        r[Y0] = bar.y0
        r[Y1] = max(base + 0.25 * size, bar.y0 + 0.9 * size)
        r[RY] = base
        r[INK] = True


def _underscores(recs, bars):
    """Add the underscores that a file draws as short rules; in place.

    Several text fonts have no underscore, and TeX then sets one as a rule on the baseline: "conv3", a rule
    of a third of the type size, "1". The characters alone read "conv3 1", and an address loses its
    "very_deep". Such a rule lies on the baseline, in a gap that the characters leave for it, directly
    after a letter, a digit or a closing bracket. An underline lies under its characters, a fraction bar
    and a minus sign lie above the baseline, and the tick of an axis stands at the middle of its label.
    """
    short = [b for b in bars if 1.5 <= b.x1 - b.x0 <= 10.0]
    if not short:
        return
    rows = {}
    spaces = {}
    for k, r in enumerate(recs):
        if r is None:
            continue
        if r[TEXT] == " ":
            spaces.setdefault(int(r[RY]), []).append(k)
        else:
            rows.setdefault(int(r[RY]), []).append(r)
    for b in short:
        length = b.x1 - b.x0
        left = None
        blocked = False
        for key in range(int(b.y0) - 3, int(b.y0) + 4):
            for r in rows.get(key, ()):
                size = r[SIZE]
                if not -0.12 * size <= b.y0 - r[RY] <= 0.2 * size:
                    continue
                if r[X0] < b.x1 - 0.3 and r[X1] > b.x0 + 0.3:
                    blocked = True          # a character stands over the rule: an underline, or a "_" that is there
                    break
                if -0.3 <= b.x0 - r[X1] <= 0.35 * size and 0.2 * size <= length <= 0.75 * size \
                        and (left is None or r[X1] > left[X1]):
                    left = r
            if blocked:
                break
        if blocked or left is None or not (left[TEXT][-1:].isalnum() or left[TEXT][-1:] in ")]}_"):
            continue
        rec = [left[RY], float(b.x0), left[Y0], float(b.x1), left[Y1], left[SIZE], left[FONT], "_", False, False]
        recs.append(rec)
        rows.setdefault(int(rec[RY]), []).append(rec)
        # The file stores a space at the place of the rule, or a tool makes one up for the gap: it is the
        # underscore itself. Directly after its letter the rule is part of the word ("conv3_1"); a word
        # space away from it, it stands for a blank ("filling in the _.") and the space before it stays
        for key in range(int(b.y0) - 3, int(b.y0) + 4):
            for k in spaces.get(key, ()):
                s = recs[k]
                if s is not None and abs(s[RY] - rec[RY]) <= 0.1 * rec[SIZE] \
                        and min(s[X1], b.x1) - max(s[X0], b.x0) >= 0.5 * min(s[X1] - s[X0], length):
                    recs[k] = None
        if b.x0 - left[X1] > 0.08 * left[SIZE] + 0.2:
            gap = [left[RY], left[X1], left[Y0], float(b.x0), left[Y1], left[SIZE], left[FONT], " ", False, False]
            recs.append(gap)
            spaces.setdefault(int(gap[RY]), []).append(len(recs) - 1)


def _join_pieces(recs):
    """Pieces of one tall bracket, stacked over each other, become the bracket; in place."""
    pieces = [k for k, r in enumerate(recs) if r is not None and (
        r[TEXT] in PIECE_CHARS and (r[TEXT] not in "|\u2016" or is_extension_font(r[FONT])))]
    if len(pieces) < 2:
        return
    pieces.sort(key=lambda k: (round(recs[k][X0]), recs[k][Y0]))
    stack = [pieces[0]]
    stacks = []
    for k in pieces[1:]:
        last, r = recs[stack[-1]], recs[k]
        # MathType and Founder repeat the middle piece, each copy far over the one before, to make a bracket
        # taller: a piece belongs to the stack when it starts above its bottom or just under it
        bottom = max(recs[j][Y1] for j in stack)
        if (abs(r[X0] - last[X0]) <= 0.15 * r[SIZE] + 0.5 and r[FONT] == last[FONT]
                and r[Y0] - bottom <= 0.35 * r[SIZE]):
            stack.append(k)
        else:
            stacks.append(stack)
            stack = [k]
    stacks.append(stack)
    for stack in stacks:
        if len(stack) < 2:
            continue
        sign = bracket_of([recs[k][TEXT] for k in stack])
        if sign is None:
            continue
        first = recs[stack[0]]
        y0 = min(recs[k][Y0] for k in stack)
        y1 = max(recs[k][Y1] for k in stack)
        first[TEXT], first[Y0], first[Y1], first[INK] = sign, y0, y1, True
        first[RY] = (y0 + y1) / 2.0 + 0.25 * first[SIZE]      # centred on the axis of the formula
        for k in stack[1:]:
            recs[k] = None


def _capital(r):
    return len(r[TEXT]) == 1 and r[TEXT].isupper()


def _small_cap_sizes(row):
    """The type sizes in which a row sets small capitals: a capital, directly after a larger capital of the
    same word and on its baseline, between two thirds and nine tenths of its size.

    Many styles draw small capitals as capitals of a smaller size. The file then stores "ADAM: A METHOD", and
    only the sizes tell that the title reads "Adam: A Method". A capital in the large size was typed as one.
    """
    sizes = set()
    prev = None
    for r in row:
        if r[TEXT] == " ":
            prev = None
            continue
        if prev is not None and _capital(prev) and _capital(r) and abs(r[RY] - prev[RY]) <= 0.05 * prev[SIZE] \
                and 0.68 * prev[SIZE] <= r[SIZE] <= 0.92 * prev[SIZE] and r[X0] - prev[X1] <= 0.25 * prev[SIZE]:
            sizes.add(round(r[SIZE], 1))
        prev = r
    return sizes


def _make_word(group, page, small_caps=()):
    text = "".join(r[TEXT] for r in group)
    x0 = min(r[X0] for r in group)
    y0 = min(r[Y0] for r in group)
    x1 = max(r[X1] for r in group)
    y1 = max(r[Y1] for r in group)
    size = _dominant([round(r[SIZE], 1) for r in group])
    font = _dominant([r[FONT] for r in group])
    bases = sorted(r[RY] for r in group if round(r[SIZE], 1) == size)
    base = bases[len(bases) // 2]
    bold, italic, mono, mathfont = font_facts(font)
    w = Word(text, x0, y0, x1, y1, size=size, font=font, bold=bold, italic=italic, page=page,
             base=base, mono=mono, math=mathfont or math_ratio(text) >= 0.5,
             ink=len(group) == 1 and group[0][INK])
    if small_caps:
        # as it reads: the small capitals are the lower-case letters of the text. The stored capitals stay
        # in w.text, where the rules that look for "ABSTRACT" and "REFERENCES" find them
        cased = "".join(r[TEXT].lower() if _capital(r) and round(r[SIZE], 1) in small_caps else r[TEXT] for r in group)
        if cased != text:
            w.markup = cased
    return w


class _Script:
    """One superscript or subscript: its words, and the scripts that stand on it."""

    __slots__ = ("kind", "base", "size", "x0", "x1", "parts", "child")

    def __init__(self, kind, word):
        self.kind = kind
        self.base = word.base
        self.size = word.size
        self.x0 = word.x0
        self.x1 = word.x1
        # each part is the (marked, plain) text of a word, or a script that stands on this one
        self.parts = [(word.markup if word.markup is not None else word.text, word.text)]
        self.child = None       # the script attached last to this script

    def add(self, word):
        # small type is set without word spaces: "x∼p" and "(x)" follow each other directly
        self.parts.append((word.markup if word.markup is not None else word.text, word.text))
        self.x1 = max(self.x1, word.x1)

    def _ordered(self):
        parts = list(self.parts)
        k = 0
        while k + 1 < len(parts):       # the two scripts of one letter: the subscript first, as in _sub_first
            a, b = parts[k], parts[k + 1]
            if not isinstance(a, tuple) and not isinstance(b, tuple) and a.kind == "^" and b.kind == "_" \
                    and abs(b.x0 - a.x0) <= max(0.3 * a.size, 0.5 * (a.x1 - a.x0)):
                parts[k], parts[k + 1] = b, a
                k += 2
            else:
                k += 1
        return parts

    def render(self):
        return "%s{%s}" % (self.kind, "".join(p[0] if isinstance(p, tuple) else p.render() for p in self._ordered()))

    def plain(self):
        """The characters of the script without marks, in the order in which the marked form writes them."""
        return "".join(p[1] if isinstance(p, tuple) else p.plain() for p in self._ordered())


def _under_first(w, g):
    """True when word w is the second script of a letter inside script g: smaller than the script, off its
    line, and beginning where the first script of that letter began, as the "0" under the "i" of x_{0}^{i}."""
    return (g.child is not None and w.size <= SCRIPT_RATIO * g.size and abs(w.x0 - g.child.x0) <= 0.3 * g.size
            and LOWER * g.size <= abs(w.base - g.base) <= 0.75 * g.size)


def _sub_first(groups):
    """The scripts of a word with the subscript before the superscript where the two stand at one place.

    Over each other they have no order on the page, and the file holds them in either: "∑^{T}_{k=1}" beside
    "∑_{t=1}^{T}" in one formula. Written the same way each time, the same thing reads the same."""
    out = list(groups)
    k = 0
    while k + 1 < len(out):
        a, b = out[k], out[k + 1]
        if a.kind == "^" and b.kind == "_" and abs(b.x0 - a.x0) <= max(0.3 * a.size, 0.5 * (a.x1 - a.x0)):
            out[k], out[k + 1] = b, a
            k += 2
        else:
            k += 1
    return out


def _level(w, script):
    return abs(w.size - script.size) <= 0.12 * script.size and abs(w.base - script.base) <= 0.12 * script.size


def _same_side(m, part, bars):
    """True when word m stands on the same side of a fraction bar as the part (rule number, side), between
    the ends of the bar.

    The words of a tall denominator do not all reach up to the bar: under the bar of a root that stands
    in it, the letters begin lower than their own exponents. The exponent is then counted with the
    denominator and its letter is not, yet both are under the same bar.
    """
    n, side = part
    if not bars or n >= len(bars):
        return False
    b = bars[n]
    pad = 0.25 * m.size + 1.0
    # the middle of m lies over the bar: a short bar does not reach the tall bracket beside it, as the 3 pt
    # bar of the exponent 1/2 after "]" in cje-2026.04.04.001, (1)
    mid = min(pad, 0.25 * (b.x1 - b.x0) + 0.5)
    if m.x1 < b.x0 - pad or m.x0 > b.x1 + pad or (m.x0 + m.x1) / 2.0 < b.x0 - mid or (m.x0 + m.x1) / 2.0 > b.x1 + mid:
        return False
    if side > 0:
        return m.top >= b.y0 - 0.3 * m.size
    return m.bottom <= b.y0 + 0.3 * m.size


def _attach_scripts(words, row_of, row_ry, row_size, parts=None, closed=None, bars=()):
    """Attach raised or lowered small words to the word they follow, in place.

    parts: the numerators and denominators of the page, see _fraction_parts; such a word takes
    scripts, and is the script only of a word in the same numerator or denominator.
    closed: indexes of words after which nothing is joined (the end of a radicand).
    bars: the rules that the parts refer to.
    """
    parts = parts or {}
    closed = closed if closed is not None else set()
    n = len(words)
    by_row = {}
    for i in range(n):
        by_row.setdefault(row_of[i], []).append(i)
    order = sorted(range(len(row_ry)), key=lambda r: row_ry[r])
    sorted_ry = [row_ry[r] for r in order]
    for members in by_row.values():
        members.sort(key=lambda i: words[i].x0)
    box = [(w.x0, w.x1) for w in words]     # as printed, before a script widens its word

    touched = set()
    anchor = {}     # right edge of a word before a script was attached: a script under a script starts there
    scripts = {}    # the scripts of a word, in the order in which they are written
    head = {}       # a word as it was written before its first script
    head_text = {}  # and its characters as they were then
    # words centred directly under an operator, or over it when it is a sum or integral sign: its
    # limits, not scripts of the word beside them. They are written with the operator later.
    limits = {}         # index of a limit word: index of its operator
    ops = []
    for j, m in enumerate(words):
        sign = m.text in BIG_SIGNS
        name = "" if sign else limit_name(m.text)
        if sign or name:
            ops.append((j, (m.x0, m.x1 if sign else m.x0 + (m.x1 - m.x0) * len(name) / float(len(m.text)), sign)))
    if ops:
        centred = sorted((w.cx, i) for i, w in enumerate(words))
        centres = [c for c, _ in centred]
        index = {id(w): i for i, w in enumerate(words)}
        wide = wide_spans([w for w in words if w.text in ("arg", "min", "max")])
        for j, span in ops:
            m = words[j]
            reach_x = 4.5 * m.size + (m.x1 - m.x0)
            pool = [words[i] for _, i in centred[bisect_left(centres, m.x0 - reach_x):
                                                 bisect_right(centres, m.x1 + reach_x)]]
            mids = [(s[0] + s[1]) / 2.0 for k, s in ops if k != j and abs(words[k].base - m.base) <= 0.3 * m.size]
            under, over = limits_of(m, span, pool, mids, wide.get(id(m)))
            for p in under + over:
                limits[index[id(p)]] = j
    tall = [j for j, m in enumerate(words) if m.ink]        # tall brackets: a script stands at their corner
    # from left to right, so that the script of a script finds the script it stands on
    cand = sorted(range(n), key=lambda i: (words[i].x0, row_ry[row_of[i]]))
    for i in cand:
        w = words[i]
        if w is None or i in limits or len(w.text) > 24 or (len(w.text) > 8 and w.text.isalpha()):
            continue
        reach = 0.8 * w.size / SCRIPT_RATIO + 2.0
        lo = bisect_left(sorted_ry, w.base - 1.8 * reach)
        hi = bisect_right(sorted_ry, w.base + 1.8 * reach)
        best = None
        nearby = [j for k in range(lo, hi) for j in by_row.get(order[k], ())]
        nearby += [j for j in tall if words[j] is not None
                   and words[j].top - w.size <= w.base <= words[j].bottom + w.size]
        for j in nearby:
            m = words[j]
            if m is None or j == i:
                continue
            # measured against the word itself: in a short row such as "N cls" the small
            # letters outnumber the large one, and the size of the row would be theirs
            big = m.size
            if m.text in _OVERSIZE:
                # a sum sign or a bracket may be set in larger type than its line (Word, MathType): the
                # term after it is no script of it
                big = min(big, row_size[row_of[j]])
            if w.size > SCRIPT_RATIO * big:
                continue
            if i in parts and parts.get(j) != parts[i] and not _same_side(m, parts[i], bars):
                continue        # a numerator or denominator is no script of the word beside the fraction
            if j in parts and i not in parts and not _same_side(w, parts[j], bars):
                continue        # nor has it a script beyond the end of its bar: the limit j=1 of the sum after
                #               9/2 (cje-2026.04.04.001, (12)) is no subscript of the 2
            dy = w.base - m.base
            high = 0.75 * big
            if m.ink:
                # beside a tall bracket a script stands at its top or bottom corner
                high = max(high, (m.base - m.top + 0.3 * w.size) if dy < 0 else (m.bottom - m.base + 0.5 * w.size))
            if abs(dy) > high or (-RAISE * big < dy < LOWER * big):
                # not raised or lowered against the word itself, but perhaps against one of its scripts: the
                # superscript of a subscript stands near the line of the word, as "(k)" in BN_{γ^{(k)}}
                g = next((g for g in reversed(scripts.get(j, ()))
                          if w.size <= SCRIPT_RATIO * g.size and LOWER * g.size <= abs(w.base - g.base) <= 0.75 * g.size
                          and (-0.25 * g.size <= w.x0 - g.x1 <= 0.35 * g.size or _under_first(w, g))), None)
                if g is not None:
                    score = abs(w.base - g.base) + (0.0 if _under_first(w, g) else abs(w.x0 - g.x1))
                    if best is None or score < best[0]:
                        best = (score, j, w.base - g.base)
                continue
            # after the word, after the word as it was before its scripts, or after one of its scripts
            # an integral sign leans to the right: its upper limit begins further out than its lower one
            lean = 0.3 * big if dy < 0 and head.get(j, m.text)[:1] in _SLANTED else 0.0
            far = 0.35 * big + lean
            gaps = [g for g in [w.x0 - g.x1 for g in scripts.get(j, ())] if -0.25 * big <= g <= far]
            if dy < 0 and all(c in _NOTE_SIGNS for c in w.text):
                # the mark of a note stands directly against its word ("8.43†") or after another of its marks
                # ("Gomez∗ †"). A dagger set a word space after a word, as in "(except † reported on the test
                # set)", is a sign of its own
                far = 0.18 * big
            gaps += [g for g in (w.x0 - m.x1, w.x0 - anchor.get(j, m.x1)) if -0.25 * big <= g <= far]
            # or it is the second script of a letter inside one of its scripts, and begins where the first began
            gaps += [0.0 for g in scripts.get(j, ()) if _under_first(w, g)]
            if gaps:
                gap = min(gaps, key=abs)
                score = abs(dy) + abs(gap)
                if best is None or score < best[0]:
                    best = (score, j, dy)
        if best is None:
            # a raised marker directly before a word, such as a footnote sign before its text
            if len(w.text) <= 3 and i not in parts:
                for k in range(lo, hi):
                    r = order[k]
                    big = row_size[r]
                    dy = w.base - row_ry[r]
                    if not (w.size <= SCRIPT_RATIO * big and -0.75 * big <= dy <= -RAISE * big):
                        continue
                    row = [words[j] for j in by_row.get(r, ()) if words[j] is not None and j != i]
                    # the mark of a footnote opens its line, and some styles set a word space after it:
                    # with nothing before it on the line, the text may begin up to one type size away
                    opens = not any(0 <= w.x0 - m.x1 <= 3.0 * big for m in row)
                    # ... and stands alone on its own baseline: a number that opens a row of a table set in
                    # smaller type has the other cells of its row beside it
                    alone = not any(words[j] is not None and j != i and abs(words[j].x0 - w.x1) <= 8.0 * big
                                    for j in by_row.get(row_of[i], ()))
                    reach = (1.0 if opens and alone and w.text.isdigit() and w.size <= 0.8 * big else 0.35) * big
                    if any(0 <= m.x0 - w.x1 <= reach for m in row):
                        w.markup = "^{%s}" % w.text
                        break
            continue
        _, j, dy = best
        m = words[j]
        if j not in head:
            head[j] = m.markup if m.markup is not None else m.text
            head_text[j] = m.text
        groups = scripts.setdefault(j, [])
        # the script it follows: of a superscript and a subscript at one place, the one it stands beside
        # The script it follows. It stands beside that script, or it is the second script of a letter inside
        # it and begins where the first began ("0" under the "i" of x_{0}^{i} in the limit of an integral).
        # Of a superscript and a subscript at one place, both of several words, it follows the one on whose
        # line it stands: the words of the two limits of an integral come in turns from left to right
        beside = [g for g in groups if -0.25 * g.size <= w.x0 - g.x1 <= 0.6 * g.size or _under_first(w, g)]
        last = min(reversed(beside), key=lambda g: abs(w.base - g.base)) if beside else (groups[-1] if groups else None)
        if last is not None:
            child = last.child
            near = -0.25 * last.size <= w.x0 - last.x1 <= 0.6 * last.size
            if child is not None and _level(w, child) and -0.25 * child.size <= w.x0 - child.x1 <= 0.6 * child.size:
                child.add(w)                         # goes on at the level of the script of the script
                last.x1 = max(last.x1, w.x1)
            elif child is not None and w.size <= SCRIPT_RATIO * last.size and abs(w.x0 - child.x0) <= 0.3 * last.size \
                    and abs(w.base - last.base) >= LOWER * last.size and not _level(w, child):
                # the other script of the same letter: the subscript under its superscript
                last.child = _Script("_" if w.base > last.base else "^", w)
                last.parts.append(last.child)
                last.x1 = max(last.x1, w.x1)
            elif w.size <= SCRIPT_RATIO * last.size and abs(w.base - last.base) >= LOWER * last.size \
                    and -0.25 * last.size <= w.x0 - last.x1 <= 0.35 * last.size:
                # a script of the script before it, as "model" in 10000^{2i/d_{model}}
                last.child = _Script("_" if w.base > last.base else "^", w)
                last.parts.append(last.child)
                last.x1 = max(last.x1, w.x1)
            elif _level(w, last) and near:
                last.add(w)                          # the script goes on, as "(x)" after x~p_{data}
                last.child = None
            else:
                last = None
        if last is None:
            groups.append(_Script("^" if dy < 0 else "_", w))
        m.text = m.text + w.text
        if i in closed:
            closed.add(j)
        anchor.setdefault(j, m.x1)
        m.x1 = max(m.x1, w.x1)
        m.y0 = min(m.y0, w.y0)
        m.y1 = max(m.y1, w.y1)
        words[i] = None
        touched.add(row_of[j])
    for j, groups in scripts.items():
        if words[j] is not None:
            ordered = _sub_first(groups)
            words[j].markup = head[j] + "".join(g.render() for g in ordered)
            # the characters in the order of the marked form: the words of two limits come in turns
            words[j].text = head_text[j] + "".join(g.plain() for g in ordered)

    # "H_{2}" followed directly by "O" is one word
    for r in touched:
        members = [i for i in by_row.get(r, ()) if words[i] is not None]
        members.sort(key=lambda i: words[i].x0)
        k = 0
        while k + 1 < len(members):
            a = words[members[k]]
            b = words[members[k + 1]]
            # How far off may what follows stand and still be the same word? Directly after a script TeX
            # leaves half a point (\scriptspace) and the slant of the last script letter: up to 0.16 of the
            # type size after an M. The thin space of a formula, as after the comma in "(θ, φ)" or before
            # "dz", is 0.17 by itself and comes on top of that, so after a script 0.18 is still no space,
            # and after anything else 0.12 is the limit. A comma or a closing bracket never follows a space:
            # they may stand further off. (Not the full stop and the colon: the dots of ". . ." and the
            # sign ":=" are set with spaces.)
            # An operator, a root or a sum sign stays a word of its own; a plus that is itself raised
            # ("[VLL⁺10]") is no operator of the line
            raised_end = a.markup is not None and a.markup.endswith("}")
            apart = ((a.text[-1:] in _APART and not raised_end) or b.text[:1] in _APART or members[k] in closed
                     or a.ink or b.ink or abs(b.base - a.base) > 0.15 * a.size or b.size < 0.85 * a.size
                     or parts.get(members[k]) != parts.get(members[k + 1]))
            reach = 0.3 if b.text[:1] in ",;)]}" else 0.18 if raised_end else 0.12
            if a.markup is not None and not apart and -0.3 * a.size <= b.x0 - a.x1 <= reach * a.size:
                a.markup = a.markup + (b.markup if b.markup is not None else b.text)
                a.text = a.text + b.text
                a.x1 = max(a.x1, b.x1)
                a.y0 = min(a.y0, b.y0)
                a.y1 = max(a.y1, b.y1)
                if members[k + 1] in closed:
                    closed.add(members[k])      # the radicand ends with the part that was joined on
                words[members[k + 1]] = None
                del members[k + 1]
            else:
                k += 1
