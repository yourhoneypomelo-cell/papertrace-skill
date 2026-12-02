"""Text helpers: ligatures, joining across lines, script detection and font-name facts."""
from __future__ import annotations

import re
import unicodedata

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "ft", "\ufb06": "st",
}
_DROP = {"\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"}
_SPACES = {"\u00a0", "\u2002", "\u2003", "\u2004", "\u2005", "\u2006", "\u2007", "\u2008",
           "\u2009", "\u200a", "\u202f", "\u205f", "\u3000", "\t"}

# symbols that mark mathematics; brackets, slashes and hyphens are left out because
# citations such as "[38, 2, 9]" and ordinary prose are full of them
MATH_CHARS = set("=+−×·÷±∓≤≥≠≈≡∼∝∞∑∏∫∂∇√∈∉⊂⊆∪∩∧∨¬∀∃→←↔⇒⇔⟨⟩‖^_′″")
BIG_OPERATORS = set("∑∏∫∮⋃⋂⨁⨂⋁⋀") | {"lim", "max", "min", "sup", "inf", "argmax", "argmin"}
SENTENCE_END = ".!?:;。！？：；…"
CLOSERS = "\"'”’)]）】》」』"

_MATH_FONT = re.compile(
    r"(cmmi|cmsy|cmex|msam|msbm|cmbsy|cmmib|rsfs|eufm|eufb|eusm|eusb|euex|stmary|wasy|esint|^bbm\d|^dsrom\d|^bbold\d|"
    r"mathematicalpi|math|symbol|mtextra|mt-extra|mtsy|mtmi|lmmath|xits|stix.*math|"
    r"txsy|txmi|pxsy|pxmi|mdsy|fourier.*math|newtxmi|newtxsy|newpxmi)", re.I)
# Chinese faces: Hei (黑体) is the bold face of a Chinese page, Kai (楷体) its italic. The Founder names are
# FZHTK (黑体), FZDHTK (大黑), FZXBSK (小标宋, the face of titles), FZKTK (楷体); E-HZ and E-HX are the bold
# Western faces that go with them, E-BX and E-HX the slanted ones
_BOLD_FONT = re.compile(r"(bold|black|heavy|semibold|demibold|demi|cmbx|cmssbx|cmb\d|"
                        r"[-,_.+](bd|b|sb|bx|medi|medium)(\b|[-_,]|$)|-b(i|o)?$|\.b$|dbd$|hei\b|simhei|heiti|"
                        r"^fzd?htk|^fzxbsk|^fzhei|\u9ed1\u4f53)", re.I)
_ITALIC_FONT = re.compile(r"(italic|oblique|cmti|cmsl|cmmi|cmbxti|[-,_.+](it|i|o|ital|obl|ri|bi)(\b|[-_,]|$)|-i$|\.i$|kaiti|"
                          r"^fzktk|\u6977\u4f53)", re.I)
_MONO_FONT = re.compile(r"(courier|mono|nimbusmon|consolas|cmtt|cmitt|cmsltt|lmtt|sftt|ectt|txtt|pcrr|typewriter|"
                        r"inconsolata|zi4|menlo|lucidacons|sourcecode|fira ?code|dejavusansmono)", re.I)


# Adobe's private-use codes for the pieces of large brackets and a few signs of the Symbol font.
# Unicode has characters for them; with those the text stays readable outside the PDF.
SYMBOL_PUA = {
    0xF8E5: "\u203e", 0xF8E6: "\u23d0", 0xF8E7: "\u23af", 0xF8E8: "\u00ae", 0xF8E9: "\u00a9", 0xF8EA: "\u2122",
    0xF8EB: "\u239b", 0xF8EC: "\u239c", 0xF8ED: "\u239d", 0xF8EE: "\u23a1", 0xF8EF: "\u23a2", 0xF8F0: "\u23a3",
    0xF8F1: "\u23a7", 0xF8F2: "\u23a8", 0xF8F3: "\u23a9", 0xF8F4: "\u23aa", 0xF8F5: "\u23ae", 0xF8F6: "\u239e",
    0xF8F7: "\u239f", 0xF8F8: "\u23a0", 0xF8F9: "\u23a4", 0xF8FA: "\u23a5", 0xF8FB: "\u23a6", 0xF8FC: "\u23ab",
    0xF8FD: "\u23ac", 0xF8FE: "\u23ad",
}

# The math extension font of TeX (cmex10 and its relatives, encoding OMX) holds the large
# operators and delimiters. Its glyphs have names such as "summationdisplay", which PDF tools
# cannot turn into Unicode, so they arrive as unknown characters. The encoding is fixed, so the
# code of the glyph tells which sign it is. Each entry: first code, the signs from that code on,
# and their height in type sizes (the glyph hangs below its origin by that much).
_OMX_ROWS = (
    (0x00, "()[]\u230a\u230b\u2308\u2309{}\u27e8\u27e9|\u2016/\\", 1.2),
    (0x10, "()", 1.8),
    (0x12, "()[]\u230a\u230b\u2308\u2309{}\u27e8\u27e9/\\", 2.4),
    (0x20, "()[]\u230a\u230b\u2308\u2309{}\u27e8\u27e9/\\", 3.0),
    (0x2E, "/\\", 1.8),
    (0x30, "\u239b\u239e\u23a1\u23a4\u23a3\u23a6\u23a2\u23a5\u23a7\u23ab\u23a9\u23ad\u23a8\u23ac\u23aa\u23d0", 1.8),
    (0x40, "\u239d\u23a0\u239c\u239f\u27e8\u27e9", 1.8),
    (0x46, "\u2294", 1.0), (0x47, "\u2294", 1.4), (0x48, "\u222e", 1.1), (0x49, "\u222e", 2.2),
    (0x4A, "\u2299", 1.0), (0x4B, "\u2299", 1.4), (0x4C, "\u2295", 1.0), (0x4D, "\u2295", 1.4),
    (0x4E, "\u2297", 1.0), (0x4F, "\u2297", 1.4),
    (0x50, "\u2211\u220f\u222b\u22c3\u22c2\u228e\u22c0\u22c1", 1.0),
    (0x58, "\u2211\u220f\u222b\u22c3\u22c2\u228e\u22c0\u22c1", 1.4),
    (0x60, "\u2210", 1.0), (0x61, "\u2210", 1.4),
    (0x62, "^^^~~~", 0.0),      # wide hats and tildes: accents, they stand over their letter and do not hang
    (0x68, "[]\u230a\u230b\u2308\u2309{}", 1.8),
    (0x70, "\u221a", 1.2), (0x71, "\u221a", 1.8), (0x72, "\u221a", 2.4), (0x73, "\u221a", 3.0),
    (0x74, "\u221a", 1.8),      # the hook of a radical built from pieces; its other pieces stay unknown
    (0x77, "\u2016", 0.6), (0x78, "\u2191\u2193", 0.6), (0x7E, "\u21d1\u21d3", 0.6),
)
_OMX = {}
for _first, _signs, _height in _OMX_ROWS:
    for _k, _sign in enumerate(_signs):
        _OMX[_first + _k] = (_sign, _height)
_OMX[0x52] = ("\u222b", 1.1)
_OMX[0x5A] = ("\u222b", 2.2)
# the pieces that are repeated to make a bracket taller are short
for _code, _height in ((0x0C, 0.6), (0x0D, 0.6), (0x36, 0.6), (0x37, 0.6), (0x38, 0.9), (0x39, 0.9), (0x3A, 0.9),
                       (0x3B, 0.9), (0x3E, 0.3), (0x3F, 0.6), (0x42, 0.6), (0x43, 0.6)):
    _OMX[_code] = (_OMX[_code][0], _height)
# Computer Modern, Latin Modern and the Times and Palatino companions (txfonts, pxfonts, newtx)
# share this encoding for their large signs
_OMX_FONT = re.compile(r"(cmex|lmex|lmmathextension|txex|pxex|ntxex)", re.I)
# symbol fonts of TeX: their root sign has its origin at the top, where the bar over the radicand starts
_OMS_FONT = re.compile(r"(cmsy|cmbsy|lmsy|lmmathsymbols|txsy|pxsy|ntxsy|mtsy)", re.I)
_TEX_FONT = re.compile(r"^(cm[a-z]{1,5}\d|lm[a-z]{1,12}\d|sf[a-z]{2}\d|ec[a-z]{2}\d|rtx|txsy|txex|pxsy|pxex)", re.I)
BIG_SIGNS = set("\u2211\u220f\u222b\u222e\u22c3\u22c2\u228e\u22c0\u22c1\u2210\u2294\u2295\u2297\u2299\u2a01\u2a02")
ROOT = "\u221a"

# names of functions and operators that are set in upright type inside formulas
FUNCTION_NAMES = {"log", "exp", "sin", "cos", "tan", "min", "max", "lim", "sup", "inf", "arg", "det", "ln", "lg",
                  "argmin", "argmax", "softmax", "sigmoid", "tanh", "sinh", "cosh", "diag", "rank", "trace", "sign",
                  "sgn", "mod", "var", "cov", "dim", "ker", "erf", "relu", "norm"}
# names of operators that carry a limit under them in displayed formulas
_LIMIT_NAME = re.compile(r"^(argmax|argmin|limsup|liminf|lim|max|min|sup|inf|arg|det|gcd|Pr)(?![A-Za-z])")
# names after which a formula goes on without a word space: "min max V" is printed "minmaxV"
_NAME_PARTS = ("arg", "lim", "min", "max", "sup", "inf", "log", "exp", "sin", "cos", "tan", "det", "ln", "lg")
_NAME_END = re.compile(r"(?:%s)$" % "|".join(_NAME_PARTS))

# A spacing accent and the combining mark it stands for. TeX and most typesetting systems print an
# accented letter as two glyphs, the accent over the letter; text extraction returns them apart,
# as in "Poincar´e" or a hat that lands on the line above its letter.
ACCENTS = {
    "^": "\u0302", "\u02c6": "\u0302", "~": "\u0303", "\u02dc": "\u0303", "\u00af": "\u0304", "\u02c9": "\u0304",
    "\u02d8": "\u0306", "\u02d9": "\u0307", "\u00a8": "\u0308", "\u02da": "\u030a", "\u02dd": "\u030b",
    "\u02c7": "\u030c", "`": "\u0300", "\u02cb": "\u0300", "\u00b4": "\u0301", "\u02ca": "\u0301",
    "\u00b8": "\u0327", "\u02db": "\u0328", "\u20d7": "\u20d7", "\u20d6": "\u20d6",
}
_DOTLESS = {"\u0131": "i", "\u0237": "j"}

# pieces from which large brackets are built, and the bracket each set of pieces makes
_PIECES = {
    "(": "\u239b\u239c\u239d", ")": "\u239e\u239f\u23a0", "[": "\u23a1\u23a2\u23a3", "]": "\u23a4\u23a5\u23a6",
    "{": "\u23a7\u23a8\u23a9\u23aa", "}": "\u23ab\u23ac\u23ad\u23aa", "|": "|\u23d0\u23ae", "\u2016": "\u2016",
}
PIECE_CHARS = set("".join(_PIECES.values()))
# height of each piece in the extension font of TeX, in type sizes: like the large signs, it hangs from its origin
_PIECE_HEIGHT = {"\u239b": 1.8, "\u239d": 1.8, "\u239e": 1.8, "\u23a0": 1.8, "\u239c": 0.6, "\u239f": 0.6,
                 "\u23a1": 1.8, "\u23a3": 1.8, "\u23a4": 1.8, "\u23a6": 1.8, "\u23a2": 0.6, "\u23a5": 0.6,
                 "\u23a7": 0.9, "\u23a9": 0.9, "\u23ab": 0.9, "\u23ad": 0.9, "\u23a8": 1.8, "\u23ac": 1.8,
                 "\u23aa": 0.3, "\u23d0": 0.6}


def hang_of(c):
    """How far a character of the TeX extension font hangs below its origin, in type sizes, when its
    Unicode value is known from the PDF: a piece of a large bracket, or a sum or integral sign."""
    if len(c) != 1:
        return 0.0
    piece = SYMBOL_PUA.get(ord(c), c)
    if piece in _PIECE_HEIGHT:
        return _PIECE_HEIGHT[piece]
    return 1.2 if piece in BIG_SIGNS else 0.0


# The symbol font (encoding OMS: cmsy and relatives) and the letter font (OML: cmmi and relatives) of TeX,
# by code. PDF tools find most of their glyphs by name; for the names they do not know, some tools
# return the character that the code has in an ordinary text font: "k" for the double bar, "r" for nabla.
_OMS = ("\u2212\u00b7\u00d7\u2217\u00f7\u22c4\u00b1\u2213\u2295\u2296\u2297\u2298\u2299\u25ef\u2218\u2219"
        "\u224d\u2261\u2286\u2287\u2264\u2265\u2aaf\u2ab0\u223c\u2248\u2282\u2283\u226a\u226b\u227a\u227b"
        "\u2190\u2192\u2191\u2193\u2194\u2197\u2198\u2243\u21d0\u21d2\u21d1\u21d3\u21d4\u2196\u2199\u221d"
        "\u2032\u221e\u2208\u220b\u25b3\u25bd\u0338\u21a6\u2200\u2203\u00ac\u2205\u211c\u2111\u22a4\u22a5"
        "\u2135ABCDEFGHIJKLMNOPQRSTUVWXYZ\u222a\u2229\u228e\u2227\u2228"
        "\u22a2\u22a3\u230a\u230b\u2308\u2309{}\u27e8\u27e9|\u2016\u2195\u21d5\\\u2240"
        "\u221a\u2a3f\u2207\u222b\u2294\u2293\u2291\u2292\u00a7\u2020\u2021\u00b6\u2663\u2662\u2661\u2660")
_OML = ("\u0393\u0394\u0398\u039b\u039e\u03a0\u03a3\u03a5\u03a6\u03a8\u03a9"
        "\u03b1\u03b2\u03b3\u03b4\u03f5\u03b6\u03b7\u03b8\u03b9\u03ba\u03bb\u03bc\u03bd\u03be\u03c0\u03c1\u03c3\u03c4"
        "\u03c5\u03d5\u03c7\u03c8\u03c9\u03b5\u03d1\u03d6\u03f1\u03c2\u03c6\u21bc\u21bd\u21c0\u21c1\u21aa\u21a9"
        "\u25b7\u25c10123456789.,</>\u22c6\u2202ABCDEFGHIJKLMNOPQRSTUVWXYZ\u266d\u266e\u266f\u2323\u2322"
        "\u2113abcdefghijklmnopqrstuvwxyz\u0131\u0237\u2118\u20d7\u2040")
_OML_FONT = re.compile(r"(cmmi|cmmib|lmmi|lmmathitalic|txmi|pxmi|ntxmi)", re.I)


# The Symbol font of Adobe by code, from 0x20 and from 0xA0. Where a PDF uses the font without a table
# to Unicode, a tool that reads the codes as ordinary text returns "a" for alpha and "S" for a capital sigma.
_SYMBOL_LOW = (" !\u2200#\u2203%&\u220b()\u2217+,\u2212./0123456789:;<=>?"
               "\u2245\u0391\u0392\u03a7\u0394\u0395\u03a6\u0393\u0397\u0399\u03d1\u039a\u039b\u039c\u039d\u039f"
               "\u03a0\u0398\u03a1\u03a3\u03a4\u03a5\u03c2\u03a9\u039e\u03a8\u0396[\u2234]\u22a5_"
               "\u203e\u03b1\u03b2\u03c7\u03b4\u03b5\u03c6\u03b3\u03b7\u03b9\u03d5\u03ba\u03bb\u03bc\u03bd\u03bf"
               "\u03c0\u03b8\u03c1\u03c3\u03c4\u03c5\u03d6\u03c9\u03be\u03c8\u03b6{|}\u223c")
_SYMBOL_HIGH = ("\u20ac\u03d2\u2032\u2264\u2044\u221e\u0192\u2663\u2666\u2665\u2660\u2194\u2190\u2191\u2192\u2193"
                "\u00b0\u00b1\u2033\u2265\u00d7\u221d\u2202\u2022\u00f7\u2260\u2261\u2248\u2026\u23d0\u23af\u21b5"
                "\u2135\u2111\u211c\u2118\u2297\u2295\u2205\u2229\u222a\u2283\u2287\u2284\u2282\u2286\u2208\u2209"
                "\u2220\u2207\u00ae\u00a9\u2122\u220f\u221a\u22c5\u00ac\u2227\u2228\u21d4\u21d0\u21d1\u21d2\u21d3"
                "\u25ca\u27e8\u00ae\u00a9\u2122\u2211\u239b\u239c\u239d\u23a1\u23a2\u23a3\u23a7\u23a8\u23a9\u23aa"
                "\ufffd\u27e9\u222b\u2320\u23ae\u2321\u239e\u239f\u23a0\u23a4\u23a5\u23a6\u23ab\u23ac\u23ad")
_SYMBOL_FONT = re.compile(r"^symbol(mt|ps)?(,|-|$)", re.I)


def symbol_pua(font, c):
    """The character of the Symbol font for c, where Word and MathType store its code in the private-use area as
    U+F020 to U+F0FE ("\uf03d" for "=", "\uf0e5" for the sum); c itself for other fonts and characters. The
    formulas of 工程科学学报 (cje-20260717) were letters and private-use signs, and none of them was a formula."""
    o = ord(c) if len(c) == 1 else 0
    if 0xF020 <= o <= 0xF0FE:
        mapped = symbol_char(font, o - 0xF000)
        if mapped and mapped != "\ufffd":
            return mapped
    return c


def symbol_char(font, code):
    """The character a code stands for in the Symbol font, or None for other fonts and codes."""
    if not _SYMBOL_FONT.search((font or "").split("+")[-1]):
        return None
    if 0x20 <= code <= 0x7E:
        return _SYMBOL_LOW[code - 0x20]
    if 0xA0 <= code <= 0xFE:
        return _SYMBOL_HIGH[code - 0xA0]
    return None


# Founder's math face (FZS_Extra_MPS) keeps the pieces of tall brackets and braces at the codes of the Symbol
# font and gives them no Unicode value: the file reports each code as a Latin letter, "é" for the top of a
# left bracket and "ú" for the middle of a right one
_PIECE_FONT = re.compile(r"^fzs_extra", re.I)


def is_piece_font(name):
    """True for a face that keeps the pieces of tall brackets at the codes of the Symbol font."""
    return bool(_PIECE_FONT.search((name or "").split("+")[-1]))


def symbol_piece(c):
    """The piece of a tall bracket, brace or integral that a letter of codes 0xE6 to 0xFE stands for in such a
    face, a sign the face keeps in the private-use area, or c itself."""
    o = ord(c) if len(c) == 1 else 0
    if o in _PIECE_PUA:
        return _PIECE_PUA[o]
    return _SYMBOL_HIGH[o - 0xA0] if 0xE6 <= o <= 0xFE else c


# the double bar of a norm, ||p - p_obs|| in formulas (4), (6), (8) and (9) of buct-16480 (北京化工大学学报)
_PIECE_PUA = {0xE02E: "\u2016"}


def _tex_code(code):
    """Type 1 versions of the TeX fonts repeat their first 33 glyphs at codes 161 to 196, so that no
    glyph sits on a control code; this gives the code in the first place."""
    if 0xA1 <= code <= 0xAA:
        return code - 0xA1
    if 0xAD <= code <= 0xC3:
        return code - 0xA3
    if code == 0xC4:
        return 0x7F
    return code


def tex_symbol(font, code):
    """The character a code stands for in the symbol or letter font of TeX, or None for other fonts."""
    name = (font or "").split("+")[-1]
    code = _tex_code(code)
    if not 0 <= code < 128:
        return None
    if _OMS_FONT.search(name):
        return _OMS[code]
    if _OML_FONT.search(name):
        return _OML[code]
    return None


def is_extension_font(name):
    """True for the math extension font of TeX, whose glyphs carry no Unicode value in most PDFs."""
    return bool(_OMX_FONT.search((name or "").split("+")[-1]))


def is_symbol_font(name):
    """True for the math symbol font of TeX (cmsy and its relatives)."""
    return bool(_OMS_FONT.search((name or "").split("+")[-1]))


def omx_sign(code):
    """(sign, height in type sizes) of a glyph of the TeX math extension font, or (None, 0).

    A height of 0 marks an accent: it stands over its letter on the letter's own baseline.
    The other glyphs hang below their origin by the height given.
    """
    return _OMX.get(_tex_code(code), (None, 0.0))


def compose(letter, accent):
    """The letter with the accent on it, as one character where Unicode has one."""
    mark = ACCENTS.get(accent)
    if mark is None:
        return letter
    head, last = letter[:-1], _DOTLESS.get(letter[-1:], letter[-1:])
    return head + unicodedata.normalize("NFC", last + mark)


def bracket_of(pieces):
    """The bracket that a stack of pieces builds, or None when they do not belong together."""
    have = set(pieces)
    for sign, parts in _PIECES.items():
        if have <= set(parts):
            if sign == "[" and "\u23a3" not in have and "\u23a1" in have:
                return "\u2308"       # only the upper corner: a ceiling bracket
            if sign == "[" and "\u23a1" not in have and "\u23a3" in have:
                return "\u230a"
            if sign == "]" and "\u23a6" not in have and "\u23a4" in have:
                return "\u2309"
            if sign == "]" and "\u23a4" not in have and "\u23a6" in have:
                return "\u230b"
            return sign
    return None


def math_char(c, font):
    """A character of a mathematical or TeX font, with the letter that is printed.

    Glyph names decide what a PDF tool reports: "mu" gives the micro sign, "Omega" the ohm sign,
    "Delta" the increment sign, and the lunate epsilon of Computer Modern an o with ogonek. In
    these fonts they are the Greek letters.
    """
    if "\uf020" <= c <= "\uf0fe":
        c = symbol_pua(font, c)
    if c == "\u01eb":
        return "\u03f5"
    if c == "\u00b5":
        return "\u03bc"
    if c == "\u2126":
        return "\u03a9"
    if c == "\u2206":
        return "\u0394"
    if c == "\u0434" and _LIBERTINE_MATH.search((font or "").split("+")[-1]):
        return "g"      # the italic g of the Libertine math letters is stored under the Cyrillic letter it looks like
    if len(c) == 1 and ("A" <= c <= "Z" or "a" <= c <= "z" or c == "1"):
        style = letter_style(font)
        if style:
            return styled_letter(c, style)
    return c


_LIBERTINE_MATH = re.compile(r"^linlibertinei\d*$", re.I)
# Fonts whose letters are a style of their own. The file stores the plain letter: the E of expectations,
# the R of the real numbers and the L of a loss come out as "E", "R" and "L" unless the font is asked.
_STYLE_FONTS = (
    (re.compile(r"^(msbm|bbm|dsrom|dsss|bbold|amsb)", re.I), "double"),
    (re.compile(r"^(cmsy|cmbsy|lmsy|lmmathsymbols|eusm|eusb|rsfs|euscript)", re.I), "script"),
    (re.compile(r"^(eufm|eufb|eurm.*frak|yfrak)", re.I), "fraktur"),
)
_DOUBLE = {"C": "\u2102", "H": "\u210d", "N": "\u2115", "P": "\u2119", "Q": "\u211a", "R": "\u211d", "Z": "\u2124"}
_SCRIPT = {"B": "\u212c", "E": "\u2130", "F": "\u2131", "H": "\u210b", "I": "\u2110", "L": "\u2112", "M": "\u2133",
           "R": "\u211b"}
_FRAKTUR = {"C": "\u212d", "H": "\u210c", "I": "\u2111", "R": "\u211c", "Z": "\u2128"}
_STYLE_CACHE = {}


def letter_style(font):
    """'double', 'script' or 'fraktur' for a font all of whose letters have that style, else ''."""
    if font not in _STYLE_CACHE:
        name = (font or "").split("+")[-1]
        _STYLE_CACHE[font] = next((style for pattern, style in _STYLE_FONTS if pattern.search(name)), "")
    return _STYLE_CACHE[font]


def styled_letter(c, style):
    """The Unicode letter of a style: double-struck R, script L, Fraktur g. Other characters as they are."""
    if style == "double":
        if c == "1":
            return "\U0001d7d9"
        if "A" <= c <= "Z":
            return _DOUBLE.get(c) or chr(0x1D538 + ord(c) - 65)
        return c        # the lower half of these fonts holds signs, not letters
    if style == "script":
        if "A" <= c <= "Z":
            return _SCRIPT.get(c) or chr(0x1D49C + ord(c) - 65)
        return c        # the symbol fonts of TeX hold capitals only
    if style == "fraktur":
        if "A" <= c <= "Z":
            return _FRAKTUR.get(c) or chr(0x1D504 + ord(c) - 65)
        if "a" <= c <= "z":
            return chr(0x1D51E + ord(c) - 97)
    return c


_SCRIPT_MARK = re.compile(r"[_^]\{([^{}]*)\}")


def unmarked(s):
    """A marked text without its script marks: "CO_{2}" gives "CO2". The case of the marked text stays, so the
    small capitals of a title read "Adam: A Method" here too, not as the capitals that the file stores."""
    while True:
        t = _SCRIPT_MARK.sub(r"\1", s)
        if t == s:
            return t
        s = t


def plain_letters(s):
    """A text with the letters of mathematical styles as plain letters: what a reader would type to find it."""
    if s.isascii():
        return s
    out = []
    for ch in s:
        o = ord(ch)
        if 0x1D400 <= o <= 0x1D7FF or 0x2100 <= o <= 0x214F:
            folded = unicodedata.normalize("NFKC", ch)
            out.append(folded if folded.isascii() and len(folded) == 1 else ch)
        else:
            out.append(ch)
    return "".join(out)


# signs that look alike and are typed one for the other: the two double bars of a norm, the two forms of
# epsilon, minus and hyphen, the tilde of an address, curly and straight quotes
SAME_SIGN = {0x2016: 0x2225, 0x03F5: 0x03B5, 0x223C: 0x7E, 0x02DC: 0x7E, 0x2212: 0x2D, 0x2013: 0x2D, 0x2010: 0x2D,
             0x2011: 0x2D, 0x2019: 0x27, 0x2018: 0x27, 0x201C: 0x22, 0x201D: 0x22}


def typed_key(s):
    """A text as somebody would type it to find it: plain letters, look-alike signs as one sign."""
    return plain_letters(s).translate(SAME_SIGN)


def is_tex_font(name):
    n = (name or "").split("+")[-1]
    return bool(_TEX_FONT.search(n) or _MATH_FONT.search(n) or _LIBERTINE_MATH.search(n))


# The Western and symbol faces of the Founder typesetting system, with which many Chinese journals are set:
# E-BZ, E-BX, E-HZ, E-FZ and their relatives. They hold letters, digits and signs, never Chinese characters.
_FOUNDER_FONT = re.compile(r"^E-[A-Z][A-Z0-9]{0,3}$")
# the same faces as later Founder versions name them: NEU-BZ-Regular, NEU-BZ-Italic, NEU-HZ-Regular
_NEU_FONT = re.compile(r"^NEU-([A-Z])([A-Z])(?:-(\w+))?$")
# Founder sets a thin space after each point of a section number: "1. 2　MAEM", "2. 1. 3 ..."
_SPACED_NUMBER = re.compile(r"^(\d{1,2}(?:\. \d{1,2}){1,4})(?=\s)")


def tight_number(text):
    """The text with the spaces inside a section number set as Founder sets it taken out, for recognising the
    number: "1. 2　MAEM" reads as "1.2　MAEM". The text that is stored keeps the spaces as printed."""
    m = _SPACED_NUMBER.match(text)
    return text if not m else m.group(1).replace(" ", "") + text[m.end():]
# signs that these faces keep in rows of their own; the code of each is known from the journals that use them
_FOUNDER_OWN = {0xB1: ".", 0xB2: "-", 0xB3: "*"}
# for a Python built without the Chinese codecs: the signs that papers use most
_FOUNDER_COMMON = {
    "\u6447": " ", "\u4f9d": "\u00b1", "\u4f0a": "\u00d7", "\u76ca": "\u2103", "\u6bc5": "\u00b0", "\u5fc6": "\u2032",
    "\u4e49": "\u2033", "\u8000": "~", "\u9038": "\u2265", "\u81c6": "\u2264", "\u6291": "\u2248", "\u5c79": "\u2260",
    "\u5bc5": "\u2192", "\u9890": "\u2236", "\u8084": "\u221e", "\u4e59": "\u222b", "\u7237": "\u2019", "\u7a91": "\u00b7",
    "\u7422": "\u03b1", "\u8301": "\u03b2", "\u914c": "\u03b3", "\u5544": "\u03b4", "\u7740": "\u03b5", "\u5179": "\u03b8",
    "\u59ff": "\u03bb", "\u6ecb": "\u03bc", "\u4ed4": "\u03c0", "\u7c7d": "\u03c1", "\u6ed3": "\u03c3", "\u5b50": "\u03c4",
    "\u6e0d": "\u03c6", "\u68d5": "\u03c9", "\u9a7b": "\u0394", "\u8d58": "\u03a9", "\u90fe": ".", "\u9104": "-",
    "\u9122": "*",
}


def is_founder_font(name):
    """True for a Western or symbol face of the Founder typesetting system (E-BZ, E-BX, E-HZ ...)."""
    return bool(_FOUNDER_FONT.match((name or "").split("+")[-1]))


def founder_char(c):
    """The sign that a Founder Western face prints, for the Chinese character a PDF reports in its place.

    Such a PDF tells its readers that the decimal point of "5.63 mm" is the character 郾, the degree sign of
    "20 ℃" the character 益 and "μg/L" the word 滋g/L: the signs of these faces sit 49 rows above their
    place in the national character set, and the file maps each to the Chinese character that has that
    code. The faces hold no Chinese characters, so every one that comes out of them is such a sign and is
    put back: 49 rows down for the signs of the standard (Greek letters, ±, ×, ℃, →, punctuation), and by
    a short table for the signs the faces keep in rows of their own (the point, the hyphen, the asterisk).
    A full-width form is written as the plain character, the wide blank as a space."""
    if len(c) != 1 or ord(c) < 0x4E00:
        return c
    try:
        raw = c.encode("gbk")
    except (UnicodeEncodeError, LookupError):
        return _FOUNDER_COMMON.get(c, c)
    if len(raw) != 2:
        return c
    lead, trail = raw[0], raw[1]
    if lead == 0xDB:
        return _FOUNDER_OWN.get(trail, c)
    if not 0xD2 <= lead <= 0xDA:
        return c
    try:
        sign = bytes(bytearray([lead - 0x31, trail])).decode("gbk")
    except (UnicodeDecodeError, LookupError):
        return _FOUNDER_COMMON.get(c, c)
    o = ord(sign[0]) if len(sign) == 1 else 0
    if o == 0x3000:
        return " "
    if 0xFF01 <= o <= 0xFF5E:
        return chr(o - 0xFEE0)
    if 0xE000 <= o <= 0xF8FF or not sign:
        return c
    return sign


def ends_name(text):
    """True when a run of letters ends with the name of an operator, as "min" and "argmax" do."""
    return text.isalpha() and _NAME_END.search(text) is not None


def limit_name(text):
    """The operator name a word starts with when that operator takes a limit under it, else ''."""
    m = _LIMIT_NAME.match(text)
    return m.group(1) if m else ""


def font_facts(name):
    """(bold, italic, mono, math) read from a font name such as 'ABCDEF+NimbusRomNo9L-Medi'."""
    n = (name or "").split("+")[-1]
    if _FOUNDER_FONT.match(n):
        # E-BZ, E-BX, E-HZ, E-HX: the second letter is the weight (H for the bold Hei), the third the slant
        return (n[2:3] == "H", n[3:4] == "X", False, False)
    m = _NEU_FONT.match(n)
    if m:
        return (m.group(1) == "H", m.group(2) == "X" or "ital" in (m.group(3) or "").lower(), False, False)
    return (bool(_BOLD_FONT.search(n)), bool(_ITALIC_FONT.search(n)),
            bool(_MONO_FONT.search(n)), bool(_MATH_FONT.search(n)))


def clean_char(c):
    """One extracted character, with ligatures expanded and invisible characters dropped."""
    if len(c) != 1:
        return "".join(clean_char(x) for x in c)
    if c in LIGATURES:
        return LIGATURES[c]
    if c in _DROP:
        return ""
    if c in _SPACES:
        return " "
    o = ord(c)
    if o < 32 and c not in "\n":
        return ""
    if 0xF8E5 <= o <= 0xF8FE:
        return SYMBOL_PUA.get(o, c)
    return c


def clean_text(s):
    return "".join(clean_char(c) for c in s)


def is_cjk(c):
    o = ord(c)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3040 <= o <= 0x30FF
            or 0xAC00 <= o <= 0xD7AF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FA1F
            or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFFEF)


def cjk_ratio(s):
    letters = [c for c in s if not c.isspace()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if is_cjk(c)) / float(len(letters))


def _ideograph(c):
    """A character of Chinese, Japanese or Korean writing that is part of a word (no punctuation)."""
    o = ord(c)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x3040 <= o <= 0x30FF or 0xAC00 <= o <= 0xD7AF
            or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x2FA1F)


def cjk_count(text):
    """The number of Chinese, Japanese or Korean characters of a text that are parts of words."""
    return sum(1 for c in text if _ideograph(c))


def word_units(text):
    """How many words a piece of text without spaces counts for.

    Chinese, Japanese and Korean set no spaces between words, so a tool that splits at spaces returns a whole
    line, "从而被广泛应用于神经元动力学分析及其网络", as one word. Every rule here that asks how much text there
    is (a line of running text, a short label, a heading) counts in words; such a run counts one word for
    every two characters, and one more for letters or digits that stand in it."""
    cjk = sum(1 for c in text if _ideograph(c))
    if not cjk:
        return 1 if text.strip() else 0
    latin = any(c.isalnum() and not _ideograph(c) for c in text)
    return (cjk + 1) // 2 + (1 if latin else 0)


def count_words(text):
    """Words of a text: its space-separated pieces, a run of Chinese, Japanese or Korean counted by word_units."""
    return sum(word_units(t) for t in text.split())


def units_of(words):
    """Words that a list of Word objects counts for; see word_units."""
    return sum(word_units(w.text) for w in words)


def garble_ratio(s):
    """Share of characters that carry no readable text: replacement, private use, controls."""
    if not s:
        return 0.0
    s = re.sub(r"\(cid:\d+\)", "\ufffd", s)      # a glyph some tools print as its number: one unreadable character
    body = [c for c in s if not c.isspace()]
    if not body:
        return 0.0
    bad = 0
    for c in body:
        o = ord(c)
        if c == "\ufffd" or 0xE000 <= o <= 0xF8FF or o < 32 or 0xF0000 <= o <= 0x10FFFF:
            bad += 1
        elif unicodedata.category(c) in ("Cn", "Co", "Cs"):
            bad += 1
    return min(1.0, bad / float(len(body)))


def math_ratio(s):
    body = [c for c in s if not c.isspace()]
    if not body:
        return 0.0
    n = 0
    for c in body:
        o = ord(c)
        if c in MATH_CHARS or 0x0370 <= o <= 0x03FF or 0x2200 <= o <= 0x22FF or 0x2A00 <= o <= 0x2AFF \
                or 0x1D400 <= o <= 0x1D7FF or 0x2190 <= o <= 0x21FF or 0x27C0 <= o <= 0x27EF:
            n += 1
    return n / float(len(body))


def join_words(texts):
    """Join word texts with single spaces, without a space between two CJK characters."""
    out = []
    for t in texts:
        if not t:
            continue
        if out:
            prev = out[-1]
            if prev and is_cjk(prev[-1]) and is_cjk(t[0]):
                out.append(t)
                continue
            out.append(" ")
        out.append(t)
    return "".join(out)


_HYPHENS = "-\u2010\u2011"
# words of the document that is being parsed: those written with a hyphen inside a line, plain words, and
# the plain words that stand whole (inside a line, where no word can be the rest of one that was broken).
# A word broken at a line end is joined the way the document itself writes it elsewhere
_DOC_WORDS = {"compounds": {}, "plain": {}, "whole": {}}
_WORD_EDGE = ".,;:!?()[]{}\"'\u201c\u201d\u2018\u2019"


def set_document_words(words=(), inside=()):
    """Remember how the words of one document are written, with how often. Call with no words to forget them.

    inside: the words that have a word directly on their left. The rest of a broken word starts a line, so
    it is never among them: "ization" after "initial-" is no word of the document, however often it occurs."""
    compounds, plain, whole = {}, {}, {}
    for text in words:
        t = text.strip(_WORD_EDGE).lower()
        if len(t) < 4:
            continue
        if any(h in t[1:-1] for h in _HYPHENS) and t[-1] not in _HYPHENS and t[0] not in _HYPHENS:
            t = t.replace("\u2010", "-").replace("\u2011", "-")
            compounds[t] = compounds.get(t, 0) + 1
        elif t.isalpha():
            plain[t] = plain.get(t, 0) + 1
    for text in inside:
        t = text.strip(_WORD_EDGE).lower()
        if len(t) >= 4 and t.isalpha():
            whole[t] = whole.get(t, 0) + 1
    _DOC_WORDS["compounds"] = compounds
    _DOC_WORDS["plain"] = plain
    _DOC_WORDS["whole"] = whole


def _two_words(first, second):
    """True when both halves of a word broken at a line end are words that the document uses by themselves
    inside its lines: "single-" + "model". The rest of a word that was only broken ("bidirec-" + "tional") is
    no such word.

    Counted on ten papers at the 720 line ends where the document itself shows how the word is written: with
    halves of four letters or more, 22 of the 23 words that have such halves are written with their hyphen,
    and 1 of the 643 words written in one piece has them ("over" + "smoothing"). Halves of three letters
    ("net" + "work", "out" + "performs", "with" + "out") are too often prefixes."""
    whole = _DOC_WORDS["whole"]
    return (len(first) >= 4 and len(second) >= 4 and first.isalpha() and second.isalpha()
            and first in whole and second in whole)


_URL_OPEN = re.compile(r"(?:^|[\s(<\[])(?:https?://|ftp://|www\.)\S*[/._\-=&?%~]$")
_URL_REST = re.compile(r"^[\w\-~%+=&?#]+(?:[/.][\w\-~%+=&?#]+)+/?[),.;>\]]*(?:\s|$)")


_ADDRESS = re.compile(r"(?:https?://|ftp://|www\.)\S+")
_PRINTED_TILDE = re.compile(r"\^\{[\u223c\u02dc~]\}|[\u223c\u02dc]")
# OCR and a line break set the scheme apart from its slashes: "http:" then "//host", or "http: //host" on one line
_SCHEME_GAP = re.compile(r"\b(https?|ftp): //")
_SCHEME_END = re.compile(r"(?:https?|ftp):\s*$")


def address_tilde(s):
    """An address as it is typed: "/~roweis/" is printed with a raised tilde or with the sign ∼, and the file
    stores that sign ("/˜roweis/", "/^{∼}vgg/"). Inside an address it is the tilde of the keyboard.
    "http: //host" is the scheme and its slashes, which a line break or OCR set apart."""
    if not s:
        return s
    s = _SCHEME_GAP.sub(r"\1://", s)
    return _ADDRESS.sub(lambda m: _PRINTED_TILDE.sub("~", m.group(0)), s)


def url_goes_on(before, after):
    """True when a line ends inside an address and the next line begins with the rest of one:
    "https://blog." / "openai.com/language-unsupervised". An address is broken after a slash or a dot, and
    no space belongs between its parts. The rest must look like an address itself, with a dot or a slash
    inside: after "https://example.org/" a line may also go on with ordinary words.
    "http:" / "//www.github.com/..." is the same break, one step earlier: the slashes fell onto the next line."""
    if _SCHEME_END.search(before[-40:]) and after.startswith("//"):
        return True
    return bool(_URL_OPEN.search(before[-200:]) and _URL_REST.match(after))


def join_lines(lines, tight=()):
    """Flow line texts into one paragraph. Returns (text, number of hyphen joins).

    A hyphen at a line end is removed when the next line starts with a lowercase letter and the
    broken word is not a hyphenated compound. It stays when the word is already a compound
    ("left-" + "to-right"), when the document writes the word with that hyphen elsewhere
    ("class-" + "specific" where "class-specific" occurs inside a line), when the document writes
    the word in neither way inside a line and both halves are words it uses by themselves
    ("single-" + "model"), and when the next line starts with a capital or a digit ("R-" + "CNN"),
    unless the document knows the joined word.
    tight: indexes of lines that go on directly from the line before, without a space (the rest of an
    address set in typewriter type).
    """
    out = ""
    joins = 0
    for k, raw in enumerate(lines):
        t = raw.strip()
        if not t:
            continue
        if not out:
            out = t
            continue
        last = out[-1]
        if k in tight or url_goes_on(out, t):
            out = out + t
        elif last in _HYPHENS and len(out) >= 3 and out[-2].isalpha() and t[0].isalnum():
            head = re.search(r"([^\s]+)$", out[:-1])
            token = head.group(1) if head else ""
            tail = t.split(" ", 1)[0]
            first = token.lstrip(_WORD_EDGE).lower()
            second = tail.rstrip(_WORD_EDGE).lower()
            apart = _DOC_WORDS["compounds"].get(first + "-" + second, 0)
            as_one = _DOC_WORDS["plain"].get(first + second, 0)
            if any(h in token for h in _HYPHENS) or any(h in tail for h in _HYPHENS) or not token[-1:].isalpha():
                out = out + t       # "left-" + "to-right": a compound, the hyphen is part of the word
            elif apart > as_one:
                out = out + t       # the document writes "class-specific" with its hyphen, and more often so
            elif not apart and not as_one and t[0].islower() and _two_words(first, second):
                out = out + t       # "single-" + "model": written in neither way inside a line; two words
            elif t[0].islower() or as_one > apart:
                out = out[:-1] + t
                joins += 1
            else:
                out = out + t       # "R-" + "CNN": the hyphen belongs to the name
        elif last == "\u2014" and len(out) >= 2 and out[-2].isalnum() and t[0].isalnum():
            out = out + t           # a dash set without spaces: "change—" + "computing"
        elif is_cjk(last) and is_cjk(t[0]):
            out = out + t
        else:
            out = out + " " + t
    return out, joins


def ends_sentence(s):
    t = s.rstrip()
    while t and t[-1] in CLOSERS:
        t = t[:-1]
    if not t:
        return True
    if re.search(r"\[\d+(?:[,\u2013-]\s*\d+)*\]$", t):
        t = re.sub(r"\s*\[\d+(?:[,\u2013-]\s*\d+)*\]$", "", t)
        return bool(t) and t[-1] in SENTENCE_END
    return t[-1] in SENTENCE_END


_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def roman_to_int(s):
    """Value of a Roman numeral, or None when the string is not one."""
    s = s.upper()
    if not s or any(c not in _ROMAN for c in s):
        return None
    total = 0
    prev = 0
    for c in reversed(s):
        v = _ROMAN[c]
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    return total if 0 < total < 4000 else None


def norm_key(s):
    """A comparison key: lowercase letters and digits only."""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", s.lower())


def snippet(s, n=80):
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"
