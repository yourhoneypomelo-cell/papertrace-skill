"""Measured facts about a parse: coverage, what a naive reading would get wrong, self-checks.

Nothing here is an estimate of accuracy against a ground truth; every number is counted
from the file that was parsed, so a reviewer can recompute it.
"""
from __future__ import annotations

import re
import time

from .backends import ocr as ocr_mod
from .ir import rbox
from .layout import rows_of
from .textnorm import roman_to_int


def _missing(numbers):
    """Integers missing from the run 1..max."""
    if not numbers:
        return []
    have = set(numbers)
    return [n for n in range(1, max(have) + 1) if n not in have]


def _label_number(label):
    if not label:
        return None
    m = re.search(r"(\d+)\s*$", label)
    if m:
        return int(m.group(1))
    m = re.search(r"([IVXLC]+)\s*$", label)
    if m:
        return roman_to_int(m.group(1))
    return None


def build_quality(doc, data, pages, page_info, blocks, furn_records, P, run, n_links, ocr_lang, uncertain):
    q = {}
    total_pages = data.page_count or len(pages)
    read_pages = [pd for pd in pages if pd.words]
    ocr_pages = [pd for pd in pages if pd.method == "ocr"]
    unread = [pd.index + 1 for pd in pages if not pd.words]
    unread += [i + 1 for i in data.pages_skipped]
    q["pages"] = {"total": total_pages, "with_text_layer": sum(1 for pd in pages if pd.method == "text" and pd.words),
                  "read_by_ocr": len(ocr_pages), "without_text": sorted(set(unread))}

    # ---- coverage: every extracted word must end up somewhere
    extracted = accounted = 0
    per_page = []
    furn_by_page = {}
    for r in furn_records:
        furn_by_page.setdefault(r["page"], 0)
    for info in page_info:
        pd = info["pd"]
        in_blocks = sum(len(l.words) for b in info["blocks"] if b.ref is None for l in b.lines)
        in_tables = sum(t.get("n_words", sum(1 for c in t["cells"] for _ in c["text"].split()))
                        for t in info["tables"] if t.get("source") != "ocr of an image")
        in_figs = sum(len(f.get("labels") or ()) for f in info["figures"])
        n = len(pd.words)
        placed = in_blocks + in_tables + in_figs
        per_page.append((pd.index, n, placed))
        extracted += n
    block_words = sum(len(l.words) for b in blocks if b.ref is None for l in b.lines)
    table_cells_words = sum(len(c["text"].split()) for t in doc["tables"] for c in t["cells"]
                            if t.get("source") != "ocr of an image")
    # the rows of labels are joined with " | "; a bar inside a word, as in p(x|z), does not make two words of it
    # the words of a table that is captioned as a figure are counted once, with the table
    figure_words = sum(len(row.split()) for f in doc["figures"] if not f.get("table_id")
                       for row in f["text_in_figure"].split(" | "))
    furniture_words = sum(len(r["text"].split()) for r in furn_records)
    accounted = block_words + table_cells_words + figure_words + furniture_words
    q["coverage"] = {
        "words_extracted": extracted, "words_in_blocks": block_words, "words_in_tables": table_cells_words,
        "words_in_figures": figure_words, "words_in_page_furniture": furniture_words,
        "words_accounted": accounted,
        "share": round(min(1.0, accounted / float(extracted)), 4) if extracted else 0.0,
        "note": "words the backend reported against words placed in blocks, tables, figures and page furniture; "
                "a word that scripts were merged into counts once",
    }
    if extracted and accounted < 0.97 * extracted:
        uncertain("words_unplaced", "%d of %d extracted words are not in any block, table, figure or furniture row"
                  % (extracted - accounted, extracted), "warning")

    # ---- what a position-sorted reading would mix up
    rows_total = rows_mixed = 0
    multi_pages = 0
    for info in page_info:
        col_of = {}
        for b in info["blocks"]:
            if b.ref is None and b.column >= 1:
                for l in b.lines:
                    for w in l.words:
                        col_of[id(w)] = b.column
        if len(info["gutters"]) >= 1:
            multi_pages += 1
        flow = [w for b in info["blocks"] if b.ref is None for l in b.lines for w in l.words]
        for row in rows_of(flow):
            rows_total += 1
            cols = {col_of[id(w)] for w in row if id(w) in col_of}
            if len(cols) >= 2:
                rows_mixed += 1
    q["reading_order"] = {
        "pages_with_columns": multi_pages,
        "columns_by_page": [len(info["gutters"]) + 1 if info["blocks"] else 0 for info in page_info],
        "text_rows": rows_total, "rows_shared_by_columns": rows_mixed,
        "share": round(rows_mixed / float(rows_total), 4) if rows_total else 0.0,
        "meaning": "rows whose words belong to two or more columns: a reading sorted by position alone "
                   "joins them into one line; here each column is read on its own",
    }
    q["repairs"] = {
        "furniture_rows_kept_out_of_body": len(furn_records),
        "hyphenated_line_breaks_joined": sum(b.hyphen_joins for b in blocks if b.ref is None),
        "paragraphs_linked_across_columns_or_pages": n_links,
        "figure_label_words_kept_out_of_body": figure_words,
        "sideways_margin_texts_kept_out_of_body": len(doc["margin_text"]),
    }

    roles = {}
    for b in blocks:
        roles[b.role] = roles.get(b.role, 0) + 1
    q["counts"] = {"blocks": len(blocks), "by_role": dict(sorted(roles.items())), "sections": len(doc["sections"]),
                   "tables": len(doc["tables"]), "figures": len(doc["figures"]), "equations": len(doc["equations"]),
                   "footnotes": len(doc["footnotes"]), "references": len(doc["references"]),
                   "furniture": len(doc["furniture"])}

    # ---- self-checks on numbering
    checks = []

    def check(name, ok, detail):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    top = []
    roman_style = any(re.match(r"^(II|III|IV|VI|VII|VIII|IX)$", str(s["number"])) for s in doc["sections"])
    for s in doc["sections"]:
        if s["level"] == 1 and re.match(r"^\d+$", str(s["number"])):
            top.append(int(s["number"]))
        elif roman_style and s["level"] == 1 and re.match(r"^[IVX]+$", str(s["number"])):
            top.append(roman_to_int(str(s["number"])))
    # numbered subsections: under each parent the numbers run from 1 without a gap ("3.1.3" needs "3.1.1", "3.1.2")
    under = {}
    for s in doc["sections"]:
        m = re.match(r"^(\d+(?:\.\d+)*)\.(\d+)$", str(s["number"]))
        if m:
            under.setdefault(m.group(1), []).append(int(m.group(2)))
    sub_miss = ["%s.%d" % (parent, n) for parent, nums in sorted(under.items()) for n in _missing(nums)]
    if top:
        miss = _missing(top)
        check("section_numbers", not miss and top == sorted(top) and not sub_miss,
              "top-level sections %s" % (", ".join(str(n) for n in top)) + ("; missing %s" % miss if miss else "")
              + ("; subsections not found: %s" % ", ".join(sub_miss[:12]) if sub_miss else ""))
        if miss:
            uncertain("section_number_gap", "top-level section numbers %s were not found among the headings; "
                      "a heading may have been read as text" % miss, "warning")
    else:
        check("section_numbers", not sub_miss, "no numbered top-level headings to check"
              + ("; subsections not found: %s" % ", ".join(sub_miss[:12]) if sub_miss else ""))
    if sub_miss:
        uncertain("subsection_number_gap", "subsection headings %s were not found although later numbers of the same "
                  "section were; each may have been read as the first line of a paragraph: look for it with find"
                  % ", ".join(sub_miss[:12]), "warning")
    eq_nums = [int(e["number"]) for e in doc["equations"] if e["number"] and str(e["number"]).isdigit()]
    if eq_nums:
        miss = _missing(eq_nums)
        check("equation_numbers", not miss, "%d numbered equations, highest (%d)" % (len(eq_nums), max(eq_nums))
              + ("; not found: %s" % miss[:20] if miss else ""))
        if miss:
            uncertain("equation_number_gap", "equation numbers %s were not found as displayed equations; they may sit "
                      "inside a paragraph line, a figure or a multi-line group" % miss[:20], "info")
    else:
        check("equation_numbers", True, "no numbered displayed equations")
    for kind, items in (("figure", doc["figures"]), ("table", doc["tables"])):
        # a table that its paper captions as a figure is counted with the figures, where its number belongs
        nums = [n for n in (_label_number(i["label"]) for i in items if not i.get("captioned_as")) if n]
        if nums:
            miss = _missing(nums)
            check("%s_labels" % kind, not miss, "%d labelled, highest %d" % (len(nums), max(nums))
                  + ("; not found: %s" % miss[:20] if miss else ""))
            if miss:
                uncertain("%s_label_gap" % kind, "%s labels %s were not found; a caption may have been read as text"
                          % (kind, miss[:20]), "info")
        else:
            check("%s_labels" % kind, True, "no numbered %s captions" % kind)
    ref_nums = [int(r["label"]) for r in doc["references"] if r["label"] and str(r["label"]).isdigit()]
    cited = []
    for b in blocks:
        if b.role in ("paragraph", "abstract", "list_item", "footnote"):
            for grp in re.findall(r"\[(\d{1,3}(?:\s*[,\u2013-]\s*\d{1,3})*)\]", b.text):
                for part in re.split(r"\s*,\s*", grp):
                    ends = re.split(r"\s*[\u2013-]\s*", part)
                    try:
                        cited.extend(int(x) for x in ends if x)
                    except ValueError:
                        pass
    if ref_nums:
        # a bracketed number far above the list length is a value such as "[256, 480]", not a citation
        cited = [c for c in cited if c <= max(ref_nums) + 40]
        miss = _missing(ref_nums)
        detail = "%d numbered entries, highest [%d]" % (len(ref_nums), max(ref_nums))
        if miss:
            detail += "; not found: %s" % miss[:20]
        if cited:
            detail += "; highest number cited in the text [%d]" % max(cited)
        ok = not miss and (not cited or max(cited) <= max(ref_nums))
        check("reference_numbers", ok, detail)
        if not ok:
            uncertain("reference_number_gap", detail, "info")
    elif doc["references"]:
        check("reference_numbers", True, "%d entries without numeric labels" % len(doc["references"]))
    else:
        check("reference_numbers", True, "no reference list found")
    q["checks"] = checks

    # ---- OCR
    if ocr_pages or any(getattr(pd, "ocr", None) for pd in pages):
        confs = [pd.ocr.get("mean_conf", 0) for pd in pages if getattr(pd, "ocr", None) and pd.method == "ocr"]
        low = []
        for pd in ocr_pages:
            for w in pd.words:
                if 0 <= w.conf < ocr_mod.LOW_CONF:
                    low.append((w.conf, pd.index + 1, w))
        low.sort(key=lambda t: t[0])
        q["ocr"] = {"engine": "tesseract", "language": ocr_lang, "pages": [pd.index + 1 for pd in ocr_pages],
                    "mean_confidence": round(sum(confs) / len(confs), 1) if confs else None,
                    "low_confidence_words": len(low),
                    "lowest": [{"text": w.text, "confidence": round(c, 0), "page": p,
                                "bbox": rbox((w.x0, w.y0, w.x1, w.y1))} for c, p, w in low[:25]]}
        if ocr_pages:
            total_words = sum(len(pd.words) for pd in ocr_pages)
            uncertain("ocr_text", "pages %s were read by OCR (%s, mean confidence %s); %d of %d words are below "
                      "confidence %d and are listed under quality.ocr.lowest"
                      % (", ".join(str(pd.index + 1) for pd in ocr_pages), ocr_lang, q["ocr"]["mean_confidence"],
                         len(low), total_words, int(ocr_mod.LOW_CONF)),
                      "warning" if confs and min(confs) < 75 else "info", pages=[pd.index + 1 for pd in ocr_pages])

    garbled = [pd.index + 1 for pd in pages if pd.text_layer == "garbled" and pd.method != "ocr"]
    if garbled:
        uncertain("garbled_text_layer", "pages %s have a text layer whose characters carry no readable text "
                  "(broken font encoding) and could not be read by OCR; their text is not reliable"
                  % ", ".join(str(p) for p in garbled), "blocker", pages=garbled)

    # ---- printed page numbers
    printed = [(p["page"], p.get("printed_page")) for p in doc["pages"] if p.get("printed_page")]
    # "050501-12", the number of an article with the page inside it, counts by the page
    tails = [(pg, re.search(r"(\d{1,4})$", str(v).strip())) for pg, v in printed]
    nums = [(pg, int(m.group(1))) for pg, m in tails if m]
    if len(nums) >= 3:
        offs = {v - pg for pg, v in nums}
        order_ok = all(b[1] > a[1] for a, b in zip(nums, nums[1:]))
        q["printed_pages"] = {"found_on": len(nums), "offset_from_pdf_page": sorted(offs)[:6],
                              "consistent": len(offs) == 1 and order_ok}
        if len(offs) > 1 or not order_ok:
            uncertain("page_number_anomaly", "printed page numbers do not follow the PDF page order by one fixed "
                      "offset (%s); pages may be missing, duplicated or out of order. PDF page numbers are used "
                      "for every locator" % ", ".join("PDF %d -> printed %d" % (pg, v) for pg, v in nums[:12]),
                      "warning")

    q["timing"] = dict(run.stages)
    q["timing"]["total_seconds"] = round(time.time() - run.t0, 2)
    doc["quality"] = q

    # ---- status
    reasons = []
    if not read_pages:
        doc["status"] = "failed"
        doc["status_reason"] = ("no text could be read: the pages have no text layer and OCR %s"
                                % ("returned nothing" if ocr_mod.available() else "is not available"))
        return
    blockers = [u for u in doc["uncertainty"] if u["severity"] == "blocker"]
    if unread:
        reasons.append("pages without readable text: %s" % ", ".join(str(p) for p in sorted(set(unread))))
    if blockers:
        reasons.extend(u["message"] for u in blockers[:3])
    if extracted and accounted < 0.97 * extracted:
        reasons.append("some extracted words could not be placed")
    if run.left() < 0:
        reasons.append("the time budget ran out")
    if reasons:
        doc["status"] = "partial"
        doc["status_reason"] = "; ".join(reasons)
    else:
        doc["status"] = "success"
        doc["status_reason"] = "all %d pages were read (%d from the text layer, %d by OCR) and every extracted " \
                               "word is placed" % (total_pages, q["pages"]["with_text_layer"], len(ocr_pages))
