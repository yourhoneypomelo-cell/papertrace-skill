#!/usr/bin/env python3
"""Entry point of the PaperTrace skill.

    python3 pt.py            parse the case in /input, write /app/output/result.json
    python3 pt.py --help     list the commands (find, show, table, set, finalize, ...)

The script needs no installation: it uses the package that sits next to it and whatever
PDF tools the machine already has.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

if sys.version_info < (3, 7):
    sys.stderr.write("PaperTrace needs Python 3.7 or newer; this is %s\n" % sys.version.split()[0])
    sys.exit(2)

from papertrace.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
