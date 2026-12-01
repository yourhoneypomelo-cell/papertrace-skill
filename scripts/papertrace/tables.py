"""Tables: find their regions and rebuild rows, columns and merged cells.

Two kinds of evidence are used. Ruling lines give the extent of a table and, in a fully
ruled grid, its merged cells: a missing piece of rule between two grid cells means they
are one cell. Where there are no rules, columns come from the white space that most rows
share, and a run of text that crosses such a gap is a cell spanning those columns.
"""
from __future__ import annotations

import html as _html
import re

from .ir import Rule, bbox_of
from .layout import CAPTION_RE, rows_of
from .textnorm import join_words, units_of

_ALGORITHM = re.compile(r"^(Algorithm|ALGORITHM|Listing|\u7b97\u6cd5)\s*\d+")


def merge_collinear(rules, tol=1.2, gap=2.5):
    """Join rule pieces that lie on one line; many PDFs draw a rule cell by cell.

    Two rules on one line that meet end to end are left apart when they are rules of two tables that stand
    side by side: each has other rules of its own extent, and those stand at other heights than the rules of
    its neighbour. The pieces of one rule drawn cell by cell have their neighbours at the same heights."""
    out = []
    family = {}         # extent of a horizontal rule, to the point: the heights of the rules that have it
    for r in rules:
        if r.orient == "h":
            family.setdefault((int(round(r.x0)), int(round(r.x1))), []).append(r.y0)

    def heights(r):
        a, b = int(round(r.x0)), int(round(r.x1))
        return [y for da in (-1, 0, 1) for db in (-1, 0, 1) for y in family.get((a + da, b + db), ())]

    def two_tables(left, right):
        if right.x0 < left.x1 - 3.0:
            return False        # they overlap by more than the end of a stroke: one rule drawn in pieces
        mine, theirs = heights(left), heights(right)
        if len(mine) < 2 or len(theirs) < 2:
            return False
        shared = sum(1 for y in mine if any(abs(y - z) <= tol for z in theirs))
        return shared < 0.5 * min(len(mine), len(theirs))

    for orient in ("h", "v"):
        items = [r for r in rules if r.orient == orient]
        if orient == "h":
            items.sort(key=lambda r: (round(r.y0 / tol), r.x0))
        else:
            items.sort(key=lambda r: (round(r.x0 / tol), r.y0))
        cur = None
        for r in items:
            if cur is not None:
                if orient == "h" and abs(r.y0 - cur.y0) <= tol and r.x0 <= cur.x1 + gap and not two_tables(cur, r):
                    cur.x1 = max(cur.x1, r.x1)
                    continue
                if orient == "v" and abs(r.x0 - cur.x0) <= tol and r.y0 <= cur.y1 + gap:
                    cur.y1 = max(cur.y1, r.y1)
                    continue
                out.append(cur)
            cur = Rule(r.x0, r.y0, r.x1, r.y1, r.orient, r.page)
        if cur is not None:
            out.append(cur)
    return out


def _inside(r, regions, pad=2.0):
    cx, cy = (r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0
    for g in regions:
        if g.x0 - pad <= cx <= g.x1 + pad and g.y0 - pad <= cy <= g.y1 + pad:
            return True
    return False


def _segments(row, gap):
    segs = [[row[0]]]
    for a, b in zip(row, row[1:]):
        if b.x0 - a.x1 >= gap:
            segs.append([b])
        else:
            segs[-1].append(b)
    return segs


def tabular_score(words, width, S):
    """(rows, median segments per row, paragraph-like rows) for the words of a region."""
    rows = rows_of(words)
    if not rows:
        return 0, 0, 0
    counts = []
    para = 0
    for row in rows:
        segs = _segments(row, max(1.0 * S, 8.0))
        counts.append(len(segs))
        if len(segs) == 1 and row[-1].x1 - row[0].x0 >= 0.6 * width and units_of(row) >= 6:
            para += 1
        elif _prose_side_by_side(segs, width):
            para += 1
    counts.sort()
    return len(rows), counts[len(counts) // 2], para


def _prose_side_by_side(segs, width):
    """True for a row that holds a line of running text in each of two or three columns.

    Two columns of a page under a rule look like a table of two columns: every row has two parts. In a table
    the parts are cells, a number or a few words; here each part is a line of text, six words or more
    that fill a quarter of the width or more."""
    if not 2 <= len(segs) <= 3:
        return False
    return all(units_of(s) >= 6 and s[-1].x1 - s[0].x0 >= 0.25 * width for s in segs)


def find_ruled_regions(pd, S, drawings, words):
    """Regions bounded by horizontal rules that hold tabular content.

    `words` are the words still free on the page. Returns a list of dicts: bbox, hrules,
    vrules, kind ('grid' or 'ruled').
    """
    rules = merge_collinear(pd.rules)
    margin_top, margin_bottom = 0.06 * pd.height, 0.95 * pd.height
    hr = [r for r in rules if r.orient == "h" and r.length >= max(36.0, 3.5 * S)
          and margin_top < r.y0 < margin_bottom and not _inside(r, drawings)]
    vr = [r for r in rules if r.orient == "v" and r.length >= 6.0 and not _inside(r, drawings)]
    hr.sort(key=lambda r: (r.y0, r.x0))
    used = [False] * len(hr)
    regions = []
    for i, top in enumerate(hr):
        if used[i]:
            continue
        run = [i]
        x0, x1 = top.x0, top.x1
        last = top
        for j in range(i + 1, len(hr)):
            r = hr[j]
            if used[j] or r.y0 - last.y0 < 1.0:
                if not used[j] and abs(r.y0 - last.y0) < 1.0 and r.x0 >= x0 - 3 and r.x1 <= x1 + 3:
                    run.append(j)   # a double rule
                continue
            if r.x0 < x0 - 4 or r.x1 > x1 + 4:
                if r.x0 <= x0 + 4 and r.x1 >= x1 - 4 and (r.x1 - r.x0) <= 1.15 * (x1 - x0):
                    x0, x1 = min(x0, r.x0), max(x1, r.x1)
                else:
                    # a rule of another extent that crosses this table ends the run. A rule of the table
                    # beside this one only meets it at its edge, over a point or two: it is passed over
                    if min(r.x1, x1) - max(r.x0, x0) > max(4.0, 0.05 * min(r.x1 - r.x0, x1 - x0)):
                        break
                    continue
            if r.y0 - last.y0 > 0.6 * pd.height:
                break
            between = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and last.y0 - 1 <= w.cy <= r.y0 + 1]
            n_rows, med, para = tabular_score(between, x1 - x0, S)
            if between and any(CAPTION_RE.match(join_words([w.text for w in row])) for row in rows_of(between)):
                break               # a caption between the rules: the next table starts below it
            if n_rows == 0:
                if r.y0 - last.y0 > 3.0 * S:
                    break
            elif para >= 2 and para >= 0.5 * n_rows:
                break
            elif para >= 1 and para == n_rows \
                    and min(w.base - 0.72 * w.size for w in between) - last.y0 >= 0.8 * S \
                    and r.y0 - max(w.base + 0.22 * w.size for w in between) >= 0.8 * S:
                # a line of text with white space above and below it stands between two tables ("The following
                # table summarizes the architecture:"); a title row inside a table sits close to its rules
                break
            run.append(j)
            last = r
        # a table ends on a rule of its full width: drop trailing shorter rules, which belong
        # to something else that merely lies inside the same horizontal extent
        while len(run) > 1 and hr[run[-1]].length < 0.9 * (x1 - x0):
            run.pop()
        if len(run) < 2:
            if not (len(run) == 1 and hr[run[0]].length >= 0.9 * (x1 - x0)):
                continue
        first, final = hr[run[0]], hr[run[-1]]
        y0, y1 = first.y0, final.y0
        vin = [v for v in vr if x0 - 3 <= v.x0 <= x1 + 3 and v.y1 >= y0 - 2 and v.y0 <= y1 + 2]
        tall = [v for v in vin if v.length >= 0.5 * (y1 - y0)]
        if len(tall) >= 2:
            # the vertical rules show the true extent when an outer horizontal rule is not drawn as a line
            y0 = min(y0, min(v.y0 for v in tall))
            y1 = max(y1, max(v.y1 for v in tall))
        # tables without outer rules: take in the aligned rows directly above and below
        y0 = _grow(words, x0, x1, y0, -1, S)
        y1 = _grow(words, x0, x1, y1, +1, S)
        if y1 - y0 < 1.5 * S:
            continue
        vin = [v for v in vr if x0 - 3 <= v.x0 <= x1 + 3 and v.y1 >= y0 - 2 and v.y0 <= y1 + 2]
        inside = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and y0 - 1 <= w.cy <= y1 + 1]
        n_rows, med, para = tabular_score(inside, x1 - x0, S)
        grid = len(vin) >= 2 and len(run) >= 3
        if n_rows < 2 or (med < 2 and not grid) or para >= 0.5 * n_rows:
            continue
        # the box of an algorithm: its steps with their comments stand in two columns, but its caption says what it is
        beside = [w for w in words if x0 - 3 <= w.cx <= x1 + 3
                  and (y1 - 1 <= w.cy <= y1 + 3.0 * S or y0 - 3.0 * S <= w.cy <= y0 + 1)]
        if any(_ALGORITHM.match(join_words([w.text for w in row])) for row in rows_of(beside)):
            continue
        for k in run:
            used[k] = True
        regions.append({"bbox": (x0, y0, x1, y1), "hrules": [hr[k] for k in run], "vrules": vin,
                        "kind": "grid" if grid else "ruled", "rule_count": len(run)})
    return _drop_nested(regions)


def _drop_nested(regions):
    """Drop a region that lies inside a larger one.

    A rule under a group of header cells spans only some columns. When it is the first rule
    of a table that has no rule along its top, it starts a region of its own, which then
    grows over the rows of those columns: a part of the table reported as a second table.
    """
    keep = []
    for a in regions:
        ax0, ay0, ax1, ay1 = a["bbox"]
        area = max(1.0, (ax1 - ax0) * (ay1 - ay0))
        outer = None
        for b in regions:
            if b is a:
                continue
            bx0, by0, bx1, by1 = b["bbox"]
            w = min(ax1, bx1) - max(ax0, bx0)
            h = min(ay1, by1) - max(ay0, by0)
            if w > 0 and h > 0 and w * h >= 0.8 * area and (bx1 - bx0) * (by1 - by0) > 1.05 * area:
                outer = b
                break
        if outer is None:
            keep.append(a)
        else:
            # its rules are rules of the larger table: they separate the rows of a header in levels
            have = {(round(r.y0, 1), round(r.x0, 1), round(r.x1, 1)) for r in outer["hrules"]}
            extra = [r for r in a["hrules"] if (round(r.y0, 1), round(r.x0, 1), round(r.x1, 1)) not in have]
            outer["hrules"] = sorted(outer["hrules"] + extra, key=lambda r: (r.y0, r.x0))
            outer["rule_count"] = len(outer["hrules"])
    return keep


def _grow(words, x0, x1, y, direction, S):
    """Move a table edge outwards over rows that are set in columns. Returns the new edge.

    Growth stops at a caption, at a line of running text (one unbroken run), at a row wider
    than the table and at a vertical gap larger than a row.
    """
    if direction < 0:
        pool = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and w.cy < y]
    else:
        pool = [w for w in words if x0 - 3 <= w.cx <= x1 + 3 and w.cy > y]
    if not pool:
        return y
    rows = rows_of(pool)
    rows = rows[::-1] if direction < 0 else rows
    edge = y
    for row in rows[:60]:
        _, ry0, _, ry1 = bbox_of(row)
        height = max(ry1 - ry0, 0.8 * S)
        gap = (edge - ry1) if direction < 0 else (ry0 - edge)
        if gap > 1.6 * height or gap < -0.6 * height:
            break
        size = max(w.size for w in row)
        segs = _segments(row, max(1.0 * min(S, size), 6.0))
        if len(segs) < 2:
            break
        if _prose_side_by_side(segs, x1 - x0):
            break       # the lines of two columns of text, not the cells of a row
        if CAPTION_RE.match(join_words([w.text for w in row])):
            break
        if row[0].x0 < x0 - 6 or row[-1].x1 > x1 + 6:
            break
        edge = ry0 - 0.5 if direction < 0 else ry1 + 0.5
    return edge


def _headed_gaps(rows, x0, x1, known, S):
    """Gaps between two columns that stand under one head ("Training Cost (FLOPs)" over "EN-DE" and "EN-FR", Table 2
    of arXiv 1706.03762v5). The head and a value centred over both columns cross the white between them, so it
    is shared by too few rows for _column_gaps. Such a stripe is white in most rows, and in many rows a word ends
    just before it and the next one starts just after it, as the cells of two columns do; the white after the
    short labels of one column has nothing close on its other side."""
    out = []
    for g0, g1 in _column_gaps(rows, x0, x1, S, tolerant=True, share=0.3):
        if g1 - g0 < max(0.6 * S, 4.0) or any(min(g1, k1) - max(g0, k0) > 0 for k0, k1 in known):
            continue
        tight = 0
        for row in rows:
            left = [w.x1 for w in row if w.x1 <= g0 + 0.5]
            right = [w.x0 for w in row if w.x0 >= g1 - 0.5]
            inside = any(w.x1 > g0 + 0.5 and w.x0 < g1 - 0.5 for w in row)
            if left and right and not inside and g0 - max(left) <= 1.0 * S and min(right) - g1 <= 1.0 * S:
                tight += 1
        if tight >= max(3, 0.4 * len(rows)):
            out.append((g0, g1))
    return out


def _column_gaps(rows, x0, x1, S, tolerant, share=0.15):
    """White-space gaps shared by the rows: list of (g0, g1). Tolerant: a share of the rows may cross a gap."""
    n = len(rows)
    if n == 0:
        return []
    res = 2.0                                   # bins per point: narrow gaps must survive
    width = int((x1 - x0) * res) + 3
    cover = [0] * width
    for row in rows:
        marks = bytearray(width)
        for w in row:
            a = max(0, int((w.x0 - x0) * res))
            b = min(width, max(a + 1, int((w.x1 - x0) * res + 0.999)))
            for k in range(a, b):
                marks[k] = 1
        for k in range(width):
            cover[k] += marks[k]
    allow = int(share * n) if tolerant and n >= 4 else 0
    gaps = []
    start = None
    for k in range(width):
        free = cover[k] <= allow
        if free and start is None:
            start = k
        elif not free and start is not None:
            gaps.append((start, k))
            start = None
    if start is not None:
        gaps.append((start, width))
    # a white stripe that runs through many rows is a column gap even when it is narrow
    min_gap = max(0.3 * S, 1.5) if n >= 4 else max(0.45 * S, 3.0)
    out = []
    for a, b in gaps:
        if a <= 2 or b >= width - 2:
            continue     # margins
        if (b - a) / res >= min_gap:
            out.append((x0 + a / res, x0 + b / res))
    return out


_PLAIN_NUMBER = re.compile(r"^[-\u2212\u2013+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:%|[KMBk])?$")


def _rows_by_shared_numbers(members, colsets, col_of):
    """The text lines of one ruled band as rows of their own, or None.

    A table of variations rules off groups of rows and draws nothing between the rows of a group. Each row
    changes another setting, so the lines fill different columns, and every line fills the columns of the
    results. Lines that share two columns or more, with one plain number there in every line, are rows.
    A cell that wraps holds words there, and a deviation set under its mean ("±0.3", "(0.11)") is no plain
    number, so such lines stay one row. The label of the group stands in the first column, once, beside the
    middle of the group: it is one cell that spans the rows. Where some lines have a first cell and others
    have none, the band may hold two groups whose rule was not found, and it is left as it was.
    """
    first_only = frozenset([0])
    label = [t for t, cs in zip(members, colsets) if cs == first_only]
    lines = [(t, cs) for t, cs in zip(members, colsets) if cs != first_only]
    if len(lines) < 2:
        return None
    shared = frozenset.intersection(*[cs for _, cs in lines]) - first_only
    if len(shared) < 2:
        return None
    for t, _cs in lines:
        for c in shared:
            here = [w for w in t[2] if col_of(w.cx) == c]
            if len(here) != 1 or not _PLAIN_NUMBER.match(here[0].text.strip()):
                return None
    with_first = [t for t, cs in lines if 0 in cs]
    span = []
    if label:
        if len(label) > 1 or with_first:
            return None
        span = list(label[0][2])
    elif len(with_first) == 1:
        named = with_first[0]
        span = [w for w in named[2] if col_of(w.cx) == 0]
        lines = [((t[0], t[1], [w for w in t[2] if col_of(w.cx) != 0], t[3]) if t is named else t, cs)
                 for t, cs in lines]
    elif with_first and len(with_first) != len(lines):
        return None
    out = []
    for k, (t, _cs) in enumerate(lines):
        out.append((t[0], t[1], t[2], [(span, len(lines))] if k == 0 and span else list(t[3])))
    return out


def _split_at_short_rules(members, rules, a, b, bounds, col_of):
    """The rows of one ruled band that a shorter rule divides, or None.

    A rule under a group of header cells covers only the columns of that group. Those columns
    have a row above the rule and a row below it; a cell of the other columns stands beside
    both and spans them. This is how a header in two levels is drawn.
    """
    n_cols = len(bounds) - 1
    cuts = []
    for r in sorted(rules, key=lambda r: r.y0):
        if not (a + 1.5 < r.y0 < b - 1.5):
            continue
        cols = {c for c in range(n_cols)
                if min(r.x1, bounds[c + 1]) - max(r.x0, bounds[c]) >= 0.6 * (bounds[c + 1] - bounds[c])}
        if not cols:
            continue
        if cuts and r.y0 - cuts[-1][0] <= 1.5:
            cuts[-1][1].update(cols)
        else:
            cuts.append([r.y0, set(cols)])
    if not cuts:
        return None
    covered = set()
    for _y, cols in cuts:
        covered |= cols
    levels = [[] for _ in range(len(cuts) + 1)]
    beside = []
    for t in members:
        for w in t[2]:
            if col_of(w.cx) in covered:
                levels[sum(1 for y, _cols in cuts if w.cy > y)].append(w)
            else:
                beside.append(w)
    if any(not lv for lv in levels):
        return None
    out = []
    for k, lv in enumerate(levels):
        _, ry0, _, ry1 = bbox_of(lv)
        out.append((ry0, ry1, lv, [(beside, len(levels))] if k == 0 and beside else []))
    return out


def build_table(words, bbox, hrules, vrules, S, kind="stream"):
    """Rebuild the grid of a table from the words inside bbox. Returns a dict or None."""
    words = [w for w in words if w.text]
    if len(words) < 2:
        return None
    x0, y0, x1, y1 = bbox
    rows = rows_of(words)
    if len(rows) < 2:
        return None
    issues = []
    sizes = sorted(w.size for w in words)
    S = min(S, sizes[len(sizes) // 2])     # tables are often set smaller than the body text

    # --- columns
    bounds = None
    split_parents = []      # ruled columns that hold several columns without rules between them: (left, right)
    method = "white space shared by the rows"
    if kind == "grid" and len(vrules) >= 2:
        xs = []
        for v in sorted(vrules, key=lambda r: r.x0):
            if v.length >= 0.5 * (y1 - y0) or v.length >= 2.5 * S:
                if not xs or v.x0 - xs[-1] > 3.0:
                    xs.append(v.x0)
        if len(xs) >= 2:
            if xs[0] - x0 > 6.0:
                xs.insert(0, x0)
            if x1 - xs[-1] > 6.0:
                xs.append(x1)
            bounds = xs
            method = "vertical rules"
            # a wide ruled column may hold several unruled columns: split it at shared white space
            refined = [xs[0]]
            for a, b in zip(xs, xs[1:]):
                if b - a > 8.0 * S:
                    sub = [[w for w in r if a < w.cx < b] for r in rows]
                    sub = [r for r in sub if r]
                    if len(sub) >= 3:
                        inner_gaps = _column_gaps(sub, a, b, S, tolerant=True)
                        if len(inner_gaps) == 1:
                            # one stripe alone can be chance. It divides the column when it is as wide as the
                            # type is high and most rows have something on both sides of it: a method and
                            # its count, set side by side between two rules
                            g0, g1 = inner_gaps[0]
                            both = sum(1 for r in sub if any(w.x1 <= g0 + 0.5 for w in r)
                                       and any(w.x0 >= g1 - 0.5 for w in r))
                            if g1 - g0 < 1.0 * S or both < 0.6 * len(sub):
                                inner_gaps = []
                        if inner_gaps:
                            refined.extend((g0 + g1) / 2.0 for g0, g1 in inner_gaps)
                            method = "vertical rules, wide columns split at shared white space"
                            split_parents.append((a, b))
                refined.append(b)
            bounds = refined
    if bounds is None:
        gaps = _column_gaps(rows, x0, x1, S, tolerant=True)
        if not gaps:
            body = [r for r in rows if max((seg[-1].x1 - seg[0].x0) for seg in _segments(r, max(0.6 * S, 4.0))) < 0.45 * (x1 - x0)]
            if len(body) >= 2:
                gaps = _column_gaps(body, x0, x1, S, tolerant=True)
        if not gaps:
            return None
        headed = _headed_gaps(rows, x0, x1, gaps, S)
        if headed:
            gaps = sorted(gaps + headed)
            method = "white space shared by the rows, and between columns under one head"
        bounds = [x0 - 1.0] + [(a + b) / 2.0 for a, b in gaps] + [x1 + 1.0]
    n_cols = len(bounds) - 1
    if n_cols < 2:
        return None

    def col_of(x):
        k = 0
        while k < n_cols - 1 and x > bounds[k + 1]:
            k += 1
        return k

    # --- rows
    # Every text row is a table row, except inside a ruled grid: there the rules bound the
    # rows, so text lines between two rules are one row when they only wrap a cell (few
    # columns filled) and separate rows when each of them fills most columns.
    row_method = "text rows"
    inner = sorted((r for r in hrules if y0 + 1.5 < r.y0 < y1 - 1.5), key=lambda r: r.y0)
    full_inner = [r for r in inner if r.length >= 0.9 * (x1 - x0)]
    # a band is (top, bottom, words, [(words of a cell that spans rows, number of rows)])
    bands = []
    for row in rows:
        _, ry0, _, ry1 = bbox_of(row)
        bands.append((ry0, ry1, row, []))
    if kind == "grid" and full_inner:
        need = max(2, int(0.6 * n_cols + 0.999))
        ys = [y0] + [r.y0 for r in full_inner] + [y1]
        grouped = []
        joined = False
        spanned = False
        leveled = False
        numbered = False
        for a, b in zip(ys, ys[1:]):
            members = [t for t in bands if a - 0.5 <= (t[0] + t[1]) / 2.0 < b + 0.5]
            if len(members) <= 1:
                grouped.extend(members)
                continue
            colsets = [frozenset(col_of(w.cx) for w in t[2]) for t in members]
            if all(len(cs) >= need for cs in colsets):
                grouped.extend(members)
                continue
            levels = _split_at_short_rules(members, [r for r in inner if r not in full_inner], a, b, bounds, col_of)
            if levels:
                grouped.extend(levels)
                leveled = True
                continue
            # several lines that fill the same columns are data rows; a label that sits
            # beside them in other columns is one cell spanning those rows
            groups = {}
            for t, cs in zip(members, colsets):
                groups.setdefault(cs, []).append(t)
            best_cs, best = max(groups.items(), key=lambda kv: (len(kv[1]), len(kv[0])))
            others = [(t, cs) for t, cs in zip(members, colsets) if cs != best_cs]
            if len(best) >= 2 and len(best_cs) >= 2 and all(not (cs & best_cs) for _, cs in others):
                span_words = [w for t, _ in others for w in t[2]]
                first = best[0]
                grouped.append((first[0], first[1], first[2], [(span_words, len(best))] if span_words else []))
                grouped.extend(best[1:])
                spanned = spanned or bool(span_words)
            else:
                by_numbers = _rows_by_shared_numbers(members, colsets, col_of)
                if by_numbers:
                    grouped.extend(by_numbers)
                    numbered = True
                else:
                    grouped.append((min(t[0] for t in members), max(t[1] for t in members),
                                    [w for t in members for w in t[2]], []))
                    joined = True
        if grouped:
            bands = grouped
        if joined:
            row_method = "horizontal rules; text lines inside one ruled row are joined"
            issues.append("some ruled rows hold several text lines that were joined into one row: "
                          "check cells with stacked content against the page")
        elif numbered:
            row_method = "text rows inside ruled groups; lines that share columns of numbers are rows"
        elif spanned:
            row_method = "text rows inside ruled groups; a label beside several rows spans them"
        elif leveled:
            row_method = "horizontal rules; a rule under a group of cells divides its columns into two rows"
    n_rows = len(bands)

    # --- cells
    cells = []
    grid = [[None] * n_cols for _ in range(n_rows)]
    # rows above the first rule that crosses the table: a label centred over a ruled column there
    # heads all the columns inside it ("proposals" over a method and its count)
    head_n = 0
    if full_inner:
        head_n = sum(1 for band in bands if (band[0] + band[1]) / 2.0 < full_inner[0].y0)
        if head_n > max(1, n_rows // 2) or head_n > 4:
            head_n = 0

    def place(members, r, rowspan):
        for line in rows_of(members):
            run = [line[0]]
            runs = []
            # the space between words inside one column of this line: a label that runs over two columns is
            # set with that space throughout, while the cells of two columns stand further apart
            small = sorted(b.x0 - a.x1 for a, b in zip(line, line[1:])
                           if 0 < b.x0 - a.x1 < max(0.6 * S, 4.0) and col_of(a.cx) == col_of(b.cx))
            word_gap = small[len(small) // 2] if small else 0.0
            for a, b in zip(line, line[1:]):
                crosses = col_of(a.cx) != col_of(b.cx)
                if b.x0 - a.x1 >= max(0.6 * S, 4.0) or (crosses and b.x0 - a.x1 > max(0.38 * S, 1.3 * word_gap)):
                    runs.append(run)
                    run = [b]
                else:
                    run.append(b)
            runs.append(run)
            # the column in which each label of the line has its middle: two labels do not share a column. A
            # head that is wider than the values under it reaches over the bound into the next column, where
            # the next head stands ("Crops" and "Models" over "144" and "7")
            homes = [col_of((o[0].x0 + o[-1].x1) / 2.0) for o in runs]
            for n_run, run in enumerate(runs):
                c0 = col_of(run[0].x0 + 0.5)
                c1 = col_of(run[-1].x1 - 0.5)
                if c1 > c0:
                    c_mid = col_of((run[0].x0 + run[-1].x1) / 2.0)
                    taken = {h for k, h in enumerate(homes) if k != n_run}
                    overlap = [c for c in range(c0, c1 + 1) if c not in taken
                               and min(run[-1].x1, bounds[c + 1]) - max(run[0].x0, bounds[c]) >= 3.0]
                    if len(overlap) <= 1:
                        c0 = c1 = overlap[0] if overlap else c_mid
                    else:
                        c0, c1 = overlap[0], overlap[-1]
                if c0 == c1 and r < head_n:
                    cx = (run[0].x0 + run[-1].x1) / 2.0
                    for pa, pb in split_parents:
                        alone = not any(o is not run and pa < (o[0].x0 + o[-1].x1) / 2.0 < pb for o in runs)
                        if pa < cx < pb and alone and abs(cx - (pa + pb) / 2.0) <= 0.1 * (pb - pa):
                            c0, c1 = col_of(pa + 1.0), col_of(pb - 1.0)
                text = join_words([w.markup if w.markup is not None else w.text for w in run])
                plain = join_words([w.text for w in run])
                heavy = all(getattr(w, "bold", False) for w in run)
                cell = grid[r][c0]
                if cell is None:
                    cell = {"row": r, "col": c0, "rowspan": rowspan, "colspan": c1 - c0 + 1,
                            "text": plain, "bbox": bbox_of(run), "bold": heavy}
                    if text != plain:
                        cell["markup"] = text
                    cells.append(cell)
                    for rr in range(r, min(n_rows, r + rowspan)):
                        for c in range(c0, c1 + 1):
                            if grid[rr][c] is None:
                                grid[rr][c] = cell
                else:
                    # a second text line inside the same cell
                    if "markup" in cell or text != plain:
                        cell["markup"] = (cell.get("markup", cell["text"]) + " " + text).strip()
                    cell["text"] = (cell["text"] + " " + plain).strip()
                    cell["bbox"] = _union(cell["bbox"], bbox_of(run))
                    cell["bold"] = cell.get("bold", False) and heavy

    for r, band in enumerate(bands):
        for span_words, k in band[3]:
            place(span_words, r, k)
        place(band[2], r, 1)

    # --- merged cells in a ruled grid: a missing rule piece joins two cells
    if kind == "grid" and method.startswith("vertical rules"):
        for r in range(n_rows - 1):
            lo, hi = bands[r][1] - 2.0, bands[r + 1][0] + 2.0
            if not any(lo <= h.y0 <= hi for h in hrules):
                continue        # no rule at all between these rows: nothing to compare against
            for c in range(n_cols):
                cx0, cx1 = bounds[c], bounds[c + 1]
                covered = any(lo <= h.y0 <= hi and min(h.x1, cx1) - max(h.x0, cx0) >= 0.6 * (cx1 - cx0)
                              for h in hrules)
                upper, lower = grid[r][c], grid[r + 1][c]
                if not covered and upper is not None and lower is None:
                    upper["rowspan"] += 1
                    grid[r + 1][c] = upper
        # the same across columns: a vertical rule that runs through most rows but stops
        # short of one row leaves the two cells of that row as one
        centres = [(b[0] + b[1]) / 2.0 for b in bands]
        open_at = {}
        for c in range(n_cols - 1):
            bx = bounds[c + 1]
            here = [v for v in vrules if abs(v.x0 - bx) <= 2.0]
            if not here:
                continue
            ruled = [any(v.y0 - 1.0 <= cy <= v.y1 + 1.0 for v in here) for cy in centres]
            if sum(ruled) >= 0.5 * n_rows:
                open_at[c] = [r for r in range(n_rows) if not ruled[r]]
        # A cell grows over every open bound next to it. The bounds are walked until nothing
        # changes: a text centred over five columns sits in the middle one and must reach the
        # first, which lies two bounds to its left.
        for _ in range(n_cols):
            changed = False
            for c, rows_open in open_at.items():
                for r in rows_open:
                    left_cell, right_cell = grid[r][c], grid[r][c + 1]
                    if left_cell is not None and right_cell is None:
                        left_cell["colspan"] = max(left_cell["colspan"], c + 2 - left_cell["col"])
                        grid[r][c + 1] = left_cell
                        changed = True
                    elif left_cell is None and right_cell is not None and right_cell["row"] == r:
                        right_cell["colspan"] += right_cell["col"] - c
                        right_cell["col"] = c
                        grid[r][c] = right_cell
                        changed = True
            if not changed:
                break

    # --- header rows
    header_rows = 0
    header_basis = ""
    if full_inner:
        mid = full_inner[0].y0
        header_rows = sum(1 for band in bands if (band[0] + band[1]) / 2.0 < mid)
        header_basis = "rows above the first inner rule"
        if header_rows == 0 or header_rows > max(1, n_rows // 2) or header_rows > 4:
            header_rows = 0
    if header_rows == 0:
        first = [w for w in bands[0][2]]
        rest = [w for band in bands[1:] for w in band[2]]
        if first and rest and (sum(1 for w in first if w.bold) >= 0.6 * len(first)
                               and sum(1 for w in rest if w.bold) < 0.3 * len(rest)):
            header_rows = 1
            header_basis = "first row is bold"
        else:
            header_rows = 1
            header_basis = "first row, by convention"
            issues.append("header rows were not marked by a rule or a bold font: the first row is assumed")
    for cell in cells:
        cell["header"] = cell["row"] < header_rows

    matrix = []
    for r in range(n_rows):
        line = []
        for c in range(n_cols):
            cell = grid[r][c]
            if cell is None:
                line.append("")
            elif cell["row"] == r and cell["col"] == c:
                line.append(cell["text"])
            else:
                line.append("")
        matrix.append(line)

    # --- rows that only name a group of rows
    # "Conditional" in the first column and nothing beside it, between two rules of the table or in bold type
    # where the rows under it are not: the label of the rows that follow, up to the next such label. It is
    # one cell across the table, and the table lists which rows it heads
    full_rules = sorted(r.y0 for r in hrules if r.length >= 0.9 * (x1 - x0))

    def ruled(a, b):
        return any(a - 1.5 <= y <= b + 1.5 for y in full_rules)

    labels = []
    for r in range(header_rows, n_rows - 1):
        cell = grid[r][0]
        if cell is None or cell["row"] != r or cell["rowspan"] != 1 or cell["colspan"] != 1 or not cell["text"] \
                or any(matrix[r][1:]) or not any(matrix[r + 1][1:]) and not any(matrix[r + 1]):
            continue
        between = r > 0 and ruled(bands[r - 1][1], bands[r][0]) and ruled(bands[r][1], bands[r + 1][0])
        under = [w for w in bands[r + 1][2]]
        heavy = cell.get("bold") and under and sum(1 for w in under if getattr(w, "bold", False)) < 0.5 * len(under)
        if between or heavy:
            labels.append(r)
    row_groups = []
    for k, r in enumerate(labels):
        last = (labels[k + 1] if k + 1 < len(labels) else n_rows) - 1
        if last <= r:
            continue        # a label with no row under it heads nothing
        cell = grid[r][0]
        cell["colspan"] = n_cols
        cell["group"] = True
        for c in range(n_cols):
            grid[r][c] = cell
        row_groups.append({"row": r, "label": cell["text"], "first_row": r + 1, "last_row": last})

    # --- cells in bold type: said where the table sets some of its values apart by it, not where a whole
    # table or its head is bold
    body = [c for c in cells if c["row"] >= header_rows and not c.get("group")]
    heavy_body = [c for c in body if c.get("bold")]
    keep_bold = bool(heavy_body) and len(heavy_body) <= 0.4 * len(body)
    for c in cells:
        if not (keep_bold and c.get("bold") and c["row"] >= header_rows and not c.get("group")):
            c.pop("bold", None)

    empty_first = [r for r in range(header_rows, n_rows) if not matrix[r][0] and any(matrix[r][1:])]
    if empty_first and row_method == "text rows":
        one = len(empty_first) == 1
        issues.append("%s %s %s an empty first cell: %s may continue the row above or belong to a row group" % (
            "row" if one else "rows", ", ".join(str(r + 1) for r in empty_first[:12]), "has" if one else "have",
            "it" if one else "each"))
    spans = sum(1 for c in cells if c["rowspan"] > 1 or c["colspan"] > 1)
    filled = sum(1 for r in matrix for v in r if v)
    confidence = "high" if method.startswith("vertical rules") else (
        "medium" if n_rows >= 3 and filled >= 0.5 * n_rows * n_cols else "low")
    return {
        "bbox": (x0, y0, x1, y1), "n_rows": n_rows, "n_cols": n_cols, "header_rows": header_rows,
        "header_basis": header_basis, "cells": cells, "rows": matrix,
        "column_method": method, "row_method": row_method, "merged_cells": spans,
        "column_bounds": [round(b, 1) for b in bounds], "issues": issues, "confidence": confidence,
        "row_groups": row_groups,
    }


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def to_markdown(table):
    """A GitHub-style table.

    Markdown has one header row and no merged cells. A header in several rows is flattened:
    each column gets the texts of the header cells above it, from top to bottom, so the label
    of a group stands over every one of its columns. In the body a merged cell keeps its text
    in the first cell it covers. The HTML form keeps every merge exactly.
    """
    rows = table["rows"]
    if not rows:
        return ""
    n = table["n_cols"]
    hdr = max(1, table.get("header_rows", 1))

    def esc(v):
        return v.replace("|", "\\|").replace("\n", " ")

    out = []
    parts = [[] for _ in range(n)]
    for cell in sorted(table.get("cells") or (), key=lambda c: (c["row"], c["col"])):
        if cell["row"] < hdr and cell["text"]:
            for c in range(cell["col"], min(n, cell["col"] + cell["colspan"])):
                if cell["text"] not in parts[c]:
                    parts[c].append(cell["text"])
    if any(parts):
        head = [" ".join(p) for p in parts]
    else:
        head = [" ".join(x for x in (rows[r][c] for r in range(min(hdr, len(rows)))) if x) for c in range(n)]
    out.append("| " + " | ".join(esc(v) for v in head) + " |")
    out.append("|" + "|".join([" --- "] * n) + "|")
    for row in rows[hdr:]:
        out.append("| " + " | ".join(esc(v) for v in row) + " |")
    return "\n".join(out)


def to_html(table):
    """HTML with rowspan and colspan, the form that keeps merged cells exactly."""
    n_rows, n_cols = table["n_rows"], table["n_cols"]
    at = {}
    covered = set()
    for cell in table["cells"]:
        at[(cell["row"], cell["col"])] = cell
        for r in range(cell["row"], cell["row"] + cell["rowspan"]):
            for c in range(cell["col"], cell["col"] + cell["colspan"]):
                if (r, c) != (cell["row"], cell["col"]):
                    covered.add((r, c))
    out = ["<table>"]
    for r in range(n_rows):
        out.append("  <tr>")
        for c in range(n_cols):
            if (r, c) in covered:
                continue
            cell = at.get((r, c))
            tag = "th" if r < table.get("header_rows", 0) else "td"
            if cell is None:
                out.append("    <%s></%s>" % (tag, tag))
                continue
            attrs = ""
            if cell["rowspan"] > 1:
                attrs += ' rowspan="%d"' % cell["rowspan"]
            if cell["colspan"] > 1:
                attrs += ' colspan="%d"' % cell["colspan"]
            out.append("    <%s%s>%s</%s>" % (tag, attrs, _html.escape(cell["text"]), tag))
        out.append("  </tr>")
    out.append("</table>")
    return "\n".join(out)


def to_csv(table):
    lines = []
    for row in table["rows"]:
        lines.append(",".join('"%s"' % v.replace('"', '""') for v in row))
    return "\n".join(lines)


def same_shape(a, b):
    """True when two tables on consecutive pages have matching column structure."""
    if a["n_cols"] != b["n_cols"]:
        return False
    wa = a["bbox"][2] - a["bbox"][0]
    wb = b["bbox"][2] - b["bbox"][0]
    return abs(wa - wb) <= 0.12 * max(wa, wb)
