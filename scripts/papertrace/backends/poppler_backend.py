"""Extraction with the poppler command line tools.

pdftotext -bbox-layout gives every word with its box. Fonts come from pdftohtml -xml when
that tool exists, and ruling lines from a low-resolution render, because pdftotext reports
neither.
"""
from __future__ import annotations

import html
import re
import time

from ..envprobe import find_tool, run, tool_version
from ..ir import DocData, PageData, PdfError, Word
from ..textnorm import clean_text, font_facts, math_ratio
from .common import attach_word_scripts, classify_text_layer

NAME = "poppler"
HEIGHT_TO_SIZE = 0.9      # a word box is about 0.9 of the font size high
_PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
_WORD = re.compile(r'<word xMin="(-?[\d.]+)" yMin="(-?[\d.]+)" xMax="(-?[\d.]+)" yMax="(-?[\d.]+)">(.*?)</word>', re.S)
_META = re.compile(r'<meta name="([^"]+)" content="([^"]*)"\s*/>')
_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
_HPAGE = re.compile(r'<page number="(\d+)"[^>]*?height="(\d+)" width="(\d+)"[^>]*>(.*?)</page>', re.S)
_FONT = re.compile(r'<fontspec id="(\d+)" size="(-?\d+)" family="([^"]*)"')
_TEXT = re.compile(r'<text top="(-?\d+)" left="(-?\d+)" width="(-?\d+)" height="(-?\d+)" font="(\d+)"[^>]*>(.*?)</text>', re.S)


def available():
    return find_tool("pdftotext") is not None


def _classify_error(code, err):
    low = err.lower()
    if "incorrect password" in low:
        return PdfError("encrypted", "the PDF asks for a password and none that works was supplied")
    if "permission error" in low or code == 3:
        return PdfError("extraction_not_permitted",
                        "the PDF forbids text extraction and poppler honours that; another backend or OCR is needed")
    if "may not be a pdf" in low:
        return PdfError("not_a_pdf", "the file is not a PDF document")
    return PdfError("open_failed", "pdftotext failed (exit %s): %s" % (code, err.strip()[:300]))


def extract(path, password=None, deadline=None, pages=None, workdir=None, want_rules=True):
    tool = find_tool("pdftotext")
    data = DocData(path, NAME, tool_version("pdftotext") or "")
    cmd = [tool, "-bbox-layout", "-enc", "UTF-8"]
    if password:
        cmd += ["-upw", password]
    cmd += [path, "-"]
    budget = 240 if not deadline else max(20, min(240, int(deadline - time.time())))
    code, out, err = run(cmd, timeout=budget)
    if code != 0 or not out:
        raise _classify_error(code, err or "no output")
    text = out.decode("utf-8", "replace")
    if "Syntax Error" in err or "Syntax Warning" in err:
        data.repaired = True
        data.warnings.append("poppler reported damage in the file: %s" % err.strip().splitlines()[0][:160])
    for name, content in _META.findall(text[:6000]):
        if content.strip():
            data.metadata[name.lower()] = clean_text(html.unescape(content)).strip()
    m = _TITLE.search(text[:6000])
    if m and m.group(1).strip():
        data.metadata["title"] = clean_text(html.unescape(m.group(1))).strip()

    info = _pdfinfo(path, password)
    data.encrypted = info.get("encrypted", False)
    data.unlock = ("supplied-password" if password else "empty-password") if data.encrypted else "none"

    fonts = _fonts(path, password, deadline)
    for index, pm in enumerate(_PAGE.finditer(text)):
        if pages is not None and index not in pages:
            continue
        W, H = float(pm.group(1)), float(pm.group(2))
        pd = PageData(index, W, H, info.get("rot", 0))
        words = []
        count = 0
        sample = []
        for wm in _WORD.finditer(pm.group(3)):
            x0, y0, x1, y1 = (float(wm.group(k)) for k in (1, 2, 3, 4))
            t = clean_text(html.unescape(wm.group(5))).strip()
            if not t:
                continue
            w, h = x1 - x0, y1 - y0
            count += len(t)
            if len(sample) < 4000:
                sample.append(t)
            if h > 2.2 * max(w, 1.0) and len(t) >= 3:
                pd.rotated.append(Word(t, x0, y0, x1, y1, size=w / HEIGHT_TO_SIZE, page=index))
                continue
            size = h / HEIGHT_TO_SIZE
            word = Word(t, x0, y0, x1, y1, size=size, page=index, base=y1 - 0.22 * size)
            word.math = math_ratio(t) >= 0.5
            words.append(word)
        margin = [w for w in pd.rotated if w.x1 <= 0.12 * W or w.x0 >= 0.88 * W]
        if margin:
            # short words of a sideways margin stamp are not taller than wide; take the strip
            sx0 = min(w.x0 for w in margin) - 2.0
            sx1 = max(w.x1 for w in margin) + 2.0
            if sx1 - sx0 <= 32:
                keep = []
                for w in words:
                    if w.x0 >= sx0 and w.x1 <= sx1:
                        pd.rotated.append(w)
                    else:
                        keep.append(w)
                words = keep
        words = _join_size_changes(words)
        if fonts and index in fonts:
            _apply_fonts(words, fonts[index], W)
        pd.words = attach_word_scripts(words)
        if pd.rotated:
            joined = " ".join(w.text for w in sorted(pd.rotated, key=lambda w: -w.y0))
            first = pd.rotated[0]
            pd.rotated = [Word(joined, min(w.x0 for w in pd.rotated), min(w.y0 for w in pd.rotated),
                               max(w.x1 for w in pd.rotated), max(w.y1 for w in pd.rotated),
                               size=first.size, page=index)]
        classify_text_layer(pd, count, "".join(sample), 0.0)
        if pd.text_layer == "text" and count < 15:
            pd.text_layer = "sparse"
            pd.method = "none"
        data.pages.append(pd)
    data.page_count = max(len(data.pages), info.get("pages", 0)) if pages is None else info.get("pages", len(data.pages))
    if not fonts:
        data.warnings.append("font names are not available from pdftotext; headings rely on size and numbering")
    if want_rules:
        _rules(data, path, password, deadline, workdir)
    return data


def _join_size_changes(words):
    """Join the parts of a word that pdftotext cut where the type size changes.

    Small capitals are a first letter of full size and the rest in smaller type: "INTRODUCTION"
    arrives as "I" and "NTRODUCTION". The parts touch and stand on one baseline; a word space
    or a raised or lowered script keeps them apart.
    """
    out = []
    small = []      # (size, baseline) of the small capitals that were found
    for w in words:
        a = out[-1] if out else None
        if (a is not None and a.text[-1:].isalpha() and w.text[:1].isalpha()
                and -0.6 <= w.x0 - a.x1 <= 0.06 * max(a.size, w.size)
                and abs(a.base - w.base) <= 0.06 * max(a.size, w.size)
                and min(a.size, w.size) <= 0.93 * max(a.size, w.size)):
            main = a if len(a.text) > len(w.text) else w        # the type of most of its letters
            size, base = main.size, main.base
            if a.text[-1:].isupper() and _capitals(w.text) and 0.68 * a.size <= w.size <= 0.92 * a.size:
                # as it reads: the smaller capitals are the lower-case letters of the word
                a.markup = (a.markup if a.markup is not None else a.text) + w.text.lower()
                small.append((w.size, w.base))
            elif a.markup is not None:
                a.markup += w.markup if w.markup is not None else w.text
            a.text = a.text + w.text
            a.x1 = max(a.x1, w.x1)
            a.y0, a.y1 = min(a.y0, w.y0), max(a.y1, w.y1)
            a.size, a.base = size, base
            continue
        out.append(w)
    # a word set wholly in the small capitals of its line: "FOR" in "A METHOD FOR STOCHASTIC OPTIMIZATION"
    for w in out:
        if w.markup is None and _capitals(w.text) and any(
                abs(w.size - s) <= 0.04 * s and abs(w.base - b) <= 0.06 * s for s, b in small):
            w.markup = w.text.lower()
    return out


def _capitals(text):
    """True when a text has letters and all of them are capitals."""
    return text.isupper()


def _pdfinfo(path, password):
    tool = find_tool("pdfinfo")
    info = {}
    if not tool:
        return info
    cmd = [tool]
    if password:
        cmd += ["-upw", password]
    cmd += [path]
    code, out, err = run(cmd, timeout=30)
    if code != 0:
        return info
    for line in out.decode("utf-8", "replace").splitlines():
        key, _, val = line.partition(":")
        key, val = key.strip().lower(), val.strip()
        if key == "encrypted":
            info["encrypted"] = val.lower().startswith("yes")
        elif key == "pages":
            try:
                info["pages"] = int(val)
            except ValueError:
                pass
        elif key == "page rot":
            try:
                info["rot"] = int(val)
            except ValueError:
                pass
    return info


def _fonts(path, password, deadline):
    """Per page: text fragments with their font, from pdftohtml -xml. {} when unavailable."""
    tool = find_tool("pdftohtml")
    if not tool:
        return {}
    cmd = [tool, "-xml", "-i", "-q", "-hidden", "-noframes", "-stdout"]
    if password:
        cmd += ["-upw", password]
    cmd += [path]
    budget = 120 if not deadline else max(10, min(120, int(deadline - time.time())))
    code, out, err = run(cmd, timeout=budget)
    if code != 0 or not out:
        return {}
    text = out.decode("utf-8", "replace")
    specs = {}
    result = {}
    for pm in _HPAGE.finditer(text):
        number, height, width, body = int(pm.group(1)), int(pm.group(2)), int(pm.group(3)), pm.group(4)
        for fid, size, family in _FONT.findall(body):
            specs[int(fid)] = (int(size), html.unescape(family))
        items = []
        for top, left, w, h, fid, content in _TEXT.findall(body):
            spec = specs.get(int(fid))
            if spec is None:
                continue
            items.append((int(left), int(top), int(left) + int(w), int(top) + int(h), spec[0], spec[1],
                          "<b>" in content, "<i>" in content))
        result[number - 1] = (width, items)
    return result


def _apply_fonts(words, page_fonts, page_width_pt):
    width_px, items = page_fonts
    if not width_px or not items:
        return
    scale = page_width_pt / float(width_px)
    buckets = {}
    for it in items:
        for key in range(int(it[1] * scale) // 12, int(it[3] * scale) // 12 + 1):
            buckets.setdefault(key, []).append(it)
    for w in words:
        cx, cy = w.cx, w.cy
        hit = None
        for it in buckets.get(int(cy) // 12, ()):
            if it[0] * scale - 1.5 <= cx <= it[2] * scale + 1.5 and it[1] * scale - 1.5 <= cy <= it[3] * scale + 1.5:
                hit = it
                break
        if hit is None:
            continue
        w.size = max(1.0, hit[4] * scale)
        w.font = hit[5]
        bold, italic, mono, mathfont = font_facts(hit[5])
        w.bold = bold or hit[6]
        w.italic = italic or hit[7]
        w.mono = mono
        w.math = w.math or mathfont
        w.base = w.y1 - 0.22 * w.size


def _rules(data, path, password, deadline, workdir):
    from .rasterrules import detect_rules
    from .render import render_gray
    done = 0
    for pd in data.pages:
        if deadline and time.time() > deadline - 5:
            data.warnings.append("ruling lines were looked for on %d of %d pages before the time limit" % (done, len(data.pages)))
            break
        if not pd.words:
            continue
        img = render_gray(path, pd.index, 100, password=password, workdir=workdir)
        if img is None:
            if done == 0:
                data.warnings.append("no renderer available, so ruling lines of tables are not known")
            break
        w, h, stride, pixels = img
        try:
            pd.rules = detect_rules(w, h, stride, pixels, 100, pd.index)
        except Exception as exc:
            pd.notes.append("ruling lines not detected: %s" % exc)
        done += 1
