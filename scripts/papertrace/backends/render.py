"""Render a page to pixels with whatever renderer the machine has.

Order: PyMuPDF, poppler pdftoppm, pypdfium2, mutool. Used for OCR, for finding ruling
lines when a backend reports no vector paths, and for the page overlays.
"""
from __future__ import annotations

import os

from ..envprobe import find_tool, has_module, module_present, run

_docs = {}


def _fitz_doc(path, password):
    fitz = has_module("fitz")
    if fitz is None:
        return None
    key = os.path.abspath(path)
    if key in _docs:
        return _docs[key]
    try:
        doc = fitz.open(path)
        if doc.needs_pass and not (doc.authenticate("") or (password and doc.authenticate(password))):
            doc.close()
            doc = None
    except Exception:
        doc = None
    _docs[key] = doc
    return doc


def close_all():
    for doc in _docs.values():
        try:
            if doc is not None:
                doc.close()
        except Exception:
            pass
    _docs.clear()


def renderer_name():
    if module_present("fitz"):
        return "pymupdf"
    if find_tool("pdftoppm"):
        return "pdftoppm"
    if module_present("pypdfium2"):
        return "pypdfium2"
    if find_tool("mutool"):
        return "mutool"
    return None


def render_png(path, index, dpi, out_png, password=None, clip=None, rotate=0):
    """Write page `index` (0-based) as a PNG. clip is a box in points. Returns True on success."""
    fitz = has_module("fitz")
    doc = _fitz_doc(path, password)
    if doc is not None:
        try:
            page = doc.load_page(index)
            kwargs = {"dpi": int(dpi), "alpha": False}
            if clip is not None:
                kwargs["clip"] = fitz.Rect(*clip)
            if rotate:
                kwargs["matrix"] = fitz.Matrix(dpi / 72.0, dpi / 72.0).prerotate(rotate)
                kwargs.pop("dpi")
            page.get_pixmap(**kwargs).save(out_png)
            return os.path.exists(out_png)
        except Exception:
            pass
    tool = find_tool("pdftoppm")
    if tool and not rotate:
        prefix = out_png[:-4] if out_png.lower().endswith(".png") else out_png
        cmd = [tool, "-f", str(index + 1), "-l", str(index + 1), "-r", str(int(dpi)), "-png", "-singlefile"]
        if password:
            cmd += ["-upw", password]
        if clip is not None:
            s = dpi / 72.0
            cmd += ["-x", str(int(clip[0] * s)), "-y", str(int(clip[1] * s)),
                    "-W", str(max(1, int((clip[2] - clip[0]) * s))), "-H", str(max(1, int((clip[3] - clip[1]) * s)))]
        cmd += [path, prefix]
        code, out, err = run(cmd, timeout=120)
        if code == 0 and os.path.exists(prefix + ".png"):
            if prefix + ".png" != out_png:
                os.replace(prefix + ".png", out_png)
            return True
    pdfium = has_module("pypdfium2")
    if pdfium is not None and has_module("PIL") and clip is None:
        try:
            pdf = pdfium.PdfDocument(path, password=password or None)
            bitmap = pdf[index].render(scale=dpi / 72.0, rotation=rotate)
            bitmap.to_pil().save(out_png)
            pdf.close()
            return os.path.exists(out_png)
        except Exception:
            pass
    tool = find_tool("mutool")
    if tool and clip is None:
        cmd = [tool, "draw", "-q", "-r", str(int(dpi)), "-o", out_png]
        if rotate:
            cmd += ["-R", str(rotate)]
        if password:
            cmd += ["-p", password]
        cmd += [path, str(index + 1)]
        code, out, err = run(cmd, timeout=120)
        if code == 0 and os.path.exists(out_png):
            return True
    return False


def render_gray(path, index, dpi, password=None, workdir=None):
    """Page `index` as 8-bit gray pixels: (width, height, stride, bytes), or None."""
    fitz = has_module("fitz")
    doc = _fitz_doc(path, password)
    if doc is not None:
        try:
            pix = doc.load_page(index).get_pixmap(dpi=int(dpi), colorspace=fitz.csGRAY, alpha=False)
            return pix.width, pix.height, pix.stride, bytes(pix.samples)
        except Exception:
            pass
    tool = find_tool("pdftoppm")
    if tool:
        base = os.path.join(workdir or ".", "gray-%d-%d" % (index + 1, os.getpid()))
        cmd = [tool, "-f", str(index + 1), "-l", str(index + 1), "-r", str(int(dpi)), "-gray", "-singlefile"]
        if password:
            cmd += ["-upw", password]
        cmd += [path, base]
        code, out, err = run(cmd, timeout=120)
        pgm = base + ".pgm"
        if code == 0 and os.path.exists(pgm):
            try:
                with open(pgm, "rb") as fh:
                    blob = fh.read()
                return _parse_pgm(blob)
            finally:
                try:
                    os.remove(pgm)
                except OSError:
                    pass
    pdfium = has_module("pypdfium2")
    if pdfium is not None:
        try:
            pdf = pdfium.PdfDocument(path, password=password or None)
            bitmap = pdf[index].render(scale=dpi / 72.0, grayscale=True)
            res = (bitmap.width, bitmap.height, bitmap.stride, bytes(bitmap.buffer))
            pdf.close()
            return res
        except Exception:
            pass
    return None


def _parse_pgm(blob):
    """Parse a binary PGM (P5) with an 8-bit maximum."""
    if not blob.startswith(b"P5"):
        return None
    pos = 2
    vals = []
    n = len(blob)
    while len(vals) < 3 and pos < n:
        while pos < n and blob[pos:pos + 1].isspace():
            pos += 1
        if blob[pos:pos + 1] == b"#":
            while pos < n and blob[pos:pos + 1] != b"\n":
                pos += 1
            continue
        start = pos
        while pos < n and not blob[pos:pos + 1].isspace():
            pos += 1
        vals.append(int(blob[start:pos]))
    pos += 1
    w, h, maxval = vals
    if maxval > 255:
        return None
    return w, h, w, blob[pos:pos + w * h]
