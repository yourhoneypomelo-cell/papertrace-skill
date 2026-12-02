"""Write the document model in the forms people and later tools use.

document.md is the readable text in reading order with a locator on every block;
evidence_index.md lists every block with page and box; tables are written one per file
as Markdown, HTML (keeps merged cells) and CSV.
"""
from __future__ import annotations

import json
import os
import re

from . import tables as tables_mod
from .textnorm import snippet

SKIP_IN_FLOW = ("footnote", "table_note")


def write_json(path, obj):
    if os.path.basename(path) == "result.json":
        from .result import for_reading
        obj = for_reading(obj)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def flow_text(doc, with_headings=True):
    """Body text in reading order: paragraphs joined across columns and pages, no page furniture."""
    parts = []
    carry = None
    for b in doc["blocks"]:
        role = b["role"]
        if role in ("paragraph", "abstract", "list_item"):
            text = b["text"]
            if carry is not None and b.get("continued_from") == carry["id"]:
                parts[-1] = _joined(parts[-1], text, b.get("joined_by"))
            else:
                parts.append(text)
            carry = b if b.get("continues_in") else None
        elif role == "heading" and with_headings:
            parts.append(b["text"])
            carry = None
        elif role in ("title", "authors", "affiliation", "keywords", "front_matter", "reference", "code", "algorithm"):
            parts.append(b["text"])
        elif role == "equation":
            parts.append(b["text"])
    return "\n\n".join(p for p in parts if p)


def full_text(doc):
    """Every word of the document in reading order; only the page furniture is left out.

    The body as flow_text gives it, and with it what flow_text leaves aside: the captions of
    figures, tables and algorithms, the rows of each table (cells separated by tabs) and the
    footnotes. A paragraph that goes on in the next column or on the next page is joined
    first; the caption, table or footnote that stands between its two parts follows it, so
    that no sentence is cut in two.
    """
    tables = {t["id"]: t for t in doc.get("tables", ())}
    # the entries of the reference list, each at the block in which it starts: one entry, one paragraph
    entries = {}
    listed = set()
    for r in doc.get("references", ()):
        ids = r.get("block_ids") or []
        if ids:
            entries.setdefault(ids[0], []).append(r["text"])
            listed.update(ids)
    parts = []
    held = []           # captions, tables and notes met while a paragraph was still open
    carry = None
    open_at = -1
    for b in doc["blocks"]:
        role = b["role"]
        text = b["text"]
        if role == "reference" and b["id"] in listed:
            parts.extend(entries.get(b["id"], ()))
            continue
        if role in ("paragraph", "abstract", "list_item"):
            if carry is not None and b.get("continued_from") == carry["id"]:
                parts[open_at] = _joined(parts[open_at], text, b.get("joined_by"))
            else:
                parts.extend(held)
                del held[:]
                parts.append(text)
                open_at = len(parts) - 1
            carry = b if b.get("continues_in") else None
            if carry is None:
                parts.extend(held)
                del held[:]
        elif role == "figure":
            continue        # a graphic; the words inside it are listed with the figure
        elif role in ("footnote", "table_note", "figure_caption", "table_caption", "algorithm_caption", "table"):
            if role == "table":
                t = tables.get(b.get("table_id"))
                text = "\n".join("\t".join(row) for row in t["rows"]) if t is not None and t.get("rows") else ""
            (held if carry is not None else parts).append(text)
        else:
            parts.append(text)
    parts.extend(held)
    return "\n\n".join(p for p in parts if p)


def _joined(prev, text, how):
    """Two parts of one paragraph as one text.

    how is what the parse found when it linked them, with the words of the document at hand: a word broken
    at the foot of a column loses its hyphen ("mini-" + "mal") unless the document writes it with one
    ("pre-" + "training"). Without it, the hyphen stays only in a compound that already has one.
    """
    if how == "hyphen removed":
        return prev[:-1] + text
    if how == "nothing":
        return prev + text
    if how == "space":
        return prev + " " + text
    if prev[-1:] in "-\u2010\u2011" and text[:1].islower():
        return prev + text if _compound(prev, text) else prev[:-1] + text
    return prev + " " + text


def _compound(prev, text):
    tail = prev.rsplit(" ", 1)[-1][:-1]
    head = text.split(" ", 1)[0]
    return "-" in tail or "-" in head


def to_markdown(doc):
    """Readable Markdown. Every block is followed by its locator in an HTML comment."""
    meta = doc["metadata"]
    out = []
    src = doc.get("source", {})
    out.append("<!-- PaperTrace %s | file: %s | pages: %s | status: %s -->" % (
        doc.get("tool", {}).get("version", ""), src.get("file", ""), src.get("pages", ""), doc.get("status", "")))
    out.append("<!-- locator format: [block id | page | x0,y0,x1,y1 in PDF points, origin top left] -->")
    out.append("")
    table_by_id = {t["id"]: t for t in doc["tables"]}
    fig_by_id = {f["id"]: f for f in doc["figures"]}
    foot_by_page = {}
    for b in doc["blocks"]:
        if b["role"] in SKIP_IN_FLOW:
            foot_by_page.setdefault(b["page"], []).append(b)
    page = None
    for b in doc["blocks"]:
        if b["page"] != page:
            if page is not None and page in foot_by_page:
                out.append("")
                for fb in foot_by_page[page]:
                    out.append("> [%s] %s %s" % ("note" if fb["role"] == "table_note" else "footnote",
                                                 fb["text"], _loc(fb)))
            page = b["page"]
            out.append("")
            out.append("<!-- ===== page %d ===== -->" % page)
            out.append("")
        role = b["role"]
        loc = _loc(b)
        text = b["text"]
        if role in SKIP_IN_FLOW:
            continue
        if role == "title":
            out.append("# %s %s" % (b["text"], loc))
        elif role == "heading":
            level = int(b.get("level", 1) or 1)
            out.append("%s %s %s" % ("#" * min(6, level + 1), b["text"], loc))
        elif role == "authors":
            out.append("**Authors:** %s %s" % (b["text"], loc))
        elif role == "affiliation":
            out.append("*%s* %s" % (b["text"], loc))
        elif role == "abstract":
            out.append("**Abstract.** %s %s" % (b["text"], loc) if not b["text"].lower().startswith("abstract")
                       else "%s %s" % (b["text"], loc))
        elif role == "keywords":
            out.append("%s %s" % (b["text"], loc))
        elif role == "equation":
            num = b.get("number")
            out.append("$$ %s $$%s %s" % (text, "  (%s)" % num if num else "", loc))
        elif role == "table":
            t = table_by_id.get(b.get("table_id"))
            if t is not None and t["markdown"]:
                out.append("%s" % loc)
                out.append(t["markdown"])
            else:
                out.append("[table without readable cells] %s" % loc)
        elif role == "figure":
            f = fig_by_id.get(b.get("figure_id"))
            label = (f or {}).get("label") or "figure"
            out.append("![%s](%s) %s" % (label, "page %d" % b["page"], loc))
            if f is not None and f.get("text_in_figure"):
                out.append("<!-- text inside the figure: %s -->" % snippet(f["text_in_figure"], 400))
        elif role in ("figure_caption", "table_caption", "algorithm_caption"):
            out.append("*%s* %s" % (b["text"], loc))
        elif role == "list_item":
            out.append("- %s %s" % (text, loc))
        elif role == "reference":
            out.append("- %s %s" % (b["text"], loc))
        elif role in ("code", "algorithm"):
            out.append("```\n%s\n```\n%s" % ("\n".join(l["text"] for l in b.get("lines", [])), loc))
        else:
            out.append("%s %s" % (text, loc))
        out.append("")
    if page is not None and page in foot_by_page:
        for fb in foot_by_page[page]:
            out.append("> [footnote] %s %s" % (fb["text"], _loc(fb)))
    if doc.get("furniture"):
        out.append("")
        out.append("<!-- page furniture kept out of the text: headers, footers and page numbers -->")
        for f in doc["furniture"]:
            out.append("<!-- %s p%d: %s -->" % (f["kind"], f["page"], snippet(f["text"], 100)))
    return "\n".join(out) + "\n"


def _loc(b):
    x0, y0, x1, y1 = b["bbox"]
    return "<!-- [%s | p%d | %.0f,%.0f,%.0f,%.0f] -->" % (b["id"], b["page"], x0, y0, x1, y1)


def evidence_index(doc):
    """One line per block: id, page, box, role, column, basis and the first words."""
    out = ["# Evidence index", "",
           "Every block of the parse with the place it came from. Boxes are x0, y0, x1, y1 in PDF points, "
           "origin at the top left of the page; divide by the page width and height in `pages` for relative positions.",
           "", "| id | page | box | role | column | read by | basis | text |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for b in doc["blocks"]:
        box = ", ".join("%.0f" % v for v in b["bbox"])
        out.append("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            b["id"], b["page"], box, b["role"], b["column"], b.get("method", ""),
            (b.get("basis") or "").replace("|", "/"), snippet(b["text"], 70).replace("|", "/")))
    for f in doc.get("furniture", []):
        box = ", ".join("%.0f" % v for v in f["bbox"])
        out.append("| %s | %d | %s | %s |  |  | %s | %s |" % (f["id"], f["page"], box, f["kind"],
                                                           f["basis"].replace("|", "/"),
                                                           snippet(f["text"], 70).replace("|", "/")))
    return "\n".join(out) + "\n"


def write_artifacts(doc, outdir, prefix=""):
    """Write document.json, document.md, evidence_index.md and the table files. Returns their paths."""
    os.makedirs(outdir, exist_ok=True)
    paths = {}
    p = os.path.join(outdir, prefix + "document.json")
    write_json(p, doc)
    paths["document_json"] = p
    p = os.path.join(outdir, prefix + "document.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(to_markdown(doc))
    paths["document_md"] = p
    p = os.path.join(outdir, prefix + "evidence_index.md")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(evidence_index(doc))
    paths["evidence_index"] = p
    if doc["tables"]:
        tdir = os.path.join(outdir, prefix + "tables")
        os.makedirs(tdir, exist_ok=True)
        files = []
        for t in doc["tables"]:
            base = os.path.join(tdir, t["id"])
            head = "<!-- %s%s | page %d | box %s | %d rows x %d columns | header rows %d | %s -->\n" % (
                t["id"], " | " + t["label"] if t["label"] else "", t["page"],
                ",".join("%.0f" % v for v in t["bbox"]), t["n_rows"], t["n_cols"], t["header_rows"], t["confidence"])
            with open(base + ".md", "w", encoding="utf-8") as fh:
                fh.write(head)
                if t["caption"]:
                    fh.write("\n**%s**\n\n" % t["caption"])
                fh.write(t["markdown"] + "\n")
                for issue in t["issues"]:
                    fh.write("\n> check: %s\n" % issue)
            with open(base + ".html", "w", encoding="utf-8") as fh:
                fh.write(head + t["html"] + "\n")
            with open(base + ".csv", "w", encoding="utf-8", newline="") as fh:
                fh.write(tables_mod.to_csv({"rows": t["rows"]}) + "\n")
            files.append(os.path.relpath(base + ".md", outdir).replace("\\", "/"))
        paths["tables_dir"] = tdir
        paths["table_files"] = files
    return paths


# ---------------------------------------------------------------- output files a case names

_TEXT_STEMS = {"paper", "document", "fulltext", "full_text", "text", "content", "parsed", "parsed_document",
               "markdown", "reading_order", "body", "全文", "正文", "文档"}
_LIST_STEMS = {"sections": "sections", "outline": "sections", "toc": "sections", "headings": "sections",
               "章节": "sections", "references": "references", "bibliography": "references", "refs": "references",
               "参考文献": "references", "equations": "equations", "formulas": "equations", "公式": "equations",
               "figures": "figures", "captions": "figures", "图": "figures", "footnotes": "footnotes",
               "脚注": "footnotes", "algorithms": "algorithms", "算法": "algorithms"}
_ONE_TABLE = re.compile(r"^(?:table|tab|表格|表)[\s_\-]*0*(\d+)$", re.I)


def _table_text(t, ext):
    if ext == "html":
        return t["html"] + "\n"
    if ext == "csv":
        return tables_mod.to_csv({"rows": t["rows"]}) + "\n"
    if ext == "json":
        keep = ("id", "label", "caption", "page", "bbox", "n_rows", "n_cols", "header_rows", "rows", "cells",
                "row_groups", "confidence", "issues")
        return json.dumps({k: t[k] for k in keep if k in t}, ensure_ascii=False, indent=1) + "\n"
    return ("**%s**\n\n" % t["caption"] if t.get("caption") else "") + t["markdown"] + "\n"


def _list_text(doc, kind, ext):
    items = doc.get(kind, [])
    if ext == "json":
        return json.dumps(items, ensure_ascii=False, indent=1) + "\n"
    lines = []
    for it in items:
        if kind == "sections":
            lines.append("%s%s %s (page %s)" % ("  " * (it["level"] - 1), it.get("number") or "-", it["title"], it["page"]))
        elif kind == "references":
            lines.append(it["text"])
        elif kind == "equations":
            lines.append("%s %s [page %s]" % ("(%s)" % it["number"] if it.get("number") else "(no number)",
                                              it["text"].replace("\n", " // "), it["page"]))
        elif kind == "footnotes":
            lines.append("%s [page %s]" % (it["text"], it["page"]))
        elif kind == "algorithms":
            lines.append("%s [page %s]" % (it.get("caption") or it.get("label") or it["id"], it["page"]))
            lines.extend("  %d. %s" % (n, step) for n, step in enumerate(it.get("steps") or (), 1))
        else:
            lines.append("%s [page %s]" % (it.get("caption") or it.get("label") or it["id"], it["page"]))
    return "\n".join(lines) + "\n"


def write_named(doc, outdir, names):
    """Write the output files a case names whose names say what they hold: (written, left).

    written is a list of (name, what was written); left holds the names nothing was written for, which
    stay for the agent. `table_2.md` is Table 2 as the paper prints that number, `paper.md` the text in
    reading order, `tables.html` every table, `references.txt` one entry on each line. A name that says
    nothing of that kind, or a table number the paper does not print, is left."""
    written, left = [], []
    for name in names:
        rel = str(name).replace("\\", "/").lstrip("/")
        for prefix in ("app/output/", "output/"):
            if rel.lower().startswith(prefix):
                rel = rel[len(prefix):]
        base = rel.rsplit("/", 1)[-1]
        stem, _, ext = base.rpartition(".")
        stem, ext = stem.lower(), ext.lower()
        ext = {"markdown": "md", "htm": "html"}.get(ext, ext)
        text = what = None
        one = _ONE_TABLE.match(stem)
        if one and ext in ("md", "html", "csv", "json"):
            t = next((t for t in doc.get("tables", ()) if re.search(r"(?<!\d)%s$" % one.group(1), t.get("label") or "")), None)
            if t is not None:
                text, what = _table_text(t, ext), "%s (%s) as %s" % (t["label"], t["id"], ext)
        elif stem in ("tables", "all_tables", "表格") and ext in ("md", "html", "json") and doc.get("tables"):
            if ext == "json":
                text = "[\n%s\n]\n" % ",\n".join(_table_text(t, "json").rstrip() for t in doc["tables"])
            else:
                text = "\n".join(("## %s\n\n" % (t.get("label") or t["id"]) if ext == "md" else "") + _table_text(t, ext)
                                 for t in doc["tables"])
            what = "the %d tables as %s" % (len(doc["tables"]), ext)
        elif stem in _TEXT_STEMS and ext == "md":
            text, what = to_markdown(doc), "the text in reading order as Markdown, as in document.md"
        elif stem in _TEXT_STEMS and ext == "txt":
            text, what = full_text(doc) + "\n", "the whole text in reading order, without page furniture"
        elif stem.startswith("evidence") and ext in ("md", "txt"):
            text, what = evidence_index(doc), "one line for each block with page and box, as in evidence_index.md"
        elif stem in _LIST_STEMS and ext in ("md", "txt", "json"):
            kind = _LIST_STEMS[stem]
            text, what = _list_text(doc, kind, ext), "the %d %s" % (len(doc.get(kind, ())), kind)
        if text is None:
            left.append(name)
            continue
        path = os.path.join(outdir, *rel.split("/"))
        os.makedirs(os.path.dirname(path) or outdir, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written.append((rel, what))
    return written, left
