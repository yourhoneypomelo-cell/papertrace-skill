"""The questions of a task, matched with the parse.

task.md of a case often ends in a list of questions ("What are the top-1 and top-5 errors of
ResNet-152 in Table 3?"). Each names what it is about: a table, a figure, a formula, a section,
a reference, or a word of the paper. This module finds the questions and looks up what they
name, so that the report of `run` shows the row, the formula or the caption beside the question,
with the id to quote and to cite, and so that a file with the questions is ready to be filled.

Nothing here answers a question. It shows where the paper speaks of what the question names;
reading that and writing the answer stays with the agent.
"""
from __future__ import annotations

import json
import math
import os
import re

from . import result as result_mod
from .textnorm import snippet, typed_key

FILE_NAME = "answers.json"
SHEET_BUDGET = 7000         # characters of the sheet inside the report of `run`; `questions` prints it whole

_ITEM = re.compile(
    r"^\s{0,8}(?:[(（]?(\d{1,3})\s*[.)、．）:：](?!\d)|[-*•·]\s|Q\s?(\d{1,3})\s*[.:：)]?\s|问题\s*(\d{1,3})\s*[.:：、]?)"
    r"\s*(\S.*?)\s*$",
    re.I)
_ASKS = re.compile(r"回答|问题|问答|answer|question", re.I)
_TICK = re.compile(r"`([^`\n]{1,40})`")
_QA_NAME = re.compile(r"answer|^qa$|q_?and_?a|question|问答|回答|答案|问题", re.I)
_Q_KEY = re.compile(r"question|^q$|问题|题目|query", re.I)
_A_KEY = re.compile(r"answer|^a$|回答|答案|response|解答", re.I)


def find_questions(task_text):
    """The questions a task asks: ([{"n", "text"}], the line that introduces them).

    A list counts when the line before it names a field in backticks or speaks of answering, or when
    at least half of its items hold a question mark. A task without such a list gives the sentences
    that end in a question mark."""
    lines = (task_text or "").replace("\r\n", "\n").split("\n")
    groups, cur, intro, last_text, blank = [], None, "", "", False
    for line in lines:
        m = _ITEM.match(line)
        if m and not line.lstrip().startswith("#"):
            if cur is None:
                cur = {"intro": last_text, "items": []}
                groups.append(cur)
            cur["items"].append(m.group(4))
            blank = False
        elif not line.strip():
            blank = True
        elif cur is not None and not blank and line[:1] in " \t":
            cur["items"][-1] += " " + line.strip()        # an item that goes on in the next line
        else:
            cur = None
            last_text = line.strip()
            blank = False
    picked = []
    for g in groups:
        asked = sum(1 for t in g["items"] if "?" in t or "\uff1f" in t)
        named = bool(_TICK.search(g["intro"])) and bool(_ASKS.search(g["intro"]))
        if named or asked * 2 >= len(g["items"]) and asked:
            picked.append(g)
    if picked:
        intro = picked[0]["intro"]
        texts = [t for g in picked for t in g["items"]]
    else:
        texts = []
        for line in lines:
            if line.lstrip().startswith("#") or _ITEM.match(line):
                continue
            for s in re.findall(r"[^.!?\u3002\uff01\uff1f\n]*[?\uff1f]", line):
                if len(s.strip()) > 8:
                    texts.append(s.strip())
    return [{"n": n, "text": " ".join(t.split())} for n, t in enumerate(texts, 1)], intro


def answer_field(result, intro):
    """The contract field the answers go to, or None: a field named in backticks in the line that
    introduces the questions, else the one field with a name such as answers or qa that is still empty."""
    rep = result.get("contract_report") or {}
    names = [f["field"] for f in rep.get("fields") or ()]
    pending = list(rep.get("needs_agent") or ())
    for word in _TICK.findall(intro or ""):
        if word in names:
            return word
    qa = [n for n in pending if _QA_NAME.search(n.split(".")[-1])]
    if len(qa) == 1:
        return qa[0]
    qa = [n for n in names if _QA_NAME.search(n.split(".")[-1])]
    return qa[0] if len(qa) == 1 else None


def item_keys(intro, field, spec=None):
    """The keys of one answer: (question key, answer key, evidence key, other keys the task names)."""
    words = []
    text = intro or ""
    if field and "`%s`" % field in text:
        text = text.split("`%s`" % field, 1)[1]
    words += _TICK.findall(text)
    if isinstance(spec, str):
        inner = re.search(r"\{([^{}]{3,200})\}", spec)
        if inner:
            words += [w.strip(" \"'`") for w in re.split(r"[,;\u3001\uff0c]", inner.group(1)) if w.strip()]
    elif isinstance(spec, dict):
        words += [str(k) for k in spec if isinstance(k, str)]
    q = a = e = None
    extra = []
    for w in words:
        if not re.match(r"^[\w\u4e00-\u9fff\-]{1,30}$", w) or w == field:
            continue
        if e is None and result_mod.meaning(w)[0] == "evidence":
            e = w
        elif q is None and _Q_KEY.search(w):
            q = w
        elif a is None and _A_KEY.search(w):
            a = w
        elif w not in extra and w not in (q, a, e):
            extra.append(w)
    if q is None or a is None:
        extra = []          # the names were not those of an answer: keep to the usual three
    return q or "question", a or "answer", e or "evidence", extra[:4]


# ---------------------------------------------------------------- what a question names

_NAMED = (
    ("table", re.compile(r"(?<![A-Za-z])(?:Tables?|Tab\.|表格|表)\s*([A-Z]?\d{1,3}[a-z]?)(?![\d.]*\d)", re.I), "Table %s"),
    ("figure", re.compile(r"(?<![A-Za-z])(?:Figures?|Fig\.|图)\s*([A-Z]?\d{1,3}[a-z]?)(?![\d.]*\d)", re.I), "Figure %s"),
    ("algorithm", re.compile(r"(?<![A-Za-z])(?:Algorithms?|Alg\.|算法)\s*(\d{1,3})(?!\d)", re.I), "Algorithm %s"),
    ("equation", re.compile(r"(?<![A-Za-z])(?:Equations?|Eqn?s?\.?|Formulas?|公式|方程|等式|式)\s*[(（]?\s*"
                            r"([A-Z]?\d{1,3}(?:\.\d+)?[a-z]?)\s*[)）]?", re.I), "eq %s"),
    ("section", re.compile(r"(?<![A-Za-z])(?:Sections?|Sec\.|§)\s*([A-Z]?\d{1,2}(?:\.\d+)*)"
                           r"|第\s*([A-Z]?\d{1,2}(?:\.\d+)*)\s*[节章]|(\d{1,2}(?:\.\d+)+)\s*[节章]"
                           r"|(?<![A-Za-z])(?:Appendix|附录)\s*([A-Z](?:\.\d+)*)(?![A-Za-z])", re.I), "section %s"),
    ("reference", re.compile(r"(?<![A-Za-z])(?:references?|refs?\.?|参考文献|文献|引文)\s*[\[［【]\s*"
                             r"([A-Za-z+]{0,8}\d{1,4}[a-z]?)\s*[\]］】]", re.I), "ref %s"),
    ("footnote", re.compile(r"(?<![A-Za-z])(?:footnotes?|脚注)\s*(\d{1,3})(?!\d)", re.I), "footnote %s"),
)
_STOP = set("""the and for with from that this what which when where does did are was were how many much paper
table figure fig algorithm equation formula section reference footnote page pages list give name names number
numbers numbered title titles caption full text original report reported state stated please answer question
value values respectively each all any its their there has have had not yes whether under below above between
into about used using use model models method methods result results one two three four five six first second
third array arrays string strings object objects list lists integer number boolean value values evidence item items
field fields key keys json null not_reported cannot_determine when where given gives none with without""".split())
# a word of a question that stands for something a paper writes in another way
_ALSO = {"url": ("http", "www."), "urls": ("http", "www."), "link": ("http", "www."), "links": ("http", "www."),
         "website": ("http", "www."), "repository": ("github", "http"), "email": ("@",), "e-mail": ("@",),
         "emails": ("@",), "doi": ("doi",), "funding": ("supported by", "grant", "funding"),
         "acknowledgments": ("acknowledg",), "acknowledgements": ("acknowledg",)}


def _loose(text):
    """A text as letters and digits alone, in lower case: what two spellings of one name share."""
    return re.sub(r"[^0-9a-z\u0370-\u03ff\u4e00-\u9fff]+", "", typed_key(text or "").lower())


def _by_id(doc, kind, ident):
    return next((it for it in doc.get(kind, ()) if it["id"] == ident), None)


def _tokens(question):
    """Words of a question that the paper may hold: Latin words, numbers, names with signs in them."""
    out = []
    for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9_{}.+\-/%]*[A-Za-z0-9}%]|[A-Za-z0-9]", question):
        t = t.strip(".-/")
        low = t.lower()
        if len(_loose(t)) < 3 and not re.match(r"^\d+(\.\d+)?$", t):
            continue
        if low in _STOP or low in _ALSO or t in out:
            continue
        out.append(t)
    for quoted in re.findall(r"[\"\u201c\u2018']([^\"\u201c\u201d\u2018\u2019']{3,60})[\"\u201d\u2019']", question):
        if quoted not in out:
            out.insert(0, quoted)
    return out


def _table_lines(t, question, named_numbers):
    """The head rows of a table and the rows that hold the most words of the question."""
    lines = ["%s = %s | page %s | %d rows x %d columns | caption: %s" % (
        t.get("label") or "table without a caption", t["id"], t["page"], t["n_rows"], t["n_cols"],
        snippet(t.get("caption") or "none found", 220))]
    rows = t.get("rows") or []
    head = int(t.get("header_rows") or 0)
    for r in range(min(head, 3)):
        lines.append("  r%d (head): %s" % (r + 1, " | ".join(c or "-" for c in rows[r])))
    tokens = [k for k in (_loose(x) for x in _tokens(question) if x not in named_numbers) if k]
    scored = []
    for r in range(head, len(rows)):
        cells = [_loose(c) for c in rows[r]]
        score = sum(2 if k in cells else 1 for k in tokens if any(k in c for c in cells))
        if score:
            scored.append((score, r))
    body = len(rows) - head
    if scored:
        best = max(s for s, _r in scored)
        show = [r for s, r in scored if s == best]
    else:
        show = []
    if not show or len(show) > 4:
        show = list(range(head, len(rows))) if body <= 8 else []
    # a row that only names the rows under it stands for them
    groups = {g["row"]: g for g in t.get("row_groups") or ()}
    for r in list(show):
        g = groups.get(r + 1)
        if g:
            show.extend(x - 1 for x in range(g["first_row"], g["last_row"] + 1) if x - 1 not in show)
    show.sort()
    for r in show[:10]:
        lines.append("  r%d%s: %s" % (r + 1, " (names the rows under it)" if (r + 1) in groups else "",
                                    " | ".join("c%d %s" % (c + 1, v or "-") for c, v in enumerate(rows[r]))))
    cells = []
    if show:
        r = next((x for x in show if (x + 1) not in groups), show[0])
        c = min(2, len(rows[r]))
        lines.append("  a cell is quoted as [[%s r%d c%d]] and cited as \"%s r%d c%d\": row, then column; the "
                     "caption is [[%s]]" % (t["id"], r + 1, c, t["id"], r + 1, c, t["id"]))
        strong = [x for s2, x in scored if s2 == max(v for v, _x in scored) and s2 >= 2] if scored else []
        if len(strong) == 1 and len(rows[strong[0]]) <= 8:
            cells = ["%s r%d c%d" % (t["id"], strong[0] + 1, k + 1) for k, v in enumerate(rows[strong[0]]) if v]
    if len(show) < body:
        lines.append("  every row: `pt.py table %s`" % t["id"])
    return lines, cells


def _section_lines(doc, s):
    kids = [k for k in (_by_id(doc, "sections", c) for c in s.get("children") or ()) if k]
    head = "section %s = %s \"%s\" | page %s" % (
        s.get("number") or "", s["id"], ("%s %s" % (s.get("number") or "", s.get("title") or "")).strip(), s["page"])
    if kids:
        return [head + " | its subsections: " + "; ".join(
            "%s %s (%s, page %s)" % (k.get("number") or "", k.get("title") or "", k["id"], k["page"]) for k in kids)]
    return [head + " | it has no numbered subsections; its text: `pt.py show %s`" % s["id"]]


def _search(doc, term):
    """Places where a word of the question stands: (number of hits, [(id, page, words around it)])."""
    want = typed_key(term).lower()
    whole = re.compile(r"(?<![^\W_])%s(?:e?s)?(?![^\W_])" % re.escape(want)) if want[-1:].isalnum() else None
    hits = []
    for b in doc.get("blocks", ()):
        if b.get("table_id") or b.get("role") == "table":
            continue                    # the cells of a table are looked at one by one below
        text = " ".join((b.get("text") or "").split())
        low = typed_key(text).lower()
        m = whole.search(low) if whole is not None else None
        at = m.start() if m else low.find(want)
        if at >= 0:
            a = max(0, at - 60)
            hits.append((0 if m else 1, b["order"], b["id"], b["page"],
                         ("..." if a else "") + text[a:at + 110] + ("..." if at + 110 < len(text) else "")))
    for t in doc.get("tables", ()):
        for c in t.get("cells", ()):
            if want in typed_key(c.get("text") or "").lower():
                hits.append((2, 10 ** 6, "%s r%d c%d" % (t["id"], c["row"], c["col"]), t["page"], c["text"]))
    for f in doc.get("figures", ()):
        inside = " | ".join([f.get("text_in_figure") or ""] + list(f.get("rotated_text") or ()))
        if want in typed_key(inside).lower():
            hits.append((3, 2 * 10 ** 6, f["id"], f["page"], "words inside %s" % (f.get("label") or f["id"])))
    hits.sort()
    return len(hits), [(h[2], h[3], h[4]) for h in hits[:3]]


# words a question in Chinese uses for what an English paper says: searched beside the Latin words of the question
_GLOSSARY = (
    ("数据集", ("dataset",)), ("实验", ("experiment",)), ("训练", ("training", "trained")), ("测试集", ("test set",)),
    ("验证集", ("validation",)), ("结论", ("conclusion",)), ("贡献", ("contribution",)), ("局限", ("limitation",)),
    ("未来工作", ("future work",)), ("代码", ("code",)), ("开源", ("open source", "github", "available at")),
    ("硬件", ("hardware", "GPU", "CPU")), ("显卡", ("GPU",)), ("学习率", ("learning rate",)),
    ("批大小", ("batch size", "mini-batch", "minibatch")), ("批量大小", ("batch size", "mini-batch", "minibatch")),
    ("优化器", ("optimizer", "SGD", "Adam")), ("损失函数", ("loss",)), ("评价指标", ("metric",)),
    ("基线", ("baseline",)), ("参数量", ("parameters", "params")), ("准确率", ("accuracy",)),
    ("错误率", ("error rate",)), ("资助", ("supported by", "grant", "funding")), ("基金", ("supported by", "grant")),
    ("超参数", ("hyperparameter", "hyper-parameter")), ("消融", ("ablation",)), ("迭代", ("iteration", "epoch")),
    ("复杂度", ("complexity",)), ("网址", ("http", "www")), ("链接", ("http", "www")), ("软件", ("software", "implementation")),
    ("框架", ("framework", "implementation")), ("激活函数", ("activation", "ReLU")), ("初始化", ("initializ",)),
    ("正则", ("regulariz", "dropout", "weight decay")), ("数据增强", ("augmentation",)),
)


def _around(block, term, width):
    text = " ".join((block.get("text") or "").split())
    at = typed_key(text).lower().find(typed_key(term).lower())
    a = max(0, at - width // 3)
    return ("..." if a else "") + text[a:a + width] + ("..." if a + width < len(text) else "")


def _rank(doc, strong, weak, places=None):
    """The three text blocks that hold the most words of a question: [(block, words it holds, its section)].
    A word of the question itself counts three times a word looked up for it, and a word that stands in few
    places counts more than one that stands everywhere. A word in the title of the section a block stands
    in counts one and a half: "the datasets of the experiments" are named under "Experiments", not where
    both words happen to stand in one sentence. The words a block holds are listed rarest first."""
    places = places or {}

    def weight(term):
        return 1.0 / (1.0 + math.log10(max(1, places.get(term, 1))))
    sections = {s["id"]: s for s in doc.get("sections", ())}
    scored = []
    for b in doc.get("blocks", ()):
        if b.get("table_id") or b.get("role") in ("table", "figure", "heading"):
            continue
        low = typed_key(" ".join((b.get("text") or "").split())).lower()
        got_s = [t for t in strong if typed_key(t).lower() in low]
        got_w = [t for t in weak if typed_key(t).lower() in low]
        if not got_s and not got_w:
            continue
        sec = sections.get(b.get("section")) or {}
        title = ("%s %s" % (sec.get("number") or "", sec.get("title") or "")).strip()
        in_title = [t for t in strong + weak if typed_key(t).lower() in typed_key(title).lower()
                    and t not in got_s and t not in got_w]
        score = 3 * sum(weight(t) for t in got_s) + sum(weight(t) for t in got_w) + 1.5 * len(in_title)
        got = sorted(got_s, key=lambda t: places.get(t, 1)) + sorted(got_w, key=lambda t: places.get(t, 1))
        scored.append((-score, b["order"], b, got, title))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [(b, got, title) for _s, _o, b, got, title in scored[:3]]


# a question about the file and not about what the paper says: how it was read, how long it is, whether it was locked
# "第几页" asks which page of the paper a thing stands on; "有几页" / "多少页" ask how long the file is
_ABOUT_FILE = re.compile(
    r"\bocr\b|text layer|\u6587\u5b57\u5c42|\u6587\u672c\u5c42|\u626b\u63cf|\bscan(?:ned|s)?\b|how many pages|"
    r"number of pages|(?<!\u7b2c)\u51e0\u9875|\u591a\u5c11\u9875|\u9875\u6570|\bencrypt|\u52a0\u5bc6|\bpassword|"
    r"\u53e3\u4ee4|\u5bc6\u7801|file size|\u6587\u4ef6\u5927\u5c0f", re.I)
# words such a question uses for the file: they say nothing about where its other words stand in the paper
_FILE_WORDS = ("pdf", "ocr", "scan", "scans", "scanned", "password", "encrypted", "encryption", "read", "layer",
               "file", "size", "bytes", "confidence", "recognized", "recognised", "recognition", "locked", "opened")


def file_facts(doc):
    """What the run knows about the file itself, in one line: pages, how they were read, whether it was locked."""
    src = doc.get("source") or {}
    quality = doc.get("quality") or {}
    pages = quality.get("pages") or {}
    ocr = quality.get("ocr") or {}
    total = pages.get("total") or src.get("pages") or len(doc.get("pages") or ())
    read = "%s read from the text layer, %s by OCR" % (pages.get("with_text_layer", 0), pages.get("read_by_ocr", 0))
    if ocr.get("pages"):
        read += " (%s, %s, mean confidence %s, %s words below confidence 60)" % (
            ocr.get("engine"), ocr.get("language"), ocr.get("mean_confidence"), ocr.get("low_confidence_words"))
    unread = pages.get("without_text") or []
    read += ", unread: %s" % (", ".join("page %s" % n for n in unread[:12]) if unread else "none")
    parts = ["%s page%s" % (total, "" if total == 1 else "s"), read]
    if src.get("file"):
        parts.append("file %s, %s bytes" % (src["file"], src.get("bytes")))
    if src.get("encrypted"):
        opened = src.get("unlocked_with")
        parts.append("encrypted, %s" % ("opened with %s" % opened if opened and opened != "none" else "not opened"))
    else:
        parts.append("not encrypted")
    return " | ".join(parts)


def look_up(doc, question):
    """What one question names, as lines for the sheet, and the ids to cite: (lines, ids)."""
    lines, ids, seen, numbers = [], [], set(), set()
    low = question.lower()
    for kind, rx, label in _NAMED:
        for m in rx.finditer(question):
            number = next(g for g in m.groups() if g)
            numbers.add(number)
            if (kind, number) in seen:
                continue
            seen.add((kind, number))
            said = " ".join(m.group(0).split())
            if kind == "section":
                ident = next((s["id"] for s in doc.get("sections", ())
                              if str(s.get("number") or "").lower() == number.lower()), None)
            else:
                ident = result_mod.label_id(doc, label % number) or result_mod.label_id(doc, said)
            if not ident:
                lines.append("%s: nothing in the parse carries this label; `pt.py show %ss` lists what there is" % (
                    said, {"equation": "equation", "reference": "reference"}.get(kind, kind)))
                continue
            ids.append(ident)
            if kind == "table":
                more, cells = _table_lines(_by_id(doc, "tables", ident), question, numbers)
                lines.extend(more)
                ids.extend(cells)
            elif kind == "figure":
                f = _by_id(doc, "figures", ident)
                cap = (f.get("caption_evidence") or {}).get("block_id")
                lines.append("%s = %s | page %s | caption%s: %s" % (
                    f.get("label") or said, ident, f["page"], " (block %s)" % cap if cap else "",
                    snippet(f.get("caption") or "none found", 500)))
                lines.append("  the caption is quoted with [[%s]]" % ident)
                if cap:
                    ids.append(cap)
            elif kind == "algorithm":
                a = _by_id(doc, "algorithms", ident)
                steps = a.get("steps") or []
                lines.append("%s = %s | page %s | %d steps | caption: %s" % (
                    a.get("label") or said, ident, a["page"], len(steps), snippet(a.get("caption") or "none found", 300)))
                for n, step in enumerate(steps[:14], 1):
                    lines.append("  step %d: %s" % (n, snippet(step, 200)))
                lines.append("  its caption is quoted as [[%s]], one step as [[%s step N]] and cited as \"%s step N\"%s" % (
                    ident, ident, ident, "; all steps: `pt.py show %s`" % ident if len(steps) > 14 else ""))
            elif kind == "equation":
                e = _by_id(doc, "equations", ident)
                text = e.get("text") or ""
                lines.append("formula (%s) = %s | page %s | %s" % (e.get("number"), ident, e["page"],
                                                                 snippet(text.replace("\n", " // "), 600)))
                lines.append("  quoted sign for sign with [[%s]]" % ident)
            elif kind == "section":
                lines.extend(_section_lines(doc, _by_id(doc, "sections", ident)))
                if re.search(r"小节|子节|subsection", question, re.I):
                    ids.extend((_by_id(doc, "sections", ident) or {}).get("children") or ())
            elif kind == "reference":
                r = _by_id(doc, "references", ident)
                lines.append("reference [%s] = %s | page %s | %s" % (r.get("label"), ident, r["page"],
                                                                    snippet(r.get("text") or "", 500)))
            elif kind == "footnote":
                f = _by_id(doc, "footnotes", ident)
                lines.append("footnote %s = %s | page %s | %s" % (f.get("mark"), ident, f["page"],
                                                                 snippet(f.get("text") or "", 400)))
    sections = doc.get("sections", ())
    if re.search(r"附录|appendi", low) and not any(k == "section" for k, _n in seen):
        letters = [s for s in sections if re.match(r"^[A-Z](\.\d+)*$", str(s.get("number") or ""))]
        if letters:
            lines.append("sections numbered with a letter: " + "; ".join(
                "%s %s (%s, level %s, page %s)" % (s["number"], s.get("title") or "", s["id"], s["level"], s["page"])
                for s in letters[:24]))
            ids.extend(s["id"] for s in letters if s["level"] == min(x["level"] for x in letters))
        else:
            lines.append("appendix: no section of the parse is numbered with a letter; `pt.py outline` prints the tree")
    for words, rx in (("acknowledgments", r"acknowledg|致谢|funding|资助"), ("abstract", r"摘要|\babstract"),
                      ("conclusion", r"结论|conclusion")):
        if not re.search(rx, low):
            continue
        want = {"acknowledgments": r"acknowledg|funding", "abstract": r"^abstract", "conclusion": r"conclusion"}[words]
        for s in sections:
            if re.search(want, s.get("title") or "", re.I):
                body = [b for b in doc.get("blocks", ()) if b.get("section") == s["id"] and b["id"] != s.get("block_id")
                        and b.get("role") not in ("heading",)]
                lines.append("%s = %s \"%s\" | page %s%s" % (
                    words, s["id"], s.get("title") or "", s["page"],
                    " | its text (block %s): %s" % (body[0]["id"], snippet(body[0].get("text") or "", 600)) if body else ""))
                ids.append(body[0]["id"] if body else s["id"])
                break
    meta = doc.get("metadata") or {}
    if not ids and re.search(r"标题|题目|\btitle\b", low) and isinstance(meta.get("title"), dict) and meta["title"].get("text"):
        ev = meta["title"].get("evidence") or [{}]
        blocks = [e["block_id"] for e in ev if e.get("block_id")]
        lines.append("title of the paper = \"%s\" | page %s%s | quoted whole with [[title]], cited as \"title\"" % (
            meta["title"]["text"], ev[0].get("page"),
            " | block%s %s" % ("s" if len(blocks) > 1 else "", ", ".join(blocks)) if blocks else ""))
        ids.append("title")
    if not ids and re.search(r"作者|\bauthors?\b", low) and (meta.get("authors") or {}).get("names"):
        blocks = [e.get("block_id") for e in meta["authors"].get("evidence") or () if e.get("block_id")]
        lines.append("authors of the paper = %s%s | cited as \"authors\"" % (
            ", ".join(meta["authors"]["names"][:20]), " | blocks %s" % ", ".join(blocks[:6]) if blocks else ""))
        ids.append("authors")
        # the institution of each name, so that a question about 单位 or affiliation is answered from the sheet
        details = [d for d in meta["authors"].get("details") or () if d.get("affiliations")]
        if details:
            lines.append("affiliation of each author = %s" % " | ".join(
                "%s: %s" % (d["name"], "; ".join(d["affiliations"])) for d in details[:12]))
        aff = [a["evidence"]["block_id"] for a in meta.get("affiliations") or ()
               if isinstance(a.get("evidence"), dict) and a["evidence"].get("block_id")]
        if aff and re.search(r"单位|机构|院校|学院|affiliat|institut", low):
            lines.append("the affiliations stand in block %s; cite it" % ", ".join(dict.fromkeys(aff)))
            ids.extend(dict.fromkeys(aff))
    named = bool(lines)
    about_file = bool(_ABOUT_FILE.search(question))
    if about_file:
        # the paper does not say how its file was read: the run does
        fact = file_facts(doc)
        lines.append("about the file itself, known from the run and not from the text of the paper: " + fact)
        lines.append("  the answer rests on this line: keep it under the evidence as the file has it. Page by page: "
                     "`pt.py show notes`%s" % ("; the weakest words of OCR: `pt.py get quality.ocr.lowest`"
                                               if (doc.get("quality") or {}).get("ocr") else ""))
        ids.append("the run report: " + fact)
    if not named:
        # the question names nothing by a label: where do its own words stand in the paper
        strong = [t for t in _tokens(question) if not re.match(r"^\d{1,2}$", t)][:5]
        if about_file:
            strong = [t for t in strong if t.lower() not in _FILE_WORDS]
        weak = []
        for zh, words in _GLOSSARY:
            if zh in question:
                weak.extend(w for w in words if w not in weak and w not in strong)
        for word in re.findall(r"[A-Za-z][A-Za-z\-]+", question):
            weak.extend(w for w in _ALSO.get(word.lower(), ()) if w not in weak and w not in strong)
        counted = [(term, _search(doc, term)[0]) for term in strong + weak[:8]]
        counted = [(term, n) for term, n in counted if n or term in strong]     # a looked-up word that is absent says nothing
        if counted:
            lines.append("words of the question in the paper: " + "; ".join(
                "\"%s\" %s" % (term, "%d place%s" % (n, "" if n == 1 else "s") if n else "NOT in the paper")
                for term, n in counted))
        present = [t for t, n in counted if n and t in strong]
        # when the question turns on a word the paper does not hold, the places of its other words say nothing
        best = _rank(doc, present, [t for t, n in counted if n and t in weak], dict(counted)) \
            if present or not strong else []
        for b, got, title in best:
            lines.append("  %s (page %s%s) holds %s: %s" % (
                b["id"], b["page"], ", in \"%s\"" % title if title else "", ", ".join("\"%s\"" % g for g in got[:4]),
                _around(b, got[0], 230)))
            if len([i for i in ids if not i.startswith("searched")]) < 2:
                ids.append("%s: %s" % (b["id"], got[0]))
        absent = [term for term, n in counted if not n and term in strong]
        if absent:
            lines.append("  a word that is NOT in the paper is not reported by it; `pt.py find --regex \"a|b|c\"` "
                         "tries other words for the same thing")
            ids.append("searched the blocks, the table cells, the words inside figures and the page furniture "
                       "for %s: no place" % ", ".join("\"%s\"" % t for t in absent))
        if not counted and not about_file:
            lines.append("names no table, figure, formula, section or reference and no word of the paper: "
                         "search with `pt.py find \"words of the paper\"`")
    out = []
    for i in ids:
        if i not in out:
            out.append(i)
    return lines, out[:6]


# ---------------------------------------------------------------- the sheet and the file to fill

def build(doc, result, task_text):
    """The sheet of a case: None when the task asks no question that was recognised."""
    questions, intro = find_questions(task_text)
    if not questions:
        return None
    field = answer_field(result, intro)
    spec = None
    for f in (result.get("contract_report") or {}).get("fields") or ():
        if f["field"] == field:
            spec = f.get("contract_says")
    qkey, akey, ekey, extra = item_keys(intro, field, spec)
    entries, template = [], []
    for q in questions:
        lines, ids = look_up(doc, q["text"])
        entries.append({"n": q["n"], "text": q["text"], "lines": lines, "ids": ids})
        item = {qkey: q["text"], akey: "", ekey: ids}
        for k in extra:
            item[k] = ""
        template.append(item)
    return {"questions": entries, "field": field, "keys": [qkey, akey, ekey] + extra, "template": template}


def sheet_lines(sheet, budget=None, only=None):
    """The sheet as lines of the report. With a budget, long entries lose their detail first."""
    qs = [q for q in sheet["questions"] if not only or q["n"] in only]
    where = "the field `%s`" % sheet["field"] if sheet["field"] else "the field that task.md names for them"
    lines = ["QUESTIONS in task.md: %d, to be answered in %s (each item: %s). Under each question: what it names, "
             "as the parse holds it" % (len(sheet["questions"]), where, ", ".join(sheet["keys"]))]
    body = []
    for q in qs:
        body.append(["Q%d. %s" % (q["n"], q["text"])] + ["    " + ln for ln in q["lines"]])
    if budget:
        size = sum(len(ln) + 1 for b in body for ln in b)
        k = len(body) - 1
        while size > budget and k >= 0:
            if len(body[k]) > 2:
                cut = body[k][2:]
                body[k] = body[k][:2] + ["    ... `pt.py questions %d` prints the rest" % qs[k]["n"]]
                size -= sum(len(ln) + 1 for ln in cut)
            k -= 1
    for b in body:
        lines.extend(b)
    return lines


def write_template(sheet, work):
    """Write the file to fill. A file that already holds answers is left alone. Returns (path, written)."""
    path = os.path.join(work, FILE_NAME)
    akey = sheet["keys"][1]
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                old = json.load(fh)
            if isinstance(old, list) and any(isinstance(x, dict) and str(x.get(akey) or "").strip() for x in old):
                return path, False
        except (OSError, ValueError):
            pass
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(sheet["template"], fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    return path, True


# ---------------------------------------------------------------- checks of a value that answers the questions

_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)+%?|(?<![\w.])\d{3,}(?![\w])")
_LEFT = re.compile(r"\[\[[^\[\]\n]{1,240}\]\]")


def _paper_numbers(doc):
    text = []
    for b in doc.get("blocks", ()):
        text.append(b.get("text") or "")
        text.append(b.get("plain") or "")
    for t in doc.get("tables", ()):
        for c in t.get("cells", ()):
            text.append(c.get("text") or "")
    for f in doc.get("figures", ()):
        text.append(f.get("text_in_figure") or "")
    # what stands on the page outside the text: running heads, page numbers, the stamp in the margin
    for kind in ("furniture", "margin_text"):
        for row in doc.get(kind) or ():
            text.append(str(row.get("text") or ""))
    # what the run itself measured is no slip either: pages, counts, the confidence of OCR, the dates of the file
    for u in doc.get("uncertainty", ()):
        text.append(str(u.get("message") or ""))
    for page in doc.get("pages") or ():
        text.append(json.dumps([page.get("notes"), page.get("ocr"), page.get("width"), page.get("height")],
                               ensure_ascii=False))
    for key in ("quality", "source", "metadata"):
        text.append(json.dumps(doc.get(key) or {}, ensure_ascii=False))
    return re.sub(r"[\s{}^_]", "", " ".join(text))


def _answer_text(item, qkey, akey, ekey):
    """The answer of one item as text; an item that keeps it under another key than the task names still has one."""
    answer = item.get(akey)
    if answer is None:
        other = [v for k, v in item.items() if k not in (qkey, ekey) and isinstance(v, (str, int, float))
                 and str(v).strip()]
        answer = other[0] if other else None
    if isinstance(answer, str):
        return answer
    return json.dumps(answer, ensure_ascii=False) if answer not in (None, "", [], {}) else ""


def _items(value, info):
    qkey, akey = info["keys"][0], info["keys"][1]
    if isinstance(value, dict) and not any(k in value for k in (akey, qkey)):
        return list(value.values())             # answers keyed by number or by question
    return value


def empty_answers(value, info):
    """The numbers of the questions that have no answer yet, from 1: an item whose answer is empty, and a
    question for which the value holds no item."""
    qkey, akey, ekey = info["keys"][:3]
    value = _items(value, info)
    if not isinstance(value, list):
        return []
    out = []
    for n, item in enumerate(value, 1):
        if isinstance(item, dict):
            if not _answer_text(item, qkey, akey, ekey).strip():
                out.append(n)
        elif not str(item or "").strip():
            out.append(n)
    out.extend(range(len(value) + 1, int(info.get("count") or 0) + 1))
    return out


def check_answers(value, info, doc=None, field_evidence=False):
    """What is not in order in a value written to the answers field: ([(kind, text)], remarks).

    The kinds: "empty" (an answer without text, a question without an item) keeps the result from being
    final. "evidence" (an answer without a place in the paper, unless evidence was given for the field as a
    whole; an id under the evidence that names nothing), "left" (an id in double brackets that matched
    nothing), "number" (a number that the paper does not hold: a slip of the hand, or the agent's own count)
    and "shape" are said once by `finalize` and accepted when they are left as they are."""
    problems, remarks = [], []
    if not info:
        return problems, remarks
    qkey, akey, ekey = info["keys"][:3]
    count = info.get("count") or 0
    value = _items(value, info)
    if not isinstance(value, list):
        problems.append(("shape", "the value is %s, not a list with one item for each of the %d questions" % (
            type(value).__name__, count)))
        return problems, remarks
    if len(value) < count:
        problems.append(("empty", "task.md asks %d questions and the value holds %d item%s: add an item for "
                                  "question %s" % (count, len(value), "" if len(value) == 1 else "s",
                                                   ", ".join(str(n) for n in range(len(value) + 1, count + 1)))))
    paper = _paper_numbers(doc) if doc is not None else None
    for n, item in enumerate(value, 1):
        if not isinstance(item, dict):
            if not str(item or "").strip():
                problems.append(("empty", "answer %d is empty" % n))
            else:
                problems.append(("shape", "answer %d is a bare text: write it as an object with \"%s\", \"%s\" and "
                                          "\"%s\"" % (n, qkey, akey, ekey)))
            continue
        text = _answer_text(item, qkey, akey, ekey)
        if not text.strip():
            problems.append(("empty", "answer %d is empty: write it under \"%s\"; when the paper does not say, "
                                      "write that it is not reported" % (n, akey)))
            continue
        left = [m for m in _LEFT.findall(text) if result_mod.label_shaped(m[2:-2]) or
                re.match(r"^(p\d+-b\d+|[a-z]{1,2}\d+)\b", m[2:-2].strip(), re.I)]
        # "[[p7-b13: on two GPU]]": the item is there and does not hold the words after the colon
        other = [m for m in left if doc is not None and result_mod.words_of(doc, m[2:-2]) is not None]
        left = [m for m in left if m not in other]
        if other:
            problems.append(("left", "answer %d still holds %s: the item is there, and it does not hold the words "
                                     "after the colon as the parse reads them. Copy the words from `show` of that "
                                     "id, or take the brackets away and keep the id under the evidence"
                             % (n, ", ".join(snippet(m, 70) for m in other[:4]))))
        if left:
            problems.append(("left", "answer %d still holds %s: no item of the parse has that id, so nothing was put "
                                     "in; take the id from the lines under the question, from `show` or `table`"
                             % (n, ", ".join(snippet(m, 70) for m in left[:4]))))
        ev = item.get(ekey)
        if isinstance(ev, (str, dict)):
            ev = [ev]
        placed = [e for e in ev or () if isinstance(e, dict) and e.get("page")]
        worded = [e for e in ev or () if isinstance(e, str) and len(e.strip()) >= 12
                  and not re.match(r"^(p\d+-b\d+|[a-z]{1,2}\d+)\b", e.strip(), re.I)]
        stray = [e for e in ev or () if isinstance(e, str) and re.match(
            r"^(p\d+-b\d+|[a-z]{1,2}\d+)(\s*r\d+(\s*c\d+)?|\s*(?:step|line)\s*\d+)?\s*(:.*)?$", e.strip(), re.I | re.S)]
        if stray:
            problems.append(("evidence", "answer %d cites %s, which names nothing in the parse: take the id from "
                                         "the lines under the question, from `show` or `table`" % (
                                             n, ", ".join("\"%s\"" % snippet(e, 40) for e in stray[:4]))))
        if field_evidence or stray:
            pass
        elif not ev:
            problems.append(("evidence", "answer %d has no evidence: give under \"%s\" the ids it rests on, such as "
                                         "[\"t3 r11 c2\", \"p6-b15\"]; for something the paper does not report, "
                                         "say in words what was searched" % (n, ekey)))
        elif not placed and not worded:
            problems.append(("evidence", "answer %d: none of its evidence is an id of the parse (%s); ids look like "
                                         "p6-b15, t3, t3 r11 c2, e1, f2, s4, r16" % (
                                             n, snippet(json.dumps(ev, ensure_ascii=False), 80))))
        if paper is not None:
            odd = []
            for num in _NUMBER.findall(text):
                bare = num.rstrip("%").replace(",", "")
                if bare not in paper and num.replace(",", "") not in paper and num not in odd:
                    odd.append(num)
            if odd:
                problems.append(("number", "answer %d gives %s, which the paper does not hold in this form: compare "
                                           "it with `show` or `table` and correct it; a number that you counted or "
                                           "worked out yourself may stay" % (n, ", ".join(odd[:5]))))
    return problems, remarks
