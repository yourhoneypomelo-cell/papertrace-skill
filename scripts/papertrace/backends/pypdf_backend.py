"""Last-resort extraction with pypdf (or PyPDF2): text in reading order, located by page only.

pypdf reports neither glyph widths nor dependable positions, so no layout is rebuilt from
it. The lines keep the order pypdf gives them, which follows the content stream and is
usually the reading order; each line gets a font size and a font name, which is enough
for headings, captions and reference entries. Boxes are placeholders: the result locates
these blocks by page and says so. Tables are not rebuilt in this mode.
"""
from __future__ import annotations

import time

from ..envprobe import has_module, module_present, module_version
from ..ir import DocData, PageData, PdfError, Word
from ..textnorm import clean_text, font_facts, is_cjk, math_ratio
from .common import classify_text_layer

NAME = "pypdf"


def _lib():
    return has_module("pypdf") or has_module("PyPDF2")


def available():
    return module_present("pypdf") or module_present("PyPDF2")


def extract(path, password=None, deadline=None, pages=None):
    lib = _lib()
    data = DocData(path, NAME, module_version("pypdf") or module_version("PyPDF2") or "")
    try:
        reader = lib.PdfReader(path, strict=False)
    except Exception as exc:
        raise PdfError("open_failed", "pypdf cannot open the file: %s: %s" % (type(exc).__name__, exc))
    if reader.is_encrypted:
        data.encrypted = True
        ok = False
        for pw, how in (("", "empty-password"), (password, "supplied-password")):
            if pw is None:
                continue
            try:
                if reader.decrypt(pw):
                    ok = True
                    data.unlock = how
                    break
            except Exception:
                continue
        if not ok:
            raise PdfError("encrypted", "the PDF asks for a password and none that works was supplied")
    try:
        meta = reader.metadata or {}
        for k, v in meta.items():
            if isinstance(v, str) and v.strip():
                data.metadata[str(k).lstrip("/").lower()] = clean_text(v).strip()
    except Exception:
        pass
    try:
        n = len(reader.pages)
    except Exception as exc:
        raise PdfError("open_failed", "pypdf cannot read the page tree: %s" % exc)
    data.page_count = n
    for i in range(n):
        if pages is not None and i not in pages:
            continue
        if deadline and time.time() > deadline:
            data.pages_skipped.append(i)
            continue
        try:
            data.pages.append(_page(reader.pages[i], i))
        except Exception as exc:
            pd = PageData(i, 612, 792)
            pd.notes.append("page could not be read: %s: %s" % (type(exc).__name__, exc))
            data.pages.append(pd)
            data.warnings.append("page %d could not be read by pypdf: %s" % (i + 1, exc))
    data.warnings.append("pypdf gives no dependable positions: the text keeps pypdf's own order, blocks are "
                         "located by page only, and tables are not rebuilt")
    return data


def _page(page, index):
    box = page.cropbox if page.cropbox is not None else page.mediabox
    W, H = float(box.width), float(box.height)
    rot = int(page.get("/Rotate", 0) or 0)
    pd = PageData(index, W, H, rot)
    pd.geometry = "page-only"
    chunks = []

    def visit(text, cm, tm, font_dict, font_size):
        if not text:
            return
        name = ""
        if font_dict:
            try:
                name = str(font_dict.get("/BaseFont", "")).lstrip("/")
            except Exception:
                name = ""
        chunks.append((text, float(font_size or 0) or 10.0, name))

    try:
        page.extract_text(visitor_text=visit)
    except TypeError:
        chunks.append((page.extract_text() or "", 10.0, ""))

    # lines of text, each with the font of most of its characters
    lines = []
    cur = []
    for text, size, name in chunks:
        parts = clean_text(text).split("\n")
        for k, part in enumerate(parts):
            if k:
                lines.append(cur)
                cur = []
            if part:
                cur.append((part, size, name))
    lines.append(cur)
    lines = [ln for ln in lines if any(p.strip() for p, _s, _n in ln)]

    words = []
    count = 0
    sample = []
    margin = 0.09 * W
    n = max(1, len(lines))
    # lines are stacked on a virtual page tall enough to keep them apart; the true page
    # size is kept for the output, where these blocks are located by page only
    step = 14.0
    y = 0.08 * H
    pd.true_height = H
    pd.height = max(H, y + n * step + 0.08 * H)
    for ln in lines:
        weights = {}
        for part, size, name in ln:
            weights[(round(size, 1), name)] = weights.get((round(size, 1), name), 0) + len(part.strip())
        (size, name), _ = max(weights.items(), key=lambda kv: kv[1])
        size = min(size, 40.0) or 10.0
        bold, italic, mono, mathfont = font_facts(name)
        text = "".join(p for p, _s, _n in ln)
        x = margin
        for token in text.split():
            width = sum(size if is_cjk(c) else 0.5 * size for c in token)
            if x + width > W - margin:
                width = max(1.0, W - margin - x)
            w = Word(token, x, y, x + width, y + 0.7 * step, size=size, font=name, bold=bold, italic=italic,
                     page=index, base=y + 0.55 * step, mono=mono, math=mathfont or math_ratio(token) >= 0.5)
            words.append(w)
            count += len(token)
            if len(sample) < 4000:
                sample.append(token)
            x = min(W - margin - 1.0, x + width + 0.28 * size)
        y += step
    pd.words = words
    classify_text_layer(pd, count, "".join(sample), 0.0)
    if pd.text_layer == "text" and count < 15:
        pd.text_layer = "sparse"
        pd.method = "none"
    return pd
