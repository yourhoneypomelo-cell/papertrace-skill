"""Build, edit and check result.json.

result.json holds case_id and every field of the case's output contract, then the
standard fields (status, sources, evidence, uncertainty, change_log, quality) unless the
contract already has a field with that meaning. A field this program cannot fill is left
empty and named in contract_report; finalize does not pass while one is empty.
"""
from __future__ import annotations

import json
import re
import time

from . import __version__, contract
from .textnorm import norm_key, snippet

# A hint of one Chinese character ("图", "表") counts only when it is the whole name; longer ones also inside it
TOKEN_HINTS = (
    ("document", ("parsed", "parse", "parsing", "structured", "document", "extraction", "extracted")),
    ("captions", ("图题", "图注", "表题", "表注", "图表标题", "图表题注")),
    ("tables", ("table", "tables", "表格", "表")),
    ("figures", ("figure", "figures", "fig", "image", "images", "图片", "图表", "插图", "图像", "图形", "图")),
    ("equations", ("equation", "equations", "formula", "formulas", "formulae", "math", "公式", "方程")),
    ("algorithms", ("algorithm", "algorithms", "pseudocode", "算法")),
    ("references", ("reference", "references", "bibliography", "bibliographic", "参考文献")),
    ("sections", ("section", "sections", "heading", "headings", "outline", "hierarchy", "chapter", "chapters", "章节",
                  "目录", "层级", "大纲")),
    ("reading_order", ("reading", "阅读顺序", "阅读次序")),
    ("page_numbers", ("页码",)),
    ("blocks", ("block", "blocks", "paragraph", "paragraphs", "segment", "segments", "段落", "区块")),
    ("footnotes", ("footnote", "footnotes", "脚注")),
    ("furniture", ("header", "headers", "footer", "footers", "页眉", "页脚", "页眉页脚")),
    ("evidence", ("evidence", "locator", "locators", "location", "locations", "provenance", "anchor", "anchors",
                  "position", "positions", "证据", "依据", "定位")),
    ("uncertainty", ("uncertain", "uncertainty", "uncertainties", "limitation", "limitations", "caveat", "caveats",
                     "unknown", "unreported", "不确定", "不确定性", "不确定项", "局限")),
    ("change_log", ("change", "changes", "revision", "revisions", "变更", "变更记录", "修改记录")),
    ("status", ("status", "state", "状态", "运行状态")),
    ("sources", ("source", "sources", "来源")),
    ("quality", ("quality", "metric", "metrics", "check", "checks", "质量", "自查")),
    ("artifacts", ("artifact", "artifacts", "deliverable", "deliverables", "产物")),
    ("title", ("title", "标题", "题名")),
    ("authors", ("author", "authors", "作者")),
    ("affiliations", ("affiliation", "affiliations", "单位", "机构")),
    ("abstract", ("abstract", "摘要")),
    ("keywords", ("keyword", "keywords", "关键词")),
    ("markdown", ("markdown",)),
    ("body_text", ("body", "正文")),
    ("text", ("text", "content", "全文", "文本")),
    ("captions", ("caption", "captions", "题注")),
    ("pages", ("page", "pages", "页面")),
    ("summary", ("summary", "overview", "概要", "概述")),
    ("handover", ("handover", "takeover", "人工接管", "接管")),
)
STRUCTURAL = {"document", "sections", "blocks", "text", "body_text", "markdown", "tables", "figures", "equations",
              "algorithms", "references", "reading_order"}
# fields that hold the text of the document in reading order, in one form or another
TEXT_HOLDERS = {"document", "text", "body_text", "markdown", "blocks", "reading_order"}
STANDARD = ("status", "status_reason", "summary", "sources", "evidence", "uncertainty", "change_log", "quality",
            "handover", "artifacts", "tool")
DEFAULT_NAMES = {"status": "status", "status_reason": "status_reason", "summary": "summary", "sources": "sources",
                 "evidence": "evidence", "uncertainty": "uncertainty", "change_log": "change_log",
                 "quality": "quality", "handover": "handover", "artifacts": "artifacts", "tool": "tool"}


def _tokens(name):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name))
    return [t.lower() for t in re.split(r"[^0-9A-Za-z\u4e00-\u9fff]+", s) if t]


# names that also have an everyday meaning: "summary" may ask for a summary of the paper, not of
# the parse; "method" for the method of the paper, not of this tool. They are filled, and flagged.
GENERAL_NAMES = {"result", "results", "output", "data", "payload", "mainresult", "mainoutput", "method", "methods",
                 "approach", "items", "units", "structure", "summary", "overview", "brief", "citations",
                 "metrics", "checks", "validation", "verification", "order", "sequence", "positions", "locations",
                 "history", "edits", "issues", "risks", "limits", "warnings", "files", "source", "input", "file",
                 "material", "message", "reason", "state", "outcome", "environment", "runtime", "math"}


# words that ask for a judgement or an answer about a part of the paper, not for that part: "table_quality",
# "图表质量评价". Such a field is left to the agent, who reads task.md
_ASKS = ({"assessment", "evaluation", "judgement", "judgment", "comment", "comments", "opinion", "analysis",
          "interpretation", "explanation", "answer", "answers", "question", "questions", "has", "is"},
         ("评价", "评估", "判断", "分析", "解读", "解释", "回答", "答案", "问答", "是否"))
# words that ask how many there are: "table_count", "num_figures", "表格数量"
_COUNTS = ({"count", "counts", "num", "number", "total", "n"}, ("数量", "个数", "数目", "总数"))
_COUNTED = {"tables", "figures", "equations", "algorithms", "references", "sections", "footnotes", "blocks",
            "authors", "keywords", "pages"}


def meaning(name):
    """(canonical meaning, how it was matched) of a contract field name; (None, None) when unknown.

    "count:tables" is the number of tables: a name that joins a count word with the name of a list."""
    canon = contract.canonical(name)
    if canon:
        return canon, "general name" if norm_key(str(name).split(".")[-1]) in GENERAL_NAMES else "name"
    toks = _tokens(name)
    joined = norm_key(name)
    if "evidence" not in toks and (set(toks) & _ASKS[0] or any(w in joined for w in _ASKS[1])):
        return None, None       # "answer_evidence" stays what it is: the evidence of an answer
    # the name is one of the words itself ("页眉页脚", "不确定性", "图"): a match by name, before any shorter
    # word that it merely holds ("页眉", "不确定") is tried
    for canon, hints in TOKEN_HINTS:
        if any(joined == norm_key(h) for h in hints):
            return canon, "name"
    for canon, hints in TOKEN_HINTS:
        for h in hints:
            if h in toks or (len(h) >= 2 and ord(h[0]) > 0x2E80 and h in joined):
                if h == "reading" and "order" not in toks and "sequence" not in toks:
                    continue
                if canon in _COUNTED and (set(toks) & _COUNTS[0] or any(w in joined for w in _COUNTS[1])):
                    return "count:" + canon, "similar name"
                # "标题", "章节", "图": the name is the word itself, not a longer name that holds it
                return canon, "name" if joined == norm_key(h) else "similar name"
    return None, None


def _type_of(spec):
    t = None
    if isinstance(spec, dict):
        t = spec.get("type")
    elif isinstance(spec, str):
        m = re.match(r"^\s*(string|str|text|markdown|integer|int|number|array|list|object|dict|boolean|bool)\b",
                     spec.strip().lower())
        t = m.group(1) if m else None
    if isinstance(t, list):
        t = next((x for x in t if x != "null"), None)
    return str(t).lower() if t else None


def _as_text(canon, value):
    if isinstance(value, str):
        return value
    if canon == "tables":
        return "\n\n".join("%s%s\n%s" % (t.get("label") or t["id"], ": " + t["caption"] if t.get("caption") else "",
                                         t.get("markdown", "")) for t in value)
    if canon == "sections":
        return "\n".join("%s%s %s (p%d)" % ("  " * (s["level"] - 1), s["number"], s["title"], s["page"]) for s in value)
    if canon in ("authors", "keywords", "affiliations"):
        return "; ".join(str(v) for v in value)
    if canon in ("references", "footnotes", "equations"):
        return "\n".join(str(v.get("text", v)) for v in value)
    if canon == "algorithms":
        return "\n\n".join("%s\n%s" % (a.get("caption") or a.get("label") or a["id"], "\n".join(a["steps"])) for a in value)
    return json.dumps(value, ensure_ascii=False)


def coerce(canon, value, spec):
    """Shape a value to the JSON type the contract states, when it states one."""
    t = _type_of(spec)
    if t is None or value is None:
        return value, None
    if t in ("string", "str", "text", "markdown") and not isinstance(value, str):
        return _as_text(canon, value), "converted to text because the contract asks for a string"
    if t in ("integer", "int", "number") and isinstance(value, (list, dict)):
        return len(value), "counted because the contract asks for a number"
    if t in ("array", "list") and not isinstance(value, list):
        return [value], "wrapped in a list because the contract asks for an array"
    if t in ("object", "dict") and isinstance(value, list):
        return {"items": value, "count": len(value)}, "wrapped in an object because the contract asks for one"
    return value, None


_AUTHOR_OBJECT = re.compile(r"affiliat|institution|organi[sz]ation|e-?mail|\"name\"|单位|机构|邮箱|姓名", re.I)


def _describes_objects(spec):
    """True when what the contract says about the authors names more than a name: an affiliation, an
    e-mail address, or an item with a key "name"."""
    if spec is None:
        return False
    text = spec if isinstance(spec, str) else json.dumps(spec, ensure_ascii=False)
    return bool(_AUTHOR_OBJECT.search(text))


# keys a contract may name for the parts of one author, and where the parse keeps that part
_AUTHOR_KEYS = (
    (re.compile(r"\baffiliation\b(?!s)|\binstitution\b(?!s)|\borgani[sz]ation\b(?!s)|单位|机构", re.I), "affiliations"),
    (re.compile(r"\be-?mail\b(?!s)|邮箱|电子邮件", re.I), "emails"),
    (re.compile(r"姓名"), "name"),
)


def _with_contract_keys(authors, spec):
    """Author objects that also carry the keys the contract names for an author.

    "array of {name, affiliation, email}" names singular keys; the parse keeps `affiliations` and `emails`
    as lists, since a name can have several. Each named key is added with one value: the institutions joined
    by "; ", the first address. The lists stay beside them."""
    text = spec if isinstance(spec, str) else json.dumps(spec, ensure_ascii=False)
    wanted = []
    for pattern, source in _AUTHOR_KEYS:
        for m in pattern.finditer(text):
            key = m.group(0)
            if key not in (source, "name") and (key, source) not in wanted:
                wanted.append((key, source))
    if not wanted:
        return authors
    out = []
    for a in authors:
        item = dict(a) if isinstance(a, dict) else {"name": a}
        for key, source in wanted:
            value = item.get(source)
            if source == "affiliations":
                item[key] = "; ".join(value) if value else None
            elif source == "emails":
                item[key] = value[0] if value else None
            else:
                item[key] = value
        out.append(item)
    return out


def is_empty(value):
    """True for nothing at all: None, "", [], {} and an object whose every value is empty, such as the
    three empty lists of headers, footers and page numbers of a document that prints none."""
    if value in (None, "", [], {}):
        return True
    return isinstance(value, dict) and all(is_empty(v) for v in value.values())


_FIRST = {"status": 1, "status_reason": 2, "summary": 3}
_LAST = {"evidence", "uncertainty", "change_log"}


def for_reading(result):
    """result.json in the order its reader needs it, every key kept: the fields of the contract first, in the
    contract's order; then the status reason and the summary the program adds; then the evidence, uncertainty
    and change records it adds; then the bulk it adds (the whole text, sources, quality); the report on the
    contract last.

    The status reason and the summary stood after the whole text of the paper, where a reader that stops early
    (a model that grades the case) never met them."""
    if not isinstance(result, dict):
        return result
    rep = result.get("contract_report") if isinstance(result.get("contract_report"), dict) else {}
    named = []
    for f in rep.get("fields", []):
        top = str(f.get("field", "")).split(".")[0] if isinstance(f, dict) else ""
        if top and top not in named:
            named.append(top)
    keys = list(result)

    def rank(k):
        if k == "case_id":
            return (0, 0)
        if k in named:
            return (1, named.index(k))
        canon = meaning(k)[0]
        if canon in _FIRST:
            return (2, _FIRST[canon])
        if canon in _LAST:
            return (3, 0)
        if k in ("contract_report", "finalized"):
            return (5, 0)
        return (4, 0)
    return {k: result[k] for k in sorted(keys, key=lambda k: (rank(k), keys.index(k)))}


def build_result(case_info, doc, artifacts, environment, other_docs=None):
    """result dict for one case. doc is the document model of the primary PDF (or a failure stub)."""
    case = case_info.get("case") or {}
    fields, key, raw = contract.contract_of(case)
    case_id = contract.case_id_of(case)
    report = {"contract_found": bool(fields), "contract_key": key, "case_file": case_info.get("case_path"),
              "task_file": case_info.get("task_path"), "fields": [], "needs_agent": [], "notes": list(case_info.get("notes", [])),
              "named_files": contract.named_files(case, case_info.get("input_dir"))}
    meanings = {f.name: meaning(f.name) for f in fields}
    have = {m[0] for m in meanings.values() if m[0]}

    def parts_named(field, canon, how):
        """True when the contract names the parts of this object: it is then built from those parts.

        "structure": {"sections": ..., "tables": ...} is such an object, though "structure" alone reads as the
        section tree: the name is a general one and its parts have meanings of their own. What a contract says
        about the items of a list ("tables": {"rows": ..., "cells": ...}) names no such parts."""
        if not field.children:
            return False
        if canon in (None, "document"):
            return True
        return how == "general name" and sum(1 for c in field.children if meaning(c.name)[0]) >= 2

    def meanings_inside(field):
        canon, how = meaning(field.name)
        if parts_named(field, canon, how):
            return [m for c in field.children for m in meanings_inside(c)]
        return [canon] if canon else []

    inside = {m for f in fields for m in meanings_inside(f)}
    ctx = {"status": doc["status"], "artifacts": artifacts, "environment": environment,
           "has_evidence_field": "evidence" in have or not fields, "change_log": contract.change_log_of(doc)}
    result = {"case_id": case_id}
    if case_id is None:
        report["notes"].append("case.json holds no case id under %s" % ", ".join(contract.CASE_KEYS[:5]))
        report["needs_agent"].append("case_id")

    def fill(field, into, prefix=""):
        name = field.name
        path = prefix + name
        if norm_key(name) in ("caseid", "case"):
            into[name] = case_id
            report["fields"].append({"field": path, "filled": "case id from case.json"})
            return
        canon, how = meaning(name)
        if parts_named(field, canon, how):
            into[name] = {}
            for child in field.children:
                fill(child, into[name], path + ".")
            return
        if canon is None:
            into[name] = None
            report["fields"].append({"field": path, "filled": None,
                                     "contract_says": snippet(json.dumps(field.spec, ensure_ascii=False), 200)
                                     if field.spec is not None else None})
            report["needs_agent"].append(path)
            return
        shaped = None
        if canon == "status":
            value = contract.status_word(doc["status"], field.spec) if field.spec is not None else doc["status"]
        elif canon == "authors" and _describes_objects(field.spec):
            # the contract speaks of names with their affiliations: one object for each author
            value = _with_contract_keys(contract.value_for("author_details", doc, ctx), field.spec)
            shaped = "one object for each author (name, affiliations, emails) because the contract describes " \
                     "authors with their affiliations"
        elif canon.startswith("count:"):
            # "table_count", "表格数量": how many the parse found
            counted = contract.value_for(canon[6:], doc, ctx)
            value = len(counted) if isinstance(counted, (list, dict)) else None
            shaped = "the number of %s that the parse found" % canon[6:]
        else:
            value = contract.value_for(canon, doc, ctx)
        value, note = coerce(canon, value, field.spec)
        note = note or shaped
        into[name] = value
        entry = {"field": path, "filled": "from the parse: %s" % (
            "number of " + canon[6:] if canon.startswith("count:") else canon)}
        if how == "similar name":
            entry["check"] = "matched by a similar name; confirm it is what the contract means"
        elif how == "general name":
            entry["check"] = "a general name, filled with the %s of the parse; replace it if task.md means " \
                             "something else" % canon.replace("_", " ")
        if how != "name":
            entry["how"] = how
            if field.spec is not None:
                entry["contract_says"] = snippet(json.dumps(field.spec, ensure_ascii=False), 200)
        if note:
            entry["note"] = note
        if is_empty(value):
            entry["empty"] = "the parse found nothing for this field; see uncertainty"
        report["fields"].append(entry)

    for f in fields:
        fill(f, result)

    structural = bool((have | inside) & STRUCTURAL)
    if not structural:
        result.setdefault("document", contract.document_object(doc))
    elif not ((have | inside) & TEXT_HOLDERS) and "full_text" not in result:
        # the contract names structures and no field for the text itself. A task may still ask for the text in
        # reading order: it is written here, so that it stands in result.json and not only in document.md
        result["full_text"] = contract.value_for("text", doc, ctx)
        report["added"] = [["full_text", "the whole text in reading order, without page furniture; the contract "
                                         "names no field for the text, and a task may ask for it"]]
    for canon in STANDARD:
        if canon in have:
            continue
        name = DEFAULT_NAMES[canon]
        if name in result:
            continue
        result[name] = doc["status"] if canon == "status" else contract.value_for(canon, doc, ctx)
    if other_docs:
        result["other_documents"] = other_docs
    result["contract_report"] = report
    return result, report


# ------------------------------------------------------------------ editing

_PATH = re.compile(r"([^.\[\]]+)|\[(\-?\d+)\]")


def _split(path):
    parts = []
    for m in _PATH.finditer(path):
        parts.append(m.group(1) if m.group(1) is not None else int(m.group(2)))
    return parts


def get_path(obj, path):
    cur = obj
    for p in _split(path):
        if isinstance(p, int):
            cur = cur[p]
        else:
            cur = cur[p]
    return cur


def set_path(obj, path, value):
    parts = _split(path)
    cur = obj
    for i, p in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if isinstance(p, int):
            while len(cur) <= p:
                cur.append({} if not isinstance(nxt, int) else [])
            cur = cur[p]
        else:
            if p not in cur or cur[p] is None:
                cur[p] = [] if isinstance(nxt, int) else {}
            cur = cur[p]
    last = parts[-1]
    if isinstance(last, int):
        while len(cur) <= last:
            cur.append(None)
        cur[last] = value
    else:
        cur[last] = value


_CELL_ID = re.compile(r"^(t\d+)[\s:,]*r(\d+)[\s,]*c(\d+)$", re.I)
_ROW_ID = re.compile(r"^(t\d+)[\s:,]*(?:r|row\s*)(\d+)$", re.I)
_SAID_PART = re.compile(r"^(?:(?:the\s+)?(?:caption|title|text|heading)\s+of\s+(.+)|(.+?)\s+(?:caption|title|text|heading|题注|标题|原文))$",
                        re.I)


def _plain_ident(ident):
    """An id as it is, from the ways it gets written: "a1 caption", "caption of Table 3" and "e1 text" name
    a1, Table 3 and e1. The caption of a float and the text of an item are what a quotation of it gives."""
    m = _SAID_PART.match(ident)
    if m:
        inner = (m.group(1) or m.group(2)).strip()
        if re.match(r"^(p\d+-b\d+|[a-z]{1,2}\d+)$", inner, re.I) or label_shaped(inner):
            return inner
    return ident
_STEP_ID = re.compile(r"^(a\d+)[\s:,]*(?:step|line|l)\s*(\d+)$", re.I)
_NUMBER = r"([A-Z]?\d+(?:[.\-]\d+)*[a-z]?)"
_LABELLED = re.compile(
    r"^(?:(?P<eq>eq|eqn|equation|formula|公式|式)\.?\s*\(?\s*" + _NUMBER + r"\s*\)?"
    r"|\(\s*" + _NUMBER + r"\s*\)"
    r"|(?P<sec>sec|section|§|第)\.?\s*([A-Z]?\d+(?:\.\d+)*)\s*(?:节|章)?"
    r"|(?P<ref>ref|reference|参考文献|文献)\.?\s*\[?\s*([\w+*\-]{1,16}?)\s*\]?"
    r"|(?P<fn>fn|footnote|脚注)\.?\s*(\S{1,4}))$", re.I)


def label_id(doc, ident):
    """The id that a printed label stands for: "Table 3", "Figure 2", "Algorithm 1", "eq 8" or "(8)",
    "section 3.1", "ref 16" (also "ref BCV13"), "footnote 4". None when nothing is printed under that label."""
    want = " ".join(str(ident).split())
    m = _LABELLED.match(want)
    if m and (m.group(2) or m.group(3)):
        number = (m.group(2) or m.group(3)).strip()
        return next((e["id"] for e in doc.get("equations", ()) if str(e.get("number")) == number), None)
    if m and m.group(5):
        return next((s["id"] for s in doc.get("sections", ()) if str(s.get("number")) == m.group(5)), None)
    if m and m.group(7):
        return next((r["id"] for r in doc.get("references", ())
                     if r.get("label") and str(r["label"]).lower() == m.group(7).lower()), None)
    if m and m.group(9):
        return next((f["id"] for f in doc.get("footnotes", ()) if str(f.get("mark")) == m.group(9)), None)
    key = norm_key(want)
    for kind in ("tables", "figures", "algorithms"):
        for it in doc.get(kind, ()):
            if it.get("label") and norm_key(it["label"]) == key:
                return it["id"]
    return None


def text_of(doc, ident):
    """(text, id) of one item of the parse, as a quotation takes it; None when nothing has that id or label.

    A block, an equation, a footnote and a reference give their text; a table cell ("t3 r6 c3") and a step
    of an algorithm ("a1 step 4") theirs; a table, a figure and an algorithm give their caption; a section
    gives its heading."""
    ident = _plain_ident(" ".join(str(ident).split()))
    m = _CELL_ID.match(ident)
    if m:
        t = next((t for t in doc.get("tables", ()) if t["id"] == m.group(1).lower()), None)
        row, col = int(m.group(2)), int(m.group(3))
        cell = next((c for c in (t or {}).get("cells", ()) if c["row"] <= row < c["row"] + c["rowspan"]
                     and c["col"] <= col < c["col"] + c["colspan"]), None)
        return (cell["text"], "%s r%d c%d" % (t["id"], cell["row"], cell["col"])) if cell is not None else None
    m = _ROW_ID.match(ident)
    if m:
        t = next((t for t in doc.get("tables", ()) if t["id"] == m.group(1).lower()), None)
        row = int(m.group(2))
        if t is not None and 1 <= row <= len(t.get("rows") or ()):
            return " | ".join(c for c in t["rows"][row - 1] if c), "%s r%d" % (t["id"], row)
        return None
    m = _STEP_ID.match(ident)
    if m:
        a = next((a for a in doc.get("algorithms", ()) if a["id"] == m.group(1).lower()), None)
        n = int(m.group(2))
        return (a["steps"][n - 1], "%s step %d" % (a["id"], n)) if a is not None and 1 <= n <= len(a["steps"]) else None
    whole = _of_the_paper(doc, ident)
    if whole is not None:
        return whole[0], ident.lower()
    known = ident.lower() if re.match(r"^(p\d+-b\d+|[a-z]{1,2}\d+)$", ident, re.I) else label_id(doc, ident)
    if not known:
        return None
    for b in doc.get("blocks", ()):
        if b["id"] == known:
            return b["text"], known
    for kind in ("equations", "footnotes", "references"):
        for it in doc.get(kind, ()):
            if it["id"] == known:
                return it["text"], known
    for kind in ("tables", "figures", "algorithms"):
        for it in doc.get(kind, ()):
            if it["id"] == known:
                return (it.get("caption") or it.get("label") or ""), known
    for s in doc.get("sections", ()):
        if s["id"] == known:
            return ("%s %s" % (s.get("number") or "", s.get("title") or "")).strip(), known
    return None


def _of_the_paper(doc, ident):
    """(text, evidence) of the title, the abstract or the authors of the paper, named by that word.

    The title of a paper may stand in two blocks, one for each of its lines; "title" names the whole of it
    as the parse joined it, so that a quotation or a locator need not know how many blocks there are."""
    meta = doc.get("metadata") or {}
    key = str(ident).strip().lower()
    if key == "title" and isinstance(meta.get("title"), dict) and meta["title"].get("text"):
        return meta["title"]["text"], list(meta["title"].get("evidence") or ())
    if key == "abstract" and isinstance(meta.get("abstract"), dict) and meta["abstract"].get("text"):
        return meta["abstract"]["text"], list(meta["abstract"].get("evidence") or ())
    if key == "authors" and isinstance(meta.get("authors"), dict) and meta["authors"].get("names"):
        return ", ".join(meta["authors"]["names"]), list(meta["authors"].get("evidence") or ())
    return None


_INSERT = re.compile(r"\[\[\s*([^\[\]\n]{1,240}?)\s*\]\]")
_ID_LIKE = re.compile(r"^(p\d+-b\d+|[a-z]{1,2}\d+)(\s*r\d+\s*c\d+|\s*(?:step|line)\s*\d+)?$", re.I)
_WORDS_OF = re.compile(r"^(.{1,40}?)\s*[:\uff1a]\s*(.+)$", re.S)
# a paragraph named in parentheses, alone or in a row of such names, is where a statement comes from
_BESIDE = r"\s*(?:[\u3001,\uff0c;\uff1b/]|and|\u548c|\u53ca)?\s*"
_CITED_AFTER = re.compile(r"[(\uff08]\s*(?:\[\[[^\[\]\n]{1,240}\]\]" + _BESIDE + r")*$")
_CITED_BEFORE = re.compile(r"^(?:" + _BESIDE + r"\[\[[^\[\]\n]{1,240}\]\])*\s*[)\uff09]")
_LONG_BLOCK = 240


def words_of(doc, inner):
    """(words, id, held) for "p7-b13: on two GPUs" in double brackets: some words of an item, named after its
    id and a colon. held says whether the item holds them, compared without spaces and script marks. None
    when what stands before the colon is no item of the parse."""
    m = _WORDS_OF.match(" ".join(str(inner).split()))
    item = text_of(doc, m.group(1)) if m else None
    if item is None:
        return None
    words = m.group(2).strip().strip("\"'\u201c\u201d\u2018\u2019")
    return words, item[1], bool(words) and _loose(words) in _loose(item[0])


def insert_quotations(value, doc):
    """Put the text of the parse where an id stands in double square brackets: (value, labels put in, their
    ids, slips, ids kept as citations).

    "Formula (10) reads [[eq 10]]" becomes the sentence with the text of that formula in it, character for
    character as the parse holds it: nothing is retyped, so no sign is replaced by one that looks like it.
    "[[p7-b13: on two GPUs]]" puts in these words alone, once the block is seen to hold them. Words in
    double brackets that are no id and no printed label stay as they are; an id that matches nothing stays
    too and is named as a slip. Lists and objects are changed in place.

    A block of the length of a paragraph that is named in parentheses ("... on two GPUs ([[p7-b13]])") says
    where a statement comes from: nobody sets a paragraph in parentheses. Its id is left in the text, without
    the brackets, and returned as the fifth value.

    The heading of a section is its number and its title. Where the text already gives that number directly
    before the brackets ("2.1 [[s4]]", "第 5 节 [[s10]]"), the title alone is put in: agents wrote the number
    themselves and delivered "2.1 2.1 Problem scenario"."""
    made, ids, slips, cited = [], [], [], []

    def title_after_its_number(found, before):
        if not re.match(r"^s\d+$", found[1]):
            return None
        sec = next((s for s in doc.get("sections", ()) if s["id"] == found[1]), None)
        number, title = str((sec or {}).get("number") or ""), (sec or {}).get("title") or ""
        if not number or not title:
            return None
        said = re.search(r"(?:^|[^\w.])" + re.escape(number) + r"\.?\s*(?:\u8282|\u7ae0|\u5c0f\u8282)?\s*"
                         r"[:\uff1a,\uff0c\u3001\u201c\"'\u300c(\uff08]?\s*$", before)
        return title if said else None

    def swap(text):
        def one(m):
            found = text_of(doc, m.group(1))
            if found is not None:
                alone = title_after_its_number(found, m.string[:m.start()])
                if alone is not None:
                    found = (alone, found[1])
            if found is None:
                part = words_of(doc, m.group(1))
                if part is not None and part[2]:
                    made.append(" ".join(m.group(1).split()))
                    ids.append(part[1])
                    return part[0]
                if part is not None or _ID_LIKE.match(m.group(1).strip()) or label_shaped(m.group(1)):
                    slips.append(m.group(0))
                return m.group(0)
            if len(found[0]) > _LONG_BLOCK and re.match(r"^p\d+-b\d+$", found[1]) \
                    and _CITED_AFTER.search(m.string[:m.start()]) and _CITED_BEFORE.match(m.string[m.end():]):
                cited.append(found[1])
                return found[1]
            made.append(" ".join(m.group(1).split()))
            ids.append(found[1])
            return found[0]
        return _INSERT.sub(one, text) if "[[" in text else text

    def walk(obj, under_evidence=False):
        if isinstance(obj, str):
            if under_evidence:      # an id written in double brackets where ids are expected is that id
                m = _INSERT.match(obj.strip())
                return m.group(1) if m and m.end() == len(obj.strip()) else obj
            return swap(obj)
        if isinstance(obj, list):
            for n, item in enumerate(obj):
                obj[n] = walk(item, under_evidence)
            return obj
        if isinstance(obj, dict):
            for k in list(obj):
                obj[k] = walk(obj[k], under_evidence or meaning(k)[0] == "evidence")
            return obj
        return obj

    return walk(value), made, ids, slips, cited


def label_shaped(text):
    """True when a text reads as a printed label ("Table 9", "eq 30", "ref 99"), found in the parse or not."""
    want = " ".join(str(text).split())
    return bool(_LABELLED.match(want) or re.match(r"^(table|figure|fig\.?|algorithm|表|图|算法)\s*\d+$", want, re.I))


def _locator_index(doc):
    index = {}
    blocks = {b["id"]: b for b in doc["blocks"]}
    for b in doc["blocks"]:
        index[b["id"]] = {"id": b["id"], "page": b["page"], "bbox": b["bbox"], "block_id": b["id"],
                          "method": b.get("method"), "snippet": snippet(b["text"], 90)}
    for kind in ("tables", "figures", "equations", "algorithms", "footnotes", "references", "sections"):
        for it in doc.get(kind, ()):
            ev = dict(it.get("evidence") or {})
            ev["id"] = it["id"]
            if "snippet" not in ev:
                ev["snippet"] = snippet(it.get("caption") or it.get("text") or it.get("title") or "", 90)
            # what goes on in another column or on the next page is part of the place
            more = [{"page": c["page"], "bbox": c["bbox"], "block_id": c.get("block_id")} for c in it.get("continued") or ()]
            if not more and kind == "references" and len(it.get("block_ids") or ()) > 1:
                more = [{"page": blocks[b]["page"], "bbox": blocks[b]["bbox"], "block_id": b}
                        for b in it["block_ids"][1:] if b in blocks]
            if more:
                ev["continued"] = more
            # the box of a figure, a table or an algorithm is that of the graphic or the grid; its caption
            # stands beside it, and a question about the caption is answered there
            cap = it.get("caption_evidence")
            if cap and cap.get("bbox") != ev.get("bbox"):
                ev["caption_at"] = {"page": cap.get("page"), "bbox": cap.get("bbox"), "block_id": cap.get("block_id")}
            index[it["id"]] = ev
    return index


_QUOTED = re.compile(r"^(p\d+-b\d+)\s*[:：]\s*(.+)$", re.S)
_LOOSE = re.compile(r"[\s\u00ad]+|[_^]\{|\}")


def _loose(text):
    """A text without spaces and script marks, in lower case: what two spellings of one passage share."""
    return _LOOSE.sub("", text).lower()


def _quote_in_block(block, quote):
    """(box, lines) of the printed lines of a block in which the quoted words stand, or None.

    The words are compared without spaces, script marks and line-end hyphens, so a quote taken from the
    text of the block is found although the lines of the block break it differently."""
    want = _loose(quote)
    lines = block.get("lines") or []
    if not want or not lines:
        return None
    for dehyphen in (False, True):
        joined, owner = [], []
        for n, ln in enumerate(lines):
            t = _loose(ln.get("text") or "")
            if dehyphen and t[-1:] in "-\u2010\u2011" and n + 1 < len(lines):
                t = t[:-1]
            joined.append(t)
            owner.extend([n] * len(t))
        whole = "".join(joined)
        at = whole.find(want)
        if at >= 0 and owner:
            first, last = owner[at], owner[min(len(owner) - 1, at + len(want) - 1)]
            boxes = [lines[k]["bbox"] for k in range(first, last + 1)]
            box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
            return [round(v, 1) for v in box], (first + 1, last + 1)
    return None


def _locate(doc, index, ident):
    """The locator of one id, or None. "t3 r6 c3" is one cell of table t3 (row and column from 1);
    "p7-b13: two GPUs" is the line of block p7-b13 that holds the quoted words."""
    ident = _plain_ident(str(ident).strip())
    if ident in index:
        return dict(index[ident])
    m = _ROW_ID.match(ident)
    if m:
        t = next((t for t in doc["tables"] if t["id"] == m.group(1).lower()), None)
        row = int(m.group(2))
        cells = [c for c in (t or {}).get("cells", ()) if c["row"] == row]
        if cells:
            box = [min(c["bbox"][0] for c in cells), min(c["bbox"][1] for c in cells),
                   max(c["bbox"][2] for c in cells), max(c["bbox"][3] for c in cells)]
            return {"id": t["id"], "table": t.get("label"), "page": t["page"], "row": row,
                    "bbox": [round(v, 1) for v in box], "text": " | ".join(c["text"] for c in cells if c["text"]),
                    "method": (t.get("evidence") or {}).get("method")}
    whole = _of_the_paper(doc, ident)
    if whole is not None and whole[1]:
        first = whole[1][0]
        loc = {"id": ident.lower(), "page": first.get("page"), "bbox": first.get("bbox"),
               "block_id": first.get("block_id"), "method": first.get("method"), "snippet": snippet(whole[0], 90)}
        if len(whole[1]) > 1:
            loc["continued"] = [{"page": e.get("page"), "bbox": e.get("bbox"), "block_id": e.get("block_id")}
                                for e in whole[1][1:]]
        return loc
    m = _QUOTED.match(ident)
    if m and m.group(1) in index:
        loc = dict(index[m.group(1)])
        block = next((b for b in doc["blocks"] if b["id"] == m.group(1)), None)
        quote = m.group(2).strip().strip("\"'\u201c\u201d")
        found = _quote_in_block(block, quote) if block is not None else None
        loc["quote"] = quote
        if found is None:
            loc["quote_found"] = False      # the whole block stays the place; `set` says so
        else:
            loc["block_bbox"] = loc["bbox"]
            loc["bbox"], (first, last) = found
            loc["lines"] = [first, last]
            loc["snippet"] = snippet(" ".join((ln.get("marked") or ln.get("text") or "")
                                              for ln in block["lines"][first - 1:last]), 160)
        return loc
    m = _CELL_ID.match(ident)
    if m:
        t = next((t for t in doc["tables"] if t["id"] == m.group(1).lower()), None)
        row, col = int(m.group(2)), int(m.group(3))
        cell = next((c for c in (t or {}).get("cells", ()) if c["row"] <= row < c["row"] + c["rowspan"]
                     and c["col"] <= col < c["col"] + c["colspan"]), None)
        if cell is not None:
            return {"id": t["id"], "table": t.get("label"), "page": t["page"], "row": cell["row"], "col": cell["col"],
                    "bbox": cell["bbox"], "text": cell["text"], "method": (t.get("evidence") or {}).get("method")}
    m = _STEP_ID.match(ident)
    if m:
        a = next((a for a in doc.get("algorithms", ()) if a["id"] == m.group(1).lower()), None)
        n = int(m.group(2))
        if a is not None and 1 <= n <= len(a.get("step_boxes") or ()):
            return {"id": a["id"], "algorithm": a.get("label"), "page": a["page"], "step": n,
                    "bbox": a["step_boxes"][n - 1], "text": a["steps"][n - 1], "block_id": a.get("block_id"),
                    "method": (a.get("evidence") or {}).get("method")}
    # a printed label names the item as its id does: "Table 4", "eq 8", "ref 16"
    known = label_id(doc, ident) if len(ident) <= 40 else None
    if known and known in index:
        return dict(index[known])
    return None


def locators_for(doc, ids):
    """Evidence locators for block, table, figure, equation, footnote, reference and section ids,
    and for single table cells written as "t3 r6 c3"."""
    index = _locator_index(doc)
    out, missing = [], []
    for i in ids:
        loc = _locate(doc, index, i)
        if loc is not None:
            out.append(loc)
        else:
            missing.append(i)
    return out, missing


def expand_evidence(value, doc, path=""):
    """Turn the ids written inside a value into locators, in place: (locators with their place, ids not known).

    Under a key that means evidence ("evidence", "locators", "source_locations", "依据", ...) a text
    such as "t4" or "p6-b15", or a list of them, becomes {id, page, bbox, snippet}. So an answer can
    name what it rests on, and the page and box are filled in from the parse, not typed by hand.
    """
    index = _locator_index(doc)
    made, unknown = [], []

    def turn(v, where):
        if isinstance(v, str):
            loc = _locate(doc, index, v)
            if loc is None:
                # a sentence is evidence in words, an id-like text that matches nothing is a slip
                if re.match(r"^(p\d+-b\d+|[a-z]{1,2}\d+)(\s*r\d+\s*c\d+|\s*(?:step|line)\s*\d+)?$", v.strip(), re.I) \
                        or _QUOTED.match(v.strip()):
                    unknown.append(v)
                return v
            made.append((where, loc))
            return dict(loc)
        if isinstance(v, list):
            return [turn(x, where) for x in v]
        return v

    def walk(obj, where):
        if isinstance(obj, dict):
            for k in list(obj):
                here = "%s.%s" % (where, k) if where else str(k)
                if meaning(k)[0] == "evidence" and isinstance(obj[k], (str, list)):
                    obj[k] = turn(obj[k], where or str(k))
                else:
                    walk(obj[k], here)
        elif isinstance(obj, list):
            for n, item in enumerate(obj):
                walk(item, "%s[%d]" % (where, n))

    walk(value, path)
    return made, unknown


def evidence_field_name(result):
    for k in result:
        if meaning(k)[0] == "evidence":
            return k
    return None


def apply_set(result, doc, field, value, evidence_ids=None, note=None, by="agent", quote=True):
    """Set one field of the result and record the change. Returns a list of messages.

    quote: put the text of the parse where an id stands in double square brackets. It is off for a value
    that is itself a copy of the parse (a table, the text of blocks), in which such brackets are text."""
    msgs = []
    value, quoted, quoted_ids, not_found, cited = insert_quotations(value, doc) if quote else (value, [], [], [], [])
    inner, slips = expand_evidence(value, doc, field) if isinstance(value, (dict, list)) else ([], [])
    set_path(result, field, value)
    if quoted:
        msgs.append("%d quotation%s put in from the parse: %s" % (
            len(quoted), "" if len(quoted) == 1 else "s", ", ".join(quoted[:20]) + (" ..." if len(quoted) > 20 else "")))
    if cited:
        msgs.append("in parentheses and as long as a paragraph, so kept as the id of the place and not put in: %s. "
                    "For some of its words write [[%s: the words]]" % (", ".join(cited[:12]), cited[0]))
    if not_found:
        msgs.append("in double brackets but not found in the parse, left as written: %s" % ", ".join(not_found[:12]))
    if inner:
        msgs.append("%d ids inside the value became locators with page and box" % len(inner))
        lost = [loc["id"] + ": " + snippet(loc["quote"], 50) for _where, loc in inner if loc.get("quote_found") is False]
        if lost:
            msgs.append("quoted words not found in their block, so the whole block is the place; quote them as "
                        "`show` prints the block: %s" % "; ".join(lost[:8]))
    if slips:
        msgs.append("these look like ids but match nothing, left as written: %s" % ", ".join(slips[:12]))
    if not evidence_ids and not inner and quoted:
        # a value written of quotations rests on what it quotes: ["[[p4-b6: Task #1: Masked LM]]", ...] set
        # without --evidence had no page, and the line NEXT went on to the next field (gpt-6-luna, bert-fields)
        evidence_ids = []
        for label, ident in zip(quoted, quoted_ids):
            pick = label if locators_for(doc, [label])[0] else ident
            if pick not in evidence_ids:
                evidence_ids.append(pick)
        msgs.append("%d quoted item%s became locators of its evidence: %s" % (
            len(evidence_ids), "" if len(evidence_ids) == 1 else "s", ", ".join(evidence_ids[:12])))
    locs, missing = locators_for(doc, evidence_ids) if evidence_ids else ([], [])
    if missing:
        msgs.append("unknown ids, no locator added: %s" % ", ".join(missing))
    if locs or inner:
        name = evidence_field_name(result) or "evidence"
        target = result.get(name)
        if not isinstance(target, list):
            target = [] if target in (None, "", {}) else [target]
            result[name] = target
        for loc in locs:
            loc["supports"] = field
            target.append(loc)
        seen = set()
        for where, loc in inner:
            key = (where, loc.get("id"), loc.get("row"), loc.get("col"), loc.get("step"), loc.get("quote"))
            if key in seen or name == field.split(".")[0].split("[")[0]:
                continue
            seen.add(key)
            entry = dict(loc)
            entry["supports"] = where        # the place inside the field, such as answers[2]
            target.append(entry)
        msgs.append("%d locators added to %s" % (len(locs) + len(seen), name))
    log_name = next((k for k in result if meaning(k)[0] == "change_log"), "change_log")
    log = result.get(log_name)
    if not isinstance(log, list):
        log = [] if log in (None, "", {}) else [log]
        result[log_name] = log
    entry = {"step": "set", "by": by, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "field": field,
             "change": note or "value written from the parsed document following task.md"}
    named = list(evidence_ids or [])
    for _where, loc in inner:
        ident = loc["id"] if "row" not in loc else "%s r%d c%d" % (loc["id"], loc["row"], loc["col"])
        if ident not in named:
            named.append(ident)
    if named:
        entry["evidence"] = named
    if quoted_ids:
        entry["quoted"] = quoted_ids        # the items whose text was put into the value as it stands in the parse
    if cited:
        entry["cited"] = cited              # paragraphs named in parentheses: the id stands in the value
    log.append(entry)
    rep = result.get("contract_report")
    if isinstance(rep, dict):
        rep["needs_agent"] = [f for f in rep.get("needs_agent", []) if _still_empty(result, f)]
        for f in rep.get("fields", []):
            if f["field"] == field and f.get("filled") is None:
                f["filled"] = "by the agent" if by == "agent" else "by the program"
    return msgs


def _still_empty(result, path):
    try:
        v = get_path(result, path)
    except (KeyError, IndexError, TypeError):
        return True
    return v is None


def check_result(result, case):
    """Problems that keep a result from being final: (errors, warnings)."""
    errors, warnings = [], []
    if result.get("case_id") in (None, ""):
        errors.append("case_id is empty")
    fields, key, _raw = contract.contract_of(case or {})

    def walk(flist, obj, prefix=""):
        for f in flist:
            path = prefix + f.name
            if not isinstance(obj, dict) or f.name not in obj:
                errors.append("contract field %s is missing" % path)
                continue
            v = obj[f.name]
            if v is None:
                errors.append("contract field %s is empty: set it, or mark it with set --not-reported REASON" % path)
            elif f.children and isinstance(v, dict):
                walk(f.children, v, path + ".")
            elif v in ("", [], {}):
                warnings.append("contract field %s is empty (%r): the parse found nothing for it. Leave it so when "
                                "the paper has none; this line asks for nothing else" % (path, v))

    walk(fields, result)
    if not fields:
        warnings.append("no output contract was found in case.json; the default result layout is used")
    st = next((result[k] for k in result if meaning(k)[0] == "status"), None)
    if st in (None, ""):
        errors.append("status is empty")
    return errors, warnings


def stamp(result, final, errors, warnings):
    result["finalized"] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "by": "PaperTrace %s" % __version__,
                           "complete": final, "open_errors": errors, "warnings": warnings}
