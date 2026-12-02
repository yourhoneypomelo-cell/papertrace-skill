"""From a PDF file to the document model: extraction, OCR, layout, roles, structures."""
from __future__ import annotations

import hashlib
import os
import re
import time

from . import __version__, backends, classify, envprobe, formula, tables
from .backends import ocr as ocr_mod
from .ir import PdfError, Region, bbox_of, rbox
from .layout import (Block, Params, Placeholder, body_size, column_of, detect_furniture, formula_line, frame_rules,
                     group_blocks, line_like, lines_of_leaf, merge_gutters, reading_leaves, refine_columns, rows_of)
from .textnorm import (cjk_ratio, count_words, ends_sentence, join_lines, join_words, norm_key, set_document_words,
                       snippet, units_of, unmarked, word_units)

FLOW_ROLES = ("paragraph", "abstract", "list_item")


class Run:
    """Clock, log and limits of one parsing run."""

    def __init__(self, workdir, time_budget=420.0, log=None):
        self.t0 = time.time()
        self.deadline = self.t0 + float(time_budget)
        self.workdir = workdir
        self.events = []
        self.stages = {}
        self._log = log

    def log(self, msg):
        line = "[%6.1fs] %s" % (time.time() - self.t0, msg)
        self.events.append(line)
        if self._log:
            self._log(line)

    def left(self):
        return self.deadline - time.time()

    def stage(self, name, started):
        self.stages[name] = round(time.time() - started, 2)


def file_facts(path):
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        head = fh.read(2048)
        h.update(head)
        size += len(head)
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return {"file": os.path.basename(path), "path": path, "bytes": size, "sha256": h.hexdigest(),
            "pdf_header": b"%PDF-" in head[:1024]}


def extract_with_fallback(path, run, password=None, prefer=None):
    """Try the backends in order. Returns (DocData, list of attempts)."""
    names = backends.available()
    if prefer:
        prefer = backends.ALIASES.get(prefer.lower(), prefer.lower())
        if prefer in names:
            names = [prefer] + [n for n in names if n != prefer]
    attempts = []
    if not names:
        raise PdfError("no_backend", "no PDF text tool is available: install PyMuPDF, pdfminer.six, pypdf or poppler")
    best = None
    fatal = None
    for name in names:
        started = time.time()
        try:
            kwargs = {"password": password, "deadline": run.deadline - 30}
            if name == "poppler":
                kwargs["workdir"] = run.workdir
            data = backends.get(name).extract(path, **kwargs)
        except PdfError as exc:
            attempts.append({"backend": name, "ok": False, "code": exc.code, "message": exc.message})
            run.log("backend %s: %s" % (name, exc.message))
            if exc.code == "encrypted":
                fatal = exc
                break
            if fatal is None or exc.code != "open_failed":
                fatal = exc
            continue
        except Exception as exc:
            attempts.append({"backend": name, "ok": False, "code": "error",
                             "message": "%s: %s" % (type(exc).__name__, exc)})
            run.log("backend %s crashed: %s: %s" % (name, type(exc).__name__, exc))
            continue
        bad = sum(1 for p in data.pages if p.text_layer == "garbled")
        chars = sum(p.raw_chars for p in data.pages)
        attempts.append({"backend": name, "ok": True, "pages": len(data.pages), "characters": chars,
                         "garbled_pages": bad, "seconds": round(time.time() - started, 2)})
        run.log("backend %s: %d pages, %d characters, %d garbled pages" % (name, len(data.pages), chars, bad))
        if best is None or (bad < best[1] and chars >= 0.5 * best[2]):
            best = (data, bad, chars)
        if bad == 0 or bad < 0.3 * max(1, len(data.pages)):
            break
    if best is None:
        raise fatal or PdfError("open_failed", "no backend could read the file")
    return best[0], attempts


def _merge_regions(regions):
    """Union of regions that overlap or touch."""
    boxes = [[g.x0, g.y0, g.x1, g.y1, g.kind] for g in regions]
    changed = True
    while changed:
        changed = False
        out = []
        for b in boxes:
            for o in out:
                if b[0] <= o[2] + 3 and o[0] <= b[2] + 3 and b[1] <= o[3] + 3 and o[1] <= b[3] + 3:
                    o[0], o[1] = min(o[0], b[0]), min(o[1], b[1])
                    o[2], o[3] = max(o[2], b[2]), max(o[3], b[3])
                    if b[4] != o[4]:
                        o[4] = "image+drawing"
                    changed = True
                    break
            else:
                out.append(list(b))
        boxes = out
    return boxes


def _long_runs(rows, S):
    """Rows that hold a run of seven or more words set with normal word spacing.

    Counted in words as a reader counts them: a line of Chinese is one piece to the tool that read it."""
    n = 0
    for r in rows:
        run = best = word_units(r[0].text) if r and r[0].size >= 0.75 * S else 1
        for a, b in zip(r, r[1:]):
            if b.x0 - a.x1 < 0.8 * max(a.size, b.size) and min(a.size, b.size) >= 0.75 * S:
                run += word_units(b.text)
                best = max(best, run)
            else:
                run = word_units(b.text) if b.size >= 0.75 * S else 1
                best = max(best, run)
        if best >= 7:
            n += 1
    return n


def _drawn_extent(inside, words, box):
    """Top and bottom of a picture as far as the page shows it: (y0, y1).

    The box that a file gives for a picture is that of the whole picture, also when the page shows only a
    part of it. A line of text that runs across the side of such a box, with no more than a word space
    where it crosses, is not printed on the picture: the picture ends before that line. A line of text is
    six words or more set with word spaces; the label of a diagram that reaches over the side of a picture
    ("RoI pooling") is shorter and moves nothing. Only lines in the upper or lower third of the box move
    its edge; a line across the middle leaves it as it is.
    """
    x0, y0, x1, y1 = box
    height = y1 - y0
    ids = {id(w) for w in inside}
    top, bottom = y0, y1
    for row in rows_of(inside):
        size = max(w.size for w in row)
        line = sorted((w for w in words if abs(w.base - row[0].base) <= 0.3 * size), key=lambda w: w.x0)
        # the run of words, set with word spaces, that the words inside the box are part of
        k = next(i for i, w in enumerate(line) if id(w) in ids)
        lo = hi = k
        while lo > 0 and line[lo].x0 - line[lo - 1].x1 <= 1.0 * size:
            lo -= 1
        while hi + 1 < len(line) and line[hi + 1].x0 - line[hi].x1 <= 1.0 * size:
            hi += 1
        run = line[lo:hi + 1]
        if len(run) < 6 or all(id(w) in ids for w in run):
            continue
        ry0, ry1 = min(w.y0 for w in row), max(w.y1 for w in row)
        mid = (ry0 + ry1) / 2.0
        if y1 - mid <= height / 3.0:
            bottom = min(bottom, ry0 - 0.5)
        elif mid - y0 <= height / 3.0:
            top = max(top, ry1 + 0.5)
    return top, bottom


def _label_like(b, S):
    """A block that reads as a label inside a figure rather than as running text."""
    if b.ref is not None:
        return False
    if b.size <= 0.7 * S and b.role in ("paragraph", "equation", "list_item", "front_matter", "code",
                                        "reference", "footnote"):
        return True       # type far smaller than the body is drawn inside a graphic
    if b.role not in ("paragraph", "equation", "list_item", "front_matter", "code"):
        return False
    if b.role == "equation" and b.flags.get("number"):
        return False
    n = count_words(b.text)
    if b.size <= 0.9 * S and n <= 40:
        return True
    return n <= 8 and not (ends_sentence(b.text) and n >= 4)


def _formula_bars(pd, page_tables, figures):
    """Horizontal rules that can be fraction bars: those outside the tables and figures of the page."""
    boxes = [t["bbox"] for t in page_tables] + [f["bbox"] for f in figures]
    out = []
    for r in list(pd.bars) + [r for r in pd.rules if r.orient == "h"]:
        cx = (r.x0 + r.x1) / 2.0
        if not any(b[0] - 1.0 <= cx <= b[2] + 1.0 and b[1] - 1.0 <= r.y0 <= b[3] + 1.0 for b in boxes):
            out.append(r)
    return out[:20000]


def layout_page(pd, P, furniture_ids, doc_gutters):
    """Blocks of one page in reading order, plus its tables, figures and gutters."""
    S = P.S
    words = [w for w in pd.words if id(w) not in furniture_ids]
    page_area = max(1.0, pd.width * pd.height)
    figures = []
    claimed = set()
    drawings = []
    for x0, y0, x1, y1, kind in _merge_regions(pd.regions):
        area = (x1 - x0) * (y1 - y0)
        if area > 0.6 * page_area or min(x1 - x0, y1 - y0) < 36 or area < 3600:
            continue
        if y1 <= 0.07 * pd.height or y0 >= 0.94 * pd.height:
            continue
        inside = [w for w in words if x0 - 1 <= w.cx <= x1 + 1 and y0 - 1 <= w.cy <= y1 + 1]
        if inside and "image" in kind:
            # a picture that the page shows only in part: its box ends where a line of the text crosses it
            top, bottom = _drawn_extent(inside, words, (x0, y0, x1, y1))
            if (top, bottom) != (y0, y1) and bottom - top >= 36:
                y0, y1 = top, bottom
                inside = [w for w in inside if y0 - 1 <= w.cy <= y1 + 1]
        rows = rows_of(inside) if inside else []
        if _long_runs(rows, S) >= max(4, 0.3 * len(rows)):
            continue      # running text with graphics around it, not labels of a figure
        figures.append({"bbox": (x0, y0, x1, y1), "kind": kind, "labels": inside, "page": pd.index})
        drawings.append(Region(x0, y0, x1, y1, kind, pd.index))
        claimed.update(id(w) for w in inside)
    free = [w for w in words if id(w) not in claimed]

    page_tables = []
    for reg in tables.find_ruled_regions(pd, S, drawings, free):
        x0, y0, x1, y1 = reg["bbox"]
        inside = [w for w in free if x0 - 3 <= w.cx <= x1 + 3 and y0 - 1 <= w.cy <= y1 + 1]
        t = tables.build_table(inside, reg["bbox"], reg["hrules"], reg["vrules"], S, reg["kind"])
        if t is None:
            continue
        t["page"] = pd.index
        t["source"] = "rules"
        t["rule_count"] = reg["rule_count"]
        page_tables.append(t)
        claimed.update(id(w) for w in inside)
    free = [w for w in words if id(w) not in claimed]

    items = list(free)
    for f in figures:
        items.append(Placeholder(("figure", f), f["bbox"][0], f["bbox"][1], f["bbox"][2], f["bbox"][3], pd.index))
    for t in page_tables:
        items.append(Placeholder(("table", t), t["bbox"][0], t["bbox"][1], t["bbox"][2], t["bbox"][3], pd.index))

    P.gutters = list(doc_gutters)
    leaves, found = reading_leaves(items, P)
    lines = []
    for n, (leaf_words, col) in enumerate(leaves):
        lines.extend(lines_of_leaf(leaf_words, col, pd.index, P, n))
    refine_columns(lines)
    try:
        # the rows that one formula occupies (numerator, bar, denominator, limits) become one line
        lines = formula.join_stacked(lines, _formula_bars(pd, page_tables, figures), P,
                                     lambda ws, like: line_like(ws, like, P))
    except Exception as exc:        # the lines are still there as they were read
        pd.notes.append("formula rows not joined: %s: %s" % (type(exc).__name__, exc))
    blocks = group_blocks(lines, P)
    gutters = merge_gutters(found + [g for g in P.used if not any(
        min(g[1], f[1]) - max(g[0], f[0]) > 0 for f in found)])
    for b in blocks:
        b.column = column_of(b, gutters)
        if b.ref is not None:
            kind, obj = b.ref
            b.role = kind
            obj["block"] = b
    return blocks, page_tables, figures, gutters, len(leaves)


def collect_gutters(pages, P, furniture):
    """Column gutters that tall text regions show, pooled over the document."""
    seen = []
    for pd in pages:
        words = [w for w in pd.words if id(w) not in furniture.get(pd.index, ())]
        if units_of(words) < 30:
            continue
        P.gutters = []
        _, found = reading_leaves(words, P)
        for g in merge_gutters(found):
            seen.append((pd.index, g))
    clusters = []
    for page, g in seen:
        c = (g[0] + g[1]) / 2.0
        for cl in clusters:
            if abs(cl["c"] - c) <= 8.0:
                cl["pages"].add(page)
                cl["g0"] = max(cl["g0"], g[0])
                cl["g1"] = min(cl["g1"], g[1])
                break
        else:
            clusters.append({"c": c, "g0": g[0], "g1": g[1], "pages": {page}})
    need = 1 if len(pages) <= 2 else 2
    out = []
    for cl in clusters:
        if len(cl["pages"]) >= need and cl["g1"] - cl["g0"] >= 0.4 * P.min_gap_x:
            out.append((cl["g0"], cl["g1"]))
    return out


def _seg_count(line, S):
    n = 1
    for a, b in zip(line.words, line.words[1:]):
        if b.x0 - a.x1 >= max(1.0 * S, 8.0):
            n += 1
    return n


def _tabular_block(b, S):
    if b.ref is not None or b.role not in ("paragraph", "list_item", "equation", "front_matter"):
        return False
    counts = [_seg_count(l, S) for l in b.lines]
    return sum(1 for c in counts if c >= 2) >= 0.6 * len(counts)


def caption_side(page_info):
    """Where captions sit in this document: {'table': 'over'|'under', 'figure': 'over'|'under'}.

    Journals differ (table captions over the table, or under it as in CVPR papers), and a
    caption that lies between two tables is ambiguous on its own. Counting, over the whole
    document, how many captions have a region directly below against directly above settles
    it; without evidence the usual convention is used: over for tables, under for figures.
    """
    votes = {"table": [0, 0], "figure": [0, 0]}
    for info in page_info:
        for cap in info["blocks"]:
            kind = "table" if cap.role == "table_caption" else "figure" if cap.role == "figure_caption" else None
            if kind is None:
                continue
            regions = info["tables"] if kind == "table" else info["figures"]
            over = under = False
            for obj in regions:
                x0, y0, x1, y1 = obj["bbox"]
                if min(cap.x1, x1) - max(cap.x0, x0) < 0.3 * min(cap.x1 - cap.x0, x1 - x0):
                    continue
                if -6 <= y0 - cap.y1 <= 30:
                    over = True
                if -6 <= cap.y0 - y1 <= 30:
                    under = True
            if over != under:
                votes[kind][0 if over else 1] += 1
    side = {}
    side["table"] = "under" if votes["table"][1] > votes["table"][0] else "over"
    side["figure"] = "over" if votes["figure"][0] > votes["figure"][1] else "under"
    side["votes"] = votes
    return side


_CELL_VALUE = re.compile(r"^[\s$~<>\u2264\u2265\u00b1+\u2212\u2013-]*\(?\d\S{0,14}(?:\s\S{1,10}){0,3}$|^[-\u2013\u2014\u2212]+$")


def _values_table(t):
    """True when a ruled region holds rows of values, as a table does, not the labelled boxes of a diagram.

    Three rows or more of two columns or more, most cells filled, and in most rows below the head a
    number, a percentage or a dash in a column after the first.
    """
    if t.get("n_rows", 0) < 3 or t.get("n_cols", 0) < 2 or t.get("confidence") not in ("high", "medium"):
        return False
    rows = t.get("rows") or []
    if sum(1 for r in rows for v in r if v) < 0.6 * t["n_rows"] * t["n_cols"]:
        return False
    body = rows[max(1, t.get("header_rows", 1)):]
    valued = sum(1 for r in body if any(_CELL_VALUE.match(v) for v in r[1:] if v))
    return len(body) >= 2 and valued >= 0.6 * len(body)


def attach_floats(blocks, page_tables, figures, pd, P, run, path, password, side):
    """Join captions with their tables and figures; rebuild unruled and image tables.

    Returns the new block list of the page.
    """
    S = P.S
    caps = [b for b in blocks if b.role in ("figure_caption", "table_caption", "algorithm_caption")]
    used_regions = set()

    def nearest(cap, cands, caption_over):
        best = None
        for obj in cands:
            if id(obj) in used_regions:
                continue
            x0, y0, x1, y1 = obj["bbox"]
            overlap = min(cap.x1, x1) - max(cap.x0, x0)
            if overlap < 0.3 * min(cap.x1 - cap.x0, x1 - x0):
                continue
            under = cap.y0 - y1        # caption under the region
            over = y0 - cap.y1         # caption over the region
            if -6 <= under <= 70:
                d = under + (200 if caption_over else 0)
            elif -6 <= over <= 50:
                d = over + (0 if caption_over else 200)
            else:
                continue
            if best is None or d < best[0]:
                best = (d, obj)
        return best[1] if best else None

    table_over = side.get("table", "over") == "over"
    figure_over = side.get("figure", "under") == "over"
    for cap in caps:
        if cap.role == "table_caption":
            t = nearest(cap, page_tables, table_over)
            if t is not None:
                used_regions.add(id(t))
                t["caption"] = cap
                continue
            img = nearest(cap, [f for f in figures if "image" in f["kind"]], table_over)
            if img is not None:
                used_regions.add(id(img))
                img["as_table"] = cap
                continue
            cap.flags["unruled"] = True
        elif cap.role == "figure_caption":
            f = nearest(cap, figures, figure_over)
            if f is not None:
                used_regions.add(id(f))
                f["caption"] = cap
            else:
                t = nearest(cap, page_tables, figure_over)
                if t is not None and t.get("rule_count", 9) <= 2 and t.get("confidence") != "high" \
                        and not _values_table(t):
                    # two rules around a few labels under a figure caption: not a table
                    used_regions.add(id(t))
                    t["is_figure"] = cap

    out = list(blocks)

    # text printed inside a figure (axis ticks, legends, box labels) sits just above the caption
    for cap in [c for c in caps if c.role == "figure_caption"]:
        if cap not in out:
            continue
        fig = next((f for f in figures if f.get("caption") is cap), None)
        idx = out.index(cap)
        taken = []
        top_limit = (fig["bbox"][1] - 24.0) if fig is not None else cap.y0 - 0.55 * pd.height
        k = idx - 1
        while k >= 0:
            b = out[k]
            if b.page != cap.page or b.y1 > cap.y0 + 3 or cap.y0 - b.y1 > 0.75 * pd.height:
                break
            if b.y0 < top_limit and b.ref is None and b.size > 0.9 * S:
                break       # body-size text above the graphic is text, not a label
            if min(b.x1, max(cap.x1, cap.col_x1)) - max(b.x0, min(cap.x0, cap.col_x0)) <= 0:
                break
            if b.ref is not None and b.ref[0] == "figure" and (b.ref[1] is fig or b.ref[1].get("caption") is None):
                if b.ref[1] is not fig:
                    other = b.ref[1]
                    if fig is None:
                        fig = other
                        fig["caption"] = cap
                        used_regions.add(id(fig))
                        top_limit = min(top_limit, fig["bbox"][1] - 24.0)
                    else:
                        fig["bbox"] = _union_box(fig["bbox"], other["bbox"])
                        fig["labels"] = list(fig.get("labels") or []) + list(other.get("labels") or [])
                        figures.remove(other)
                        out.pop(k)
                        idx -= 1
                k -= 1
                continue
            if b.ref is not None and b.ref[0] == "table" and b.ref[1].get("caption") is None \
                    and fig is None and not taken and _values_table(b.ref[1]):
                # rows of values between rules and no graphic: a table that its paper calls a figure. It stays
                # a table, with the caption of the figure, and is listed among the figures as well
                t = b.ref[1]
                t["caption"] = cap
                t["captioned_as"] = "figure"
                fig = {"bbox": t["bbox"], "kind": "table", "labels": [], "page": pd.index, "caption": cap,
                       "block": None, "table": t,
                       "label_text": " | ".join(" ".join(c for c in row if c) for row in t["rows"])}
                figures.append(fig)
                used_regions.add(id(fig))
                break
            if b.ref is not None and b.ref[0] == "table" and b.ref[1].get("caption") is None:
                # ruled boxes with labels inside a diagram look like a small table; they are the figure
                t = b.ref[1]
                extra = " | ".join(" ".join(c for c in row if c) for row in t["rows"])
                if fig is None:
                    fig = {"bbox": t["bbox"], "kind": "drawing", "labels": [], "page": pd.index,
                           "caption": cap, "block": None}
                    figures.append(fig)
                    used_regions.add(id(fig))
                else:
                    fig["bbox"] = _union_box(fig["bbox"], t["bbox"])
                fig["label_text_extra"] = (fig.get("label_text_extra", "") + " | " + extra).strip(" |")
                page_tables.remove(t)
                out.pop(k)
                idx -= 1
                k -= 1
                continue
            if _label_like(b, S):
                taken.append(b)
                k -= 1
                continue
            if fig is not None and b.ref is None and b.role == "equation" and len(b.lines) <= 3 \
                    and not b.flags.get("number") \
                    and min(b.y1, fig["bbox"][3]) - max(b.y0, fig["bbox"][1]) >= 0.7 * (b.y1 - b.y0):
                # symbols at the height of the graphic itself, beside it or across it: the labels of a drawing
                # whose box is narrower than what is drawn ("x_T → ... → x_0" along a chain of nodes)
                taken.append(b)
                k -= 1
                continue
            break
        if not taken:
            if fig is not None and fig.get("block") is not None:
                blk = fig["block"]
                blk.x0, blk.y0, blk.x1, blk.y1 = fig["bbox"]
            continue
        label_words = [w for b in taken for l in b.lines for w in l.words]
        if fig is None:
            fig = {"bbox": bbox_of(label_words), "kind": "labels only", "labels": [], "page": pd.index,
                   "caption": cap, "block": None}
            figures.append(fig)
        fig["labels"] = list(fig.get("labels") or []) + label_words
        fig["bbox"] = _union_box(fig["bbox"], bbox_of(label_words))
        for b in taken:
            out.remove(b)
        blk = fig.get("block")
        if blk is not None:
            blk.x0, blk.y0, blk.x1, blk.y1 = fig["bbox"]

    # unruled tables: aligned text lines next to a table caption
    for cap in [c for c in caps if c.flags.get("unruled")]:
        if cap not in out:
            continue
        idx = out.index(cap)
        picked = []
        if table_over:
            seq = out[idx + 1:]
            last_y = cap.y1
        else:
            seq = out[:idx][::-1]
            last_y = cap.y0
        for b in seq:
            if b.page != cap.page:
                break
            if table_over and (b.y0 < cap.y1 - 2 or b.y0 - last_y > 3.2 * S):
                break
            if not table_over and (b.y1 > cap.y0 + 2 or last_y - b.y1 > 3.2 * S):
                break
            if min(b.x1, cap.col_x1) - max(b.x0, cap.col_x0) <= 0:
                break
            if _tabular_block(b, S) or (len(b.lines) == 1 and len(b.text) <= 60 and picked and b.role == "paragraph"
                                        and not ends_sentence(b.text)):
                picked.append(b)
                last_y = b.y1 if table_over else b.y0
            else:
                break
        while picked and not _tabular_block(picked[-1], S):
            picked.pop()
        if not table_over:
            picked.reverse()
        rows = sum(len(b.lines) for b in picked)
        if rows < 2:
            cap.flags["table_not_found"] = True
            continue
        ws = [w for b in picked for l in b.lines for w in l.words]
        box = bbox_of(ws)
        t = tables.build_table(ws, box, [], [], S, "stream")
        if t is None:
            cap.flags["table_not_found"] = True
            continue
        t["page"] = cap.page
        t["source"] = "alignment"
        t["caption"] = cap
        first = Block([picked[0].lines[0]], cap.page)
        first.x0, first.y0, first.x1, first.y1 = box
        first.role = "table"
        first.ref = ("table", t)
        first.column = picked[0].column
        t["block"] = first
        pos = out.index(picked[0])
        for b in picked:
            out.remove(b)
        out.insert(pos, first)
        page_tables.append(t)

    # tables that are pictures: read the picture with OCR when possible
    for f in list(figures):
        cap = f.get("as_table")
        if cap is None:
            continue
        t = None
        note = "the table is an image; its cells were not read"
        if ocr_mod.available() and run.left() > 60:
            lang = ocr_mod.pick_language(cap.text)
            ws, info = ocr_mod.ocr_page(path, pd.index, password, run.workdir, lang, clip=f["bbox"], retry=False)
            if len(ws) >= 4:
                t = tables.build_table(ws, f["bbox"], [], [], S, "stream")
                if t is not None:
                    t["source"] = "ocr of an image"
                    t["ocr"] = info
                    note = "the table is an image; its cells were read by OCR (mean confidence %.0f)" % info.get("mean_conf", 0)
        if t is None:
            t = {"bbox": f["bbox"], "n_rows": 0, "n_cols": 0, "header_rows": 0, "cells": [], "rows": [],
                 "issues": [], "confidence": "none", "source": "image", "column_method": "none",
                 "row_method": "none", "merged_cells": 0, "header_basis": ""}
        t["issues"].append(note)
        t["page"] = pd.index
        t["caption"] = cap
        t["block"] = f.get("block")
        if t["block"] is not None:
            t["block"].role = "table"
            t["block"].ref = ("table", t)
        figures.remove(f)
        page_tables.append(t)

    # ruled regions under a figure caption become part of that figure
    for t in list(page_tables):
        cap = t.get("is_figure")
        if cap is None:
            continue
        page_tables.remove(t)
        f = {"bbox": t["bbox"], "kind": "drawing", "labels": [], "page": pd.index, "caption": cap,
             "block": t.get("block"), "label_text": " ".join(" ".join(r) for r in t["rows"])}
        if f["block"] is not None:
            f["block"].role = "figure"
            f["block"].ref = ("figure", f)
        figures.append(f)

    # small notes right under a table
    for t in page_tables:
        x0, y0, x1, y1 = t["bbox"]
        for b in out:
            if b.role in ("paragraph", "footnote", "list_item") and b.page == pd.index and 0 <= b.y0 - y1 <= 2.5 * S \
                    and min(b.x1, x1) - max(b.x0, x0) > 0 and b.size <= 0.97 * S:
                if re.match(r"^(Notes?|NOTE|Source|注|\^\{|[a-z*\u2217\u2020\u2021]\s|\d\s)", b.markup or b.text):
                    b.role = "table_note"
                    b.basis = "small type directly under the table"
                    t.setdefault("notes", []).append(b)
    return out


def _equation_fragment(b, S):
    """A few symbols set apart from the column: a numerator, a denominator or a limit."""
    if b.ref is not None or b.role not in ("paragraph", "equation", "list_item"):
        return False
    if len(b.lines) > 2 or len(b.text) > 14 or b.size > 1.02 * S:
        return False
    if re.search(r"[A-Za-z]{5,}", b.text):
        return False
    return b.x0 - b.col_x0 >= 1.2 * b.size


def _number_only(b):
    """A block that holds nothing but an equation number, such as "(1)"."""
    return b.ref is None and len(b.lines) == 1 and classify.EQNUM_RE.match(b.text.strip()) is not None


def _formula_only(b):
    """One or two lines of text that hold a formula and no prose: the first row of an aligned
    equation starts at the left edge of the column and reads as a line of text."""
    return (b.ref is None and b.role == "paragraph" and len(b.lines) <= 2
            and all(formula_line(l) for l in b.lines))


def merge_caption_pairs(blocks, S):
    """One caption for a table or figure whose caption is printed in two languages.

    A journal in Chinese prints "表 2 ..." and under it "Table 2 ...": two blocks, each beginning with a label,
    of which only one can take the table; the other was reported as a caption without a table. Two captions of
    one kind, one directly under the other, with the same number and labels in two languages, are one caption.
    """
    out = []
    for b in blocks:
        prev = out[-1] if out else None
        if prev is not None and b.role == prev.role and b.role in ("table_caption", "figure_caption") \
                and b.page == prev.page and b.ref is None and prev.ref is None \
                and 0 < b.lines[0].base - prev.lines[-1].base <= 2.4 * S and not prev.flags.get("label_other"):
            first, second = prev.flags.get("label") or "", b.flags.get("label") or ""
            n1, n2 = re.search(r"\d+", first), re.search(r"\d+", second)
            if n1 and n2 and n1.group(0) == n2.group(0) and (cjk_ratio(first) > 0) != (cjk_ratio(second) > 0):
                merged = Block(prev.lines + b.lines, b.page)
                merged.column = prev.column
                merged.role = prev.role
                merged.flags.update(prev.flags)
                merged.flags["label_other"] = second
                merged.basis = "%s; printed a second time as '%s'" % (prev.basis, second)
                out[-1] = merged
                continue
        out.append(b)
    return _join_caption_lines(out, S)


def _join_caption_lines(blocks, S):
    """The lines of one caption that OCR split, and then filed the last of them as footnotes.

    On a scan the lines of a caption sit a few points apart and none of them begins with a footnote
    mark. A real footnote begins with its mark, or stands further down the page."""
    out = []
    for b in blocks:
        prev = out[-1] if out else None
        ocr = prev is not None and any(getattr(w, "conf", -1) >= 0 for line in prev.lines for w in line.words)
        gap = b.lines[0].y0 - prev.lines[-1].y1 if prev is not None and prev.lines and b.lines else 99
        mark = classify.FOOT_MARK.match((b.markup or b.text).strip()) if prev is not None and b.ref is None else None
        if (ocr and prev.role in ("figure_caption", "table_caption", "algorithm_caption")
                and b.page == prev.page and b.ref is None and prev.ref is None
                and b.role in ("paragraph", "list_item", "footnote")
                and 0 <= gap <= 0.55 * max(S, 1.0) and mark is None
                and not classify.caption_info(b, S)):
            merged = Block(prev.lines + b.lines, b.page)
            merged.column = prev.column
            merged.role = prev.role
            merged.flags.update(prev.flags)
            merged.basis = (prev.basis or "") + "; the following lines are the rest of the caption"
            out[-1] = merged
            continue
        out.append(b)
    return out


def attach_lone_numbers(blocks, P):
    """An equation number left as a block of its own beside an equation that has none, with other blocks between
    them in the reading order: the matrix of formula (16) of buct-16470 runs across both columns, its number
    stands at its lower right corner, and the caption of a figure and a paragraph were read in between. The
    number goes to the equation whose right side it stands at, within its height or just under it."""
    S = P.S
    hosts = [b for b in blocks if b.role == "equation" and not b.flags.get("number") and b.ref is None]
    out = list(blocks)
    for b in blocks:
        if b.role == "equation" or not _number_only(b):
            continue
        host = next((e for e in hosts if e.page == b.page and (
            classify.beside_number(e, b)
            or (0 <= b.y0 - e.y1 <= 0.6 * S and b.x0 > (e.x0 + e.x1) / 2.0 and b.x1 >= e.x1 - S))), None)
        if host is None:
            continue
        merged = Block(host.lines + b.lines, host.page)
        merged.column = host.column
        merged.role = "equation"
        number, body = classify.equation_body(merged)
        merged.flags["number"] = number
        merged.flags["body"] = body
        merged.basis = "equation number (%s) at the right of the formula, read apart from it, %s" % (number, host.basis)
        out[out.index(host)] = merged
        out.remove(b)
        hosts.remove(host)
    return out


def merge_equation_parts(blocks, P):
    """Join the pieces of one displayed equation that the line builder left apart.

    A fraction or a sum with limits occupies several baselines, so its numerator and
    denominator arrive as tiny blocks right above and below the main line.
    """
    S = P.S
    out = []
    for b in blocks:
        prev = out[-1] if out else None
        if prev is not None and prev.page == b.page and prev.ref is None and b.ref is None:
            gap = b.y0 - prev.y1
            # the parts overlap in height when a limit or an equation number hangs between two lines
            near = -1.6 * S <= gap <= 0.9 * S
            close_x = min(prev.x1, b.x1) - max(prev.x0, b.x0) > -3.0 * S
            eq_prev, eq_b = prev.role == "equation", b.role == "equation"
            # an equation number stands at the right edge of the column, however short the formula is
            if (eq_prev and _number_only(b)) or (eq_b and _number_only(prev)):
                close_x = True
            if eq_prev and _number_only(b) and classify.beside_number(prev, b):
                near = True
            if near and close_x and ((eq_prev and (eq_b or _equation_fragment(b, S) or _number_only(b)
                                                   or _formula_only(b)))
                                     or (eq_b and (_equation_fragment(prev, S) or _number_only(prev)
                                                   or _formula_only(prev)))):
                if eq_prev and eq_b and prev.flags.get("number") and b.flags.get("number"):
                    out.append(b)       # two numbered equations stay two equations
                    continue
                merged = Block(prev.lines + b.lines, b.page)
                merged.column = prev.column
                merged.role = "equation"
                number, body = classify.equation_body(merged)
                merged.flags["number"] = number or prev.flags.get("number") or b.flags.get("number")
                merged.flags["body"] = body
                base = prev.basis if eq_prev else b.basis
                if merged.flags["number"] and "equation number" not in base:
                    where = ("on a line of its own under the formula" if _number_only(b)
                             else "on a line of its own over the formula" if _number_only(prev) else "at the right edge")
                    base = "equation number (%s) %s, %s" % (merged.flags["number"], where, base)
                note = "; parts on neighbouring baselines joined"
                merged.basis = base if base.endswith(note) else base + note
                out[-1] = merged
                continue
        out.append(b)
    return out


_ALGO_LINE = re.compile(r"(^\s*(\d{1,2}[:.]\s|(for|while|if|else|elif|end|return|repeat|until|input|output|"
                        r"require|ensure|initialize|procedure|function|foreach|loop|do)\b)|\u2190|:=|//|\u25b7)", re.I)


_LINE_NUMBER = re.compile(r"^\d{1,3}[:.)]?$")


def _step_indents(lines):
    """How far each step of an algorithm is set in, in points, measured from the step that is set in least.

    The numbers of the lines stand in a column of their own at the left edge: the statement begins after
    the number, and that is where a loop sets its body in. The width of that column is taken off, so that
    "1: while ..." stands as far left as "Require: ..." and only what a loop or a branch sets in is set in."""
    if not lines:
        return []
    left = min(l.x0 for l in lines)
    numbered = [len(l.words) > 1 and bool(_LINE_NUMBER.match(l.words[0].text)) for l in lines]
    column = min([l.words[1].x0 - left for l, n in zip(lines, numbered) if n] or [0.0])
    out = []
    for l, n in zip(lines, numbered):
        start = (l.words[1].x0 if n else l.x0) - left
        # a line without a number that begins where the statements begin goes on with a statement
        if column and (n or start >= column - 1.0):
            start -= column
        out.append(round(max(0.0, start), 1))
    return out


def _algorithm_lines(b):
    """Share of the lines of a block that read as steps of an algorithm."""
    return sum(1 for l in b.lines if _ALGO_LINE.search(l.text)) / float(len(b.lines))


def mark_algorithms(blocks, rules, P):
    """Make one block with the role 'algorithm' of the lines of each algorithm float. Returns the blocks.

    The steps of an algorithm stand directly under its caption, or over it when the caption
    is set below the box. They are neither running text nor displayed equations: each step
    is a line, and stays one. A block is taken while it reads as steps (an arrow, a step
    number, a keyword at the start of the line) and no rule closes the float before it.
    """
    S = P.S
    hrules = [r for r in rules if r.orient == "h" and r.length >= 20.0]
    place = {id(b): k for k, b in enumerate(blocks)}
    merged = {}     # id of the first block of a float: the block that takes its place
    gone = set()
    for idx, cap in enumerate(blocks):
        if cap.role != "algorithm_caption":
            continue
        runs = []
        for step in (1, -1):
            run = []
            last = cap
            k = idx + step
            while 0 <= k < len(blocks) and len(run) < 60:
                b = blocks[k]
                if b.ref is not None or b.page != cap.page or b.role not in (
                        "paragraph", "equation", "list_item", "code", "heading"):
                    break
                if b.role == "heading" and b.flags.get("number"):
                    break
                if min(b.x1, cap.col_x1) - max(b.x0, cap.col_x0) <= 0:
                    break
                gap = (b.y0 - last.y1) if step > 0 else (last.y0 - b.y1)
                if gap > (1.7 if last is cap else 1.3) * S or gap < -1.6 * S:
                    break
                # a rule closes the float; the one between the caption and the first step does not
                ya, yb = (last.y1 - 1.0, b.y0 + 1.0) if step > 0 else (b.y1 - 1.0, last.y0 + 1.0)
                if last is not cap and any(ya <= r.y0 <= yb and min(r.x1, cap.col_x1) - max(r.x0, cap.col_x0)
                                           >= 0.5 * (cap.col_x1 - cap.col_x0) for r in hrules):
                    break
                # a step, or one or two lines that go on with the step before
                if _algorithm_lines(b) < 0.34 and not (run and len(b.lines) <= 2 and b.role != "heading"):
                    break
                run.append(b)
                last = b
                k += step
            runs.append(run)
        score = [sum(_algorithm_lines(b) * len(b.lines) for b in run) for run in runs]
        run = runs[0] if score[0] >= score[1] else runs[1]
        run = sorted((b for b in run if id(b) not in gone and id(b) not in merged), key=lambda b: place[id(b)])
        if not run:
            continue
        # one float, one block: a bold keyword or a deeper indent does not start a new paragraph here
        whole = Block([l for b in run for l in b.lines], cap.page)
        whole.column = run[0].column
        whole.role = "algorithm"
        whole.basis = "lines of the float captioned '%s'" % (cap.flags.get("label") or "Algorithm")
        whole.flags["label"] = cap.flags.get("label")
        whole.caption_block = cap
        merged[id(run[0])] = whole
        gone.update(id(b) for b in run[1:])
    return [merged.get(id(b), b) for b in blocks if id(b) not in gone]


def _union_box(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def link_continuations(blocks):
    """Mark flow blocks that carry on in the next column or page."""
    flow = [b for b in blocks if b.role in FLOW_ROLES]
    n = 0
    for a, b in zip(flow, flow[1:]):
        if a.role != b.role and not (a.role == "paragraph" and b.role == "paragraph"):
            continue
        if b.page - a.page > 1:
            continue
        same_place = a.page == b.page and a.column == b.column and 0 <= b.y0 - a.y1 < 6 * a.size
        text_a = a.text.rstrip()
        if not text_a or not b.text:
            continue
        open_end = not ends_sentence(text_a)
        starts_low = b.text[:1].islower() or (cjk_ratio(b.text[:2]) > 0 and cjk_ratio(text_a[-2:]) > 0 and open_end)
        hyphen = text_a[-1] in "-\u2010\u2011" and b.text[:1].islower()
        if (open_end and starts_low) or hyphen:
            if same_place and not hyphen and a.section != b.section:
                continue
            a.flags["continues_in"] = b.id
            b.flags["continued_from"] = a.id
            # how the two parts meet, decided here where the words of the document are known: a word broken
            # at the foot of a column is joined the way the document writes it
            joined = join_lines([text_a, b.text])[0]
            b.flags["joined_by"] = ("hyphen removed" if joined == text_a[:-1] + b.text.strip()
                                    else "nothing" if joined == text_a + b.text.strip() else "space")
            n += 1
    return n


def _evidence(page, box, block_id=None, method=None, text=None):
    ev = {"page": page + 1, "bbox": rbox(box)}
    if block_id:
        ev["block_id"] = block_id
    if method:
        ev["method"] = method
    if text:
        ev["snippet"] = snippet(text, 90)
    return ev


def parse_pdf(path, workdir, password=None, backend=None, time_budget=420.0, hint_text="",
              log=None, allow_ocr=True):
    """Parse one PDF. Returns the document model as a dict; never raises for a bad file."""
    run = Run(workdir, time_budget, log)
    os.makedirs(workdir, exist_ok=True)
    doc = {
        "schema": "papertrace.document/1",
        "tool": {"name": "PaperTrace", "version": __version__},
        "status": "failed", "status_reason": "", "source": {}, "metadata": {}, "pages": [],
        "blocks": [], "sections": [], "tables": [], "figures": [], "equations": [], "algorithms": [], "footnotes": [],
        "references": [], "furniture": [], "margin_text": [], "reading_order": [],
        "quality": {}, "uncertainty": [], "log": run.events,
    }
    unc = doc["uncertainty"]

    def uncertain(code, message, severity="info", **where):
        item = {"code": code, "severity": severity, "message": message}
        item.update(where)
        unc.append(item)

    try:
        facts = file_facts(path)
    except OSError as exc:
        doc["status_reason"] = "the file cannot be read: %s" % exc
        doc["source"] = {"file": os.path.basename(path), "path": path}
        uncertain("unreadable_file", doc["status_reason"], "blocker")
        return doc
    doc["source"] = facts
    if facts["bytes"] == 0:
        doc["status_reason"] = "the file is empty"
        uncertain("empty_file", doc["status_reason"], "blocker")
        return doc
    if not facts["pdf_header"]:
        uncertain("no_pdf_header", "the file does not start with a PDF header; the tools were still tried", "warning")

    started = time.time()
    try:
        data, attempts = extract_with_fallback(path, run, password, backend)
    except PdfError as exc:
        doc["status_reason"] = exc.message
        doc["source"]["error_code"] = exc.code
        hand = {
            "encrypted": "supply the password (case.json field 'password' or --password) and run again",
            "not_a_pdf": "check that the material is a PDF file; convert it first if it is another format",
            "no_backend": "install one PDF text tool, then run again",
        }.get(exc.code, "open the file in a PDF viewer; if it opens there, re-save it and run again")
        uncertain(exc.code, exc.message, "blocker", handover=hand)
        return doc
    run.stage("extract", started)
    doc["source"].update({
        "pages": data.page_count, "backend": data.backend, "backend_version": data.version,
        "encrypted": data.encrypted, "unlocked_with": data.unlock, "repaired": data.repaired,
        "attempts": attempts,
    })
    doc["metadata"]["pdf_info"] = data.metadata
    if data.encrypted:
        uncertain("encrypted_opened", "the PDF is encrypted and was opened with %s" % data.unlock.replace("-", " "))
    if data.repaired:
        uncertain("repaired", "the file is damaged and was repaired while reading; content may be missing", "warning")
    for w in data.warnings:
        uncertain("backend_note", w)
    if data.pages_skipped:
        uncertain("pages_not_read", "pages %s were not read before the time limit"
                  % ", ".join(str(i + 1) for i in data.pages_skipped), "warning")
    pages = data.pages
    if not pages:
        if data.pages_skipped:
            doc["status_reason"] = "the time budget ran out before any page was read"
            uncertain("time_budget", doc["status_reason"], "blocker",
                      handover="run again with a larger --time-budget")
        else:
            doc["status_reason"] = "the PDF has no pages that could be read"
            uncertain("no_pages", doc["status_reason"], "blocker")
        return doc

    # ---------------------------------------------------------------- OCR
    started = time.time()
    need = [pd.index for pd in pages if pd.text_layer in ("none", "sparse", "garbled")]
    ocr_lang = None
    if need:
        if allow_ocr and ocr_mod.available():
            sample = hint_text + " " + " ".join(w.text for pd in pages if pd.text_layer == "text" for w in pd.words[:80])
            run.log("OCR for %d pages without a usable text layer" % len(need))
            results, ocr_lang = ocr_mod.ocr_pages(path, need, password, workdir, sample,
                                                  deadline=run.t0 + 0.72 * (run.deadline - run.t0), log=run.log)
            by_index = {pd.index: pd for pd in pages}
            for idx, (words, info) in sorted(results.items()):
                pd = by_index[idx]
                turned = info.pop("turned", [])
                pd.ocr = info
                if words and (pd.text_layer != "sparse" or len(words) > len(pd.words)):
                    pd.rotated = list(pd.rotated) + turned
                    was = pd.text_layer
                    pd.words = words
                    pd.method = "ocr"
                    pd.notes.append("no usable text layer (%s): text read by OCR, %s, mean confidence %.0f"
                                    % (was, info.get("lang"), info.get("mean_conf", 0)))
                    if not pd.rules:
                        _raster_rules(path, pd, password, workdir)
                elif not words:
                    pd.notes.append("OCR returned no text: %s" % info.get("error", "the page may be blank or a picture"))
        else:
            why = "OCR was switched off" if not allow_ocr else "no OCR tool (tesseract with a renderer) is available"
            for pd in pages:
                if pd.text_layer in ("none", "garbled"):
                    pd.notes.append("no usable text layer and %s" % why)
            uncertain("ocr_unavailable", "%d pages have no usable text layer and %s" % (len(need), why), "warning",
                      pages=[i + 1 for i in need])
    run.stage("ocr", started)

    # glyphs without a Unicode mapping (often large brackets of a formula font) carry no text
    dropped, marked = {}, {}
    for pd in pages:
        keep = [w for w in pd.words if w.text.strip("\ufffd")]
        if len(keep) != len(pd.words):
            dropped[pd.index + 1] = len(pd.words) - len(keep)
            pd.words = keep
        held = sum(1 for w in keep if "\ufffd" in w.text)
        if held:
            marked[pd.index + 1] = held
    if dropped or marked:
        said = []
        if dropped:
            said.append("%d glyphs have no Unicode mapping in the PDF (typically large brackets or custom symbols) "
                        "and are left out; pages %s" % (sum(dropped.values()),
                                                        ", ".join(str(p) for p in sorted(dropped))))
        if marked:
            n = sum(marked.values())
            said.append("%d word%s a glyph without a Unicode mapping between %s letters and show%s the sign \ufffd "
                        "in its place (`find --regex \"\\ufffd\"` shows where); pages %s"
                        % (n, " has" if n == 1 else "s have", "its" if n == 1 else "their", "s" if n == 1 else "",
                           ", ".join(str(p) for p in sorted(marked))))
        uncertain("unmapped_glyphs", "; ".join(said), "info", pages=sorted(set(dropped) | set(marked)))

    # signs of a typesetting system's Western faces that the file reports as Chinese characters, put back
    put_back = {}
    for pd in pages:
        for note in pd.notes:
            m = re.match(r"^(\d+) signs of the Founder Western faces", note)
            if m:
                put_back[pd.index + 1] = int(m.group(1))
    if put_back:
        uncertain("font_signs_put_back", "%d signs set in the Western faces of the Founder typesetting system (fonts "
                  "E-BZ, E-BX, E-HZ and their relatives) are reported by the file as Chinese characters: \u90fe for "
                  "the decimal point, \u9104 for the hyphen, \u76ca for \u2103, \u6ecb for \u03bc, \u4f0a for "
                  "\u00d7. They were put back by the code of each sign; pages %s"
                  % (sum(put_back.values()), ", ".join(str(p) for p in sorted(put_back))), "info",
                  pages=sorted(put_back))

    # one character for the double bar of a norm. The tall one is read from the extension font by its code
    # (U+2016); the small one comes from the text layer, which for the same sign often says U+2225. The sign
    # of the text layer is written for both, so that one notation is one character in one document
    if any("\u2225" in w.text for pd in pages for w in pd.words):
        for pd in pages:
            for w in pd.words:
                if "\u2016" in w.text:
                    w.text = w.text.replace("\u2016", "\u2225")
                    if w.markup is not None:
                        w.markup = w.markup.replace("\u2016", "\u2225")

    # how this document writes its words, for the words that are broken at line ends. A word with another
    # directly on its left stands inside a line, so it is not the rest of a word broken at the line before
    inside = []
    for pd in pages:
        for row in rows_of(pd.words):
            inside.extend(w.text for left, w in zip(row, row[1:]) if w.x0 - left.x1 <= 0.8 * w.size)
    set_document_words((w.text for pd in pages for w in pd.words), inside)
    try:
        return _parse_pages(doc, data, pages, path, password, run, ocr_lang, uncertain)
    finally:
        set_document_words()


def _parse_pages(doc, data, pages, path, password, run, ocr_lang, uncertain):
    """Layout, roles and structures of the pages that were read; fills doc and returns it."""
    # ---------------------------------------------------------------- layout
    started = time.time()
    S = body_size(pages)
    P = Params(S)
    removed, furn_records = detect_furniture(pages, P)
    # the rule under a running head is a rule of the page: under it stand the columns of the text, not a table
    framed = frame_rules(pages, furn_records, P)
    for pd in pages:
        drop = framed.get(pd.index)
        if drop:
            pd.frame_rules = [r for r in pd.rules if id(r) in drop]
            pd.rules = [r for r in pd.rules if id(r) not in drop]
    P.front = _front_zone(pages, removed, S)
    doc_gutters = collect_gutters(pages, P, removed)
    all_blocks = []
    all_tables = []
    all_figures = []
    page_info = []
    rules_by_page = {}
    heights = {}
    for pd in pages:
        heights[pd.index] = pd.height
        rules_by_page[pd.index] = tables.merge_collinear(pd.rules) if pd.rules else []
        try:
            blocks, ptables, pfigs, gutters, n_leaves = layout_page(pd, P, removed.get(pd.index, ()), doc_gutters)
        except Exception as exc:
            run.log("layout failed on page %d: %s: %s" % (pd.index + 1, type(exc).__name__, exc))
            uncertain("layout_failed", "page %d could not be laid out: %s" % (pd.index + 1, exc), "warning",
                      page=pd.index + 1)
            blocks, ptables, pfigs, gutters, n_leaves = [], [], [], [], 0
        page_info.append({"pd": pd, "blocks": blocks, "tables": ptables, "figures": pfigs, "gutters": gutters,
                          "leaves": n_leaves})
        all_blocks.extend(blocks)
    run.stage("layout", started)

    # ---------------------------------------------------------------- roles
    started = time.time()
    meta_title = data.metadata.get("title", "")
    text_pages = [info["blocks"] for info in page_info if info["blocks"]]
    first_text_page = text_pages[0] if text_pages else []
    classify.classify_page_one(first_text_page, S, meta_title)
    if len(text_pages) >= 2 and not any(b.role == "title" for b in first_text_page):
        # A sheet that the publisher puts before the paper (how to cite it, articles of interest) has no title
        # in large type: the paper begins on the next page. What stands on the sheet is no part of its text
        classify.classify_page_one(text_pages[1], S, meta_title)
        if any(b.role == "title" for b in text_pages[1]):
            for b in first_text_page:
                if b.ref is None and b.role == "paragraph":
                    b.role = "front_matter"
                    b.basis = "on a sheet before the page that carries the title"
    all_blocks = [b for info in page_info for b in info["blocks"]]
    classify.classify_blocks(all_blocks, P, rules_by_page, heights)
    _promote_outline_headings(all_blocks, data.outline, S)
    for info in page_info:
        info["blocks"] = merge_caption_pairs(info["blocks"], S)
        info["blocks"] = merge_equation_parts(info["blocks"], P)
        info["blocks"] = attach_lone_numbers(info["blocks"], P)
        try:
            info["blocks"] = mark_algorithms(info["blocks"], rules_by_page.get(info["pd"].index, ()), P)
        except Exception as exc:
            run.log("algorithm lines not marked on page %d: %s: %s" % (info["pd"].index + 1, type(exc).__name__, exc))
    side = caption_side(page_info)
    all_blocks = []
    for info in page_info:
        pd = info["pd"]
        try:
            info["blocks"] = attach_floats(info["blocks"], info["tables"], info["figures"], pd, P, run, path,
                                           password, side)
        except Exception as exc:
            run.log("float attachment failed on page %d: %s: %s" % (pd.index + 1, type(exc).__name__, exc))
        all_blocks.extend(info["blocks"])
        all_tables.extend(info["tables"])
        all_figures.extend(info["figures"])
    for info in page_info:
        for n, b in enumerate(info["blocks"], 1):
            b.id = "p%d-b%d" % (info["pd"].index + 1, n)
    for n, b in enumerate(all_blocks, 1):
        b.order = n
    run.stage("roles", started)

    _assemble(doc, data, pages, page_info, all_blocks, all_tables, all_figures, furn_records, P, run,
              ocr_lang, uncertain)
    from .backends.render import close_all
    close_all()
    return doc


_STARS = "*\u2217\u204e\uff0a"
_RELATION_FIRST = re.compile(r"^\s*(?:=|\u2264|\u2265|\u2248|\u2243|\u2245|\u221d|\u2261|\u2260|<|>|:=|\u225c)\s")
_IDS_KEPT = 200         # ids listed with a note: all of them in any paper met so far, and still a bound
_EMAIL = re.compile(r"(?:\{[^{}@\s]+(?:\s*,\s*[^{}@\s]+)*\}|[\w.+\-]+)@[\w\-]+(?:\.[\w\-]+)+")
_FRONT_END = re.compile(r"^(Abstract|ABSTRACT|Summary|SUMMARY|\u6458\s*\u8981|Keywords?|KEYWORDS|Introduction|INTRODUCTION)\b")


def _front_zone(pages, removed, S):
    """(page index, y): on the first page with text, what stands above y comes before the abstract.

    Title, author names and addresses stand there. Only there is a row of centred cells read
    cell by cell; further down such a row may be a small table, which is read row by row.
    """
    for pd in pages:
        words = [w for w in pd.words if id(w) not in removed.get(pd.index, ())]
        if not words:
            continue
        marks = [w for w in words if _FRONT_END.match(w.text) and w.size >= 0.85 * S]
        if marks:
            return pd.index, min(w.top for w in marks) - 0.5
        return None     # no abstract or introduction is named: nothing shows where the front matter ends
    return None


def _raster_rules(path, pd, password, workdir):
    try:
        from .backends.rasterrules import detect_rules
        from .backends.render import render_gray
        img = render_gray(path, pd.index, 100, password=password, workdir=workdir)
        if img:
            w, h, stride, pixels = img
            pd.rules = detect_rules(w, h, stride, pixels, 100, pd.index)
    except Exception as exc:
        pd.notes.append("ruling lines not detected: %s" % exc)


def _promote_outline_headings(blocks, outline, S):
    """Use the PDF's own bookmarks to confirm headings and to recover missed ones."""
    if not outline:
        return
    by_page = {}
    for b in blocks:
        by_page.setdefault(b.page, []).append(b)
    for level, title, page in outline:
        key = norm_key(title)
        if len(key) < 3:
            continue
        for b in by_page.get(page - 1, ()):
            if b.ref is not None:
                continue
            kb = norm_key(b.text)
            if not kb:
                continue
            same = kb == key or (kb.endswith(key) and len(kb) - len(key) <= 6) or (key.endswith(kb) and len(key) - len(kb) <= 6)
            if not same:
                continue
            if b.role == "heading":
                b.flags["in_pdf_outline"] = True
            elif b.role in ("paragraph", "list_item", "front_matter") and len(b.lines) <= 3:
                m = classify.H_NUM.match(b.text.strip())
                b.role = "heading"
                b.flags.update({"level": max(1, level), "number": m.group(1) if m else "",
                                "title": (m.group(2) if m else b.text).strip(), "in_pdf_outline": True})
                b.basis = "listed in the PDF outline (bookmarks) at level %d" % level
            break


def _assemble(doc, data, pages, page_info, blocks, all_tables, all_figures, furn_records, P, run,
              ocr_lang, uncertain):
    """Fill the document dict from the classified blocks."""
    S = P.S
    method_of = {pd.index: (pd.method if pd.method != "none" else "none") for pd in pages}
    backend = data.backend

    def how(page):
        return "ocr:tesseract" if method_of.get(page) == "ocr" else "text-layer:%s" % backend

    # ---- sections
    sections = []
    stack = []
    current = None
    for b in blocks:
        if b.role == "heading":
            level = int(b.flags.get("level", 1) or 1)
            if b.markup is not None and b.markup != b.text:
                # a title with a raised or lowered part reads with it marked: "Optimality of p_{g} = p_{data}"
                number = str(b.flags.get("number", "") or "")
                m = re.match(r"^\s*%s[.\s]*" % re.escape(number), b.markup) if number else None
                b.flags["title"] = b.markup[m.end():].strip() if m else b.markup.strip()
            while stack and stack[-1]["level"] >= level:
                stack.pop()
            sec = {"id": "s%d" % (len(sections) + 1), "level": level, "number": b.flags.get("number", ""),
                   "title": b.flags.get("title", b.text), "page": b.page + 1, "parent": stack[-1]["id"] if stack else None,
                   "block_id": b.id, "basis": b.basis,
                   "evidence": _evidence(b.page, b.bbox, b.id, how(b.page), b.markup if b.markup is not None else b.text),
                   "block_ids": [], "children": []}
            if b.flags.get("in_pdf_outline"):
                sec["in_pdf_outline"] = True
            if stack:
                stack[-1]["children"].append(sec["id"])
            sections.append(sec)
            stack.append(sec)
            current = sec
            b.section = sec["id"]
        elif b.role in ("title", "authors", "affiliation", "front_matter", "keywords"):
            b.section = None
        else:
            numbered = classify.numbered_run_in(b, {s["number"] for s in sections})
            if numbered:
                # "3.2.1 Relation with SGCN. In [40], ...": a section whose heading opens its first paragraph
                number, title, why = numbered
                level = number.count(".") + 1
                while stack and stack[-1]["level"] >= level:
                    stack.pop()
                line = b.lines[0]
                sec = {"id": "s%d" % (len(sections) + 1), "level": level, "number": number, "title": title,
                       "page": b.page + 1, "parent": stack[-1]["id"] if stack else None, "block_id": b.id,
                       "basis": why, "run_in": True,
                       "evidence": _evidence(b.page, (line.x0, line.y0, line.x1, line.y1), b.id, how(b.page),
                                             "%s %s" % (number, title)),
                       "block_ids": [], "children": []}
                if stack:
                    stack[-1]["children"].append(sec["id"])
                sections.append(sec)
                stack.append(sec)
                current = sec
                b.flags["run_in_heading"] = "%s %s" % (number, title)
            b.section = current["id"] if current else None
            if current is not None and b.role not in ("footnote",):
                current["block_ids"].append(b.id)
            inline = classify.run_in_heading(b) if not numbered else None
            if inline:
                b.flags["run_in_heading"] = inline
    doc["sections"] = sections

    n_links = link_continuations(blocks)

    # ---- blocks
    # `text` is the text as it reads: a raised or lowered part is marked, "128^{2}", "x_{i}", because
    # without the mark 128 squared reads as the number 1282. `plain` keeps the characters as the PDF
    # stores them, without marks, wherever the two differ.
    out_blocks = []
    for b in blocks:
        plain = b.text
        marked = b.markup if b.markup is not None else b.text
        if b.ref is None and b.role in ("algorithm", "code") and len(b.lines) > 1:
            # the steps of an algorithm and the lines of a listing are lines, not one paragraph
            plain = "\n".join(l.text for l in b.lines)
            marked = "\n".join(l.markup if l.markup is not None else l.text for l in b.lines)
        item = {"id": b.id, "page": b.page + 1, "bbox": rbox(b.bbox), "role": b.role, "order": b.order,
                "column": b.column, "text": marked}
        if marked != plain:
            item["plain"] = plain
        if b.section:
            item["section"] = b.section
        if b.ref is None:
            item["font"] = {"size": round(b.size, 1), "bold": bool(b.bold), "italic": bool(b.italic)}
            # each printed line with its box; `marked` is the line as it reads where a part of it is raised or
            # lowered, so that a locator narrowed to these lines can show them as the block itself reads
            item["lines"] = [{"text": l.text, "bbox": rbox((l.x0, l.y0, l.x1, l.y1)),
                              **({"marked": l.markup} if l.markup is not None and l.markup != l.text else {}),
                              **({"rows": [{"text": t, "bbox": rbox(box)} for t, box in l.rows],
                                  "rebuilt": l.note} if l.stacked and l.rows else {})} for l in b.lines]
            if b.hyphen_joins and b.role not in ("algorithm", "code"):
                item["hyphen_joins"] = b.hyphen_joins
            if b.conf >= 0:
                item["ocr_confidence"] = round(b.conf, 1)
        item["basis"] = b.basis or ("placed by its box" if b.ref is not None else "")
        item["method"] = how(b.page)
        for k in ("level", "number", "title", "label", "mark", "continues_in", "continued_from", "joined_by",
                  "run_in_heading", "in_pdf_outline"):
            if k in b.flags and b.flags[k] not in (None, ""):
                item[k] = b.flags[k]
        out_blocks.append(item)
        b.item = item
    doc["blocks"] = out_blocks
    doc["reading_order"] = [b.id for b in blocks]

    # ---- metadata
    meta = doc["metadata"]
    title_blocks = [b for b in blocks if b.role == "title"]
    if title_blocks:
        stored = " ".join(b.text for b in title_blocks)
        # as it reads, without script marks: small capitals are lower-case letters ("Adam: A Method"), and
        # "CO2" stays the plain string that titles are quoted by
        reads = " ".join(unmarked(b.markup) if b.markup else b.text for b in title_blocks)
        meta["title"] = {"text": reads,
                         "evidence": [_evidence(b.page, b.bbox, b.id, how(b.page)) for b in title_blocks],
                         "basis": title_blocks[0].basis}
        if reads != stored:
            meta["title"]["plain"] = stored
            if reads.lower() == stored.lower():
                meta["title"]["note"] = "printed in large and small capitals; the file stores capitals only"
    else:
        meta["title"] = None
        info_title = data.metadata.get("title")
        if info_title:
            meta["title_from_pdf_info"] = info_title
        uncertain("title_not_found", "no block stands out as the title on the first text page"
                  + ("; the PDF information dictionary says '%s'" % snippet(info_title, 80) if info_title else ""),
                  "warning")
    author_blocks = [b for b in blocks if b.role == "authors"]
    names = classify.split_authors(author_blocks)
    meta["authors"] = {"names": names, "raw": [b.text for b in author_blocks],
                       "evidence": [_evidence(b.page, b.bbox, b.id, how(b.page)) for b in author_blocks],
                       "note": "names are split from the author lines by separators; check them against the raw lines"}
    if not author_blocks:
        uncertain("authors_not_found", "no author line was recognized between the title and the abstract")
    aff = [b for b in blocks if b.role == "affiliation"]
    meta["affiliations"] = []
    meta["emails"] = []
    details = classify.author_details(author_blocks)
    names_in = {}
    for d in details:
        names_in[d["leaf"]] = names_in.get(d["leaf"], 0) + 1
    last_cell = None
    for b in aff:
        line = b.lines[0]
        # the address under one name: in the cell of an author grid, or stacked under a name that stands alone
        cell = (b.page, line.leaf) if line.cell or names_in.get((b.page, line.leaf)) == 1 else None
        # e-mail addresses as printed, also the grouped form {a,b}@host: they are addresses, not institutions
        marked = b.markup or b.text
        found = [m.group(0) for m in _EMAIL.finditer(b.text)]
        place = " ".join(_EMAIL.sub(" ", marked).split()).strip(" ,;:|/")
        for e in found:
            if e not in meta["emails"]:
                meta["emails"].append(e)
        if cell is not None and cell == last_cell and meta["affiliations"] and meta["affiliations"][-1]["_cell"] == cell:
            # the address lines of one author cell are one address, however the lines were grouped
            entry = meta["affiliations"][-1]
            if place:
                entry["text"] = (entry["text"] + " " + place).strip()
                entry["evidence"]["bbox"] = rbox(_union_box(entry["evidence"]["bbox"], b.bbox))
            entry["emails"].extend(e for e in found if e not in entry["emails"])
        elif place or cell is not None:
            meta["affiliations"].append({"text": place, "emails": list(found), "_cell": cell,
                                         "evidence": _evidence(b.page, b.bbox, b.id, how(b.page))})
        elif found and meta["affiliations"] and meta["affiliations"][-1]["_cell"] is None \
                and b.page == meta["affiliations"][-1]["evidence"]["page"] - 1:
            # a line of addresses under an institution belongs to it
            entry = meta["affiliations"][-1]
            entry["emails"].extend(e for e in found if e not in entry["emails"])
        last_cell = cell
    # who belongs where: the address in the same cell of an author grid, or the institution that carries the
    # same raised mark as the name, or the only institution there is.
    # A Chinese journal sets its institutions on one line, numbered: "（1. 青岛科技大学化工学院，青岛 266042； 2. 北京
    # 化工大学化学工程学院，北京 100029）" (buct-16470); the raised number of a name says which one is its own
    split = []
    for a in meta["affiliations"]:
        parts = [p.strip() for p in re.split(r"[\uff1b;]", (a.get("text") or "").strip().strip("\uff08\uff09()")) if p.strip()]
        numbered = [re.match(r"^(\d{1,2})\s*[.\uff0e\u3001]\s*(\S.*)$", p) for p in parts]
        if len(parts) >= 2 and all(numbered):
            for m in numbered:
                b = dict(a)
                b["text"], b["mark"] = m.group(2).strip(), m.group(1)
                split.append(b)
        else:
            split.append(a)
    meta["affiliations"] = split
    places = [a for a in meta["affiliations"] if a["text"]]
    by_mark = {}
    for a in places:
        if a.get("mark"):
            by_mark.setdefault(a["mark"], a)
            continue
        lead = re.match(r"^(?:\^\{([^}]{1,3})\}|([%s]|\d{1,2}(?=\s*[A-Z\u4e00-\u9fff])))\s*" % re.escape(classify._MARK_SIGNS),
                        a["text"])
        if lead:
            mark = (lead.group(1) or lead.group(2)).strip()
            a["mark"] = "*" if mark == "\u2217" else mark
            a["text"] = a["text"][lead.end():].strip()
            by_mark.setdefault(a["mark"], a)
    out_details = []
    for d in details:
        item = {"name": d["name"], "affiliations": [], "emails": [], "basis": None}
        if d["marks"]:
            item["marks"] = d["marks"]
        own = names_in.get(d["leaf"]) == 1
        mine = [a for a in meta["affiliations"] if own and a["_cell"] == d["leaf"]]
        if mine:
            item["basis"] = "the address that stands under this name"
        elif any(m in by_mark for m in d["marks"]):
            mine = [by_mark[m] for m in d["marks"] if m in by_mark]
            item["basis"] = "the same raised mark as the name"
        elif len(places) == 1 and not by_mark:
            mine = places
            item["basis"] = "the only affiliation on the page"
        for a in mine:
            if a["text"] and a["text"] not in item["affiliations"]:
                item["affiliations"].append(a["text"])
            if own and a["_cell"] == d["leaf"]:
                item["emails"].extend(e for e in a["emails"] if e not in item["emails"])
        out_details.append(item)
    # as many addresses as names, in one group or one after the other: each name has the address at its place
    flat = []
    for e in meta["emails"]:
        group = re.match(r"^\{(.+)\}(@.+)$", e)
        flat.extend(part.strip() + group.group(2) for part in group.group(1).split(",")) if group else flat.append(e)
    if flat and len(flat) == len(out_details) and not any(item["emails"] for item in out_details):
        for item, e in zip(out_details, flat):
            item["emails"] = [e]
            item["email_basis"] = "as many addresses as names, taken in their order"
    meta["affiliations"] = [{k: v for k, v in a.items() if k != "_cell" and (k != "emails" or v)}
                            for a in meta["affiliations"] if a["text"]]
    meta["authors"]["details"] = out_details
    def tongue(text):
        return "zh" if cjk_ratio(text) > 0.3 else "en"

    def abstract_of(group):
        parts = []
        for b in group:
            t = b.item["text"]          # with raised and lowered parts marked, as in the block
            if b.flags.get("label_len"):
                t = t[b.flags["label_len"]:].lstrip()
            parts.append(t)
        return {"text": " ".join(parts), "evidence": [_evidence(b.page, b.bbox, b.id, how(b.page)) for b in group],
                "basis": group[0].basis}

    # A paper in Chinese gives its abstract, keywords and title a second time in English. The first of each is
    # the paper's own; the other is kept beside it, under its language
    abs_blocks = [b for b in blocks if b.role == "abstract"]
    if abs_blocks:
        first = tongue(abs_blocks[0].text)
        own = [b for b in abs_blocks if tongue(b.text) == first]
        other = [b for b in abs_blocks if tongue(b.text) != first]
        meta["abstract"] = abstract_of(own)
        if other:
            meta["abstract_other"] = dict(abstract_of(other), language=tongue(other[0].text))
    else:
        meta["abstract"] = None
        uncertain("abstract_not_found", "no block is labelled as the abstract; nothing was assumed to be one")
    kw_groups = []
    for b in blocks:
        if b.role != "keywords":
            continue
        # the label and its list may be two blocks: "KEYWORDS" on a line of its own, the list under it
        if classify.KEYWORDS_START.match(b.text.strip()) or not kw_groups or kw_groups[-1][-1].page != b.page:
            kw_groups.append([b])
        else:
            kw_groups[-1].append(b)

    def keywords_of(group):
        raw = " ".join(b.text.strip() for b in group)
        t = classify.KEYWORDS_START.sub("", raw)
        # the classification number and the DOI may stand on the next line of the same block
        t = re.split(r"(?:\u4e2d\u56fe\u5206\u7c7b\u53f7|\u6587\u732e\u6807[\u5fd7\u8bc6]\u7801|\u6587\u7ae0\u7f16\u53f7|"
                     r"\bDOI\b|\bPACS\b|CLC number|Document code)\s*[:\uff1a]?", t)[0]
        box = group[0].bbox
        for b in group[1:]:
            box = _union_box(box, b.bbox)
        return {"items": [x.strip(" .") for x in re.split(r"[,;\uff1b\uff0c\u3001\u00b7]|\s{2,}", t) if x.strip(" .")],
                "raw": raw, "evidence": _evidence(group[0].page, box, group[-1].id, how(group[0].page))}

    if kw_groups:
        meta["keywords"] = keywords_of(kw_groups[0])
        others = [dict(keywords_of(g), language=tongue(g[0].text)) for g in kw_groups[1:]
                  if tongue(g[0].text) != tongue(kw_groups[0][0].text)]
        if others:
            meta["keywords_other"] = others[0]
    else:
        meta["keywords"] = None
    translated = [b for b in blocks if b.flags.get("translated_title")]
    if translated and meta.get("title"):
        b = translated[0]
        meta["title_other"] = {"text": unmarked(b.item["text"]), "language": tongue(b.text),
                               "evidence": [_evidence(b.page, b.bbox, b.id, how(b.page))], "basis": b.basis}
    text_all = " ".join(b.text for b in blocks[:400])
    with_furniture = text_all + " " + " ".join(r["text"] for r in furn_records)
    m = classify.DOI_RE.search(with_furniture)
    meta["doi"] = m.group(1).rstrip(".,;)") if m else None
    if meta["doi"] is None:
        # "DOI: 10. 13543 / j. bhxbzr. 2022. 03. 001": some typesetting systems set a blank after every point
        m = re.search(r"\bDOI\s*[:\uff1a]?\s*(10\s*\.\s*\d{4,9}\s*/\s*[A-Za-z0-9()_\-;:/]+(?:\s*\.\s*[A-Za-z0-9()_\-;:/]+)*)",
                      with_furniture)
        if m:
            meta["doi"] = re.sub(r"\s+", "", m.group(1)).rstrip(".,;)")
    arx = None
    for pd in pages[:2]:
        for w in pd.rotated:
            a = classify.ARXIV_RE.search(w.text)
            if a:
                arx = a.group(1)
    meta["arxiv_id"] = arx
    # a language code only where the text shows it: Chinese by its characters, English by its commonest words
    sample = text_all[:6000]
    common = len(re.findall(r"\b(?:the|of|and|in|to|is|we|for|that|with)\b", sample.lower()))
    meta["language"] = "zh" if cjk_ratio(sample) > 0.3 else ("en" if common >= max(8, len(sample.split()) // 25) else "und")
    meta["body_font_size"] = round(S, 1)

    # ---- tables
    # numbered in reading order: two tables at the same height in two columns are left before right
    index_of = {id(b): i for i, b in enumerate(blocks)}
    all_tables.sort(key=lambda t: (t["page"], index_of.get(id(t.get("block")), 10 ** 9), t["bbox"][1], t["bbox"][0]))
    tables_out = []
    for n, t in enumerate(all_tables, 1):
        t["id"] = "t%d" % n
    for t in all_tables:
        # a cell reads with its raised and lowered parts marked, like a block: "128^{2}", not "1282"
        for c in t["cells"]:
            if "markup" in c:
                c["plain"] = c["text"]
                c["text"] = c.pop("markup")
                if t["rows"] and t["rows"][c["row"]][c["col"]] == c["plain"]:
                    t["rows"][c["row"]][c["col"]] = c["text"]
    for t in all_tables:
        cap = t.get("caption")
        blk = t.get("block")
        item = {"id": t["id"], "label": cap.flags.get("label") if cap is not None else None,
                "caption": cap.item["text"] if cap is not None else None, "page": t["page"] + 1,
                "bbox": rbox(t["bbox"]), "n_rows": t["n_rows"], "n_cols": t["n_cols"],
                "header_rows": t["header_rows"], "header_basis": t.get("header_basis", ""),
                "rows": t["rows"],
                "cells": [{"row": c["row"] + 1, "col": c["col"] + 1, "rowspan": c["rowspan"], "colspan": c["colspan"],
                           "text": c["text"], "header": bool(c.get("header")), "bbox": rbox(c["bbox"]),
                           **({"plain": c["plain"]} if "plain" in c else {}),
                           **({"group": True} if c.get("group") else {}),
                           **({"bold": True} if c.get("bold") else {})} for c in t["cells"]],
                "merged_cells": t.get("merged_cells", 0),
                "markdown": tables.to_markdown(t) if t["rows"] else "",
                "html": tables.to_html(t) if t["rows"] else "",
                "source": t.get("source", ""), "column_method": t.get("column_method", ""),
                "row_method": t.get("row_method", ""), "confidence": t.get("confidence", ""),
                "issues": list(t.get("issues", [])),
                "evidence": _evidence(t["page"], t["bbox"], blk.id if blk is not None else None, how(t["page"])),
                }
        if cap is not None:
            item["caption_evidence"] = _evidence(cap.page, cap.bbox, cap.id, how(cap.page))
        if t.get("row_groups"):
            # rows that only name a group, with the rows each of them heads; rows count from 1, as cells do
            item["row_groups"] = [{"row": g["row"] + 1, "label": g["label"], "first_row": g["first_row"] + 1,
                                   "last_row": g["last_row"] + 1} for g in t["row_groups"]]
        if t.get("captioned_as"):
            item["captioned_as"] = t["captioned_as"]        # "figure": the paper numbers this table with its figures
        if t.get("notes"):
            item["notes"] = [{"text": b.item["text"], "block_id": b.id} for b in t["notes"]]
        if t.get("ocr"):
            item["ocr"] = t["ocr"]
        if blk is not None:
            blk.item["text"] = item["markdown"]
            blk.item["table_id"] = item["id"]
            blk.item["basis"] = ("region bounded by %d horizontal rules with tabular content" % t.get("rule_count", 0)
                                 if t.get("source") == "rules" else "aligned text lines under a table caption"
                                 if t.get("source") == "alignment" else "image region under a table caption")
        if cap is None:
            item["issues"].append("no caption was found for this table; a small table set inside the text has none")
        t["out"] = item
        tables_out.append(item)
    # continuation across pages
    for a, b in zip(all_tables, all_tables[1:]):
        if b["page"] != a["page"] + 1 or not a["rows"] or not b["rows"]:
            continue
        cap_b = b.get("caption")
        cont = cap_b is None or re.search(r"contin|cont\.|续", cap_b.text, re.I) is not None \
            or (a.get("caption") is not None and cap_b.flags.get("label") == a["caption"].flags.get("label"))
        ha, hb = heights_of(pages, a["page"]), heights_of(pages, b["page"])
        if cont and tables.same_shape(a, b) and a["bbox"][3] >= 0.55 * ha and b["bbox"][1] <= 0.45 * hb:
            a["out"]["continued_in"] = b["out"]["id"]
            b["out"]["continues"] = a["out"]["id"]
            skip = b["header_rows"] if b["rows"][:b["header_rows"]] == a["rows"][:a["header_rows"]] else 0
            a["out"]["merged_rows"] = a["rows"] + b["rows"][skip:]
            a["out"]["merged_note"] = "rows of %s on page %d are appended; %d repeated header rows dropped" % (
                b["out"]["id"], b["page"] + 1, skip)
    doc["tables"] = tables_out
    for t in tables_out:
        for issue in t["issues"]:
            uncertain("table_issue", "%s%s: %s" % (t["id"], " (%s)" % t["label"] if t["label"] else "", issue),
                      "warning" if "assumed" not in issue else "info", page=t["page"], id=t["id"])
        if t["confidence"] in ("low", "none"):
            uncertain("table_low_confidence", "%s: the grid was rebuilt with %s confidence; check it against the page"
                      % (t["id"], t["confidence"]), "warning", page=t["page"], id=t["id"])

    # ---- figures
    figs_out = []
    captioned = set()
    for f in all_figures:
        cap = f.get("caption")
        if cap is not None:
            captioned.add(id(cap))
    order = sorted(all_figures, key=lambda f: (f["page"], index_of.get(id(f.get("block")), 10 ** 9),
                                               f["bbox"][1], f["bbox"][0]))
    for f in order:
        cap = f.get("caption")
        blk = f.get("block")
        labels = f.get("labels") or []
        # with their raised and lowered parts marked, as everywhere else: the ticks of an axis read 10^{5}, not 105
        label_text = f.get("label_text") or " | ".join(
            join_words([w.markup if w.markup is not None else w.text for w in r]) for r in rows_of(labels))
        if f.get("label_text_extra"):
            label_text = (label_text + " | " + f["label_text_extra"]).strip(" |")
        item = {"id": "f%d" % (len(figs_out) + 1), "label": cap.flags.get("label") if cap is not None else None,
                "caption": cap.item["text"] if cap is not None else None, "page": f["page"] + 1, "bbox": rbox(f["bbox"]),
                "graphic": f["kind"], "text_in_figure": label_text,
                "evidence": _evidence(f["page"], f["bbox"], blk.id if blk is not None else None, how(f["page"])),
                "_pos": (f["page"] + 1, index_of.get(id(blk), 10 ** 9), f["bbox"][1])}
        if cap is not None:
            item["caption_evidence"] = _evidence(cap.page, cap.bbox, cap.id, how(cap.page))
        if f.get("table") is not None:
            # a table under the caption of a figure: its cells are in the list of tables
            item["table_id"] = f["table"]["id"]
            tblk = f["table"].get("block")
            if tblk is not None:
                item["evidence"] = _evidence(f["page"], f["bbox"], tblk.id, how(f["page"]))
                tblk.item["figure_id"] = item["id"]
        if blk is not None:
            blk.item["figure_id"] = item["id"]
            blk.item["basis"] = "region of %s graphics" % f["kind"]
        figs_out.append(item)
    for b in blocks:
        if b.role == "figure_caption" and id(b) not in captioned:
            item = {"id": "f%d" % (len(figs_out) + 1), "label": b.flags.get("label"), "caption": b.item["text"],
                    "page": b.page + 1, "bbox": rbox(b.bbox), "graphic": "not located", "text_in_figure": "",
                    "evidence": _evidence(b.page, b.bbox, b.id, how(b.page)),
                    "caption_evidence": _evidence(b.page, b.bbox, b.id, how(b.page)),
                    "_pos": (b.page + 1, index_of.get(id(b), 10 ** 9), b.bbox[1])}
            figs_out.append(item)
    figs_out.sort(key=lambda f: f["_pos"])          # reading order, as for the tables
    for f in figs_out:
        del f["_pos"]
    for n, f in enumerate(figs_out, 1):
        old = f["id"]
        f["id"] = "f%d" % n
        for bi in out_blocks:
            if bi.get("figure_id") == old:
                bi["figure_id"] = "tmp-" + f["id"]
    for bi in out_blocks:
        if str(bi.get("figure_id", "")).startswith("tmp-"):
            bi["figure_id"] = bi["figure_id"][4:]
    doc["figures"] = figs_out
    # said after the figures have their final ids: a note that names f18 for the sixth figure sends its reader
    # to the wrong one
    for f in figs_out:
        if f["graphic"] == "not located":
            uncertain("figure_region_not_located", "%s: the caption was found but not the graphic itself; "
                      "the box is that of the caption" % (f["label"] or f["id"]), "info", page=f["page"], id=f["id"])
    for b in blocks:
        if b.role == "table_caption" and b.flags.get("table_not_found"):
            uncertain("table_body_not_found", "%s: the caption was found but no table body next to it"
                      % (b.flags.get("label") or "table"), "warning", page=b.page + 1, id=b.id)

    # ---- equations
    eqs = []
    for b in blocks:
        if b.role != "equation":
            continue
        number = b.flags.get("number")
        # without the blanks that only the joining of separate glyphs put there: "[ log p ]" where another
        # formula of the same paper reads "[−log p]". A tall bracket is a glyph of its own with white beside it
        body = formula.tidy_lines(b.flags.get("body") or b.text)
        mk = None
        if any(l.markup is not None for l in b.lines):
            mk = formula.tidy_lines(classify.equation_body(b, marked=True)[1])
            if mk == body:
                mk = None
        rebuilt = [l for l in b.lines if l.stacked]
        printed = sum(len(l.rows) if l.rows else 1 for l in b.lines)
        basis = b.basis
        if len(b.lines) > 1:        # the lines of a formula are lines, not words of one paragraph
            lines_plain = "\n".join(l.text for l in b.lines)
            b.item["text"] = "\n".join(l.markup if l.markup is not None else l.text for l in b.lines)
            b.item.pop("plain", None)
            if b.item["text"] != lines_plain:
                b.item["plain"] = lines_plain
        # the block reads as its equation does: the same lines without the blanks inside their brackets
        b.item["text"] = formula.tidy_lines(b.item["text"])
        if b.item.get("plain"):
            b.item["plain"] = formula.tidy_lines(b.item["plain"])
            if b.item["plain"] == b.item["text"]:
                b.item.pop("plain")
        if rebuilt:
            structure = "written on one line"
            kinds = [label for word, label in (("fraction", "fractions as a/b"),
                                               ("root", "roots with the radicand after the sign"),
                                               ("limits", "limits as subscript and superscript"))
                     if any(word in l.note for l in rebuilt)]
            basis = "%s; rows joined by position and written on one line: %s" % (b.basis, ", ".join(kinds))
            b.item["basis"] = basis
        elif printed == 1:
            structure = "linear"
        else:
            structure = "several lines in reading order"
        # `text` is the formula as it reads, scripts marked; `plain` the same characters without the marks
        item = {"id": "e%d" % (len(eqs) + 1), "number": number, "text": mk or body,
                "page": b.page + 1, "bbox": rbox(b.bbox), "block_id": b.id, "lines": printed,
                "basis": basis, "evidence": _evidence(b.page, b.bbox, b.id, how(b.page), mk or body)}
        if mk:
            item["plain"] = body
        item["structure"] = structure
        # a line of a derivation that begins with its relation sign: the left side stands in the formula before
        # (also over a page break: the last formula of one page and the first block of the next)
        prev = eqs[-1] if eqs else None
        if prev is not None and _RELATION_FIRST.match(item["text"]) and 0 <= item["page"] - prev["page"] <= 1 \
                and index_of.get(id(b), 0) - index_of.get(id(prev["_block"]), -9) == 1:
            item["continues"] = prev.get("continues") or prev["id"]
        item["_block"] = b
        eqs.append(item)
        b.item["equation_id"] = item["id"]
    for item in eqs:
        del item["_block"]
    doc["equations"] = eqs
    inline = [e for e in eqs if e["structure"] == "written on one line"]
    if inline:
        uncertain("equations_inline", "%d displayed equations hold fractions, roots or limits; each is written on "
                  "one line, a fraction as a/b, a root with its radicand after the sign, a limit as a subscript or "
                  "superscript of its operator. The printed rows are kept in blocks[].lines[].rows"
                  % len(inline), "info", ids=[e["id"] for e in inline][:_IDS_KEPT])
    multi = [e for e in eqs if e["lines"] > 1 and e["structure"] != "written on one line"]
    if multi:
        uncertain("equations_flattened", "%d displayed equations span several lines (aligned rows, or parts whose "
                  "fraction bar was not found); their symbols are kept in reading order but the two-dimensional "
                  "layout is not" % len(multi), "info", ids=[e["id"] for e in multi][:_IDS_KEPT])
    in_text = [b for b in blocks if b.ref is None and b.role != "equation" and any(l.stacked for l in b.lines)]
    if in_text:
        uncertain("formulas_in_text", "%d blocks of text hold a small fraction, a root or an operator with limits "
                  "inside a line; that line is written from left to right in the same way, and its printed rows "
                  "are kept in blocks[].lines[].rows" % len(in_text), "info", ids=[b.id for b in in_text][:_IDS_KEPT])

    # ---- algorithm floats: the caption and the steps, one per printed line
    algos = []
    for b in blocks:
        if b.role != "algorithm":
            continue
        cap = getattr(b, "caption_block", None)
        item = {"id": "a%d" % (len(algos) + 1), "label": b.flags.get("label"),
                "caption": cap.item["text"] if cap is not None else None,
                "steps": [l.markup if l.markup is not None else l.text for l in b.lines],
                # where each step stands: its box, and how far it is set in from the left edge of the float,
                # which is how a loop shows what belongs to it
                "step_boxes": [rbox((l.x0, l.y0, l.x1, l.y1)) for l in b.lines],
                "step_indents": _step_indents(b.lines),
                "page": b.page + 1, "bbox": rbox(b.bbox), "block_id": b.id, "basis": b.basis,
                "evidence": _evidence(b.page, b.bbox, b.id, how(b.page), b.item["text"])}
        if cap is not None:
            item["caption_evidence"] = _evidence(cap.page, cap.bbox, cap.id, how(cap.page))
        algos.append(item)
        b.item["algorithm_id"] = item["id"]
    doc["algorithms"] = algos

    # ---- footnotes
    foots = []
    last_foot = None
    for b in blocks:
        if b.role != "footnote":
            continue
        # a footnote that breaks off at the foot of a page or column and goes on at the foot of the next; or
        # one whose second line is a block of its own directly under it, because the type changes there
        # (an address in typewriter type, then "submitted on 2015-11-26.")
        elsewhere = last_foot is not None and (
            b.page == last_foot.page + 1 or (b.page == last_foot.page and b.column != last_foot.column))
        under = last_foot is not None and b.page == last_foot.page and b.column == last_foot.column \
            and -0.5 * S <= b.y0 - last_foot.y1 <= 0.9 * S
        if (last_foot is not None and not b.flags.get("mark") and not ends_sentence(last_foot.text)
                and (elsewhere or under)):
            prev = foots[-1]
            prev["text"] = join_lines([prev["text"], b.item["text"]])[0]
            prev.setdefault("continued", []).append({"page": b.page + 1, "bbox": rbox(b.bbox), "block_id": b.id})
            b.item["continued_from"] = last_foot.id
            last_foot.item["continues_in"] = b.id
            last_foot = b
            continue
        last_foot = b
        mark = b.flags.get("mark")
        text = b.item["text"]
        if mark and mark.isdigit() and re.match(r"^%s\s" % re.escape(mark), text):
            # A number that opens a footnote without a period is its raised mark. Where the tool did not
            # report it as raised (the mark stands a word space before its text, or the tool gives no sizes),
            # it is written as the other marks are, so that every footnote begins alike: "^{3} In all cases ..."
            text = "^{%s} %s" % (mark, text[len(mark):].lstrip())
        stored = b.item["text"]
        if text != stored:
            # the block reads as its footnote does; the characters as stored stay in `plain`
            b.item.setdefault("plain", stored)
            b.item["text"] = text
        item = {"id": "fn%d" % (len(foots) + 1), "mark": mark, "text": text,
                "page": b.page + 1, "bbox": rbox(b.bbox), "block_id": b.id, "basis": b.basis,
                "evidence": _evidence(b.page, b.bbox, b.id, how(b.page), text)}
        if text != stored:
            item["plain"] = stored
        if mark:
            # a number stands alone or in a list ("^{1,2}"); the asterisk of text and that of mathematics are
            # one sign, and a sign may stand among other marks ("^{∗†}")
            if mark in _STARS:
                wanted = re.compile(r"\^\{[^}]*[%s][^}]*\}" % re.escape(_STARS))
            elif mark.isdigit():
                wanted = re.compile(r"\^\{(?:[^}]*,)?%s[,}]" % re.escape(mark))
            else:
                wanted = re.compile(r"\^\{[^}]*%s[^}]*\}" % re.escape(mark))
            refs = [o.id for o in blocks if o.page == b.page and o.markup and o.role != "footnote"
                    and wanted.search(o.markup)]
            if refs:
                item["referenced_from"] = refs
        foots.append(item)
    doc["footnotes"] = foots

    # ---- references
    ref_blocks = [b for b in blocks if b.role == "reference"]
    entries, marked = classify.split_references(ref_blocks) if ref_blocks else ([], False)
    refs = []
    for n, e in enumerate(entries, 1):
        item = {"id": "r%d" % n, "label": e["label"], "text": e["text"], "year": e["year"], "doi": e["doi"],
                "arxiv": e["arxiv"], "page": e["page_index"] + 1, "bbox": rbox(e["bbox"]), "block_ids": e["blocks"],
                "evidence": _evidence(e["page_index"], e["bbox"], e["blocks"][0], how(e["page_index"]), e["text"])}
        refs.append(item)
    doc["references"] = refs
    if ref_blocks and not marked:
        # the entries that do not look whole: a few words only, a start in lower case, or no closing stop
        # where the others have one. They are where a split would show
        closed = sum(1 for r in refs if ends_sentence(r["text"]))
        odd = [r["id"] for r in refs if len(r["text"]) < 40 or r["text"][:1].islower()
               or (closed >= 0.8 * len(refs) and not ends_sentence(r["text"]))]
        one = len(odd) == 1
        uncertain("references_split_by_layout", "the reference list has no numeric markers; its %s "
                  "the indentation and spacing of the list and may be split or merged wrongly%s" % (
                      "1 entry follows" if len(refs) == 1 else "%d entries follow" % len(refs),
                      ": %d of them %s not look whole, check %s" % (
                          len(odd), "does" if one else "do", "it" if one else "them") if odd
                      else "; each of them looks whole (none is a fragment, and each ends as the others do)"),
                  "warning" if odd else "info", **({"ids": odd[:_IDS_KEPT]} if odd else {}))

    # ---- furniture and margin text
    kinds = {}
    for r in furn_records:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
        doc["furniture"].append({"id": "p%d-%s%d" % (r["page"] + 1, r["kind"][0], kinds[r["kind"]]),
                                 "kind": r["kind"], "page": r["page"] + 1, "text": r["text"],
                                 "bbox": rbox(r["bbox"]), "basis": r["basis"],
                                 **({"printed_page": r["printed"]} if r.get("printed") else {})})
    for pd in pages:
        for w in pd.rotated:
            box = (w.x0, w.y0, w.x1, w.y1)
            cx, cy = (w.x0 + w.x1) / 2.0, (w.y0 + w.y1) / 2.0
            # the label of an axis runs up the side of its figure: it belongs to the figure, not to the margin
            fig = next((f for f in doc["figures"] if f["page"] == pd.index + 1
                        and f["bbox"][0] - 30.0 <= cx <= f["bbox"][2] + 30.0
                        and f["bbox"][1] - 6.0 <= cy <= f["bbox"][3] + 6.0), None)
            said = " ".join(w.text.split())         # single spaces, as everywhere else
            if fig is not None:
                fig.setdefault("rotated_text", []).append(said)
                continue
            outer = cx <= 0.09 * pd.width or cx >= 0.91 * pd.width or cy <= 0.06 * pd.height or cy >= 0.94 * pd.height
            doc["margin_text"].append({
                "page": pd.index + 1, "text": said, "bbox": rbox(box), "in_margin": bool(outer),
                "basis": "text that does not run left to right, %s; kept out of the reading flow"
                         % ("in the margin of the page" if outer else "inside the page")})

    # ---- pages
    printed = {}
    # a row that holds only the page number says more than a number at the end of a running head
    for kinds in (("page_number",), ("header", "footer")):
        for r in furn_records:
            if r["kind"] in kinds and r.get("printed") and r["page"] not in printed:
                printed[r["page"]] = r["printed"]
    for info in page_info:
        pd = info["pd"]
        cols = len(info["gutters"]) + 1 if info["blocks"] else 0
        page_item = {"page": pd.index + 1, "width": round(pd.width, 1), "height": round(pd.height, 1),
                     "rotation": pd.rotation, "text_layer": pd.text_layer, "method": pd.method,
                     "columns": cols, "gutters": [rbox((g[0], 0, g[1], 0))[::2] for g in info["gutters"]],
                     "words": len(pd.words), "blocks": len(info["blocks"]), "tables": len(info["tables"]),
                     "figures": len(info["figures"]), "notes": list(pd.notes)}
        if pd.label:
            page_item["pdf_label"] = pd.label
        if pd.index in printed:
            page_item["printed_page"] = printed[pd.index]
        if getattr(pd, "ocr", None):
            page_item["ocr"] = pd.ocr
        if pd.geometry != "exact":
            page_item["geometry"] = pd.geometry
        if getattr(pd, "content_rotation", 0):
            page_item["content_rotation"] = pd.content_rotation
        doc["pages"].append(page_item)

    from .quality import build_quality
    build_quality(doc, data, pages, page_info, blocks, furn_records, P, run, n_links, ocr_lang, uncertain)

    # a backend without positions: say so in every locator instead of showing made-up boxes
    page_only = {pd.index + 1: [0.0, 0.0, round(pd.width, 1), round(getattr(pd, "true_height", pd.height), 1)]
                 for pd in pages if pd.geometry == "page-only"}
    if page_only:
        _locate_by_page(doc, page_only)
        for item in doc["pages"]:
            if item["page"] in page_only:
                item["height"] = page_only[item["page"]][3]
                item["geometry"] = "page-only"
        uncertain("located_by_page", "the only backend available (%s) gives no positions: blocks on pages %s are "
                  "located by page number; their boxes are the whole page" % (
                      backend, ", ".join(str(p) for p in sorted(page_only))), "warning", pages=sorted(page_only))

    # an empty list would leave open whether anything was checked: say what was checked, and what was not
    if not doc["uncertainty"] and doc["status"] == "success":
        q = doc["quality"]
        uncertain("nothing_flagged", "the checks of this run flagged nothing: all %d pages have a text layer, all %d "
                  "extracted words are placed, and the numbers of sections, equations, figures, tables and "
                  "references have no gaps. Not checked by the program: the wording of each block against the page "
                  "by eye, and the meaning of formulas and figures"
                  % (q.get("pages", {}).get("total", 0), q.get("coverage", {}).get("words_extracted", 0)), "info")


def _locate_by_page(obj, page_only):
    if isinstance(obj, list):
        for v in obj:
            _locate_by_page(v, page_only)
    elif isinstance(obj, dict):
        if obj.get("page") in page_only and "bbox" in obj:
            obj["bbox"] = list(page_only[obj["page"]])
            obj["located_by"] = "page"
            for ln in obj.get("lines") or ():
                if isinstance(ln, dict) and "bbox" in ln:
                    ln["bbox"] = list(page_only[obj["page"]])
            for c in obj.get("cells") or ():
                if isinstance(c, dict) and "bbox" in c:
                    c["bbox"] = list(page_only[obj["page"]])
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _locate_by_page(v, page_only)


def heights_of(pages, index):
    for pd in pages:
        if pd.index == index:
            return pd.height
    return 792.0
