"""Self-test: build a two-column sample with a known ground truth, parse it, compare.

The sample is generated here with the standard library, so the test runs on any machine
that has one PDF backend. It is a synthetic layout, not a case of any benchmark.
"""
from __future__ import annotations

import os
import shutil
import tempfile

from .minipdf import MiniPDF, text_width

MARKERS = ["LEFT-ONE", "LEFT-TWO", "RIGHT-ONE", "RIGHT-TWO", "LEFT-THREE", "LEFT-FOUR", "RIGHT-THREE"]
TABLE = [["Method", "Precision", "Recall"], ["Alpha", "0.91", "0.88"], ["Beta", "0.87", "0.93"],
         ["Gamma", "0.79", "0.81"]]
TITLE = "A Two Column Sample for Reading Order Checks"
HEADER = "Journal of Sample Layouts 7 (2026)"
SECTIONS = ["1 Introduction", "2 Methods", "References"]
FILLER = ("The layout of a page decides the order in which its lines must be read, and a parser that sorts lines "
          "only by their position joins words of neighbouring columns into sentences that nobody wrote. ")


def build_sample(path):
    """Write the sample PDF. Returns the facts a correct parse must reproduce."""
    pdf = MiniPDF()
    W = pdf.width
    left, right, colw = 54.0, 315.0, 243.0

    def furniture(page_no):
        pdf.text(54, 40, HEADER, 8)
        pdf.text(558 - text_width("PaperTrace self-test", 8), 40, "PaperTrace self-test", 8)
        pdf.text(W / 2 - 3, 768, str(page_no), 9)

    # ---------------------------------------------------------------- page 1
    pdf.new_page()
    furniture(1)
    pdf.text((W - text_width(TITLE, 18, "bold")) / 2, 92, TITLE, 18, "bold")
    authors = "Ada Lovelace, Alan Turing and Grace Hopper"
    pdf.text((W - text_width(authors, 11)) / 2, 118, authors, 11)
    aff = "Department of Layout Studies, Sample University"
    pdf.text((W - text_width(aff, 9, "italic")) / 2, 133, aff, 9, "italic")
    pdf.text(54, 162, "Abstract", 10, "bold")
    y = pdf.paragraph(54, 176, "This sample has a full-width abstract above two columns, a numbered equation, a ruled "
                      "table, a footnote and running heads. A correct parse reads the left column to its end before "
                      "the right column and keeps the running heads out of the text.", 504, 9.5)
    top = y + 22
    # left column
    pdf.text(left, top, "1 Introduction", 12, "bold")
    y = top + 18
    pdf.text(left, y, "LEFT-ONE opens the column with informa-", 10)
    pdf.text(left, y + 12, "tion of the sample, and ends at the gutter.", 10)
    y = pdf.paragraph(left, y + 24, FILLER, colw, 10)
    y += 8
    eq = "a = b + c"
    pdf.text(left + (colw - text_width(eq, 10)) / 2, y, eq, 10)
    pdf.text(left + colw - text_width("(1)", 10), y, "(1)", 10)
    y += 20
    y = pdf.paragraph(left, y, "LEFT-TWO follows the equation and closes the first column of the first page. "
                      + FILLER + FILLER, colw, 10, indent=0)
    pdf.line(left, 716, left + 70, 716, 0.4)
    pdf.text(left, 727, "1 A footnote that belongs to the first column.", 8)
    # right column
    y = pdf.paragraph(right, top, "RIGHT-ONE starts the second column; it must be read after the whole first column. "
                      + FILLER, colw, 10)
    y += 10
    pdf.paragraph(right, y, "Table 1. Scores of three sample methods.", colw, 9)
    y += 8
    cols = (right + 4, right + 96, right + 176)
    pdf.line(right, y, right + colw, y, 0.8)
    y += 12
    for k, cell in enumerate(TABLE[0]):
        pdf.text(cols[k], y, cell, 9, "bold")
    y += 5
    pdf.line(right, y, right + colw, y, 0.5)
    for row in TABLE[1:]:
        y += 12
        for k, cell in enumerate(row):
            pdf.text(cols[k], y, cell, 9)
    y += 5
    pdf.line(right, y, right + colw, y, 0.8)
    y += 22
    pdf.paragraph(right, y, "RIGHT-TWO comes after the table and ends the first page. " + FILLER + FILLER, colw, 10)

    # ---------------------------------------------------------------- page 2
    pdf.new_page()
    furniture(2)
    top = 84
    pdf.text(left, top, "2 Methods", 12, "bold")
    y = pdf.paragraph(left, top + 18, "LEFT-THREE begins the second page in the first column. " + FILLER + FILLER,
                      colw, 10)
    y += 6
    pdf.paragraph(left, y, "LEFT-FOUR is the last paragraph of the first column. " + FILLER + FILLER + FILLER, colw, 10)
    y = pdf.paragraph(right, top, "RIGHT-THREE is the last body paragraph of the sample. " + FILLER, colw, 10)
    y += 14
    pdf.text(right, y, "References", 12, "bold")
    y += 18
    refs = ["[1] A. Author and B. Writer. A first work on page layout. Journal of Samples, 12:1-9, 2020.",
            "[2] C. Reader. Columns and the order of reading. In Proceedings of the Sample Conference, 2021.",
            "[3] D. Parser. Tables with rules and without. Sample Press, 2022."]
    for r in refs:
        lines = []
        from .minipdf import wrap
        first = wrap(r, colw, 9)
        lines.append(first[0])
        rest = " ".join(first[1:])
        lines.extend(wrap(rest, colw - 16, 9))
        for n, ln in enumerate(lines):
            pdf.text(right + (0 if n == 0 else 16), y, ln, 9)
            y += 11
        y += 2
    pdf.save(path)
    return {"title": TITLE, "markers": MARKERS, "table": TABLE, "sections": SECTIONS, "header": HEADER,
            "references": 3, "equation_number": "1", "pages": 2,
            "authors": ["Ada Lovelace", "Alan Turing", "Grace Hopper"]}


def naive_text(doc_words):
    """What a reading sorted by position alone yields: rows from top to bottom, words left to right."""
    rows = {}
    for page, y, x, text in doc_words:
        rows.setdefault((page, round(y / 3.0)), []).append((x, text))
    out = []
    for key in sorted(rows):
        out.append(" ".join(t for _x, t in sorted(rows[key])))
    return " ".join(out)


def in_order(text, markers):
    pos = [text.find(m) for m in markers]
    return all(p >= 0 for p in pos) and pos == sorted(pos)


def check_sample(doc, truth):
    """List of (name, passed, detail) for a parse of the sample."""
    from .export import flow_text
    out = []

    def add(name, ok, detail=""):
        out.append((name, bool(ok), detail))

    add("status is success", doc["status"] == "success", doc["status_reason"])
    title = (doc["metadata"].get("title") or {}).get("text")
    add("title", title == truth["title"], repr(title))
    flow = flow_text(doc)
    add("reading order: left column before right column on both pages", in_order(flow, truth["markers"]),
        " ".join(m for m in truth["markers"] if m in flow))
    body = " ".join(b["text"] for b in doc["blocks"])
    add("running heads kept out of the text", truth["header"] not in body
        and any(truth["header"] in f["text"] for f in doc["furniture"]),
        "%d furniture rows" % len(doc["furniture"]))
    add("page numbers recognized", sum(1 for f in doc["furniture"] if f["kind"] == "page_number") == truth["pages"])
    heads = [("%s %s" % (s["number"], s["title"])).strip() for s in doc["sections"] if not s["title"].startswith("Abstract")]
    add("section headings", heads == truth["sections"], repr(heads))
    add("abstract", bool(doc["metadata"].get("abstract")) and "full-width abstract" in doc["metadata"]["abstract"]["text"])
    tables = doc["tables"]
    add("one table with its caption", len(tables) == 1 and (tables[0]["label"] or "").startswith("Table 1"),
        "%d tables" % len(tables))
    add("table rows and cells", bool(tables) and tables[0]["rows"] == truth["table"],
        repr(tables[0]["rows"]) if tables else "")
    add("table header row", bool(tables) and tables[0]["header_rows"] == 1)
    eqs = doc["equations"]
    add("numbered equation", any(e["number"] == truth["equation_number"] and "a = b + c" in e["text"] for e in eqs),
        repr([(e["number"], e["text"]) for e in eqs]))
    add("footnote", any("footnote that belongs" in f["text"] for f in doc["footnotes"]))
    add("reference entries", len(doc["references"]) == truth["references"], "%d entries" % len(doc["references"]))
    add("line-end hyphen joined", "information of the sample" in flow)
    add("authors", doc["metadata"]["authors"]["names"] == truth["authors"], repr(doc["metadata"]["authors"]["names"]))
    add("every block has a page and a box", all(len(b["bbox"]) == 4 and b["page"] >= 1 for b in doc["blocks"]))
    cov = doc["quality"].get("coverage", {})
    add("every extracted word is placed", cov.get("share", 0) >= 0.999, repr(cov.get("share")))
    return out


def run_selftest(keep=None, backend=None):
    from .pipeline import parse_pdf
    tmp = keep or tempfile.mkdtemp(prefix="papertrace-selftest-")
    os.makedirs(tmp, exist_ok=True)
    pdf = os.path.join(tmp, "sample-two-column.pdf")
    truth = build_sample(pdf)
    doc = parse_pdf(pdf, os.path.join(tmp, "work"), backend=backend, time_budget=120)
    results = check_sample(doc, truth)
    print("PaperTrace self-test on a generated two-column sample (backend: %s)" % doc["source"].get("backend"))
    failed = 0
    for name, ok, detail in results:
        print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok or not detail else "  -> " + detail))
        failed += 0 if ok else 1
    ro = doc["quality"].get("reading_order", {})
    print("  rows a position-sorted reading would mix across columns: %s of %s" % (
        ro.get("rows_shared_by_columns"), ro.get("text_rows")))
    print("%d of %d checks passed" % (len(results) - failed, len(results)))
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    else:
        print("sample and work files kept in %s" % tmp)
    return 0 if failed == 0 else 1
