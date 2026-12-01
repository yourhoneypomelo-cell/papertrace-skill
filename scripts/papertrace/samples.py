"""Generated page layouts with a known ground truth.

Each function writes a small PDF with the standard library and returns the facts a correct
parse must reproduce. The layouts are the hard cases of reading order and table structure,
one per file, so a failure points at one cause. They are synthetic: none is a contest case.
The tests and `pt.py benchmark` use them; they are free to reuse for any other parser.
"""
from __future__ import annotations

from .minipdf import MiniPDF, text_width

FILL = ("Each sentence of this filler keeps the column as full as a real paper would, so that the "
        "space between the columns is the only white stripe that runs down the page. ")


def three_columns(path):
    """Three text columns under a full-width title. Markers must be read C1, C2, C3."""
    pdf = MiniPDF()
    pdf.new_page()
    title = "Three Columns of Text Under One Title"
    pdf.text((612 - text_width(title, 16, "bold")) / 2, 80, title, 16, "bold")
    xs = (48.0, 222.0, 396.0)
    width = 162.0
    for k, x in enumerate(xs):
        y = 130
        for n in range(3):
            y = pdf.paragraph(x, y, "C%d-P%d starts here. " % (k + 1, n + 1) + FILL + FILL, width, 9, indent=0)
            y += 6
    pdf.save(path)
    return ["C1-P1", "C1-P2", "C1-P3", "C2-P1", "C2-P2", "C2-P3", "C3-P1", "C3-P2", "C3-P3"]


def spanning_block(path):
    """Two columns, a full-width block in the middle of the page, then two columns again."""
    pdf = MiniPDF()
    pdf.new_page()
    left, right, w = 54.0, 315.0, 243.0
    y_l = pdf.paragraph(left, 90, "TOP-LEFT text above the wide block. " + FILL + FILL, w, 10)
    y_r = pdf.paragraph(right, 90, "TOP-RIGHT text above the wide block. " + FILL + FILL, w, 10)
    y = max(y_l, y_r) + 24
    y = pdf.paragraph(54, y, "WIDE-BLOCK runs across both columns from the left margin to the right margin and "
                      "must be read after everything above it and before everything below it. " + FILL, 504, 10)
    y += 24
    pdf.paragraph(left, y, "BOTTOM-LEFT text below the wide block. " + FILL + FILL, w, 10)
    pdf.paragraph(right, y, "BOTTOM-RIGHT text below the wide block. " + FILL + FILL, w, 10)
    pdf.save(path)
    return ["TOP-LEFT", "TOP-RIGHT", "WIDE-BLOCK", "BOTTOM-LEFT", "BOTTOM-RIGHT"]


def aligned_paragraph_gaps(path):
    """Two columns whose paragraph gaps fall at the same height: the classic XY-cut trap.

    The paragraphs are also written to the file row by row (L1, R1, L2, R2, ...), so the
    order of the content stream is not the reading order either.
    """
    pdf = MiniPDF()
    pdf.new_page()
    left, right, w = 54.0, 315.0, 243.0
    y = 90
    for n in range(4):
        ya = pdf.paragraph(left, y, "L%d begins. " % (n + 1) + FILL, w, 10)
        yb = pdf.paragraph(right, y, "R%d begins. " % (n + 1) + FILL, w, 10)
        y = max(ya, yb) + 10       # the same extra gap in both columns
    order = ["L1 begins", "L2 begins", "L3 begins", "L4 begins", "R1 begins", "R2 begins", "R3 begins", "R4 begins"]
    pdf.save(path)
    return order


def headings_over_columns(path):
    """The first page of a conference paper: a grid of author names, then two columns that each start
    with a heading at the same height, "ABSTRACT" on the left and "KEYWORDS" on the right.

    Read as a row, the two headings become one line across the page and the abstract loses its
    heading. Each belongs to the column under it. The names of the grid are read row by row.
    """
    pdf = MiniPDF()
    pdf.new_page()
    title = "Headings That Stand Side by Side Over Two Columns"
    pdf.text((612 - text_width(title, 16, "bold")) / 2, 80, title, 16, "bold")
    authors = [("Ada Stone", "Ben Field", "Cy Marsh"), ("Dee Brook", "Eli Wood", "Fay Hill")]
    y = 112.0
    for row in authors:
        for k, name in enumerate(row):
            cx = 126.0 + 180.0 * k
            for dy, (line, size) in enumerate(((name, 11), ("Institute of Layout Studies", 9), ("North City", 9),
                                               ("%s@example.org" % name.split()[0].lower(), 9))):
                pdf.text(cx - text_width(line, size) / 2.0, y + 11.5 * dy, line, size)
        y += 58.0
    y += 6.0
    # stored column by column, as a typesetting system writes the page: the left column first
    pdf.text(54, y, "ABSTRACT", 10, "bold")
    keywords = "page layout, reading order, column detection"
    left = pdf.paragraph(54, y + 15, "LEFT-ABSTRACT says what the paper is about. " + FILL + FILL, 240, 9) + 6
    pdf.paragraph(54, left, "LEFT-SECOND paragraph of the abstract. " + FILL + FILL + FILL, 240, 9)
    pdf.text(318, y, "KEYWORDS", 10, "bold")
    pdf.text(318, y + 15, keywords, 9)
    pdf.text(318, y + 39, "1 INTRODUCTION", 10, "bold")
    right = pdf.paragraph(318, y + 54, "RIGHT-FIRST paragraph of the introduction. " + FILL + FILL, 240, 9) + 6
    pdf.paragraph(318, right, "RIGHT-SECOND paragraph of the introduction. " + FILL + FILL, 240, 9)
    pdf.save(path)
    return {"markers": ["ABSTRACT", "LEFT-ABSTRACT", "LEFT-SECOND", "KEYWORDS", "page layout", "1 INTRODUCTION",
                        "RIGHT-FIRST", "RIGHT-SECOND"],
            "authors": [n for row in authors for n in row], "keywords": keywords.split(", "), "title": title}


def numbers_near_the_margins(path):
    """Three pages with a running head that ends in a year and a page number at the foot. On page 2 the
    first line of text holds a small fraction, so its numerator "1" stands alone in the top margin.

    That "1" is part of the text, not a page number, and the year of the running head is not a
    printed page number either: it is the same on every page.
    """
    pdf = MiniPDF()
    head = "Proceedings of the Layout Meeting 2015"
    for n in (1, 2, 3):
        pdf.new_page()
        pdf.text((612 - text_width(head, 9)) / 2, 40, head, 9)
        pdf.text(306 - text_width(str(n), 10) / 2, 760, str(n), 10)
        y = 80.0
        if n == 2:
            lead = "PAGE-TWO starts with a formula in its first line: the mean is "
            pdf.text(72, y, lead, 10)
            x = 72 + text_width(lead, 10) + 1.0
            pdf.text(x + 0.5, y - 4.6, "1", 7)
            pdf.line(x, y - 2.6, x + 5.6, y - 2.6, 0.3)
            pdf.text(x + 0.3, y + 3.2, "N", 7)
            pdf.text(x + 8.6, y, "of the sum of all values.", 10)
            y += 12
        else:
            first = {1: "PAGE-ONE opens the document with plain text. ", 3: "PAGE-THREE closes it in the same way. "}[n]
            y = pdf.paragraph(72, y, first + FILL, 460, 10)
        for k in range(3):
            y = pdf.paragraph(72, y + 8, FILL + FILL, 460, 10)
    pdf.save(path)
    return {"header": head, "pages": ["1", "2", "3"], "sentence": "the mean is 1/N of the sum of all values."}


def narrow_top_margin(path):
    """Four pages of two columns whose text begins half an inch from the top edge, with no running head.

    The first line of each column stands where other documents print their running head. Page 3 opens
    with a one-line heading that has white space under it, and a line of small print closes page 1.
    Only that line and the page numbers are furniture.
    """
    pdf = MiniPDF()
    left, right, w = 54.0, 315.0, 243.0
    firsts = []
    note = "Accepted at the Layout Meeting, to appear."
    names = ("ALPHA", "BRAVO", "CHARLIE", "DELTA")
    pool = ("layout analysis reads a page as people do and keeps each column whole while the gutter stays white "
            "from top to bottom so that order follows the columns and never the rows of the page").split()

    def filler(seed):
        # no two pages hold the same line: text that repeats from page to page is what a running head does
        step = 3 + seed % 5
        return " ".join(pool[(seed * 7 + k * step) % len(pool)] for k in range(64)).capitalize() + ". "

    for n in (1, 2, 3, 4):
        pdf.new_page()
        pdf.text(306 - text_width(str(n), 10) / 2, 776, str(n), 10)
        y_l = y_r = 44.0
        if n == 1:
            pdf.text(306 - text_width(note, 8) / 2, 758, note, 8)
        if n == 3:
            pdf.text(left, y_l, "TOP-HEADING Results", 10, "bold")
            y_l += 26
            firsts.append("TOP-HEADING Results")
        for col, x in (("LEFT", left), ("RIGHT", right)):
            y = y_l if col == "LEFT" else y_r
            mark = "%s-%s opens this column. " % (names[n - 1], col)
            firsts.append(mark.strip())
            for k in range(4):
                seed = 16 * n + 8 * (col == "RIGHT") + k
                y = pdf.paragraph(x, y, (mark if k == 0 else "") + filler(seed), w, 10, leading=11.5) + 7
    pdf.save(path)
    return {"firsts": firsts, "note": note, "pages": ["1", "2", "3", "4"]}


def right_column_first_in_file(path):
    """Two columns; the file holds the right column before the left one.

    A PDF may store its text in any order. A reader that follows the content stream reads
    this page right column first; the positions on the page say otherwise.
    """
    pdf = MiniPDF()
    pdf.new_page()
    left, right, w = 54.0, 315.0, 243.0
    y = pdf.paragraph(right, 90, "RIGHT-TOP is stored first but stands in the second column. " + FILL + FILL, w, 10)
    pdf.paragraph(right, y + 10, "RIGHT-END closes the page. " + FILL + FILL, w, 10)
    y = pdf.paragraph(left, 90, "LEFT-TOP is stored after the right column but is read first. " + FILL + FILL, w, 10)
    pdf.paragraph(left, y + 10, "LEFT-END ends the first column. " + FILL + FILL, w, 10)
    pdf.save(path)
    return ["LEFT-TOP", "LEFT-END", "RIGHT-TOP", "RIGHT-END"]


def overlong_line(path):
    """Two columns; one line of the left column runs across the gutter into the right column's area."""
    pdf = MiniPDF()
    pdf.new_page()
    left, right, w = 54.0, 315.0, 243.0
    y = pdf.paragraph(left, 90, "LEFT-A starts the left column. " + FILL + FILL, w, 10)
    pdf.text(left, y, "https://example.org/a/very/long/address/that/does/not/fit/the/column/width/at/all", 10)
    y += 12
    pdf.paragraph(left, y, "LEFT-B ends the left column. " + FILL + FILL + FILL, w, 10)
    y2 = pdf.paragraph(right, 90, "RIGHT-A starts the right column. " + FILL + FILL, w, 10)
    y2 += 24      # leave the row of the long address free on the right
    pdf.paragraph(right, y2, "RIGHT-B ends the right column. " + FILL + FILL + FILL, w, 10)
    pdf.save(path)
    return ["LEFT-A", "LEFT-B", "RIGHT-A", "RIGHT-B"]


def grid_table(path):
    """A fully ruled table: a label spanning two rows and a header spanning two columns."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, "The table below is drawn with a full grid of rules.", 460, 10)
    pdf.text(72, 124, "Table 1. Scores by group and split.", 9)
    xs = (72.0, 172.0, 262.0, 352.0)
    ys = (134.0, 152.0, 170.0, 188.0, 206.0, 224.0)
    for y in ys:
        x_from = xs[0]
        if y == ys[3]:
            x_from = xs[1]          # no rule under "Group A" in the first column: it spans two rows
        pdf.line(x_from, y, xs[-1], y, 0.6)
    for k, x in enumerate(xs):
        if k == 2:
            pdf.line(x, ys[1], x, ys[-1], 0.6)   # no rule between the two columns under "Score"
        else:
            pdf.line(x, ys[0], x, ys[-1], 0.6)
    pdf.text(xs[0] + 6, 146, "Group", 9, "bold")
    pdf.text(xs[1] + 60, 146, "Score", 9, "bold")
    pdf.text(xs[1] + 6, 164, "dev", 9, "bold")
    pdf.text(xs[2] + 6, 164, "test", 9, "bold")
    pdf.text(xs[0] + 6, 191, "Group A", 9)
    pdf.text(xs[1] + 6, 182, "0.71", 9)
    pdf.text(xs[2] + 6, 182, "0.69", 9)
    pdf.text(xs[1] + 6, 200, "0.74", 9)
    pdf.text(xs[2] + 6, 200, "0.70", 9)
    pdf.text(xs[0] + 6, 218, "Group B", 9)
    pdf.text(xs[1] + 6, 218, "0.80", 9)
    pdf.text(xs[2] + 6, 218, "0.77", 9)
    pdf.paragraph(72, 252, "Text after the table continues here and is not part of it.", 460, 10)
    pdf.save(path)
    return {"label": "Table 1"}


def group_header_table(path):
    """A table with inner rules only: no rule along its top or bottom, and a rule under two
    groups of header cells that spans only the columns of those groups.

    The first horizontal rule of this table is the short one, which is how a parser comes to
    report the right-hand columns as a table of their own.
    """
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, "The table below has rules between its cells and none around it.", 460, 10)
    pdf.text(72, 122, "Table 1. Accuracy on two splits for three models.", 9)
    xs = (72.0, 172.0, 252.0, 322.0, 392.0, 462.0, 532.0)
    top, y_group, y_head, y_mid, bottom = 130.0, 144.0, 158.0, 186.0, 214.0
    pdf.line(xs[2], y_group, xs[6], y_group, 0.5)             # under "Validation" and "Test" only
    pdf.line(xs[0], y_head, xs[6], y_head, 0.5)
    pdf.line(xs[0], y_head + 2.4, xs[6], y_head + 2.4, 0.5)   # double rule under the header
    pdf.line(xs[0], y_mid, xs[6], y_mid, 0.5)
    for k in (1, 2, 4):
        pdf.line(xs[k], top, xs[k], bottom, 0.5)
    for k in (3, 5):
        pdf.line(xs[k], y_group, xs[k], bottom, 0.5)          # between the two columns of a group
    pdf.text(xs[0] + 6, 148, "Model", 9, "bold")
    pdf.text(xs[1] + 6, 148, "Data", 9, "bold")
    pdf.text(xs[2] + 44, 140, "Validation", 9, "bold")
    pdf.text(xs[4] + 58, 140, "Test", 9, "bold")
    for k, name in ((2, "top-1"), (3, "top-5"), (4, "top-1"), (5, "top-5")):
        pdf.text(xs[k] + 6, 154, name, 9, "bold")
    rows = [["Small", "Set A", "71.2", "90.1", "70.4", "89.7"], ["Small", "Set B", "72.9", "91.0", "71.8", "90.2"],
            ["Large", "Set A", "78.4", "94.0", "77.6", "93.5"], ["Large", "Set B", "79.3", "94.6", "78.1", "93.9"]]
    for n, row in enumerate(rows):
        y = (171.0, 181.0, 199.0, 209.0)[n]
        for k, cell in enumerate(row):
            pdf.text(xs[k] + 6, y, cell, 9)
    pdf.paragraph(72, 240, "Text after the table continues here and is not part of it.", 460, 10)
    pdf.save(path)
    return rows


def stacked_tables_caption_under(path):
    """Two tables with rules, each with its caption under it, one right after the other."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, "Two tables follow, each with its caption placed under it.", 460, 10)
    y = 110
    truth = []
    for n, rows in enumerate(([["Model", "Top-1", "Top-5"], ["Small", "71.2", "90.1"], ["Large", "78.4", "94.0"]],
                              [["Split", "Items", "Share"], ["Train", "8000", "0.8"], ["Test", "2000", "0.2"]]), 1):
        pdf.line(72, y, 372, y, 0.8)
        y += 12
        for k, cell in enumerate(rows[0]):
            pdf.text(78 + 100 * k, y, cell, 9, "bold")
        y += 5
        pdf.line(72, y, 372, y, 0.5)
        for row in rows[1:]:
            y += 12
            for k, cell in enumerate(row):
                pdf.text(78 + 100 * k, y, cell, 9)
        y += 5
        pdf.line(72, y, 372, y, 0.8)
        y += 13
        pdf.text(72, y, "Table %d. Caption placed under table number %d." % (n, n), 9)
        y += 22
        truth.append(rows)
    pdf.paragraph(72, y + 10, "Running text after both tables.", 460, 10)
    pdf.save(path)
    return truth


def author_year_references(path):
    """A reference list without markers: each entry hangs under its first line, with white space between
    the entries. One entry has two lines only, and the last entry of page 1 goes on at the head of page 2."""
    pdf = MiniPDF()
    pdf.new_page()
    y = pdf.paragraph(72, 90, "FIRST paragraph of the paper. " + FILL + FILL, 460, 10) + 12
    pdf.text(72, y, "References", 12, "bold")
    y += 20
    entries = [
        ["Alan Akbik, Duncan Blythe, and Roland Vollgraf. 2018. Contextual string embeddings for the labeling",
         "of sequences in long documents. In Proceedings of the Layout Meeting on Computational",
         "Linguistics, pages 1638-1649."],
        ["Zihan Chen, Hongbo Zhang, Xiaoji Zhang, and Leqi Zhao. 2018.", "Quora question pairs."],
        ["Kevin Clark, Minh-Thang Luong, Christopher Manning, and Quoc Le. 2018. Semi-supervised sequence",
         "modeling with cross-view training of the encoder. In Proceedings of the Meeting on Empirical",
         "Methods, pages 1914-1925."],
        ["Ronan Collobert and Jason Weston. 2008. A unified architecture for natural language processing: Deep",
         "neural networks with multitask learning. In Proceedings of the 25th Meeting on Machine",
         "Learning, pages 160-167."],
        ["Alex Wang, Amanpreet Singh, Julian Michael, Felix Hill, and Samuel Bowman. 2018. Glue: A multi-task",
         "benchmark and analysis platform"],
    ]
    for lines in entries:
        for k, line in enumerate(lines):
            pdf.text(72 + (11 if k else 0), y, line, 9)
            y += 11
        y += 6
    pdf.new_page()
    y = 90.0
    for line in ("for natural language understanding. In Proceedings of the 2018 Workshop on Analyzing",
                 "and Interpreting Networks, pages 353-355."):
        pdf.text(83, y, line, 9)
        y += 11
    y += 6
    for k, line in enumerate(("Adina Williams, Nikita Nangia, and Samuel Bowman. 2018. A broad-coverage challenge corpus for",
                              "sentence understanding through inference. In Proceedings of the Meeting, pages 1112-1122.")):
        pdf.text(72 + (11 if k else 0), y, line, 9)
        y += 11
    pdf.save(path)
    return 6


def table_captioned_as_figure(path):
    """A table of values between three rules whose caption, under it, calls it a figure.

    Its numbers are set flush right under heads that are wider than they are, so each head reaches over
    the white stripe between the columns of the values and stands close to the next head.
    """
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, "The results of all runs are compared below, and the text goes on after them.", 460, 10)
    rows = [["Model", "Resolution", "Crops", "Models", "Top-1 error", "Top-5 error"],
            ["Small net", "224", "144", "7", "-", "6.67%"],
            ["Deep net low", "256", "-", "1", "-", "7.96%"],
            ["Deep net high", "512", "-", "1", "24.88", "7.42%"],
            ["Wide net single", "224", "1", "1", "25.2%", "7.82%"],
            ["Wide net many", "224", "144", "6", "20.1%", "4.9%"]]
    rights = (None, 268.0, 304.0, 346.0, 403.0, 460.0)      # the right edge of each column of values
    y = 120.0
    pdf.line(72, y, 466, y, 0.6)
    for n, row in enumerate(rows):
        y += 12.0
        pdf.text(78, y, row[0], 9)
        for k in range(1, 6):
            pdf.text(rights[k] - text_width(row[k], 9), y, row[k], 9)
        if n == 0:
            y += 4.0
            pdf.line(72, y, 466, y, 0.4)
    y += 5.0
    pdf.line(72, y, 466, y, 0.6)
    caption = "Figure 1: Comparison of all runs on the validation set."
    pdf.text(72, y + 16, caption, 9)
    pdf.paragraph(72, y + 44, "The paragraph after the figure is ordinary running text that fills the line from "
                  "margin to margin so that nobody takes it for a row of the table.", 460, 10)
    pdf.save(path)
    return {"rows": rows, "label": "Figure 1", "caption": caption}


def unruled_table(path):
    """A table without any rule: columns only by alignment, under its caption."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, "A table set without rules follows; its columns are aligned.", 460, 10)
    pdf.text(72, 120, "Table 1. Alloy composition in weight percent.", 9)
    rows = [["Alloy", "Fe", "Cr", "Ni"], ["A-17", "70.1", "18.2", "8.1"], ["B-22", "65.4", "22.0", "9.9"],
            ["C-31", "61.0", "25.3", "12.2"]]
    y = 136
    for row in rows:
        for k, cell in enumerate(row):
            pdf.text(78 + 90 * k, y, cell, 9)
        y += 12
    pdf.paragraph(72, y + 16, "The paragraph after the table is ordinary running text that fills the line "
                  "from margin to margin so that nobody takes it for a table row.", 460, 10)
    pdf.save(path)
    return rows


def headings(path):
    """Numbered headings on three levels, a run-in heading and an unnumbered one."""
    pdf = MiniPDF()
    pdf.new_page()
    y = 90
    items = [("1 Introduction", 12, "bold"), None, ("2 Methods", 12, "bold"), None,
             ("2.1 Data Collection", 11, "bold"), None, ("2.1.1 Sampling Scheme", 10, "bold"), None,
             ("2.2 Model", 11, "bold"), None, ("3 Results", 12, "bold"), None,
             ("Acknowledgments", 12, "bold"), None]
    for it in items:
        if it is None:
            y = pdf.paragraph(72, y, FILL + FILL, 460, 10) + 10
        else:
            pdf.text(72, y, it[0], it[1], it[2])
            y += 18
    pdf.save(path)
    return [("1", "Introduction", 1), ("2", "Methods", 1), ("2.1", "Data Collection", 2),
            ("2.1.1", "Sampling Scheme", 3), ("2.2", "Model", 2), ("3", "Results", 1), ("", "Acknowledgments", 1)]


def cross_page_paragraph(path):
    """A paragraph that breaks off at the foot of page 1 and continues on page 2."""
    pdf = MiniPDF()
    pdf.new_page()
    y = 90
    y = pdf.paragraph(72, y, "FIRST paragraph of the page. " + FILL, 460, 10) + 10
    pdf.text(72, y, "SECOND paragraph begins on this page and its sentence is not yet", 10)
    pdf.new_page()
    y = pdf.paragraph(72, 90, "finished until the next page, where it goes on in the same words. " + FILL, 460, 10) + 10
    pdf.paragraph(72, y, "THIRD paragraph stands alone. " + FILL, 460, 10)
    pdf.save(path)


def hyphen_cases(path):
    """Line-end hyphens: a broken word, and a compound that keeps its hyphen."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.text(72, 90, "The measurement was repeated for every sample of the experi-", 10)
    pdf.text(72, 102, "ment, and the model reads the page from left-", 10)
    pdf.text(72, 114, "to-right in every case that was tested here.", 10)
    pdf.save(path)


def formulas(path):
    """Formulas whose parts stand over each other: a fraction, a sum with limits, a root under a
    fraction bar, a limit under "max", and a small fraction inside a line of text.

    Read row by row, the first formula comes out as "1 N y = ∑ xi N i=1": the numerator before
    the line it belongs to, the limits after it. The positions are those a typesetting system
    uses: the bar on the axis of the line, the limits centred on the sign.
    """
    from .minipdf import ROOT, SUM
    pdf = MiniPDF()
    pdf.new_page()
    y = pdf.paragraph(72, 90, "FIRST paragraph before the formulas. " + FILL, 460, 10)

    b = y + 22                                        # y = (1/N) sum_{i=1}^{N} x_i          (1)
    pdf.text(190, b, "y =", 10)
    pdf.text(212.5, b - 6.8, "1", 10)
    pdf.line(210, b - 2.5, 220.5, b - 2.5, 0.4)
    pdf.text(211.4, b + 6.9, "N", 10)
    pdf.text(226, b + 2.5, SUM, 14, "symbol")
    pdf.text(228.5, b - 10.5, "N", 7)
    pdf.text(226.2, b + 12.5, "i=1", 7)
    pdf.text(240, b, "x", 10)
    pdf.text(245.2, b + 1.5, "i", 7)
    pdf.text(518, b, "(1)", 10)

    b += 44                                           # r = a / sqrt(b + c)                  (2)
    pdf.text(190, b, "r =", 10)
    pdf.text(221, b - 6.8, "a", 10)
    pdf.line(207, b - 2.5, 241, b - 2.5, 0.4)
    pdf.text(208, b + 8.4, ROOT, 10, "symbol")
    pdf.line(213.5, b + 0.2, 240, b + 0.2, 0.4)       # the bar over the radicand starts at the root sign
    pdf.text(214.5, b + 8.4, "b + c", 10)
    pdf.text(518, b, "(2)", 10)

    b += 40                                           # m = max_k a_k, the limit centred under "max"
    pdf.text(190, b, "m =", 10)
    pdf.text(209, b, "max", 10)
    pdf.text(215.6, b + 6.8, "k", 7)
    pdf.text(230, b, "a", 10)
    pdf.text(235.8, b + 1.5, "k", 7)
    pdf.text(518, b, "(3)", 10)

    y = b + 26                                        # a line of text with a small fraction in it
    lead = "SECOND paragraph. The step is "
    pdf.text(72, y, lead, 10)
    x = 72 + text_width(lead, 10) + 1.0
    pdf.text(x + 0.5, y - 4.6, "1", 7)
    pdf.line(x, y - 2.6, x + 5.0, y - 2.6, 0.3)
    pdf.text(x + 0.5, y + 3.2, "2", 7)
    pdf.text(x + 8.0, y, "of the width, and the text goes on to the end of this line.", 10)
    pdf.paragraph(72, y + 12, FILL, 460, 10)
    pdf.save(path)
    return {"equations": [("1", "y = (1/N) \u2211i=1N xi", "y = (1/N) \u2211_{i=1}^{N} x_{i}"),
                          ("2", "r = a/\u221a(b + c)", None),
                          ("3", "m = maxk ak", "m = max_{k} a_{k}")],
            "inline": "The step is 1/2 of the width"}


def underlined(path):
    """A word with a rule under it in running text, and a line under a short heading.

    A rule with text above and below it is what a fraction bar is. Here the text above goes
    on to both sides and the lines are prose: nothing may be joined across the rule.
    """
    pdf = MiniPDF()
    pdf.new_page()
    words = "The method is described in the section on evaluation and in the appendix as well."
    pdf.text(72, 90, words, 10)
    x0 = 72 + text_width("The method is described in the section on ", 10)
    pdf.line(x0, 91.6, x0 + text_width("evaluation", 10), 91.6, 0.4)
    pdf.text(72, 102, "A second line of the same paragraph follows the first one directly here.", 10)
    pdf.text(72, 114, "The third line ends the paragraph of this small sample page.", 10)
    pdf.text(72, 150, "Remarks", 10)
    pdf.line(72, 151.6, 72 + text_width("Remarks", 10), 151.6, 0.4)
    pdf.text(72, 162, "A fourth line stands under the rule of the short heading above.", 10)
    pdf.save(path)
    return ["The method is described in the section on evaluation and in the appendix as well.",
            "A second line of the same paragraph follows the first one directly here."]


def wide_formula(path):
    """A formula that fills the column from edge to edge, with its number directly after it at the
    right margin; no line of it is set apart, so only its content shows that it is a formula."""
    pdf = MiniPDF()
    pdf.new_page()
    body = "E = a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9 + b1 + b2 + b3 + b4 + b5 + b6 + b7 + b8"
    number = "(7)"
    # the column is as wide as the formula, a word space and the number together
    width = text_width(body, 10) + 6.0 + text_width(number, 10)
    y = pdf.paragraph(72, 90, "FIRST paragraph before the formula. " + FILL, width, 10)
    b = y + 20
    pdf.text(72, b, body, 10)
    pdf.text(72 + width - text_width(number, 10), b, number, 10)
    pdf.paragraph(72, b + 24, "SECOND paragraph after the formula. " + FILL, width, 10)
    pdf.save(path)
    return {"number": "7", "text": body}


def equation_number_below(path):
    """A formula in two rows that fills its column, with its number alone on the line under it."""
    pdf = MiniPDF()
    pdf.new_page()
    rows = ["E = a1 + a2 + a3 + a4 + a5 + a6 + a7 + a8 + a9 + b1 + b2 + b3 + b4 + b5 + b6 + b7",
            "+ c1 + c2 + c3 + c4 + c5 + c6 + c7 + c8 + c9 + d1 + d2 + d3 + d4 + d5 + d6 + d7"]
    width = max(text_width(r, 10) for r in rows)
    y = pdf.paragraph(72, 90, "FIRST paragraph before the formula. " + FILL, width, 10)
    b = y + 20
    pdf.text(72, b, rows[0], 10)
    pdf.text(72 + width - text_width(rows[1], 10), b + 13, rows[1], 10)
    number = "(4)"
    pdf.text(72 + width - text_width(number, 10), b + 26, number, 10)
    pdf.paragraph(72, b + 50, "SECOND paragraph after the formula. " + FILL, width, 10)
    pdf.save(path)
    return {"number": "4", "text": "\n".join(rows)}


def small_caps_sections(path):
    """Headings in small capitals without bold type, a reference list, and an appendix after it.

    Small capitals are a first letter of full size and the rest in smaller type: the file stores
    "INTRODUCTION", and the heading reads "Introduction". Inside the reference list a line that
    starts with a number is an entry; the appendix goes on with the numbers of the sections
    instead and ends the list.
    """
    pdf = MiniPDF()
    pdf.new_page()

    def heading(y, number, title):
        x = 72.0
        if number:
            pdf.text(x, y, number, 10)
            x += text_width(number + " ", 10)
        for word in title.split():
            pdf.text(x, y, word[0], 10)
            x += text_width(word[0], 10)
            pdf.text(x, y, word[1:], 8)
            x += text_width(word[1:], 8) + text_width(" ", 10)
        return y + 16

    y = heading(90, "1", "INTRODUCTION")
    y = pdf.paragraph(72, y, "FIRST paragraph of the introduction. " + FILL, 460, 10) + 12
    y = heading(y, "2", "METHOD AND DATA")
    y = pdf.paragraph(72, y, "SECOND paragraph describes the method. " + FILL, 460, 10) + 12
    y = heading(y, "", "REFERENCES")
    refs = ["[1] A. Author and B. Writer. A study of page layouts. Journal of Samples, 12(3):1-10, 2020.",
            "[2] C. Reader. Columns and their gutters. In Proceedings of the Layout Meeting, pages 5-9, 2021."]
    for r in refs:
        y = pdf.paragraph(72, y, r, 460, 8, leading=10) + 2
    y = heading(y + 10, "3", "APPENDIX")
    pdf.paragraph(72, y, "THIRD paragraph belongs to the appendix and is not an entry of the list. " + FILL, 460, 10)
    pdf.save(path)
    return {"sections": [("1", "Introduction"), ("2", "Method And Data"), ("", "References"), ("3", "Appendix")],
            "stored": ["1 INTRODUCTION", "2 METHOD AND DATA", "REFERENCES", "3 APPENDIX"], "references": 2}


def numbered_list(path):
    """A numbered list in the type of the text between two numbered headings in bold type."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.text(72, 90, "1 Procedure", 12, "bold")
    y = pdf.paragraph(72, 108, "FIRST paragraph introduces the steps of the procedure. " + FILL, 460, 10) + 6
    steps = ["1. Collect the samples from the archive.", "2. Train the model on the first half.",
             "3. Report the scores on the second half."]
    for s in steps:
        pdf.text(72, y, s, 10)
        y += 14
    y += 8
    pdf.text(72, y, "2 Results", 12, "bold")
    pdf.paragraph(72, y + 18, "SECOND paragraph reports the results. " + FILL, 460, 10)
    pdf.save(path)
    return {"sections": [("1", "Procedure"), ("2", "Results")], "steps": steps}


def numbered_footnotes(path):
    """Footnotes as IEEE journals set them: small type at the foot of the column, a number and a period
    first, the first line indented, no rule above them. A numbered remark in the same small type stands
    higher up, with text under it: that one is no footnote."""
    pdf = MiniPDF()
    pdf.new_page()
    y = pdf.paragraph(72, 90, "FIRST paragraph of the page. " + FILL + FILL + FILL, 460, 10) + 10
    y = pdf.paragraph(72, y, "SECOND paragraph of the page. " + FILL + FILL + FILL, 460, 10) + 10
    y = pdf.paragraph(72, y, "THIRD paragraph of the page. " + FILL + FILL + FILL + FILL + FILL, 460, 10) + 10
    y = max(y, 470.0)
    pdf.text(72, y, "1. Scores are averages over three runs of each model.", 8)
    y = pdf.paragraph(72, y + 18, "FOURTH paragraph stands under the remark. " + FILL + FILL, 460, 10) + 10
    notes = [("1. Since the first version of this work appeared we have also found",
              "[10], that the two parts can be trained together in less time."),
             ("2. http://example.org/results/2015",),
             ("3. A region is a rectangle here, as in most methods.",)]
    y = 660.0
    for note in notes:
        pdf.text(80, y, note[0], 8)
        for more in note[1:]:
            y += 9
            pdf.text(72, y, more, 8)
        y += 10
    pdf.save(path)
    return {"footnotes": [("1", " ".join(notes[0])), ("2", notes[1][0]), ("3", notes[2][0])],
            "remark": "1. Scores are averages over three runs of each model."}


def algorithm(path):
    """An algorithm float: caption, a rule, numbered steps with arrows, a closing rule, then text."""
    pdf = MiniPDF()
    pdf.new_page()
    y = pdf.paragraph(72, 90, "FIRST paragraph before the algorithm. " + FILL, 460, 10)
    y += 14
    pdf.line(72, y - 9, 532, y - 9, 0.8)
    pdf.text(72, y, "Algorithm 1 Gradient descent with a fixed step", 10, "bold")
    pdf.line(72, y + 4, 532, y + 4, 0.5)
    steps = ["Require: a step size s and a start value x", "1: while not converged do", "2:   g <- gradient of f at x",
             "3:   x <- x - s g", "4: end while", "5: return x"]
    y += 16
    for step in steps:
        font = "bold" if step.endswith("end while") else "regular"
        number, _, rest = step.partition(": ")
        if number.isdigit():
            # the number of the line at the left edge, the statement after it; the body of the loop is set in
            pdf.text(72, y, number + ":", 10, font)
            pdf.text(86 + (12 if rest.startswith("  ") else 0), y, rest.strip(), 10, font)
        else:
            pdf.text(72, y, step, 10, font)
        y += 12
    pdf.line(72, y - 7, 532, y - 7, 0.8)
    pdf.paragraph(72, y + 14, "SECOND paragraph after the algorithm. " + FILL, 460, 10)
    pdf.save(path)
    return steps


def no_structure(path):
    """A page of plain text without title, headings or tables."""
    pdf = MiniPDF()
    pdf.new_page()
    pdf.paragraph(72, 90, FILL + FILL + FILL, 460, 10)
    pdf.save(path)
