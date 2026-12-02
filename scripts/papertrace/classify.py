"""Give every block a role, and say why.

Each decision records its basis (the rule and the numbers that fired), so a reader can
check a role against the page instead of trusting it.
"""
from __future__ import annotations

import re

from .layout import (CAPTION_RE, EQNUM_RE, LINK_WORDS, MARKER_RE, PROSE_WORD, Block, formula_line, is_display,
                     numbered_item, tail_number)
from .textnorm import (FUNCTION_NAMES, cjk_count, cjk_ratio, count_words, ends_sentence, join_words, math_ratio,
                       norm_key, roman_to_int, tight_number, units_of)

H_NUM = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,4})\.?\s+(\S.*)$")
H_ROMAN = re.compile(r"^([IVX]{1,5})\.\s+(\S.*)$")
H_LETTER = re.compile(r"^([A-Z])\.\s+([A-Z].*)$")
H_APPENDIX_NUM = re.compile(r"^([A-Z](?:\.\d{1,2}){1,3})\.?\s+([A-Z\u4e00-\u9fff].*)$")
H_APPENDIX = re.compile(r"^(Appendix|APPENDIX|Supplementary|附录)\s*([A-Z]|\d+)?\s*[.:：]?\s*(.*)$")
H_CN = re.compile(r"^((?:第[一二三四五六七八九十百\d]+[章节部分])|(?:[一二三四五六七八九十]+[、.．])|(?:（[一二三四五六七八九十]+）))\s*(\S.*)$")
KNOWN = {
    "abstract", "summary", "introduction", "background", "relatedwork", "relatedworks", "preliminaries",
    "method", "methods", "methodology", "materialsandmethods", "approach", "model", "experiments",
    "experiment", "experimentalsetup", "experimentalresults", "results", "resultsanddiscussion",
    "discussion", "analysis", "evaluation", "conclusion", "conclusions", "conclusionsandfuturework",
    "conclusionandfuturework", "futurework", "limitations", "acknowledgments", "acknowledgements",
    "acknowledgment", "acknowledgement", "references", "bibliography", "appendix", "supplementarymaterial",
    "supplementarymaterials", "dataavailability", "authorcontributions", "funding", "conflictofinterest",
    "declarationofcompetinginterest", "ethicsstatement", "notation", "problemformulation", "overview",
    "摘要", "引言", "绪论", "前言", "相关工作", "方法", "实验", "实验结果", "结果", "讨论", "结论", "总结", "致谢",
    "参考文献", "附录", "结果与讨论", "材料与方法",
}
REF_TITLES = {"references", "bibliography", "referencesandnotes", "literaturecited", "workscited",
              "参考文献", "参考资料", "reference"}
ABSTRACT_START = re.compile(r"^(Abstract|ABSTRACT|Summary|SUMMARY|摘\s*要)\s*[\u2014\u2013:.\-：]?\s*", re.U)
KEYWORDS_START = re.compile(r"^(Keywords?|KEYWORDS?|Key words|Index Terms|INDEX TERMS|关键词|关键字)\s*[\u2014\u2013:.\-：]?\s*", re.U)
AFFIL_HINT = re.compile(r"(@|Universi|Institut|D[e\u00e9]part|Dipartimento|Dept\.|Laborato|College|School of|Academy|"
                        r"Research|Facult|Fakult|[E\u00c9]cole|Hospital|Center|Centre|Centro|Zentrum|Inc\.|Ltd|Corp|GmbH|"
                        r"\bLabs?\b|\bGroup\b|\bAI\b|Google|Microsoft|"
                        r"Facebook|Meta AI|Amazon|OpenAI|DeepMind|IBM|Alibaba|Tencent|Baidu|Huawei|"
                        r"大学|学院|研究所|研究院|实验室|公司|医院|\b\d{5,6}\b)", re.I)
# a postal code as Canada and Britain write it, "H3C 3J7", "CB2 1TN": the line is an address, not a row of names
POSTCODE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{1,2}\d?\b")
FOOT_MARK = re.compile(r"^(\^\{[^}]{1,3}\}|\d{1,2}(?=\s|[A-Z])|\d{1,2}\.(?=\s)|[*\u2217\u2020\u2021\u00a7\u00b6#\u2022]+"
                       r"|[a-z]\)\s)")
# lines of the front matter that carry a label of their own in Chinese journals: the classification number,
# the document code, the article number, the citation format
FRONT_LABEL = re.compile(r"^(\u4e2d\u56fe\u5206\u7c7b\u53f7|\u6587\u732e\u6807[\u5fd7\u8bc6]\u7801|\u6587\u7ae0\u7f16\u53f7|"
                         r"\u5f15\u7528\u683c\u5f0f|\u5f00\u653e\u79d1\u5b66|DOI|PACS|CLC number|Document code|Article ID|Citation)\s*[:\uff1a]?\s*\S")
EDITOR_NOTE = re.compile(r"^[(\uff08]\s*(\u8d23\u4efb\u7f16\u8f91|\u7f16\u8f91|\u8d23\u7f16|Edited by|Responsible editor)\s*[:\uff1a]?")
TABLE_KIND = re.compile(r"^(Table|TABLE|Tab|表|Supplementary Table)")
ALGO_KIND = re.compile(r"^(Algorithm|ALGORITHM|Listing|算法)")
class _NameToken:
    """A word that can be part of a personal name: capitalized, letters with ' . - only."""

    @staticmethod
    def match(t):
        return bool(t) and t[0].isupper() and all(c.isalpha() or c in "'’.-" for c in t)


NAME_TOKEN = _NameToken
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
ARXIV_RE = re.compile(r"arXiv:\s*(\d{4}\.\d{4,5}(?:v\d+)?)", re.I)
YEAR_RE = re.compile(r"\b((?:19|20)\d{2})[a-z]?\b")


def _caps_ratio(text):
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 3:
        return 0.0
    return sum(1 for c in letters if c.isupper()) / float(len(letters))


def _letters_ratio(text):
    body = [c for c in text if not c.isspace()]
    if not body:
        return 0.0
    return sum(1 for c in body if c.isalpha()) / float(len(body))


def _begins_with_a_word(rest):
    """True when what follows a mark begins with a word: a letter, after an opening quote or bracket if any.

    "10 8 300" in small type beside a plot begins with one or two digits, as a footnote does, but what
    follows is another number: the labels of an axis, not a note with the mark 10."""
    t = rest.lstrip(" \t.:)\u00a0").lstrip("\"'([{\u201c\u2018\u00ab")
    return bool(t) and (t[0].isalpha() or cjk_ratio(t[:1]) > 0)


def heading_info(block, S, col_width):
    """(level, number, title, basis) when the block reads as a heading, else None."""
    text = block.text.strip()
    if not text or len(block.lines) > 3 or len(text) > 180:
        return None
    bold = block.bold
    if not bold and block.size >= 1.08 * S and len(block.lines) <= 2:
        # a heading that names a formula, "B Solution of −D_KL(q(z)||p(z)), Gaussian case": the formula is set
        # in the fonts of mathematics, which are not bold. The weight of the line is that of the words around it
        around = [w for l in block.lines for w in l.words if not w.math]
        bold = len(around) >= 3 and all(w.bold for w in around)
    emph = []
    if bold:
        emph.append("bold")
    if block.size >= 1.08 * S:
        emph.append("%.1f pt against a body size of %.1f pt" % (block.size, S))
    if _caps_ratio(text) >= 0.75 and len(text) >= 4:
        emph.append("capital letters")
    words = text.split()
    n_words = count_words(text)     # a run of Chinese counts by its length, not as one word
    short_alone = len(block.lines) <= 2 and block.width < 0.82 * col_width and n_words <= 12

    def numbered(number, title, level, kind):
        if _letters_ratio(title) < 0.5 or len(title) < 2:
            return None
        if ("=" in title or math_ratio(title) >= 0.08) and not (bold or block.size >= 1.08 * S):
            return None         # a formula line that starts with a digit, not a heading; a bold or larger
            #                     line may name a formula: "4.1 Global Optimality of pg = pdata"
        # small capitals are set in smaller type after a first letter and a number of full size
        small_caps = (_caps_ratio(title) >= 0.75 and block.size >= 0.72 * S
                      and max(w.size for w in block.lines[0].words) >= 0.94 * S)
        if block.size < 0.94 * S and not bold and not small_caps:
            return None         # type smaller than the body: a footnote or a label, not a heading
        if not (title[0].isupper() or cjk_ratio(title[:2]) > 0):
            return None
        if title.rstrip().endswith((".", "。")) and (len(title) > 60 or not emph):
            return None         # a sentence: the item of a numbered list, not a heading
        if count_words(title) > 18:
            return None
        if not emph and not short_alone:
            return None
        why = "%s numbering '%s'" % (kind, number)
        if emph:
            why += ", " + " and ".join(emph)
        else:
            why += ", a short line set apart from the text"
        return (level, number, title.strip(), why)

    m = H_NUM.match(tight_number(text))
    if m:
        number = m.group(1)
        first = int(number.split(".")[0])
        if first <= 40:
            res = numbered(number, m.group(2), number.count(".") + 1, "decimal")
            if res:
                return res
    m = H_ROMAN.match(text)
    if m and roman_to_int(m.group(1)):
        res = numbered(m.group(1), m.group(2), 1, "Roman")
        if res:
            return res
    m = H_APPENDIX_NUM.match(text)
    if m and emph:
        # "A.4 Comparison of BERT, ELMo and OpenAI GPT": a subsection of appendix A, also when it fills two lines
        res = numbered(m.group(1), m.group(2), m.group(1).count(".") + 1, "appendix")
        if res:
            return res
    m = H_LETTER.match(text)
    if m and (emph or block.italic):
        res = numbered(m.group(1), m.group(2), 2, "letter")
        if res:
            return res
        if block.italic and short_alone and _letters_ratio(m.group(2)) >= 0.5:
            return (2, m.group(1), m.group(2).strip(), "letter numbering '%s', italic" % m.group(1))
    m = H_CN.match(text)
    if m and len(text) <= 40:
        level = 2 if m.group(1).startswith("（") else 1
        return (level, m.group(1).strip("、.．"), m.group(2).strip(), "Chinese numbering '%s'" % m.group(1))
    m = H_APPENDIX.match(text)
    if m and not emph and text.rstrip().endswith((".", ",", ";")):
        m = None        # "... in Appendix C." at the end of a sentence, on a short last line
    if m and (emph or short_alone) and n_words <= 14:
        return (1, (m.group(1) + " " + (m.group(2) or "")).strip(), m.group(3).strip() or text,
                "appendix label" + (", " + " and ".join(emph) if emph else ""))
    key = norm_key(text)
    if key in KNOWN and (emph or short_alone):
        return (1, "", text, "known section name" + (", " + " and ".join(emph) if emph else ""))
    if (bold and len(block.lines) <= 2 and 1 <= n_words <= 12 and not ends_sentence(text)
            and block.size >= 0.98 * S and _letters_ratio(text) >= 0.7 and not MARKER_RE.match(text)):
        # one bold line that stops before the edge of its column: a line of text would run on to the edge
        own_line = len(block.lines) == 1 and block.x1 <= block.col_x1 - 1.0 * block.size
        if block.size >= 1.08 * S or short_alone or own_line:
            return (0, "", text, "bold short line without numbering, " + (emph[1] if len(emph) > 1 else "set apart"))
    return None


_OCR_BAR = re.compile(r"^((?:Fig(?:ure)?|Table|Algorithm)\.?)\s+[|lI]\s*([.:])", re.I)


def _ocr_bar_as_one(block):
    """OCR reads the 1 of 'Figure 1:' as a bar or as the letter l. Only that pattern is rewritten."""
    if not any(getattr(w, "conf", -1) >= 0 for line in block.lines for w in line.words):
        return block.text
    new = _OCR_BAR.sub(r"\1 1\2", block.text, count=1)
    if new == block.text:
        return block.text
    block.text = new
    if block.markup:
        block.markup = _OCR_BAR.sub(r"\1 1\2", block.markup, count=1)
    if block.lines:
        line = block.lines[0]
        line.text = _OCR_BAR.sub(r"\1 1\2", line.text, count=1)
        if line.words:
            line.words[0].text = _OCR_BAR.sub(r"\1 1\2", line.words[0].text, count=1)
    return block.text


def caption_info(block, S):
    """(kind, label, basis) when the block is a figure, table or algorithm caption."""
    text = _ocr_bar_as_one(block).lstrip()
    m = CAPTION_RE.match(text)
    if not m:
        return None
    word = m.group(1) or m.group(3) or ""
    number = m.group(2) or m.group(4) or ""
    rest = text[m.end():]
    head = text[:m.end()].rstrip()
    punct = head[-1:] in ".:|\u2014\u2013-：、．"
    first_bold = bool(block.lines and block.lines[0].words and block.lines[0].words[0].bold)
    if m.group(3) and block.size >= 0.97 * S and not first_bold:
        after = text[m.end(4):m.end(4) + 1]
        if after and (cjk_count(after) or after in "\uff08("):
            return None     # "图2中精馏区域 ...", "图7（a）可知": a sentence of the text that names the figure
    if not punct:
        # "Fig. 6 (middle) shows ..." and "Table 2 lists ..." are sentences, not captions:
        # without punctuation after the number, the caption text must start like a title
        nxt = rest.lstrip()[:1]
        titled = nxt.isupper() or nxt.isdigit() or (nxt != "" and cjk_ratio(nxt) > 0)
        if not titled and block.size >= 0.97 * S and not first_bold:
            return None
    kind = "table" if TABLE_KIND.match(word) else ("algorithm" if ALGO_KIND.match(word) else "figure")
    label = (word.rstrip(".") + " " + number).strip()
    why = "starts with the label '%s'" % label
    if block.size < 0.97 * S:
        why += ", set in %.1f pt against a body size of %.1f pt" % (block.size, S)
    return kind, label, why


def equation_body(block, marked=False):
    """(number or None, text without the number) of the lines of an equation block.

    With marked=True the text keeps the markup of superscripts and subscripts.
    """
    number = None
    parts = []
    for l in block.lines:
        text = l.markup if marked and l.markup is not None else l.text
        tail = tail_number(l)
        if tail:
            last = join_words([w.text for w in tail])
            number = EQNUM_RE.match(last).group(1)
            # the number is the last thing on the line, also when the line was rewritten
            if text.endswith(last):
                text = text[:len(text) - len(last)]
            parts.append(text.strip())
            continue
        m = EQNUM_RE.match(l.text.strip())
        if m and len(block.lines) > 1:
            number = m.group(1)     # the number of a formula in several rows stands on a line of its own
            continue
        parts.append(text)
    # one printed line of the formula per line of text
    return number, "\n".join(p for p in parts if p).strip()


_PROSE = PROSE_WORD
_FUNCTIONS = FUNCTION_NAMES
_LINKS = LINK_WORDS


def beside_number(block, num):
    """The equation number num stands at the right of block and within its height: a formula with an integral
    or a fraction is taller than its number, which was read as a line of its own (buct-16450)."""
    return num.x1 > block.x1 and num.x0 > 0.5 * (block.x0 + block.x1) and num.y0 < block.y1 and num.y1 > block.y0


def equation_info(block, P, numbered_below=False):
    """(number or None, text without the number, basis) when the block is a displayed equation.

    numbered_below: the block is followed by a line that holds only an equation number.
    """
    if block.ref is not None or not block.lines:
        return None
    apart = all(is_display(l, P) for l in block.lines)
    # a formula may fill the column from edge to edge: then its type and symbols show what it is, together
    # with parts that stand over each other or an equation number at the margin or under it
    wide = (not apart and len(block.lines) <= 8 and all(is_display(l, P) or formula_line(l) for l in block.lines)
            and (numbered_below or any(l.stacked or tail_number(l) for l in block.lines)))
    if not apart and not wide:
        return None
    number, body = equation_body(block)
    if not body:
        return None
    mr = math_ratio(body)
    mathfont = sum(l.math for l in block.lines) / float(len(block.lines))
    wordy = len(re.findall(r"[A-Za-z]{4,}", body))
    if number is None and "=" not in body and mr < 0.2 and mathfont < 0.3 and not any(l.stacked for l in block.lines):
        return None
    if number is None and wordy >= 6 and mr < 0.12:
        return None
    why = []
    if number is not None:
        why.append("equation number (%s) at the right edge" % number)
    why.append("set apart from the text column" if apart
               else "as wide as the column, made of mathematical type and symbols without words of prose")
    if any(l.stacked for l in block.lines):
        why.append("parts stand over each other")
    if mathfont >= 0.3:
        why.append("%.0f%% of its characters are in mathematical fonts" % (mathfont * 100))
    elif mr >= 0.12:
        why.append("%.0f%% mathematical symbols" % (mr * 100))
    return number, body, ", ".join(why)


def classify_page_one(blocks, S, meta_title):
    """Title, authors and affiliations among the first blocks of the document."""
    if not blocks:
        return
    page = blocks[0].page
    first = [b for b in blocks if b.page == page and b.ref is None and b.role == "paragraph"]
    if not first:
        return
    height_limit = max(b.y1 for b in first)

    def section_heading(b):
        head = heading_info(b, S, b.col_x1 - b.col_x0)
        return bool(head) and (head[1] != "" or norm_key(head[2]) in KNOWN)

    # "1 Introduction" in large type is a heading, not the title of a paper that prints none
    cands = [b for b in first if b.y0 <= 0.6 * height_limit and len(b.text) >= 6 and not section_heading(b)]
    title = None
    basis = ""
    key_meta = norm_key(meta_title or "")
    if len(key_meta) >= 12:
        for b in cands[:12]:
            kb = norm_key(b.text)
            if kb and (kb in key_meta or key_meta in kb) and min(len(kb), len(key_meta)) >= 0.7 * max(len(kb), len(key_meta)):
                title = [b]
                basis = "matches the title in the PDF metadata"
                break
    if title is None and cands:
        top = max(b.size for b in cands[:15])
        if top >= 1.2 * S:
            start = next(b for b in cands[:15] if b.size >= 0.93 * top)
            title = [start]
            idx = first.index(start)
            for b in first[idx + 1: idx + 4]:
                if b.size >= 0.93 * top and b.y0 - title[-1].y1 <= 1.5 * top:
                    title.append(b)
                else:
                    break
            basis = "largest type on the first page, %.1f pt against a body size of %.1f pt" % (top, S)
    if title is None:
        return
    for b in title:
        b.role = "title"
        b.basis = basis
    # a citation line or the name of a journal over the title: front matter, not the first paragraph of the text
    for b in first[:first.index(title[0])]:
        if len(b.lines) <= 4 and b.y1 <= title[0].y0 + 1.0 and not section_heading(b):
            b.role = "front_matter"
            b.basis = "stands over the title on the first page"
    idx = first.index(title[-1])
    why = {"affiliation": "between title and abstract, names an institution or an address",
           "authors": "between title and abstract, made of personal names",
           "front_matter": "between title and abstract"}
    front = []
    # a grid of eight authors is two dozen blocks: a name, an institution and an address each
    for b in first[idx + 1: idx + 60]:
        text = b.text.strip()
        if ABSTRACT_START.match(text) or KEYWORDS_START.match(text):
            break
        head = heading_info(b, S, b.col_x1 - b.col_x0)
        if head and (head[1] != "" or norm_key(head[2]) in KNOWN):
            break       # a numbered or well-known heading ends the front matter; bold author names do not
        if count_words(text) > 70 or (len(b.lines) >= 4 and ends_sentence(text) and not AFFIL_HINT.search(text)):
            break
        front.append(b)
    # Names are set in larger type than the lines under them. A line of capitalized words in the smaller
    # type of the affiliations, such as a city, is part of the address and not a second row of names
    name_size = max([l.size for b in front for l in b.lines if _front_line_kind(_spaced(l)) == "authors"] or [0.0])
    seen_names = False
    cell = None             # the cell of an author grid whose name line has been read
    for b in front:
        kinds = []
        for l in b.lines:
            kind = _front_line_kind(_spaced(l))
            if l.cell and l.leaf == cell:
                kind = "affiliation"    # in a cell of a grid of authors the first line is the name, the rest its address
            elif kind != "affiliation" and seen_names and l.size <= 0.93 * name_size:
                kind = "affiliation"    # "of China", "North City": the next line of an address
            cell = l.leaf if l.cell else None
            seen_names = seen_names or kind == "authors"
            kinds.append(kind)
        runs = [[kinds[0], [b.lines[0]]]]
        for kind, line in zip(kinds[1:], b.lines[1:]):
            if kind == runs[-1][0]:
                runs[-1][1].append(line)
            else:
                runs.append([kind, [line]])
        if len(runs) == 1:
            b.role = kinds[0]
            b.basis = why[kinds[0]]
            continue
        # author names and institutions share one block: one block per kind of line
        parts = []
        for kind, lines in runs:
            nb = Block(lines, b.page)
            nb.column = b.column
            nb.role = kind
            nb.basis = why[kind]
            parts.append(nb)
        pos = blocks.index(b)
        blocks[pos:pos + 1] = parts


def _spaced(line):
    """The words of a line with a blank between them, also where two Chinese words meet: \"蒋力维 王 安\" is
    three pieces of a row of names, which the text of the line joins to one."""
    return " ".join(w.markup if w.markup is not None else w.text for w in line.words)


def _front_line_kind(text):
    if AFFIL_HINT.search(text) or POSTCODE.search(text):
        return "affiliation"
    tokens = re.sub(r"\^\{[^}]*\}|[\d*,\u2217\u2020\u2021\u00a7\u00b6^{}&]|\band\b", " ", text).split()
    names = sum(1 for t in tokens if NAME_TOKEN.match(t))
    if tokens and cjk_ratio("".join(tokens)) > 0.5:
        # Chinese names are two to four characters, set apart by blanks or commas; a name of two characters
        # may be set with a blank inside it. A date of receipt or a note in a sentence is no row of names.
        # 化工学报 sets the names with full-width commas and no blank: "宁文婧，陈黎，陶文铨"
        plain = [t.strip("\u00b7()\uff08\uff09") for t in re.split(r"[\s\uff0c\u3001,;\uff1b]+", " ".join(tokens))]
        plain = [t for t in plain if t]
        if plain and len(plain) <= 30 and all(len(t) <= 4 and cjk_count(t) == len(t) for t in plain if cjk_count(t)):
            return "authors"
        return "front_matter"
    if tokens and names >= 0.6 * len(tokens) and len(tokens) <= 60:
        return "authors"
    return "front_matter"


def _cjk_names(part):
    """The names in a piece of an author line set in Chinese, each with the piece that carries its marks:
    [(name, marked text)]. "邱发强^{1} 舒 迪^{1} 祁 欣^{1*}" holds three names: a name of two characters is often
    set with a blank inside it, so two single characters in a row are one name."""
    out = []
    hold = None
    for tok in part.split():
        bare = re.sub(r"[\d%s]+" % re.escape(_MARK_SIGNS), "", _RAISED.sub("", tok)).strip(" .,;\uff0c\u3001")
        if not bare:
            if hold is not None:
                hold = (hold[0], hold[1] + tok)
            elif out:
                out[-1] = (out[-1][0], out[-1][1] + tok)
            continue
        if hold is not None:
            out.append((hold[0] + bare, hold[1] + tok))
            hold = None
        elif len(bare) == 1 and cjk_count(bare) == 1 and tok == bare:
            hold = (bare, tok)
        else:
            out.append((bare, tok))
    if hold is not None:
        out.append(hold)
    return [(name, marked) for name, marked in out
            if 2 <= len(name) <= 5 and cjk_count(name.replace("\u00b7", "")) == len(name.replace("\u00b7", ""))]


_AUTHOR_SPLIT = re.compile(r",|;|\band\b|&|\u00b7|\uff0c|\u3001")
_OCR_MARK = re.compile(r"[{}|\[\]<>=~^_!?\"]+$")


def _name_word(w, marked=True):
    """A word of an author line as it is split into names. A dagger or another sign after a name is read by
    OCR as a brace, a bar or a bracket, and the comma after it is lost: "Sherjil Ozair} Aaron Courville".
    Such a sign at the end of a word that was read by OCR ends the name, as the comma did."""
    text = w.markup if marked and w.markup is not None else w.text
    if w.conf >= 0 and _OCR_MARK.search(text):
        return _OCR_MARK.sub(",", text)
    return text
_MARK_SIGNS = "*\u2217\u2020\u2021\u00a7\u00b6#"
_RAISED = re.compile(r"\^\{([^}]*)\}")


def marks_of(text):
    """The marks that tie a name to an affiliation or a footnote, from the marked text of the name:
    "Ada Smith^{1,2∗}" gives ["1", "2", "*"]. The two asterisks of mathematics and of text are one mark."""
    out = []
    raised = "".join(_RAISED.findall(text))
    rest = _RAISED.sub(" ", text)
    for piece in re.findall(r"\d{1,2}|[a-z](?![a-z])|[%s]" % re.escape(_MARK_SIGNS), raised) + \
            re.findall(r"[%s]" % re.escape(_MARK_SIGNS), rest) + re.findall(r"(?<=[^\W\d_])\d{1,2}(?:,\d{1,2})*\b", rest):
        for mark in piece.split(","):
            mark = "*" if mark == "\u2217" else mark
            if mark and mark not in out:
                out.append(mark)
    return out


def author_details(blocks):
    """The authors with what stands beside each name: [{"name", "marks", "block", "leaf"}], in reading order.

    marks are the raised numbers and signs after the name; leaf is (page, leaf of the layout) in which the
    name stands: in an author grid that is its cell, where its address stands under it.
    """
    out = []
    seen = set()
    for b in blocks:
        for line in b.lines:
            groups = [[line.words[0]]]
            gaps = sorted(c.x0 - p.x1 for p, c in zip(line.words, line.words[1:]))
            if gaps:
                normal = gaps[len(gaps) // 4]
                wide = max(2.2 * normal, 0.55 * line.size)
                for p, c in zip(line.words, line.words[1:]):
                    if c.x0 - p.x1 >= wide and gaps[-1] >= 1.8 * max(normal, 0.1):
                        groups.append([c])
                    else:
                        groups[-1].append(c)
            for group in groups:
                seg = " ".join(_name_word(w) for w in group)
                # a comma between two raised marks does not end a name: "Smith^{1,2}"
                seg = _RAISED.sub(lambda m: "^{%s}" % m.group(1).replace(",", "\u0001"), seg)
                for part in _AUTHOR_SPLIT.split(seg):
                    part = part.replace("\u0001", ",")
                    if cjk_ratio(_RAISED.sub("", part)) > 0.5:
                        for name, marked in _cjk_names(part):
                            if name not in seen:
                                seen.add(name)
                                out.append({"name": name, "marks": marks_of(marked), "block": b,
                                            "leaf": (b.page, line.leaf)})
                        continue
                    name = re.sub(r"[\d%s]+" % re.escape(_MARK_SIGNS), " ", _RAISED.sub(" ", part)).strip(" .")
                    name = " ".join(name.split())
                    if not name or name in seen:
                        continue
                    toks = name.split()
                    if (cjk_ratio(name) > 0.5 and 2 <= len(name) <= 6) or (
                            2 <= len(toks) <= 5 and all(NAME_TOKEN.match(t) or len(t) <= 3 for t in toks)):
                        seen.add(name)
                        out.append({"name": name, "marks": marks_of(part), "block": b, "leaf": (b.page, line.leaf)})
    return out


def split_authors(blocks):
    """Author names from the author blocks; a best-effort reading of the name list."""
    names = []
    for b in blocks:
        for line in b.lines:
            # names set side by side without commas are separated by wider gaps than words
            groups = [[line.words[0]]]
            gaps = sorted(c.x0 - p.x1 for p, c in zip(line.words, line.words[1:]))
            if gaps:
                normal = gaps[len(gaps) // 4]
                wide = max(2.2 * normal, 0.55 * line.size)
                for p, c in zip(line.words, line.words[1:]):
                    if c.x0 - p.x1 >= wide and gaps[-1] >= 1.8 * max(normal, 0.1):
                        groups.append([c])
                    else:
                        groups[-1].append(c)
            for group in groups:
                seg = " ".join(_name_word(w, marked=False) for w in group)
                seg = re.sub(r"\^\{[^}]*\}", " ", seg)
                for part in re.split(r",|;|\band\b|&|\u00b7|\uff0c|\u3001", seg):
                    if cjk_ratio(part) > 0.5:
                        names.extend(name for name, _marked in _cjk_names(part))
                        continue
                    name = re.sub(r"[\d*\u2217\u2020\u2021\u00a7\u00b6#]+", " ", part).strip(" .")
                    name = " ".join(name.split())
                    if not name:
                        continue
                    toks = name.split()
                    if cjk_ratio(name) > 0.5 and 2 <= len(name) <= 6:
                        names.append(name)
                    elif 2 <= len(toks) <= 5 and all(NAME_TOKEN.match(t) or len(t) <= 3 for t in toks):
                        names.append(name)
    out = []
    for n in names:
        if n not in out:
            out.append(n)
    return out


def _english_front(blocks, i):
    """Mark the title, names and addresses in English that stand over the English abstract of a paper in Chinese.

    blocks[i] is that abstract or its heading. The blocks directly before it on the same page that are written
    in Latin letters are its front matter: the first of them is the title in English. None of them is a
    section of the paper or an entry of its reference list."""
    run = []
    for b in reversed(blocks[max(0, i - 6):i]):
        if b.ref is not None or b.page != blocks[i].page or cjk_ratio(b.text) > 0.2 or len(b.lines) > 6:
            break
        if b.role not in ("paragraph", "heading", "reference", "list_item", "front_matter", "authors", "affiliation"):
            break
        if b.role == "front_matter" and b.basis.startswith("starts with the label"):
            break       # "DOI 10.16383/..." under the Chinese keywords: the line before the English title
        run.append(b)
    run.reverse()
    # an entry of the reference list in English ends with a year and a full stop; the title has neither a
    # number in brackets before it ("[8]", "［8］") nor a full stop after it, and it does not break off in the
    # middle of a word or start in lower case, as the rest of an entry that runs on into the next column does
    while run and (re.match(r"^[\[\uff3b]?\d{1,3}[\]\uff3d.]", run[0].text.strip()) or ends_sentence(run[0].text)
                   or run[0].text.rstrip().endswith("-") or run[0].text.strip()[:1].islower()):
        run.pop(0)
    for k, b in enumerate(run):
        b.role = "front_matter"
        if k == 0:
            b.flags["translated_title"] = True
            b.basis = "the title in English, over the abstract in English"
        else:
            b.basis = "between the title in English and the abstract in English"
        for key in ("level", "number", "title"):
            b.flags.pop(key, None)


def classify_blocks(blocks, P, rules_by_page, page_heights):
    """Set roles for the blocks of the whole document, in reading order."""
    S = P.S
    in_refs = False
    abstract_open = False
    abstract_chars = 0
    abstract_page = 0
    seen_heading = False        # a numbered or well-known body heading has been passed
    last_top = 0                # number of the last top-level heading
    # A paper written in Chinese often carries its title, authors, abstract and keywords a second time in
    # English, after the Chinese ones or at the end of the paper
    sample = "".join(b.text for b in blocks[:60] if b.ref is None)[:4000]
    zh_doc = cjk_ratio(sample) > 0.3
    for i, b in enumerate(blocks):
        if b.ref is not None or b.role != "paragraph":
            if b.role in ("title", "authors", "affiliation", "front_matter"):
                abstract_open = False
            continue
        text = b.text.strip()
        col_width = max(1.0, b.col_x1 - b.col_x0)
        H = page_heights.get(b.page, 792.0)

        cap = caption_info(b, S)
        if cap:
            b.role = cap[0] + "_caption"
            b.flags["label"] = cap[1]
            b.basis = cap[2]
            continue

        if EDITOR_NOTE.match(text) and len(text) <= 60:
            b.role = "front_matter"
            b.basis = "note of the editorial office"
            in_refs = False
            abstract_open = False
            continue
        m = FRONT_LABEL.match(text)
        if m and len(text) < 400 and (not seen_heading or abstract_open):
            b.role = "front_matter"
            b.basis = "starts with the label '%s'" % m.group(1)
            abstract_open = False
            continue

        m = KEYWORDS_START.match(text)
        if m and len(text) < 600:
            b.role = "keywords"
            b.basis = "starts with '%s'" % m.group(1)
            abstract_open = False
            # a journal that prints no label for its abstract sets it directly over the keywords
            before = blocks[i - 1] if i else None
            if not seen_heading and before is not None and before.ref is None and before.page == b.page \
                    and before.role == "paragraph" and len(before.text) >= 120 \
                    and not any(o.role == "abstract" for o in blocks[:i]):
                before.role = "abstract"
                before.basis = "the paragraph over the keywords; the paper prints no label for its abstract"
            # "KEYWORDS" alone on its line, as a heading: the list is the block under it
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            if len(text) - m.end() < 3 and nxt is not None and nxt.ref is None and nxt.role == "paragraph" \
                    and nxt.page == b.page and 0 <= nxt.y0 - b.y1 <= 2.0 * S and len(nxt.text) < 600 \
                    and not heading_info(nxt, S, col_width) and not caption_info(nxt, S):
                nxt.role = "keywords"
                nxt.basis = "the block under the label '%s'" % m.group(1)
            continue

        m = ABSTRACT_START.match(text)
        # the abstract in English of a paper in Chinese may stand after the text, with its own title over it
        english = bool(m) and zh_doc and m.group(1).lower() in ("abstract", "summary") \
            and cjk_ratio(text) < 0.1 and len(text) - m.end() >= 150
        if m and (not seen_heading or english):
            rest = text[m.end():]
            if len(rest) >= 40:
                b.role = "abstract"
                b.basis = "starts with the label '%s'" % m.group(1)
                b.flags["label_len"] = m.end()
                abstract_open = True
                abstract_chars = len(rest)
                abstract_page = b.page
                if english:
                    in_refs = False
                    _english_front(blocks, i)
                continue

        head = heading_info(b, S, col_width)
        if head and in_refs and H_NUM.match(text) and not b.bold:
            # inside the reference list "12. Smith ..." is an entry. A heading goes on with the section
            # numbers of the paper: "10 APPENDIX" after section 9 ends the list
            goes_on = (head[0] == 1 and head[1].isdigit() and last_top and int(head[1]) == last_top + 1
                       and (norm_key(head[2]) in KNOWN or _caps_ratio(head[2]) >= 0.75))
            if not goes_on:
                head = None
        if head and "a short line set apart" in head[3] and head[0] == 1 and str(head[1]).isdigit() \
                and int(head[1]) != last_top + 1 and (last_top or int(head[1]) > 1):
            head = None     # without bold or larger type a numbered line is a heading only as the next section
        if head and "a short line set apart" in head[3] and head[0] == 1 and str(head[1]).isdigit() \
                and _in_numbered_run(blocks, i, S):
            head = None     # numbered lines that follow each other directly are the items of a list
        if head:
            level, number, title, why = head
            if level == 1 and str(number).isdigit():
                last_top = int(number)
            key = norm_key(title)
            if key in ("abstract", "summary", "摘要") and (not seen_heading or (zh_doc and key != "摘要")):
                b.role = "heading"
                b.flags.update({"level": 1, "number": "", "title": title, "front": True})
                b.basis = why
                abstract_open = True
                abstract_chars = 0
                abstract_page = b.page
                if seen_heading:
                    in_refs = False
                    _english_front(blocks, i)
                continue
            b.role = "heading"
            b.flags.update({"level": level, "number": number, "title": title})
            b.basis = why
            if number != "" or key in KNOWN:
                seen_heading = True
            abstract_open = False
            in_refs = norm_key(title) in REF_TITLES
            continue

        prev = blocks[i - 1] if i else None
        # a footnote at the foot of the column under the abstract is no part of the abstract
        note = abstract_open and b.size <= 0.93 * S and b.y0 >= 0.55 * H and (
            FOOT_MARK.match(b.markup or text) is not None
            or _short_rule_above(b, rules_by_page.get(b.page, ()), col_width)
            or (prev is not None and prev.role == "footnote" and prev.page == b.page and abs(prev.x0 - b.x0) < 3 * S))
        if abstract_open and not note:
            abstract_chars += len(text)
            if abstract_chars > 4500 or b.page > abstract_page + 1:
                abstract_open = False       # an abstract does not run on for pages: the heading after it was missed
            else:
                b.role = "abstract"
                b.basis = "follows the abstract heading"
                continue

        if in_refs and b.size >= 0.62 * S:      # a reference list may be set two sizes under the text
            if _by_a_figure(b, blocks, S):
                b.basis = "beside a figure inside the reference list: the label of a panel or a line of its caption"
                continue
            b.role = "reference"
            b.basis = "inside the reference list"
            continue

        # before the equations: a short footnote that holds a formula is set apart like one
        small = b.size <= 0.93 * S
        # the type size of a page read by OCR is an estimate that scatters by a tenth, so footnote type and
        # text type come out alike there: under a short rule at the foot of the column, or after a footnote,
        # a block of text size is a footnote too. A mark alone does not make it one
        guessed = not small and b.size <= 1.02 * S and bool(b.lines and b.lines[0].words
                                                            and b.lines[0].words[0].conf >= 0)
        if (small or guessed) and b.y0 >= 0.55 * H:
            mark = FOOT_MARK.match(b.markup or text)
            if mark and mark.group(0).endswith(".") and not _at_foot(blocks, i, S):
                mark = None     # "3. ..." in small type is a footnote only at the very foot of its column
            if mark and mark.group(0)[:1].isdigit() and not _begins_with_a_word((b.markup or text)[mark.end():]):
                mark = None     # a number after the number: labels of an axis, not the text of a note
            rule_above = _short_rule_above(b, rules_by_page.get(b.page, ()), col_width)
            if rule_above and not mark and not _begins_with_a_word(b.markup or text):
                rule_above = False      # numbers under a short rule: the axis of a plot and its labels
            if rule_above and not mark and all(formula_line(l) for l in b.lines) and tail_number(b.lines[-1]):
                rule_above = False      # the short rule is the bar of a fraction over a numbered formula (hgxb-44591)
            follows = prev is not None and prev.role == "footnote" and prev.page == b.page and abs(prev.x0 - b.x0) < 3 * S
            if (mark and small) or rule_above or follows:
                b.role = "footnote"
                why = "%.1f pt type at the foot of the column" % b.size
                if mark:
                    why += ", starts with the mark '%s'" % mark.group(0).strip()
                if rule_above:
                    why += ", under a short rule"
                b.basis = why
                if mark:
                    b.flags["mark"] = re.sub(r"[\^{}]", "", mark.group(0)).strip().rstrip(".")
                continue

        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        below = (nxt is not None and nxt.ref is None and nxt.page == b.page and len(nxt.lines) == 1
                 and EQNUM_RE.match(nxt.text.strip()) is not None
                 and (-0.5 * S <= nxt.y0 - b.y1 <= 1.5 * S or beside_number(b, nxt)))
        eq = equation_info(b, P, below)
        if eq and eq[0] is None and prev is not None and prev.page == b.page \
                and prev.role in ("paragraph", "list_item", "abstract") and not ends_sentence(prev.text) \
                and -0.5 * S <= b.y0 - prev.y1 <= 0.6 * S:
            first = b.lines[0].words[0]
            word = first.text.rstrip(",.;:").lower()
            if not first.math and first.markup is None and _PROSE.match(first.text) \
                    and word not in _FUNCTIONS and word not in _LINKS:
                eq = None       # the sentence of the block above goes on here; its last line is short
        if eq:
            b.role = "equation"
            b.flags["number"] = eq[0]
            b.flags["body"] = eq[1]
            b.basis = eq[2]
            continue

        # a listing is set in typewriter type from its first line on. A sentence or a list item that quotes an
        # example in that type ("• 80% of the time: ..., e.g., my dog is hairy → my dog is [MASK]") begins in
        # the type of the text and stays what it is
        if len(b.lines) >= 2 and b.lines[0].mono and sum(1 for l in b.lines if l.mono) >= 0.6 * len(b.lines) \
                and not MARKER_RE.match(text):
            b.role = "code"
            b.basis = "monospaced font"
            continue

        if MARKER_RE.match(text) and not re.match(r"^\[\d+\]", text):
            b.role = "list_item"
            b.basis = "starts with a list marker"
            continue

        before = prev.text if prev is not None and prev.ref is None and prev.role in ("paragraph", "list_item") else ""
        if numbered_item(text, before):
            b.role = "list_item"
            b.basis = "starts with the number of a list item, '%s'" % text.split(None, 1)[0]
            continue

        b.basis = "running text"

    # appendix headings written "A Additional Details" and "A.2 Procedure" (no dot after the letter):
    # accepted only when the letters run on (A and B both occur), because "A Simple Baseline" is a title too
    lettered = {}
    for b in blocks:
        if b.role == "heading" and not b.flags.get("number"):
            t = b.flags.get("title", "")
            m = re.match(r"^([A-Z])\s+([A-Z][A-Za-z].*)$", t)
            if m:
                lettered.setdefault(m.group(1), []).append((b, m))
            m2 = re.match(r"^([A-Z]\.\d+(?:\.\d+)*)\.?\s+(\S.*)$", t)
            if m2:
                b.flags.update({"number": m2.group(1), "title": m2.group(2).strip(),
                                "level": m2.group(1).count(".") + 1})
                b.basis = "appendix numbering '%s', bold" % m2.group(1)
    if "A" in lettered and "B" in lettered:
        for letter, items in lettered.items():
            for b, m in items:
                b.flags.update({"number": letter, "title": m.group(2).strip(), "level": 1})
                b.basis = "appendix letter '%s' in a run of lettered headings, bold" % letter

    # letter headings are subsections only where the main sections use Roman numerals;
    # in a document numbered 1, 2, 3 the letters A, B, C are appendices at the top level
    heads = [b for b in blocks if b.role == "heading"]
    roman_style = any(re.match(r"^(II|III|IV|VI|VII|VIII|IX)$", str(b.flags.get("number", ""))) for b in heads)
    if not roman_style:
        for b in heads:
            if re.match(r"^[A-Z]$", str(b.flags.get("number", ""))) and b.flags.get("level") == 2:
                b.flags["level"] = 1
                b.basis += "; top level because the main sections are not numbered with Roman numerals"

    # level of unnumbered bold headings: one below the numbered heading they follow, unless they are set in
    # the type of the top level and no deeper level is ("Broader Impact" in the 12 pt of the numbered
    # sections, whose subsections are set in 10 pt): sections without a number at the end of a paper are
    # common. Deeper down a bold line in the type of the subsections is more often the title of a paragraph
    # under one of them, so the rule stays. In a document without numbered headings, larger type means a
    # higher level
    any_numbered = any(b.role == "heading" and b.flags.get("number") for b in blocks)
    sizes = sorted({round(b.size, 1) for b in blocks if b.role == "heading" and b.flags.get("level") == 0},
                   reverse=True)
    seen = {}
    for b in blocks:
        if b.role == "heading" and b.flags.get("number") and b.flags.get("level"):
            seen.setdefault(b.flags["level"], []).append(round(b.size, 1))
    level_size = {lv: max(sorted(set(v)), key=v.count) for lv, v in seen.items()}
    top = level_size.get(1)
    deeper = [s for lv, s in level_size.items() if lv > 1]
    top_alone = top is not None and bool(deeper) and all(s <= top - 0.5 for s in deeper)

    last_numbered = 0
    for b in blocks:
        if b.role != "heading":
            continue
        if b.flags.get("level") == 0:
            if any_numbered:
                level = min(4, last_numbered + 1) if last_numbered else 1
                if level > 1 and top_alone and abs(b.size - top) <= 0.3:
                    level = 1
                    b.basis += "; the type size of the headings of level 1, which no deeper level has"
                b.flags["level"] = level
            else:
                b.flags["level"] = min(4, 1 + sizes.index(round(b.size, 1)))
        elif b.flags.get("number"):
            last_numbered = b.flags["level"]
        elif not b.flags.get("front"):
            last_numbered = 0       # an unnumbered top heading such as References starts a new context


def _at_foot(blocks, i, S):
    """True when nothing in the type of the body stands under block i in its column of the page."""
    b = blocks[i]
    for o in blocks:
        if o is b or o.ref is not None or o.page != b.page or o.size <= 0.93 * S:
            continue
        if o.y0 >= b.y1 - 1.0 and min(o.x1, b.x1) - max(o.x0, b.x0) > 0:
            return False
    return True


def _in_numbered_run(blocks, i, S):
    """True when the block before or after block i is a numbered line with the next or the previous
    number, set directly against it: "1. ...", "2. ...", "3. ..." are a list. A heading is followed by text."""
    b = blocks[i]
    m = H_NUM.match(b.text.strip())
    if not m or not m.group(1).isdigit():
        return False
    n = int(m.group(1))
    for j, want in ((i - 1, n - 1), (i + 1, n + 1)):
        if not 0 <= j < len(blocks):
            continue
        o = blocks[j]
        if o.ref is not None or o.page != b.page or o.bold or o.size >= 1.08 * S:
            continue
        mo = H_NUM.match(o.text.strip())
        if not mo or mo.group(1) != str(want):
            continue
        gap = (b.y0 - o.y1) if j < i else (o.y0 - b.y1)
        if -0.5 * S <= gap <= 1.2 * S and abs(o.x0 - b.x0) <= 0.5 * S:
            return True
    return False


def _short_rule_above(block, rules, col_width):
    for r in rules:
        if r.orient != "h":
            continue
        if 12.0 <= r.length <= 0.5 * col_width and 0 <= block.y0 - r.y0 <= 14.0 and abs(r.x0 - block.x0) <= 12.0:
            return True
    return False


def run_in_heading(block):
    """Bold words that open a paragraph as an inline heading.

    They end with a period or a colon ("Plain Network. Our plain baselines ..."), or a gap of about one em
    follows them where the words around stand a word space apart: the \\paragraph of LaTeX, "Progressive
    compression    Our lossy codelength ...". Bold words that go on at a word space are part of the sentence."""
    if not block.lines or block.role != "paragraph":
        return None
    words = block.lines[0].words
    k = 0
    while k < len(words) and words[k].bold:
        k += 1
    total = sum(len(l.words) for l in block.lines)
    if not (1 <= k <= 8 and k < total):
        return None
    title = " ".join(w.text for w in words[:k])
    if words[k - 1].text[-1:] in ".:：":
        title = title.rstrip(".:：")
    elif k < len(words):
        gap = words[k].x0 - words[k - 1].x1
        around = [b.x0 - a.x1 for a, b in zip(words[:k], words[1:k])] + \
                 [b.x0 - a.x1 for a, b in zip(words[k:k + 5], words[k + 1:k + 6])]
        if gap < 0.85 * block.size or gap < 1.5 * max(around or [0.0]):
            return None
    else:
        return None
    if len(title) >= 3 and any(c.isalpha() for c in title):
        return title
    return None


RUN_IN_NUMBER = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){1,4})\.?\s+([A-Z\u4e00-\u9fff][^.:\n]{1,90}?)[.:](?:\s|$)")


def numbered_run_in(block, known_numbers):
    """(number, title, basis) when a paragraph opens with a numbered heading run into its first line,
    as "3.2.1 Relation with SGCN. In [40], the authors ..." of an ACM paper.

    The number must go on from a section that is there ("3.2" for "3.2.1"), and the words of the
    heading are set in italic or bold type, or the heading is short.
    """
    if not block.lines or block.role not in ("paragraph", "list_item"):
        return None
    m = RUN_IN_NUMBER.match(block.text)
    if not m:
        return None
    number, title = m.group(1), m.group(2).strip()
    if number.rsplit(".", 1)[0] not in known_numbers or number in known_numbers:
        return None
    n = len((number + " " + title).split())
    words = [w for l in block.lines[:2] for w in l.words][1:n]
    bold = sum(1 for w in words if w.bold)
    italic = sum(1 for w in words if w.italic)
    marked = words and max(bold, italic) >= 0.8 * len(words)
    if not marked and count_words(title) > 8:
        return None
    how = "bold" if marked and bold >= italic else "italic" if marked else "a short title before the first period"
    return number, title, "numbered heading run into the first line of its paragraph, %s" % how


_ENTRY_START = re.compile(r"^[\[\uff3b\(\uff08]?\d{1,3}[\]\uff3d\)\uff09.]")


def _by_a_figure(b, blocks, S):
    """True for a short block of the reference list that starts with no marker of an entry and stands directly
    under a figure of its page, or under the last line of a caption, inside its width: the label of a panel,
    "(a) α=1/3", or the line "α = 1/3 and α = 1/2" that ends a caption. A figure set in the column beside the
    list (北京化工大学学报, buct-16450, page 5) put both into the list as entries."""
    if len(b.lines) > 2 or _ENTRY_START.match(b.text.strip()):
        return False
    for o in blocks:
        if o is b or o.page != b.page:
            continue
        figure = o.role == "figure" or (o.ref is not None and o.ref[0] == "figure")
        caption = o.role in ("figure_caption", "table_caption")
        if not (figure or caption) or min(b.x1, o.x1) - max(b.x0, o.x0) < 0.5 * (b.x1 - b.x0):
            continue
        gap = b.y0 - o.y1
        if (figure and -0.5 * S <= gap <= 2.5 * S) or (caption and -1.5 * S <= gap <= 0.6 * S):
            return True
    return False


def split_references(blocks):
    """Entries of the reference list, from the reference blocks in reading order.

    A new entry starts at a numeric marker, or, without markers, at each block.
    Returns a list of dicts: label, text, blocks (ids), page, bbox, year, doi, arxiv.
    """
    entries = []
    # How the list marks its entries: a number in brackets, in parentheses, with a period or with nothing
    # after it ("12 Qiao J F, ..."), or a key of letters and digits in brackets as the alpha style of BibTeX
    # writes it ("[BCV13]", "[VLL+10]"; "[Online]", without a digit, is no key). One list uses one of them:
    # the one whose numbers run on from line to line. Inside the list a line starts an entry only when its
    # number goes on from the entry before: "327. (in Chinese)", the end of a page range that was broken at
    # the line end, starts nothing in a list numbered [1], [2], [3]
    # Chinese journals write the brackets full width: "［1］ MAO X R. ..."
    styles = (("bracket", re.compile(r"^[\[\uff3b]\s*(\d{1,3})\s*[\]\uff3d]\s*"), 2),
              ("paren", re.compile(r"^[\(\uff08](\d{1,3})[\)\uff09]\s*"), 2),
              ("dot", re.compile(r"^(\d{1,3})\.(?=\s)\s*"), 2),
              ("key", re.compile(r"^\[(?=[^\]]*\d)([A-Za-z][A-Za-z0-9+*\-]{1,14})\]\s*"), 2),
              ("bare", re.compile(r"^(\d{1,3})\s+(?=[A-Z\u4e00-\u9fff])"), 4))
    best = None
    for name, pattern, need in styles:
        run = 0
        last = None
        for b in blocks:
            for l in b.lines:
                m = pattern.match(l.text.strip())
                if not m:
                    continue
                if name == "key":
                    run += 1
                    continue
                n = int(m.group(1))
                if last is None or 1 <= n - last <= 3:
                    run += 1
                    last = n
        if run >= need and (best is None or run > best[0]):
            best = (run, name, pattern)
    use_markers = best is not None
    marker = best[2] if best else styles[0][1]
    numbered = bool(best) and best[1] != "key"
    state = {"last": None}

    def starts_entry(line):
        m = marker.match(line.text.strip())
        if not m:
            return False
        if numbered:
            n = int(m.group(1))
            if state["last"] is not None and not 1 <= n - state["last"] <= 3:
                return False
            state["last"] = n
        return True

    last_block = None
    # a list without markers: how its entries end, and where they begin in each column
    closed = sum(1 for b in blocks if ends_sentence(b.text))
    ends_closed = len(blocks) >= 4 and closed >= 0.8 * len(blocks)
    starts_at = {}
    for b in blocks:
        key = (b.page, b.column)
        starts_at[key] = min(starts_at.get(key, b.lines[0].x0), b.lines[0].x0)
    for b in blocks:
        lines = b.lines
        starts = [0]
        if use_markers:
            starts = [k for k, l in enumerate(lines) if starts_entry(l)]
            if not starts or starts[0] != 0:
                if entries and entries[-1]["page_index"] <= b.page:
                    # the block continues the previous entry (next column or page)
                    head = lines[: starts[0]] if starts else lines
                    _extend_entry(entries[-1], head, b)
                    if not starts:
                        continue
                else:
                    starts = [0] + starts
        elif entries and last_block is not None and (b.page != last_block.page or b.column != last_block.column) \
                and ends_closed and not ends_sentence(entries[-1]["text"]) and b.page - last_block.page <= 1 \
                and (b.text[:1].islower() or b.text[:1].isdigit()
                     or lines[0].x0 - starts_at[(b.page, b.column)] >= 0.8 * lines[0].size):
            # A list without markers whose entries end with a full stop: an entry that breaks off at the foot of
            # a column or page without one goes on at the head of the next ("... analysis platform" / "for
            # natural language ..."). What goes on begins in lower case, or indented like a second line
            _extend_entry(entries[-1], lines, b)
            last_block = b
            continue
        last_block = b
        for n, k in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(lines)
            chunk = lines[k:end]
            if not chunk:
                continue
            entry = {"label": None, "lines": [], "blocks": [], "page_index": b.page,
                     "bbox": None, "text": ""}
            _extend_entry(entry, chunk, b)
            m = marker.match(entry["text"])
            if m:
                entry["label"] = next(g for g in m.groups() if g)
            entries.append(entry)
    for e in entries:
        text = e["text"]
        years = YEAR_RE.findall(text)
        e["year"] = years[-1] if years else None
        d = DOI_RE.search(text)
        e["doi"] = d.group(1).rstrip(".,;)") if d else None
        a = ARXIV_RE.search(text)
        e["arxiv"] = a.group(1) if a else None
    return entries, use_markers


def _extend_entry(entry, lines, block):
    from .textnorm import join_lines
    entry["lines"].extend(lines)
    entry["text"], _ = join_lines([l.text for l in entry["lines"]])
    if block.id not in entry["blocks"]:
        entry["blocks"].append(block.id)
    x0 = min(l.x0 for l in lines)
    y0 = min(l.y0 for l in lines)
    x1 = max(l.x1 for l in lines)
    y1 = max(l.y1 for l in lines)
    if entry["bbox"] is None or block.page != entry["page_index"]:
        if entry["bbox"] is None:
            entry["bbox"] = (x0, y0, x1, y1)
        entry.setdefault("more_boxes", []).append({"page_index": block.page, "bbox": (x0, y0, x1, y1)}) \
            if entry["bbox"] != (x0, y0, x1, y1) else None
    else:
        bx = entry["bbox"]
        entry["bbox"] = (min(bx[0], x0), min(bx[1], y0), max(bx[2], x1), max(bx[3], y1))
