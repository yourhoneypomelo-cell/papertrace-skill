"""The case: find its files, read its output contract, and build result.json.

The shape of case.json is decided by the task author, so nothing here assumes one layout.
The contract may be a list of names, a list of objects, a mapping of names to
descriptions or a JSON-Schema-like object, at the top level or nested. Every field the
contract names appears in result.json: fields this program understands are filled from
the parse, the others are left empty and reported, for the agent to fill from task.md.
"""
from __future__ import annotations

import json
import os
import re
import time

from . import __version__
from .export import flow_text, full_text
from .textnorm import norm_key, snippet

INPUT_DIRS = ("/input", "/app/input", "input", ".")
CASE_KEYS = ("case_id", "caseId", "caseid", "case", "id", "case_name", "name", "uid", "task_id")
CONTRACT_KEYS = ("output_contract", "outputContract", "output-contract", "contract", "output_schema",
                 "outputSchema", "result_schema", "expected_output", "expected_outputs", "output_fields",
                 "required_fields", "result_fields", "output_format", "outputs", "output")
CONTAINER_KEYS = ("fields", "required_fields", "properties", "keys", "required", "result_fields", "items",
                  "result.json", "result_json", "result", "schema")
STRONG_CONTAINERS = ("fields", "required_fields", "result_fields", "properties")
META_KEYS = {"format", "file", "filename", "path", "encoding", "description", "notes", "note", "type",
             "title", "version", "language", "$schema", "additionalproperties", "example", "examples",
             "output_dir", "dir", "location"}
PASSWORD_KEYS = ("password", "pdf_password", "user_password", "open_password", "passwd")
NOT_REPORTED = ("not_reported", "cannot_determine", "not_applicable")
FILE_LIST_KEYS = ("files", "output_files", "expected_files", "artifacts", "deliverables", "outputs", "attachments")
_ALWAYS_META = ("$schema", "additionalproperties", "description", "example", "examples")
_FORMAT_WORDS = {"json", "application/json", "json object", "object", "dict", "utf-8", "utf8", "utf-8-sig",
                 "ascii", "gbk", "gb18030", "latin-1"}
_PATHLIKE = re.compile(r"[/\\]|\.(json|md|txt|csv|tsv|html?|xml|ya?ml)$", re.I)
_FILE_NAME = re.compile(r"^[\w\-./\\ ]*\.(json|md|markdown|csv|tsv|txt|html?|xml|png|jpe?g|svg|pdf)$", re.I)
_GROUP = re.compile(r"^(required|mandatory|optional|recommended|additional|extra)"
                    r"(?:[_\- ]?(?:fields|keys|outputs))?$", re.I)
_IDENT = re.compile(r"^[A-Za-z_\u4e00-\u9fff][\w.\-\u4e00-\u9fff]*$")


def _is_meta(key, value):
    """True when a key of a contract mapping describes the result file instead of naming a field.

    The value decides, because one word can be either: "title": "string" asks for the title of
    the paper, "format": "json" says how the file is written. Leaving a real field out of
    result.json is the worse mistake, so a key that could be a field is kept as one.
    """
    k = str(key).lower()
    if k not in META_KEYS:
        return False
    if k in _ALWAYS_META:
        return True
    if isinstance(value, (dict, list)):
        return k == "type"
    s = "" if value is None else str(value).strip().lower()
    if k == "type":
        return s in ("object", "json", "dict")
    if k in ("format", "encoding"):
        return s in _FORMAT_WORDS
    if k in ("file", "filename", "path", "output_dir", "dir", "location"):
        return bool(_PATHLIKE.search(s))
    if k == "version":
        return bool(re.match(r"^v?\d+(\.\d+)*$", s))
    return False        # title, language, notes, note: a paper has them, so they are fields


def _is_file_key(key):
    return bool(_FILE_NAME.match(str(key).strip()))


def default_dirs(dirs):
    """The built-in folders that apply on this system.

    "/input" and "/app/output" are the evaluator's folders. On Windows such a path means a
    folder at the root of the current drive, which belongs to somebody else, so there only
    the relative names are used. A folder named on the command line is always taken as given.
    """
    return [d for d in dirs if os.name == "posix" or not d.startswith("/")]


def _load_json(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        return json.loads(text), None
    except ValueError as exc:
        cleaned = re.sub(r",\s*([}\]])", r"\1", re.sub(r"^\s*//.*$", "", text, flags=re.M))
        try:
            return json.loads(cleaned), "case.json had trailing commas or comments; they were removed before reading"
        except ValueError:
            return None, "case.json is not valid JSON: %s" % exc


def find_case(input_dir=None):
    """Locate the case folder, case.json and task.md. Returns a dict; nothing here raises."""
    info = {"input_dir": None, "case_path": None, "task_path": None, "case": {}, "task_text": "",
            "notes": [], "searched": []}
    explicit = input_dir or os.environ.get("PAPERTRACE_INPUT")
    if explicit:
        # a folder that was named is the only place looked at: falling back to another
        # folder would parse somebody else's files
        cands = [explicit]
        if not os.path.isdir(explicit):
            info["searched"].append(explicit)
            info["notes"].append("the input folder %s does not exist" % explicit)
            return info
    else:
        cands = default_dirs(INPUT_DIRS)
    for d in cands:
        info["searched"].append(d)
        if os.path.isdir(d) and (os.path.isfile(os.path.join(d, "case.json")) or explicit == d):
            info["input_dir"] = os.path.abspath(d)
            break
    if info["input_dir"] is None:
        for d in cands:
            if os.path.isdir(d) and any(f.lower().endswith((".json", ".pdf", ".md")) for f in os.listdir(d)):
                info["input_dir"] = os.path.abspath(d)
                info["notes"].append("no case.json in the usual place; using %s" % info["input_dir"])
                break
    if info["input_dir"] is None:
        info["notes"].append("no input folder found; looked in %s" % ", ".join(info["searched"]))
        return info
    d = info["input_dir"]
    case_path = os.path.join(d, "case.json")
    if not os.path.isfile(case_path):
        for root, _dirs, files in _walk(d, 2):
            for f in sorted(files):
                if f.lower().endswith(".json") and "case" in f.lower():
                    case_path = os.path.join(root, f)
                    break
    if os.path.isfile(case_path):
        info["case_path"] = case_path
        case, note = _load_json(case_path)
        if note:
            info["notes"].append(note)
        if isinstance(case, dict):
            info["case"] = case
        elif case is not None:
            info["case"] = {"_root": case}
            info["notes"].append("case.json does not hold an object at its top level")
    else:
        info["notes"].append("case.json was not found in %s" % d)
    for name in ("task.md", "TASK.md", "task.txt", "instruction.md", "README.md"):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            info["task_path"] = p
            break
    if info["task_path"] is None:
        for root, _dirs, files in _walk(d, 1):
            for f in sorted(files):
                if f.lower().endswith(".md"):
                    info["task_path"] = os.path.join(root, f)
                    break
            if info["task_path"]:
                break
    if info["task_path"]:
        try:
            with open(info["task_path"], "r", encoding="utf-8-sig", errors="replace") as fh:
                info["task_text"] = fh.read()
        except OSError as exc:
            info["notes"].append("task.md could not be read: %s" % exc)
    else:
        info["notes"].append("task.md was not found in %s" % d)
    return info


def _walk(top, depth):
    top = os.path.abspath(top)
    base = top.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(top):
        dirs.sort()
        if root.count(os.sep) - base >= depth:
            dirs[:] = []
        yield root, dirs, files


def _strings(obj, out, key=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _strings(v, out, str(k))
    elif isinstance(obj, list):
        for v in obj:
            _strings(v, out, key)
    elif isinstance(obj, str):
        out.append((key, obj))


def case_id_of(case):
    for k in CASE_KEYS:
        v = case.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
        if isinstance(v, dict):
            for kk in ("id", "case_id", "name"):
                if isinstance(v.get(kk), (str, int)):
                    return str(v[kk])
    for k in ("meta", "metadata", "info"):
        v = case.get(k)
        if isinstance(v, dict):
            got = case_id_of(v)
            if got:
                return got
    return None


def password_of(case, task_text):
    for k in PASSWORD_KEYS:
        v = case.get(k)
        if isinstance(v, str) and v:
            return v
    pairs = []
    _strings(case, pairs)
    for k, v in pairs:
        if k.lower() in PASSWORD_KEYS and v:
            return v
    m = _PASSWORD_SAID.search(task_text or "")
    return m.group(1) if m else None


_PASSWORD_SAID = re.compile(r"(?i)(?:pdf\s*)?(?:password|passcode|口令|密码)\s*(?:is|为|是|[:=：])\s*[`'\"]?([^\s`'\"，。,;]+)")


def passwords_in_folder(input_dir, skip=()):
    """Passwords that the small text files of a case folder state: [(password, file name)].

    A case may give the password of its PDF in a note beside the material and not in task.md. Only a
    text that says "password: ..." (or 密码, 口令) is taken; nothing is guessed."""
    found = []
    if not input_dir or not os.path.isdir(input_dir):
        return found
    for root, _dirs, files in os.walk(input_dir):
        for name in sorted(files):
            path = os.path.join(root, name)
            if path in skip or not name.lower().endswith((".txt", ".md", ".json", ".yaml", ".yml", ".csv", ".ini")):
                continue
            try:
                if os.path.getsize(path) > 200000:
                    continue
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            for m in _PASSWORD_SAID.finditer(text):
                rel = os.path.relpath(path, input_dir).replace("\\", "/")
                if (m.group(1), rel) not in found:
                    found.append((m.group(1), rel))
    return found[:8]


def find_pdfs(case, input_dir, extra=None):
    """PDF files of the case, the one the case names first. Returns (paths, notes)."""
    notes = []
    found = []

    def add(p):
        p = os.path.abspath(p)
        if p not in found and os.path.isfile(p):
            found.append(p)

    for p in extra or ():
        if os.path.isfile(p):
            add(p)
        else:
            notes.append("the PDF given on the command line does not exist: %s" % p)
    roots = [d for d in [input_dir, os.path.join(input_dir or "", "materials"),
                         os.path.join(input_dir or "", "files"), os.path.join(input_dir or "", "data"),
                         os.path.join(input_dir or "", "pdf")] + default_dirs(("/input", "/app/input", "."))
             if d and os.path.isdir(d)]
    pairs = []
    _strings(case, pairs)
    named = [v for _k, v in pairs if v.lower().strip().endswith(".pdf") and len(v) < 400]
    for name in named:
        name = name.strip()
        if os.path.isabs(name) and os.path.isfile(name):
            add(name)
            continue
        hit = False
        for r in roots:
            p = os.path.join(r, name.lstrip("/\\"))
            if os.path.isfile(p):
                add(p)
                hit = True
                break
        if not hit:
            base = os.path.basename(name.replace("\\", "/"))
            for r in roots[:1]:
                for root, _dirs, files in _walk(r, 4):
                    if base in files:
                        add(os.path.join(root, base))
                        hit = True
                        break
                if hit:
                    break
        if not hit:
            notes.append("case.json names %s, which was not found" % name)
    if input_dir and os.path.isdir(input_dir):
        for root, _dirs, files in _walk(input_dir, 4):
            for f in sorted(files):
                p = os.path.join(root, f)
                if f.lower().endswith(".pdf"):
                    add(p)
                elif "." not in f or f.lower().endswith((".bin", ".dat", ".file")):
                    try:
                        with open(p, "rb") as fh:
                            if fh.read(5) == b"%PDF-":
                                add(p)
                                notes.append("%s has no .pdf extension but is a PDF" % f)
                    except OSError:
                        pass
    return found, notes


class Field:
    def __init__(self, name, spec=None, path=None):
        self.name = name
        self.spec = spec
        self.path = path or name
        self.children = None


def _fields_from(obj, depth=0):
    """Field list from one of the shapes a contract can take, or None."""
    if isinstance(obj, list):
        out = []
        for item in obj:
            if isinstance(item, str) and item.strip():
                out.append(Field(item.strip()))
            elif isinstance(item, dict):
                name = None
                for k in ("name", "field", "key", "id", "path", "title"):
                    if isinstance(item.get(k), str) and item[k].strip():
                        name = item[k].strip()
                        break
                if name:
                    f = Field(name, item)
                    for sub in ("fields", "properties", "children", "items"):
                        if isinstance(item.get(sub), (dict, list)) and depth < 3:
                            kids = _fields_from(item[sub], depth + 1)
                            if kids:
                                f.children = kids
                                break
                    out.append(f)
                elif len(item) == 1:
                    k, v = next(iter(item.items()))
                    out.append(Field(str(k), v))
        return out or None
    if isinstance(obj, dict):
        if isinstance(obj.get("properties"), dict):
            out = []
            for k, v in obj["properties"].items():
                f = Field(str(k), v)
                if isinstance(v, dict) and isinstance(v.get("properties"), dict) and depth < 3:
                    f.children = _fields_from(v, depth + 1)
                out.append(f)
            req = obj.get("required")
            if isinstance(req, list):
                have = {f.name for f in out}
                out.extend(Field(str(r)) for r in req if isinstance(r, str) and r not in have)
            return out or None
        # a mapping of output files: the fields are those of result.json, the other keys are files
        files = [k for k in obj if _is_file_key(k)]
        if files and depth < 4:
            main = next((k for k in files if str(k).replace("\\", "/").lower().endswith("result.json")), None)
            if main is None:
                jsons = [k for k in files if str(k).lower().endswith(".json")]
                main = jsons[0] if len(jsons) == 1 else None
            if main is not None:
                v = obj[main]
                kids = _fields_from(v, depth + 1) if isinstance(v, (dict, list)) else _names_in(v)
                if kids:
                    return kids
        # field lists kept apart as required and optional: the result holds both
        groups = [k for k in obj if _GROUP.match(str(k)) and isinstance(obj[k], (list, dict)) and obj[k]]
        groups.sort(key=lambda g: 0 if str(g).lower().startswith(("required", "mandatory")) else 1)

        def with_groups(base, skip=None):
            seen = {f.name for f in base}
            for g in groups:
                if g == skip or depth >= 4:
                    continue
                for f in _fields_from(obj[g], depth + 1) or []:
                    if f.name not in seen:
                        seen.add(f.name)
                        base.append(f)
            return base

        if len(groups) >= 2:
            merged = with_groups([])
            if merged:
                return merged
        for k in CONTAINER_KEYS + tuple(c for c in CONTRACT_KEYS if c not in CONTAINER_KEYS):
            v = obj.get(k)
            if isinstance(v, (list, dict)) and v and depth < 4:
                # "fields" always holds the field list; a key such as "result" does only when
                # nothing else stands beside it, otherwise it is a field itself
                siblings = [s for s in obj if s != k and s not in groups and not _is_file_key(s)
                            and not _is_meta(s, obj[s])]
                if k not in STRONG_CONTAINERS and siblings:
                    continue
                kids = _fields_from(v, depth + 1)
                if kids:
                    return with_groups(kids, k)
        out = []
        for k, v in obj.items():
            if _is_meta(k, v) or _is_file_key(k) or k in groups:
                continue
            f = Field(str(k), v)
            if isinstance(v, dict) and v and depth < 2 and all(isinstance(x, (str, dict, list, type(None))) for x in v.values()) \
                    and not any(str(x).lower() in ("type", "description", "required", "format") for x in v):
                f.children = [Field(str(kk), vv, "%s.%s" % (k, kk)) for kk, vv in v.items()]
            out.append(f)
        out = with_groups(out)
        return out or None
    return None


def _names_in(text):
    """Field names in a sentence: the words in backticks, or a plain comma separated list."""
    if not isinstance(text, str):
        return None
    names = re.findall(r"`([A-Za-z_][A-Za-z0-9_.]*)`", text)
    if not names:
        parts = [p.strip() for p in re.split(r"[,\uff0c\u3001;\uff1b]", text) if p.strip()]
        if len(parts) >= 2 and all(re.match(r"^[A-Za-z_][A-Za-z0-9_.\-]*$", p) for p in parts):
            names = parts
    out = []
    for n in names:
        if n not in out:
            out.append(n)
    return [Field(n) for n in out] or None


_TICKED_FILE = re.compile(r"`((?:/app/output/|output/)?[\w\u4e00-\u9fff][\w\u4e00-\u9fff./\-]{0,80}\.(?:md|markdown|txt|html|htm|csv|json))`")


def files_named_in_task(task_text, input_dir=None):
    """Output files that task.md names in backticks: `paper.md`, `/app/output/table_2.md`.

    The files of the case itself (case.json, task.md, a file that lies in the input folder) and result.json
    are not among them."""
    out = []
    for name in _TICKED_FILE.findall(task_text or ""):
        base = name.rsplit("/", 1)[-1].lower()
        if base in ("result.json", "case.json", "task.md") or name in out:
            continue
        if name.startswith("/input") or (input_dir and os.path.isfile(os.path.join(input_dir, name.lstrip("/")))):
            continue
        if input_dir and any(base == f.lower() for _r, _d, fs in os.walk(input_dir) for f in fs):
            continue
        out.append(name)
    return out[:12]


def named_files(case, input_dir=None):
    """Output files a case names besides result.json, in the order they are named.

    Read from the contract and from keys of the case whose name says output, so the files
    of the input material are not taken for files to write.
    """
    _fields, _key, raw = contract_of(case)
    out = []

    def add(name):
        name = str(name).strip().replace("\\", "/")
        base = name.rsplit("/", 1)[-1].lower()
        if not base or base == "result.json" or base.endswith(".pdf") or name in out:
            return
        if input_dir and os.path.isfile(os.path.join(input_dir, name.lstrip("/"))):
            return
        out.append(name)

    def scan(obj, depth=0):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if _is_file_key(k):
                    add(k)
                if str(k).lower() in FILE_LIST_KEYS:
                    for it in (v if isinstance(v, list) else [v]):
                        if isinstance(it, str) and _is_file_key(it):
                            add(it)
                        elif isinstance(it, dict):
                            for kk in ("path", "file", "filename", "name"):
                                if isinstance(it.get(kk), str) and _is_file_key(it[kk]):
                                    add(it[kk])
                                    break
                if isinstance(v, (dict, list)) and depth < 3:
                    scan(v, depth + 1)
        elif isinstance(obj, list):
            for v in obj:
                if isinstance(v, (dict, list)) and depth < 3:
                    scan(v, depth + 1)

    if isinstance(raw, (dict, list)):
        scan(raw)
    for k, v in case.items():
        low = str(k).lower()
        if v is not raw and ("output" in low or low in ("deliverables", "artifacts")):
            scan({k: v} if low in FILE_LIST_KEYS else v)
    return out


def contract_of(case):
    """(fields, key the contract was found under, raw contract). fields is [] when none is found."""
    for k in CONTRACT_KEYS:
        if k in case and case[k] not in (None, "", [], {}):
            fields = _fields_from(case[k])
            if fields:
                return fields, k, case[k]
            if isinstance(case[k], str):
                named = _names_in(case[k])
                if named:
                    return named, k, case[k]
    # nested: any key whose name looks like an output contract
    stack = [(case, "")]
    while stack:
        obj, path = stack.pop()
        if isinstance(obj, dict):
            for k, v in obj.items():
                p = "%s.%s" % (path, k) if path else str(k)
                if re.search(r"output.?contract|result.?schema|output.?schema|output.?fields", str(k), re.I) \
                        and v not in (None, "", [], {}):
                    fields = _fields_from(v)
                    if fields:
                        return fields, p, v
                if isinstance(v, (dict, list)):
                    stack.append((v, p))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                if isinstance(v, (dict, list)):
                    stack.append((v, "%s[%d]" % (path, i)))
    return [], None, None


# ------------------------------------------------------------------ values for known fields

def _ev(doc, key):
    m = doc["metadata"].get(key)
    return (m or {}).get("evidence") if isinstance(m, dict) else None


def _sections(doc):
    return [{"id": s["id"], "level": s["level"], "number": s["number"], "title": s["title"], "page": s["page"],
             "parent": s["parent"], "children": s["children"], "bbox": s["evidence"]["bbox"],
             "block_id": s["block_id"], "basis": s["basis"]} for s in doc["sections"]]


def _blocks(doc, lines=False):
    out = []
    for b in doc["blocks"]:
        item = {k: b[k] for k in ("id", "page", "bbox", "role", "order", "column", "text") if k in b}
        for k in ("plain", "section", "level", "number", "label", "table_id", "figure_id", "equation_id",
                  "continues_in", "continued_from", "basis", "method", "ocr_confidence"):
            if k in b:
                item[k] = b[k]
        if lines and "lines" in b:
            item["lines"] = b["lines"]
        out.append(item)
    return out


def _tables(doc):
    """The tables of result.json: rows and cells with their boxes. The same table as Markdown and HTML stands
    in tables/ beside the result and is named by path: written into result.json too, each table stood there
    four times, and the tables of one paper took 126 KB of a result of 240 KB (zh-buct)."""
    keep = ("id", "label", "caption", "page", "bbox", "n_rows", "n_cols", "header_rows", "rows", "cells",
            "merged_cells", "confidence", "issues", "source", "column_method", "row_method",
            "continues", "continued_in", "merged_rows", "notes", "evidence", "caption_evidence")
    out = []
    for t in doc["tables"]:
        item = {k: t[k] for k in keep if k in t}
        if t.get("rows"):
            item["files"] = {"markdown": "tables/%s.md" % t["id"], "html": "tables/%s.html" % t["id"],
                             "csv": "tables/%s.csv" % t["id"]}
        out.append(item)
    return out


def _furniture(doc, kinds):
    return [f for f in doc["furniture"] if f["kind"] in kinds]


def summary_of(doc):
    q = doc.get("quality", {})
    meta = doc["metadata"]
    return {
        "file": doc["source"].get("file"), "pages": doc["source"].get("pages"),
        "read_by": doc["source"].get("backend"),
        "title": (meta.get("title") or {}).get("text") if meta.get("title") else None,
        "authors": (meta.get("authors") or {}).get("names", []),
        "language": meta.get("language"),
        "columns_by_page": q.get("reading_order", {}).get("columns_by_page", []),
        "counts": {k: v for k, v in q.get("counts", {}).items() if k != "by_role"},
        "blocks_by_role": q.get("counts", {}).get("by_role", {}),
        "word_coverage": q.get("coverage", {}).get("share"),
        "pages_read_by_ocr": q.get("pages", {}).get("read_by_ocr", 0),
    }


def evidence_of(doc, limit=400):
    """Locators for the structures a reader will want to check first."""
    out = []

    def add(what, ev, text=None, ref=None):
        if not ev:
            return
        for e in (ev if isinstance(ev, list) else [ev]):
            item = {"supports": what, "page": e["page"], "bbox": e["bbox"]}
            if e.get("block_id"):
                item["block_id"] = e["block_id"]
            if ref:
                item["id"] = ref
            if e.get("method"):
                item["method"] = e["method"]
            s = text or e.get("snippet")
            if s:
                item["snippet"] = snippet(s, 90)
            out.append(item)

    meta = doc["metadata"]
    add("title", _ev(doc, "title"), (meta.get("title") or {}).get("text") if meta.get("title") else None)
    # each box of the author line with the words that stand in it, not with all the names
    in_block = {b["id"]: b["text"] for b in doc.get("blocks", ())}
    boxes = _ev(doc, "authors") or []
    for e in boxes if isinstance(boxes, list) else [boxes]:
        add("authors", [e], in_block.get(e.get("block_id")) or " ".join((meta.get("authors") or {}).get("raw", [])))
    for a in meta.get("affiliations") or []:
        add("affiliation", a["evidence"], a["text"])
    add("abstract", _ev(doc, "abstract"), (meta.get("abstract") or {}).get("text") if meta.get("abstract") else None)
    if meta.get("keywords"):
        add("keywords", meta["keywords"]["evidence"], meta["keywords"]["raw"])
    for s in doc["sections"]:
        add("section %s %s" % (s["number"], s["title"]) if s["number"] else "section %s" % s["title"],
            s["evidence"], ref=s["id"])
    for t in doc["tables"]:
        add("table %s" % (t["label"] or t["id"]), t["evidence"], t["caption"], t["id"])
    for f in doc["figures"]:
        add("figure %s" % (f["label"] or f["id"]), f["evidence"], f["caption"], f["id"])
    for e in doc["equations"]:
        add("equation %s" % ("(%s)" % e["number"] if e["number"] else e["id"]), e["evidence"], e["text"], e["id"])
    for a in doc.get("algorithms", ()):
        add("algorithm %s" % (a["label"] or a["id"]), a["evidence"], a["caption"], a["id"])
    for fn in doc["footnotes"]:
        add("footnote %s" % (fn["mark"] or fn["id"]), fn["evidence"], fn["text"], fn["id"])
    for r in doc["references"][:120]:
        add("reference %s" % (r["label"] or r["id"]), r["evidence"], r["text"], r["id"])
    return out[:limit]


def sources_of(doc, with_locators):
    src = doc["source"]
    item = {"id": "src-1", "kind": "input document", "file": src.get("file"), "path": src.get("path"),
            "sha256": src.get("sha256"), "bytes": src.get("bytes"), "pages": src.get("pages"),
            "read_by": "%s %s" % (src.get("backend", ""), src.get("backend_version", "")),
            "locator": "page numbers are 1-based PDF pages; boxes are x0,y0,x1,y1 in PDF points, origin top left"}
    if src.get("encrypted"):
        item["encrypted"] = True
        item["unlocked_with"] = src.get("unlocked_with")
    out = [item]
    if with_locators:
        for e in evidence_of(doc, 200):
            e2 = dict(e)
            e2["source"] = "src-1"
            out.append(e2)
    return out


def change_log_of(doc):
    """What was changed between the bytes of the PDF and the text in the result."""
    q = doc.get("quality", {})
    rep = q.get("repairs", {})
    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    log = [{"step": "extract", "by": "PaperTrace %s" % __version__, "at": now,
            "change": "words read with %s; ligatures expanded, soft hyphens and zero-width characters removed"
                      % doc["source"].get("backend")}]
    if q.get("pages", {}).get("read_by_ocr"):
        log.append({"step": "ocr", "by": "tesseract", "at": now,
                    "change": "pages %s had no usable text layer and were read by OCR"
                              % ", ".join(str(p) for p in q.get("ocr", {}).get("pages", []))})
    if rep.get("furniture_rows_kept_out_of_body"):
        log.append({"step": "page furniture", "by": "PaperTrace", "at": now,
                    "change": "%d header, footer and page-number rows kept out of the body text and listed separately"
                              % rep["furniture_rows_kept_out_of_body"]})
    if rep.get("hyphenated_line_breaks_joined"):
        log.append({"step": "line joining", "by": "PaperTrace", "at": now,
                    "change": "%d words broken by a hyphen at a line end were joined; the original lines stay in "
                              "document.json under blocks[].lines" % rep["hyphenated_line_breaks_joined"]})
    if rep.get("paragraphs_linked_across_columns_or_pages"):
        log.append({"step": "continuation", "by": "PaperTrace", "at": now,
                    "change": "%d paragraphs that run on into the next column or page were linked "
                              "(continues_in / continued_from); the blocks themselves are unchanged"
                              % rep["paragraphs_linked_across_columns_or_pages"]})
    if rep.get("figure_label_words_kept_out_of_body"):
        log.append({"step": "figures", "by": "PaperTrace", "at": now,
                    "change": "%d words printed inside figures were moved out of the body text into "
                              "figures[].text_in_figure" % rep["figure_label_words_kept_out_of_body"]})
    return log


def handover_of(doc):
    """Where a person should look first, most serious first."""
    order = {"blocker": 0, "warning": 1, "info": 2}
    items = sorted((u for u in doc["uncertainty"] if u.get("code") != "nothing_flagged"),
                   key=lambda u: order.get(u["severity"], 3))
    out = []
    for u in items[:25]:
        if u["severity"] == "info" and len(out) >= 8:
            break
        entry = {"severity": u["severity"], "check": u["message"]}
        for k in ("page", "pages", "id", "ids", "handover"):
            if k in u:
                entry[k] = u[k]
        out.append(entry)
    if not out:
        out.append({"severity": "info", "check": "nothing was flagged for a person to check first"})
    return out


ALIASES = {
    "title": ("title", "papertitle", "doctitle", "documenttitle", "articletitle"),
    "authors": ("authors", "author", "authorlist", "authornames"),
    # each author with the affiliation and the e-mail address that the page gives for that name
    "author_details": ("authordetails", "authorsdetail", "authorsdetails", "authorinfo", "authorsinfo",
                       "authoraffiliation", "authorswithaffiliations", "authoraffiliationmap", "authorrecords"),
    "emails": ("emails", "email", "emailaddresses", "authoremails", "contactemails", "mail"),
    "affiliations": ("affiliations", "affiliation", "institutions", "authoraffiliations", "units", "organizations"),
    "abstract": ("abstract", "abstracttext"),
    "keywords": ("keywords", "keyword", "indexterms"),
    "sections": ("sections", "section", "sectiontree", "outline", "toc", "tableofcontents", "headings",
                 "sectionhierarchy", "structure", "sectionstructure", "chapters", "hierarchy", "sectionoutline"),
    "blocks": ("blocks", "textblocks", "paragraphs", "segments", "contentblocks", "elements", "layoutblocks",
               "layoutelements", "regions", "items", "units", "chunks"),
    "reading_order": ("readingorder", "order", "blockorder", "readingsequence", "sequence"),
    # the whole text: body, captions, table rows, footnotes and references, without page furniture
    "text": ("text", "fulltext", "content", "plaintext", "extractedtext", "documenttext", "alltext", "rawtext",
             "completetext", "textcontent"),
    # the body alone: captions, tables and footnotes are left to their own fields
    "body_text": ("body", "bodytext", "maintext", "mainbody", "flowtext", "runningtext"),
    "markdown": ("markdown", "md", "documentmarkdown", "markdowntext"),
    "tables": ("tables", "table", "tablelist", "tablestructures", "parsedtables", "tabledata"),
    "figures": ("figures", "figure", "figurelist", "images", "figurecaptions", "graphics"),
    "captions": ("captions", "caption"),
    "equations": ("equations", "equation", "formulas", "formulae", "formula", "math", "equationlist", "mathformulas"),
    "algorithms": ("algorithms", "algorithm", "algorithmboxes", "pseudocode", "algorithmlist"),
    "references": ("references", "reference", "bibliography", "referencelist", "refs", "citedworks"),
    "footnotes": ("footnotes", "footnote", "endnotes"),
    "headers": ("headers", "header", "pageheaders", "runningheaders", "runninghead"),
    "footers": ("footers", "footer", "pagefooters", "runningfooters"),
    "furniture": ("headersfooters", "headerfooter", "headersandfooters", "pagefurniture", "furniture",
                  "headerfooters", "pageheadersfooters"),
    "page_numbers": ("pagenumbers", "pagenumber", "printedpagenumbers"),
    "pages": ("pages", "pageinfo", "pagelayout", "layout", "pagelist"),
    "page_count": ("pagecount", "numpages", "npages", "totalpages", "numberofpages"),
    "metadata": ("metadata", "meta", "docinfo", "documentinfo", "bibliographic", "documentmetadata", "papermetadata"),
    "language": ("language", "lang"),
    "doi": ("doi",),
    "evidence": ("evidence", "evidences", "provenance", "locators", "locations", "anchors", "evidencelocations",
                 "sourcelocations", "evidenceindex", "sourcelocators", "positions", "grounding", "citations"),
    "sources": ("sources", "source", "inputfiles", "inputs", "materials", "sourcefiles", "sourcedocuments"),
    "input_ref": ("inputidentifier", "inputid", "input", "inputref", "inputfile", "documentid", "docid", "file",
                  "filename", "pdf", "pdffile", "material", "输入标识"),
    "uncertainty": ("uncertainty", "uncertainties", "limitations", "caveats", "unknowns", "unreported",
                    "notreported", "openissues", "issues", "warnings", "risks", "limits", "uncertain"),
    "change_log": ("changelog", "changes", "changerecords", "changerecord", "revisionlog", "modifications",
                   "edits", "history", "changehistory", "revisions"),
    # "qa" is not here: in a case about reading a paper it means questions and answers, which only the
    # agent can write. "metrics", "checks", "validation" and "verification" are flagged as general names
    "quality": ("quality", "qualityreport", "metrics", "selfcheck", "validation", "checks", "verification",
                "selfchecks", "qualitymetrics"),
    "artifacts": ("artifacts", "outputfiles", "files", "deliverables", "attachments", "artifactlist", "outputartifacts"),
    "summary": ("summary", "overview", "resultsummary", "parsesummary", "brief"),
    "status": ("status", "runstatus", "state", "executionstatus", "runstate", "outcome"),
    "status_reason": ("statusreason", "reason", "statusdetail", "statusmessage", "message", "statusnote"),
    "handover": ("handover", "humantakeover", "manualreview", "nextsteps", "followup", "takeover", "todo",
                 "manualcheck", "reviewpoints"),
    "tool": ("tool", "toolversion", "method", "methods", "approach", "pipeline", "engine", "parser", "toolinfo",
             "environment", "runtime"),
    "timing": ("timing", "elapsed", "duration", "timings", "seconds"),
    "document": ("result", "results", "output", "parsed", "parseresult", "parsingresult", "mainresult", "document",
                 "structuredresult", "data", "payload", "extraction", "parse", "parseddocument",
                 "parsedresult", "structured", "structuredoutput", "mainoutput"),
}
_LOOKUP = {}
for _canon, _names in ALIASES.items():
    for _n in _names:
        _LOOKUP.setdefault(_n, _canon)


def canonical(name):
    """The meaning of a contract field name, or None when this program does not know it."""
    key = norm_key(str(name).split(".")[-1])
    if key in _LOOKUP:
        return _LOOKUP[key]
    for suffix in ("list", "s", "info", "data", "result", "results", "json", "items"):
        if key.endswith(suffix) and key[: -len(suffix)] in _LOOKUP:
            return _LOOKUP[key[: -len(suffix)]]
    return None


def document_object(doc, lines=False):
    """The parsed document as one object: the default main result."""
    meta = doc["metadata"]
    return {
        "title": (meta.get("title") or {}).get("text") if meta.get("title") else None,
        "authors": (meta.get("authors") or {}).get("names", []),
        "authors_raw": (meta.get("authors") or {}).get("raw", []),
        "author_details": (meta.get("authors") or {}).get("details", []),
        "affiliations": [a["text"] for a in meta.get("affiliations") or []],
        "emails": meta.get("emails", []),
        "abstract": (meta.get("abstract") or {}).get("text") if meta.get("abstract") else None,
        "keywords": (meta.get("keywords") or {}).get("items", []) if meta.get("keywords") else [],
        "doi": meta.get("doi"), "language": meta.get("language"),
        "sections": _sections(doc),
        "blocks": _blocks(doc, lines),
        "reading_order": doc["reading_order"],
        "tables": _tables(doc),
        "figures": doc["figures"],
        "equations": doc["equations"],
        "algorithms": doc.get("algorithms", []),
        "footnotes": doc["footnotes"],
        "references": doc["references"],
        "page_furniture": {"headers": _furniture(doc, ("header",)), "footers": _furniture(doc, ("footer",)),
                           "page_numbers": _furniture(doc, ("page_number",))},
        "margin_text": doc["margin_text"][:40],
        "pages": doc["pages"],
    }


def value_for(canon, doc, ctx):
    """The value of a known field. ctx carries status, artifacts and the contract view."""
    meta = doc["metadata"]
    if canon == "title":
        return (meta.get("title") or {}).get("text") if meta.get("title") else None
    if canon == "authors":
        return (meta.get("authors") or {}).get("names", [])
    if canon == "author_details":
        return (meta.get("authors") or {}).get("details", [])
    if canon == "emails":
        return meta.get("emails", [])
    if canon == "affiliations":
        return [a["text"] for a in meta.get("affiliations") or []]
    if canon == "abstract":
        return (meta.get("abstract") or {}).get("text") if meta.get("abstract") else None
    if canon == "keywords":
        return (meta.get("keywords") or {}).get("items", []) if meta.get("keywords") else []
    if canon == "sections":
        return _sections(doc)
    if canon == "blocks":
        return _blocks(doc)
    if canon == "reading_order":
        return [{"order": b["order"], "id": b["id"], "page": b["page"], "column": b["column"], "role": b["role"],
                 "bbox": b["bbox"], "text": snippet(b["text"], 80)} for b in doc["blocks"]]
    if canon == "text":
        return full_text(doc)
    if canon == "body_text":
        return flow_text(doc)
    if canon == "markdown":
        from .export import to_markdown
        return to_markdown(doc)
    if canon == "tables":
        return _tables(doc)
    if canon == "figures":
        return doc["figures"]
    if canon == "captions":
        return [{"kind": "figure", "label": f["label"], "text": f["caption"], "page": f["page"],
                 "bbox": (f.get("caption_evidence") or f["evidence"])["bbox"]} for f in doc["figures"] if f["caption"]] + \
               [{"kind": "table", "label": t["label"], "text": t["caption"], "page": t["page"],
                 "bbox": (t.get("caption_evidence") or t["evidence"])["bbox"]} for t in doc["tables"] if t["caption"]] + \
               [{"kind": "algorithm", "label": a["label"], "text": a["caption"], "page": a["page"],
                 "bbox": (a.get("caption_evidence") or a["evidence"])["bbox"]}
                for a in doc.get("algorithms", ()) if a["caption"]]
    if canon == "equations":
        return doc["equations"]
    if canon == "algorithms":
        return doc.get("algorithms", [])
    if canon == "references":
        return doc["references"]
    if canon == "footnotes":
        return doc["footnotes"]
    if canon == "headers":
        return _furniture(doc, ("header",))
    if canon == "footers":
        return _furniture(doc, ("footer",))
    if canon == "furniture":
        # also the text that runs sideways in a margin, such as the stamp of a preprint server: it is on
        # the page, it is not part of the text, and a reader may look for it
        return {"headers": _furniture(doc, ("header",)), "footers": _furniture(doc, ("footer",)),
                "page_numbers": _furniture(doc, ("page_number",)),
                "margin_text": [m for m in doc.get("margin_text", []) if m.get("in_margin", True)][:40]}
    if canon == "page_numbers":
        return _furniture(doc, ("page_number",))
    if canon == "pages":
        return doc["pages"]
    if canon == "page_count":
        return doc["source"].get("pages")
    if canon == "metadata":
        evidence = {k: _ev(doc, k) for k in ("title", "authors", "abstract") if _ev(doc, k)}
        if meta.get("affiliations"):
            evidence["affiliations"] = [a["evidence"] for a in meta["affiliations"]]
        return {"title": value_for("title", doc, ctx), "authors": value_for("authors", doc, ctx),
                "author_details": value_for("author_details", doc, ctx),
                "affiliations": value_for("affiliations", doc, ctx), "emails": meta.get("emails", []),
                "abstract": value_for("abstract", doc, ctx),
                "keywords": value_for("keywords", doc, ctx), "doi": meta.get("doi"), "arxiv_id": meta.get("arxiv_id"),
                "language": meta.get("language"), "pdf_info": meta.get("pdf_info", {}),
                "evidence": evidence}
    if canon == "language":
        return meta.get("language")
    if canon == "doi":
        return meta.get("doi")
    if canon == "evidence":
        return evidence_of(doc)
    if canon == "sources":
        return sources_of(doc, with_locators=not ctx.get("has_evidence_field", True))
    if canon == "input_ref":
        src = doc["source"]
        return {"file": src.get("file"), "path": src.get("path"), "sha256": src.get("sha256"),
                "pages": src.get("pages"), "bytes": src.get("bytes")}
    if canon == "uncertainty":
        return doc["uncertainty"]
    if canon == "change_log":
        return ctx.get("change_log") or change_log_of(doc)
    if canon == "quality":
        return doc["quality"]
    if canon == "artifacts":
        return ctx.get("artifacts", {})
    if canon == "summary":
        return summary_of(doc)
    if canon == "status":
        return ctx.get("status", doc["status"])
    if canon == "status_reason":
        return doc["status_reason"]
    if canon == "handover":
        return handover_of(doc)
    if canon == "tool":
        return {"name": "PaperTrace", "version": __version__, "backend": doc["source"].get("backend"),
                "backend_version": doc["source"].get("backend_version"), "environment": ctx.get("environment", {})}
    if canon == "timing":
        return doc["quality"].get("timing", {})
    if canon == "document":
        return document_object(doc)
    return None


def status_word(doc_status, spec):
    """The status in the vocabulary the contract uses, when it lists one."""
    text = json.dumps(spec, ensure_ascii=False) if not isinstance(spec, str) else spec
    low = (text or "").lower()
    options = {
        "success": ("success", "succeeded", "completed", "complete", "done", "ok", "成功", "完成"),
        "partial": ("partial", "partially_completed", "partial_success", "incomplete", "部分完成", "部分"),
        "failed": ("failed", "failure", "error", "cannot_determine", "unable", "blocked", "无法判断", "失败", "refused",
                   "拒答"),
    }
    # the words the contract lists, as it writes them: "partially_completed" holds "partial" and "completed",
    # and is neither of them
    tokens = re.findall(r"[A-Za-z][A-Za-z_\-]*|[\u4e00-\u9fff]+", text or "")
    lows = [t.lower() for t in tokens]
    for word in options.get(doc_status, ()):
        for token, t in zip(tokens, lows):
            if t == word:
                return token
    stems = {"success": ("success", "complete", "succeed", "成功", "完成"), "partial": ("partial", "incomplete", "部分"),
             "failed": ("fail", "error", "失败")}
    others = ("partial", "incomplete", "fail", "error", "not", "un", "部分", "失败", "未") if doc_status == "success" else ()
    for token, t in zip(tokens, lows):
        if any(s in t for s in stems.get(doc_status, ())) and not any(t.startswith(o) or ("_" + o) in t or o in t[:4]
                                                                      for o in others):
            return token
    for word in options.get(doc_status, ()):
        if word in low:
            return word
    return doc_status
