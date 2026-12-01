"""Helpers shared by the backends."""
from __future__ import annotations

from ..ir import Rule
from ..textnorm import garble_ratio

BAR_MIN = 1.5       # a horizontal rule this short can still be the bar of a fraction


def add_rule(pd, x0, y0, x1, y1):
    """File a thin box as a ruling line of the page. Returns True when it was one.

    Rules of 8 pt and more go to pd.rules, where tables look for them. Shorter horizontal
    ones go to pd.bars: they are fraction bars and the bars over radicands.
    """
    w, h = x1 - x0, y1 - y0
    if h <= 2.5 and w >= 8:
        pd.rules.append(Rule(x0, (y0 + y1) / 2.0, x1, (y0 + y1) / 2.0, "h", pd.index))
    elif w <= 2.5 and h >= 8:
        pd.rules.append(Rule((x0 + x1) / 2.0, y0, (x0 + x1) / 2.0, y1, "v", pd.index))
    elif h <= 1.2 and w >= BAR_MIN and w > 2.0 * h:
        pd.bars.append(Rule(x0, (y0 + y1) / 2.0, x1, (y0 + y1) / 2.0, "h", pd.index))
    else:
        return False
    return True


def cluster_boxes(rects, W, H, cell=12.0, min_side=28.0, min_members=3, weights=None):
    """Group nearby boxes into regions with a coarse occupancy grid.

    Used to find figures drawn with vector paths: many small strokes close together.
    weights gives the number of strokes each box stands for (one path can hold many).
    """
    if not rects:
        return []
    if weights is None:
        weights = [1] * len(rects)
    nx = int(W // cell) + 2
    ny = int(H // cell) + 2
    grid = {}
    for idx, (x0, y0, x1, y1) in enumerate(rects):
        x0, y0 = max(0.0, x0), max(0.0, y0)
        x1, y1 = min(W, x1), min(H, y1)
        if x1 < x0 or y1 < y0:
            continue
        for gx in range(int(x0 // cell), min(nx, int(x1 // cell) + 1)):
            for gy in range(int(y0 // cell), min(ny, int(y1 // cell) + 1)):
                grid.setdefault((gx, gy), []).append(idx)
    seen = set()
    out = []
    for start in sorted(grid):
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        members = set()
        while stack:
            gx, gy = stack.pop()
            members.update(grid[(gx, gy)])
            for ddx in (-1, 0, 1):
                for ddy in (-1, 0, 1):
                    nb = (gx + ddx, gy + ddy)
                    if nb in grid and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
        x0 = max(0.0, min(rects[m][0] for m in members))
        y0 = max(0.0, min(rects[m][1] for m in members))
        x1 = min(W, max(rects[m][2] for m in members))
        y1 = min(H, max(rects[m][3] for m in members))
        if x1 - x0 >= min_side and y1 - y0 >= min_side and sum(weights[m] for m in members) >= min_members:
            out.append((x0, y0, x1, y1))
    return out


def classify_text_layer(pd, count, sample_text, image_area):
    """Set pd.text_layer and pd.method from what the page holds."""
    page_area = max(1.0, pd.width * pd.height)
    garble = garble_ratio(sample_text)
    if count == 0:
        pd.text_layer = "none"
    elif garble > 0.3:
        pd.text_layer = "garbled"
        pd.notes.append("text layer is unreadable: %.0f%% of characters carry no text" % (garble * 100))
    elif count < 40 and image_area / page_area > 0.5:
        pd.text_layer = "sparse"
    else:
        pd.text_layer = "text"
        if image_area / page_area > 0.85 and count > 200:
            pd.notes.append("text layer lies over a full-page image; it was probably made by OCR")
    pd.method = "text" if pd.text_layer == "text" else "none"
    pd.raw_chars = count


def attach_word_scripts(words):
    """Attach raised or lowered small words to the word they follow.

    For backends that report whole words with font-dependent box heights (poppler). A word
    counts as a script only when its box is clearly smaller than the row it sits beside
    and lies clearly above or below that row's band, so a regular word next to a tall math
    glyph is left alone. Returns a new list.
    """
    if len(words) < 2:
        return list(words)
    heights = sorted(w.height for w in words)
    typical = heights[len(heights) // 2]
    mains = sorted((i for i, w in enumerate(words) if w.height >= 0.85 * typical),
                   key=lambda i: (words[i].cy, words[i].x0))
    rows = []   # [cy, y0, y1, [indexes]]
    for i in mains:
        w = words[i]
        if rows and abs(w.cy - rows[-1][0]) <= 0.4 * w.height:
            row = rows[-1]
            row[3].append(i)
            n = len(row[3])
            row[0] += (w.cy - row[0]) / n
            row[1] += (w.y0 - row[1]) / n
            row[2] += (w.y1 - row[2]) / n
        else:
            rows.append([w.cy, w.y0, w.y1, [i]])
    alive = [True] * len(words)
    small = sorted((i for i, w in enumerate(words) if w.height < 0.85 * typical and len(w.text) <= 8),
                   key=lambda i: words[i].x0)
    for i in small:
        w = words[i]
        best = None
        for cy, ry0, ry1, members in rows:
            rh = ry1 - ry0
            if rh <= 0 or w.height > 0.82 * rh or abs(w.cy - cy) > 0.9 * rh:
                continue
            sup = w.y1 <= ry1 - 0.22 * rh and w.y0 >= ry0 - 0.5 * rh
            sub = w.y0 >= ry0 + 0.28 * rh and w.y1 <= ry1 + 0.5 * rh
            if not (sup or sub):
                continue
            for j in members:
                m = words[j]
                if not alive[j]:
                    continue
                gap = w.x0 - m.x1
                if -0.25 * rh <= gap <= 0.35 * rh:
                    score = abs(gap) + abs(w.cy - cy)
                    if best is None or score < best[0]:
                        best = (score, j, sup)
        if best is None:
            continue
        _, j, sup = best
        m = words[j]
        mark = "^{%s}" % w.text if sup else "_{%s}" % w.text
        m.markup = (m.markup if m.markup is not None else m.text) + mark
        m.text = m.text + w.text
        m.x1 = max(m.x1, w.x1)
        m.y0 = min(m.y0, w.y0)
        m.y1 = max(m.y1, w.y1)
        alive[i] = False
    return [w for k, w in enumerate(words) if alive[k]]
