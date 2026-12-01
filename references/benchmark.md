# Benchmark: measured, and yours to rerun

Two measurements, both made by a command of this skill:

| Command | What it measures |
| --- | --- |
| `python3 scripts/pt.py benchmark` | Generated layouts with a known reading order, known table content and known formulas, read by PaperTrace and by the plain-text call of each PDF tool on the machine |
| `python3 scripts/pt.py benchmark --pdf A.pdf B.pdf` | Counted facts for PDFs of your own: one row per file |

Add `--json FILE` to keep the numbers, `--keep DIR` to keep the generated PDFs, `--backend NAME`
to make PaperTrace read with one extraction tool.

The numbers of sections 1 to 3 were measured on 2026-11-30 with PaperTrace 1.0.0 on Windows,
Python 3.11.2, PyMuPDF 1.27.2.3, pdfplumber 0.11.9, pdfminer.six 20251230, pypdf 3.17.4 and
poppler 26.11.0. The ten papers of section 3 were counted again on 2026-12-01, after the changes
of that day: every count of the table is the same, and one table less is flagged (Table 3 of the
Transformer paper, in the list of defects). Section 4 is a third measurement, of 2026-12-01: the
skill in the hands of an agent with a small model. It needs a key for that model and is run from the project repository,
not by a command of the skill. None of these are results of the contest cases, which are not public.

## 1. Reading order on generated layouts

Each layout is one PDF, written by `scripts/papertrace/samples.py` with the standard library.
Its paragraphs start with markers, and the layout fixes the order in which the markers must be
read. A cell says `ok` when a reader returns all markers in that order; otherwise it gives the
share of neighbouring markers that are in the right order.

| Layout | PaperTrace | Words sorted by position | PyMuPDF `get_text()` | pdfplumber `extract_text()` | pdfminer `extract_text()` | pypdf `extract_text()` | `pdftotext` | `pdftotext -layout` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Two columns on two pages, running heads | ok | 4/6 | ok | 4/6 | 5/6 | ok | 4/6 | 4/6 |
| Three columns under a full-width title | ok | 6/8 | ok | 6/8 | 6/8 | ok | 6/8 | 6/8 |
| Full-width block between two-column parts | ok | ok | ok | ok | ok | ok | ok | ok |
| Paragraph gaps at the same height, stored row by row | ok | 6/7 | 6/7 | 6/7 | 6/7 | 6/7 | 6/7 | 6/7 |
| Right column stored first in the file | ok | 2/3 | 2/3 | 2/3 | 2/3 | 2/3 | 2/3 | 2/3 |
| One line running across the gutter | ok | 2/3 | ok | 2/3 | ok | ok | 2/3 | 2/3 |
| Two headings side by side over two columns, under a grid of author names | ok | 6/7 | ok | 6/7 | 6/7 | ok | 6/7 | 6/7 |
| **Layouts read in the right order, of 7** | **7** | **1** | **5** | **1** | **2** | **5** | **1** | **1** |
| Running heads inside the body text, two-column sample (0 is right) | 0 | 2 | 2 | 2 | 2 | 2 | 2 | 2 |
| Word broken at a line end is joined, two-column sample | yes | no | no | no | no | no | yes | no |
| Displayed formulas whose parts come out in reading order, of 3, formula layout | 3 | 0 | 3 | 0 | 1 | 3 | 0 | 0 |
| Sum and root sign come out as characters, formula layout | yes | yes | yes | no | no | yes | yes | yes |
| Sentence with a small fraction in it stays in one piece, formula layout | yes | no | yes | no | no | yes | yes | yes |

What the rows show:

- **Sorting by position** (also what `pdfplumber` and `pdftotext -layout` do) joins the lines
  of neighbouring columns. It reads one layout of seven correctly, the one whose columns are
  separated by a full-width block. It also reads two headings that stand side by side over two
  columns as one line, and puts the numerator of a fraction before the line it belongs to.
- **Following the content stream** (PyMuPDF, pypdf) is right when the file stores its text in
  reading order and wrong when it does not: both fail the two layouts whose stream order
  differs from the reading order. A PDF may store its text in any order.
- **None of the plain readers** keeps running heads out of the text, and only `pdftotext`
  rejoins a word broken at a line end.
- **The three formula rows** compare order and signs only. Spaces, the slash of `a/b`, brackets
  and script marks are removed before the comparison, so no reader is asked for a notation.
  The generated file stores the parts of each formula in the order a typesetting system writes
  them, so the two readers that follow the content stream get the order right here. What they
  return is still one part per line ("1", "N", "∑"): that a numerator and a denominator make
  a fraction, and which line is a limit of which sign, is not in their output. pdfplumber and
  pdfminer do not return the sum and root signs of the Symbol font as characters; they print
  codes such as `(cid:214)`.
- PaperTrace reads all seven, because the order is decided from positions with the rules in
  `method.md`, and it does not use the order of the content stream.

The same layouts with PaperTrace reading through each extraction tool:

| PaperTrace reading with | Layouts in the right order | Structure checks (section 2) | Self-test (`pt.py selftest`) |
| --- | --- | --- | --- |
| PyMuPDF | 7 of 7 | 21 of 21 | 17 of 17 |
| pdfminer.six | 7 of 7 | 21 of 21 | 17 of 17 |
| poppler (`pdftotext`, rules from pixels) | 7 of 7 | 18 of 21 | 17 of 17 |
| pypdf only (no positions) | 5 of 7 | 4 of 21 | 9 of 17 |

With the poppler tools three formula checks fail: `pdftotext` reports no drawn rules, the rules
are found in a low-resolution render, and a fraction bar of a few points is not seen there. The
formula with that bar stays in the order of its rows and is reported as such
(`equations_flattened`). With pypdf alone there are no positions, so PaperTrace follows pypdf's
own order, rebuilds no tables and says so in the result (`located_by_page`). It is the last
resort, not a mode to choose. Where only poppler or pypdf reads a file, the run report says what
is missing and prints the line that installs PyMuPDF, for the agent to try once.

The generated layouts read the same with PyMuPDF and with pdfminer. On real papers the two differ
in places, and poppler more so; the counts are in section 3.

## 2. Structure that plain text does not carry

Plain text has no cells, spans, heading levels or fractions to compare, so these checks are made
on PaperTrace alone, against the content each layout was generated from.

| Check | Result |
| --- | --- |
| Ruled table: rows, cells and header row | pass |
| Every block and every table cell has a page and a box | pass |
| Every extracted word is placed in a block, table, figure or page furniture row | pass |
| Numbered equation, footnote and three reference entries are separate structures | pass |
| Full grid: a label over two rows and a header over two columns are merged cells | pass |
| Header in two levels under a short rule: one table, two header rows, group labels over their columns | pass |
| Two tables in a row with captions underneath: each caption goes with its own table | pass |
| Table without rules: columns from alignment | pass |
| Heading numbers and levels on three levels | pass |
| A paragraph that runs on to the next page is linked to its continuation | pass |
| Fraction, sum with limits, root and limit under "max": each formula on one line, with its number | pass |
| The rows of a rebuilt formula are kept as printed, each with its box | pass |
| A small fraction inside a sentence leaves the sentence in one piece | pass |
| An underlined word and a rule under a heading are not fraction bars | pass |
| A formula as wide as its column, and one with its number alone on the next line, are numbered equations | pass |
| An algorithm float is one block of steps under its caption, not a table and not equations | pass |
| Headings in small capitals; a numbered appendix heading ends the reference list | pass |
| Numbered list items are items, and numbered notes at the foot of the column are footnotes; neither is a heading | pass |
| Text that begins at the top edge of every page keeps its first lines; only the note on page 1 and the page numbers are page furniture | pass |
| A table of values that its caption calls a figure keeps its cells, and each head stands over its own column | pass |
| A reference list without markers: an entry of two lines and an entry that goes on over the page are one entry each | pass |

The formula layout holds `y = 1/N ∑ x_i` with the limits `i=1` and `N`, a root under a fraction
bar, a limit under "max", and a sentence with a small fraction in it. Read row by row the first
formula is "1 N", "y = ∑ xi (1)", "N", "i=1". PaperTrace writes `y = (1/N) ∑_{i=1}^{N} x_{i}`
(plain `y = (1/N) ∑i=1N xi`), number 1, and keeps the four printed rows beside it. The fraction
stands in parentheses because a factor follows it: without a bar, `1/N ∑ x` also reads as 1
over the product.

## 3. Ten public papers

Measured with `pt.py benchmark --pdf` on the PDFs of ten arXiv papers; the version of each is the
one printed in the stamp on its first page. To repeat it, download the PDF of each id from
arxiv.org. These numbers are counted from each file by the program; they are not compared with
a hand-made ground truth.

| Paper | Pages | Parse time | Columns | Rows a position sort would mix | Words placed | Sections | Tables | Figures | Equations (numbered) | Written on one line | Text blocks with a formula | Algorithm floats | Footnotes | References | Numbering checks |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| arXiv 1512.03385v1 (ResNet) | 12 | 2.3 s | 2 | 295 of 648 (46 %) | 9767 of 9767 | 21 | 15 | 7 | 2 (2) | 0 | 0 | 0 | 6 | 50 | 5 of 5 pass |
| arXiv 1706.03762v5 (Transformer) | 15 | 1.3 s | 1 | 0 of 458 | 5780 of 5780 | 25 | 4 | 5 | 5 (3) | 1 | 4 | 0 | 5 | 40 | 5 of 5 pass |
| arXiv 1810.04805v2 (BERT) | 16 | 2.4 s | 2 | 424 of 902 (47 %) | 10164 of 10164 | 32 | 8 | 5 | 0 (0) | 0 | 1 | 0 | 15 | 56 | 5 of 5 pass |
| arXiv 1506.01497v3 (Faster R-CNN) | 14 | 3.0 s | 2 | 317 of 756 (42 %) | 10805 of 10805 | 17 | 12 | 7 | 2 (2) | 1 | 0 | 0 | 11 | 39 | 5 of 5 pass |
| arXiv 1412.6980v9 (Adam) | 15 | 2.3 s | 1 | 0 of 650 | 7317 of 7317 | 20 | 0 | 4 | 32 (12) | 27 | 26 | 2 | 1 | 23 | 5 of 5 pass |
| arXiv 1502.03167v3 (Batch Normalization) | 11 | 1.7 s | 1 to 2 | 334 of 574 (58 %) | 7459 of 7459 | 18 | 3 | 5 | 17 (0) | 8 | 8 | 2 | 0 | 24 | 5 of 5 pass |
| arXiv 1406.2661v1 (GAN) | 9 | 0.8 s | 1 | 0 of 365 | 4589 of 4589 | 12 | 2 | 3 | 8 (6) | 4 | 5 | 1 | 4 | 31 | 5 of 5 pass |
| arXiv 1312.6114v11 (VAE) | 14 | 1.4 s | 1 | 0 of 588 | 6705 of 6705 | 22 | 0 | 5 | 30 (24) | 13 | 4 | 2 | 3 | 17 | 5 of 5 pass |
| arXiv 2006.11239v2 (DDPM) | 25 | 1.6 s | 1 to 2 | 15 of 683 (2 %) | 8521 of 8521 | 23 | 4 | 19 | 26 (26) | 25 | 8 | 4 | 0 | 72 | 5 of 5 pass |
| arXiv 2002.02126v4 (LightGCN) | 10 | 2.0 s | 2 | 334 of 632 (53 %) | 9064 of 9064 | 32 | 6 | 5 | 17 (17) | 12 | 8 | 0 | 11 | 48 | 5 of 5 pass |

How to read the columns:

- **Rows a position sort would mix.** In the five two-column papers, 42 to 58 % of the text
  rows hold words of both columns. A reading that sorts by position joins each of those rows
  into one line. PaperTrace reads each column on its own.
- **Words placed.** Every word the extraction tool reported ends up in a block, a table, a
  figure or a furniture row: nothing is dropped without a record.
- **Tables, figures and footnotes of the DDPM paper** are 4, 19 and 0, as the paper prints
  them: Tables 1 to 4, Figures 1 to 19 and no footnote. An earlier state of the program
  counted 5, 21 and 4 there (see the defects below): a count that the numbering checks pass
  can still be wrong, which is why the pages were read as well.
- **Equations (numbered).** Displayed equations found, and how many of them carry a printed
  number. The numbers found run without a gap in every paper that numbers its equations, for
  example 1 to 12 (Adam), 24 (VAE), 26 (DDPM) and 17 (LightGCN).
- **Written on one line.** Equations in which a fraction, a root or an operator with limits was
  rebuilt from rows that stand over each other. **Text blocks with a formula** are paragraphs,
  list items and algorithm steps in which a line holds such a construction.
- **Sections** counts every heading of the tree, also the numbered headings that are run into
  the first line of their paragraph: 11 of the 32 sections of the LightGCN paper are of that kind.
- **Tables** of the Batch Normalization paper are its Figures 3, 4 and 5: tables of values that
  the paper captions as figures. They are counted here as tables and listed among the figures too.
- **Numbering checks.** No number is missing in the series of sections, subsections, equations,
  figures, tables and numbered references, and no citation points beyond the reference list.
- **Parse time** is the time of the parse itself, 0.8 to 3.0 seconds in the run of this table;
  other runs of the same day gave between 0.7 and 5.2 seconds for the same files, so the
  machine's load counts for more than the paper. A full `run` also writes the files and the
  page pictures: the whole command took 3 to 8 seconds for each of these papers, with PyMuPDF,
  pdfminer or poppler reading it.

The same ten papers read through the other two tools that give positions (the same command with
`--backend pdfminer` and `--backend poppler`):

| Read with | Parse time | Words placed | Numbering checks | Where the counts differ from PyMuPDF |
| --- | --- | --- | --- | --- |
| pdfminer.six | 2.2 to 5.9 s | all, in every paper | 5 of 5 in nine papers, 4 of 5 in one | Transformer: 29 sections and 7 figures against 25 and 5 (labels inside three vector figures read as headings). Adam: 1 table against 0 and 34 equations against 32 (the bar of a long fraction read as the rule of a table). ResNet: subsection 4.1 not found. LightGCN: 31 sections against 32. The other six papers: the same counts of sections, tables, figures, equations, footnotes and references |
| poppler | 1.3 to 3.0 s | all in nine papers; in one, 20 words more placed than extracted | 5 of 5 in six papers, 4 of 5 in four | Fewer headings: 17 sections against 32 (BERT), 11 against 17 (Faster R-CNN), 13 against 22 (VAE), 16 against 23 (DDPM). Formulas in row order, so their counts differ (Adam 42 against 32, DDPM 17 against 26, VAE 11 against 30). VAE: 8 tables against 0 and 16 reference entries against 17. DDPM: 5 tables against 4 |

These rows are why the fallback order is PyMuPDF, pdfminer, poppler, pypdf, and why the report
names the better tool when only one of the last two is there.

What the program flagged on these papers, as written in each result: formulas written on one
line (eight papers) and formulas kept line by line (five), lines of text that hold a formula
(eight), glyphs without a Unicode value (four), tables whose grid needed an assumption or has
low confidence (five, with the table id), a figure caption whose graphic was not located (one),
and reference lists without markers (three). These flags are part of the result, not hidden in
a log.

Defects found with these papers and fixed, each with a generated layout or a test that
reproduces it:

| Paper and place | Defect | Now |
| --- | --- | --- |
| arXiv 1506.01497v3, Table 11 | The short rule under two groups of header cells started a second table: the right-hand columns were reported twice | One table with a two-row header, `rowspan` 2 on the three labels beside it and `colspan` 2 on both group labels |
| arXiv 1512.03385v1, page 12 | Two tables at the same height in two columns were numbered right before left | Tables and figures are numbered in reading order |
| arXiv 1412.6980v9 and 1502.03167v3, throughout | "first" was read as "fri st" and "classification" as "classifci ation": the second letter of a ligature is reported without width, at the place where the next letter begins | The letters of a ligature stay together |
| arXiv 1312.6114v11, page 5 | The numerator of "1/L" in the first line of the page was taken for a page number and left out of the text | A number with words beside it, or with text directly against it, is not a page number |
| arXiv 2006.11239v2, page 4 | Words in the line under a small root were cut in two ("Algorith m 2, resem bles") | The radicand is what touches the bar over it; the line below is left alone |
| arXiv 1506.01497v3, from page 2 on | Footnotes set as "3. Text" in small type were paragraphs of the body | Footnotes with their marks |
| arXiv 2002.02126v4, page 1 | "ABSTRACT" and "CCS CONCEPTS", at the tops of the two columns, were read as one line, and the abstract was not found | Each heading is read with the column under it |
| arXiv 1412.6980v9, page 12 | "10 APPENDIX" after the reference list was read as an entry of the list | A numbered heading that goes on with the section numbers ends the list |
| arXiv 1506.01497v3, Tables 2, 3, 4 and 10 | A method and its count, set side by side between two rules, were one cell: "RPN+VGG, shared 300" | Two columns; the label over them spans both |
| arXiv 1706.03762v5, Table 3 | The seven rows of group (C) and the four of group (D), which change one setting each and have no rule between them, were one row each: "2 4 8" under N and seven perplexities in one cell | 22 rows for the 22 printed, each value in its column; the label of a group spans its rows. Found on 2026-12-01, when an agent in a trial spent ten requests on checking that table |
| arXiv 1506.01497v3, pages 3 and 4 | "3.1.1 Anchors" and "3.1.2 Loss Function", in italics on lines of their own, were the first lines of their paragraphs | Headings of level 3; a missing subsection number is now reported |
| arXiv 1506.01497v3, page 6 and Table 1 | "128² pixels" was read as "1282 pixels" | `text` marks raised and lowered parts: `128^{2}`; `plain` keeps `1282` |
| arXiv 1506.01497v3, throughout | "class-" and "specific" at a line break became "classspecific" | Joined the way the paper writes the word inside its lines: "class-specific" |
| arXiv 2002.02126v4, sections 3 and 4 | Eleven headings such as "3.2.1 Relation with SGCN.", run into the first line of their paragraphs, were missing from the section tree | Sections marked `run_in` |
| arXiv 2002.02126v4 and 1706.03762v5, page 1 | Author names were read row by row, so the addresses of three or four authors were mixed in one block | Each cell of the author grid is read by itself: a name, then its own institution and e-mail |
| arXiv 1502.03167v3, pages 4 to 10 | The paper has no running heads and its text begins half an inch from the top edge: the first line of a column, a table head and two tick labels were taken for running heads and left out of the text | A row of the top strip is page furniture only where other pages have such a row at the same place |
| arXiv 1502.03167v3, Figures 3, 4 and 5 | Tables of values captioned as figures were one string of labels | Tables with cells, listed among the figures as well; "Crops" and "Models" each over its own column |
| arXiv 1412.6980v9, page 13 | In a fraction whose denominator is a root over a sum, an upper limit and an exponent were pulled out of the root: "√(T T −j) T ∑_{j=1} (1 − β_{2})β_{2} g_{j,i}^{2}" | `√(T ∑_{j=1}^{T} (1 − β_{2})β_{2}^{T−j}g_{j,i}^{2})` |
| arXiv 1412.6980v9, throughout | "√Tv̂" for a root over both letters; "E" and "R" for the E of expectations and the R of the real numbers; title and headings all in capitals | `√(Tv̂_{T,i})`, `𝔼`, `ℝ`, "Adam: A Method for Stochastic Optimization" |
| arXiv 2006.11239v2, equation 13 | The two limits of an integral, each with scripts of its own, were mixed: "∫_{δ_{−}(x^{i})}^{)} δ_{+} (x_{0}^{i} 0" | `∫_{δ_{−}(x_{0}^{i})}^{δ_{+}(x_{0}^{i})}` |
| arXiv 2006.11239v2, equations 8 to 10 | "1/2σ_{t}^{2}", which reads as σ²/2 | `1/(2σ_{t}^{2})` |
| arXiv 1810.04805v2, page 14 | "A.4 ...", "A.5 ..." and "B.1 ...", bold headings of two lines each, were paragraphs | Headings of level 2 under A and B |
| arXiv 1810.04805v2, reference list | Two entries were two records each: an entry of two lines, and an entry that goes on over the page | 56 entries for the 56 printed |
| arXiv 1810.04805v2, pages 4 and 12 | "(2018), we do not ..." at a line start was a list item; list items that quote an example in typewriter type were cut where the type size changes | One paragraph; whole items |
| arXiv 1412.6980v9 and 1810.04805v2, page 1 | E-mail addresses were part of the affiliations, and no name was tied to its institution | Institutions and addresses apart; each author with the affiliation and the address that the page gives |
| arXiv 1512.03385v1, Table 1 and its caption; arXiv 1506.01497v3, footnote 7 | "conv3 1", "conv2 x", "very deep": the font has no underscore, and the file draws each as a short rule | `conv3_1`, `conv2_x`, `very_deep` |
| arXiv 1512.03385v1, page 11 | Footnote 6, an address in typewriter type with a second line in text type, was two footnotes, the second without a mark | One footnote; every footnote begins with its raised mark |
| arXiv 1512.03385v1, pages 1, 5 and 8 | Nine labels of y-axes, which run up the page, were listed with the arXiv stamp as text of the margin | Labels of their figures (`rotated_text`); the stamp alone is margin text |
| arXiv 1512.03385v1, Figure 2 | "ℱ(x)�+�x" among the words of the figure: two glyphs without a Unicode value stand between the letters, and no note said so | The note `unmapped_glyphs` counts the words that hold the sign `�` and says how to list them |
| arXiv 1810.04805v2, caption of Table 1; arXiv 1512.03385v1, page 4; five more places in four papers | "singlemodel", "fullyconvolutional": a compound broken at a line end lost its hyphen where the paper writes the word nowhere inside a line | `single-model`, `fully-convolutional`: both halves are words that the paper uses inside its lines |
| arXiv 1312.6114v11, page 10 | "B Solution of −D_KL(q_φ(z)\|\|p_θ(z)), Gaussian case", a heading that names a formula, was a paragraph: appendix B was missing, and without it A, C, D, E and F were not read as a run of appendices (D, E and F stood at level 3 under C.2) | Appendices A to F at the top level, with C.1, C.2 and F.1 under them |
| arXiv 2006.11239v2, page 9 | "Broader Impact" and "Acknowledgments and Disclosure of Funding", set like the numbered sections, were subsections of "6 Conclusion" | Sections of the top level |
| arXiv 1512.03385v1, caption of Table 4; arXiv 1506.01497v3, captions of Tables 6 and 7; arXiv 1810.04805v2, caption of Table 4; arXiv 2006.11239v2, page 13 | "(except^{†} reported", "2000.^{†}:", "accuracies.^{†}Human", "marked with^{∗} are": a sign that opens a note, set a word space after a word, was written as the mark of that word | A sign of its own: "(except `^{†}` reported", "accuracies. `^{†}` Human performance" |

| arXiv 2006.11239v2, page 5 | Tables 1 and 2 stand side by side and their rules meet: each table ended at its first group of rows, so Table 1 was two tables, one of them without a caption, and Table 2 lost its head row | Table 1 with 19 rows and Table 2 with 9; "Conditional", "Unconditional" and the two groups of Table 2 are row groups, each with the rows it heads |
| arXiv 2006.11239v2, pages 1 and 7 | Pictures of which the page shows only a part (the right half of Figure 1, the strip of Figure 6): the box of the whole picture lay over the caption and the text. The caption of Figure 1 was cut and mixed with the note under it, and no graphic was found for Figures 6 and 7 | The part that the clip path of the file shows; 19 figures, each with its graphic and its whole caption |
| arXiv 2006.11239v2 and 1706.03762v5, page 1 | "34th Conference on Neural Information Processing Systems ...", under the text area of the first page, was a footnote in one paper and part of a caption in the other | A footer of page 1, kept out of the text |
| arXiv 2006.11239v2, page 16 | The numbers of the axes of two plots ("10 8 300") were four footnotes with the marks 10, 6, 2 and 0 | Words of Figure 10; the paper has no footnote and the result lists none |
| arXiv 1412.6980v9 and 2006.11239v2, page 4; arXiv 2002.02126v4, pages 4, 6 and 8 | A paragraph with a fraction as tall as two lines in it came out as two or three blocks whose boxes overlap | One block |
| arXiv 2006.11239v2, formula 13 and Algorithm 2 | Two definitions by cases, side by side, ran into each other; "1/√α_{t} (x_{t} − …)" also reads as 1 over the product | `δ_{+}(x) = {∞ if x = 1; x + 1/255 if x < 1} δ_{−}(x) = {…}`; `(1/√α_{t}) (x_{t} − …)` |
| arXiv 1312.6114v11, reference list, Algorithm 1 and footnote 3 | The keys "[BCV13]" were not read as labels (17 entries with an empty `label`); "[VLL+ 10]" and "ℒ̃^{M} (θ, φ; X^{M} , ϵ)" with blanks the page does not print; "/˜roweis/" in an address | Labels `BCV13` to `VLL+10`; `[VLL^{+}10]`; `ℒ̃^{M}(θ, φ; X^{M}, ϵ)`; `/~roweis/` |

The rows from Tables 2, 3, 4 and 10 of arXiv 1506.01497v3 down go back to blind trials on
arXiv 1506.01497v3, 2002.02126v4, 1412.6980v9, 1810.04805v2, 1512.03385v1, 2006.11239v2 and
1312.6114v11: an agent that knew nothing of the skill but its `SKILL.md` worked a case on each
paper and reported what looked wrong.

## 4. A weak model under DeepSeek Harness

A skill should not need a strong model. On 2026-12-01 eight trial cases were run by DeepSeek
Harness 0.2.2-rc.5 (`dsh headless`) with the model `qwen3.8-27b`, a model of 27 billion parameters,
inside the limits of the contest: 64 model requests, 900 seconds, 16384 tokens per response.
The agent was given the case under `/input`, this skill under `/skills/weekly-skill` and a prompt
that does not name the skill. The cases were written by the author on public arXiv papers; none
is a contest case.

| Case | What it asks | Contract prompt, build `16f23bbacbd4`, run `1201-235133` | Two-sentence prompt, same build, run `1201-232911-final2` |
| --- | --- | --- | --- |
| ResNet, two columns | Seven questions: two table values, a formula, a caption, a reference, subsections, one thing not reported | delivered, 11 requests, 273 s | delivered, 7 requests, 141 s |
| DDPM, 25 pages, nested contract | Seven questions: a formula, a step of an algorithm, two tables, subsections, acknowledgments, one thing not reported | delivered, 7 requests, 174 s | delivered, 8 requests, 172 s |
| VAE, read with pdfminer, Chinese field names | Seven questions: a formula of two lines, an algorithm, the appendix, a long caption, one thing not reported | delivered, 7 requests, 250 s | delivered, 8 requests, 232 s |
| Transformer | No question; sixteen fields; two more output files that the task names | delivered, 9 requests, 190 s | delivered, 6 requests, 59 s |
| BERT, two columns | Three fields that the contract describes in words | delivered, 15 requests, 295 s | delivered, 8 requests, 130 s |
| BatchNorm, encrypted | Three questions; the password stands in a note beside the PDF | delivered, 8 requests, 96 s | delivered, 8 requests, 86 s |
| The same, no password anywhere | A result that says failed and why, with nothing from memory | delivered, 5 requests, 107 s | delivered, 5 requests, 49 s |
| GAN, three pages as pictures | Three questions; the pages are read by OCR | delivered, 7 requests, 155 s | delivered, 9 requests, 164 s |

"Delivered" means: the agent ended by itself inside the limits; `result.json` is final; every
contract field is there; what the program had filled is unchanged; and each answer says what the
paper says, with evidence (4 to 9 checks for each case, written down before the run). Both runs
above passed all eight cases: 5 to 15 requests, 8 at the median. Earlier runs of the day are
in `docs/reports/weak-model-trial.md`.

The same agent and model without the skill, on four of the cases:

| Case | Without the skill | How it ended |
| --- | --- | --- |
| ResNet | 50 requests, 654 s | One response passed 16384 tokens; no `result.json` |
| Transformer | 25 requests, 698 s | One response passed 16384 tokens; no `result.json` |
| DDPM | 37 requests, 706 s | One response passed 16384 tokens; no `result.json` |
| BatchNorm, no password | 37 requests, 902 s | Cut at 900 seconds; no `result.json` |

The trials also shaped the skill. The version before them delivered the three cases with seven
questions in 17 or 18 requests each; the lookups the model made there are now made by `run`, which
prints each question beside the row, the formula or the caption it names (`references/method.md`,
"The questions of the task"), and the same cases take 7 to 9 requests.

Read these numbers with their limits. Each configuration ran once, and the same case took 7
requests in one run and 14 in another. The agent's shell was PowerShell on Windows, not the shell
of the evaluator. The model is the one the trial was asked to use; a weaker one was not tried. The
cases and the runner (`tools/weak_trial.py`, `trials/cases`) are in the project repository, not in
this skill folder, because a trial needs the PDFs and a key for the model.

## 5. What this benchmark does not show

- The layouts are generated and small. They show which layout problems a reader handles, one
  cause per file. They are not an accuracy figure for real papers.
- Section 3 has no ground truth. A number such as "15 tables" or "27 equations written on one
  line" is what the program found; the numbering checks only show that no label in a series is
  missing. Whether each rebuilt formula reads as the paper prints it was checked by eye on a
  sample of them, not counted.
- The comparison of sections 1 to 3 is with the plain-text call of each tool, which is what a
  script usually tries first. Section 4 has four runs of an agent without the skill; it is not
  the comparison with the base agent of the contest, which the platform measures on its own cases.
- Scanned pages are covered by the tests (`tests/test_robustness.py`), not by this benchmark,
  because OCR results depend on the tesseract version and language data of the machine.
