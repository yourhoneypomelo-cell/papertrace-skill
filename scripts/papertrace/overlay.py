"""Page pictures with every block outlined and numbered in reading order.

A reviewer can see at a glance whether columns were read in the right order and what each
box was taken for. Needs PyMuPDF, or Pillow together with any page renderer; without them
the overlays are skipped and the result says so.
"""
from __future__ import annotations

import os
import time

from .backends.render import render_png
from .envprobe import has_module

COLORS = {
    "title": (0.80, 0.10, 0.10), "heading": (0.85, 0.35, 0.00), "paragraph": (0.10, 0.35, 0.80),
    "abstract": (0.10, 0.55, 0.55), "table": (0.10, 0.55, 0.15), "figure": (0.55, 0.20, 0.70),
    "equation": (0.75, 0.10, 0.55), "footnote": (0.45, 0.45, 0.45), "reference": (0.35, 0.35, 0.65),
    "figure_caption": (0.55, 0.20, 0.70), "table_caption": (0.10, 0.55, 0.15),
}
DEFAULT = (0.25, 0.25, 0.25)


def _label(b):
    """What is printed at a box: "b12 table" for block p8-b12 on the picture of page 8."""
    return "%s %s" % (b["id"].split("-", 1)[-1], b["role"])


def write_overlays(pdf_path, doc, outdir, password=None, max_pages=40, dpi=110, deadline=None):
    """Write pages/page-NNN.png. Returns (list of relative paths, note or None).

    Every block is outlined and labelled with the last part of its id over its top left corner,
    so a box on the picture of page 8 that says "b12" is block p8-b12 of the result.
    At 110 dots per inch an index in 7 pt type is ten pixels high and can be read; at 80 it could not,
    and the pictures are what a formula or a table is checked against. A page takes about 0.1 s."""
    by_page = {}
    for b in doc["blocks"]:
        by_page.setdefault(b["page"], []).append(b)
    furn = {}
    for f in doc.get("furniture", []):
        furn.setdefault(f["page"], []).append(f)
    pages = sorted(by_page)[:max_pages]
    if not pages:
        return [], "no blocks to draw"
    turned = {p["page"]: p.get("content_rotation", 0) for p in doc.get("pages", [])}
    pdir = os.path.join(outdir, "pages")
    os.makedirs(pdir, exist_ok=True)
    fitz = has_module("fitz")
    files = []
    if fitz is not None:
        try:
            pdf = fitz.open(pdf_path)
            if pdf.needs_pass:
                if not (pdf.authenticate("") or (password and pdf.authenticate(password))):
                    return [], "the PDF could not be reopened for drawing"
            for pno in pages:
                if deadline and time.time() > deadline:
                    break
                page = pdf.load_page(pno - 1)
                if page.rotation:
                    page.remove_rotation()
                if turned.get(pno):
                    page.set_rotation(turned[pno])      # the same turn the parser applied to sideways text
                    page.remove_rotation()
                shape = page.new_shape()
                writers = {}            # one text writer per colour: far faster than a call per label
                for b in by_page[pno]:
                    color = COLORS.get(b["role"], DEFAULT)
                    rect = fitz.Rect(*b["bbox"])
                    shape.draw_rect(rect)
                    shape.finish(color=color, width=0.7)
                    tw = writers.get(color)
                    if tw is None:
                        tw = writers[color] = fitz.TextWriter(page.rect, color=color)
                    # over the corner, not inside the box: the first word of the block stays readable
                    tw.append((rect.x0 + 1, max(6.0, rect.y0 - 1.0)), _label(b), fontsize=5.5)
                for f in furn.get(pno, ()):
                    shape.draw_rect(fitz.Rect(*f["bbox"]))
                    shape.finish(color=(0.6, 0.6, 0.6), width=0.5, dashes="[2 2] 0")
                shape.commit()
                for tw in writers.values():
                    tw.write_text(page)
                out = os.path.join(pdir, "page-%03d.png" % pno)
                page.get_pixmap(dpi=dpi, alpha=False).save(out)
                files.append("pages/page-%03d.png" % pno)
            pdf.close()
            total = len(by_page)
            if len(files) < len(pages):
                return files, "page pictures stopped at the time limit: %d of %d pages were drawn" % (len(files), total)
            if len(pages) < total:
                return files, "page pictures were made for the first %d of %d pages" % (len(pages), total)
            return files, None
        except Exception as exc:
            return files, "overlays failed: %s: %s" % (type(exc).__name__, exc)
    if has_module("PIL") is None:
        return [], "no drawing library (PyMuPDF or Pillow) is installed, so page overlays were not made"
    try:
        from PIL import Image, ImageDraw
        scale = dpi / 72.0
        for pno in pages:
            if deadline and time.time() > deadline:
                break
            out = os.path.join(pdir, "page-%03d.png" % pno)
            if not render_png(pdf_path, pno - 1, dpi, out, password=password):
                return files, "no page renderer is available, so page overlays were not made"
            img = Image.open(out).convert("RGB")
            draw = ImageDraw.Draw(img)
            for b in by_page[pno]:
                color = tuple(int(255 * c) for c in COLORS.get(b["role"], DEFAULT))
                x0, y0, x1, y1 = (v * scale for v in b["bbox"])
                draw.rectangle([x0, y0, x1, y1], outline=color, width=1)
                draw.text((x0 + 1, max(0, y0 - 10)), _label(b), fill=color)
            img.save(out)
            files.append("pages/page-%03d.png" % pno)
        return files, None
    except Exception as exc:
        return files, "overlays failed: %s: %s" % (type(exc).__name__, exc)
