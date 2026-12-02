"""Extraction with PyMuPDF: characters with exact boxes and baselines, vector rules, images."""
from __future__ import annotations

import re
import time

from ..envprobe import has_module, module_present
from ..ir import DocData, PageData, PdfError, Region, Rule, Word
from ..textnorm import clean_text, hang_of, is_extension_font, omx_sign
from .charwords import chars_to_words
from .common import BAR_MIN, add_rule, classify_text_layer, cluster_boxes

NAME = "pymupdf"
MAX_PATHS = 40000


def available():
    return module_present("fitz")


def open_document(path, password=None):
    fitz = has_module("fitz")
    try:
        doc = fitz.open(path)
    except Exception as exc:
        raise PdfError("open_failed", "PyMuPDF cannot open the file: %s" % exc)
    if not getattr(doc, "is_pdf", True):
        doc.close()
        raise PdfError("not_a_pdf", "the file is not a PDF document")
    unlock = "none"
    encrypted = False
    if doc.needs_pass:
        encrypted = True
        if doc.authenticate(""):
            unlock = "empty-password"
        elif password and doc.authenticate(password):
            unlock = "supplied-password"
        else:
            doc.close()
            raise PdfError("encrypted", "the PDF asks for a password and none that works was supplied")
    elif (doc.metadata or {}).get("encryption"):
        encrypted = True
        unlock = "empty-password"
    return doc, encrypted, unlock


def extract(path, password=None, deadline=None, pages=None):
    fitz = has_module("fitz")
    doc, encrypted, unlock = open_document(path, password)
    data = DocData(path, NAME, getattr(fitz, "VersionBind", "") or getattr(fitz, "__version__", ""))
    data.encrypted = encrypted
    data.unlock = unlock
    data.repaired = bool(getattr(doc, "is_repaired", False))
    data.page_count = doc.page_count
    data.metadata = {k: v for k, v in (doc.metadata or {}).items() if v}
    try:
        for lvl, title, pno in doc.get_toc(simple=True):
            data.outline.append((int(lvl), clean_text(title).strip(), int(pno)))
    except Exception:
        pass
    flags = fitz.TEXT_PRESERVE_WHITESPACE | getattr(fitz, "TEXT_MEDIABOX_CLIP", 0)
    for i in range(doc.page_count):
        if pages is not None and i not in pages:
            continue
        if deadline and time.time() > deadline:
            data.pages_skipped.append(i)
            continue
        try:
            data.pages.append(_page(fitz, doc, i, flags))
        except Exception as exc:
            pd = PageData(i, 612, 792)
            pd.notes.append("page could not be read: %s: %s" % (type(exc).__name__, exc))
            data.pages.append(pd)
            data.warnings.append("page %d could not be read by PyMuPDF: %s" % (i + 1, exc))
    doc.close()
    return data


def _page(fitz, doc, i, flags):
    page = doc.load_page(i)
    rot = page.rotation
    if rot:
        try:
            page.remove_rotation()
        except Exception:
            pass
    chars, rotated, fontflags, sample, count, turned = _read_text(page, flags, i)
    content_rot = 0
    sideways = sum(turned.values())
    if sideways >= 40 and sideways >= 0.7 * (sideways + count):
        # most text runs sideways or upside down: turn the page until it reads left to right
        steps = {"up": (90, 180), "down": (270, 180), "flip": (180,)}[max(turned, key=turned.get)]
        total = 0
        for step in steps:
            try:
                page.set_rotation(step)
                page.remove_rotation()
            except Exception:
                break
            total = (total + step) % 360
            again = _read_text(page, flags, i)
            if again[4] >= 0.7 * (again[4] + sum(again[5].values())):
                chars, rotated, fontflags, sample, count, turned = again
                content_rot = total
                break
    rect = page.rect
    pd = PageData(i, rect.width, rect.height, rot)
    pd.rotated = rotated
    if rot:
        pd.notes.append("page rotation %d was normalized" % rot)
    if content_rot:
        pd.content_rotation = content_rot
        pd.notes.append("the text of this page runs sideways; it was read with the page turned %d degrees "
                        "clockwise, and the boxes refer to the turned page" % content_rot)
    try:
        label = page.get_label()
        pd.label = label or None
    except Exception:
        pd.label = None
    pd.raw_chars = count

    scissors = []
    try:
        scissors = _drawings(page, pd)
    except Exception as exc:
        pd.notes.append("vector drawings not read: %s" % exc)
    img_area = 0.0
    try:
        for info in page.get_image_info():
            # the box of a picture is that of the whole picture; where the page shows a part of it only
            # (\includegraphics with trim and clip), the part is the clip path that was set for it
            x0, y0, x1, y1 = _shown(info["bbox"], scissors)
            x0, y0 = max(0.0, x0), max(0.0, y0)
            x1, y1 = min(rect.width, x1), min(rect.height, y1)
            if x1 - x0 >= 20 and y1 - y0 >= 20:
                pd.regions.append(Region(x0, y0, x1, y1, "image", i))
                img_area += (x1 - x0) * (y1 - y0)
            else:
                # dvips and some other producers draw every rule as a one-pixel image stretched to its size
                add_rule(pd, x0, y0, x1, y1)
    except Exception:
        pass

    # after the rules: the bar over a radicand tells on which line its root sign stands
    words = chars_to_words(chars, i, [r for r in pd.rules if r.orient == "h"] + pd.bars, pd.notes)
    words = _repair_linked_addresses(page, words)
    for w in words:
        fl = fontflags.get(w.font, 0)
        if fl & 16:
            w.bold = True
        if fl & 2:
            w.italic = True
        if fl & 8:
            w.mono = True
    pd.words = words

    classify_text_layer(pd, count, "".join(sample), img_area)
    return pd


def _repair_linked_addresses(page, words):
    """Where a link annotation holds an address and the text under it is a broken piece of that address,
    the annotation has the whole address. Ordinary words that a link covers ("click here") stay as printed."""
    try:
        links = page.get_links() or []
    except Exception:
        return words
    drop = set()
    for link in links:
        uri = " ".join(str(link.get("uri") or "").split())
        if not re.match(r"https?://\S+$", uri):
            continue
        box = link.get("from")
        if box is None:
            continue
        x0, y0, x1, y1 = float(box.x0), float(box.y0), float(box.x1), float(box.y1)
        hits = [w for w in words if w.x1 > x0 + 0.5 and w.x0 < x1 - 0.5 and w.y1 > y0 + 0.5 and w.y0 < y1 - 0.5]
        if not hits:
            continue
        shown = re.sub(r"\s+", "", "".join(w.text for w in hits))
        if shown == uri or uri in shown:
            continue
        if not re.match(r"https?:|www\.", shown, re.I):
            continue
        if not (uri.startswith(shown) or shown.startswith(uri[:max(8, len(shown) - 2)])):
            continue
        hits.sort(key=lambda w: (round(w.y0, 1), w.x0))
        hits[0].text = uri
        if hits[0].markup is not None:
            hits[0].markup = uri
        drop.update(id(w) for w in hits[1:])
    return [w for w in words if id(w) not in drop] if drop else words


def _read_text(page, flags, index):
    """Characters of the lines that run left to right, and what runs in other directions.

    Returns (chars, sideways lines as Words, font flags, sample of characters, count of
    characters, {direction: characters}) where direction is 'up', 'down' or 'flip'.
    """
    raw = page.get_text("rawdict", flags=flags)
    chars = []
    unknown = []        # (index in chars, origin x, origin y) of extension-font glyphs without Unicode
    brackets = []       # the same for every glyph of the extension font
    tall = []           # indices of characters whose box is far taller than their type
    rotated = []
    fontflags = {}
    sample = []
    count = 0
    turned = {}
    for block in raw.get("blocks", ()):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", ()):
            dx, dy = line.get("dir", (1.0, 0.0))
            horizontal = abs(dy) < 0.2 and dx > 0.8
            if not horizontal:
                text = "".join(ch.get("c", "") for span in line.get("spans", ()) for ch in span.get("chars", ()))
                text = clean_text(text).strip()
                if text:
                    x0, y0, x1, y1 = line["bbox"]
                    size = line["spans"][0].get("size", 0) if line.get("spans") else 0
                    rotated.append(Word(text, x0, y0, x1, y1, size=size, page=index))
                    kind = "up" if dy < -0.8 else "down" if dy > 0.8 else "flip" if dx < -0.8 else None
                    if kind:
                        turned[kind] = turned.get(kind, 0) + len(text.replace(" ", ""))
                continue
            for span in line.get("spans", ()):
                size = span.get("size", 0.0)
                font = span.get("font", "")
                fontflags[font] = fontflags.get(font, 0) | int(span.get("flags", 0))
                extension = is_extension_font(font)
                for ch in span.get("chars", ()):
                    c = ch.get("c", "")
                    x0, y0, x1, y1 = ch["bbox"]
                    if extension and c == "\ufffd":
                        unknown.append((len(chars), ch["origin"][0], ch["origin"][1]))
                    hang = hang_of(c) if extension else 0.0
                    if hang:
                        # the PDF names this glyph of the extension font; like all of them it hangs from its origin
                        oy = ch["origin"][1]
                        h = hang * size
                        chars.append((c, x0, oy, x1, oy + h, size, font, oy + h / 2.0 + 0.25 * size, True))
                    else:
                        if not extension and size > 0 and y1 - y0 > 1.6 * size:
                            tall.append(len(chars))
                        chars.append((c, x0, y0, x1, y1, size, font, ch["origin"][1]))
                    if extension and not c.isspace():
                        brackets.append((len(chars) - 1, ch["origin"][0], ch["origin"][1]))
                    if not c.isspace():
                        count += 1
                        if len(sample) < 4000:
                            sample.append(c)
    if unknown:
        _name_extension_signs(page, flags, chars, unknown)
    if brackets:
        _seat_extension_brackets(page, flags, chars, brackets)
    if tall:
        # the Founder faces of Chinese journals (NEU-BZ) report a box 2.4 times their size: the numerator 1 of the
        # exponent 1/2+α in buct-16450, (3), reached under its bar. A script in such a face gets a box of its
        # type size on its baseline; the letters of the line keep theirs, which the lines are cut by
        sizes = sorted(round(c[5], 1) for c in chars if c[0].strip())
        line_size = max(set(sizes), key=sizes.count) if sizes else 0.0
        for k in tall:
            c, x0, _y0, x1, _y1, size, font, base = chars[k][:8]
            if size <= 0.8 * line_size:
                chars[k] = (c, x0, base - 0.8 * size, x1, base + 0.2 * size, size, font, base)
    return chars, rotated, fontflags, sample, count, turned


def _seat_extension_brackets(page, flags, chars, brackets):
    """Give the glyphs of the TeX extension font the box of their ink.

    Where the PDF gives a large bracket its Unicode value, its size is not known from its code, and the box
    PyMuPDF reports is that of a letter on the line of its origin: the parentheses of L(w_Aj, w_Ej) in
    cje-2026.04.04.001, (1), stood over what they enclose and were read as a line of their own. The heights
    of the fixed encoding are those of cmex, and the pieces of a bracket of txex are shorter: the right
    bracket of the same formula reached 10 pt below its ink and took the exponent 1/2 beside it. The page
    is read once more with the boxes of the glyph outlines."""
    fitz = has_module("fitz")
    accurate = getattr(fitz, "TEXT_ACCURATE_BBOXES", None)
    if not accurate:
        return
    try:
        raw = page.get_text("rawdict", flags=flags | accurate)
    except Exception:
        return
    boxes = {}
    for block in raw.get("blocks", ()):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", ()):
            for span in line.get("spans", ()):
                if is_extension_font(span.get("font", "")):
                    for ch in span.get("chars", ()):
                        boxes[(round(ch["origin"][0], 1), round(ch["origin"][1], 1))] = ch["bbox"]
    for k, ox, oy in brackets:
        box = boxes.get((round(ox, 1), round(oy, 1)))
        if box is None:
            continue
        c, x0, y0, x1, y1, size, font, base = chars[k][:8]
        ink = len(chars[k]) > 8 and chars[k][8]
        top, bottom = float(box[1]), float(box[3])
        if bottom <= top:
            continue        # a glyph without ink, such as a space
        if bottom - top >= 1.1 * size:
            chars[k] = (c, x0, top, x1, bottom, size, font, (top + bottom) / 2.0 + 0.25 * size, True)
        elif ink:
            chars[k] = (c, x0, top, x1, bottom, size, font, base, True)     # a piece of a bracket


def _name_extension_signs(page, flags, chars, unknown):
    """Give the large operators and delimiters of the TeX extension font their Unicode characters.

    These glyphs have no Unicode value in the PDF. The page is read once more with the glyph
    codes in place of the unknown characters, and each code is looked up in the fixed encoding
    of that font. The glyph hangs below its origin, so its box and baseline are set from the
    height the encoding gives: a sum sign then stands on the line of the formula it belongs to.
    """
    fitz = has_module("fitz")
    cid = getattr(fitz, "TEXT_CID_FOR_UNKNOWN_UNICODE", None) or getattr(fitz, "TEXT_USE_CID_FOR_UNKNOWN_UNICODE", None)
    if not cid:
        return
    try:
        raw = page.get_text("rawdict", flags=flags | cid)
    except Exception:
        return
    codes = {}
    for block in raw.get("blocks", ()):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", ()):
            for span in line.get("spans", ()):
                if is_extension_font(span.get("font", "")):
                    for ch in span.get("chars", ()):
                        if ch.get("c"):
                            codes[(round(ch["origin"][0], 1), round(ch["origin"][1], 1))] = ord(ch["c"][0])
    for k, ox, oy in unknown:
        code = codes.get((round(ox, 1), round(oy, 1)))
        if code is None:
            continue
        sign, height = omx_sign(code)
        if sign is None:
            continue
        _c, x0, y0, x1, y1, size, font, _base = chars[k]
        if height <= 0:
            chars[k] = (sign, x0, y0, x1, y1, size, font, oy)       # an accent: it stays over its letter
            continue
        h = height * size
        chars[k] = (sign, x0, oy, x1, oy + h, size, font, oy + h / 2.0 + 0.25 * size, True)


def _shown(box, scissors):
    """The part of a picture that the page shows: its box, or the clip path that cuts it.

    A clip path belongs to a picture when it lies inside the box of the picture and shares two of its four
    sides: that is how a picture is cut (a strip at its top, its left half). Of several, the smallest."""
    x0, y0, x1, y1 = [float(v) for v in box]
    area = max(1.0, (x1 - x0) * (y1 - y0))
    best = None
    for s in scissors:
        if not (s[0] >= x0 - 1.5 and s[1] >= y0 - 1.5 and s[2] <= x1 + 1.5 and s[3] <= y1 + 1.5):
            continue
        shared = sum(1 for a, b in zip(s, (x0, y0, x1, y1)) if abs(a - b) <= 1.5)
        cut = (s[2] - s[0]) * (s[3] - s[1])
        if shared >= 2 and s[2] - s[0] >= 20 and s[3] - s[1] >= 20 and cut < 0.97 * area \
                and (best is None or cut < best[0]):
            best = (cut, s)
    return best[1] if best else (x0, y0, x1, y1)


def _drawings(page, pd):
    """Rules, bars and regions of vector graphics of a page. Returns the boxes of its clip paths."""
    getter = getattr(page, "get_cdrawings", None) or page.get_drawings
    try:
        paths = getter(extended=True)       # with the clip paths, which say how far a picture is shown
    except TypeError:
        paths = getter()
    scissors = []
    for path in paths:
        if path.get("type") == "clip" and path.get("scissor") is not None:
            try:
                scissors.append(_rect(path["scissor"]))
            except Exception:
                pass
    paths = [p for p in paths if p.get("type") not in ("clip", "group")]
    if len(paths) > MAX_PATHS:
        pd.notes.append("%d vector paths on the page; only the first %d were read" % (len(paths), MAX_PATHS))
        paths = paths[:MAX_PATHS]
    W, H = pd.width, pd.height
    graphics = []
    weights = []
    for path in paths:
        kind = path.get("type", "s")
        stroked = "s" in kind
        for item in path.get("items", ()):
            op = item[0]
            if op == "l":
                (ax, ay), (bx, by) = _pt(item[1]), _pt(item[2])
                dx, dy = abs(bx - ax), abs(by - ay)
                if dy <= 1.0 and dx >= 8:
                    pd.rules.append(Rule(min(ax, bx), (ay + by) / 2, max(ax, bx), (ay + by) / 2, "h", pd.index))
                elif dx <= 1.0 and dy >= 8:
                    pd.rules.append(Rule((ax + bx) / 2, min(ay, by), (ax + bx) / 2, max(ay, by), "v", pd.index))
                elif dy <= 0.6 and dx >= BAR_MIN:
                    pd.bars.append(Rule(min(ax, bx), (ay + by) / 2, max(ax, bx), (ay + by) / 2, "h", pd.index))
                else:
                    graphics.append((min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)))
                    weights.append(1)
            elif op == "re":
                x0, y0, x1, y1 = _rect(item[1])
                w, h = x1 - x0, y1 - y0
                if add_rule(pd, x0, y0, x1, y1):
                    pass
                elif stroked and w >= 10 and h >= 10 and w < W * 0.98:
                    pd.rules.append(Rule(x0, y0, x1, y0, "h", pd.index))
                    pd.rules.append(Rule(x0, y1, x1, y1, "h", pd.index))
                    pd.rules.append(Rule(x0, y0, x0, y1, "v", pd.index))
                    pd.rules.append(Rule(x1, y0, x1, y1, "v", pd.index))
            else:
                r = path.get("rect")
                if r is not None:
                    x0, y0, x1, y1 = _rect(r)
                    if x1 - x0 < W * 0.98 or y1 - y0 < H * 0.98:
                        graphics.append((x0, y0, x1, y1))
                        weights.append(max(1, len(path.get("items", ()))))    # one path, many strokes
                break
    for x0, y0, x1, y1 in cluster_boxes(graphics, W, H, weights=weights):
        pd.regions.append(Region(x0, y0, x1, y1, "drawing", pd.index))
    return scissors


def _pt(p):
    try:
        return float(p[0]), float(p[1])
    except Exception:
        return float(p.x), float(p.y)


def _rect(r):
    try:
        return float(r[0]), float(r[1]), float(r[2]), float(r[3])
    except Exception:
        return float(r.x0), float(r.y0), float(r.x1), float(r.y1)
