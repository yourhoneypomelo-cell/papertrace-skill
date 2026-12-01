"""Find out which PDF tools this machine has, without assuming any of them.

The evaluator's image is not visible beforehand, so every module and command line tool is
looked up at run time. PAPERTRACE_DISABLE=name1,name2 hides modules or tools, which is how
the tests force each fallback path.
"""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys

MODULES = ("fitz", "pdfminer", "pdfplumber", "pypdf", "PyPDF2", "pypdfium2", "PIL")
DISTRIBUTIONS = {"fitz": ("PyMuPDF", "pymupdf"), "pdfminer": ("pdfminer.six", "pdfminer-six"),
                 "pdfplumber": ("pdfplumber",), "pypdf": ("pypdf",), "PyPDF2": ("PyPDF2",),
                 "pypdfium2": ("pypdfium2",), "PIL": ("Pillow", "pillow")}
TOOLS = ("pdftotext", "pdftoppm", "pdftohtml", "pdfinfo", "pdftocairo", "mutool", "qpdf",
         "tesseract", "gs")
_EXTRA_DIRS = ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", "/usr/local/poppler/bin",
               "/opt/poppler/bin", "/snap/bin")

_cache = {}


def disabled():
    raw = os.environ.get("PAPERTRACE_DISABLE", "")
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def module_present(name):
    """True when a module can be imported, found without importing it (imports can take seconds)."""
    key = "spec:" + name
    if key in _cache:
        return _cache[key]
    ok = False
    if name.lower() not in disabled():
        try:
            import importlib.util
            ok = importlib.util.find_spec(name) is not None
        except Exception:
            ok = False
    _cache[key] = ok
    return ok


def has_module(name):
    """The imported module, or None when it is missing or disabled."""
    key = "mod:" + name
    if key in _cache:
        return _cache[key]
    mod = None
    if name.lower() not in disabled():
        try:
            mod = importlib.import_module(name)
        except Exception:
            mod = None
    _cache[key] = mod
    return mod


def find_tool(name):
    """Path of a command line tool, or None when it is missing or disabled."""
    key = "tool:" + name
    if key in _cache:
        return _cache[key]
    path = None
    if name.lower() not in disabled():
        override = os.environ.get("PAPERTRACE_" + name.upper())
        if override and os.path.exists(override):
            path = override
        else:
            path = shutil.which(name)
            if not path:
                for d in _EXTRA_DIRS:
                    cand = os.path.join(d, name)
                    if os.path.isfile(cand) and os.access(cand, os.X_OK):
                        path = cand
                        break
    _cache[key] = path
    return path


def reset_cache():
    _cache.clear()


def run(cmd, timeout=120, input_bytes=None):
    """Run a command. Returns (exit code, stdout bytes, stderr text); never raises."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, input=input_bytes,
                           timeout=timeout)
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        return 124, b"", "timeout after %s s" % timeout
    except Exception as exc:  # missing binary, permission, ...
        return 127, b"", "%s: %s" % (type(exc).__name__, exc)


def module_version(name):
    """Version of an installed module from its package metadata, without importing it."""
    if not module_present(name):
        return None
    try:
        from importlib import metadata
    except ImportError:         # Python 3.7
        return "present"
    for dist in DISTRIBUTIONS.get(name, (name,)):
        try:
            return metadata.version(dist)
        except Exception:
            continue
    return "present"


def tool_version(name):
    path = find_tool(name)
    if not path:
        return None
    flag = "--version" if name in ("tesseract", "qpdf", "gs") else "-v"
    if name == "mutool":
        flag = "-v"
    code, out, err = run([path, flag], timeout=15)
    text = (out.decode("utf-8", "replace") + "\n" + err).strip()
    for line in text.splitlines():
        line = line.strip()
        if line:
            return line[:80]
    return "present"


def tesseract_langs():
    key = "tesslangs"
    if key in _cache:
        return _cache[key]
    langs = []
    path = find_tool("tesseract")
    if path:
        code, out, err = run([path, "--list-langs"], timeout=20)
        text = out.decode("utf-8", "replace") + "\n" + err
        for line in text.splitlines():
            line = line.strip()
            if line and " " not in line and ":" not in line and "/" not in line and "\\" not in line:
                langs.append(line)
    _cache[key] = langs
    return langs


def text_backends():
    """Names of the text extraction backends that can run here, best first."""
    names = []
    if module_present("fitz"):
        names.append("pymupdf")
    if module_present("pdfminer"):
        names.append("pdfminer")
    if find_tool("pdftotext"):
        names.append("poppler")
    if module_present("pypdf") or module_present("PyPDF2"):
        names.append("pypdf")
    return names


def can_render():
    return bool(module_present("fitz") or find_tool("pdftoppm") or module_present("pypdfium2") or find_tool("mutool"))


def can_ocr():
    return bool(find_tool("tesseract")) and can_render()


def probe():
    """A report of the environment, written into the result so a run can be reproduced."""
    return {
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "platform": sys.platform,
        "cpu_count": os.cpu_count() or 1,
        "modules": {m: module_version(m) for m in MODULES if module_version(m)},
        "tools": {t: find_tool(t) for t in TOOLS if find_tool(t)},
        "text_backends": text_backends(),
        "render": can_render(),
        "ocr": can_ocr(),
        "ocr_languages": tesseract_langs() if find_tool("tesseract") else [],
        "disabled": sorted(disabled()),
    }


_RANK = {"fitz": 4, "pdfplumber": 3, "pdfminer": 2, "pypdf": 1, "PyPDF2": 1}


def _best_rank_here():
    best = 0
    for name, rank in _RANK.items():
        if module_present(name):
            best = max(best, rank)
    return best


def _candidate_interpreters():
    seen = set()
    names = ["python3", "python", "python3.13", "python3.12", "python3.11", "python3.10", "python3.9"]
    cands = []
    for n in names:
        p = shutil.which(n)
        if p:
            cands.append(p)
    for pattern_dir in ("/opt", "/usr/local", "/app", "/workspace", os.path.expanduser("~")):
        if pattern_dir.startswith("/") and os.name != "posix":
            continue        # on Windows these would be folders at the root of the current drive
        if not os.path.isdir(pattern_dir):
            continue
        try:
            entries = sorted(os.listdir(pattern_dir))
        except OSError:
            continue
        for e in entries[:60]:
            for tail in ("bin/python3", "bin/python", ".venv/bin/python", "venv/bin/python"):
                p = os.path.join(pattern_dir, e, tail)
                if os.path.isfile(p):
                    cands.append(p)
    for extra in ("/opt/conda/bin/python", "/usr/bin/python3", "/usr/local/bin/python3",
                  os.path.join(os.environ.get("VIRTUAL_ENV", ""), "bin", "python")):
        if extra and os.path.isfile(extra):
            cands.append(extra)
    out = []
    here = os.path.realpath(sys.executable)
    for c in cands:
        r = os.path.realpath(c)
        if r in seen or r == here:
            continue
        seen.add(r)
        out.append(c)
    return out[:12]


def better_interpreter():
    """Another Python on this machine that has a stronger PDF library, or None.

    Looked up only when this interpreter has neither PyMuPDF nor pdfplumber, because the
    scientific Python of an image is often not the one on PATH.
    """
    if os.environ.get("PAPERTRACE_REEXEC") or os.environ.get("PAPERTRACE_DISABLE"):
        return None
    here = _best_rank_here()
    if here >= 3:
        return None
    probe_code = ("import importlib,sys\n"
                  "r=0\n"
                  "for n,k in (('fitz',4),('pdfplumber',3),('pdfminer',2),('pypdf',1)):\n"
                  "    try:\n"
                  "        importlib.import_module(n); r=max(r,k)\n"
                  "    except Exception: pass\n"
                  "print(r)\n")
    best = (here, None)
    for cand in _candidate_interpreters():
        code, out, err = run([cand, "-c", probe_code], timeout=20)
        if code != 0:
            continue
        try:
            rank = int(out.decode("ascii", "replace").strip().splitlines()[-1])
        except Exception:
            continue
        if rank > best[0]:
            best = (rank, cand)
    return best[1]
