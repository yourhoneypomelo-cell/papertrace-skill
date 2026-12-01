"""Extraction with pdfminer.six (also present wherever pdfplumber is installed)."""
from __future__ import annotations

import time

from ..envprobe import module_present, module_version
from ..ir import DocData, PageData, PdfError, Region, Rule, Word
from ..textnorm import clean_text, hang_of, is_extension_font, omx_sign, symbol_char, tex_symbol
from .charwords import chars_to_words
from .common import add_rule, classify_text_layer, cluster_boxes

NAME = "pdfminer"


def available():
    return module_present("pdfminer")


def extract(path, password=None, deadline=None, pages=None):
    from pdfminer.converter import PDFPageAggregator
    from pdfminer.layout import LTChar, LTCurve, LTFigure, LTImage, LTLine, LTRect
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfparser import PDFParser

    data = DocData(path, NAME, module_version("pdfminer") or "")
    try:
        fp = open(path, "rb")
    except OSError as exc:
        raise PdfError("open_failed", "cannot read the file: %s" % exc)
    try:
        doc = None
        last = None
        tries = [("", "empty-password")]
        if password:
            tries.append((password, "supplied-password"))
        for pw, how in tries:
            try:
                fp.seek(0)
                doc = PDFDocument(PDFParser(fp), password=pw)
                unlock = how
                break
            except Exception as exc:
                last = exc
                doc = None
        if doc is None:
            name = type(last).__name__
            if "Password" in name or "Encrypt" in name or "password" in str(last).lower():
                raise PdfError("encrypted", "the PDF asks for a password and none that works was supplied")
            raise PdfError("open_failed", "pdfminer cannot open the file: %s: %s" % (name, last))
        data.encrypted = bool(getattr(doc, "encryption", None))
        data.unlock = unlock if data.encrypted else "none"
        try:
            for info in doc.info or ():
                for k, v in info.items():
                    if isinstance(v, bytes):
                        try:
                            v = v.decode("utf-16") if v.startswith(b"\xfe\xff") else v.decode("utf-8", "replace")
                        except Exception:
                            v = v.decode("latin-1", "replace")
                    if isinstance(v, str) and v.strip():
                        data.metadata[str(k).lower()] = clean_text(v).strip()
        except Exception:
            pass
        class Aggregator(PDFPageAggregator):
            """Keeps, for every character, the code it has in its font, and notes the fonts that come
            without a table from codes to Unicode: for the mathematical fonts of TeX the code says
            which sign it is when the name of the glyph does not."""

            coded = set()

            def render_char(self, matrix, font, fontsize, scaling, rise, cid, *args, **kwargs):
                if getattr(font, "unicode_map", None) is None:
                    name = getattr(font, "fontname", "") or ""
                    self.coded.add(name)
                    try:
                        _symbol_width(font, name, cid)
                    except Exception:
                        pass
                adv = PDFPageAggregator.render_char(self, matrix, font, fontsize, scaling, rise, cid, *args, **kwargs)
                try:
                    self.cur_item._objs[-1].code = cid
                except Exception:
                    pass
                return adv

        rsrc = PDFResourceManager()
        device = Aggregator(rsrc, laparams=None)
        device.coded = set()
        interp = PDFPageInterpreter(rsrc, device)
        index = -1
        for page in PDFPage.create_pages(doc):
            index += 1
            if pages is not None and index not in pages:
                continue
            if deadline and time.time() > deadline:
                data.pages_skipped.append(index)
                continue
            try:
                interp.process_page(page)
                layout = device.get_result()
                data.pages.append(_page(layout, index, int(getattr(page, "rotate", 0) or 0),
                                        (LTChar, LTCurve, LTFigure, LTImage, LTLine, LTRect), device.coded))
            except Exception as exc:
                pd = PageData(index, 612, 792)
                pd.notes.append("page could not be read: %s: %s" % (type(exc).__name__, exc))
                data.pages.append(pd)
                data.warnings.append("page %d could not be read by pdfminer: %s" % (index + 1, exc))
        data.page_count = index + 1
    finally:
        fp.close()
    return data


# characters of the Symbol font that pdfminer files under another code point in its table of widths
_SYMBOL_KEYS = {"\u03a9": "\u2126", "\u0394": "\u2206", "\u03bc": "\u00b5", "\u27e8": "\u2329", "\u27e9": "\u232a"}


def _symbol_width(font, name, cid):
    """Give a glyph of the Symbol font its width when the PDF does not carry the widths.

    pdfminer looks the width up under the character that the code has in ordinary text ("S" for
    the capital sigma), finds none and lets the glyph have no width: a run of Greek letters then
    stands on one spot. The width is entered under the code, where pdfminer looks first.
    """
    char = symbol_char(name, cid)
    widths = getattr(font, "widths", None)
    if char is None or not isinstance(widths, dict) or cid in widths or font.char_width(cid) > 0:
        return
    widths[cid] = widths.get(char) or widths.get(_SYMBOL_KEYS.get(char)) or 500


def _page(layout, index, rotate, types, coded=()):
    LTChar, LTCurve, LTFigure, LTImage, LTLine, LTRect = types
    px0, py0, px1, py1 = layout.bbox
    W, H = px1 - px0, py1 - py0
    pd = PageData(index, W, H, rotate)
    if rotate:
        pd.notes.append("page rotation %d: coordinates are those of the rotated page" % rotate)
    chars = []
    rotated = []
    graphics = []
    sample = []
    count = 0
    img_area = 0.0
    stack = list(layout)
    while stack:
        obj = stack.pop()
        if isinstance(obj, LTChar):
            text = obj.get_text()
            font = obj.fontname or ""
            hang = 0.0
            code = getattr(obj, "code", None)
            unnamed = text.startswith("(cid:")
            if unnamed and code is None and text[5:-1].isdigit():
                code = int(text[5:-1])
            # pdfminer knows the standard glyph names. For another name it returns "(cid:N)", or, when the
            # code is one of ordinary text, the character of that code: "X" for the sum sign of TeX
            guessed = unnamed or (font in coded and isinstance(code, int) and len(text) == 1 and ord(text) == code)
            if guessed and isinstance(code, int) and is_extension_font(font):
                # the math extension font of TeX: the code of the glyph says which sign it is
                sign, hang = omx_sign(code)
                text = sign or "\ufffd"
            elif guessed and isinstance(code, int) and tex_symbol(font, code) is not None:
                text = tex_symbol(font, code)       # the symbol and letter fonts of TeX, by code as well
            elif guessed and isinstance(code, int) and symbol_char(font, code) is not None:
                text = symbol_char(font, code)      # the Symbol font: "a" is alpha, "S" a capital sigma
            elif unnamed:
                text = "\ufffd"   # a glyph with no Unicode mapping; counted as unreadable
            elif is_extension_font(font):
                hang = hang_of(text)        # the PDF names the glyph; it hangs from its origin all the same
            x0, x1 = obj.x0 - px0, obj.x1 - px0
            top, bottom = py1 - obj.y1, py1 - obj.y0
            if not getattr(obj, "upright", True):
                rotated.append((text, x0, top, x1, bottom, obj.size))
                continue
            base = None
            size = obj.size
            seated = False
            m = getattr(obj, "matrix", None)
            if hang and m is not None:
                # such a glyph hangs below its origin: put it on the line of the formula it belongs to
                size = getattr(obj, "fontsize", None) or obj.size
                top = py1 - m[5]
                bottom = top + hang * size
                base = top + hang * size / 2.0 + 0.25 * size
                seated = True
            elif m is not None:
                b = py1 - m[5]
                # the box of a TeX extension font says nothing about where its glyph stands; the origin does
                if top - 0.3 * obj.size <= b <= bottom + 0.3 * obj.size or is_extension_font(font):
                    base = b
            if base is None:
                base = bottom - 0.22 * obj.size
            chars.append((text, x0, top, x1, bottom, size, obj.fontname or "", base, seated))
            if not text.isspace():
                count += 1
                if len(sample) < 4000:
                    sample.append(text)
        elif isinstance(obj, LTFigure):
            stack.extend(list(obj))
        elif isinstance(obj, LTImage):
            x0, y0 = max(0.0, obj.x0 - px0), max(0.0, py1 - obj.y1)
            x1, y1 = min(W, obj.x1 - px0), min(H, py1 - obj.y0)
            if x1 - x0 >= 20 and y1 - y0 >= 20:
                pd.regions.append(Region(x0, y0, x1, y1, "image", index))
                img_area += (x1 - x0) * (y1 - y0)
            else:
                # dvips and some other producers draw every rule as a one-pixel image stretched to its size
                add_rule(pd, x0, y0, x1, y1)
        elif isinstance(obj, (LTLine, LTRect, LTCurve)):
            x0, y0 = obj.x0 - px0, py1 - obj.y1
            x1, y1 = obj.x1 - px0, py1 - obj.y0
            w, h = x1 - x0, y1 - y0
            plain = isinstance(obj, (LTLine, LTRect)) or _is_boxlike(obj)
            if plain and add_rule(pd, x0, y0, x1, y1):
                pass
            elif isinstance(obj, LTRect) and getattr(obj, "stroke", False) and w >= 10 and h >= 10 and w < W * 0.98:
                pd.rules.append(Rule(x0, y0, x1, y0, "h", index))
                pd.rules.append(Rule(x0, y1, x1, y1, "h", index))
                pd.rules.append(Rule(x0, y0, x0, y1, "v", index))
                pd.rules.append(Rule(x1, y0, x1, y1, "v", index))
            elif not isinstance(obj, LTRect) and (w < W * 0.98 or h < H * 0.98):
                graphics.append((x0, y0, x1, y1))
    # after the rules: the bar over a radicand tells on which line its root sign stands
    words = chars_to_words(chars, index, [r for r in pd.rules if r.orient == "h"] + pd.bars, pd.notes)
    pd.words = words
    if rotated:
        rotated.sort(key=lambda r: (round(r[1]), -r[2]))
        text = clean_text("".join(r[0] for r in rotated)).strip()
        if text:
            pd.rotated.append(Word(text, min(r[1] for r in rotated), min(r[2] for r in rotated),
                                   max(r[3] for r in rotated), max(r[4] for r in rotated),
                                   size=rotated[0][5], page=index))
    for x0, y0, x1, y1 in cluster_boxes(graphics, W, H):
        pd.regions.append(Region(x0, y0, x1, y1, "drawing", index))
    classify_text_layer(pd, count, "".join(sample), img_area)
    return pd


def _is_boxlike(obj):
    pts = getattr(obj, "pts", None)
    if not pts or len(pts) > 5:
        return False
    xs = {round(p[0], 1) for p in pts}
    ys = {round(p[1], 1) for p in pts}
    return len(xs) <= 2 and len(ys) <= 2
