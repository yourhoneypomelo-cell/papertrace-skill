"""Extraction backends. Each one returns the same DocData, so layout analysis is shared."""
from __future__ import annotations

ORDER = ("pymupdf", "pdfminer", "poppler", "pypdf")
ALIASES = {"fitz": "pymupdf", "mupdf": "pymupdf", "pdfplumber": "pdfminer", "pdftotext": "poppler",
           "pypdf2": "pypdf"}


def get(name):
    """The backend module for a name in ORDER (or one of its aliases)."""
    name = ALIASES.get(name.lower(), name.lower())
    if name == "pymupdf":
        from . import pymupdf_backend as mod
    elif name == "pdfminer":
        from . import pdfminer_backend as mod
    elif name == "poppler":
        from . import poppler_backend as mod
    elif name == "pypdf":
        from . import pypdf_backend as mod
    else:
        raise KeyError(name)
    return mod


def available():
    """Names of the backends that can run on this machine, best first."""
    out = []
    for name in ORDER:
        try:
            if get(name).available():
                out.append(name)
        except Exception:
            continue
    return out
