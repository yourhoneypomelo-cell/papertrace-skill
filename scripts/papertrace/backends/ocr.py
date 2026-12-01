"""OCR with tesseract for pages that have no usable text layer.

Each page is rendered, recognized with word boxes and confidences, and checked: a page
that reads badly is tried again upright (when orientation data is installed) and at a
higher resolution with more contrast, and the better reading is kept. Low-confidence
words are reported, never silently corrected.
"""
from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

from ..envprobe import find_tool, has_module, run, tesseract_langs
from ..ir import Word
from ..textnorm import clean_text, cjk_ratio, math_ratio
from .render import render_png, renderer_name

LOW_CONF = 60.0
_CJK_LANGS = ("chi_sim", "chi_tra", "jpn", "kor")


def available():
    return find_tool("tesseract") is not None and renderer_name() is not None


def pick_language(hint_text=""):
    """Languages for tesseract, from what is installed and what the document looks like."""
    langs = [l for l in tesseract_langs() if l not in ("osd", "equ", "snum")]
    if not langs:
        return None
    chosen = []
    if hint_text and cjk_ratio(hint_text) > 0.15:
        for l in _CJK_LANGS:
            if l in langs:
                chosen.append(l)
                break
    if "eng" in langs:
        chosen.append("eng")
    if not chosen:
        chosen.append(langs[0])
    return "+".join(chosen)


def _tesseract(png, outbase, lang, psm=3, timeout=150):
    """Run tesseract with hOCR output: word boxes, confidences, and per line a baseline and a type size.

    The picture goes in through standard input and the hOCR comes back through standard output, so that no
    file name reaches tesseract: on Windows it cannot create an output file in a folder whose name holds
    letters outside the code page of the machine ("could not create hOCR output file"), and every page of a
    scan came back unread there. A tesseract that does not read standard input gets the two file names."""
    tool = find_tool("tesseract")
    try:
        with open(png, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return None, "the page picture cannot be read: %s" % exc
    code, out, err = run([tool, "stdin", "stdout", "-l", lang, "--psm", str(psm), "hocr"], timeout=timeout,
                         input_bytes=data)
    if code == 0 and b"ocr_page" in out:
        return out.decode("utf-8", "replace"), ""
    code, out, err = run([tool, png, outbase, "-l", lang, "--psm", str(psm), "hocr"], timeout=timeout)
    hocr = outbase + ".hocr"
    if code != 0 or not os.path.exists(hocr):
        return None, err.strip()[:200]
    with open(hocr, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    try:
        os.remove(hocr)
    except OSError:
        pass
    return text, ""


_TAG = re.compile(r"<span\s+class=['\"](ocr_line|ocr_header|ocr_caption|ocr_textfloat|ocrx_word)['\"][^>]*?"
                  r"title=(['\"])(.*?)\2[^>]*>", re.S)
_BBOX = re.compile(r"bbox\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)")
_XSIZE = re.compile(r"x_size\s+([\d.]+)")
_BASE = re.compile(r"baseline\s+(-?[\d.]+)\s+(-?[\d.]+)")
_CONF = re.compile(r"x_wconf\s+([\d.]+)")
_ANGLE = re.compile(r"textangle\s+(-?[\d.]+)")
_STRIP = re.compile(r"<[^>]+>")


def _parse_hocr(text, scale, page, dx=0.0, dy=0.0, turned=None):
    """Words in points from tesseract hOCR. scale converts pixels to points.

    The type size comes from the line's x_size, which tesseract estimates from the letter
    shapes; the height of a line box would vary with the ascenders and descenders that
    happen to occur in it, and headings could not be told from text.

    A line that tesseract reports with a text angle runs up or down the page: the stamp of a
    preprint server in the margin, the label of an axis. Its words are not words of a text row.
    Each such line is given to `turned` as one Word with the box of the line, as the backends for
    a text layer give text that does not run left to right; without that list they are left out.
    """
    import html as html_mod
    words = []
    line = None     # (x0, y1, slope, offset, size_px)
    side = None     # the turned line that is being read: [box in pixels, size in pixels, texts]

    def close():
        if side is not None and side[2] and turned is not None:
            (bx0, by0, bx1, by1), size_px, texts = side
            turned.append(Word(" ".join(texts), bx0 * scale + dx, by0 * scale + dy, bx1 * scale + dx,
                               by1 * scale + dy, size=max(4.0, size_px * scale * 1.04), page=page))

    for m in _TAG.finditer(text):
        kind, title = m.group(1), m.group(3)
        box = _BBOX.search(title)
        if not box:
            continue
        x0, y0, x1, y1 = (int(v) for v in box.groups())
        if kind != "ocrx_word":
            close()
            side = None
            size = _XSIZE.search(title)
            base = _BASE.search(title)
            angle = _ANGLE.search(title)
            if angle and 45.0 <= abs(float(angle.group(1))) % 180.0 <= 135.0:
                side = [(x0, y0, x1, y1), float(size.group(1)) if size else float(x1 - x0), []]
                continue
            line = (x0, y1, float(base.group(1)) if base else 0.0, float(base.group(2)) if base else -0.2 * (y1 - y0),
                    float(size.group(1)) if size else float(y1 - y0))
            continue
        end = text.find("</span>", m.end())
        raw = text[m.end():end if end >= 0 else m.end()]
        t = clean_text(html_mod.unescape(_STRIP.sub("", raw))).strip()
        conf = _CONF.search(title)
        if not t or conf is None:
            continue
        if side is not None:
            side[2].append(t)
            continue
        if line is None:
            line = (x0, y1, 0.0, -0.2 * (y1 - y0), float(y1 - y0))
        lx0, ly1, slope, offset, size_px = line
        base_px = ly1 + offset + slope * (x0 - lx0)
        size = max(4.0, size_px * scale * 1.04)     # measured: x_size is about 0.96 of the type size
        base_pt = base_px * scale + dy
        w = Word(t, x0 * scale + dx, base_pt - 0.75 * size, x1 * scale + dx, base_pt + 0.25 * size, size=size,
                 page=page, conf=float(conf.group(1)), base=base_pt)
        w.math = math_ratio(t) >= 0.5
        words.append(w)
    close()
    _snap_sizes(words)
    return words


def _snap_sizes(words):
    """Give lines of the same type size one value.

    OCR estimates the size line by line and scatters by a few percent; left as it is, the
    scatter would look like a change of font inside a paragraph.
    """
    if not words:
        return
    values = sorted({round(w.size, 2) for w in words})
    weight = {}
    for w in words:
        key = round(w.size, 2)
        weight[key] = weight.get(key, 0) + len(w.text)
    # The size most of the text has is the size of the body. The estimates for lines of that one size
    # scatter around it, more below than above (measured on a scan at 200 dpi: 8.2 to 10.3 for lines of
    # 9.5), and clusters that start at the smallest value cut that scatter in two: a paragraph then
    # breaks wherever a line falls on the other side. So what lies near the body size is the body size.
    body = max(values, key=lambda v: weight[v])
    near = [v for v in values if 0.86 * body <= v <= 1.10 * body]
    rest = [v for v in values if v not in near]
    clusters = [near]
    for v in rest:
        if len(clusters) > 1 and v <= clusters[-1][0] * 1.12 and (v < body) == (clusters[-1][0] < body):
            clusters[-1].append(v)
        else:
            clusters.append([v])
    snap = {}
    for members in clusters:
        total = sum(weight[v] for v in members)
        acc = 0
        rep = members[-1]
        for v in members:
            acc += weight[v]
            if acc * 2 >= total:
                rep = v
                break
        for v in members:
            snap[v] = round(rep, 1)
    for w in words:
        old = w.size
        w.size = snap[round(old, 2)]
        w.y0 = w.base - 0.75 * w.size
        w.y1 = w.base + 0.25 * w.size


def _mean_conf(words):
    if not words:
        return 0.0
    total = sum(len(w.text) for w in words)
    return sum(w.conf * len(w.text) for w in words) / float(max(1, total))


def _enhance(png):
    """Raise contrast and sharpen with Pillow when it is installed. Returns the new path or None."""
    pil = has_module("PIL")
    if pil is None:
        return None
    try:
        from PIL import Image, ImageFilter, ImageOps
        img = Image.open(png).convert("L")
        img = ImageOps.autocontrast(img, cutoff=1)
        img = img.filter(ImageFilter.SHARPEN)
        out = png[:-4] + "-enh.png"
        img.save(out)
        return out
    except Exception:
        return None


def _orientation(png):
    """Degrees to rotate the image to make it upright, from tesseract's orientation data."""
    if "osd" not in tesseract_langs():
        return 0
    code, out, err = 1, b"", ""
    try:
        with open(png, "rb") as fh:     # through standard input, as in _tesseract: no file name for tesseract to open
            code, out, err = run([find_tool("tesseract"), "stdin", "stdout", "--psm", "0"], timeout=60,
                                 input_bytes=fh.read())
    except OSError:
        pass
    if code != 0:
        code, out, err = run([find_tool("tesseract"), png, "stdout", "--psm", "0"], timeout=60)
    text = out.decode("utf-8", "replace") + err
    m = re.search(r"Rotate:\s*(\d+)", text)
    c = re.search(r"Orientation confidence:\s*([\d.]+)", text)
    if m and c and float(c.group(1)) >= 2.0:
        return int(m.group(1)) % 360
    return 0


def ocr_page(path, index, password, workdir, lang, dpi=300, clip=None, retry=True):
    """OCR one page (or a clipped region of it). Returns (words, info dict)."""
    t0 = time.time()
    tag = "ocr-p%d%s" % (index + 1, "-clip" if clip else "")
    png = os.path.join(workdir, tag + ".png")
    info = {"page": index + 1, "engine": "tesseract", "lang": lang, "dpi": dpi, "attempts": []}
    if not render_png(path, index, dpi, png, password=password, clip=clip):
        info["error"] = "page could not be rendered"
        return [], info
    dx, dy = (clip[0], clip[1]) if clip else (0.0, 0.0)
    text, err = _tesseract(png, os.path.join(workdir, tag), lang)
    if text is None:
        info["error"] = "tesseract failed: %s" % err
        _cleanup(png)
        return [], info
    turned = []
    words = _parse_hocr(text, 72.0 / dpi, index, dx, dy, turned)
    conf = _mean_conf(words)
    info["attempts"].append({"dpi": dpi, "words": len(words), "mean_conf": round(conf, 1)})
    if turned and clip is None:
        info["turned"] = turned         # taken off by the pipeline: text that runs up or down the page
    best = (words, conf, dpi, 0, "plain")

    if retry and clip is None and conf < 55.0:
        rot = _orientation(png)
        if rot:
            png2 = os.path.join(workdir, tag + "-rot.png")
            if render_png(path, index, dpi, png2, password=password, rotate=rot):
                text2, _ = _tesseract(png2, os.path.join(workdir, tag + "-rot"), lang)
                if text2:
                    w2 = _parse_hocr(text2, 72.0 / dpi, index)
                    c2 = _mean_conf(w2)
                    info["attempts"].append({"dpi": dpi, "rotate": rot, "words": len(w2), "mean_conf": round(c2, 1)})
                    if c2 > best[1] + 5 and len(w2) >= len(best[0]) * 0.6:
                        best = (w2, c2, dpi, rot, "rotated")
                _cleanup(png2)
    if retry and clip is None and best[1] < 70.0:
        hi = 400
        png3 = os.path.join(workdir, tag + "-hi.png")
        if render_png(path, index, hi, png3, password=password, rotate=best[3]):
            enh = _enhance(png3)
            text3, _ = _tesseract(enh or png3, os.path.join(workdir, tag + "-hi"), lang)
            if text3:
                w3 = _parse_hocr(text3, 72.0 / hi, index)
                c3 = _mean_conf(w3)
                info["attempts"].append({"dpi": hi, "enhanced": bool(enh), "rotate": best[3],
                                         "words": len(w3), "mean_conf": round(c3, 1)})
                if c3 > best[1] + 2 and len(w3) >= len(best[0]) * 0.8:
                    best = (w3, c3, hi, best[3], "enhanced" if enh else "high-resolution")
            _cleanup(png3)
            if enh:
                _cleanup(enh)
    _cleanup(png)
    words, conf, used_dpi, rot, how = best
    info.update({"dpi": used_dpi, "rotate": rot, "variant": how, "words": len(words),
                 "mean_conf": round(conf, 1),
                 "low_conf_words": sum(1 for w in words if w.conf < LOW_CONF),
                 "seconds": round(time.time() - t0, 1)})
    return words, info


def _cleanup(path):
    try:
        os.remove(path)
    except OSError:
        pass


def ocr_pages(path, indexes, password, workdir, hint_text="", deadline=None, log=None):
    """OCR several pages in parallel. Returns {index: (words, info)} and the language used."""
    results = {}
    if not indexes:
        return results, None
    lang = pick_language(hint_text)
    if lang is None:
        return results, None
    indexes = list(indexes)
    first = indexes[0]
    words, info = ocr_page(path, first, password, workdir, lang)
    cjk = next((l for l in _CJK_LANGS if l in lang.split("+")), None)
    if cjk and "eng" in tesseract_langs() and cjk_ratio(" ".join(w.text for w in words)) < 0.05:
        # the hint was the task, not the paper: a task written in Chinese about a paper in English. The first
        # page holds next to no Chinese, so it is read again as English, and that reading is kept unless it
        # is the worse one. Reading English with the Chinese model costs time and letters
        w2, i2 = ocr_page(path, first, password, workdir, "eng")
        if w2 and i2.get("mean_conf", 0) >= info.get("mean_conf", 0) - 2:
            words, info, lang = w2, i2, "eng"
    elif not hint_text.strip() and "eng" in lang and info.get("mean_conf", 0) < 65:
        for alt in _CJK_LANGS:
            if alt in tesseract_langs() and alt not in lang:
                w2, i2 = ocr_page(path, first, password, workdir, alt + "+eng")
                if i2.get("mean_conf", 0) > info.get("mean_conf", 0) + 5:
                    words, info, lang = w2, i2, alt + "+eng"
                break
    results[first] = (words, info)
    rest = indexes[1:]
    if not rest:
        return results, lang
    workers = max(1, min(4, os.cpu_count() or 1, len(rest)))
    if workers > 1:
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")   # one thread per tesseract process

    def job(i):
        if deadline and time.time() > deadline:
            return i, None
        return i, ocr_page(path, i, password, workdir, lang)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, res in pool.map(job, rest):
            if res is None:
                results[i] = ([], {"page": i + 1, "error": "not reached before the time limit"})
            else:
                results[i] = res
            if log:
                log("ocr page %d: %s" % (i + 1, results[i][1].get("mean_conf", results[i][1].get("error"))))
    return results, lang
