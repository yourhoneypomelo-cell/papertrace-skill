# Method: how PaperTrace reads a scientific PDF

This file says how each result is decided, so a reader can check a decision against the page.
Numbers that prove a claim are in `benchmark.md`; the fields named here are in `output-schema.md`.

## Why a program and not the model

A case allows 64 model requests, 900 seconds and 16384 tokens per response. A twelve-page
paper holds about 10,000 words and 200 blocks, each with a page and a box. A model cannot write
that out inside the budget, and text it retypes is no longer verbatim. So one deterministic
program does the parsing, and the agent runs it, reads a short report, adds what only the task
asks for, and finalizes. The same input gives the same output on every run.

```text
case.json + task.md + PDF
   -> case discovery, tools of the machine          contract.py, envprobe.py
   -> words with page, box and font                 backends/  (PyMuPDF, pdfminer, poppler, pypdf, OCR)
   -> page furniture, columns, reading order        layout.py
   -> rows of one formula written as one line       formula.py
   -> blocks with a role and the basis of the role  classify.py
   -> tables, figures, equations, references        tables.py, pipeline.py
   -> measured facts about the parse                quality.py
   -> result.json and the other files               contract.py, result.py, export.py, overlay.py
```

## One intermediate form for every backend

Every backend returns the same thing: words with a page number, a box in PDF points with the
origin at the top left, and font facts where the backend has them (size, bold, italic,
monospaced, mathematical). Layout analysis is written once on that form, so the result has the
same shape whichever PDF library the machine has.

| Backend | What it reads | What it cannot give |
| --- | --- | --- |
| `pymupdf` | Characters with exact boxes and baselines, fonts, glyph codes, vector rules (also rules drawn as stretched one-pixel images), images, text that runs sideways | Nothing needed is missing |
| `pdfminer` (also where pdfplumber is installed) | Characters with fonts and glyph codes, lines and rectangles | Slower; no rendering |
| `poppler` | Words with boxes from `pdftotext -bbox-layout`; fonts from `pdftohtml -xml` when that tool exists; rules found in a low-resolution render | Single characters, so accents and root signs stay as the tool returns them; short rules, so the bar of a small fraction is not seen; font facts without `pdftohtml`: size is estimated from the height of the word box |
| `pypdf` | Text in the order pypdf gives it, with a font size per line | Positions: blocks are located by page only and tables are not rebuilt. The result says so (`located_by_page`) |
| OCR (tesseract) | Pages without a usable text layer: words with boxes, a confidence per word and a type size per line | Fonts, vector rules (rules are found in the pixels) |

The backends are tried in that order. A backend that fails is recorded with its error under
`source.attempts` and the next one is tried. Which one read the file is written in `sources`,
`tool` and in the `method` of every evidence locator.

## Page furniture: headers, footers, page numbers

Only rows in the top and bottom 11.5 % of a page are candidates. A row is furniture when one of
three things holds, and the record names which:

1. It holds only a page number (Arabic, or lower-case Roman, with or without "page" or "of n")
   and stands by itself: no word of the page lies beside it in its band, and it is set apart
   from the text or stands at the height where other pages have their number. The numerator of
   a fraction in the first line of a page and a tick label at the top of a figure are numbers in
   the margin too; they are left in the text.
2. Its text, with digits masked, stands in the same margin of at least a quarter of the pages
   (two at least). "Journal of X 7 (2026) 15" and "Journal of X 7 (2026) 16" are the same row.
3. It lies in the outermost strip of the page (6.5 % at the top, 6 % at the bottom), is set
   no larger than the body text, is separated from the text by at least one line of white, and
   other pages have such a row at the same height in the same type. On the first page a row of
   that strip counts by itself when it is set in smaller type than the text or stands far from
   it: the note of a journal or a conference. Such a note may also stand above the strip, a
   line or more below the place where the text of every other page ends ("34th Conference on
   Neural Information Processing Systems ..." under the text area of page 1): it is a footer
   too. A footnote of the first page stands inside the text area and is none. A document whose
   text simply begins high on the page has its first line, a table head or the label of a
   figure in that strip; they are no furniture, and the white under them is measured from the
   middle of the line, because the boxes of two lines of one paragraph overlap.

Furniture is kept out of the body and listed under `furniture` with page, box and basis. Text
that runs up the page is kept out of the flow as well: beside a figure it is a label of that
figure (the label of a y-axis, `figures[].rotated_text`); elsewhere it goes to `margin_text`,
marked `in_margin` when it stands in the outer margin, as an arXiv stamp does. `find` searches
all of these. The number at the end of a running head counts as the printed page number only when it
changes from page to page: "... ICLR 2015" ends in the same number everywhere.

## Reading order

Reading order comes from recursive XY cuts of each page: a vertical cut splits a region into
columns, a horizontal cut into bands, and the leaves are read left column first, top band first.
A plain XY cut fails in seven known ways. Each has its own rule here; the first five also have their own
layout in the benchmark; the last two were seen on pages 1 and 6 of a paper of 北京化工大学学报.

| Failure of a plain XY cut | Rule here |
| --- | --- |
| Two columns whose paragraph gaps fall at the same height are cut into rows and read row by row | A horizontal cut is dropped when the bands above and below it lie close together (at most 2.4 times the body size apart) and share the same column gutter |
| A formula with its number at the right edge, or a table, is taken for two text columns | A vertical cut needs both sides to look like running text in a region at least four lines tall, or a gutter already seen in such a region of the page |
| One line that runs across the gutter (a long URL, a wide formula) closes the white stripe, so the page is read as one column | In a region of at least eight rows the gutter may be crossed by up to 6 % of the rows; a crossing line goes, whole, to the column where it starts |
| A full-width block in the middle of a page (a wide table, a figure across both columns) | Horizontal cuts isolate it; the columns above it are read before it and the columns below it after it |
| Two headings side by side at the tops of two columns ("ABSTRACT" and "KEYWORDS" under a grid of author names) form a row of their own and are read as one line | A short band whose right part starts where the right column of the band below starts is read with that band: each heading goes with the column under it. A grid of centred author cells is not cut into columns: its names are read row by row |
| A row across the page with a gap of its own ("中图分类号: O211.6", then "DOI: ...") stands over two columns whose first lines start at different heights; on a Chinese page every line is a band of its own, and the row was joined to the band of the first heading, so the right column's first lines were read around that heading | Two bands are not joined when one is split at a known column gutter and the gap of the other lies wholly beside every gutter |
| The longer column's last line, or a line beside a blank row of the other column, is a band of one side only and was read after the other column | A band of one or two rows that lies wholly on one side of the gutter of the band above, at the spacing of the lines of a column, is read with that column |

Each page is cut twice: the gutters found in tall regions in the first pass, on this page and
on the other pages of the document, are known in the second, so a short region at the foot of
a column pair is still split at the same gutter.
Tables and figures are found first and take part in the cut as single boxes, so their cells and
labels never mix into the text. The order does not use the order of the content stream: a file
may store its right column first.

`quality.reading_order` counts, for the file at hand, the text rows whose words belong to two or
more columns. That is the number of lines a reading sorted by position alone would join across
columns.

## Lines, blocks and joins

Words are grouped into rows by baseline; small raised or lowered characters next to a word are
attached to it as scripts. `text` marks them (`x^{2}`, `H_{2}O`, `128^{2}`), because without the
mark a raised 2 reads as a digit of the number; `plain` keeps the characters as stored (`x2`,
`H2O`, `1282`). A dagger, an asterisk or another sign that refers to a note is the mark of the
word it stands directly against (`8.43^{†}`). Set a word space after a word, it is a sign of its
own and is written apart: "(except `^{†}` reported on the test set)", "2000. `^{†}` : this
number was reported in [2]".

A new block starts when the gap to the line above exceeds 1.35 times the line pitch of that type
size, when the type size or weight changes where the two lines meet, at a bullet or label, at
the next item of a numbered list, at a displayed line, or at an indent, read with the indent
style of the column: first-line indent for paragraphs, hanging indent for reference lists. An
entry of two lines takes the style of the entries around it, which show it. A line that goes on
with a citation, a year or a number ("[10], we have ...", "(2018), we do not ..." after
"et al.", "2. The results" after "in Fig.") starts nothing. Text that quotes an example in
smaller typewriter type stays one block: its lines differ in size but meet in one size. A
fraction as tall as two lines inside a sentence pushes its line away from the lines over and
under it; as long as the boxes of the lines still meet, the paragraph stays one block, and the
white of a new paragraph or of a displayed formula comes on top of that.

Bold words that open a paragraph are an inline heading (`run_in_heading` on the block) when
they end with a period or a colon, or when one em of white follows them where the words around
stand a word space apart, as LaTeX sets a `\paragraph`: "Progressive compression    Our lossy
codelength ...". The text of the block is unchanged; `show` and `page` name the heading.

Small capitals that a style draws as capitals of a smaller size are read as lower-case letters in
`text` ("Adam: A Method"); the capitals that the file stores stay in `plain`. An address that is
broken after a slash or a dot goes on without a space ("https://blog." + "openai.com/..."), and
the tilde of an address, which a file stores as the raised sign it prints ("/˜roweis/",
"/^{∼}vgg/"), reads as it is typed: `/~roweis/`.

A hyphen at a line end is removed when the next line starts in lower case and the word is not a
hyphenated compound; `left-` + `to-right` keeps its hyphens. The document itself is the
dictionary: when it writes `class-specific` inside a line more often than `classspecific`, the
word broken as `class-` + `specific` keeps its hyphen, and `R-` + `CNN` becomes `R-CNN`. When
the document writes the word in neither way inside a line, its halves are looked up: `single-` +
`model` keeps its hyphen because "single" and "model" are both words that the document uses
inside its lines, while `bidirec-` + `tional` is a word that was only broken. Both halves must
have four letters or more, since shorter ones are too often prefixes (`net-` + `work`), and the
rest of a broken word never counts as a word, because it stands at the start of a line. On the ten
papers of `benchmark.md` this rule is right for 22 of the 23 words whose spelling the document
shows, and it wrote seven compounds with their hyphen that had lost it ("singlemodel",
"fullyconvolutional"). A closed compound that the document writes nowhere else in one piece can
keep a hyphen it should not have; the lines as printed are there to check. The
original lines stay in `blocks[].lines`, and the number of joins is in `change_log`.
Chinese journals set with Founder print the hyphen as U+2043 ("Yamada⁃Watanabe", "equa⁃" at a line
end); directly after a letter or a digit it is read as a hyphen, and at the start of a line it stays
the bullet of a list. Founder also sets a thin space after the point of a section number ("1. 2　MAEM"),
which the file stores: the number is read as 1.2 and the text keeps the space as printed. Its Western
faces named NEU-HZ are bold and NEU-BX or NEU-BZ-Italic italic, as the older names E-HZ and E-BX are.

A Chinese page keeps every line on one grid and sets no white around a displayed formula, and the short
last line of a sentence can be as indented as the formula under it. A line of Chinese prose (six Chinese
characters or more, or a line that opens with 式中 or 其中) and a formula set on a line of its own (indented,
numbered at the margin, or without a Chinese character) are never one block. An equation number printed
after a stray copy of itself ("1(1)") is read as that number. Chinese journals also print the number in
other ways, and each is read as the number of its formula:

| How the number or the formula is printed | How it is read |
| --- | --- |
| Against the end of the formula in one word, in full-width brackets ("i ∈ C（1）") | The number of the formula; two such lines in one block are two formulas. "g(2)" in brackets of the keyboard stays a function |
| Close after a formula as wide as the column, in full-width brackets | The number: the full-width bracket carries its own blank half |
| Beside a formula made taller by an integral or a fraction, on a lower baseline | Joined to the formula whose height it shares |
| Under a row of tall brackets that has a line of its own ("{ }", "[ ( )2 ]") | The row is part of the formula, not of the sentence over it |
| A numbered formula in small type at the foot of a column, under the bar of a fraction | An equation, not a footnote |
| A short line of text after the numbered line ("从而") | The start of the next paragraph |
| A line that opens with 式中 or 其中, however many signs it holds ("式中，0 ≤ α ≤ 1/2 ，L1 > 0") | Prose that names the symbols, never a row of the formula |

Institutions set on one line with numbers ("（1. 青岛科技大学化工学院，青岛 266042； 2. 北京化工大学化学工程学院，北京
100029）") are split at the numbers, and each name gets the institution of its raised number.

Between the title and the abstract, Chinese names set with full-width commas and no blank ("宁文婧，陈黎，
陶文铨") are a row of names. A block in the type of the text that goes on directly after "图2" or "表3" with
a Chinese character or a bracket ("图2中精馏区域 ...", "图7（a）可知") is a sentence that names the figure,
not its caption: a caption sets a blank after the number.

In a reference list a number in full-width brackets ("［1］", the form of Chinese journals) marks an
entry as "[1]" does. A short block without such a number that stands directly under a figure or a caption
in a column beside the list ("(a) α=1/3") is no entry.

A paragraph that ends without closing its sentence, followed in the next column or on the next
page by a block that starts in lower case, is linked with `continues_in` and `continued_from`.
The two blocks keep their own pages, boxes and characters; `joined_by` on the second says how
the whole text joins them: a word broken at the foot of a column loses its hyphen ("mini-" +
"mal") unless the document writes it with one ("pre-" + "training").

## Formulas

A formula stands on several baselines, and a typesetting system prints some of its signs as
glyphs that a plain reading returns in the wrong place, as the wrong letter, or not at all. Three
steps put that right. Each uses only what the page shows, and no LaTeX is made up. What a line
of text needs so that it reads as the page prints it is added and named below: parentheses
around a fraction or a radicand, the brace that closes the cases of a definition.

**1. Glyphs** (`backends/charwords.py`, `textnorm.py`; backends that report single characters).

| What the PDF holds | What is done |
| --- | --- |
| Large operators and brackets of the TeX extension font (cmex and its relatives) without a Unicode value | The code of the glyph is looked up in the fixed encoding of that font: sum, product, integral, root, brackets in four sizes. Such a glyph hangs below its origin, so it is seated on the line of its formula by the height the encoding gives |
| Signs of the TeX symbol and letter fonts and of the Symbol font that a tool returns as the letter with the same code ("k" for the double bar, "a" for alpha) | Read by code when the font carries no table to Unicode; glyph names that turn Greek letters into other signs (micro, ohm, increment) are put back |
| An accent printed as a glyph of its own over a letter: a hat, a bar, a tilde, the acute of "é" | Joined to the letter under it: `x̂`, `é` |
| A stroke printed over a relation sign | The negated sign: `∉` |
| A root sign with its origin at its top (TeX symbol fonts) | Seated on the baseline of what stands under the bar over the radicand; the radicand ends where that bar ends |
| The pieces of a tall bracket, stacked over each other | One bracket as tall as the stack, also where MathType or Founder repeat the middle piece far over itself |
| Signs of the Symbol font that Word and MathType store in the private-use area, U+F020 to U+F0FE ("\uf03d" for "=", "\uf0e5" for the sum) | Read by their code in the Symbol font, only where the face is Symbol; Wingdings and other faces keep their codes |
| Control characters that a face without a map gives for its glyphs (an embedded GBK face of a figure) | The sign U+FFFD, counted by the note `unmapped_glyphs`; a TeX face keeps its codes |
| Latin letters of a face that gives three tenths or more of its glyphs on the page as control characters | The sign U+FFFD as well: they are guesses, not text. A face with a stray control character keeps its letters |
| Codes of the private planes (U+F0000 and up), the glyph numbers of a face (a logo on page 1) | The sign U+FFFD |
| The Founder math face FZS_Extra_MPS, whose bracket and brace pieces have no Unicode value and come out as the Latin letters with the same codes ("é" for the top of a left bracket) | Read by their code in the Symbol font, then stacked as above |
| A ligature that the PDF maps to two letters, reported as one letter with the whole width and one with none | Kept in order: "first", not "fri st" |
| An underscore drawn as a short rule on the baseline, because the font has none: "conv3", a rule, "1" | The character `_` at the place of the rule: `conv3_1`, `very_deep` in an address. An underline lies under its letters, a fraction bar and a minus sign above the baseline; they are left alone |
| A binary operator set with the same space on both sides; names of operators set with thin spaces | Words of their own: `a − b`, `min max V`. A sign directly before a number stays with it: `−1` |
| Raised and lowered small type, also the script of a script | Marked in `text`: `10000^{2i/d_{model}}`, `BN_{γ^{(k)}}`; `plain` keeps the characters without the marks. A subscript and a superscript at one place are written subscript first (`g_{i}^{2}`), whichever the file stores first. Each limit of an integral keeps its own scripts: `∫_{δ_{−}(x_{0}^{i})}^{δ_{+}(x_{0}^{i})}` |
| A letter of a blackboard, script or Fraktur font, stored as the plain letter | The Unicode letter of that style: `𝔼[v_{t}]`, `ℝ^{t}`, `ℒ`. `find` matches it by its plain letter |
| What stands directly after a script: TeX leaves half a point there, and the slant of the last script letter | The same word, up to 0.18 of the type size: `ℒ̃^{M}(θ`, `x_{T}|x_{0}`, `[VLL^{+}10]`. The thin space of a formula comes on top of that and stays a space: `x^{2} dz`. A comma or a closing bracket never follows a space |
| The double bar of a norm: small from the text layer (often U+2225), tall from the extension font | One character in one document, the one its text layer uses. `find` takes either for the other |

A step that fails is skipped for that page and named in `pages[].notes`; the words of the page
are then built without it.

**2. Rows of one formula** (`formula.py`). On each page the lines that one formula occupies
are tied together: by a fraction bar that has one line directly above it and another directly
below; by an operator (a sum, product or integral sign, or `lim`, `max`, `min`, `sup`, `inf`,
`arg min`) that has a line of small type centred under or over it; by tall brackets that span
several rows. The tied lines become one line, written from left to right.

| Printed | Written |
| --- | --- |
| A fraction | `a/b` at the place of its bar. A numerator of several terms stands in parentheses, and so does a denominator that is more than one factor: `(a + b)/(c − d)`, `1/(2σ_{t}^{2})`, since `1/2σ^{2}` would leave σ² outside the fraction. What stands inside brackets or in a script makes no second term: `p_{θ}(x_{t−1}|x_{t})/q(x_{t}|x_{t−1})`. The shortest bar is written first, so a fraction inside a numerator is one term of it. The fraction as a whole stands in parentheses where its neighbours would otherwise change its reading: with a factor after a denominator that has no parentheses of its own, `(1/√α_{t}) (x_{t} − …)` and `(1/N) ∑_{i=1}^{N} x_{i}`, since `1/√α_{t} (x_{t} − …)` also reads as 1 over the product; and after the name of a function, `log (p/q)`. A word of the sentence that goes on after a small fraction is no factor: "1/2 of the width" |
| Limits under and over an operator | Subscript and superscript: `∑_{i=1}^{N}` (plain `∑i=1N`); under a name: `max_{k}`, `lim_{n→∞}` |
| A root | The sign, then what stands under its bar, in parentheses unless that is one letter or number: `√(b + c)`, `√(Tv̂_{T,i})`, `√v̂_{t}`. The bar says how far a root reaches, and a line of text has no bar |
| Rows between tall brackets: a matrix, a binomial coefficient | `(a b; c d)` |
| The cases of a definition after one tall brace | `{x if x>0; 0 otherwise}`. The closing brace is not printed; it is written so that what follows on the line (a second definition beside the first) is not read as part of the last case |

A rule is a fraction bar only when something stands directly over it and directly under it,
nothing of that runs past its ends, and both parts are mathematics or the rule lies on the axis
of a formula. An underlined word and the rule over a footnote are therefore not bars. What stands
beyond the end of a bar is no script of its numerator or denominator: in exp(−9/2 ∑_{j=1}^{m} ...)
the limit j=1, low and small just after the 2, stays with the sum. Further rules that the Chinese
journals showed (cje-2026.04.04.001, buct-16450, hgxb-44578):

| On the page | How it is read |
| --- | --- |
| Glyphs of the TeX extension font (txex, cmex): tall brackets and their pieces | The box of the glyph outline, which hangs below its origin, not the box of a letter on its line |
| Scripts in a Founder face (NEU-BZ) whose box is 2.4 times their size | A box of the type size on the baseline; the letters of the line keep theirs |
| Tall parentheses beside a fraction | No words of a line of text: they do not make the fraction a line |
| A numerator in a text face with scripts (`Ex_{j}^{k}`) | Mathematics: the scripts are no part of a word |
| A bar of 3 pt beside a tall bracket | The bracket does not stand over the bar; the denominator is no script of the bracket |
| A limit under a sum drawn larger than its type, up to half a type size under its ink | The limit of that sum |
| A limit set with a wider gap inside it (`0 ≤ t ≤ T`) | One limit, when only the whole of it is centred under the operator |
| What goes on directly after a script on its line (`1/2 + α`) | Part of that script |
| An equation number touching the end of a fraction bar as wide as the column | The number of that formula |
| A number left as a block of its own at the lower right of a matrix across both columns, other blocks read in between | The number of that matrix |
| Cases of a formula with short Chinese labels in parentheses ("(电解质域)") on a line whose parts stand over each other | A formula line: the labels are no prose |
| The private-use sign U+E02E of the Founder face FZS_Extra_MPS | The double bar of a norm, ‖ |

A line of
running text that holds a small fraction, a root or an operator with limits is written in the
same way (`formulas_in_text`), so the sentence is not torn apart. The rows as printed are kept in
`blocks[].lines[].rows`, and `rebuilt` on that line says what was written on one line.

**3. Equations and algorithm floats** (`classify.py`, `pipeline.py`). A block is a displayed
equation when its lines are set apart from the column, or when it is as wide as the column but
made of mathematical type and symbols without words of prose and has stacked parts or an
equation number, at the margin or alone on the line under it. Each equation has its number,
`text` (scripts marked), `plain`, the number of printed rows and a `structure`:

| `structure` | Meaning |
| --- | --- |
| `linear` | One printed row; nothing had to be rebuilt |
| `written on one line` | Fractions, roots or limits were rebuilt as above (`equations_inline`) |
| `several lines in reading order` | Aligned rows, one per line; or stacked parts whose bar was not found, in the order of their rows (`equations_flattened`) |

The lines under or over a caption "Algorithm N" that read as steps (a step number, an arrow, a
keyword at the start) are one block with the role `algorithm`, one step per line. They are
neither paragraphs nor equations, and the rules of the float do not make a table. Each float is
listed under `algorithms` with its label, its caption and its steps, and has an id (`a1`) that
serves as evidence like the id of a table; one step is `a1 step 15`. How far a step is set in is
kept (`step_indents`), so the body of a loop can be told from its head.

A line of a derivation that begins with its relation sign (`= ...`, `≤ ...`) names the equation
that holds the left side (`continues`), also when it stands at the head of the next page.

## Roles, each with its basis

Every block has a `role` and a `basis`: the rule that fired and the numbers it used, such as
"decimal numbering '2.1', bold and 11.0 pt against a body size of 10.0 pt".

| Role | Decided from |
| --- | --- |
| `title` | The largest type on the first text page; a block that reads as a numbered heading is not a title |
| `authors`, `affiliation` | Blocks between title and abstract: name-like tokens, and words such as University, Institute, an e-mail sign. A grid of author cells (a name with its address centred under it, several side by side) is read cell by cell, so each name is followed by its own address; lines in smaller type under a name belong to the address. E-mail addresses are taken out of the affiliations and listed by themselves. Each name is tied to its institution by what the page shows: the address under that name, the raised mark that name and institution share, or the only institution there is. With as many addresses as names (also in the grouped form `{a,b}@host`), each name gets the address at its place; the result says on which of these grounds (`basis`) |
| `abstract`, `keywords` | A label ("Abstract", "摘要", "Keywords", "关键词") or the block under an abstract heading |
| `heading` | Decimal numbering (level = number of parts), Roman numerals, letters, Chinese numbering (第一章, 一、, （一）), appendix labels and known section names; a numbered line needs emphasis (bold, larger type, capitals or small capitals) or must stand alone as a short line that goes on with the section numbers. A sentence that starts with a number, numbered lines that follow each other directly (a list), a formula line and type smaller than the body are excluded. A heading may name a formula ("B Solution of −D_{KL}(q_{φ}(z)\|\|p_{θ}(z)), Gaussian case"): the formula is set in the fonts of mathematics, which are not bold, so the weight of a line in larger type is that of the words around the formula. A bold heading without a number stands one level below the numbered heading before it; set in the type of the top-level headings, where the deeper levels use a smaller one, it is a top-level section ("Broader Impact" after "6 Conclusion"). The bookmarks of the PDF, when it has them, confirm headings and recover missed ones |
| `figure_caption`, `table_caption`, `algorithm_caption` | A label such as "Figure 3", "Fig. 3", "Table 2", "Algorithm 1", "图 3", "表 2". "Fig. 6 (middle) shows ..." is a sentence, so without punctuation after the number the text must start like a title |
| `equation`, `algorithm` | See "Formulas" above |
| `footnote` | Small type at the foot of a column that starts with a mark: a raised number or sign, or "3." as IEEE journals set it, which counts only when no text of the body stands under it. Usually under a short rule. What follows the mark is text: "10 8 300", the numbers of an axis beside a plot, begins with a number as a footnote does and is none. Each raised mark starts a footnote of its own, also a mark that stands a word space before its text; a footnote that breaks off at the foot of a page and goes on at the foot of the next is one footnote with two parts, and so is one whose second line is set in other type and came out as a block of its own. A number that opens a footnote is written as its raised mark |
| `reference` | Blocks after a reference heading; one entry per marker: a number ("[16]", "16.", "(16)") or a key of letters and digits ("[BCV13]", "[VLL+10]"), which is the `label` of the entry. In a list without markers, one entry per block (`references_split_by_layout` says so, and names the entries that do not look whole). In such a list an entry that breaks off at the foot of a column or page without the full stop that the other entries end with goes on at the head of the next. A numbered heading that goes on with the numbers of the sections ("10 APPENDIX" after section 9) ends the list |
| `list_item`, `code`, `paragraph` | A bullet, a letter or a number at the start ("2. Train the model"); lines in typewriter type from the first line on (a sentence or an item that only quotes an example in that type stays what it is); the rest |

The section tree gives each heading its level, its parent and the blocks under it. A numbered
heading that is run into the first line of its paragraph ("3.2.1 Relation with SGCN. In [40],
the authors ...") is a section too, marked `run_in`: its number must go on from a section that
is there, and the paragraph keeps its role. The numbers of the subsections are checked like
those of the sections: 3.1.3 without 3.1.1 is reported (`subsection_number_gap`).

## Tables

Two kinds of evidence are used: ruling lines, and white space that rows share.

1. **Region.** A run of horizontal rules of one extent with tabular content between them is a
   table region. It ends at a caption or at running text: also at a single line of text with
   white space above and below it, which stands between two tables, while a title row inside a
   table sits close to its rules. Without outer rules the region grows over rows that are set in
   columns. A region that lies inside a larger one is not a second table: its rules are handed
   to the larger table. Two tables side by side whose rules meet end to end stay two tables:
   the pieces of one rule drawn cell by cell have their neighbours at the same heights, the
   rules of two tables do not, and a rule that only touches the edge of a table does not end it.
2. **Columns.** In a ruled grid the vertical rules give the column bounds; a wide ruled column
   that holds several unruled ones is split at shared white space: a method and its count
   between two rules are two columns when a stripe as wide as the type is high runs through the
   rows and most rows have something on both sides of it. A label centred over such a column in
   the header spans the columns inside it. Without vertical rules the bounds are the white
   stripes that run through the rows. A head that is wider than the values under it reaches over
   such a stripe; it stays in the column where its middle lies, so "Crops" and "Models" over
   "144" and "7" are two heads. Two columns under one head can stand so close that the head and a
   value centred over both cross the white between them ("Training Cost (FLOPs)" over EN-DE and
   EN-FR, Table 2 of the Transformer paper). A stripe that most rows leave white, with a word just
   before it and the next just after it in many rows, divides them; the centred value spans both.
3. **Rows.** Without a grid every text row is a table row. In a grid the horizontal rules bound
   the rows: text lines between two rules are one row when they only wrap a cell and separate
   rows when each fills most columns. A table of variations rules off groups of rows and draws
   nothing between the rows of a group, and each row changes another setting, so its lines fill
   different columns ("2", "4", "8" under N, then "256" and "1024" under the model size). Such
   lines are rows of their own when they share two columns or more with one plain number there
   in every line, which are the columns of the results; the label of the group, set once in the
   first column, spans them. A deviation under its mean ("±0.3", "(0.11)") is no plain number
   and stays in the cell of the mean.
4. **Merged cells.** A missing piece of rule means two cells are one: no rule under a label in
   the first column gives `rowspan`, no vertical rule between two header cells gives `colspan`.
   A label that stands beside several data rows spans them.
5. **Header in levels.** A rule that covers only some columns, under a group of header cells,
   divides those columns into a row above it and a row below it. The cells of the other columns
   stand beside both and get `rowspan` 2. In Markdown, which has one header row, the label of a
   group is written over each of its columns ("Validation top-1", "Validation top-5"); the HTML
   form keeps every merge exactly.
6. **Row groups and bold cells.** A row that holds a label in its first cell and nothing beside
   it, between two rules of the table or in bold type over rows that are not, names the rows
   under it up to the next such label ("Conditional", "Unconditional"). Its cell spans all
   columns (`group: true`), and `row_groups` lists each label with the rows it heads. A cell of
   the body in bold type is marked `bold` where the table sets some of its values apart that
   way, as the best result of a column usually is; a table or a head row that is bold as a
   whole says nothing and is not marked.
7. **Caption.** A caption between two tables is ambiguous on its own, so the side on which
   captions sit (over or under) is counted for the whole document first, then applied. Rows of
   values between rules that stand under the caption of a figure, with no graphic, are a table
   that its paper calls a figure: it stays a table (`captioned_as: "figure"`, with the label of
   that caption) and is listed among the figures as well, which points to it with `table_id`.
   Labelled boxes of a diagram, which also come with rules, hold no rows of values and go to
   the figure.
8. **Across pages.** A table at the foot of a page and one of the same column structure at the
   head of the next, without a new label, are linked (`continued_in`, `continues`); the joined
   rows are in `merged_rows` with the repeated header rows dropped.
9. **Image tables.** A picture under a table caption is read by OCR when OCR is available and
   marked `ocr of an image`. Without OCR the caption is listed and the missing body is reported
   (`table_body_not_found`).

Each table states `column_method`, `row_method`, `header_basis`, a `confidence` and a list of
`issues`, for example an assumed header row. Each cell has row, column, spans, text and box.
Tables and figures are numbered in reading order.

## Figures, equations, references

- **Figures.** Raster images and clusters of vector strokes are figure regions. Words inside
  them (axis ticks, legend entries) leave the body text and go to `figures[].text_in_figure`,
  with their scripts marked. Several graphics over one caption are one figure. A caption whose
  graphic was not located is still listed, marked `not located`.
- **A picture that the page shows in part.** The box that a file gives for a picture is that of
  the whole picture, also where `\includegraphics` with `trim` and `clip` shows a strip or a
  half of it; the box then lies over the caption, the text or the next figure. With PyMuPDF the
  clip path of the file is read: a clip path inside the box of a picture that shares two of
  its sides is the part that is shown. Without it (pdfminer, poppler), a line of six words or
  more that runs across the side of the box ends the picture there.
- **Equations.** See "Formulas" above: the text is what the PDF holds, written from left to
  right, with the equation number apart and the printed rows kept beside it.
- **References.** One entry per marker, with label, text, year, DOI and arXiv id when printed.

## Scanned pages and broken text layers

A page is sent to OCR when it has no text layer, almost none, or one whose characters carry no
readable text (replacement and private-use characters, `(cid:n)` codes). Tesseract runs with
hOCR output; the language is chosen from what is installed and from the script of the rest of
the document. A page that reads badly is tried again upright, when orientation data is
installed, and at a higher resolution with more contrast; the better reading is kept. Type sizes
come from the line's `x_size` and are snapped per page, so headings are still found. Words
under confidence 60 are listed in `quality.ocr.lowest` and never corrected silently. Without
OCR the page is reported as unread and the status is `partial` or `failed`.

A page whose text runs sideways is turned first; the angle is recorded in `pages[].content_rotation`.

## Facts measured on every run

`quality` holds numbers counted from the parsed file, which a reviewer can recompute.

| Field | What is counted |
| --- | --- |
| `coverage` | Words the backend reported against words placed in blocks, tables, figures and furniture. A word that is placed nowhere, or twice, shows here |
| `reading_order` | Columns per page, and the rows a position-sorted reading would mix across columns |
| `repairs` | Furniture rows kept out, hyphen joins, linked paragraphs, figure words moved out of the text |
| `checks` | Gaps in the numbering of top-level sections, equations, figures, tables and references, and a citation number higher than the reference list |
| `ocr` | Pages read by OCR, mean confidence, the lowest-confidence words with their boxes |
| `printed_pages` | Whether the printed page numbers follow the PDF pages by one fixed offset |

A gap in a numbering is reported under `uncertainty` as something to check. It is not filled in.

## The output contract

The shape of `case.json` is the task author's choice, so nothing is assumed about it.

- **Finding the contract.** Keys such as `output_contract`, `output_schema`, `result_schema`,
  `required_fields`, at the top level or nested.
- **Shapes understood.** A list of names; a list of objects with `name`; a mapping of names to
  descriptions; a JSON-Schema-like object with `properties` and `required`; `required` and
  `optional` lists (both are included); a mapping keyed by file name, where the fields are
  those of `result.json` and the other names are reported as files to write; a wrapper such as
  `{"path": ..., "contract": {...}}`; nested templates; a sentence that names fields in
  backticks or as a comma-separated list.
- **Field or description of the file.** A key such as `title` or `format` can be either. The
  value decides: `"title": "string"` asks for the title of the paper, `"format": "json"`
  describes the file. Leaving a real field out is the worse mistake, so a doubtful key is kept
  as a field.
- **Meaning of a name.** A name the program knows (`sections`, `章节`, `图`, `table_structures`,
  ...) is filled from the parse. A name matched only by similarity is filled and listed to
  confirm. A name with an everyday meaning (`summary`, `method`, `result`) is filled with the
  nearest part of the parse and listed with the contract's own words, because the task may mean
  something else. A name the program does not know stays empty and is listed under `NEEDS YOU`;
  so does a name that asks for a judgement about a part of the paper (`table_quality_assessment`,
  `表格评价`). A name that joins a count word with the name of a list (`table_count`,
  `表格数量`) gets the number of its items.
- **Objects.** An object whose parts the contract names (`"structure": {"sections": ...,
  "tables": ...}`) is built from those parts, each filled by its own name, although `structure`
  alone would read as the section tree.
- **Whole text and body.** `text`, `full_text`, `content` and similar names get every word in
  reading order: body, captions, the rows of each table, footnotes and references, without page
  furniture; a caption or footnote that stands between the two parts of a paragraph follows the
  whole paragraph. `body`, `body_text` and `main_text` get the body alone. A contract that
  names structures and no field for the text still gets the whole text, as `full_text`: a task
  may ask for the text in reading order, and two trial agents found no place for it.
- **Authors.** A field `authors` gets the list of names. When the contract describes it with an
  affiliation, an e-mail address or a `name` key, it gets one object for each author with the
  affiliation and the address that the page gives for that name, under the keys that the
  contract names (`affiliation`, `email`) as well as in the lists; the report notes the choice.
- **Status.** `success` only when every page was read, every extracted word is placed and no
  contract field is empty; otherwise `partial` or `failed` with the reason. When the contract
  lists its own status words, those are used as the contract writes them: under
  "completed | partially_completed | failed" a run with an open field is `partially_completed`.
  Each command prints the field and the word it wrote.
- **A weaker tool.** Where only poppler or pypdf can read the file, the report says what that
  tool cannot give and prints one `pip install` line for PyMuPDF. The program installs nothing
  itself: the agent decides, and goes on with the result when the install fails.
- **Editing.** `set` writes one field, turns ids into page and box locators, and records the
  change. An id may name a block, a table or one of its cells, a figure, an equation, an
  algorithm or one of its steps, a section, a footnote or a reference; a printed label
  ("Table 4", "eq 8") names its item in the same way, and a block id followed by quoted words
  narrows the place to the printed lines that hold them. `finalize` passes only when `case_id`,
  the status and every contract field are present, and prints the counts and the limits that a
  closing answer states.
- **Quoting.** An id in double square brackets inside a text of the value (`[[eq 8]]`,
  `[[t4 r3 c2]]`) is replaced by the text of that item when the value is set. An agent that
  retypes a formula writes ε for ϵ or - for −, and nothing notices; a quotation that the program
  puts in is the text of the parse by construction, and the change log names the items quoted.
  Words of a long paragraph are named after the id and a colon (`[[p7-b13: on two GPUs]]`) and
  are put in once the block is seen to hold them. A paragraph named in parentheses is a citation
  and stays an id: in a trial, a model that meant "see p7-b13" got two whole paragraphs set in
  parentheses inside its answer. A value that names no evidence rests on what it quotes: the
  quoted items become its evidence, with page and box.

## The questions of the task

A case may ask questions about the paper and want each answer with its place in the PDF. A strong
model finds what a question is about by itself; a weak one spends a request on every lookup, takes
the id `t6` for Table 6 and forgets a step. Trials with a 27-billion-parameter model under
DeepSeek Harness (`references/benchmark.md`, section 4) showed where the requests went, so the
program now does the part that needs no judgement:

1. **Find the questions.** A list in task.md counts when the line before it names a contract
   field in backticks and speaks of answering, or when at least half of its items hold a question
   mark. A list of requirements is not taken. A task without such a list gives the sentences that
   end in a question mark.
2. **Find what each question names.** A printed label is looked up as the paper prints it, not
   by position: `Table 3`, `表 3`, `Figure 2`, `公式 (14)`, `Algorithm 2`, `第 4 节`, `Section 3.1`,
   `参考文献 [16]`, `footnote 3`, `Appendix B`. "Appendix" and "acknowledgments" without a label
   give the sections numbered with a letter and the text under that heading.
3. **Show it.** A formula, a caption, a reference and a footnote are printed whole; a section
   with its subsections; an algorithm with its steps. A table is printed with its head rows and
   the rows that hold the most words of the question, each cell with its column number; a row
   that only names the rows under it brings those rows with it. Where no row stands out and the
   table has more than eight rows, the command for the whole table is printed instead.
4. **Words without a label.** A question that names nothing by a label is searched by its own
   words: the Latin words and numbers it holds, and for a question in Chinese the English words
   of a short list ("数据集" looks for "dataset"). The report gives the number of places of each
   word and the three text blocks that hold the most of them. A word of the question counts
   three times a word from the list, a rare word more than a frequent one, and a word in the
   title of the section a block stands in counts one and a half: the datasets of the experiments
   are named under "Experiments". A word that stands nowhere is printed as `NOT in the paper`,
   and when the question turns on such a word the places of its other words are not shown.
   A question about the file itself (how many pages, text layer or OCR, a scan, a password) is
   answered by the run and not by the text of the paper: the sheet prints the pages, how many
   were read from the text layer and how many by OCR with its confidence, the name and size of
   the file and whether it was encrypted, and that line is the evidence. Before this, the sheet
   said of such a question that "PDF" and "OCR" are not in the paper.
5. **Prepare the file.** `/app/work/answers.json` holds one item for each question, with the
   keys that task.md names, an empty answer, and under the evidence key the ids of what the
   question names; for a word that is not in the paper, a sentence that says what was searched.
6. **Check what comes back.** `set` names each answer that is empty, has no evidence, holds an
   id in double brackets that matched nothing, or gives a number that the paper does not hold
   (numbers with a decimal point and of three digits and more are compared with the text of the
   blocks, the table cells and the figures, with the running heads and the text of the margin,
   and with what the run measured). `finalize` does not pass while an answer is empty.
   The weaker points are named once; when they are left as they are, the next `finalize` passes
   and records them under uncertainty, so that a run cannot end in a loop.

Nothing in this answers a question. The sheet says where the paper speaks of what the question
names; reading it and writing the answer stays with the agent. Every command ends with a line
`NEXT:` that names the command to run next, because a weak model follows the last line it reads.

## What is new compared with plain text extraction

| Capability | Plain extraction | Here | Evidence |
| --- | --- | --- | --- |
| Reading order that does not depend on the order stored in the file | Follows the content stream, or sorts by position | XY cut with the rules above | `benchmark.md`: 7 of 7 layouts, against 1 to 5 of 7 |
| No silent loss | No account of what was dropped | Every extracted word is placed in a block, table, figure or furniture row, and counted | `quality.coverage` in every result |
| Merged cells and headers in levels | Lines of text | Missing rule pieces give `rowspan` and `colspan`; a short rule gives a second header row | `benchmark.md`, structure checks; Table 11 of arXiv 1506.01497v3 |
| Formulas that read as formulas | Numerator, denominator and limits as lines of their own, before or after the line they belong to; signs of TeX fonts missing or returned as letters; a sentence with a small fraction torn apart | Rows tied by position and written on one line (`a/b`, limits as scripts, roots); signs read by glyph code; accents on their letters; the printed rows kept | `benchmark.md`, formula checks and the counts on public papers |
| A stated basis for every decision | None | `basis` on every block, heading, table and furniture row | `evidence_index.md` of any run |
| One analysis over four extraction tools and OCR | One tool, one behaviour | The same layout analysis on a common form; rules found in pixels when the tool reports none | `tests/test_backends.py` forces each backend in turn |
| An honest result under failure | A crash, or text that hides the gap | Encrypted, scanned, damaged, garbled and missing inputs end with a status, a reason and a place for a person to take over | `troubleshooting.md` |

## Limits

- Formulas are written on one line as described under "Formulas"; LaTeX is not produced, and
  the meaning of a formula is not checked. Deeply nested constructions (limits stacked over
  several rows, a sum in text style inside a fraction, a fraction inside the numerator of a
  small fraction) can stay in the order of their rows; the printed rows are kept for comparison.
- Fraction bars and the bars over radicands are needed as drawn rules. The poppler backend sees
  rules only in a low-resolution render, so short bars are missed there and such a formula stays
  in row order (`equations_flattened`); accents and root signs are as `pdftotext` returns them.
- Glyphs without a Unicode mapping that the encoding tables here do not cover are left out and
  counted (`unmapped_glyphs`): the pieces of a root sign built from parts, or the large brackets
  of a font other than the TeX fonts and the Symbol font. Such a glyph between the letters of a
  word stays as the sign `�`, and the same note counts these words; what the glyph was (often a
  space inside a figure label) is not guessed.
- Tables without rules are rebuilt from alignment; a cell that wraps over lines in such a table
  may become two rows. The table says so under `issues`.
- Author names are split at separators. Names with particles or unusual order should be checked.
  A name is tied to an institution only on the three grounds named under "Roles"; where none
  holds (several institutions and no marks), `affiliations` of that author is empty.
- With pdfminer in place of PyMuPDF the generated layouts read the same, but on real papers a
  few things differ: on the ten papers of `benchmark.md`, labels inside three vector figures
  were read as headings in one paper, the bar of a long fraction made a small table in
  another, and one subsection heading was missed in a third. With poppler alone fewer headings
  are found (17 sections of the BERT paper where PyMuPDF finds 32, 11 of the Faster R-CNN paper
  where it finds 17), and formulas stay in the order of their rows. The run report says so and
  names the better tool.
- A label set under a brace (an underbrace with the name of a term) is written as a line of its
  own under the formula, cut loose from its term; the brace itself has no Unicode value and is
  counted under `unmapped_glyphs`.
- The spaces around a binary operator are those of the page: in a line that TeX set tightly
  they shrink to nothing, and "β_{2}· θ̄_{t−1} +(1−β_{2})θ_{t}" stands beside "(1 − β_{2})"
  elsewhere in the same paper.
- Two stacks of floats side by side (a figure, its caption and an algorithm in each of two
  columns) are listed with both figures first, then the left stack, then the right one. Each
  caption is tied to its own figure, and the text in reading order is not affected, because a
  figure holds no text.
- Bold type is kept for table cells and for inline headings only; a bold vector in a formula
  reads as its letter.
- An example set as a few short lines in mixed type sizes (a line of typewriter type between
  lines of text type) may be split into blocks of one line each; the words and their order stay.
- Pages in three or more columns, and pages that mix column counts, are covered by the tests on
  generated layouts only.
- With only pypdf available there are no boxes and no tables.
- OCR text is as good as tesseract on that scan; the confidence is reported, the text is not
  corrected.
- Languages: tested on English, and on Chinese in generated pages. Right-to-left scripts are
  not handled.
- The questions of a task are recognised by their form: a list after a line that names the
  field, or question marks. A question asked in running text without a question mark is not
  seen, and the fields under `NEEDS YOU` are then filled without a prepared file. The sheet
  looks up labels and words; it does not understand a question. For "which method is best" it
  shows the table that the question names, not the answer, and for a question in Chinese that
  names nothing it searches only the English words of a list of some forty terms.
- The check of numbers in an answer compares digits with the text of the paper. A number that
  the agent counted or worked out is named once and then accepted; a wrong number that happens
  to stand elsewhere in the paper is not noticed.
