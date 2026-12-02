"""Command line of PaperTrace.

    pt.py run        parse the case in /input and write /app/output/result.json
    pt.py find TEXT  search the parsed document
    pt.py show ID    print a block, table, figure, equation, section, reference or page
    pt.py table ID   print a table as Markdown, HTML, CSV or JSON
    pt.py outline    print the section tree
    pt.py set FIELD  write one field of result.json, with evidence
    pt.py finalize   check result.json against the contract
    pt.py doctor     report the PDF tools this machine has
    pt.py selftest   parse a generated two-column sample and check the outcome
    pt.py benchmark  read generated layouts with PaperTrace and with plain text extraction, and compare
    pt.py example    write the minimal example case into a folder and print how to run it
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback

from . import __version__, contract, envprobe, result as result_mod, tasksheet
from .export import write_artifacts, write_json, write_named
from .textnorm import SAME_SIGN as _SAME_SIGN, cjk_ratio, norm_key, plain_letters, snippet, typed_key   # noqa: F401

OUTPUT_DIRS = ("/app/output", "output")
WORK_DIRS = ("/app/work", "work")
STATE_NAME = "papertrace_state.json"


def _ensure_dir(cands):
    for d in cands:
        if not d:
            continue
        try:
            os.makedirs(d, exist_ok=True)
            probe = os.path.join(d, ".write-test")
            with open(probe, "w") as fh:
                fh.write("ok")
            os.remove(probe)
            return os.path.abspath(d)
        except OSError:
            continue
    return os.path.abspath(".")


def _dirs(args):
    out = _ensure_dir([getattr(args, "output", None), os.environ.get("PAPERTRACE_OUTPUT")]
                      + contract.default_dirs(OUTPUT_DIRS))
    work = _ensure_dir([getattr(args, "work", None), os.environ.get("PAPERTRACE_WORK")]
                       + contract.default_dirs(WORK_DIRS))
    return out, work


def _state_path(work):
    return os.path.join(work, STATE_NAME)


def _load_state(args):
    out, work = _dirs(args)
    state = {"output": out, "work": work}
    p = _state_path(work)
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            if not getattr(args, "output", None) and not os.environ.get("PAPERTRACE_OUTPUT"):
                state.update(saved)
            else:
                saved.update(state)
                state = saved
        except (OSError, ValueError):
            pass
    return state


def _read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def stub_doc(path, reason, code, handover=None):
    """A document model for a file that could not be parsed at all."""
    item = {"code": code, "severity": "blocker", "message": reason}
    if handover:
        item["handover"] = handover
    return {
        "schema": "papertrace.document/1", "tool": {"name": "PaperTrace", "version": __version__},
        "status": "failed", "status_reason": reason,
        "source": {"file": os.path.basename(path) if path else None, "path": path, "pages": 0},
        "metadata": {"title": None, "authors": {"names": [], "raw": [], "evidence": []}, "affiliations": [],
                     "abstract": None, "keywords": None, "doi": None, "language": None, "pdf_info": {}},
        "pages": [], "blocks": [], "sections": [], "tables": [], "figures": [], "equations": [], "algorithms": [],
        "footnotes": [], "references": [], "furniture": [], "margin_text": [], "reading_order": [],
        "quality": {"counts": {}, "coverage": {}, "reading_order": {}, "repairs": {}, "checks": [], "pages": {},
                    "timing": {}},
        "uncertainty": [item], "log": [],
    }


def refresh_status(result):
    """Keep the status honest: a result with empty contract fields is not a success."""
    rep = result.get("contract_report") or {}
    parse_status = rep.get("parse_status", "failed")
    reason = rep.get("parse_reason", "")
    pending = [f for f in rep.get("needs_agent", []) if result_mod._still_empty(result, f)]
    rep["needs_agent"] = list(pending)
    # a list of answers with an answer left empty is a field still to be filled
    info = rep.get("questions") or {}
    unanswered = []
    if info.get("field") and info["field"] not in pending and not result_mod._still_empty(result, info["field"]):
        unanswered = tasksheet.empty_answers(result_mod.get_path(result, info["field"]), info)
        if unanswered:
            pending.append(info["field"])
    status = parse_status
    if pending and parse_status == "success":
        status = "partial"
    if pending:
        reason = (reason + "; " if reason else "") + "contract fields still to be filled from task.md: %s" % ", ".join(pending)
        if unanswered:
            reason += " (answers %s are empty)" % ", ".join(str(n) for n in unanswered)
    name = rep.get("status_field") or "status"
    result[name] = contract.status_word(status, rep.get("status_spec")) if rep.get("status_spec") is not None else status
    rname = rep.get("status_reason_field") or "status_reason"
    result[rname] = reason
    return status, pending


TASK_IN_FULL = 6000     # a task.md up to this many characters is printed whole at the end of the run report
SHOW_DEFAULT = 3000     # characters of one item that `show` prints unless --max-chars says otherwise
GET_DEFAULT = 8000      # the same for `get`
# what the last two tools in the order of choice cannot give (references/method.md, "One intermediate form")
WEAKER_TOOLS = {
    "poppler": "words but no single characters and no short rules: the rows of a formula stay in the order they "
               "are printed, and fewer headings are told apart by their type",
    "pypdf": "text without positions: no boxes, no tables, evidence by page only",
}


def _status_said(result, status):
    """The status, and the field and word under which the result carries it when the contract names its own:
    "success (written as run_status: completed)"."""
    rep = result.get("contract_report") or {}
    name = rep.get("status_field") or "status"
    written = result.get(name)
    if name == "status" and written == status:
        return status
    return "%s (written as %s: %s)" % (status, name, written)


def _ids_apart(doc):
    """Where the id of a table or figure differs from its printed number: "t7 is Table 6 (t6 has no caption)"."""
    said = []
    for kind in ("tables", "figures"):
        for it in doc.get(kind, ()):
            m = re.search(r"(\d+)\s*$", it.get("label") or "")
            if it.get("label") is None:
                said.append("%s has no caption" % it["id"])
            elif m and m.group(1) != it["id"][1:]:
                said.append("%s is %s" % (it["id"], it["label"]))
    if not any(" is " in s for s in said):
        return ""
    return ", ".join(said[:4]) + (", and so on" if len(said) > 4 else "")


def _missing_files(names, out):
    """Those of the output files a case names that are not in the output folder yet."""
    have = set()
    for root, _dirs, files in os.walk(out):
        for f in files:
            have.add(os.path.relpath(os.path.join(root, f), out).replace("\\", "/").lower())
            have.add(f.lower())
    missing = []
    for name in names or ():
        rel = str(name).replace("\\", "/").lstrip("/").lower()
        for prefix in ("app/output/", "output/"):
            if rel.startswith(prefix):
                rel = rel[len(prefix):]
        if rel not in have and rel.rsplit("/", 1)[-1] not in have:
            missing.append(name)
    return missing


def _report_lines(result, doc, case_info, out, files, timings, pdfs, extra_notes):
    rep = result.get("contract_report", {})
    q = doc.get("quality", {})
    src = doc.get("source", {})
    counts = q.get("counts", {})
    meta = doc.get("metadata", {})
    lines = []
    inner = rep.get("parse_status", "failed")
    if inner == "success" and rep.get("needs_agent"):
        inner = "partial"
    lines.append("PaperTrace %s | case %s | status: %s" % (__version__, result.get("case_id"), _status_said(result, inner)))
    lines.append("reason: %s" % snippet(str(result.get(rep.get("status_reason_field") or "status_reason", "")), 300))
    lines.append("input: case=%s task=%s" % (case_info.get("case_path"), case_info.get("task_path")))
    if pdfs:
        lines.append("pdf: %s (%s pages, %s bytes, sha256 %s...)" % (pdfs[0], src.get("pages"), src.get("bytes"),
                                                                    str(src.get("sha256", ""))[:12]))
        if len(pdfs) > 1:
            lines.append("other pdfs parsed: %s" % ", ".join(os.path.basename(p) for p in pdfs[1:]))
    pg = q.get("pages", {})
    if pg:
        lines.append("read by: %s %s | text layer %s pages, OCR %s pages, unread %s | %.1f s" % (
            src.get("backend"), src.get("backend_version", ""), pg.get("with_text_layer"), pg.get("read_by_ocr"),
            pg.get("without_text") or "none", q.get("timing", {}).get("total_seconds", 0)))
    lacks = WEAKER_TOOLS.get(src.get("backend"))
    if lacks:
        # the tools are probed, not chosen: where only a weaker one exists, say what a better one would add
        lines.append("weaker tool: %s gives %s. If packages can be installed on this machine, `python3 -m pip install "
                     "--timeout 15 --retries 1 pymupdf` and `pt.py run` once more read the same file with exact "
                     "boxes, fonts and drawn rules; if the install fails, go on with this result"
                     % (src.get("backend"), lacks))
    if counts:
        title = (meta.get("title") or {}).get("text") if meta.get("title") else None
        lines.append("title: %s" % (snippet(title, 110) if title else "NOT FOUND"))
        lines.append("authors: %s" % (", ".join((meta.get("authors") or {}).get("names", [])[:8]) or "not found"))
        numbered = sum(1 for e in doc.get("equations", ()) if e.get("number"))
        lines.append("found: %d sections, %d tables, %d figures, %d equations%s, %d algorithms, %d footnotes, "
                     "%d references, %d furniture rows, %d blocks" % (
                         counts.get("sections", 0), counts.get("tables", 0), counts.get("figures", 0),
                         counts.get("equations", 0),
                         " (%d with a printed number)" % numbered if counts.get("equations", 0) else "",
                         len(doc.get("algorithms", ())), counts.get("footnotes", 0),
                         counts.get("references", 0), counts.get("furniture", 0), counts.get("blocks", 0)))
        ro = q.get("reading_order", {})
        lines.append("columns per page: %s | rows a position-sorted reading would mix across columns: %s of %s" % (
            " ".join(str(c) for c in ro.get("columns_by_page", [])[:40]), ro.get("rows_shared_by_columns"),
            ro.get("text_rows")))
        cov = q.get("coverage", {})
        lines.append("coverage: %s of %s extracted words placed (share %s)" % (cov.get("words_accounted"),
                                                                              cov.get("words_extracted"), cov.get("share")))
        bad = [c for c in q.get("checks", []) if not c["ok"]]
        lines.append("self-checks: %d of %d pass%s%s" % (
            len(q.get("checks", [])) - len(bad), len(q.get("checks", [])),
            " (the numbers of sections, equations, figures, tables and references run without a gap; nothing else "
            "is checked by them)" if q.get("checks") and not bad else "",
            "".join("; %s: %s" % (c["check"], snippet(c["detail"], 110)) for c in bad[:4])))
        shifted = _ids_apart(doc)
        if shifted:
            lines.append("ids are not printed numbers: %s. Name a table or figure by its printed label in quotes "
                         "(`table \"Table 6\"`) or by the id that the first line of its output shows" % shifted)
    unc = doc.get("uncertainty", [])
    sev = {}
    for u in unc:
        sev[u["severity"]] = sev.get(u["severity"], 0) + 1
    lines.append("uncertainty: %s" % (", ".join("%d %s" % (v, k) for k, v in sorted(sev.items())) or "none recorded"))

    def where(u):
        bits = []
        if u.get("page"):
            bits.append("page %s" % u["page"])
        elif u.get("pages"):
            bits.append("pages %s" % ", ".join(str(p) for p in u["pages"][:8]))
        if u.get("id"):
            bits.append(str(u["id"]))
        elif u.get("ids"):
            bits.append(", ".join(str(i) for i in u["ids"][:6]) + (" ..." if len(u["ids"]) > 6 else ""))
        return " (%s)" % "; ".join(bits) if bits else ""

    # each note in full: step 2 of SKILL.md says to read the whole report, and a note that is cut off before
    # its point costs a request for `show notes`. Only the lists of ids are shortened
    grave = [u for u in unc if u["severity"] in ("blocker", "warning")]
    light = [u for u in unc if u["severity"] == "info"]
    for u in grave[:10]:
        lines.append("  ! %s%s: %s" % (u["code"], where(u), snippet(u["message"], 600)))
    for u in light[:10]:
        lines.append("  i %s%s: %s" % (u["code"], where(u), snippet(u["message"], 600)))
    if len(grave) > 10 or len(light) > 10 or any(len(u.get("ids") or ()) > 6 for u in unc):
        lines.append("  (`pt.py show notes` prints every note with all its ids)")
    if rep.get("contract_found"):
        filled = [f["field"] for f in rep["fields"] if f.get("filled") and f["filled"] != "by the program"]
        lines.append("contract: '%s' with %d fields | filled from the parse: %s" % (
            rep.get("contract_key"), len(rep["fields"]), ", ".join(filled) or "none"))
        for f in rep["fields"]:
            if f.get("filled") == "by the program":
                lines.append("  %s: nothing of the PDF could be read, so each question of task.md is answered "
                             "\"cannot be determined\" with that reason" % f["field"])
        checks = [f for f in rep["fields"] if f.get("check")]
        similar = [f["field"] for f in checks if f.get("how") != "general name"]
        general = [f for f in checks if f.get("how") == "general name"]
        if similar:
            lines.append("  matched by similar name, confirm: %s" % ", ".join(similar))
        if general:
            lines.append("  general names, filled with the nearest part of the parse; replace with `set` if task.md "
                         "means something else: %s" % ", ".join(
                             "%s (%s)" % (f["field"], f["filled"].replace("from the parse: ", "")) for f in general))
        for f in checks:
            if f.get("contract_says"):
                lines.append("    %s: contract says %s" % (f["field"], f["contract_says"]))
        empties = [f["field"] for f in rep["fields"] if f.get("empty")]
        if empties:
            lines.append("  filled but empty (nothing found in the PDF): %s" % ", ".join(empties))
        for name, why in rep.get("added") or []:
            lines.append("  also written: %s (%s)" % (name, why))
    else:
        lines.append("contract: no output_contract found in case.json; default layout written "
                     "(case_id, status, summary, document, sources, evidence, uncertainty, change_log, quality)")
    for name, what in rep.get("files_written") or []:
        lines.append("file written because the case names it: %s (%s)" % (name, what))
    pending = rep.get("needs_agent", [])
    if pending:
        lines.append("NEEDS YOU (%d): %s" % (len(pending), ", ".join(pending)))
        answers = (rep.get("questions") or {}).get("field")
        budget = 2400
        for f in rep["fields"]:
            if f["field"] in pending and f.get("contract_says"):
                lines.append("  %s: contract says %s" % (f["field"], f["contract_says"]))
                # what the words of the contract name in the paper, as for a question of task.md
                said = f["contract_says"] if isinstance(f["contract_says"], str) else ""
                if f["field"] != answers and len(said) >= 16 and doc.get("blocks") and budget > 0:
                    try:
                        found, _ids = tasksheet.look_up(doc, said)
                    except Exception:
                        found = []
                    for ln in found:
                        if ln.startswith("names no table") or budget <= 0:
                            break
                        lines.append("      " + snippet(ln, 420))
                        budget -= len(ln)
    missing = _missing_files(rep.get("named_files", []), out)
    if missing:
        in_case = contract.named_files(case_info.get("case") or {}, case_info.get("input_dir"))
        lines.append("FILES TO WRITE (%d): %s also names %s; copy or build them in %s from document.md, "
                     "evidence_index.md and tables/" % (
                         len(missing), "case.json" if all(m in in_case for m in missing) else "the case",
                         ", ".join(missing), out))
    for n in list(rep.get("notes", []))[:5] + list(extra_notes)[:5]:
        lines.append("note: %s" % snippet(n, 200))
    lines.append("written to %s: %s" % (out, ", ".join(files)))
    return lines


def cmd_run(args):
    t0 = time.time()
    better = envprobe.better_interpreter()
    if better and not args.no_reexec:
        os.environ["PAPERTRACE_REEXEC"] = "1"
        argv = [better, os.path.abspath(sys.argv[0])] + sys.argv[1:]
        try:
            if os.name == "posix":
                os.execv(better, argv)
            else:
                import subprocess
                return subprocess.call(argv)
        except OSError:
            pass
    out, work = _dirs(args)
    env = envprobe.probe()
    case_info = contract.find_case(args.input)
    case = case_info.get("case") or {}
    task_text = case_info.get("task_text", "")
    log_lines = []

    def log(line):
        log_lines.append(line)

    def finish(doc, artifacts, pdfs, other_docs=None, notes=()):
        res, rep = result_mod.build_result(case_info, doc, artifacts, env, other_docs)
        rep["parse_status"] = doc["status"]
        rep["parse_reason"] = doc["status_reason"]
        fields, _k, _r = contract.contract_of(case)
        for f in fields:
            canon = result_mod.meaning(f.name)[0]
            if canon == "status":
                rep["status_field"] = f.name
                rep["status_spec"] = f.spec
            elif canon == "status_reason":
                rep["status_reason_field"] = f.name
        refresh_status(res)
        write_json(os.path.join(out, "result.json"), res)
        return res

    # an honest partial result first: it is replaced when parsing completes
    early = stub_doc(None, "parsing has started; this file is replaced when the run completes", "in_progress")
    early["status"] = "partial"
    early["uncertainty"][0]["severity"] = "warning"
    finish(early, {"result_json": os.path.join(out, "result.json")}, [])

    extra = [args.pdf] if args.pdf else None
    pdfs, pdf_notes = contract.find_pdfs(case, case_info.get("input_dir"), extra)
    if not pdfs:
        seen = []
        d = case_info.get("input_dir")
        if d and os.path.isdir(d):
            for root, _dirs2, files in os.walk(d):
                for f in sorted(files)[:40]:
                    seen.append(os.path.relpath(os.path.join(root, f), d).replace("\\", "/"))
        reason = "no PDF was found for this case; files in the input folder: %s" % (", ".join(seen[:30]) or "none")
        doc = stub_doc(None, reason, "no_pdf", "check where the case material is and pass it with --pdf PATH")
        res = finish(doc, {"result_json": os.path.join(out, "result.json")}, [], notes=pdf_notes)
        _write_state(work, out, case_info, None)
        for line in _report_lines(res, doc, case_info, out, ["result.json"], {}, [], pdf_notes):
            print(line)
        print("NEXT: locate the PDF, then run again with --pdf PATH")
        return 3

    password = args.password or contract.password_of(case, task_text)
    hint = task_text[:3000] + " " + json.dumps(case, ensure_ascii=False)[:2000]
    docs = []
    budget = float(args.time_budget)
    from .pipeline import parse_pdf
    for n, path in enumerate(pdfs[:5]):
        left = budget - (time.time() - t0)
        share = max(30.0, left / max(1, len(pdfs[:5]) - n) - 20.0)
        try:
            doc = parse_pdf(path, work, password=password, backend=args.backend, time_budget=share,
                            hint_text=hint, log=log, allow_ocr=not args.no_ocr)
            if _is_encrypted(doc) and not args.password:
                # the password may stand in a note beside the material: each one that a file states is tried
                for word, where in contract.passwords_in_folder(case_info.get("input_dir"), skip=(path,)):
                    if word == password:
                        continue
                    again = parse_pdf(path, work, password=word, backend=args.backend, time_budget=share,
                                      hint_text=hint, log=log, allow_ocr=not args.no_ocr)
                    if not _is_encrypted(again):
                        doc, password = again, word
                        pdf_notes.append("the PDF is encrypted; it opened with the password that %s states" % where)
                        break
        except Exception as exc:        # never leave the case without a result
            tb = traceback.format_exc().strip().splitlines()
            doc = stub_doc(path, "internal error while parsing: %s: %s" % (type(exc).__name__, exc), "internal_error",
                           "run again with --backend poppler or --backend pdfminer; report the trace in run_log.txt")
            log("TRACEBACK " + " | ".join(tb[-6:]))
        docs.append((path, doc))

    primary_path, primary = docs[0]
    artifacts = {"result_json": os.path.join(out, "result.json")}
    files = ["result.json"]
    try:
        paths = write_artifacts(primary, out)
        artifacts.update({"document_json": paths["document_json"], "document_md": paths["document_md"],
                          "evidence_index": paths["evidence_index"]})
        files += ["document.json", "document.md", "evidence_index.md"]
        if paths.get("table_files"):
            artifacts["tables"] = paths["table_files"]
            files.append("tables/ (%d tables as .md .html .csv)" % len(paths["table_files"]))
    except Exception as exc:
        log("artifacts not written: %s: %s" % (type(exc).__name__, exc))
    other_docs = []
    for k, (path, doc) in enumerate(docs[1:], 2):
        sub = os.path.join(out, "doc-%d" % k)
        try:
            write_artifacts(doc, sub)
        except Exception as exc:
            log("artifacts of %s not written: %s" % (path, exc))
        other_docs.append({"file": os.path.basename(path), "status": doc["status"], "status_reason": doc["status_reason"],
                           "summary": contract.summary_of(doc), "artifacts": "doc-%d/" % k})
    if not args.no_overlays and primary["status"] != "failed" and budget - (time.time() - t0) > 45:
        try:
            from .overlay import write_overlays
            ov, note = write_overlays(primary_path, primary, out, password=password,
                                      deadline=t0 + budget - 20)
            if ov:
                artifacts["page_overlays"] = ov
                files.append("pages/ (pictures of %d of %d pages; each block is outlined and labelled, "
                             "\"b12\" on page-008.png is block p8-b12)" % (len(ov), len(primary.get("pages", []))))
            if note:
                primary["uncertainty"].append({"code": "overlays", "severity": "info", "message": note})
        except Exception as exc:
            log("overlays not written: %s: %s" % (type(exc).__name__, exc))
    artifacts["run_log"] = os.path.join(out, "run_log.txt")
    files.append("run_log.txt")
    res = finish(primary, artifacts, pdfs, other_docs, pdf_notes)
    # the other output files the case names: those whose names say what they hold are written at once
    asked = list(res["contract_report"].get("named_files") or [])
    asked += [n for n in contract.files_named_in_task(task_text, case_info.get("input_dir")) if n not in asked]
    if asked and primary["status"] != "failed":
        res["contract_report"]["named_files"] = asked
        try:
            made, _left = write_named(primary, out, _missing_files(asked, out))
        except Exception as exc:
            made = []
            log("named files not written: %s: %s" % (type(exc).__name__, exc))
        if made:
            res["contract_report"]["files_written"] = [[name, what] for name, what in made]
            files.extend(name for name, _what in made)
        write_json(os.path.join(out, "result.json"), res)
    with open(os.path.join(out, "run_log.txt"), "w", encoding="utf-8") as fh:
        fh.write("PaperTrace %s\n" % __version__)
        fh.write("environment: %s\n" % json.dumps(env, ensure_ascii=False))
        for path, doc in docs:
            fh.write("\n== %s ==\n" % path)
            fh.write("\n".join(doc.get("log", [])) + "\n")
        fh.write("\n".join(log_lines) + "\n")
    _write_state(work, out, case_info, primary_path)
    # the questions of the task beside what they name in the parse, and a file to write the answers into
    sheet, sheet_file = None, None
    if primary["status"] != "failed":
        try:
            sheet = tasksheet.build(primary, res, task_text)
        except Exception as exc:            # the sheet is a help, never a reason to fail a run
            log_lines.append("questions not matched with the parse: %s: %s" % (type(exc).__name__, exc))
    if sheet:
        info = {"count": len(sheet["questions"]), "field": sheet["field"], "keys": sheet["keys"]}
        if sheet["field"]:
            sheet_file, _fresh = tasksheet.write_template(sheet, work)
            info["file"] = sheet_file
        res["contract_report"]["questions"] = info
        write_json(os.path.join(out, "result.json"), res)
    elif primary["status"] == "failed" and _answers_for_unread(res, primary, task_text):
        write_json(os.path.join(out, "result.json"), res)
    for line in _report_lines(res, primary, case_info, out, files, {}, [p for p, _ in docs], pdf_notes):
        print(line)
    whole_task = bool(task_text.strip()) and len(task_text) <= TASK_IN_FULL
    if whole_task:
        # the task as it is written, so that reading it costs no request of its own
        print("task.md in full (%d characters):" % len(task_text))
        print(task_text.rstrip())
        print("(end of task.md)")
    elif task_text.strip():
        print("task.md is %d characters long; this is its start, read the file for the rest: %s" % (
            len(task_text), snippet(task_text, 1500)))
    if sheet:
        for line in tasksheet.sheet_lines(sheet, budget=tasksheet.SHEET_BUDGET):
            print(line)
    if primary["status"] == "failed":
        # nothing of the PDF could be read, and failed with its reason is the result (D32): it is finalized here,
        # so that a model that stops after the report still leaves a final result (gpt-6-luna stopped after three
        # requests in the case of an encrypted PDF without its password)
        print("finalize, done by run because nothing of the PDF could be read:")
        cmd_finalize(args)
    for line in _next_lines(res, whole_task, sheet, sheet_file, primary, case_info, pdfs, work):
        print(line)
    return 0 if primary["status"] != "failed" else 3


def _answers_for_unread(res, doc, task_text):
    """When nothing of the PDF could be read, each question of the task has one honest answer: it cannot be
    determined, and why. The program writes that, so that a failed case is complete in shape without the
    agent composing a file, and so that nothing is answered from memory. Returns the number of answers."""
    questions, intro = tasksheet.find_questions(task_text)
    field = tasksheet.answer_field(res, intro)
    if not questions or not field or not result_mod._still_empty(res, field):
        return 0
    spec = next((f.get("contract_says") for f in res["contract_report"].get("fields") or () if f["field"] == field), None)
    qkey, akey, ekey, extra = tasksheet.item_keys(intro, field, spec)
    reason = doc.get("status_reason") or "the PDF could not be read"
    said = "cannot be determined: %s" % reason
    if cjk_ratio(task_text) > 0.15:
        said = "无法判断 (cannot be determined): %s" % reason
    items = []
    for q in questions:
        item = {qkey: q["text"], akey: said, ekey: ["no page of the PDF could be read: %s" % reason]}
        for k in extra:
            item[k] = ""
        items.append(item)
    result_mod.apply_set(res, doc, field, items, by="program", quote=False,
                         note="nothing of the PDF could be read, so no question can be answered from it")
    res["contract_report"]["questions"] = {"count": len(questions), "field": field, "keys": [qkey, akey, ekey] + extra}
    refresh_status(res)
    return len(items)


def _is_encrypted(doc):
    return doc.get("status") == "failed" and any(u.get("code") == "encrypted" for u in doc.get("uncertainty", ()))


def _pt():
    """The command that runs this program, as the agent types it."""
    return "python3 %s" % os.path.abspath(sys.argv[0]).replace("\\", "/")


def _next_lines(res, whole_task, sheet, sheet_file, doc=None, case_info=None, pdfs=(), work="/app/work"):
    """What to do after `run`, in order, one tool call each. A weak model follows the last lines it reads."""
    pt = _pt()
    pending = res["contract_report"].get("needs_agent", [])
    if doc is not None and doc.get("status") == "failed":
        # nothing could be read: say what may still help, and that failed with its reason is a result
        lines = ["NEXT, in this order (nothing of the PDF could be read; the result says so and why):"]
        if _is_encrypted(doc):
            others = []
            d = (case_info or {}).get("input_dir")
            if d and os.path.isdir(d):
                for root, _dirs, files in os.walk(d):
                    for f in sorted(files):
                        path = os.path.join(root, f)
                        if path not in pdfs and f not in ("case.json", "task.md"):
                            others.append(os.path.relpath(path, d).replace("\\", "/"))
            lines.append(" 1. The PDF is encrypted. No password that opens it stands in task.md, in case.json or in a "
                         "text file of the case folder%s. Only if the task gives one in another way: "
                         "`%s run --password VALUE`." % (
                             " (other files there: %s)" % ", ".join(others[:8]) if others else "", pt))
        else:
            lines.append(" 1. Read the line `reason:` at the top. Only if the case means another file: "
                         "`%s run --pdf PATH`." % pt)
        lines.append(" 2. Otherwise nothing: run has finalized the result above (FINAL OK, status failed), the honest "
                     "result. After `run --password` or `run --pdf`, run `%s finalize` again. Fill no field from "
                     "memory or from the labels of case.json." % pt)
        lines.append(" 3. Answer in a few lines: the status failed, the reason, and what a person has to supply.")
        return lines
    lines = ["NEXT, in this order (the commands are complete: copy them):"]
    if sheet and sheet_file and sheet["field"]:
        akey, ekey = sheet["keys"][1], sheet["keys"][2]
        path = sheet_file.replace("\\", "/")
        n = len(sheet["questions"])
        lines.append(" 1. Edit %s with your file tool. It holds the %s; under each, \"%s\" is empty and "
                     "\"%s\" names what the question names. Write every \"%s\", in the language of task.md."
                     % (path, "one question" if n == 1 else "%d questions" % n, akey, ekey, akey))
        # examples with ids of this paper: an id made up for the sake of an example would be copied
        ids = [i for q in sheet["questions"] for i in q["ids"]]
        whole = next((i for i in ids if re.match(r"^(e|r|fn)\d+$", i)), None) or \
            next((i for i in ids if re.match(r"^p\d+-b\d+$", i)), None)
        table = next((i for i in ids if re.match(r"^t\d+$", i)), None)
        cell = re.match(r"^(t\d+) r(\d+) c(\d+)$", next(
            (i for i in ids if re.match(r"^t\d+ r\d+ c[2-9]$", i)), None) or "")
        shown = []
        if whole:
            shown.append("[[%s]] becomes the text of %s" % (whole, whole))
        if cell:
            shown.append("[[%s]] the cell in row %s, column %s of %s" % (cell.group(0), cell.group(2), cell.group(3),
                                                                      cell.group(1)))
        lines.append("    - Words, numbers and formulas of the paper are not typed: write [[id]] in the answer and the "
                     "program puts the text in%s." % (": " + ", ".join(shown) if shown else ""))
        # a paragraph is long: the words that are wanted, not the whole of it
        para = None
        for i in ids:
            m = re.match(r"^(p\d+-b\d+)(?:\s*:\s*(.+))?$", i, re.S)
            block = next((b for b in (doc or {}).get("blocks", ()) if b["id"] == m.group(1)), None) if m else None
            words = (block.get("text") or "").split() if block is not None else []
            if block is None or len(block["text"]) <= 240 or len(words) < 6:
                continue
            said = (m.group(2) or "").strip().lower()
            at = next((k for k, w in enumerate(words) if said and said in w.lower()), None)
            pick = words[max(0, at - 2):at + 1] if at is not None else words[:4]
            para = (m.group(1), " ".join(pick).strip(".,;:"))
            break
        if para and para[1] and not any(ch in para[1] for ch in "[]:\""):
            lines.append("    - Of a long paragraph take only the words you need: [[%s: %s]] puts in these words of %s, "
                         "[[%s]] the whole paragraph." % (para[0], para[1], para[0], para[0]))
        lines.append("    - The ids are in the lines under each question above. Where those lines do not hold the "
                     "answer, look first: `%s table %s`, `%s show ID`, `%s find \"words of the paper\"`." % (
                         pt, table or "ID", pt, pt))
        lines.append("    - Keep the ids under \"%s\" and add the id of every other item an answer rests on; a place "
                     "you only point to is named there, without brackets. What the paper does not say is answered "
                     "\"not reported\", with the words you searched for." % ekey)
        lines.append(" 2. %s set %s --file %s" % (pt, sheet["field"], path))
        others = [f for f in pending if f != sheet["field"]]
        if others:
            lines.append("    Then the other fields under NEEDS YOU (%s): `%s set FIELD --text \"...\" --evidence ID` or "
                         "`--file PATH`." % (", ".join(others), pt))
        lines.append(" 3. %s finalize" % pt)
        lines.append("    It must print FINAL OK. If it prints NOT FINAL, do what it lists, then run it again.")
        lines.append(" 4. Answer in a few lines: the status, what was parsed, the limits. Change no file after FINAL OK.")
        return lines
    lines.append(" 1. %s and compare what they ask with what result.json holds (keys: %s). `%s get` says what "
                 "each holds." % ("task.md is printed above in full; read case.json" if whole_task
                                  else "read task.md and case.json in full",
                                  ", ".join(k for k in res if k not in ("contract_report", "finalized")), pt))
    if pending:
        lines.append(" 2. Fill each field under NEEDS YOU (%s), one command for each field. Where the lines under "
                     "the field do not hold the value, look first: `%s find \"words\"`, `%s show ID`, `%s table ID`."
                     % (", ".join(pending), pt, pt, pt))
        lines.append("    - A short value:  %s set %s --text \"the value\" --evidence ID,ID" % (pt, pending[0]))
        lines.append("    - A list or an object: write it as JSON into a file with your file tool, then "
                     "%s set %s --file %s/%s.json" % (pt, pending[0], work.replace("\\", "/").rstrip("/"),
                                                        re.sub(r"[^\w\-]+", "_", pending[0])))
        lines.append("    - What the paper does not state:  %s set %s --not-reported \"what was searched\"" % (
            pt, pending[0]))
        lines.append("    - Ids of the parse are the evidence: after --evidence, or inside a JSON value under "
                     "\"evidence\": [\"ID\", \"ID\"]. In a text, [[ID]] becomes the text of that item: quote "
                     "numbers and formulas that way, do not retype them.")
    else:
        lines.append(" 2. Every contract field is filled. Only if task.md asks for something the result lacks: "
                     "`%s set FIELD --text \"...\" --evidence ID`." % pt)
    lines.append(" 3. %s finalize" % pt)
    lines.append("    It must print FINAL OK. If it prints NOT FINAL, do what it lists, then run it again.")
    lines.append(" 4. Answer in a few lines: the status, what was parsed, the limits. Change no file after FINAL OK.")
    return lines


def cmd_questions(args):
    """Print the questions of task.md beside what they name in the parse: all of them, or those given."""
    state = _load_state(args)
    doc = _load_doc(state)
    rpath = os.path.join(state["output"], "result.json")
    if doc is None or not os.path.isfile(rpath):
        if doc is not None:
            print("result.json not found in %s: run `pt.py run` first" % state["output"])
        return 2
    res = _read_json(rpath)
    task_text = ""
    if state.get("task_path") and os.path.isfile(state["task_path"]):
        with open(state["task_path"], "r", encoding="utf-8", errors="replace") as fh:
            task_text = fh.read()
    sheet = tasksheet.build(doc, res, task_text)
    if not sheet:
        print("no list of questions was recognised in task.md; read it and fill the fields under NEEDS YOU "
              "(`%s get` lists the fields)" % _pt())
        return 0
    only = [int(n) for n in args.numbers if str(n).isdigit()]
    for line in tasksheet.sheet_lines(sheet, only=only):
        print(line)
    if sheet["field"]:
        path, fresh = tasksheet.write_template(sheet, state["work"])
        print("the file to fill: %s (%s); then `%s set %s --file %s`" % (
            path.replace("\\", "/"), "written now" if fresh else "it holds answers already and was left as it is",
            _pt(), sheet["field"], path.replace("\\", "/")))
    return 0


def _write_state(work, out, case_info, pdf):
    state = {"output": out, "work": work, "case_path": case_info.get("case_path"),
             "task_path": case_info.get("task_path"), "input_dir": case_info.get("input_dir"), "pdf": pdf}
    try:
        write_json(_state_path(work), state)
    except OSError:
        pass


def _load_doc(state):
    p = os.path.join(state["output"], "document.json")
    if not os.path.isfile(p):
        print("document.json not found in %s: run `pt.py run` first" % state["output"])
        return None
    return _read_json(p)


def cmd_find(args):
    state = _load_state(args)
    doc = _load_doc(state)
    if doc is None:
        return 2
    query = " ".join(args.query).strip()
    if not query:
        print("give some words to look for")
        return 2
    rx = None
    if args.regex:
        try:
            rx = re.compile(query, re.I)
        except re.error as exc:
            print("bad regular expression: %s" % exc)
            return 2
    # a letter of a mathematical style is found by its plain letter: "E[v" finds the E of expectations. Signs
    # that look alike and are typed one for the other count as the same: the two double bars of a norm, the
    # two forms of epsilon, minus and hyphen, the tilde of an address, curly and straight quotes
    key = typed_key
    low_query = key(query).lower()
    tokens = [t for t in re.split(r"\s+", low_query) if t]
    # the plural of a word stands by itself as the word does: "dataset" finds "datasets" among the first hits
    plural = r"(?:e?s|['\u2019]s)?" if low_query[-1:].isalpha() else ""
    whole = re.compile(r"(?<![^\W_])%s%s(?![^\W_])" % (re.escape(low_query), plural))
    owner = _owners(doc)
    hits = []

    def look(text):
        """(score, position) of the query in a text, or None. 4: the words as typed, standing by themselves;
        3: the same inside longer words, or a match of the expression; below 3: the words somewhere."""
        if not text:
            return None
        low = key(text).lower()
        if rx is not None:
            m = rx.search(key(text))
            return (3.0, m.start()) if m else None
        m = whole.search(low)
        if m:
            return 4.0, m.start()
        if low_query in low:
            return 3.0, low.index(low_query)
        got = [t for t in tokens if t in low]
        if got and len(tokens) > 1 and (len(got) == len(tokens) or args.any):
            return len(got) / float(len(tokens)), low.index(got[0])
        return None

    for b in doc["blocks"]:
        if args.role and b["role"] != args.role:
            continue
        if args.page and b["page"] != args.page:
            continue
        # the text as it reads ("128^{2}") and the characters as stored ("1282"): either may be what is typed
        found = [(f, text) for f, text in ((look(text), text) for text in (b["text"], b.get("plain"))) if f]
        if found:
            (score, pos), text = max(found, key=lambda ft: ft[0][0])
            hits.append((score, b["order"], b, pos, text))
    if not args.role or args.role in ("table", "table cell"):
        for t in doc["tables"]:
            if args.page and t["page"] != args.page:
                continue
            for c in t["cells"]:
                found = [f for f in (look(c["text"]), look(c.get("plain"))) if f and f[0] >= 3.0]
                if found:
                    cell = {"id": "%s r%d c%d" % (t["id"], c["row"], c["col"]), "page": t["page"],
                            "role": "cell of %s" % (t["label"] or t["id"]), "bbox": c["bbox"]}
                    hits.append((max(f[0] for f in found) - 0.5, 10 ** 6, cell, 0, c["text"]))
    if not args.role:
        # what is on the page without being part of the text: words inside a figure, running heads, text
        # that runs up a margin. A search that finds nothing has then looked there as well
        extra = [({"id": f["id"], "page": f["page"], "role": "words inside %s" % (f["label"] or f["id"]),
                   "bbox": f["bbox"]}, " | ".join([f.get("text_in_figure") or ""] + list(f.get("rotated_text") or ())))
                 for f in doc.get("figures", ()) if not f.get("table_id")]
        extra += [({"id": f["id"], "page": f["page"], "role": "%s, kept out of the text" % f["kind"],
                    "bbox": f["bbox"]}, f["text"]) for f in doc.get("furniture", ())]
        extra += [({"id": "margin text", "page": m["page"], "role": "text in the margin, kept out of the text",
                    "bbox": m["bbox"]}, m["text"]) for m in doc.get("margin_text", ())]
        for item, text in extra:
            if args.page and item["page"] != args.page:
                continue
            f = look(text)
            if f and f[0] >= 3.0:
                hits.append((f[0] - 0.75, 2 * 10 ** 6, item, f[1], text))
    hits.sort(key=lambda h: (-h[0], h[1]))
    if rx is not None:
        said = "%d with a match of the expression" % len(hits)
    else:
        alone = sum(1 for h in hits if h[0] >= 3.25)
        inside = sum(1 for h in hits if 2.25 <= h[0] < 3.25)
        rest = len(hits) - alone - inside
        said = "%d with %s standing by %s" % (alone, "the word" if len(tokens) == 1 else "the words in a row",
                                             "itself" if len(tokens) == 1 else "themselves")
        if inside:
            said += ", %d with it inside a longer word" % inside
        if rest:
            said += ", %d with %s the words somewhere" % (rest, "some of" if args.any else "all")
    print("%d %s for '%s': %s%s" % (
        len(hits), "match" if len(hits) == 1 else "matches", query, said,
        "" if len(hits) <= args.limit else "; the first %d are shown, --limit N shows more" % args.limit))
    if not hits:
        print("searched: %d blocks, the cells of %d tables, the words inside %d figures, %d rows of page furniture "
              "and %d of margin text%s; capitals and small letters count as the same" % (
                  len(doc["blocks"]), len(doc["tables"]), len(doc.get("figures", ())), len(doc.get("furniture", ())),
                  len(doc.get("margin_text", ())),
                  " (narrowed to role %s)" % args.role if args.role else ""))
    for score, _o, b, pos, text in hits[:args.limit]:
        text = " ".join(text.split())
        a = max(0, pos - 70)
        ctx = ("..." if a else "") + text[a:pos + 170] + ("..." if pos + 170 < len(text) else "")
        ident = b["id"] if b["id"] not in owner else "%s (%s)" % (b["id"], owner[b["id"]])
        print("%s | p%d | %s | bbox %s | %s" % (ident, b["page"], b["role"],
                                               ",".join("%.0f" % v for v in b["bbox"]), ctx))
    return 0


def _owners(doc):
    """{block id: the id of the table, figure, equation, algorithm, footnote or reference that it holds}."""
    owner = {}
    for b in doc["blocks"]:
        for key in ("table_id", "figure_id", "equation_id", "algorithm_id"):
            if b.get(key):
                owner.setdefault(b["id"], b[key])
    for kind in ("footnotes", "references", "equations", "algorithms"):
        for it in doc.get(kind, ()):
            for bid in [it.get("block_id")] + list(it.get("block_ids") or ()) + \
                    [c.get("block_id") for c in it.get("continued") or ()]:
                if bid:
                    owner.setdefault(bid, it["id"])
    return owner


_KINDS = {"tables": "tables", "table": "tables", "figures": "figures", "figure": "figures",
          "equations": "equations", "equation": "equations", "formulas": "equations", "algorithms": "algorithms",
          "algorithm": "algorithms", "footnotes": "footnotes", "references": "references", "sections": "sections",
          "furniture": "furniture", "notes": "uncertainty", "uncertainty": "uncertainty"}
def _resolve(doc, ident):
    """The id that a printed label stands for: "Table 3", "Figure 2", "Algorithm 1", "eq 8" or "(8)",
    "section 3.1", "ref 16", "footnote 4". None when nothing is printed under that label."""
    return result_mod.label_id(doc, ident)


_SOUGHT = {
    "footnotes": "a block in type smaller than the text, in the lower half of a page, that begins with a raised "
                 "number or sign or stands under a short rule",
    "tables": "rows of cells between horizontal rules, or aligned rows beside a caption that begins with Table",
    "figures": "a picture or a drawing on the page, or a caption that begins with Figure or Fig.",
    "equations": "a formula on a line of its own, set apart from the text, with or without a number at the edge",
    "algorithms": "the lines under or over a caption that begins with Algorithm",
    "references": "the entries after a heading such as References or Bibliography",
    "furniture": "a row in the top or bottom margin that repeats from page to page, a page number, or the note "
                 "of a conference in the margin of the first page",
}


def _print_list(doc, kind, max_chars):
    """One line for each item of a kind: what there is, under which id, and where."""
    items = doc.get(kind, [])
    print("%d %s" % (len(items), "notes of the parse" if kind == "uncertainty" else kind))
    if not items and kind in _SOUGHT:
        # what the parse takes for one of these: an empty list is then something a reader can judge
        pages = (doc.get("source") or {}).get("pages")
        print("none found on the %s pages. The parse takes for one: %s. An empty list is right when the paper has "
              "none" % (pages, _SOUGHT[kind]))
    if kind == "furniture":
        for m in doc.get("margin_text") or ():
            if m.get("in_margin", True):
                print("margin text (kept out of the text) | page %s | %s" % (m.get("page"), snippet(m.get("text", ""), 150)))
    for it in items:
        if kind == "uncertainty":
            where = "page %s" % it["page"] if it.get("page") else ""
            ids = it.get("ids") or ([it["id"]] if it.get("id") else [])
            print("%s %s%s%s: %s" % ("!" if it["severity"] in ("blocker", "warning") else "i", it["code"],
                                    " (%s)" % where if where else "",
                                    " [%s]" % ", ".join(str(i) for i in ids) if ids else "", it["message"]))
            continue
        if kind == "equations":
            head = "(%s)" % it["number"] if it.get("number") else "no number"
            more = ", continues %s" % it["continues"] if it.get("continues") else ""
            text = it["text"].replace("\n", " // ")
        elif kind == "sections":
            head, more = ("%s%s" % ("  " * (it["level"] - 1), it["number"])).rstrip() or "-", ""
            text = it["title"]
        elif kind == "furniture":
            head, more, text = it["kind"], "", it["text"]
        elif kind == "footnotes":
            head, more, text = "mark %s" % (it.get("mark") or "none"), "", it["text"]
        elif kind == "references":
            head, more, text = "[%s]" % it["label"] if it.get("label") else "-", "", it["text"]
        else:
            head = it.get("label") or "no label"
            more = ", %d x %d" % (it["n_rows"], it["n_cols"]) if kind == "tables" else \
                ", %d steps" % len(it.get("steps", ())) if kind == "algorithms" else ""
            text = it.get("caption") or ""
        print("%s | %s | page %s%s | %s" % (it["id"], head, it.get("page"), more, snippet(" ".join(text.split()), 150)))
    if kind == "equations" and items:
        print("the id of an equation is its place in the paper, not its printed number: quote formula (8) from the "
              "line that says (8), or with `show \"eq 8\"`")


def _print_item(doc, ident, max_chars):
    blocks = {b["id"]: b for b in doc["blocks"]}
    if ident in blocks:
        b = blocks[ident]
        print("[%s] page %d | role %s | column %s | bbox %s | read by %s" % (
            b["id"], b["page"], b["role"], b["column"], b["bbox"], b.get("method")))
        print("basis: %s" % b.get("basis", ""))
        for k in ("section", "level", "number", "label", "table_id", "figure_id", "equation_id", "algorithm_id",
                  "run_in_heading", "continues_in", "continued_from", "ocr_confidence"):
            if k in b:
                print("%s: %s" % (k, b[k]))
        held = _owners(doc).get(b["id"])
        if held and held not in (b.get("table_id"), b.get("figure_id"), b.get("equation_id"), b.get("algorithm_id")):
            print("holds: %s" % held)
        text = b["text"]
        print(text[:max_chars] + ("... [%d more characters]" % (len(text) - max_chars) if len(text) > max_chars else ""))
        if b.get("plain"):
            print("plain (the characters as the PDF stores them, raised and lowered parts not marked): %s"
                  % snippet(b["plain"], 300))
        return True
    for kind in ("tables", "figures", "equations", "algorithms", "footnotes", "references", "sections"):
        for it in doc.get(kind, ()):
            if it["id"] != ident:
                continue
            if kind == "tables":
                print(_table_head(it))
                print("caption: %s" % it["caption"])
                print(it["markdown"][:max_chars])
                for issue in it["issues"]:
                    print("check: %s" % issue)
                _print_groups(it)
            elif kind == "algorithms":
                steps = it.get("steps") or []
                print("[%s] %s | page %d | block %s | bbox %s | %d steps" % (
                    it["id"], it.get("label") or "no label", it["page"], it["block_id"], it["bbox"], len(steps)))
                print("caption: %s" % (it.get("caption") or "none found"))
                indents = it.get("step_indents") or [0] * len(steps)
                unit = min([v for v in indents if v > 0.5] or [1.0])
                total = 0
                for n, step in enumerate(steps, 1):
                    # set in as the page sets it in: two spaces for each level of the smallest indent
                    line = "  step %d: %s%s" % (n, "  " * int(round(indents[n - 1] / unit)), step)
                    total += len(line)
                    if total > max_chars:
                        print("  ... [%d more steps; --max-chars N shows more]" % (len(steps) - n + 1))
                        break
                    print(line)
                print("one step as evidence: \"%s step N\", N as numbered here (the place in the float, not a "
                      "number printed in the line); the whole float: \"%s\"" % (it["id"], it["id"]))
                print("basis: %s" % it["basis"])
            elif kind == "equations":
                n_lines = it["text"].count("\n") + 1
                structure = it["structure"]
                if n_lines > 1 and structure == "written on one line":
                    # a formula of two printed lines stays two lines: each is written on one line of text
                    structure = "%d lines, each written on one line of text" % n_lines
                print("[%s] %s | page %d | block %s | bbox %s | %s" % (
                    it["id"], "equation (%s)" % it["number"] if it.get("number") else "displayed formula without a number",
                    it["page"], it["block_id"], it["bbox"], structure))
                print(it["text"][:max_chars])
                if it.get("plain"):
                    print("plain (the same characters without the script marks): %s" % snippet(it["plain"], 300))
                if it.get("continues"):
                    first = next((e for e in doc["equations"] if e["id"] == it["continues"]), None)
                    print("continues %s, which holds the left side: %s" % (
                        it["continues"], snippet(first["text"].split("\n")[0], 200) if first else ""))
                # the rows as they are printed, from top to bottom: what the one-line form was written from
                rows = [(n, r["text"]) for n, ln in enumerate((blocks.get(it["block_id"]) or {}).get("lines", ()), 1)
                        for r in ln.get("rows") or ()]
                if rows:
                    print("printed rows (numerators and upper limits over their line, denominators and lower "
                          "limits under it):")
                    for n, text in rows[:24]:
                        print("  line %d: %s" % (n, text))
                print("basis: %s" % it["basis"])
            elif kind == "sections":
                print("[%s] %s %s | level %d | page %d | block %s" % (it["id"], it["number"], it["title"], it["level"],
                                                                     it["page"], it["block_id"]))
                print("basis: %s" % it["basis"])
                by_id = {s["id"]: s for s in doc["sections"]}
                kids = [by_id[c] for c in it.get("children") or () if c in by_id]
                if kids:
                    print("subsections: %s" % "; ".join("%s %s %s (page %d)" % (k["id"], k["number"], k["title"], k["page"])
                                                        for k in kids))
                # the text under a heading can be long: its start is shown, the blocks are named for `show`
                max_chars = min(max_chars, 1200) if max_chars == SHOW_DEFAULT else max_chars
                total = 0
                for bid in it["block_ids"]:
                    b = blocks.get(bid)
                    if b is None or b["role"] in ("table", "figure"):
                        continue
                    t = "(%s) %s" % (bid, b["text"])
                    if total + len(t) > max_chars:
                        rest = it["block_ids"][it["block_ids"].index(bid):]
                        print("... [section text continues: %d more blocks, %s to %s; --max-chars N shows more]" % (
                            len(rest), rest[0], rest[-1]))
                        break
                    print(t)
                    total += len(t)
            elif kind == "figures":
                cap = it.get("caption_evidence") or {}
                print("[%s] %s | page %d | bbox %s | graphic: %s" % (
                    it["id"], it.get("label") or "no label", it["page"], it["bbox"], it.get("graphic")))
                print("caption%s: %s" % (" (block %s)" % cap["block_id"] if cap.get("block_id") else "",
                                         it.get("caption") or "none found"))
                if it.get("table_id"):
                    print("its cells are those of table %s" % it["table_id"])
                inside = it.get("text_in_figure") or ""
                if inside:
                    print("words inside the figure: %s%s" % (inside[:600], " ... [%d more characters]"
                                                             % (len(inside) - 600) if len(inside) > 600 else ""))
                if it.get("rotated_text"):
                    print("labels that run up the page: %s" % " | ".join(it["rotated_text"]))
            elif kind == "footnotes":
                print("[%s] footnote, mark %s | page %d | block %s | bbox %s" % (
                    it["id"], it.get("mark") or "none", it["page"], it.get("block_id"), it["bbox"]))
                print(it["text"][:max_chars])
                if it.get("plain"):
                    print("plain (the characters as the PDF stores them): %s" % snippet(it["plain"], 300))
                if it.get("continued"):
                    print("goes on in: %s" % ", ".join(str(c.get("block_id") or c) if isinstance(c, dict) else str(c)
                                                       for c in it["continued"]))
                if it.get("referenced_from"):
                    print("referred to from: %s" % ", ".join(it["referenced_from"]))
                print("basis: %s" % it.get("basis", ""))
            elif kind == "references":
                print("[%s] reference %s | page %d | blocks %s | bbox %s" % (
                    it["id"], "[%s]" % it["label"] if it.get("label") else "without a label", it["page"],
                    ", ".join(it.get("block_ids") or ()), it["bbox"]))
                print(it["text"][:max_chars])
                bits = ["%s %s" % (k, it[k]) for k in ("year", "doi", "arxiv") if it.get(k)]
                if bits:
                    print("found in it: %s" % ", ".join(bits))
            else:
                view = {k: v for k, v in it.items() if k not in ("evidence",)}
                shown = json.dumps(view, ensure_ascii=False)
                print("[%s] %s%s" % (it["id"], shown[:max_chars],
                                     "... [%d more characters]" % (len(shown) - max_chars) if len(shown) > max_chars else ""))
                print("evidence: %s" % json.dumps(it.get("evidence"), ensure_ascii=False))
            return True
    for f in doc["furniture"]:
        if f["id"] == ident:
            print("[%s] %s" % (ident, json.dumps(f, ensure_ascii=False)))
            return True
    return False


def cmd_show(args):
    state = _load_state(args)
    doc = _load_doc(state)
    if doc is None:
        return 2
    code = 0
    for ident in args.ids:
        kind = _KINDS.get(ident.lower())
        if kind:
            _print_list(doc, kind, args.max_chars)
        elif not _print_item(doc, ident, args.max_chars):
            target = _resolve(doc, ident)
            if target:
                print("%s is %s" % (ident, target))
                _print_item(doc, target, args.max_chars)
            else:
                print("unknown id: %s (block ids look like p3-b12; also t1, f2, e3, a1, fn1, r10, s4; a printed "
                      "label in quotes: \"Table 3\", \"eq 8\", \"section 3.1\"; a kind lists all of it: equations, "
                      "tables, figures, algorithms, footnotes, references, sections, furniture, notes)" % ident)
                code = 1
        print("")
    return code


def _table_head(t):
    """Which table this is, where, and what its confidence rests on."""
    how = {"high": "columns bounded by vertical rules", "medium": "columns from the white space shared by the rows",
           "low": "few rows or many empty cells: check it", "none": "its cells were not read"}.get(t["confidence"], "")
    block = (t.get("evidence") or {}).get("block_id")
    return "[%s] %s%s | page %d%s | bbox %s | %d rows x %d columns | header rows %d | %s | confidence %s%s" % (
        t["id"], t["label"] or "no label", " (a table that its caption calls a figure)" if t.get("captioned_as") else "",
        t["page"], ", block %s" % block if block else "", t["bbox"], t["n_rows"], t["n_cols"], t["header_rows"],
        t["source"], t["confidence"], " (%s)" % how if how else "")


def _print_groups(t):
    """The rows that only name a group of rows, and the cells in bold type, in two lines."""
    groups = t.get("row_groups") or []
    if groups:
        print("row groups (a row that only names the rows under it): %s" % "; ".join(
            "\"%s\" in row %d heads rows %d to %d" % (g["label"], g["row"], g["first_row"], g["last_row"])
            for g in groups))
    heavy = [c for c in t.get("cells", ()) if c.get("bold")]
    if heavy:
        print("in bold type: %s" % ", ".join("r%d c%d %s" % (c["row"], c["col"], c["text"]) for c in heavy[:40])
              + (" ..." if len(heavy) > 40 else ""))


def cmd_get(args):
    """Print one field of result.json, or what each of its fields holds: the result is large, a field is not."""
    state = _load_state(args)
    rpath = os.path.join(state["output"], "result.json")
    if not os.path.isfile(rpath):
        print("result.json not found in %s: run `pt.py run` first" % state["output"])
        return 2
    res = _read_json(rpath)

    def size(v):
        if isinstance(v, list):
            return "list of %d" % len(v)
        if isinstance(v, dict):
            return "object with %d keys" % len(v)
        if isinstance(v, str):
            return "text of %d characters" % len(v)
        return type(v).__name__ if v is not None else "null"

    if not args.field:
        print("result.json: %d fields" % len(res))
        lists = []
        for k, v in res.items():
            shown = json.dumps(v, ensure_ascii=False)
            keys = ""
            if isinstance(v, list) and v and isinstance(v[0], dict):
                names = []
                for item in v[:40]:         # the items of a list need not all have the same keys
                    names.extend(n for n in item if n not in names) if isinstance(item, dict) else None
                keys = " | items have: %s" % ", ".join(names[:16])
                lists.append(k)
            elif isinstance(v, dict) and v:
                keys = " | keys: %s" % ", ".join(list(v)[:14])
            print("%s: %s%s%s | %s" % (k, size(v), " (EMPTY)" if result_mod.is_empty(v) else "", keys, snippet(shown, 110)))
        one = lists[0] if lists else next(iter(res), "FIELD")
        print("one field in full: `get %s`; a part of it: `get %s[0]`; a long one: `--max-chars N` (default %d)" % (
            one, one, GET_DEFAULT))
        return 0
    try:
        value = result_mod.get_path(res, args.field)
    except (KeyError, IndexError, TypeError) as exc:
        print("no such field: %s (%s); fields: %s" % (args.field, exc, ", ".join(res)))
        return 1
    short = [0]
    brief = value if getattr(args, "full", False) else _brief(value, 0, short)
    shown = _compact(json.dumps(brief, ensure_ascii=False, indent=1))
    print("%s: %s%s%s" % (args.field, size(value), " (EMPTY)" if result_mod.is_empty(value) else "",
                          " | %d locators inside are shown as id and page; --full prints the box and snippet of each"
                          % short[0] if short[0] else ""))
    if len(shown) > args.max_chars:
        more = " The items one at a time: `get %s[0]`, `get %s[1]`, ..." % (args.field, args.field) \
            if isinstance(value, list) else ""
        print(shown[:args.max_chars] + "\n... [%d more characters; --max-chars %d shows all.%s]" % (
            len(shown) - args.max_chars, len(shown) + 100, more))
    else:
        print(shown)
    return 0


def _brief(value, depth, count):
    """A value with the locators that lie inside its items written short: "t3 r11 c2 (page 6): 21.43".

    A list of answers with all its boxes is thousands of characters, and what is read in it is the answers.
    The locator that was asked for itself (`get answers[0].evidence`) is printed whole."""
    if isinstance(value, dict):
        if depth >= 2 and "page" in value and "bbox" in value and (value.get("id") or value.get("block_id")):
            ident = str(value.get("id") or value.get("block_id"))
            if "row" in value and "col" in value:
                ident = "%s r%s c%s" % (ident, value["row"], value["col"])
            elif "step" in value:
                ident = "%s step %s" % (ident, value["step"])
            said = value.get("text") or value.get("snippet") or ""
            count[0] += 1
            return "%s (page %s)%s" % (ident, value["page"], ": " + snippet(str(said), 60) if said else "")
        return {k: _brief(v, depth + 1, count) for k, v in value.items()}
    if isinstance(value, list):
        return [_brief(v, depth + 1, count) for v in value]
    return value


_NUMBER_LIST = re.compile(r"\[\s+((?:-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?,\s+)*-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s+\]")


def _compact(text):
    """Indented JSON with each list of numbers on one line: a box is four numbers, not six lines."""
    return _NUMBER_LIST.sub(lambda m: "[" + re.sub(r"\s+", " ", m.group(1)) + "]", text)


def cmd_page(args):
    state = _load_state(args)
    doc = _load_doc(state)
    if doc is None:
        return 2
    info = next((p for p in doc["pages"] if p["page"] == args.number), None)
    if info is None:
        print("no page %d; the document has %d pages" % (args.number, len(doc["pages"])))
        return 1
    print("page %d | %sx%s pt | %s | columns %s | %s" % (info["page"], info["width"], info["height"], info["method"],
                                                         info["columns"], "; ".join(info.get("notes", [])) or "no notes"))
    for b in doc["blocks"]:
        if b["page"] == args.number:
            # --full prints each block whole, to compare a page with its picture in one request
            text = " ".join(b["text"].split()) if getattr(args, "full", False) else snippet(b["text"], 110)
            head = " (opens with the heading \"%s\")" % b["run_in_heading"] if b.get("run_in_heading") else ""
            print("%s | %s | col %s | %s | %s%s" % (b["id"], b["role"], b["column"],
                                                    ",".join("%.0f" % v for v in b["bbox"]), text, head))
    for f in doc["furniture"]:
        if f["page"] == args.number:
            print("%s | %s (kept out of the text) | %s" % (f["id"], f["kind"], snippet(f["text"], 80)))
    for m in doc.get("margin_text", ()):
        if m["page"] == args.number:
            print("margin text (kept out of the text) | %s | %s" % (",".join("%.0f" % v for v in m["bbox"]),
                                                                    snippet(m["text"], 100)))
    return 0


def cmd_outline(args):
    state = _load_state(args)
    doc = _load_doc(state)
    if doc is None:
        return 2
    if not doc["sections"]:
        print("no headings were recognized")
    for s in doc["sections"]:
        print("%s%s  %s %s  (page %d, %s, %d blocks)" % ("  " * (s["level"] - 1), s["id"], s["number"], s["title"],
                                                         s["page"], s["block_id"], len(s["block_ids"])))
    return 0


def cmd_table(args):
    state = _load_state(args)
    doc = _load_doc(state)
    if doc is None:
        return 2
    t = next((t for t in doc["tables"] if t["id"] == args.id or (t["label"] or "").lower() == args.id.lower()), None)
    if t is None:
        print("unknown table %s; tables: %s" % (args.id, ", ".join("%s=%s" % (x["id"], x["label"]) for x in doc["tables"]) or "none"))
        return 1
    if args.format in ("md", "cells"):
        # which table this is, and where: the id for --evidence, the page for the page picture
        print(_table_head(t))
        print("caption: %s" % (t["caption"] or "none found"))
        for note in t.get("notes", ()):
            print("note under the table: %s" % note["text"])
        for issue in t["issues"]:
            print("check: %s" % issue)
        _print_groups(t)
    if args.format == "md":
        print(t["markdown"])
    elif args.format == "html":
        print(t["html"])
    elif args.format == "csv":
        from . import tables as tm
        print(tm.to_csv({"rows": t["rows"]}))
    elif args.format == "cells":
        for c in t["cells"]:
            tags = "".join(tag + " " for tag, on in (("header", c["header"]), ("group label", c.get("group")),
                                                     ("bold", c.get("bold"))) if on)
            print("r%d c%d span %dx%d %s| %s | bbox %s" % (c["row"], c["col"], c["rowspan"], c["colspan"],
                                                          tags, c["text"], c["bbox"]))
    else:
        print(json.dumps(t, ensure_ascii=False, indent=1))
    return 0


_JSON_NOTES = []       # what was mended in a file that was meant as JSON, for the report of `set`
_FENCE = re.compile(r"^\s*```[a-zA-Z]*\s*\n(.*?)\n\s*```\s*$", re.S)
_TRAILING_COMMA = re.compile(r",(\s*[\]}])")


def _escape_inner_quotes(text):
    """JSON in which a quotation mark inside a text was not escaped, with those marks escaped.

    A mark ends a text only where a comma, a colon, a closing bracket or the end follows it; any other
    mark inside a text is part of it: {"answer": "the caption reads "Figure 2" here"}. Line breaks typed
    inside a text become \\n. The result is tried only after the file failed to parse as it stands."""
    out, inside, i, n = [], False, 0, len(text)
    while i < n:
        ch = text[i]
        if not inside:
            out.append(ch)
            inside = ch == '"'
        elif ch == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 1
        elif ch == '"':
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j >= n or text[j] in ",:}]":
                out.append(ch)
                inside = False
            else:
                out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            pass
        elif ch == "\t":
            out.append("\\t")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _json_or_text(raw, name=""):
    """The value of a file: JSON when it is JSON, else its text.

    A file that is meant as JSON and does not parse is not taken as text: a list of answers would become one
    long string in the result. A code fence around it and a comma before a closing bracket are mended; any
    other fault is said with its line, so that it can be mended and set again."""
    text = raw.strip()
    m = _FENCE.match(text)
    if m:
        text = m.group(1).strip()
    meant = text[:1] in "[{" or name.lower().endswith(".json")
    if not meant:
        return raw
    fault = None
    tries = ((text, None), (_TRAILING_COMMA.sub(r"\1", text), "a comma before a closing bracket was dropped"),
             (_TRAILING_COMMA.sub(r"\1", _escape_inner_quotes(text)),
              "quotation marks or line breaks inside a text were not escaped and were taken as part of that text; "
              "look at the value with `get` to see that each text ends where you meant it to"))
    for attempt, mended in tries:
        try:
            value = json.loads(attempt)
        except ValueError as exc:
            fault = fault or exc
            continue
        if mended:
            _JSON_NOTES.append("%s was not valid JSON as written: %s" % (os.path.basename(name) or "the value", mended))
        return value
    line = getattr(fault, "lineno", 0)
    shown = text.split("\n")[line - 1].strip()[:160] if line and line <= len(text.split("\n")) else ""
    raise ValueError("%s is not valid JSON: %s%s. Mend that place with your file tool (often a \" inside a text that "
                     "needs a backslash before it, or a missing comma between two items) and run the same `set` again"
                     % (name or "the value", fault, " | line %d reads: %s" % (line, shown) if shown else ""))


def _value_from_args(args, doc):
    if args.json is not None:
        return json.loads(args.json)
    if args.text is not None:
        return args.text
    if args.file is not None:
        with open(args.file, "r", encoding="utf-8-sig") as fh:
            raw = fh.read()
        return _json_or_text(raw, args.file)
    if args.from_doc is not None:
        return result_mod.get_path(doc, args.from_doc)
    if args.table is not None:
        ident, _, part = args.table.partition(":")
        t = next((t for t in doc["tables"] if t["id"] == ident or (t["label"] or "").lower() == ident.lower()), None)
        if t is None:
            raise KeyError("unknown table %s" % ident)
        return t[part] if part else {k: t[k] for k in ("id", "label", "caption", "page", "bbox", "n_rows", "n_cols",
                                                       "header_rows", "rows", "cells", "markdown", "html",
                                                       "confidence", "issues")}
    if args.blocks is not None:
        ids = [x.strip() for x in args.blocks.split(",") if x.strip()]
        by = {b["id"]: b for b in doc["blocks"]}
        missing = [i for i in ids if i not in by]
        if missing:
            raise KeyError("unknown block ids: %s" % ", ".join(missing))
        return "\n\n".join(by[i]["text"] for i in ids)
    if args.not_reported is not None:
        return {"value": None, "status": "not_reported", "reason": args.not_reported}
    if args.cannot_determine is not None:
        return {"value": None, "status": "cannot_determine", "reason": args.cannot_determine}
    raise ValueError("give one of --json, --text, --file, --from-doc, --table, --blocks, --not-reported, --cannot-determine")


def cmd_set(args):
    state = _load_state(args)
    rpath = os.path.join(state["output"], "result.json")
    if not os.path.isfile(rpath):
        print("result.json not found in %s: run `pt.py run` first" % state["output"])
        return 2
    doc = _load_doc(state)
    if doc is None:
        return 2
    res = _read_json(rpath)
    try:
        value = _value_from_args(args, doc)
    except (ValueError, KeyError, IndexError, OSError) as exc:
        print("not set: %s" % exc)
        return 2
    ev = [x.strip() for x in (args.evidence or "").split(",") if x.strip()]
    if args.blocks and not ev:
        ev = [x.strip() for x in args.blocks.split(",") if x.strip()]
    if args.table and not ev:
        ev = [args.table.partition(":")[0]]
    typed = not (args.from_doc or args.table or args.blocks)      # a value the agent wrote, not a copy of the parse
    msgs = result_mod.apply_set(res, doc, args.field, value, ev, args.note, quote=typed)
    status, pending = refresh_status(res)
    write_json(rpath, res)
    try:
        value = result_mod.get_path(res, args.field)        # as it was written, quotations put in
    except (KeyError, IndexError, TypeError):
        pass
    shown = json.dumps(value, ensure_ascii=False)
    print("set %s = %s" % (args.field, shown if len(shown) <= 200 else shown[:200] + "... (%d characters)" % len(shown)))
    for m in msgs + _JSON_NOTES:
        print("  " + m)
    info = (res.get("contract_report") or {}).get("questions") or {}
    mend, remarks = [], []
    if info.get("field") == args.field:
        # the answers to the questions of task.md: say at once what an answer lacks. What a definite edit
        # mends is TO MEND: an empty answer, no evidence, an id that matched nothing. A number that the paper
        # does not hold may be the agent's own count, which no edit makes right: it is a NOTE that does not
        # stop the result, so that the line NEXT never asks for what cannot be done (D31, D39)
        problems, _remarks = tasksheet.check_answers(value, info, doc, field_evidence=bool(ev))
        mend = [text for kind, text in problems if kind != "number"]
        remarks = [text for kind, text in problems if kind == "number"]
        for text in mend:
            print("  TO MEND: " + text)
        for text in remarks:
            print("  NOTE: " + text)
        if remarks:
            print("  (a NOTE does not stop the result. If the number is a slip, correct it in the file and run "
                  "this same `set` again; if you counted or worked it out yourself, leave it: finalize records "
                  "the NOTE under uncertainty)")
        if remarks and not mend:
            # said here, so that finalize need not refuse the result once more to say it
            res.setdefault("contract_report", {})["said_once"] = list(remarks)
            write_json(rpath, res)
        if not mend:
            n = len(tasksheet._items(value, info) or ())
            print("  %s, each with text and evidence" % ("1 answer" if n == 1 else "%d answers" % n))
    elif not ev and args.not_reported is None and args.cannot_determine is None \
            and not any("became locators" in m for m in msgs):
        print("  no evidence given: name the block or table ids this value rests on, after --evidence or inside "
              "the value as \"evidence\": [\"t4\", \"p6-b15\"]")
    print("status now: %s | still empty: %s" % (_status_said(res, status), ", ".join(pending) or "nothing"))
    if mend:
        print("NEXT: mend the lines marked TO MEND in the file, then run this same `set` again")
    elif pending:
        print("NEXT: fill what is still empty (%s), then `%s finalize`" % (", ".join(pending), _pt()))
    else:
        print("NEXT: %s finalize" % _pt())
    return 0


def cmd_note(args):
    """Record something the agent saw: a defect of the parse, a limit of an answer. It goes to the
    uncertainty field of the result, where a reader looks for what not to take for granted."""
    state = _load_state(args)
    rpath = os.path.join(state["output"], "result.json")
    if not os.path.isfile(rpath):
        print("result.json not found in %s: run `pt.py run` first" % state["output"])
        return 2
    text = " ".join(args.text).strip()
    if not text:
        print("give the note as text")
        return 2
    res = _read_json(rpath)
    name = next((k for k in res if result_mod.meaning(k)[0] == "uncertainty"), "uncertainty")
    target = res.get(name)
    if not isinstance(target, list):
        target = [] if target in (None, "", {}) else [target]
        res[name] = target
    entry = {"code": "agent_note", "severity": args.severity, "message": text, "by": "agent"}
    if args.page:
        entry["page"] = args.page
    if args.id:
        # one id or several: the note stands at the first, and names them all
        ids = [x.strip() for x in args.id.split(",") if x.strip()]
        entry["id"] = ids[0]
        if len(ids) > 1:
            entry["ids"] = ids
        doc = _load_doc(state)
        locs, missing = result_mod.locators_for(doc, ids) if doc is not None else ([], ids)
        if locs:
            entry["page"] = locs[0]["page"]
            entry["bbox"] = locs[0]["bbox"]
            if len(locs) > 1:
                entry["evidence"] = locs
        for m in missing:
            print("  unknown id %s: the note is kept without a locator for it" % m)
    target.append(entry)
    log_name = next((k for k in res if result_mod.meaning(k)[0] == "change_log"), "change_log")
    log = res.get(log_name)
    if isinstance(log, list):
        log.append({"step": "note", "by": "agent", "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "change": "uncertainty recorded: %s" % snippet(text, 160)})
    status, pending = refresh_status(res)
    write_json(rpath, res)
    print("noted under %s (%s)%s: %s" % (name, args.severity, " | page %s" % entry["page"] if entry.get("page") else "",
                                         snippet(text, 200)))
    print("status now: %s | still empty: %s" % (_status_said(res, status), ", ".join(pending) or "nothing"))
    return 0


def cmd_finalize(args):
    state = _load_state(args)
    rpath = os.path.join(state["output"], "result.json")
    if not os.path.isfile(rpath):
        print("result.json not found in %s: run `pt.py run` first" % state["output"])
        return 2
    try:
        res = _read_json(rpath)
    except ValueError as exc:
        print("result.json is not valid JSON: %s" % exc)
        return 1
    case = {}
    if state.get("case_path") and os.path.isfile(state["case_path"]):
        case, _note = contract._load_json(state["case_path"])
        case = case if isinstance(case, dict) else {}
    status, pending = refresh_status(res)
    errors, warnings = result_mod.check_result(res, case)
    named = (res.get("contract_report") or {}).get("named_files") or contract.named_files(case, state.get("input_dir"))
    for name in _missing_files(named, state["output"]):
        warnings.append("case.json names the output file %s, which is not in %s; write it if the task asks for it"
                        % (name, state["output"]))
    doc = _load_doc(state) if os.path.isfile(os.path.join(state["output"], "document.json")) else None
    if (res.get("contract_report") or {}).get("parse_status") == "failed":
        # nothing of the PDF could be read: a field of the parse that is null is then the honest value
        why = snippet((res.get("contract_report") or {}).get("parse_reason") or "the PDF could not be read", 160)
        unread = [e for e in errors if e.startswith("contract field ") and " is empty" in e]
        errors = [e for e in errors if e not in unread]
        warnings.extend("%s is null because nothing of the PDF could be read (%s): the honest value"
                        % (e.split(" is empty")[0], why) for e in unread)
    # the answers to the questions of task.md. An empty answer keeps the result from being final. What is
    # only weak (no evidence, fewer items than questions) is said once; left as it is, it is accepted at
    # the next finalize and recorded as a limit, so that no run ends in a loop.
    rep = res.get("contract_report") or {}
    info = rep.get("questions") or {}
    accepted = []
    if info.get("field") and not result_mod._still_empty(res, info["field"]):
        ev_name = result_mod.evidence_field_name(res)
        whole = any(isinstance(e, dict) and e.get("supports") == info["field"] for e in (res.get(ev_name) or ())) \
            if ev_name and isinstance(res.get(ev_name), list) else False
        problems, _remarks = tasksheet.check_answers(result_mod.get_path(res, info["field"]), info, doc,
                                                     field_evidence=whole)
        weak = [text for kind, text in problems if kind != "empty"]
        errors.extend(text for kind, text in problems if kind == "empty")
        said = rep.get("said_once") or []
        if weak and all(text in said for text in weak):
            accepted = weak
            warnings.extend("left as it is after it was said once: %s" % text for text in weak)
        elif weak:
            rep["said_once"] = weak
            errors.extend("%s. If it is to stay so, run finalize once more: it then passes and records this as a "
                          "limit" % text.rstrip(".") for text in weak)
    if accepted:
        name = next((k for k in res if result_mod.meaning(k)[0] == "uncertainty"), "uncertainty")
        target = res.get(name)
        if not isinstance(target, list):
            target = [] if target in (None, "", {}) else [target]
            res[name] = target
        have = {u.get("message") for u in target if isinstance(u, dict)}
        for text in accepted:
            if text not in have:
                target.append({"code": "answer_as_delivered", "severity": "warning", "message": text,
                               "by": "finalize"})
    result_mod.stamp(res, not errors, errors, warnings)
    write_json(rpath, res)
    _read_json(rpath)       # the file on disk must parse again
    size = os.path.getsize(rpath)
    fields, key, _raw = contract.contract_of(case)
    if errors:
        print("NOT FINAL: %d problems in %s" % (len(errors), rpath))
        for e in errors:
            print("  - %s" % e)
        for w in warnings:
            print("  warning: %s" % w)
        print("status: %s. Fix the problems with `set`, then run finalize again; if a value truly cannot be "
              "known from the PDF, use set FIELD --not-reported \"reason\"." % status)
        if any(" is missing" in e for e in errors):
            # a field of the contract is gone: the file was written by hand over the result of the program
            print("NEXT: result.json has lost fields, so it was written or edited by hand. Run `%s run` again to "
                  "write it anew, then `set` your values again, then `%s finalize`" % (_pt(), _pt()))
        elif info.get("file") and info.get("field"):
            print("NEXT: mend the answers in %s, then `%s set %s --file %s`, then `%s finalize`" % (
                info["file"].replace("\\", "/"), _pt(), info["field"], info["file"].replace("\\", "/"), _pt()))
        else:
            print("NEXT: mend what is listed, then `%s finalize` again" % _pt())
        return 1
    # counted as the report of `run` counts them: every field the contract names, also those inside an object
    named = len((res.get("contract_report") or {}).get("fields") or ()) or len(fields)
    print("FINAL OK: %s (%d bytes) | status %s | case_id %s | contract fields %d of %d present" % (
        rpath, size, _status_said(res, status), res.get("case_id"), named, named))
    for w in warnings:
        print("  warning: %s" % w)
    # what a closing answer needs, so that it need not be kept from the report of `run`
    if doc is not None:
        counts = (doc.get("quality") or {}).get("counts") or {}
        kinds = ["sections", "tables", "figures", "equations"]
        if doc.get("algorithms"):
            counts = dict(counts, algorithms=len(doc["algorithms"]))
            kinds.append("algorithms")
        print("parsed: %s pages | %s" % ((doc.get("source") or {}).get("pages") or 0, ", ".join(
            "%s %s" % (counts.get(k, 0), k) for k in kinds + ["footnotes", "references"])))
    name = next((k for k in res if result_mod.meaning(k)[0] == "uncertainty"), None)
    notes = [u for u in (res.get(name) or []) if isinstance(u, dict)] if name else []
    if notes:
        sev = {}
        for u in notes:
            sev[u.get("severity", "info")] = sev.get(u.get("severity", "info"), 0) + 1
        print("limits to state in your answer (%s): %s; in full: `get %s`" % (
            name, ", ".join("%d %s" % (v, k) for k, v in sorted(sev.items())), name))
    listing = []
    for root, _dirs2, files in os.walk(state["output"]):
        for f in sorted(files):
            listing.append(os.path.relpath(os.path.join(root, f), state["output"]).replace("\\", "/"))
    print("files in %s: %s" % (state["output"], ", ".join(listing[:40]) + (" ..." if len(listing) > 40 else "")))
    print("NEXT: the case is done. Answer now in a few lines, in the language of task.md: the status, the line "
          "`parsed:`, where the files are, the limits. Run no more commands and change no file.")
    return 0


def cmd_doctor(args):
    env = envprobe.probe()
    print(json.dumps(env, ensure_ascii=False, indent=1))
    if not env["text_backends"]:
        print("PROBLEM: no PDF text tool. Install one: pip install pymupdf (best), pdfminer.six, pypdf, "
              "or the poppler command line tools (pdftotext).")
        return 1
    print("text extraction: %s (first is used; the others are fallbacks)" % ", ".join(env["text_backends"]))
    print("OCR for scanned pages: %s" % ("tesseract, languages %s" % ", ".join(env["ocr_languages"]) if env["ocr"]
                                         else "not available (needs tesseract and a page renderer)"))
    return 0


def cmd_selftest(args):
    from .selftest import run_selftest
    return run_selftest(args.keep, args.backend)


def cmd_benchmark(args):
    from .bench import measure_files, run_benchmark
    if args.pdf:
        return measure_files(args.pdf, args.backend, args.json)
    return run_benchmark(args.keep, args.backend, args.json)


def cmd_example(args):
    """Write the minimal example case: a generated two-column PDF with its case.json and task.md."""
    from .selftest import build_sample
    skill = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    src = os.path.join(skill, "examples", "minimal")
    names = ("case.json", "task.md", "answers.example.json")
    lost = [n for n in names if not os.path.isfile(os.path.join(src, n))]
    if lost:
        print("the example files are not next to the scripts: %s is missing in %s" % (", ".join(lost), src))
        return 2
    dest = os.path.abspath(args.dir)
    inp, work, out = (os.path.join(dest, d) for d in ("input", "work", "output"))
    for d in (inp, work):
        os.makedirs(d, exist_ok=True)
    build_sample(os.path.join(inp, "sample-two-column.pdf"))
    for n in names:
        with open(os.path.join(src, n), "rb") as a, open(os.path.join(work if n.startswith("answers") else inp, n), "wb") as b:
            b.write(a.read())
    pt = '%s "%s"' % ("python3" if os.name == "posix" else "python", os.path.abspath(sys.argv[0]))
    where = '--output "%s" --work "%s"' % (out, work)
    print("EXAMPLE case written to %s (a generated two-column sample, not a contest case)" % dest)
    print("  input/case.json, input/task.md, input/sample-two-column.pdf, work/answers.example.json")
    print("run it:")
    print('  %s run --input "%s" %s' % (pt, inp, where))
    print('  %s table "Table 1" --format cells %s' % (pt, where))
    print('  %s set answers --file "%s" %s' % (pt, os.path.join(work, "answers.example.json"), where))
    print("  %s finalize %s" % (pt, where))
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="pt.py", description="PaperTrace %s: parse a scientific PDF into structure "
                                                         "with page and box evidence" % __version__)
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--output", help="output folder (default /app/output)")
        sp.add_argument("--work", help="work folder (default /app/work)")

    r = sub.add_parser("run", help="parse the case and write result.json")
    common(r)
    r.add_argument("--input", help="case folder with case.json and task.md (default /input)")
    r.add_argument("--pdf", help="PDF to parse when the case does not name one")
    r.add_argument("--password", help="password of an encrypted PDF")
    r.add_argument("--backend", help="force a backend: pymupdf, pdfminer, poppler, pypdf")
    r.add_argument("--time-budget", type=float, default=480.0, help="seconds this run may take (default 480)")
    r.add_argument("--no-ocr", action="store_true", help="do not OCR pages without a text layer")
    r.add_argument("--no-overlays", action="store_true", help="do not write page pictures")
    r.add_argument("--no-reexec", action="store_true", help="stay in this Python even if another has PyMuPDF")
    r.set_defaults(func=cmd_run)

    f = sub.add_parser("find", help="search the parsed text")
    common(f)
    f.add_argument("query", nargs="+")
    f.add_argument("--role", help="only blocks of this role, e.g. heading, paragraph, table_caption")
    f.add_argument("--page", type=int)
    f.add_argument("--regex", action="store_true")
    f.add_argument("--any", action="store_true", help="match any of the words instead of all")
    f.add_argument("--limit", type=int, default=20)
    f.set_defaults(func=cmd_find)

    s = sub.add_parser("show", help="print blocks, tables, figures, equations, sections by id")
    common(s)
    s.add_argument("ids", nargs="+")
    s.add_argument("--max-chars", type=int, default=SHOW_DEFAULT)
    s.set_defaults(func=cmd_show)

    g = sub.add_parser("page", help="list the blocks of one page")
    common(g)
    g.add_argument("number", type=int)
    g.add_argument("--full", action="store_true", help="print the whole text of each block, not its first words")
    g.set_defaults(func=cmd_page)

    o = sub.add_parser("outline", help="print the section tree")
    common(o)
    o.set_defaults(func=cmd_outline)

    t = sub.add_parser("table", help="print one table")
    common(t)
    t.add_argument("id")
    t.add_argument("--format", choices=("md", "html", "csv", "cells", "json"), default="md")
    t.set_defaults(func=cmd_table)

    e = sub.add_parser("set", help="write one field of result.json")
    common(e)
    e.add_argument("field", help="field name; dots and [n] reach inside, e.g. answers[0].value")
    e.add_argument("--json", help="the value as JSON")
    e.add_argument("--text", help="the value as plain text")
    e.add_argument("--file", help="read the value from a file (JSON when it parses, else text)")
    e.add_argument("--from-doc", help="copy from document.json, e.g. tables[1].rows")
    e.add_argument("--table", help="copy a table: t2, or t2:rows, t2:markdown, t2:html, t2:cells")
    e.add_argument("--blocks", help="join the text of these block ids")
    e.add_argument("--not-reported", metavar="REASON", help="the material does not report this")
    e.add_argument("--cannot-determine", metavar="REASON", help="the material does not allow a judgement")
    e.add_argument("--evidence", help="comma separated ids the value rests on")
    e.add_argument("--note", help="what was done, for the change log")
    e.set_defaults(func=cmd_set)

    nt = sub.add_parser("note", help="record a defect or a limit you saw under uncertainty in result.json")
    common(nt)
    nt.add_argument("text", nargs="+", help="what a reader must not take for granted")
    nt.add_argument("--severity", choices=("info", "warning"), default="warning")
    nt.add_argument("--page", type=int, help="the page it concerns")
    nt.add_argument("--id", help="the block, table, equation or section it concerns, e.g. t3 or p4-b13; several "
                                 "with commas: p14-b4,p14-b12")
    nt.set_defaults(func=cmd_note)

    gt = sub.add_parser("get", help="print one field of result.json; without a name, what each field holds")
    common(gt)
    gt.add_argument("field", nargs="?", help="field name; dots and [n] reach inside, e.g. answers[0].evidence")
    gt.add_argument("--max-chars", type=int, default=GET_DEFAULT)
    gt.add_argument("--full", action="store_true", help="print the locators inside a value whole, not as id and page")
    gt.set_defaults(func=cmd_get)

    qs = sub.add_parser("questions", help="print the questions of task.md beside what they name in the parse")
    common(qs)
    qs.add_argument("numbers", nargs="*", help="only these questions, by number")
    qs.set_defaults(func=cmd_questions)

    z = sub.add_parser("finalize", help="check result.json against the contract")
    common(z)
    z.set_defaults(func=cmd_finalize)

    d = sub.add_parser("doctor", help="report the PDF tools available here")
    d.set_defaults(func=cmd_doctor)

    st = sub.add_parser("selftest", help="parse a generated sample and check the outcome")
    st.add_argument("--keep", help="folder to keep the sample and its output in")
    st.add_argument("--backend", help="force a backend")
    st.set_defaults(func=cmd_selftest)

    bm = sub.add_parser("benchmark", help="read generated layouts with PaperTrace and with plain text "
                                          "extraction, and compare both with the known reading order")
    bm.add_argument("--pdf", nargs="+", metavar="FILE", help="measure PDFs of your own instead of the generated "
                                                             "layouts: one row of counted facts per file")
    bm.add_argument("--keep", help="folder to keep the layout files in")
    bm.add_argument("--backend", help="force a backend for PaperTrace")
    bm.add_argument("--json", help="also write the report to this JSON file")
    bm.set_defaults(func=cmd_benchmark)

    ex = sub.add_parser("example", help="write the minimal example case into a folder and print how to run it")
    ex.add_argument("dir", nargs="?", default="papertrace-example", help="folder to write (default ./papertrace-example)")
    ex.set_defaults(func=cmd_example)
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    known = ("run", "find", "show", "page", "outline", "table", "set", "note", "get", "finalize", "questions", "doctor",
             "selftest", "example", "benchmark", "-h", "--help")
    if not argv or argv[0] not in known:
        argv = ["run"] + argv
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    if not getattr(args, "func", None):
        build_parser().print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except SystemExit:
        raise
    except Exception as exc:
        print("PaperTrace stopped: %s: %s" % (type(exc).__name__, exc))
        print(traceback.format_exc())
        if args.cmd == "run":
            try:
                out, _work = _dirs(args)
                doc = stub_doc(None, "internal error: %s: %s" % (type(exc).__name__, exc), "internal_error",
                               "read the trace above; try --backend poppler or --backend pdfminer")
                res, rep = result_mod.build_result(contract.find_case(getattr(args, "input", None)), doc,
                                                   {"result_json": os.path.join(out, "result.json")}, {})
                rep["parse_status"], rep["parse_reason"] = "failed", doc["status_reason"]
                refresh_status(res)
                write_json(os.path.join(out, "result.json"), res)
                print("a result.json with status failed was written to %s" % out)
            except Exception:
                pass
        return 4
