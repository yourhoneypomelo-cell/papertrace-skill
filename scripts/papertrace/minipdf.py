"""A very small PDF writer: text at a position, lines, several pages. Standard library only.

It exists so the self-test and the benchmark can build layouts with a known ground truth
(two columns, running heads, a ruled table) on any machine, without a PDF library.
"""
from __future__ import annotations

FONTS = {"regular": ("F1", "Helvetica"), "bold": ("F2", "Helvetica-Bold"), "italic": ("F3", "Helvetica-Oblique"),
         "mono": ("F4", "Courier"), "serif": ("F5", "Times-Roman"), "symbol": ("F6", "Symbol")}
# Codes of the Symbol font, for formulas: text(x, y, SUM, size, "symbol")
SUM, ROOT, LAMBDA, ALPHA = "\xe5", "\xd6", "l", "a"
_W = {" ": 278, "!": 278, '"': 355, "#": 556, "$": 556, "%": 889, "&": 667, "'": 191, "(": 333, ")": 333,
      "*": 389, "+": 584, ",": 278, "-": 333, ".": 278, "/": 278, ":": 278, ";": 278, "<": 584, "=": 584,
      ">": 584, "?": 556, "@": 1015, "[": 278, "]": 278, "_": 556, "|": 260}
for _c in "0123456789":
    _W[_c] = 556
for _c, _v in zip("abcdefghijklmnopqrstuvwxyz",
                  (556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
                   278, 556, 500, 722, 500, 500, 500)):
    _W[_c] = _v
for _c, _v in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                  (667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667,
                   611, 722, 667, 944, 667, 667, 611)):
    _W[_c] = _v


def text_width(s, size, font="regular"):
    if font == "mono":
        return 0.6 * size * len(s)
    scale = 1.06 if font == "bold" else 1.0
    return sum(_W.get(c, 556) for c in s) * size / 1000.0 * scale


def wrap(text, width, size, font="regular"):
    """Split text into lines that fit a width."""
    lines = []
    cur = ""
    for word in text.split():
        trial = word if not cur else cur + " " + word
        if text_width(trial, size, font) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def _esc(s):
    out = []
    for c in s:
        if c in "()\\":
            out.append("\\" + c)
        elif ord(c) < 128:
            out.append(c)
        else:
            try:
                out.append("\\%03o" % c.encode("cp1252")[0])
            except UnicodeEncodeError:
                out.append("?")
    return "".join(out)


class MiniPDF:
    def __init__(self, width=612.0, height=792.0):
        self.width = width
        self.height = height
        self.pages = []

    def new_page(self):
        self.pages.append([])
        return len(self.pages) - 1

    def text(self, x, y, s, size=10.0, font="regular"):
        """Write s with its baseline at y, measured from the top of the page."""
        name = FONTS[font][0]
        self.pages[-1].append("BT /%s %.2f Tf %.2f %.2f Td (%s) Tj ET" % (name, size, x, self.height - y, _esc(s)))

    def line(self, x0, y0, x1, y1, width=0.6):
        self.pages[-1].append("%.2f w %.2f %.2f m %.2f %.2f l S" % (width, x0, self.height - y0, x1, self.height - y1))

    def paragraph(self, x, y, text, width, size=10.0, leading=None, font="regular", indent=0.0):
        """Write wrapped text from baseline y downwards. Returns the baseline after the last line."""
        leading = leading or 1.2 * size
        first = True
        words = text
        lines = wrap(words, width - indent, size, font) if indent else wrap(words, width, size, font)
        if indent and lines:
            rest = " ".join(lines[1:])
            lines = [lines[0]] + wrap(rest, width, size, font)
        for ln in lines:
            self.text(x + (indent if first else 0.0), y, ln, size, font)
            y += leading
            first = False
        return y

    def save(self, path):
        objs = []

        def add(body):
            objs.append(body)
            return len(objs)

        font_ids = {}
        for key, (name, base) in FONTS.items():
            # the Symbol font has an encoding of its own
            encoding = "" if key == "symbol" else " /Encoding /WinAnsiEncoding"
            font_ids[name] = add("<< /Type /Font /Subtype /Type1 /BaseFont /%s%s >>" % (base, encoding))
        resources = "<< /Font << %s >> >>" % " ".join("/%s %d 0 R" % (n, i) for n, i in font_ids.items())
        pages_id = len(objs) + 1 + 2 * len(self.pages)
        kids = []
        for content in self.pages:
            stream = "\n".join(content).encode("latin-1", "replace")
            cid = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
            pid = add("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Resources %s /Contents %d 0 R >>"
                      % (pages_id, self.width, self.height, resources, cid))
            kids.append(pid)
        got = add("<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), " ".join("%d 0 R" % k for k in kids)))
        assert got == pages_id
        catalog = add("<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i
            out += body if isinstance(body, bytes) else body.encode("latin-1", "replace")
            out += b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n" % (len(objs) + 1)
        out += b"0000000000 65535 f \n"
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
        with open(path, "wb") as fh:
            fh.write(bytes(out))
        return path
