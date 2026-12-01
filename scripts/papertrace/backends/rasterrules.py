"""Find ruling lines in a rendered page.

Poppler's text tool and OCR report no vector paths, so table rules are recovered from
pixels: a rule is a long, thin run of dark pixels. Works with plain bytes; no numpy.
"""
from __future__ import annotations

import re

from ..ir import Rule


def detect_rules(width, height, stride, data, dpi, page, dark=170, min_len_pt=24.0, max_thick_pt=3.0):
    """Rules in points for one gray page image."""
    scale = 72.0 / float(dpi)
    min_len = max(8, int(min_len_pt / scale))
    max_thick = max(2, int(round(max_thick_pt / scale)))
    table = bytes(1 if v < dark else 0 for v in range(256))
    pattern = re.compile(b"\x01{%d,}" % min_len)
    probe = b"\x01" * min_len

    rows = []
    for y in range(height):
        row = data[y * stride:y * stride + width].translate(table)
        if probe in row:
            rows.append((y, [(m.start(), m.end()) for m in pattern.finditer(row)]))
    h_rules = _merge_runs(rows, max_thick)

    cols = []
    marked = data.translate(table)
    for x in range(width):
        col = marked[x::stride][:height]
        if probe in col:
            cols.append((x, [(m.start(), m.end()) for m in pattern.finditer(col)]))
    v_rules = _merge_runs(cols, max_thick)

    out = []
    for pos, a, b in h_rules:
        out.append(Rule(a * scale, pos * scale, b * scale, pos * scale, "h", page))
    for pos, a, b in v_rules:
        out.append(Rule(pos * scale, a * scale, pos * scale, b * scale, "v", page))
    return out


def _merge_runs(lines, max_thick):
    """Merge runs on neighbouring scan lines into strokes; drop strokes that are too thick."""
    strokes = []   # [first, last, a, b]
    open_ = []
    prev_pos = None
    for pos, runs in lines:
        if prev_pos is not None and pos != prev_pos + 1:
            strokes.extend(open_)
            open_ = []
        nxt = []
        used = [False] * len(open_)
        for a, b in runs:
            hit = None
            for k, s in enumerate(open_):
                if used[k]:
                    continue
                overlap = min(b, s[3]) - max(a, s[2])
                if overlap >= 0.7 * min(b - a, s[3] - s[2]):
                    hit = k
                    break
            if hit is None:
                nxt.append([pos, pos, a, b])
            else:
                s = open_[hit]
                used[hit] = True
                nxt.append([s[0], pos, min(a, s[2]), max(b, s[3])])
        for k, s in enumerate(open_):
            if not used[k]:
                strokes.append(s)
        open_ = nxt
        prev_pos = pos
    strokes.extend(open_)
    out = []
    for first, last, a, b in strokes:
        if last - first + 1 <= max_thick:
            out.append(((first + last) / 2.0, a, b))
    return out
