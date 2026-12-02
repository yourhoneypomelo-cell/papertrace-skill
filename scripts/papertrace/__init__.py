"""PaperTrace: evidence-anchored parsing of scientific PDFs.

Every backend yields words with a page, a box and font facts; one layout analysis turns
them into blocks in reading order, and every block, table, equation and reference keeps
the page and box it came from.
"""

__version__ = "1.1.0"
