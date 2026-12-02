"""Layout analysis: page furniture, columns, reading order, lines and blocks.

Reading order comes from recursive XY cuts with two safeguards against the classic
failures of that method:

1. A horizontal cut is dropped when the bands above and below it share the same column
   gutter and lie close together. Two columns whose paragraph gaps happen to line up are
   then still read column by column instead of row by row.
2. A vertical cut needs columns that look like running text (several rows of several
   words), or a gutter already seen in a tall region of the page or document. A formula
   with its number, or a table, is therefore not mistaken for two text columns.
"""
from __future__ import annotations

import math
import re

from .ir import Word, bbox_of
from .textnorm import (BIG_SIGNS, FUNCTION_NAMES, address_tilde, cjk_count, ends_sentence, join_lines, join_words,
                       math_ratio, norm_key, roman_to_int, tight_number, units_of)

ASCENT = 0.72     # share of the font size above the baseline that glyphs really fill
DESCENT = 0.22

CAPTION_RE = re.compile(
    r"^(?:(Fig(?:ure)?s?|FIG(?:URE)?|Table|TABLE|Tab|Scheme|SCHEME|Algorithm|ALGORITHM|Chart|Plate|Listing|Box|Extended Data Fig(?:ure)?|Supplementary Fig(?:ure)?|Supplementary Table)\.?\s*"
    r"(S?\d+[A-Za-z]?|[IVXLC]+)\s*(?:[.:|\u2014\u2013-]|$|\s)"
    r"|(图|表|圖|算法)\s*(\d+(?:[-.．]\d+)*|[一二三四五六七八九十]+)\s*[.:：、．]?\s*)")
MARKER_RE = re.compile(
    r"^(?:\[\d+\]|\(\d{1,3}\)|\d{1,3}\)|[\u2022\u25cf\u25aa\u25e6\u2023\u2043\u2219\u00b7\u25a0\u25a1\u2013\u2014*\u2217\u2020\u2021\u00a7\u00b6]\s|"
    r"\((?:[a-zA-Z]|[ivx]{2,4})\)\s|[a-zA-Z]\)\s|(?:Keywords?|Key words|Index Terms|KEYWORDS|关键词|关键字)\b)")
HARD_MARKER_RE = re.compile(
    r"^(?:[\u2022\u25cf\u25aa\u25e6\u2023\u2043\u2219\u00b7\u25a0\u25a1]\s|"
    r"(?:Keywords?|Key words|Index Terms|KEYWORDS|关键词|关键字)\b)")
# the item of a numbered list: "2. Train the model"; a sentence may also go on like this after "Fig." at a line end
NUMBERED_RE = re.compile(r"^\d{1,2}\.\s+[A-Z\u4e00-\u9fff(\"\u201c]")
ABBREV_END = re.compile(r"\b(?:Figs?|Secs?|Eqs?|Tabs?|Nos?|Refs?|Vol|Ch|Chap|pp?|vs|cf|al|Alg|Thm|Prop|Def|Lem|Cor|App)\.$",
                        re.I)
# an equation number; some journals print it after a stray copy of itself ("1(1)", 工程科学学报 cje-20260717)
EQNUM_RE = re.compile(r"^(?:\d{1,3}(?=[\(\uff08]\s*\d))?[\(\uff08\[]\s*(?:Eq\.?\s*)?([A-Z]?\d+(?:[.\-\u2013]\d+)*[a-z]?|[A-Z]\.\d+)\s*[\)\uff09\]]$")
# the number of an article with the page inside it, as journals without running page numbers print it: "050501-12"
ARTICLE_PAGE_RE = re.compile(r"^\s*(\d{4,8}\s*[-\u2013]\s*\d{1,3})\s*$")
PAGENUM_RE = re.compile(r"^[\-\u2013\u2014\s|·]*(?:page\s*|p\.\s*|第\s*)?(\d{1,4})(?:\s*(?:of|/|页\s*共)\s*\d{1,4})?\s*(?:页)?[\-\u2013\u2014\s|·]*$", re.I)


class Placeholder(Word):
    """A box that stands for a table or a figure while reading order is worked out."""

    __slots__ = ("ref",)

    def __init__(self, ref, x0, y0, x1, y1, page):
        Word.__init__(self, "", x0, y0, x1, y1, size=10.0, page=page, base=y1)
        self.ref = ref


class Line:
    __slots__ = ("words", "x0", "y0", "x1", "y1", "base", "size", "font", "bold", "italic", "mono",
                 "math", "text", "markup", "page", "segs", "leaf", "col_x0", "col_x1", "conf", "ref",
                 "stacked", "rows", "note", "cell")

    def __init__(self, words, page, gap):
        self.words = words
        self.page = page
        self.cell = False         # a line of one cell of a grid of author names and addresses
        self.stacked = False      # parts of a formula stand over each other and were written on one line
        self.rows = None          # the printed rows of such a line, as (text, box), from top to bottom
        self.note = ""            # what was written on one line: fractions, limits, roots
        self.x0, self.y0, self.x1, self.y1 = bbox_of(words)
        bases = sorted(w.base for w in words)
        self.base = bases[len(bases) // 2]
        weights = {}
        fonts = {}
        chars = bold = italic = mono = mathc = 0
        confs = []
        for w in words:
            n = max(1, len(w.text))
            key = round(w.size, 1)
            weights[key] = weights.get(key, 0) + n
            fonts[w.font] = fonts.get(w.font, 0) + n
            chars += n
            bold += n if w.bold else 0
            italic += n if w.italic else 0
            mono += n if w.mono else 0
            mathc += n if w.math else 0
            if w.conf >= 0:
                confs.append(w.conf)
        self.size = max(weights.items(), key=lambda kv: (kv[1], kv[0]))[0]
        self.font = max(fonts.items(), key=lambda kv: kv[1])[0]
        self.bold = bold >= 0.6 * chars
        self.italic = italic >= 0.6 * chars
        self.mono = mono >= 0.6 * chars
        self.math = mathc / float(chars)
        self.conf = (sum(confs) / len(confs)) if confs else -1.0
        self.text = join_words([w.text for w in words])
        self.markup = join_words([w.markup if w.markup is not None else w.text for w in words]) \
            if any(w.markup is not None for w in words) else None
        segs = [[words[0]]]
        for prev, cur in zip(words, words[1:]):
            if cur.x0 - prev.x1 >= gap:
                segs.append([cur])
            else:
                segs[-1].append(cur)
        self.segs = segs
        self.leaf = 0
        self.col_x0 = self.x0
        self.col_x1 = self.x1
        self.ref = None

    @property
    def width(self):
        return self.x1 - self.x0

    def seg_text(self, k):
        return join_words([w.text for w in self.segs[k]])


_URL_BREAK = re.compile(r"(?:https?://|ftp://|www\.)\S*[/._\-=&?%~]$")


class Block:
    """Consecutive lines that belong together, or a placeholder for a table or figure."""

    def __init__(self, lines, page):
        self.lines = lines
        self.page = page
        self.x0 = min(l.x0 for l in lines)
        self.y0 = min(l.y0 for l in lines)
        self.x1 = max(l.x1 for l in lines)
        self.y1 = max(l.y1 for l in lines)
        self.role = "paragraph"
        self.basis = ""
        self.id = ""
        self.order = 0
        self.column = 0
        self.section = None
        self.flags = {}
        self.ref = lines[0].ref if lines else None
        # an address in typewriter type that is broken at a line end goes on in typewriter type: its two
        # parts are one word ("https://gluebenchmark.com/" over "leaderboard")
        tight = {k for k in range(1, len(lines)) if lines[k - 1].words and lines[k].words
                 and getattr(lines[k - 1].words[-1], "mono", False) and getattr(lines[k].words[0], "mono", False)
                 and _URL_BREAK.search(lines[k - 1].words[-1].text)}
        self.text, self.hyphen_joins = join_lines([l.text for l in lines], tight)
        if any(l.markup is not None for l in lines):
            self.markup, _ = join_lines([l.markup if l.markup is not None else l.text for l in lines], tight)
        else:
            self.markup = None
        # the tilde of an address reads as it is typed; the sign that the file stores for it stays in the plain text
        typed = address_tilde(self.markup if self.markup is not None else self.text)
        if typed != (self.markup if self.markup is not None else self.text):
            self.markup = typed
        sizes = {}
        for l in lines:
            sizes[l.size] = sizes.get(l.size, 0) + len(l.text)
        self.size = max(sizes.items(), key=lambda kv: (kv[1], kv[0]))[0] if sizes else 0.0
        n = float(max(1, len(lines)))
        self.bold = sum(1 for l in lines if l.bold) / n >= 0.6
        self.italic = sum(1 for l in lines if l.italic) / n >= 0.6
        self.col_x0 = min(l.col_x0 for l in lines)
        self.col_x1 = max(l.col_x1 for l in lines)
        confs = [l.conf for l in lines if l.conf >= 0]
        self.conf = (sum(confs) / len(confs)) if confs else -1.0

    @property
    def bbox(self):
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def width(self):
        return self.x1 - self.x0


class Params:
    def __init__(self, body_size):
        self.S = body_size
        self.min_gap_x = max(0.75 * body_size, 6.0)
        self.min_gap_y = 0.45 * body_size
        self.seg_gap = max(1.6 * body_size, 14.0)   # a gap this wide splits a line into segments
        self.gutters = []                            # known column gutters as (x0, x1)
        self.front = None                            # (page, y): what stands above y on that page comes before the abstract
        self.cell_leaves = set()                     # leaves of the page in work that are cells of an author grid
        self.used = []                               # known gutters at which the page in work was cut


def body_size(pages):
    """The font size most of the text uses, weighted by characters."""
    hist = {}
    for pd in pages:
        for w in pd.words:
            key = round(w.size * 2) / 2.0
            hist[key] = hist.get(key, 0) + len(w.text)
    if not hist:
        return 10.0
    return max(hist.items(), key=lambda kv: kv[1])[0]


def _gaps(intervals, min_gap):
    """Gaps of at least min_gap between sorted, merged intervals."""
    if not intervals:
        return []
    intervals = sorted(intervals)
    gaps = []
    end = intervals[0][1]
    for a, b in intervals[1:]:
        if a - end >= min_gap:
            gaps.append((end, a))
        if b > end:
            end = b
    return gaps


def _core(w):
    if isinstance(w, Placeholder):
        return (w.y0, w.y1)
    if w.ink and w.text in BIG_SIGNS:
        return (w.y0, w.y1)       # a sum or integral sign fills its box: its limits touch it
    return (w.base - ASCENT * w.size, w.base + DESCENT * w.size)


def rows_of(words, absorb=False):
    """Words grouped into rows by baseline, each row sorted from left to right.

    With absorb=True a few small words that hang just above or below a row, next to one of
    its words (an index under a root sign, a stacked script), join that row instead of
    forming a line of their own.
    """
    items = sorted(words, key=lambda w: (w.base, w.x0))
    rows = []
    cur = []
    ref = None
    for w in items:
        if cur and w.base - ref <= 0.45 * max(w.size, cur[0].size):
            cur.append(w)
        else:
            if cur:
                rows.append(sorted(cur, key=lambda v: v.x0))
            cur = [w]
            ref = w.base
    if cur:
        rows.append(sorted(cur, key=lambda v: v.x0))
    if absorb and len(rows) > 1:
        rows = _absorb_small_rows(rows)
    return rows


def _absorb_small_rows(rows):
    def band(row):
        return (min(w.base - ASCENT * w.size for w in row), max(w.base + DESCENT * w.size for w in row))

    def main_size(row):
        sizes = sorted(w.size for w in row)
        return sizes[len(sizes) // 2]

    target = list(range(len(rows)))
    for i, r in enumerate(rows):
        if units_of(r) > 4:
            continue
        rsize = max(w.size for w in r)
        r0, r1 = band(r)
        rx0, rx1 = r[0].x0, r[-1].x1
        best = None
        for j in (i - 1, i + 1):
            if j < 0 or j >= len(rows) or len(rows[j]) <= len(r):
                continue
            nb = rows[j]
            nsize = main_size(nb)
            if rsize > 0.85 * nsize:
                continue
            n0, n1 = band(nb)
            overlap = min(r1, n1) - max(r0, n0)
            if overlap < 0.3 * (r1 - r0):
                continue
            if any(-0.5 * nsize <= rx0 - w.x1 <= 1.5 * nsize or -0.5 * nsize <= w.x0 - rx1 <= 1.5 * nsize
                   or (w.x0 <= rx1 and rx0 <= w.x1) for w in nb):
                if best is None or overlap > best[0]:
                    best = (overlap, j)
        if best is not None:
            target[i] = best[1]
    out = []
    index = {}
    for i, r in enumerate(rows):
        if target[i] == i:
            index[i] = len(out)
            out.append(list(r))
    for i, r in enumerate(rows):
        if target[i] != i and target[i] in index:
            out[index[target[i]]].extend(r)
        elif target[i] != i:
            out.append(list(r))
    for row in out:
        row.sort(key=lambda w: w.x0)
    out.sort(key=lambda row: sorted(w.base for w in row)[len(row) // 2])
    return out


def _texty(words, P):
    """True when a strip of words looks like running text rather than table cells."""
    real = [w for w in words if not isinstance(w, Placeholder)]
    if units_of(real) < 6:
        return False
    rows = rows_of(real)
    if len(rows) < 3:
        return False
    sizes = sorted(w.size for w in real)
    if sizes[len(sizes) // 2] < 0.7 * P.S:
        return False        # type far below the body size: labels inside a graphic, not text columns
    counts = sorted(units_of(r) for r in rows)
    widths = sorted(r[-1].x1 - r[0].x0 for r in rows)
    mid_width = widths[len(widths) // 2]
    if not ((counts[len(counts) // 2] >= 3 and mid_width >= 5 * P.S) or mid_width >= 8 * P.S):
        return False
    # the lines of a column start at its left edge, or at the indent of a paragraph or of a list entry.
    # Centred lines, each starting somewhere else, are the cells of a grid of author names, not a column
    starts = {}
    for r in rows:
        key = round(r[0].x0 / 2.0)
        starts[key] = starts.get(key, 0) + 1
    best = sorted(starts.values(), reverse=True)
    return sum(best[:2]) >= 0.6 * len(rows)


def _side_ok(words):
    """One side of a known gutter in a short region: two rows, or one row of several words.

    A lone equation number or a single table cell does not make a column.
    """
    real = [w for w in words if not isinstance(w, Placeholder)]
    if len(real) != len(words):
        return bool(words)
    return units_of(real) >= 4 or len(rows_of(real)) >= 2


def _line_each_side(band, gap, P):
    """True when a band holds text on both sides of a gap: three words or more on each side in its
    widest row, as a line of a column has, and not the cells of a table row or a number at the margin."""
    real = [w for w in band if not isinstance(w, Placeholder)]
    if len(real) != len(band):
        return False
    mid = (gap[0] + gap[1]) / 2.0
    for row in rows_of(real):
        left = [w for w in row if w.cx < mid]
        right = [w for w in row if w.cx >= mid]
        if left and right and units_of(left) >= 3 and units_of(right) >= 3 \
                and left[-1].x1 - left[0].x0 >= 6.0 * P.S and right[-1].x1 - right[0].x0 >= 6.0 * P.S:
            return True
    return False


def _known_gutter(gap, P):
    """True when a gap lies where the document has a gutter between two columns.

    The gap covers the better part of the gutter: a line may reach a little way into it. A wide formula that
    runs across both columns leaves gaps of its own, and one of them may graze the gutter at its edge: that
    is no gutter of the formula, which is neither read in two halves nor joined to the columns over it."""
    for g0, g1 in P.gutters:
        if min(gap[1], g1) - max(gap[0], g0) >= max(0.4 * P.min_gap_x, 0.45 * (g1 - g0)):
            return True
    return False


def _beside_gutters(gap, P):
    """True when a gap lies wholly beside every known gutter of the document: it is no gutter of the columns."""
    return bool(P.gutters) and all(gap[1] <= g0 or gap[0] >= g1 for g0, g1 in P.gutters)


def _column_tail(band, above, gut_above, P):
    """True when a band of one or two rows stands wholly on one side of the column gutter of the band above it, at
    the spacing of the lines of a column: the last lines of the longer column, or a line beside a blank row of
    the other one. Read as its own band, it came after the other column (北京化工大学学报, buct-16450, page 6:
    the last line of the left column of the reference list was read after the top of the right one)."""
    real = [w for w in band if not isinstance(w, Placeholder)]
    if len(real) != len(band) or len(rows_of(real)) > 2:
        return False
    if min(_core(w)[0] for w in band) - max(_core(w)[1] for w in above) > 0.8 * P.S:
        return False
    for g0, g1 in gut_above:
        if _known_gutter((g0, g1), P) and (all(w.x1 <= g0 + 1.0 for w in band) or all(w.x0 >= g1 - 1.0 for w in band)):
            return True
    return False


def _split_x(items, gaps):
    cuts = [(a + b) / 2.0 for a, b in gaps]
    strips = [[] for _ in range(len(cuts) + 1)]
    for w in items:
        k = 0
        cx = w.cx
        while k < len(cuts) and cx > cuts[k]:
            k += 1
        strips[k].append(w)
    return strips


def _split_y(items, gaps):
    cuts = [(a + b) / 2.0 for a, b in gaps]
    bands = [[] for _ in range(len(cuts) + 1)]
    for w in items:
        a, b = _core(w)
        cy = (a + b) / 2.0
        k = 0
        while k < len(cuts) and cy > cuts[k]:
            k += 1
        bands[k].append(w)
    return [b for b in bands if b]


def _band_gutters(band, P):
    return _gaps([(w.x0, w.x1) for w in band], P.min_gap_x)


def _tolerant_split(items, P):
    """Split a tall region at a gutter that a few over-long lines cross.

    One line that runs into the neighbouring column (a long URL, a wide formula) closes the
    white gap for the whole region. Here the gap may be crossed by a small share of the rows;
    a crossing row goes, whole, to the side where it starts. Returns (left, right, gap) or None.
    """
    real = [w for w in items if not isinstance(w, Placeholder)]
    rows = rows_of(real)
    n = len(rows)
    if n < 8:
        return None
    x0 = min(w.x0 for w in items)
    x1 = max(w.x1 for w in items)
    width = int(x1 - x0) + 2
    cover = [0] * width
    spans = []
    for row in rows:
        runs = [[row[0].x0, row[0].x1]]
        for a, b in zip(row, row[1:]):
            if b.x0 - a.x1 < P.min_gap_x:
                runs[-1][1] = max(runs[-1][1], b.x1)
            else:
                runs.append([b.x0, b.x1])
        spans.append(runs)
        for a, b in runs:
            for k in range(max(0, int(a - x0)), min(width, int(b - x0) + 1)):
                cover[k] += 1
    allow = max(1, int(0.06 * n))
    best = None
    start = None
    for k in range(width + 1):
        free = k < width and cover[k] <= allow
        if free and start is None:
            start = k
        elif not free and start is not None:
            if start > 2 and k < width - 2 and k - start >= P.min_gap_x:
                mid = (start + k) / 2.0
                score = (k - start) - 0.02 * abs(mid - width / 2.0)
                if best is None or score > best[0]:
                    best = (score, x0 + start, x0 + k)
            start = None
    if best is None:
        return None
    g0, g1 = best[1], best[2]
    cut = (g0 + g1) / 2.0
    left, right = [], []
    for row, runs in zip(rows, spans):
        for w in row:
            run = next(r for r in runs if r[0] - 0.01 <= w.x0 and w.x1 <= r[1] + 0.01)
            if run[0] < cut < run[1]:
                left.append(w)          # a line that crosses the gutter stays whole, on its starting side
            elif w.cx < cut:
                left.append(w)
            else:
                right.append(w)
    for w in items:
        if isinstance(w, Placeholder):
            (left if w.cx < cut else right).append(w)
    if not left or not right:
        return None
    return left, right, (g0, g1)


def _heads_columns(row, below, P):
    """True when a short band stands over the columns of the band under it, one part over each column.

    "ABSTRACT" over the left column and "CCS CONCEPTS" over the right one are a row of their own,
    and the gap between them also fits the grid of author names above. They belong to the columns
    below: each is read with its column, not as one line across the page. The part on the right
    starts where the right column starts; an equation number at the right margin does not.
    """
    real = [w for w in row if not isinstance(w, Placeholder)]
    if len(real) != len(row) or len(real) < 2 or len(rows_of(real)) > 2:
        return False
    top = min(_core(w)[0] for w in below)
    bottom = max(_core(w)[1] for w in real)
    if not 0 <= top - bottom <= 2.4 * P.S:
        return False
    right_edge = max(w.x1 for w in below)
    for g0, g1 in _band_gutters(below, P):
        if not _known_gutter((g0, g1), P):
            continue
        left = [w for w in real if w.x1 <= g0 + 1.0]
        right = [w for w in real if w.x0 >= g1 - 2.0]
        if not left or not right or len(left) + len(right) != len(real):
            continue
        # headings are short. A line of the text fills its column: a row whose left part runs up to the
        # gutter, or whose right part runs up to the edge of the column, is a row of the two columns
        # themselves (where the lines stand far apart, every row of text is a band of its own)
        if max(w.x1 for w in left) >= g0 - 1.0 * P.S or max(w.x1 for w in right) >= right_edge - 1.0 * P.S:
            continue
        start = min(w.x0 for w in right)
        text = join_words([w.text for w in sorted(right, key=lambda w: w.x0)])
        if abs(start - g1) <= 2.0 and not EQNUM_RE.match(text):
            return True
    return False


def _in_front(items, P):
    """True for words that stand before the abstract on the first page: title, names, addresses."""
    if not P.front or not items:
        return False
    page, limit = P.front
    return items[0].page == page and max(w.y1 for w in items) <= limit


def _fit_axes(row, axes, tol):
    """Cut the words of one row into runs, one for each axis in order, so that every run is centred on
    its axis within tol; a cell may have no words in this row. Returns the runs, or None when no cut fits."""
    n, m = len(row), len(axes)
    inf = float("inf")
    best = [[inf] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for j in range(1, m + 1):
        for i in range(n + 1):
            if best[i][j - 1] + 2.0 * tol < best[i][j]:
                best[i][j], back[i][j] = best[i][j - 1] + 2.0 * tol, i      # nothing in this cell: the last choice
            for k in range(i):
                if best[k][j - 1] == inf:
                    continue
                # the line of a cell does not reach the middle of the cell beside it: three addresses in a
                # row, taken together, are centred on the middle one as well
                if (j >= 2 and row[k].x0 <= axes[j - 2]) or (j < m and row[i - 1].x1 >= axes[j]):
                    continue
                err = abs((row[k].x0 + row[i - 1].x1) / 2.0 - axes[j - 1])
                if err <= tol and best[k][j - 1] + err < best[i][j]:
                    best[i][j], back[i][j] = best[k][j - 1] + err, k
    if best[n][m] == inf:
        return None
    runs = []
    i = n
    for j in range(m, 0, -1):
        k = back[i][j]
        runs.append(row[k:i])
        i = k
    return runs[::-1]


def _centred_grid(items, P):
    """The cells of a row of author names with their addresses centred under them, or None.

    The names of the top line stand well apart; each gives the axis of a cell. Every line under
    them is cut into runs centred on those axes. The widest lines of neighbouring cells (two long
    e-mail addresses) may nearly touch, so white space alone does not show the cells.
    """
    real = [w for w in items if not isinstance(w, Placeholder)]
    if len(real) != len(items) or len(real) < 4:
        return None
    rows = rows_of(real)
    if not 2 <= len(rows) <= 8:
        return None
    top = rows[0]
    runs = [[top[0]]]
    for a, b in zip(top, top[1:]):
        if b.x0 - a.x1 >= 1.2 * max(a.size, b.size):
            runs.append([b])
        else:
            runs[-1].append(b)
    if not 2 <= len(runs) <= 8 or any(len(r) > 6 for r in runs):
        return None
    axes = [(r[0].x0 + r[-1].x1) / 2.0 for r in runs]
    cells = [list(r) for r in runs]
    shared = 0
    for row in rows[1:]:
        parts = _fit_axes(row, axes, 0.6 * P.S)
        if parts is None:
            return None
        shared += 1 if sum(1 for p in parts if p) >= 2 else 0
        for cell, part in zip(cells, parts):
            cell.extend(part)
    return cells if shared else None


def _cut(items, P, depth, col, found, out):
    """Append the leaves of `items` to `out` in reading order. A leaf is (words, column box)."""
    if len(items) < 2 or depth > 24:
        out.append((items, col))
        return
    x0, y0, x1, y1 = bbox_of(items)
    height = y1 - y0
    tall = height >= 4.0 * 1.2 * P.S

    if _in_front(items, P):
        # a row of author names with their addresses: each cell is read by itself, one after the other,
        # so that every name is followed by its own address. Its gaps are not column gutters of the page
        grid = _centred_grid(items, P)
        if grid:
            for cell in grid:
                cx0, _, cx1, _ = bbox_of(cell)
                P.cell_leaves.add(len(out))
                out.append((cell, (cx0, cx1)))
            return

    vgaps = _gaps([(w.x0, w.x1) for w in items], P.min_gap_x)
    if vgaps:
        strips = _split_x(items, vgaps)
        keep = []
        for k, gap in enumerate(vgaps):
            left, right = strips[k], strips[k + 1]
            ok = False
            if tall and _texty(left, P) and _texty(right, P):
                ok = True
                found.append(gap)
            elif _known_gutter(gap, P) and _side_ok(left) and _side_ok(right):
                ok = True
                if tall:
                    P.used.append(gap)      # a column gutter of this page, though found on another
            keep.append(ok)
        if any(keep):
            merged = [list(strips[0])]
            for k, ok in enumerate(keep):
                if ok:
                    merged.append(list(strips[k + 1]))
                else:
                    merged[-1].extend(strips[k + 1])
            for strip in merged:
                sx0, _, sx1, _ = bbox_of(strip)
                _cut(strip, P, depth + 1, (sx0, sx1), found, out)
            return

    hgaps = _gaps([_core(w) for w in items], P.min_gap_y)
    if hgaps:
        bands = _split_y(items, hgaps)
        if len(bands) > 1:
            merged = [bands[0]]
            gut_prev = _band_gutters(bands[0], P)
            for k in range(1, len(bands)):
                band = bands[k]
                gut = _band_gutters(band, P)
                top = min(_core(w)[0] for w in band)
                bottom_prev = max(_core(w)[1] for w in merged[-1])
                close = top - bottom_prev <= 2.4 * P.S
                shared = False
                if k + 1 < len(bands) and _heads_columns(band, bands[k + 1], P):
                    close = False       # a row of headings over the columns below: it is read with them
                if (_in_front(band, P) and _centred_grid(band, P)) or \
                        (_in_front(merged[-1], P) and _centred_grid(merged[-1], P)):
                    close = False       # a row of author cells is read cell by cell, then the row under it
                if close and gut and gut_prev:
                    for a in gut:
                        for b in gut_prev:
                            if min(a[1], b[1]) - max(a[0], b[0]) >= 0.5 * P.min_gap_x:
                                # a row across the page with a gap of its own ("CLC number: O211.6", then "DOI:")
                                # over a band split at the gutter: the gaps meet, but only one is the gutter
                                if (_known_gutter(a, P) and _beside_gutters(b, P)) or \
                                        (_known_gutter(b, P) and _beside_gutters(a, P)):
                                    continue
                                both = (_known_gutter(a, P) or
                                        (len(rows_of(band)) + len(rows_of(merged[-1])) >= 4
                                         and len(gut) <= 2 and len(gut_prev) <= 2))
                                # Where the lines of a page stand far apart, every row of two columns is a
                                # band of its own, and no band ever has four rows. Two rows whose only gap is
                                # the same wide one, with a line of text on each side, belong together: they
                                # are then looked at as one region, in which the columns show
                                if not both and len(gut) == 1 and len(gut_prev) == 1 \
                                        and min(a[1], b[1]) - max(a[0], b[0]) >= 1.2 * P.S \
                                        and _line_each_side(band, a, P) and _line_each_side(merged[-1], b, P):
                                    both = True
                                if both:
                                    shared = True
                if not shared and _column_tail(band, merged[-1], gut_prev, P):
                    shared = True
                if shared:
                    merged[-1] = merged[-1] + band
                    gut_prev = _band_gutters(merged[-1], P)
                else:
                    merged.append(band)
                    gut_prev = gut
            if len(merged) > 1:
                for band in merged:
                    _cut(band, P, depth + 1, col, found, out)
                return

    # no clean cut either way: a tall region may still be two columns that a few
    # over-long lines bridge
    if tall and not vgaps:
        split = _tolerant_split(items, P)
        if split is not None:
            left, right, gap = split
            if _texty(left, P) and _texty(right, P):
                found.append(gap)
                for strip in (left, right):
                    sx0 = min(w.x0 for w in strip)
                    sx1 = max(w.x1 for w in strip)
                    if strip is left:
                        sx1 = min(sx1, gap[0])      # the column edge, not the end of the over-long line
                    _cut(strip, P, depth + 1, (sx0, sx1), found, out)
                return
    out.append((items, col))


def reading_leaves(words, P):
    """Leaves of the page in reading order, and the column gutters found in tall regions."""
    if not words:
        return [], []
    x0, y0, x1, y1 = bbox_of(words)
    found = []
    first = []
    P.cell_leaves = set()
    P.used = []
    _cut(list(words), P, 0, (x0, x1), found, first)
    if found:
        saved = P.gutters
        P.gutters = saved + found
        out = []
        P.cell_leaves = set()
        _cut(list(words), P, 0, (x0, x1), [], out)
        P.gutters = saved
        return out, found
    return first, found


def lines_of_leaf(leaf_words, col, page, P, leaf_no):
    """Lines of one leaf from top to bottom; placeholders become lines of their own."""
    place = [w for w in leaf_words if isinstance(w, Placeholder)]
    real = [w for w in leaf_words if not isinstance(w, Placeholder)]
    lines = []
    for row in rows_of(real, absorb=True):
        ln = Line(row, page, P.seg_gap)
        ln.leaf = leaf_no
        ln.cell = leaf_no in P.cell_leaves
        ln.col_x0, ln.col_x1 = col
        lines.append(ln)
    for ph in place:
        ln = Line([ph], page, P.seg_gap)
        ln.leaf = leaf_no
        ln.col_x0, ln.col_x1 = col
        ln.ref = ph.ref
        lines.append(ln)
    lines.sort(key=lambda l: (l.base if l.ref is None else l.y0, l.x0))
    return lines


def refine_columns(lines):
    """Set the column edges of the lines of a page to where most lines of their column begin and end.

    The box around a column is wider than the column when one line runs over the margin (a wide
    formula, a long address). Measured against that box every other line looks indented, and an
    equation number at the true edge looks as if it stood inside the line.
    """
    groups = {}
    for l in lines:
        if l.ref is None:
            groups.setdefault((round(l.col_x0, 1), round(l.col_x1, 1)), []).append(l)

    def common(values):
        counts = {}
        for v in values:
            counts[round(v)] = counts.get(round(v), 0) + 1
        value, n = max(counts.items(), key=lambda kv: kv[1])
        return value if n >= max(3, 0.25 * len(values)) else None

    for members in groups.values():
        full = [l for l in members if units_of(l.words) >= 3]
        if len(full) < 4:
            continue
        left = common([l.x0 for l in full])
        right = common([l.x1 for l in full])
        for l in members:
            if left is not None:
                l.col_x0 = float(left)
            if right is not None:
                l.col_x1 = float(right)


def tail_number(line):
    """The words of an equation number at the end of a line, or [].

    The number stands apart at the right, or, beside a formula as wide as the column, directly
    after it with its right edge on the edge of the column. The second form is also how a
    sentence ends that cites "(3)": callers use it only for lines they know to hold a formula.
    """
    if line.ref is not None or not line.words:
        return []
    if len(line.segs) >= 2 and EQNUM_RE.match(line.seg_text(len(line.segs) - 1)):
        return list(line.segs[-1])
    last = max(line.words, key=lambda w: w.x1)
    if len(line.words) >= 3 and EQNUM_RE.match(last.text) and last.x1 >= line.col_x1 - 2.0:
        # a full-width bracket carries its own blank half, so "（13）" set close after a formula as wide
        # as the column still stands apart (buct-16450). A line whose parts stand over each other is a formula,
        # and its number may touch the end of a fraction bar as wide as the column (hgxb-44578, (20))
        need = 0.0 if last.text[:1] == "\uff08" or line.stacked else 0.4 * last.size
        if last.x0 - max(w.x1 for w in line.words if w is not last) >= need:
            return [last]
    # the number set against the end of the formula in one word, in full-width brackets: "C（1）", "}（8）"
    # (北京化工大学学报, buct-16470). Brackets of the keyboard stay: "g(2)" at a line end is a function
    m = _GLUED_NUMBER.match(last.text)
    if m and len(line.words) >= 2 and last.x1 >= line.col_x1 - 2.0:
        x0 = last.x1 - (last.x1 - last.x0) * len(m.group(2)) / float(len(last.text))
        return [Word(m.group(2), x0, last.y0, last.x1, last.y1, size=last.size, page=last.page, base=last.base)]
    return []


_GLUED_NUMBER = re.compile(r"^(.*\S)(\uff08\s*\d{1,3}[a-z]?\s*\uff09)$")


def line_like(words, like, P):
    """A line made of words, in the column and leaf of the line `like`."""
    ln = Line(words, like.page, P.seg_gap)
    ln.leaf = like.leaf
    ln.col_x0, ln.col_x1 = like.col_x0, like.col_x1
    return ln


def _marker_kind(text):
    """'hard' for a bullet or a keyword label, 'soft' for a number, letter or caption label,
    'numbered' for "2. Text".

    A soft marker starts a block only when the line before it has ended: a line that
    merely begins with a citation such as "[16], which" stays inside its paragraph. A
    number with a period needs more: the line before must not end with "Fig." or "Eq.".
    """
    if HARD_MARKER_RE.match(text):
        return "hard"
    if _CITATION_START.match(text):
        return None             # "[10], we have also found": a sentence goes on with a citation
    if MARKER_RE.match(text) or CAPTION_RE.match(text):
        return "soft"
    if NUMBERED_RE.match(text):
        return "numbered"
    return None


# a line that goes on with a citation or with the number of an equation: "[10], we have", "[3] shows",
# "(4), which"; a year in parentheses, "(2018), we do not", is no marker in the first place
_CITATION_START = re.compile(r"^(?:\[\d+(?:\s*[,\u2013-]\s*\d+)*\]\s*(?:[,.;:)]|[a-z])|\(\d+[a-z]?\)\s*[,.;:)])")


def numbered_item(text, before):
    """True when text starts the item of a numbered list; before is the text that precedes it, or ''.

    "2. The results" also continues a sentence that broke after "in Fig." or after "Table"."""
    if not NUMBERED_RE.match(text):
        return False
    before = before.rstrip()
    return not before or (ends_sentence(before) and not ABBREV_END.search(before))


def is_display(line, P):
    """A line set apart from the text: indented on both sides, or ending in an equation number."""
    if line.ref is not None:
        return False
    if len(line.segs) >= 2 and EQNUM_RE.match(line.seg_text(len(line.segs) - 1)):
        return True
    left = line.x0 - line.col_x0
    right = line.col_x1 - line.x1
    return left >= 1.2 * line.size and right >= 1.2 * line.size


PROSE_WORD = re.compile(r"^[A-Za-z][a-z]{2,}[,.;:]?$")
_RELATION = re.compile(r"[=\u2264\u2265\u2248\u2261\u223c\u225c\u2190\u2192\u2208\u221d]")
# words with which a displayed formula may begin, and which may stand inside one
LINK_WORDS = {"where", "with", "and", "for", "subject", "such", "while", "when", "then", "let", "otherwise", "all"}


_BRACKET_ROW = set("{}[]()|\u2016\u27e8\u27e9\u23a1\u23a2\u23a3\u23a4\u23a5\u23a6\u23a7\u23a8\u23a9\u23ab\u23ac\u23ad\u23aa"
                   "\u239b\u239c\u239d\u239e\u239f\u23a0")


def formula_line(line):
    """True for a line that holds a formula and no prose: a formula may be as wide as its column."""
    if line.ref is not None:
        return False
    # Chinese has no words that a pattern of letters would know as prose: six characters of it are a
    # sentence, not the label of a formula ("金阴极:" before a reaction is three)
    if sum(cjk_count(w.text) for w in line.words) >= 6:
        # the cases of a formula may carry short labels in parentheses, "(电解质域)", "(阳极催化层)" (hgxb-44591,
        # (21)): in a line whose parts stand over each other they are no prose
        bare = re.sub("[(\uff08][^()\uff08\uff09]{1,12}[)\uff09]", "", line.text)
        if not line.stacked or cjk_count(bare) >= 6:
            return False
    if line.text.lstrip().startswith(("\u5f0f\u4e2d", "\u5176\u4e2d")):
        return False                # "式中，0 ≤ α ≤ 1/2 ，L1 > 0" names the symbols: prose (buct-16450, (4))
    # the row of tall brackets over the terms of a formula, with the exponent of a bracket: "{ }", "[ ( )2 ]",
    # "{( )}m" (cje-2026.04.04.001). A number in brackets alone, "(1)", is no such row
    signs = line.text.replace(" ", "")
    rest = [ch for ch in signs if ch not in _BRACKET_ROW]
    if signs and (not rest or (len(rest) <= 2 and len(signs) - len(rest) >= 3 and all(ch.isalnum() for ch in rest))) \
            and not EQNUM_RE.match(signs):
        return True
    links = 0
    for w in line.words:
        if w.math or w.markup is not None or not PROSE_WORD.match(w.text):
            continue
        word = w.text.rstrip(",.;:").lower()
        if word in FUNCTION_NAMES:
            continue
        if word not in LINK_WORDS:
            return False            # a word of prose
        links += 1                  # "where", "and": a formula may hold a few of them
    if links > 3:
        return False
    # mathematical type, or symbols; or nothing but letters, digits and a sign of relation: "E = βE + (1 − β)AE,"
    return (bool(line.stacked) or line.math >= 0.4 or math_ratio(line.text) >= 0.2
            or (len(line.words) >= 3 and _RELATION.search(line.text) is not None))


def _numbered_display(line):
    """True for a line that ends, after a gap, with an equation number."""
    return (line.ref is None and len(line.segs) >= 2
            and EQNUM_RE.match(line.seg_text(len(line.segs) - 1)) is not None)


def _apart(line, P):
    """A line of a displayed formula: set apart from the text, or made of mathematics alone."""
    return is_display(line, P) or formula_line(line)


def _chinese_text_line(line):
    """A line of Chinese prose: six characters or more of Chinese, which formula_line takes for a sentence, or the
    line after a formula that explains its symbols ("式中，0 ≤ α ≤ 1/2，L_1 > 0")."""
    if line.ref is not None:
        return False
    return sum(cjk_count(w.text) for w in line.words) >= 6 or line.text.lstrip().startswith(("式中", "其中"))


def _set_formula(line, P):
    """A formula set on a line of its own: indented on both sides, indented on the left, with its number at the
    margin, or without one Chinese character (where every line of the page is a leaf of its own, the edges of
    the leaf are those of the line, and an indent does not show)."""
    if not formula_line(line) or line.text.lstrip().startswith(("式中", "其中")):
        return False
    return (is_display(line, P) or bool(tail_number(line)) or line.x0 - line.col_x0 >= 1.2 * line.size
            or sum(cjk_count(w.text) for w in line.words) == 0)


def _lone_number(line):
    """A line that holds nothing but an equation number at the right edge of its column."""
    return (EQNUM_RE.match(line.text.strip()) is not None and line.x1 >= line.col_x1 - 2.0
            and line.x0 - line.col_x0 >= 0.5 * (line.col_x1 - line.col_x0))


_SUBHEADING = re.compile(r"^\d{1,2}(?:\.\d{1,2}){1,4}\.?\s+[A-Z\u4e00-\u9fff]")


def _numbered_heading_line(p, c, right_edge):
    """True when line p is a heading with a number of several parts ("3.1.1 Anchors") and line c is the
    text under it: p is short, c is not such a heading, and the type changes between them (italic to
    upright) or p ends well before the edge of the column."""
    if not _SUBHEADING.match(tight_number(p.text)) or _SUBHEADING.match(tight_number(c.text)) or units_of(p.words) > 12:
        return False
    if ends_sentence(p.text) or p.x1 > right_edge - 2.0 * p.size:
        return False
    return p.italic != c.italic or p.bold != c.bold or p.x1 < right_edge - 0.3 * (right_edge - p.x0)


_HEAD_NUMBER = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+[A-Z\u4e00-\u9fff]")


def _first_subheading(p, c):
    """True when two lines are two headings: the number of c is that of p with ".1" added."""
    a, b = _HEAD_NUMBER.match(tight_number(p.text)), _HEAD_NUMBER.match(tight_number(c.text))
    return bool(a and b) and b.group(1) == a.group(1) + ".1" and units_of(p.words) <= 12 and not ends_sentence(p.text)


_ITEM_NUMBER = re.compile(r"^(\d{1,2})\.\s+\S")
# markers in parentheses, with the number each stands for: (2), 2), (b), b), (ii)
_ITEM_MARKS = (
    (re.compile(r"^\(?(\d{1,2})\)\s+\S"), int),
    (re.compile(r"^\(?([a-z])\)\s+\S"), ord),
    (re.compile(r"^\(([ivx]{1,4})\)\s+\S"), lambda s: roman_to_int(s) or 0),
)
_RAISED_START = re.compile(r"^\^\{[^}]{1,3}\}")


def _raised_start(line):
    """True when a line begins with a raised mark: the number or sign of a footnote. In running text a
    raised mark follows a word, so it does not begin a line."""
    return line.markup is not None and _RAISED_START.match(line.markup) is not None


def _next_item(open_lines, p, c):
    """True when line c starts the item after the one that the open block holds: "2. http://..." after
    a block that began with "1. ...". The number runs on, the line starts where the first line of that
    item started, and the line before it has ended or stands elsewhere (an indented first line)."""
    first = open_lines[0]
    if first.ref is not None or abs(c.x0 - first.x0) > 1.0 or first.bold != c.bold:
        return False
    a, b = _ITEM_NUMBER.match(first.text), _ITEM_NUMBER.match(c.text)
    if a and b and int(b.group(1)) == int(a.group(1)) + 1:
        return p is first or ends_sentence(p.text) or abs(p.x0 - c.x0) > 0.5 * c.size
    # "(2) ...; and" followed by "(3) ...": the items of a list inside a sentence end with a semicolon, a comma
    # or "and", not with a full stop
    for pattern, number in _ITEM_MARKS:
        a, b = pattern.match(first.text), pattern.match(c.text)
        if a and b and number(b.group(1)) == number(a.group(1)) + 1:
            end = p.text.rstrip()
            return (p is first or ends_sentence(end) or end[-1:] in ";," or end.endswith((" and", " or"))
                    or abs(p.x0 - c.x0) > 0.5 * c.size)
    return False


def group_blocks(lines, P):
    """Group the ordered lines of one page into blocks."""
    if not lines:
        return []
    # typical pitch per font size, from neighbouring lines in the same column
    pitches = {}
    for p, c in zip(lines, lines[1:]):
        if p.ref is None and c.ref is None and abs(p.size - c.size) <= 0.3:
            dy = c.base - p.base
            overlap = min(p.x1, c.x1) - max(p.x0, c.x0)
            if 0.8 * c.size <= dy <= 2.6 * c.size and overlap > 0:
                pitches.setdefault(round(c.size), []).append(dy)
    pitch_of = {}
    for k, vals in pitches.items():
        vals.sort()
        # the lower quartile: most gaps are the plain line pitch, the larger ones are paragraph breaks
        pitch_of[k] = vals[len(vals) // 4]

    # column edges per leaf, for indent and short-line tests
    edges = {}
    for l in lines:
        if l.ref is None:
            e = edges.setdefault(l.leaf, [l.x0, l.x1, 0, 0])
            e[0] = min(e[0], l.x0)
            e[1] = max(e[1], l.x1)
    # Indent style per leaf. Both styles mix flush and indented lines; what differs is where an
    # item ends: with a hanging indent (reference lists) the short last line is an indented one
    # and the next item starts flush left, with a first-line indent the short last line is flush
    # left and the next paragraph starts indented.
    for p, c in zip(lines, lines[1:]):
        if p.ref is not None or c.ref is not None or p.leaf != c.leaf:
            continue
        e = edges[c.leaf]
        p_ind = p.x0 - e[0] >= 0.8 * p.size
        c_ind = c.x0 - e[0] >= 0.8 * c.size
        p_short = p.x1 < e[1] - 2.0 * p.size
        if p_ind and not c_ind and (p_short or _marker_kind(c.text) is not None):
            e[2] += 1       # evidence for a hanging indent
        elif c_ind and not p_ind and p_short:
            e[3] += 1       # evidence for a first-line indent
    # The entries of a reference list may be set apart by white space; then each entry is a leaf of its own
    # and holds no evidence of its style. Such a leaf takes the style of the leaves that start at the same
    # left edge: where the entries of three lines and more read "flush, indented, indented", an entry of two
    # lines ("Z. Chen and L. Zhao. 2018." over an indented "Quora question pairs.") is hanging as well.
    by_leaf = {}
    for l in lines:
        if l.ref is None:
            by_leaf.setdefault(l.leaf, []).append(l)
    votes = {}
    for leaf, ls in by_leaf.items():
        if len(ls) < 3:
            continue
        left = edges[leaf][0]
        ind = [l.x0 - left >= 0.8 * l.size for l in ls]
        vote = votes.setdefault(round(left), [0, 0])
        if not ind[0] and all(ind[1:]):
            vote[0] += 1
        elif ind[0] and not any(ind[1:]):
            vote[1] += 1
    for leaf, ls in by_leaf.items():
        e = edges[leaf]
        vote = votes.get(round(e[0]))
        # the leaf itself reads "flush, then indented": two lines, or more lines set with a ragged right edge,
        # whose short second line would otherwise pass for a displayed one
        own = len(ls) >= 2 and ls[0].x0 - e[0] < 0.3 * ls[0].size and all(l.x0 - e[0] >= 0.8 * l.size for l in ls[1:])
        if own and e[2] == 0 and vote and vote[0] >= 2 and vote[0] > vote[1]:
            e[2] = e[3] + 1

    groups = [[lines[0]]]
    n = len(lines)
    for i in range(1, n):
        p, c = lines[i - 1], lines[i]
        brk = False
        if p.ref is not None or c.ref is not None:
            brk = True
        else:
            dy = c.base - p.base
            pitch = pitch_of.get(round(c.size), 1.25 * c.size)
            overlap = min(p.x1, c.x1) - max(p.x0, c.x0)
            left, right, n_ind, n_left = edges[c.leaf]
            p_ind = p.x0 - edges[p.leaf][0]
            c_ind = c.x0 - left
            hanging = n_ind > n_left and c.leaf == p.leaf
            far = dy > 1.35 * pitch
            if far and (p.stacked or c.stacked) and dy <= 2.6 * pitch and c.y0 - p.y1 <= 0.1 * c.size:
                # a fraction as tall as two lines inside a sentence pushes its line away from the lines over
                # and under it, but only as far as it must: the boxes of the lines still meet. The white of a
                # new paragraph or of a displayed formula comes on top of that
                far = False
            if dy <= 0.3 * c.size or far:
                brk = True
            elif _lone_number(c) or _lone_number(p):
                brk = True      # the number of an equation, set on a line of its own under the equation
            elif c.leaf != p.leaf and dy > 1.18 * pitch:
                brk = True      # the leaves were split by extra white space
            elif overlap < 0.3 * min(p.width, c.width) and overlap < 2 * c.size:
                brk = True
            elif abs(c.size - p.size) > max(0.6, 0.07 * p.size) and abs(p.words[-1].size - c.words[0].size) > 0.3:
                # the size changes where the lines meet. Text that quotes an example in smaller typewriter
                # type ("e.g., my dog is hairy → my" / "dog is apple") has lines that are mostly small and
                # lines that are mostly large; they meet in one size and are one paragraph
                brk = True
            elif c.bold != p.bold and p.words[-1].bold != c.words[0].bold \
                    and (ends_sentence(p.text) or units_of(p.words) <= 14):
                # the weight changes where the lines meet. A paragraph that opens with a few bold words
                # ("Deep Networks. The R-CNN ...") has a first line that is mostly bold and ends in plain
                # type, and a bold phrase broken at "De-" goes on in bold: both stay with their paragraph
                brk = True
            elif _numbered_heading_line(p, c, max(edges[p.leaf][1], edges[c.leaf][1])):
                brk = True      # "3.1.1 Anchors" in italics on a line of its own, the text under it
            elif _first_subheading(p, c):
                brk = True      # "5 RELATED WORK" and, directly under it, "5.1 Collaborative Filtering"
            elif _marker_kind(p.text) is not None and _marker_kind(c.text) is None and not ends_sentence(p.text) \
                    and 0 < c.x0 - p.x0 <= 2.5 * c.size:
                brk = False     # the second line of a list item hangs under its text; short, it looks set apart
            elif (_chinese_text_line(p) and _set_formula(c, P)) or (_chinese_text_line(c) and _set_formula(p, P)):
                # a Chinese page keeps its lines on one grid and sets no white around a displayed formula: the
                # short last line of a sentence ("本文考虑如下非自治随机微分方程") is as indented as the formula
                # under it, and the two were one paragraph, so 33 equation numbers of 15 papers were missing
                brk = True
            elif not hanging and _apart(c, P) != _apart(p, P) and abs(c.x0 - p.x0) > 0.5 * c.size \
                    and not (c.bold and p.bold):
                brk = True      # a displayed formula and text; two bold lines are one heading, however centred
            elif _numbered_display(p) != _numbered_display(c) and not _apart(c if _numbered_display(p) else p, P):
                # a formula with its number at the margin, and a line of text: also where the formula is
                # set in like the first line of a paragraph, as a reaction is in a paper of chemistry
                brk = True
            elif _marker_kind(c.text) == "hard":
                brk = True
            elif _raised_start(c):
                brk = True      # the mark of the next footnote; an address may fill the line before it to its end
            elif _marker_kind(c.text) == "soft" and not ABBREV_END.search(p.text.rstrip()) and (
                    ends_sentence(p.text) or dy > 1.15 * pitch or p.x1 < edges[p.leaf][1] - 2.0 * p.size):
                brk = True      # after "et al." or "Eq." at a line end the sentence goes on: "(3) shows that"
            elif numbered_item(c.text, p.text) or _next_item(groups[-1], p, c):
                brk = True      # the next item of a numbered list; two items are not one paragraph
            elif hanging:
                brk = c_ind < 0.3 * c.size and p_ind >= 0.8 * p.size
            elif c_ind >= 0.8 * c.size and p_ind < 0.5 * p.size and not is_display(c, P):
                nxt = lines[i + 1] if i + 1 < n and lines[i + 1].leaf == c.leaf and lines[i + 1].ref is None else None
                if nxt is not None and nxt.base - c.base <= 1.45 * pitch:
                    brk = (nxt.x0 - left) < 0.5 * nxt.size
                else:
                    brk = ends_sentence(p.text)
            elif p.x1 < edges[p.leaf][1] - max(2.0 * p.size, 0.12 * (edges[p.leaf][1] - edges[p.leaf][0])) \
                    and ends_sentence(p.text) and not is_display(p, P):
                brk = True
        if brk:
            groups.append([c])
        else:
            groups[-1].append(c)
    # Two lines that each end with a number at the margin, "... (1)" and "... (2)", are two formulas: a
    # formula of several lines has one number. The lines before a numbered line belong to it
    out = []
    for g in groups:
        # a number set against its formula ("C（1）") ends a formula as well as one set apart at the margin
        ends = [k for k, l in enumerate(g) if _numbered_display(l) or (formula_line(l) and tail_number(l))]
        if len(ends) == 1 and ends[0] < len(g) - 1 and not any(formula_line(l) for l in g[ends[0] + 1:]):
            ends.append(len(g) - 1)     # text after the one numbered line, "（23） 从而", is no part of the formula
        if len(ends) < 2:
            out.append(g)
            continue
        start = 0
        for k in ends:
            out.append(g[start:k + 1])
            start = k + 1
        if start < len(g):
            out.append(g[start:])
    return [Block(g, g[0].page) for g in out]


# ---------------------------------------------------------------- page furniture

def _zone_rows(pd, P):
    """Rows of words in the top and bottom margins of a page: (zone, row)."""
    top_limit = 0.115 * pd.height
    bottom_limit = 0.885 * pd.height
    top = [w for w in pd.words if w.y1 <= top_limit]
    bottom = [w for w in pd.words if w.y0 >= bottom_limit]
    out = []
    for zone, ws in (("header", top), ("footer", bottom)):
        for row in rows_of(ws):
            out.append((zone, row))
    return out


def _furniture_key(text):
    t = re.sub(r"\d+", "#", text.lower())
    return norm_key(t.replace("#", "0")).replace("0", "#")


def _white_beside(pd, row, box, size, zone):
    """White space, in points, between a margin row and the nearest words towards the middle of the page.

    The box of a line is as high as its font, not as its ink: the boxes of two lines of one paragraph
    overlap. The next row is every word whose middle lies beyond the row, wherever its box begins.
    """
    ids = {id(w) for w in row}
    mid = (box[1] + box[3]) / 2.0
    if zone == "header":
        tops = [w.y0 for w in pd.words if id(w) not in ids and (w.y0 + w.y1) / 2.0 > mid + 0.4 * size]
        return max(0.0, min(tops) - box[3]) if tops else 999.0
    bottoms = [w.y1 for w in pd.words if id(w) not in ids and (w.y0 + w.y1) / 2.0 < mid - 0.4 * size]
    return max(0.0, box[1] - max(bottoms)) if bottoms else 999.0


def _head_rule(pd, P):
    """The rule that runs across the head of a page under its running head or masthead, or None.

    It lies in the top eighth of the page, is at least 0.7 of the width of the text, and the text of the
    page goes on under it. Of several such rules (a double rule) the lowest one is returned."""
    if not pd.words or not pd.rules:
        return None
    x0 = min(w.x0 for w in pd.words)
    x1 = max(w.x1 for w in pd.words)
    best = None
    for r in pd.rules:
        if r.orient != "h" or r.y0 > 0.13 * pd.height or r.x1 - r.x0 < 0.7 * (x1 - x0):
            continue
        if best is None or r.y0 > best.y0:
            best = r
    if best is None or not any(w.y0 >= best.y0 for w in pd.words):
        return None
    return best


def _margin_rules(pages):
    """(the long rules in the top and bottom margin of each page, a test that tells which of them repeat).

    A rule repeats when a rule of the same extent stands at the same height on six pages of ten, and on
    three pages at least. The rule under a running head does; the top rule of a table that opens a page
    stands at one height on every page that has such a table, but those are a few pages, not most."""
    at = {}
    long_rules = {}
    for pd in pages:
        if not pd.words:
            continue
        width = max(w.x1 for w in pd.words) - min(w.x0 for w in pd.words)
        keep = [r for r in pd.rules if r.orient == "h" and r.x1 - r.x0 >= 0.5 * width
                and (r.y0 <= 0.15 * pd.height or r.y0 >= 0.85 * pd.height)]
        long_rules[pd.index] = keep
        for key in {(round(r.y0 / 3.0), round(r.x0 / 6.0), round(r.x1 / 6.0)) for r in keep}:
            at[key] = at.get(key, 0) + 1
    need = max(3, int(math.ceil(0.6 * len(pages))))

    def repeats(r):
        key = (round(r.y0 / 3.0), round(r.x0 / 6.0), round(r.x1 / 6.0))
        return max(at.get((key[0] + dy, key[1] + dx0, key[2] + dx1), 0)
                   for dy in (-1, 0, 1) for dx0 in (-1, 0, 1) for dx1 in (-1, 0, 1)) >= need

    return long_rules, repeats


def frame_rules(pages, records, P):
    """Rules that belong to the page and not to a table: {page index: set of ids of rules}.

    The rule under a running head and the rule over a footer stand at the same place on most pages, or
    directly beside rows that are page furniture (the masthead of a first page). A page of two columns under
    such a rule is not a table of two columns."""
    long_rules, repeats = _margin_rules(pages)
    out = {}
    for pd in pages:
        found = set()
        furn = [r for r in records if r["page"] == pd.index and r["kind"] in ("header", "footer", "page_number")]
        for r in long_rules.get(pd.index, ()):
            beside = any((f["zone"] == "header" and -2.0 <= r.y0 - f["bbox"][3] <= 2.5 * P.S)
                         or (f["zone"] == "footer" and -2.0 <= f["bbox"][1] - r.y0 <= 2.5 * P.S) for f in furn)
            if repeats(r) or beside:
                found.add(id(r))
        # the second line of a double rule
        for r in pd.rules:
            if r.orient == "h" and id(r) not in found and any(
                    abs(r.y0 - o.y0) <= 4.0 and abs(r.x0 - o.x0) <= 6.0 and abs(r.x1 - o.x1) <= 6.0
                    for o in pd.rules if id(o) in found):
                found.add(id(r))
        if found:
            out[pd.index] = found
    return out


def detect_furniture(pages, P):
    """Headers, footers and page numbers.

    A margin row is furniture when its text, with digits masked, repeats on several pages,
    when it is only a page number, or when it sits in the outermost strip of the page, apart
    from the text, at a place where other pages have such a row too.
    Returns ({page index: set of word ids}, list of records).
    """
    n = len(pages)
    rows_by_page = {}
    counts = {}
    for pd in pages:
        rows = _zone_rows(pd, P)
        rows_by_page[pd.index] = rows
        seen = set()
        for zone, row in rows:
            key = (zone, _furniture_key(join_words([w.text for w in row])))
            if key not in seen:
                seen.add(key)
                counts[key] = counts.get(key, 0) + 1
    need = max(2, int(math.ceil(0.25 * n)))
    # heights at which rows that hold only a number stand: a page number is printed at the same place on every page
    number_rows = []
    for pd in pages:
        for zone, row in rows_by_page[pd.index]:
            said = join_words([w.text for w in row])
            if PAGENUM_RE.match(said) or ARTICLE_PAGE_RE.match(said):
                box = bbox_of(row)
                number_rows.append((zone, pd.index, (box[1] + box[3]) / 2.0))
    # rows of the outermost strip with white space between them and the text: where a document prints its
    # running heads, such a row stands at the same height in the same type on other pages too. A page that
    # merely begins high up (a narrow margin) has its first line, a table head or the label of a figure there
    strip = {}          # (page index, row number): (zone, middle, size)
    text_at = []        # (zone, page index, middle) of the strip rows that are lines of the text
    # where the text of the pages after the first begins and ends. A row of the first page that stands a
    # line or more beyond that is in the margin, though not in its outermost strip: the note of a conference
    # ("34th Conference on Neural Information Processing Systems ...") under the text area
    # Measured on baselines: the box of a line with a tall sign in it reaches further than the line does
    def baseline(row):
        return sorted(w.base for w in row)[len(row) // 2]

    after = [(zone, baseline(row)) for pd in pages[1:] for zone, row in rows_by_page[pd.index] if units_of(row) >= 5]
    first_line = min([b for zone, b in after if zone == "header"] or [None])
    last_line = max([b for zone, b in after if zone == "footer"] or [None])
    beyond = set()      # (page index, row number) of such rows
    for pd in pages:
        for k, (zone, row) in enumerate(rows_by_page[pd.index]):
            x0, y0, x1, y1 = bbox_of(row)
            size = max(w.size for w in row)
            if not (y1 <= 0.065 * pd.height or y0 >= 0.94 * pd.height):
                if pd.index != pages[0].index:
                    continue
                if zone == "footer" and last_line is not None and baseline(row) >= last_line + 1.2 * size:
                    beyond.add((pd.index, k))
                elif zone == "header" and first_line is not None and baseline(row) <= first_line - 1.2 * size:
                    beyond.add((pd.index, k))
                else:
                    continue
            apart = _white_beside(pd, row, (x0, y0, x1, y1), size, zone)
            if size <= 1.15 * P.S and apart >= 1.0 * size and units_of(row) <= 25:
                strip[(pd.index, k)] = (zone, (y0 + y1) / 2.0, size)
            elif units_of(row) >= 3:
                text_at.append((zone, pd.index, (y0 + y1) / 2.0))
    # rows over a rule that runs across the head of the page: the masthead of a journal on the first page
    # ("第 39 卷 第 3 期 | 北京化工大学学报 | Vol. 39, No. 3"), a running head with the page number in it. Such
    # rows differ from page to page, so they do not repeat; the rule under them shows what they are
    over_rule = set()
    _long, repeats = _margin_rules(pages)
    first_page = next((pd.index for pd in pages if pd.words), None)
    for pd in pages:
        rule = _head_rule(pd, P)
        if rule is None:
            continue
        if not repeats(rule):
            # the masthead of a first page: the rule stands over the title, the largest type of the page. Text
            # never stands over the title; on any other page the rows over a rule may be the last lines of a
            # paragraph over a table
            big = max(w.size for w in pd.words)
            titled = big >= 1.3 * P.S and all(w.base > rule.y0 for w in pd.words if w.size >= 0.97 * big)
            if pd.index != first_page or not titled:
                continue
        above = [(k, row) for k, (zone, row) in enumerate(rows_by_page[pd.index])
                 if zone == "header" and max(w.base for w in row) <= rule.y0 + 1.0]
        if not 1 <= len(above) <= 3 or sum(units_of(row) for _k, row in above) > 45:
            continue
        if any(CAPTION_RE.match(join_words([w.text for w in row])) for _k, row in above):
            continue        # the caption of a table that stands at the head of the page
        parted = any(any(b.x0 - a.x1 >= 2.0 * P.S for a, b in zip(row, row[1:])) for _k, row in above)
        if not parted and max(w.size for _k, row in above for w in row) > 1.3 * P.S:
            continue        # one line in large type over a rule: a title
        over_rule.update((pd.index, k) for k, _row in above)
    removed = {}
    records = []
    for pd in pages:
        ids = set()
        for k, (zone, row) in enumerate(rows_by_page[pd.index]):
            text = join_words([w.text for w in row])
            key = _furniture_key(text)
            x0, y0, x1, y1 = bbox_of(row)
            repeated = counts.get((zone, key), 0)
            kind = None
            why = ""
            small = max(w.size for w in row) <= 1.15 * P.S
            # white space between this row and the text towards the middle of the page
            size = max(w.size for w in row)
            row_ids = {id(v) for v in row}
            apart = _white_beside(pd, row, (x0, y0, x1, y1), size, zone)
            isolated = apart >= 1.0 * size
            m = PAGENUM_RE.match(text) or ARTICLE_PAGE_RE.match(text)
            roman = roman_to_int(text.strip()) if len(text.strip()) <= 6 and text.strip().lower() == text.strip() else None
            alone = True
            if m or roman:
                # A page number stands by itself. The numerator of a fraction in the first line of a page, the
                # tick label of a figure at its top: such a number has words beside it in its own band of the
                # page, or text directly against it, and stands where no other page has its number
                cy = (y0 + y1) / 2.0
                beside = any(id(w) not in row_ids and w.y0 < y1 - 0.3 * size and w.y1 > y0 + 0.3 * size
                             for w in pd.words)
                same_place = sum(1 for z, p, y in number_rows if z == zone and p != pd.index and abs(y - cy) <= 3.0)
                alone = not beside and (isolated or same_place >= max(1, need - 1))
            if (m or roman) and alone:
                kind = "page_number"
                why = "margin row that holds only a page number"
            elif repeated >= need and len(key.replace("#", "")) >= 3:
                kind = zone
                why = "same text, digits masked, in the %s margin of %d pages" % (zone, repeated)
            elif (pd.index, k) in over_rule:
                kind = zone
                why = "row over the rule that runs across the head of the page"
            elif (pd.index, k) in strip:
                cy = (y0 + y1) / 2.0
                same = {p for (p, _), (z, y, s) in strip.items()
                        if z == zone and p != pd.index and abs(y - cy) <= 2.0 and abs(s - size) <= 0.1 * size}
                text_pages = {p for z, p, y in text_at if z == zone and abs(y - cy) <= 0.5 * size}
                if len(same) >= max(1, need - 1) and len(same) + 1 > len(text_pages):
                    kind = zone
                    why = ("row in the outermost %s strip of the page, set apart from the text by %.0f pt, "
                           "as on %d other pages" % (zone, apart, len(same)))
                elif pd.index == 0 and not text_pages and (size <= 0.95 * P.S or apart >= 2.5 * size):
                    # the note of a journal or a conference on the first page: in smaller type than the text,
                    # or far from it. A heading that happens to open the page is neither
                    kind = zone
                    if (pd.index, k) in beyond:
                        side, verb = ("below", "ends") if zone == "footer" else ("above", "begins")
                        why = ("row of the first page %s the place where the text of the other pages %s, set "
                               "apart from the text by %.0f pt" % (side, verb, apart))
                    else:
                        why = ("row in the outermost %s strip of the first page, set apart from the text by %.0f pt"
                               % (zone, apart))
            if kind:
                for w in row:
                    ids.add(id(w))
                rec = {"page": pd.index, "kind": kind, "zone": zone, "text": text,
                       "bbox": (x0, y0, x1, y1), "basis": why, "repeated_on_pages": repeated}
                if kind == "page_number":
                    rec["printed"] = m.group(1) if m else text.strip()
                else:
                    # the page number at the end or the start of a running head, also between dots: "·113·"
                    tail = re.search(r"(?:^|\s)[\u00b7\u2022|\-\u2013\u2014]?\s*(\d{1,4})\s*[\u00b7\u2022|\-\u2013\u2014]?$", text) \
                        or re.search(r"^[\u00b7\u2022|\-\u2013\u2014]?\s*(\d{1,4})\s*[\u00b7\u2022|\-\u2013\u2014]?(?:\s|$)", text)
                    dotted = re.search(r"[\u00b7\u2022]\s*(\d{1,4})\s*[\u00b7\u2022]", text)
                    if tail and repeated >= need:
                        rec["printed"] = tail.group(1)
                    elif dotted and (pd.index, k) in over_rule:
                        rec["printed"] = dotted.group(1)      # "·113·" in a running head
                records.append(rec)
        removed[pd.index] = ids
    # the number at the end of a running head is a printed page number only when it changes from page to
    # page: "Published as a conference paper at ICLR 2015" ends in the same number everywhere
    tails = {}
    for rec in records:
        if rec["kind"] != "page_number" and rec.get("printed"):
            tails.setdefault((rec["zone"], _furniture_key(rec["text"])), []).append(rec)
    for group in tails.values():
        if len(group) >= 2 and len({rec["printed"] for rec in group}) == 1:
            for rec in group:
                del rec["printed"]
    return removed, records


def column_of(block, gutters):
    """0 for a block that spans columns, otherwise the 1-based column it sits in."""
    if not gutters:
        return 1
    for g0, g1 in gutters:
        if block.x0 < g0 - 1 and block.x1 > g1 + 1:
            return 0
    cx = (block.x0 + block.x1) / 2.0
    return 1 + sum(1 for g0, g1 in gutters if (g0 + g1) / 2.0 < cx)


def merge_gutters(gutters, tol=6.0):
    """Cluster gutter intervals whose centres lie close together."""
    out = []
    for g0, g1 in sorted(gutters, key=lambda g: (g[0] + g[1]) / 2.0):
        c = (g0 + g1) / 2.0
        if out and abs((out[-1][0] + out[-1][1]) / 2.0 - c) <= tol:
            out[-1] = (max(out[-1][0], g0), min(out[-1][1], g1)) if max(out[-1][0], g0) < min(out[-1][1], g1) \
                else out[-1]
        else:
            out.append((g0, g1))
    return out
