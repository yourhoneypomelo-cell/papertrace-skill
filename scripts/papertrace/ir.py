"""Intermediate form shared by every extraction backend.

Coordinates are PDF points with the origin at the top left of the page, so a larger y is
lower on the page. Page indexes are 0-based here and 1-based in every output file.
"""
from __future__ import annotations


class Word:
    """One word of text with its box and font facts."""

    __slots__ = ("text", "x0", "y0", "x1", "y1", "size", "font", "bold", "italic",
                 "page", "conf", "markup", "base", "mono", "math", "ink")

    def __init__(self, text, x0, y0, x1, y1, size=0.0, font="", bold=False, italic=False,
                 page=0, conf=-1.0, markup=None, base=None, mono=False, math=False, ink=False):
        self.text = text
        self.x0 = float(x0)
        self.y0 = float(y0)
        self.x1 = float(x1)
        self.y1 = float(y1)
        self.size = float(size) if size else max(1.0, float(y1) - float(y0))
        self.font = font or ""
        self.bold = bool(bold)
        self.italic = bool(italic)
        self.page = page
        self.conf = conf          # OCR confidence 0..100; -1 for a text layer
        self.markup = markup      # text with ^{..} and _{..} when scripts were attached
        self.base = base if base is not None else float(y1) - 0.22 * self.size
        self.mono = bool(mono)
        self.math = bool(math)
        self.ink = bool(ink)      # y0 and y1 are the height of the glyph itself (a tall sign), not of its font

    @property
    def top(self):
        """Where the printed word begins. The box of a font is taller than its letters and differs
        from font to font, so the height is taken from the baseline unless the box is known to fit."""
        return self.y0 if self.ink else self.base - 0.75 * self.size

    @property
    def bottom(self):
        return self.y1 if self.ink else self.base + 0.25 * self.size

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2.0

    @property
    def width(self):
        return self.x1 - self.x0

    @property
    def height(self):
        return self.y1 - self.y0

    def __repr__(self):
        return "Word(%r, %.1f, %.1f, %.1f, %.1f, size=%.1f)" % (
            self.text, self.x0, self.y0, self.x1, self.y1, self.size)


class Rule:
    """A ruling line: 'h' for horizontal, 'v' for vertical."""

    __slots__ = ("x0", "y0", "x1", "y1", "orient", "page")

    def __init__(self, x0, y0, x1, y1, orient, page=0):
        self.x0, self.y0, self.x1, self.y1 = float(x0), float(y0), float(x1), float(y1)
        self.orient = orient
        self.page = page

    @property
    def length(self):
        return (self.x1 - self.x0) if self.orient == "h" else (self.y1 - self.y0)

    def __repr__(self):
        return "Rule(%s %.1f,%.1f-%.1f,%.1f)" % (self.orient, self.x0, self.y0, self.x1, self.y1)


class Region:
    """A raster image or a cluster of vector drawings."""

    __slots__ = ("x0", "y0", "x1", "y1", "kind", "page")

    def __init__(self, x0, y0, x1, y1, kind="image", page=0):
        self.x0, self.y0, self.x1, self.y1 = float(x0), float(y0), float(x1), float(y1)
        self.kind = kind
        self.page = page

    @property
    def area(self):
        return max(0.0, self.x1 - self.x0) * max(0.0, self.y1 - self.y0)

    def __repr__(self):
        return "Region(%s %.1f,%.1f-%.1f,%.1f)" % (self.kind, self.x0, self.y0, self.x1, self.y1)


class PageData:
    """Everything a backend read from one page."""

    def __init__(self, index, width, height, rotation=0):
        self.index = index
        self.width = float(width)
        self.height = float(height)
        self.rotation = rotation
        self.words = []          # horizontal text
        self.rotated = []        # text that does not run left to right, kept out of the flow
        self.rules = []
        self.frame_rules = []    # rules of the page itself (under a running head, over a footer), set by the layout
        self.bars = []           # horizontal rules too short for a table: fraction bars, bars over roots
        self.regions = []
        self.text_layer = "none"  # text | none | garbled | sparse
        self.method = "none"      # text | ocr | none
        self.label = None         # logical page label from the PDF, when it has one
        self.notes = []
        self.raw_chars = 0        # characters the backend reported, for the coverage check
        self.geometry = "exact"   # exact | estimated


class DocData:
    """What a backend returns for one file."""

    def __init__(self, path, backend, version=""):
        self.path = path
        self.backend = backend
        self.version = version
        self.page_count = 0
        self.metadata = {}
        self.outline = []         # (level, title, 1-based page) from the PDF bookmarks
        self.encrypted = False
        self.unlock = "none"      # none | empty-password | supplied-password
        self.repaired = False
        self.pages = []
        self.warnings = []
        self.pages_skipped = []   # 0-based indexes not read, with the reason in warnings


class PdfError(Exception):
    """A file that cannot be parsed, with a code the result reports."""

    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code
        self.message = message


def bbox_of(items):
    """Smallest box around items that have x0, y0, x1 and y1."""
    x0 = min(i.x0 for i in items)
    y0 = min(i.y0 for i in items)
    x1 = max(i.x1 for i in items)
    y1 = max(i.y1 for i in items)
    return x0, y0, x1, y1


def rbox(box):
    """A box rounded to one decimal, as written in the output."""
    return [round(float(v), 1) for v in box]
