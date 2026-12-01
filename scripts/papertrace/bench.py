"""Benchmark on generated layouts with a known ground truth.

Every layout is read by PaperTrace and by the plain-text call a script usually tries
first: words sorted by position, the text function of each installed library and the
pdftotext command. Each file states the order in which its markers must be read, so the
numbers are counted, not judged. Readers that are not installed are named and left out.

The layouts are synthetic and small. They show which layout problems a reader handles;
they are not an accuracy figure for any real paper and not a contest case.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time

from . import __version__, backends, envprobe, samples, selftest
from .export import flow_text

ORDER_CASES = (
    ("two columns on two pages, running heads", lambda p: selftest.build_sample(p)["markers"]),
    ("three columns under a full-width title", samples.three_columns),
    ("full-width block between two-column parts", samples.spanning_block),
    ("paragraph gaps at the same height, stored row by row", samples.aligned_paragraph_gaps),
    ("right column stored first in the file", samples.right_column_first_in_file),
    ("one line running across the gutter", samples.overlong_line),
    ("two headings side by side over two columns, under a grid of author names",
     lambda p: samples.headings_over_columns(p)["markers"]),
)


def _norm(text):
    return " ".join((text or "").split())


def order_score(text, markers):
    """(adjacent marker pairs in the right order, number of pairs, markers not found)."""
    pos = [text.find(m) for m in markers]
    missing = [m for m, p in zip(markers, pos) if p < 0]
    good = sum(1 for a, b in zip(pos, pos[1:]) if 0 <= a < b)
    return good, len(markers) - 1, missing


def _position_sort(path):
    data = backends.get(backends.available()[0]).extract(path)
    out = []
    for pd in data.pages:
        rows = {}
        for w in pd.words:
            rows.setdefault(round(w.base / 3.0), []).append(w)
        for key in sorted(rows):
            out.append(" ".join(w.text for w in sorted(rows[key], key=lambda w: w.x0)))
    return "\n".join(out)


def readers():
    """(readers this machine has as [(name, function(path) -> text)], names of the missing ones)."""
    have, missing = [], []
    if any(b != "pypdf" for b in backends.available()):
        have.append(("words sorted by position", _position_sort))
    else:
        missing.append("words sorted by position (needs a backend that reports positions)")
    fitz = envprobe.has_module("fitz")
    if fitz is not None:
        def by_fitz(path):
            doc = fitz.open(path)
            try:
                return "\n".join(page.get_text() for page in doc)
            finally:
                doc.close()
        have.append(("PyMuPDF get_text()", by_fitz))
    else:
        missing.append("PyMuPDF get_text()")
    plumber = envprobe.has_module("pdfplumber")
    if plumber is not None:
        def by_plumber(path):
            with plumber.open(path) as pdf:
                return "\n".join(page.extract_text() or "" for page in pdf.pages)
        have.append(("pdfplumber extract_text()", by_plumber))
    else:
        missing.append("pdfplumber extract_text()")
    if envprobe.module_present("pdfminer"):
        def by_pdfminer(path):
            from pdfminer.high_level import extract_text
            return extract_text(path)
        have.append(("pdfminer extract_text()", by_pdfminer))
    else:
        missing.append("pdfminer extract_text()")
    lib = envprobe.has_module("pypdf") or envprobe.has_module("PyPDF2")
    if lib is not None:
        def by_pypdf(path):
            return "\n".join(page.extract_text() or "" for page in lib.PdfReader(path).pages)
        have.append(("pypdf extract_text()", by_pypdf))
    else:
        missing.append("pypdf extract_text()")
    tool = envprobe.find_tool("pdftotext")
    if tool:
        def by_poppler(path, extra=()):
            code, out, _err = envprobe.run([tool, "-enc", "UTF-8"] + list(extra) + [path, "-"], timeout=60)
            return out.decode("utf-8", "replace") if code == 0 else ""
        have.append(("pdftotext", by_poppler))
        have.append(("pdftotext -layout", lambda path: by_poppler(path, ("-layout",))))
    else:
        missing.append("pdftotext, pdftotext -layout")
    return have, missing


def _cell(score):
    good, pairs, missing = score
    if good == pairs and not missing:
        return "ok"
    return "%d/%d" % (good, pairs) + (" (%d not found)" % len(missing) if missing else "")


def formula_facts(text):
    """What a reading of the formula layout (samples.formulas) kept, counted without regard to notation.

    Spaces, the slash of a/b, brackets and the marks of scripts are dropped first, so a reader
    is not asked to write a fraction in one way: only the order of the parts and the signs
    themselves count. Returns (displayed formulas whose parts are in reading order, of 3;
    sum and root sign present as characters; the sentence with a small fraction in one piece).
    """
    t = "".join(c for c in (text or "") if not c.isspace() and c not in "/(){}_^")
    display = sum(1 for alternatives in (("y=1N\u2211i=1Nxi", "y=1N\u2211Ni=1xi"), ("r=a\u221ab+c",), ("m=maxkak",))
                  if any(a in t for a in alternatives))
    return display, "\u2211" in t and "\u221a" in t, "Thestepis12ofthewidth" in t


def _structure_checks(parse, tmp):
    """Checks on what plain text cannot hold: cells, merged cells, heading levels. [(name, ok, detail)]"""
    out = []

    def add(name, ok, detail=""):
        out.append((name, bool(ok), detail))

    path = os.path.join(tmp, "two-column.pdf")
    truth = selftest.build_sample(path)
    doc = parse(path)
    t = doc["tables"]
    add("ruled table: rows, cells and header row", len(t) == 1 and t[0]["rows"] == truth["table"]
        and t[0]["header_rows"] == 1, "%d tables" % len(t))
    add("every block and every table cell has a page and a box",
        all(len(b["bbox"]) == 4 and b["page"] >= 1 for b in doc["blocks"])
        and all(len(c["bbox"]) == 4 for tb in t for c in tb["cells"]))
    cov = doc["quality"].get("coverage", {})
    add("every extracted word is placed in a block, table, figure or page furniture row",
        cov.get("words_accounted") == cov.get("words_extracted"), "%s of %s" % (cov.get("words_accounted"),
                                                                              cov.get("words_extracted")))
    add("numbered equation, footnote and the three reference entries are separate structures",
        any(e["number"] == "1" for e in doc["equations"]) and len(doc["footnotes"]) == 1
        and len(doc["references"]) == truth["references"])

    path = os.path.join(tmp, "grid.pdf")
    samples.grid_table(path)
    t = parse(path)["tables"]
    spans = {c["text"]: (c["rowspan"], c["colspan"]) for c in t[0]["cells"]} if t else {}
    add("full grid: a label over two rows and a header over two columns are merged cells",
        spans.get("Group A") == (2, 1) and spans.get("Score") == (1, 2), repr(sorted(spans.items())[:4]))

    path = os.path.join(tmp, "group-header.pdf")
    truth = samples.group_header_table(path)
    t = parse(path)["tables"]
    add("header in two levels under a short rule: one table, two header rows, group labels over their columns",
        len(t) == 1 and t[0]["header_rows"] == 2 and t[0]["rows"][2:] == truth
        and t[0]["rows"][0] == ["Model", "Data", "Validation", "", "Test", ""], "%d tables" % len(t))

    path = os.path.join(tmp, "stacked.pdf")
    truth = samples.stacked_tables_caption_under(path)
    t = parse(path)["tables"]
    add("two tables in a row, captions underneath: each caption goes with its own table",
        [x["rows"] for x in t] == truth and [x["label"] for x in t] == ["Table 1", "Table 2"], "%d tables" % len(t))

    path = os.path.join(tmp, "unruled.pdf")
    truth = samples.unruled_table(path)
    t = parse(path)["tables"]
    add("table without rules: columns from alignment", len(t) == 1 and t[0]["rows"] == truth, "%d tables" % len(t))

    path = os.path.join(tmp, "headings.pdf")
    truth = samples.headings(path)
    got = [(s["number"], s["title"], s["level"]) for s in parse(path)["sections"]]
    add("heading numbers and levels on three levels", got == truth, repr(got[:4]))

    path = os.path.join(tmp, "cross-page.pdf")
    samples.cross_page_paragraph(path)
    doc = parse(path)
    first = next((b for b in doc["blocks"] if b["text"].startswith("SECOND paragraph")), None)
    add("a paragraph that runs on to the next page is linked to its continuation",
        first is not None and "continues_in" in first)

    path = os.path.join(tmp, "formulas.pdf")
    truth = samples.formulas(path)
    doc = parse(path)
    # (number, the characters as stored, the formula as it reads with its scripts marked)
    got = [(e["number"], e.get("plain", e["text"]), e["text"] if "plain" in e else None) for e in doc["equations"]]
    add("fraction, sum with limits, root and limit under 'max': each formula on one line, with its number",
        got == truth["equations"], repr(got[:3]))
    rows = [l.get("rows") for b in doc["blocks"] if b["role"] == "equation" for l in b.get("lines", ())]
    add("the rows of a rebuilt formula are kept as printed, each with its box",
        len(rows) == 3 and all(r and all(len(x["bbox"]) == 4 for x in r) for r in rows))
    para = next((b for b in doc["blocks"] if b["text"].startswith("SECOND paragraph")), None)
    add("a small fraction inside a sentence leaves the sentence in one piece",
        para is not None and para["role"] == "paragraph" and truth["inline"] in para["text"])

    path = os.path.join(tmp, "underlined.pdf")
    lines = samples.underlined(path)
    doc = parse(path)
    flow = flow_text(doc)
    add("an underlined word and a rule under a heading are not fraction bars",
        " ".join(lines) in flow and "/" not in flow and not doc["equations"])

    path = os.path.join(tmp, "wide-formula.pdf")
    truth = samples.wide_formula(path)
    eqs = parse(path)["equations"]
    path = os.path.join(tmp, "number-below.pdf")
    below = samples.equation_number_below(path)
    eqs2 = parse(path)["equations"]
    add("a formula as wide as its column, and one with its number alone on the next line, are numbered equations",
        [(e["number"], e["text"]) for e in eqs] == [(truth["number"], truth["text"])]
        and [(e["number"], e["text"]) for e in eqs2] == [(below["number"], below["text"])],
        repr([e["number"] for e in eqs + eqs2]))

    path = os.path.join(tmp, "algorithm.pdf")
    steps = samples.algorithm(path)
    doc = parse(path)
    algo = [b for b in doc["blocks"] if b["role"] == "algorithm"]
    add("an algorithm float is one block of steps under its caption, not a table and not equations",
        len(algo) == 1 and algo[0]["text"].split("\n") == [" ".join(s.split()) for s in steps]
        and not doc["tables"] and not doc["equations"], "%d algorithm blocks" % len(algo))

    path = os.path.join(tmp, "small-caps.pdf")
    truth = samples.small_caps_sections(path)
    doc = parse(path)
    add("headings in small capitals; a numbered appendix heading ends the reference list",
        [(s["number"], s["title"]) for s in doc["sections"]] == truth["sections"]
        and len(doc["references"]) == truth["references"], repr([s["title"] for s in doc["sections"]]))

    path = os.path.join(tmp, "numbered-list.pdf")
    truth = samples.numbered_list(path)
    doc = parse(path)
    path = os.path.join(tmp, "numbered-footnotes.pdf")
    notes = samples.numbered_footnotes(path)
    doc2 = parse(path)
    add("numbered list items are items, and numbered notes at the foot of the column are footnotes; neither is a heading",
        [b["text"] for b in doc["blocks"] if b["role"] == "list_item"] == truth["steps"]
        and [(s["number"], s["title"]) for s in doc["sections"]] == truth["sections"]
        and [(f["mark"], f["text"]) for f in doc2["footnotes"]] == notes["footnotes"] and not doc2["sections"],
        "%d items, %d footnotes" % (sum(1 for b in doc["blocks"] if b["role"] == "list_item"), len(doc2["footnotes"])))

    path = os.path.join(tmp, "narrow-margin.pdf")
    truth = samples.narrow_top_margin(path)
    doc = parse(path)
    body = flow_text(doc)
    kept = sum(1 for m in truth["firsts"] if m in body)
    add("text that begins at the top edge of every page keeps its first lines; only the note on page 1 and the page "
        "numbers are page furniture",
        kept == len(truth["firsts"]) and [f["kind"] for f in doc["furniture"] if f["kind"] != "page_number"] == ["footer"]
        and [p.get("printed_page") for p in doc["pages"]] == truth["pages"],
        "%d of %d first lines in the text" % (kept, len(truth["firsts"])))

    path = os.path.join(tmp, "figure-table.pdf")
    truth = samples.table_captioned_as_figure(path)
    doc = parse(path)
    t = doc["tables"]
    add("a table of values that its caption calls a figure keeps its cells, and each head stands over its own column",
        len(t) == 1 and t[0]["rows"] == truth["rows"] and t[0].get("captioned_as") == "figure"
        and any(f.get("table_id") == t[0]["id"] for f in doc["figures"]), "%d tables" % len(t))

    path = os.path.join(tmp, "author-year.pdf")
    n = samples.author_year_references(path)
    doc = parse(path)
    add("a reference list without markers: an entry of two lines and an entry that goes on over the page are one "
        "entry each",
        len(doc["references"]) == n and sum(1 for r in doc["references"] if len(r["block_ids"]) == 2) == 1,
        "%d entries" % len(doc["references"]))
    return out


def measure_files(paths, backend=None, json_path=None):
    """Counted facts for PDFs of your own: one table row per file. Nothing is compared with a ground truth."""
    from .pipeline import parse_pdf
    work = tempfile.mkdtemp(prefix="papertrace-measure-")
    rows = []
    try:
        for path in paths:
            if not os.path.isfile(path):
                print("not found: %s" % path)
                continue
            doc = parse_pdf(path, work, backend=backend, time_budget=300)
            q = doc.get("quality", {})
            ro, cov, counts = q.get("reading_order", {}), q.get("coverage", {}), q.get("counts", {})
            checks = q.get("checks", [])
            cols = ro.get("columns_by_page", [])
            eqs = doc.get("equations", [])
            blocks = doc.get("blocks", [])
            rows.append({
                "equations_numbered": sum(1 for e in eqs if e.get("number")),
                "equations_written_on_one_line": sum(1 for e in eqs if e.get("structure") == "written on one line"),
                "text_blocks_with_a_formula_in_a_line": sum(
                    1 for b in blocks if b["role"] != "equation" and any(l.get("rows") for l in b.get("lines", ()))),
                "algorithm_floats": sum(1 for b in blocks if b["role"] == "algorithm"),
                "file": os.path.basename(path), "status": doc["status"], "pages": doc["source"].get("pages"),
                "read_with": "%s %s" % (doc["source"].get("backend"), doc["source"].get("backend_version", "")),
                "seconds": q.get("timing", {}).get("total_seconds"),
                "columns": "%d to %d" % (min(cols), max(cols)) if cols and min(cols) != max(cols) else (cols[0] if cols else 0),
                "rows_mixed_by_position_sort": ro.get("rows_shared_by_columns"), "text_rows": ro.get("text_rows"),
                "words_placed": cov.get("words_accounted"), "words_extracted": cov.get("words_extracted"),
                "sections": counts.get("sections"), "tables": counts.get("tables"), "figures": counts.get("figures"),
                "equations": counts.get("equations"), "footnotes": counts.get("footnotes"),
                "references": counts.get("references"),
                "checks_passed": sum(1 for c in checks if c["ok"]), "checks": len(checks),
                "check_details": {c["check"]: c["detail"] for c in checks},
                "uncertainty": sorted({"%s:%s" % (u["severity"], u["code"]) for u in doc.get("uncertainty", [])}),
            })
    finally:
        from .backends import render
        render.close_all()
        shutil.rmtree(work, ignore_errors=True)
    head = ["File", "Pages", "Seconds", "Columns", "Rows a position sort would mix", "Words placed", "Sections",
            "Tables", "Figures", "Equations (numbered)", "Equations written on one line", "Text blocks with a formula",
            "Algorithm floats", "Footnotes", "References", "Numbering checks"]
    print("PaperTrace %s on %d files. Counted from each file; not compared with a ground truth." % (__version__, len(rows)))
    print("")
    print("| " + " | ".join(head) + " |")
    print("| " + " | ".join(["---"] * len(head)) + " |")
    for r in rows:
        mixed = "%s of %s" % (r["rows_mixed_by_position_sort"], r["text_rows"])
        if r["text_rows"]:
            mixed += " (%d %%)" % round(100.0 * r["rows_mixed_by_position_sort"] / r["text_rows"])
        cells = [r["file"], r["pages"], r["seconds"], r["columns"], mixed,
                 "%s of %s" % (r["words_placed"], r["words_extracted"]), r["sections"], r["tables"], r["figures"],
                 "%s (%s)" % (r["equations"], r["equations_numbered"]), r["equations_written_on_one_line"],
                 r["text_blocks_with_a_formula_in_a_line"], r["algorithm_floats"],
                 r["footnotes"], r["references"], "%d of %d pass" % (r["checks_passed"], r["checks"])]
        print("| " + " | ".join(str(c) for c in cells) + " |")
    for r in rows:
        print("")
        print("%s (%s, read with %s)" % (r["file"], r["status"], r["read_with"]))
        for name, detail in r["check_details"].items():
            print("  %s: %s" % (name, detail))
        print("  flagged: %s" % (", ".join(r["uncertainty"]) or "nothing"))
    if json_path:
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump({"tool": "PaperTrace %s" % __version__, "files": rows}, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("report written to %s" % json_path)
    return 0 if rows else 2


def run_benchmark(keep=None, backend=None, json_path=None):
    from .pipeline import parse_pdf
    tmp = keep or tempfile.mkdtemp(prefix="papertrace-benchmark-")
    os.makedirs(tmp, exist_ok=True)
    work = os.path.join(tmp, "work")
    t0 = time.time()

    def parse(path):
        return parse_pdf(path, work, backend=backend, time_budget=120, allow_ocr=False)

    have, missing = readers()
    names = ["PaperTrace"] + [n for n, _f in have]
    rows, totals = [], {n: 0 for n in names}
    used = None
    sample_texts = {}
    for k, (label, build) in enumerate(ORDER_CASES):
        path = os.path.join(tmp, "order-%d.pdf" % (k + 1))
        markers = build(path)
        doc = parse(path)
        used = used or "%s %s" % (doc["source"].get("backend"), doc["source"].get("backend_version", ""))
        texts = {"PaperTrace": _norm(flow_text(doc))}
        for name, fn in have:
            try:
                texts[name] = _norm(fn(path))
            except Exception as exc:        # a reader that fails is reported, it does not stop the run
                texts[name] = ""
                missing.append("%s failed on %s: %s" % (name, label, type(exc).__name__))
        if k == 0:
            sample_texts = texts
        scores = {n: order_score(texts[n], markers) for n in names}
        for n in names:
            totals[n] += 1 if _cell(scores[n]) == "ok" else 0
        rows.append({"layout": label, "markers": len(markers), "file": os.path.basename(path),
                     "result": {n: _cell(scores[n]) for n in names}})
    head_count = {n: sample_texts.get(n, "").count(selftest.HEADER) for n in names}
    hyphen = {n: "information of the sample" in sample_texts.get(n, "") for n in names}
    # the formula layout: what each reader keeps of three displayed formulas and one small fraction in a sentence
    path = os.path.join(tmp, "formulas-readers.pdf")
    samples.formulas(path)
    formula_texts = {"PaperTrace": flow_text(parse(path))}
    for name, fn in have:
        try:
            formula_texts[name] = fn(path)
        except Exception as exc:
            formula_texts[name] = ""
            missing.append("%s failed on the formula layout: %s" % (name, type(exc).__name__))
    formulas = {n: formula_facts(formula_texts[n]) for n in names}
    checks = _structure_checks(parse, tmp)

    def line(cells):
        return "| " + " | ".join(str(c) for c in cells) + " |"

    print("PaperTrace %s benchmark on generated layouts | PaperTrace read them with %s" % (__version__, used))
    print("Each cell: 'ok' when all markers come out in the order the layout defines, else the share of "
          "neighbouring markers in the right order.")
    print("")
    print(line(["Layout"] + names))
    print(line(["---"] * (len(names) + 1)))
    for r in rows:
        print(line([r["layout"]] + [r["result"][n] for n in names]))
    print(line(["**layouts read in the right order, of %d**" % len(rows)] + ["**%d**" % totals[n] for n in names]))
    print(line(["running heads inside the body text, two-column sample (0 is right)"] + [head_count[n] for n in names]))
    print(line(["word broken at a line end is joined, two-column sample"] + ["yes" if hyphen[n] else "no" for n in names]))
    print(line(["displayed formulas whose parts come out in reading order, of 3, formula layout"]
               + [formulas[n][0] for n in names]))
    print(line(["sum and root sign come out as characters, formula layout"] + ["yes" if formulas[n][1] else "no" for n in names]))
    print(line(["sentence with a small fraction in it stays in one piece, formula layout"]
               + ["yes" if formulas[n][2] else "no" for n in names]))
    print("")
    print("Structure that plain text does not carry (PaperTrace only):")
    failed = 0
    for name, ok, detail in checks:
        print("  %s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok or not detail else "  -> " + detail))
        failed += 0 if ok else 1
    if missing:
        print("")
        print("left out on this machine: %s" % "; ".join(missing))
    seconds = round(time.time() - t0, 1)
    print("")
    print("%d of %d reading-order layouts and %d of %d structure checks pass for PaperTrace | %.1f s"
          % (totals["PaperTrace"], len(rows), len(checks) - failed, len(checks), seconds))
    if json_path:
        report = {"tool": "PaperTrace %s" % __version__, "read_with": used, "readers": names, "left_out": missing,
                  "reading_order": rows, "layouts_in_order": totals, "running_heads_in_body": head_count,
                  "line_end_hyphen_joined": hyphen,
                  "formula_layout": {n: {"displayed_formulas_in_reading_order_of_3": formulas[n][0],
                                         "sum_and_root_sign_as_characters": formulas[n][1],
                                         "sentence_with_small_fraction_in_one_piece": formulas[n][2]} for n in names},
                  "structure_checks": [{"check": n, "ok": ok, "detail": d} for n, ok, d in checks],
                  "seconds": seconds, "environment": envprobe.probe(),
                  "note": "generated layouts with a known ground truth; not an accuracy figure for real papers"}
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        print("report written to %s" % json_path)
    if keep:
        print("layout files kept in %s" % tmp)
    else:
        from .backends import render
        render.close_all()
        shutil.rmtree(tmp, ignore_errors=True)
    return 0 if failed == 0 and totals["PaperTrace"] == len(rows) else 1
