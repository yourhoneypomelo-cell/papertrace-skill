# Output: every field of result.json and document.json

All files are written to `/app/output` (or the folder given with `--output`).
A worked example is in `examples/minimal/result.example.json`.

## Locators

| Item | Meaning |
| --- | --- |
| `page` | 1-based page of the PDF file, not the page number printed on the paper |
| `bbox` | `[x0, y0, x1, y1]` in PDF points (1/72 inch), origin at the top left of the page |
| Block id | `p3-b12`: page 3, 12th block of that page in reading order |
| Other ids | `t1` table, `f1` figure, `e1` equation, `a1` algorithm, `fn1` footnote, `r1` reference, `s1` section; page furniture rows are `p1-h1` (header), `p1-f1` (footer), `p1-p1` (page number) |
| `method` | How the words were read: `text-layer:pymupdf`, `text-layer:pdfminer`, `text-layer:poppler`, `text-layer:pypdf`, `ocr:tesseract` |
| Evidence locator | `{page, bbox, block_id, method, snippet}`; `set` adds `id` and `supports`. A locator of one table cell, written `t3 r6 c3`, is `{id, table, page, row, col, bbox, text}`; of one step of an algorithm, written `a1 step 15`, `{id, algorithm, page, step, bbox, text}`, where the step is counted as `show a1` numbers the lines of the float. The locator of a footnote or a reference that goes on in another column or on the next page also has `continued`: the page, box and block of each further part. The locator of a table, figure or algorithm has `caption_at`: the page, box and block of its caption, which stands beside the box of the grid or graphic |
| Locator with a quote | `"p7-b13: on two GPUs"` under an `evidence` key: the block id, a colon and words of that block. `bbox` is then the box of the printed lines that hold the words, `lines` their numbers within the block, `snippet` those lines, `quote` the words and `block_bbox` the box of the whole block. Spaces, capitals, script marks and a hyphen at a line end do not matter in the comparison. When the words are not in the block, the locator is that of the block with `quote_found: false`, and `set` says so |
| Printed label as an id | Under an `evidence` key, `"Table 4"`, `"Figure 2"`, `"Algorithm 1"`, `"eq 8"`, `"section 3.1"`, `"ref 16"` and `"footnote 4"` give the locator of the item that carries that label |
| Quotation | `[[ID]]` inside a text of a value given to `set`: replaced by the text of that item. The id of a block, equation, footnote or reference gives its `text`; `t3 r6 c3` the text of the cell; `a1 step 4` the step; a table, figure or algorithm its caption; a section its heading. A printed label works as an id (`[[eq 8]]`, `[[Table 4]]`). `[[p7-b13: on two GPUs]]` gives these words of the item alone, when the item holds them. A block longer than 240 characters that is named in parentheses (`([[p7-b13]])`) is a citation: its id stays in the text and its text is not put in. The change-log entry of the `set` lists the ids under `quoted` and `cited` |

With only pypdf available there are no positions: `bbox` is the whole page and the page is
marked `"geometry": "page-only"`.

## Text and plain

| Field | Content |
| --- | --- |
| `text` | The text as it reads. A raised or lowered part is marked: `128^{2}`, `H_{2}O`, `∑_{i=1}^{N} x_{i}`, a footnote mark `design^{4}`. Without the mark, 128 squared would read as the number 1282 |
| `plain` | The characters as the PDF stores them, without marks: `1282`, `H2O`, `∑i=1N xi`. Present only where it differs from `text`; where it is absent, `text` is already verbatim |

This holds for blocks, table cells, equations, captions, footnotes and the words inside figures,
in `document.json` and in the contract fields of `result.json`. No LaTeX command is written.

A formula whose parts stand over each other is written on one line, and what the line needs to
be read as the page prints it is added, nothing else:

| Printed | `text` |
| --- | --- |
| A fraction | `a/b`; a numerator of several terms and a denominator of several factors in parentheses: `(a + b)/(c − d)`, `1/(2σ_{t}^{2})` |
| A fraction with a factor after it, or the name of a function before it | In parentheses: `(1/N) ∑_{i=1}^{N} x_{i}`, `(1/√α_{t}) (x_{t} − …)`, `log (p/q)`. Without them the line would also read as 1 over the product |
| A root | `√x`, `√(1 − ᾱ_{t})`: the radicand in parentheses unless it is one letter or number |
| Limits of a sum, product or integral | `∑_{i=1}^{N}`, `∫_{a}^{b}` |
| Rows between tall brackets; the cases of a definition after one tall brace | `(a b; c d)`; `{∞ if x = 1; x + 1/255 if x < 1}`, closed with a brace that the page does not print, so that what follows the cases is not read as part of the last one |
| A formula of several printed lines | One line of `text` for each (`\n`) |

Two more things are read from the type, because the characters alone do not say them:

| Printed | `text` | `plain` |
| --- | --- | --- |
| Small capitals drawn as capitals of a smaller size: a title "ADAM: A METHOD" whose first letters are larger | `Adam: A Method`, as a real small-capital font reads | `ADAM: A METHOD`, the characters as stored |
| A letter of a blackboard, script or Fraktur font: the E of expectations, the R of the real numbers, the L of a loss | The Unicode letter of that style: `𝔼`, `ℝ`, `ℒ` | The same; `find` matches it by its plain letter, so `find "E[v"` finds `𝔼[v` |

The titles of the sections follow `text`. The title in `metadata` is `text` without the script
marks (`CO2`, not `CO_{2}`), because a title is quoted as a plain string.

## result.json

The keys come in this order.

| Key | Content |
| --- | --- |
| `case_id` | The id from `case.json` (`case_id`, `caseId`, `id`, ...). `null` when the case has none; `finalize` then asks for it |
| Contract fields | Every field of the case's output contract, in the contract's order. See "Contract fields" below. A table there holds `rows` and `cells` with their boxes; its Markdown, HTML and CSV are the files named under `files` (`tables/t1.md`, ...) |
| `status` | `success`, `partial` or `failed`, or the word the contract lists for it, as the contract writes it: `completed`, `partially_completed`, `部分完成` |
| `status_reason` | Why: pages read, pages unread, contract fields still empty |
| `summary` | `file`, `pages`, `read_by`, `title`, `authors`, `language`, `columns_by_page`, `counts`, `blocks_by_role`, `word_coverage`, `pages_read_by_ocr` |
| `evidence` | Locators for title, authors, abstract, every section, table, figure, equation, footnote and reference, each with `supports`; locators added by `set` come last, and `supports` then names the field or the place inside it, such as `answers[2]` |
| `uncertainty` | What a reader must not take for granted: `{code, severity, message}` with `page`, `pages`, `id`, `ids` (every item the note concerns) or `handover` where they apply. Severity is `blocker`, `warning` or `info`. The codes are listed in `troubleshooting.md`; `pt.py show notes` prints them in full |
| `change_log` | What was changed between the bytes of the PDF and the text of the result: `{step, by, at, change}`; an entry written by `set` also has `field`, `evidence` (the ids it rests on) `quoted` (the ids whose text was put into the value with `[[ID]]`) and `cited` (paragraphs named in parentheses, whose id stands in the value) |
| `document` | The whole parsed document as one object. Written when the contract names no structural field, or when there is no contract |
| `full_text` | Written when the contract names structural fields (sections, tables, equations, ...) and none that holds the text (`text`, `body`, `markdown`, `blocks`, `reading_order`, `document`): every word in reading order as one text, without page furniture, as under "Whole text" below. `contract_report.added` says why it is there. It is no field of the contract |
| `sources` | The input file: `id`, `kind`, `file`, `path`, `sha256`, `bytes`, `pages`, `read_by`, `locator`; `encrypted` and `unlocked_with` when it was encrypted |
| `quality` | Counted facts about the parse, see below |
| `handover` | Where a person should look first, most serious first: `{severity, check}` with page or id |
| `artifacts` | Paths of the other files that were written |
| `tool` | `name`, `version`, `backend`, `backend_version`, and `environment`: Python, modules and tools found on the machine |
| `other_documents` | Present when the case has several PDFs: status, summary and folder of each further one |
| `contract_report` | How the contract was read, see below |
| `finalized` | Written by `finalize`: `at`, `by`, `complete`, `open_errors`, `warnings` |

A standard key is left out when the contract already has a field with that meaning: a contract
field `run_status` is the status, and no second `status` is written.

### Contract fields

A field whose name the program understands is filled from the parse.

| Meaning | Names that match (examples) | Value |
| --- | --- | --- |
| Title | `title`, `paper_title`, `标题` | Text |
| Authors | `authors`, `author_list`, `作者` | List of names. When the contract describes the field with an affiliation, an e-mail address or a `name` key ("array of {name, affiliation, email}"), one object for each author, as under "Author details", with the keys that the contract names added to it: `affiliation` (the institutions joined by "; ") and `email` (the first address) beside the lists `affiliations` and `emails`; `姓名`, `单位`, `邮箱` in the same way |
| Author details | `author_details`, `authors_info`, `author_records` | List of `{name, affiliations, emails, basis}`, with `marks` (the raised numbers and signs after the name) where there are any. `basis` says how the name was tied to its institution: the address that stands under it, the same raised mark, or the only affiliation on the page |
| Affiliations, e-mail | `affiliations`, `institutions`, `单位`; `emails` | List of institutions, without e-mail addresses; list of the addresses as printed, also the grouped form `{a,b}@host` |
| Abstract, keywords | `abstract`, `摘要`, `keywords`, `关键词` | Text; list |
| Sections | `sections`, `outline`, `section_tree`, `headings`, `章节` | List of `{id, level, number, title, page, parent, children, bbox, block_id, basis}` |
| Blocks | `blocks`, `paragraphs`, `segments`, `段落` | List of blocks, see document.json |
| Reading order | `reading_order`, `block_order` | List of `{order, id, page, column, role, bbox, text}` |
| Whole text | `text`, `full_text`, `content`, `全文` | Every word in reading order as one text: body, captions, the rows of each table (cells separated by tabs), equations, footnotes and references, one entry per paragraph. No headers, footers or page numbers. A caption, table or footnote between the two parts of a paragraph follows the whole paragraph |
| Body text | `body`, `body_text`, `main_text`, `正文` | The body in reading order: headings, paragraphs, lists, equations, algorithms and references. Captions, tables and footnotes are left to their own fields |
| Markdown | `markdown` | The content of `document.md` |
| Tables | `tables`, `table_structures`, `表格` | List of tables, see document.json |
| Figures, captions | `figures`, `images`, `captions`, `题注` | List of figures; list of `{kind, label, text, page, bbox}` |
| Equations | `equations`, `formulas`, `公式` | List of equations |
| Algorithms | `algorithms`, `pseudocode`, `算法` | List of algorithm floats: label, caption and steps |
| References, footnotes | `references`, `bibliography`, `参考文献`, `footnotes`, `脚注` | Lists |
| Headers and footers | `headers`, `footers`, `headers_footers`, `page_furniture`, `page_numbers`, `页眉页脚` | Furniture rows. The names that mean all of it get `{headers, footers, page_numbers, margin_text}`; a paper that prints none of these has four empty lists, and the report lists the field under `filled but empty` |
| Pages | `pages`, `page_count` | List of page facts; a number |
| Metadata | `metadata`, `language`, `doi` | Object; text |
| Whole document | `parsed_document`, `structured_result`, `result`, `output` | The `document` object |
| Evidence | `evidence`, `locators`, `source_locations`, `证据` | List of locators |
| Sources, input | `sources`, `materials`, `input_file` | See `sources` above; `{file, path, sha256, pages, bytes}` |
| Uncertainty | `uncertainty`, `limitations`, `unreported`, `不确定性` | See `uncertainty` above |
| Change records | `change_log`, `change_records`, `变更记录` | See `change_log` above |
| Status | `status`, `run_status`, `状态` | The status word |
| Quality, handover, tool | `quality`, `checks`, `handover`, `manual_review`, `tool` | See above |

Three cases are reported in `contract_report` and printed by `run`:

- **Unknown name** (`answers`, `qa`, `judgement`, `notes`): written as `null` and listed under
  `needs_agent`. Fill it with `set`. `finalize` does not pass while it is `null`. Inside the value,
  ids under an `evidence` key (`"evidence": ["t4 r3 c2", "p6-b15"]`) are replaced by locators
  with page and box. A name that asks for a judgement or an answer about a part of the paper
  (`table_quality_assessment`, `figure_analysis`, `has_tables`, `表格评价`) is of this kind too,
  though it holds the name of that part.
- **Similar name** (`parsed_paper`, `论文标题`): filled, and listed to confirm. A name that is the
  word itself (`title`, `标题`, `图`, `页眉页脚`) is not listed.
- **General name** (`summary`, `method`, `result`): filled with the nearest part of the parse,
  and listed with the contract's own words, because the task may mean something else.

Two more readings of a name:

- **An object whose parts the contract names** (`"structure": {"sections": ..., "tables": ...}`,
  `"paper": {"title": ..., "authors": ...}`) is built from those parts, each filled by its own
  name, also where the name of the object alone would mean one of them.
- **A count** (`table_count`, `num_figures`, `numberOfReferences`, `表格数量`): the number of
  items of that kind that the parse found, listed to confirm.

When the contract states a type, the value is shaped to it: a list becomes text for `string`,
a count for `integer`. The report notes each conversion.

**Other ways an id is written.** `"t4 r3"` is a whole row of table t4, its cells joined by
` | `, with the box of the row as its locator. `"a1 caption"`, `"caption of Table 3"`,
`"e1 text"` and `"s4 title"` name `a1`, Table 3, `e1` and `s4`: the caption of a float, the
text of an item and the heading of a section are what a quotation of the id gives. The heading
of a section is its number and its title ("2.1 Problem scenario"). Where the text gives that
number directly before the brackets (`2.1 [[s4]]`, `第 5 节 [[s10]]`), the title alone is put in,
so that the number does not stand twice.

**The title, the authors and the abstract by name.** `[[title]]`, `[[authors]]` and
`[[abstract]]` in a text of a value are replaced by the title, the names of the authors and the
abstract as `metadata` holds them, and `"title"`, `"authors"`, `"abstract"` under an evidence key
become the locator of the first block with the other blocks under `continued`. A title that is
printed in two lines may be two blocks; the name stands for all of it.

**Answers to the questions of task.md.** When `contract_report.questions` names a field, the
value of that field is a list with one item for each question, in the order of task.md. Each
item holds the question, the answer and the evidence under the keys that task.md names
(`question`, `answer`, `evidence` unless it names others). An answer left empty keeps the status
at `partial` and the result from being final. Evidence is a list of locators; for something the
paper does not report it may hold a sentence that says what was searched. A weak point that
was accepted (no evidence, a number that the paper does not hold) is recorded under uncertainty
as `{"code": "answer_as_delivered", "severity": "warning", "message": ..., "by": "finalize"}`.

A value the PDF does not state is written by `set FIELD --not-reported "why"` as
`{"value": null, "status": "not_reported", "reason": "why"}`; `--cannot-determine` writes
`"status": "cannot_determine"`.

### contract_report

| Key | Content |
| --- | --- |
| `contract_found`, `contract_key` | Whether a contract was found in `case.json`, and under which key |
| `case_file`, `task_file` | The files that were read |
| `fields` | One entry per field: `field`, `filled` (from which part of the parse, `by the agent`, or `null`), and where they apply `check`, `how`, `contract_says`, `note`, `empty`. A field inside an object is listed with its path (`structure.tables`); `run` and `finalize` count these entries |
| `added` | Present when a key was written that the contract does not name: `[name, why]`, for `full_text` |
| `needs_agent` | Fields that are still `null` |
| `questions` | Present when task.md asks questions that were recognised: `count`, `field` (the contract field the answers go to, or `null`), `keys` (the keys of one answer, as task.md or the contract names them: question, answer, evidence, then any others), `file` (the file `run` prepared for the answers) |
| `said_once` | The weak points of the answers that `finalize` named when it last refused the result, or that `set` named under `NOTE:`; left as they are, they pass at the next `finalize` |
| `named_files` | Output files the case names besides `result.json` |
| `notes` | Remarks on the case: no id, no task.md, repaired JSON |
| `parse_status`, `parse_reason` | Status of the parse alone, before the contract fields are counted |
| `status_field`, `status_spec` | The contract's own status field and its vocabulary, when it has one |

### quality

| Key | Content |
| --- | --- |
| `pages` | `total`, `with_text_layer`, `read_by_ocr`, `without_text` (list of unread pages) |
| `coverage` | `words_extracted`, `words_in_blocks`, `words_in_tables`, `words_in_figures`, `words_in_page_furniture`, `words_accounted`, `share` |
| `reading_order` | `pages_with_columns`, `columns_by_page`, `text_rows`, `rows_shared_by_columns`, `share`, `meaning` |
| `repairs` | `furniture_rows_kept_out_of_body`, `hyphenated_line_breaks_joined`, `paragraphs_linked_across_columns_or_pages`, `figure_label_words_kept_out_of_body`, `sideways_margin_texts_kept_out_of_body` |
| `counts` | `blocks`, `by_role`, `sections`, `tables`, `figures`, `equations`, `footnotes`, `references`, `furniture` |
| `checks` | `{check, ok, detail}` for `section_numbers`, `equation_numbers`, `figure_labels`, `table_labels`, `reference_numbers` |
| `ocr` | Present when OCR ran: `engine`, `language`, `pages`, `mean_confidence`, `low_confidence_words`, `lowest` (word, confidence, page, box) |
| `printed_pages` | Present when at least three printed page numbers were found: `found_on`, `offset_from_pdf_page`, `consistent` |
| `timing` | Seconds per stage and `total_seconds` |

## document.json

The full parse, `"schema": "papertrace.document/1"`. The lookup commands read this file.

| Key | Content |
| --- | --- |
| `status`, `status_reason` | Status of the parse |
| `source` | `file`, `path`, `bytes`, `sha256`, `pdf_header`, `pages`, `backend`, `backend_version`, `encrypted`, `unlocked_with`, `repaired`, `attempts` (each backend tried, with its outcome) |
| `metadata` | `title` as `{text, evidence, basis}`, with `plain` where the stored characters differ (small capitals); `authors` as `{names, raw, evidence, details}`, where `details` is one `{name, affiliations, emails, basis}` per author, with `marks` where the name carries raised marks; `affiliations` (one entry per institution: `text`, `evidence`, and where they apply `emails` and `mark`); `emails` (every address as printed); `abstract`; `keywords`; `doi`; `arxiv_id`; `language` (`zh`, `en`, or `und` when neither shows in the text); `pdf_info`; `body_font_size` |
| `pages` | Per page: `page`, `width`, `height`, `rotation`, `text_layer` (`text`, `sparse`, `none`, `garbled`), `method` (`text` or `ocr`), `columns`, `gutters`, `words`, `blocks`, `tables`, `figures`, `notes`, `printed_page`; `content_rotation` when the page was turned |
| `blocks` | In reading order. `id`, `page`, `bbox`, `role`, `order`, `column` (0 spans columns, else 1-based), `text`, `font` (`size`, `bold`, `italic`), `lines` (the original lines with their boxes), `basis`, `method`. Where they apply: `plain` (see "Text and plain"), `section`, `level`, `number`, `label`, `mark`, `table_id`, `figure_id`, `equation_id`, `algorithm_id`, `continues_in`, `continued_from`, `joined_by` (on the block that goes on: `hyphen removed`, `nothing` or `space`, which is how the whole text joins the two parts), `run_in_heading` (the bold words that open the paragraph as an inline heading: before a period or colon, or before one em of white as LaTeX sets a `\paragraph`), `hyphen_joins`, `ocr_confidence`. The `text` of an `equation` of several rows, an `algorithm` and `code` keeps one printed line per line (`\n`) |
| `blocks[].lines[]` | `text` (the characters of the line as stored), `bbox`; `marked` (the line as it reads) where a part of it is raised or lowered. A line in which parts of a formula stand over each other also has `rows`, the rows as printed from top to bottom, each `{text, bbox}`, and `rebuilt`, what was written on one line: "1 fraction written as a/b; the limits of 1 operator written as subscript and superscript" |
| `sections` | `id`, `level`, `number`, `title`, `page`, `parent`, `children`, `block_id` (the heading), `block_ids` (the blocks under it), `basis`, `evidence`. `run_in: true` marks a numbered heading that opens the first line of its paragraph ("3.2.1 Relation with SGCN. In [40], ..."): `block_id` is then that paragraph and the evidence is its first line |
| `tables` | `id`, `label`, `caption`, `page`, `bbox`, `n_rows`, `n_cols`, `header_rows`, `header_basis`, `rows` (matrix of texts), `cells` (`row`, `col`, `rowspan`, `colspan`, `text`, `header`, `bbox`, 1-based; `plain` where it differs; `group: true` on the label of a row group; `bold: true` on a cell of the body set in bold type, where the table sets some of its values apart that way), `merged_cells`, `markdown`, `html`, `source` (`rules`, `alignment`, `ocr of an image`), `column_method` (`vertical rules`, `vertical rules, wide columns split at shared white space`, `white space shared by the rows`), `row_method`, `confidence`, `issues`, `evidence`, `caption_evidence`. Where they apply: `row_groups` (a row that only names the rows under it, "Conditional" between two rules or in bold type: `{row, label, first_row, last_row}`; its cell spans all columns), `continues`, `continued_in`, `merged_rows`, `notes`, `ocr`, and `captioned_as: "figure"` on a table of values that its paper captions "Figure N": its `label` is then that of the figure, and the figure of that number points to it |
| `figures` | `id`, `label`, `caption`, `page`, `bbox`, `graphic` (`image`, `drawing`, `table` or `not located`), `text_in_figure` (the words printed inside the graphic, row by row, scripts marked), `evidence`, `caption_evidence`; `rotated_text` (labels that run up the page beside the graphic, such as the label of a y-axis); `table_id` when the figure is a table (`graphic: "table"`), whose cells are in `tables`. The box of a picture is the part of it that the page shows: where the file cuts a picture with a clip path, that path. Several graphics over one caption are one figure |
| `equations` | `id`, `number` (without brackets, `null` when the formula has none), `text` (the formula without its number, scripts marked with `^{}` and `_{}`; one printed line per line), `plain` (the same without the marks, where it differs), `page`, `bbox`, `block_id`, `lines` (printed rows), `structure`, `basis`, `evidence`. `structure` is `linear` (one row), `written on one line` (fractions as `a/b`, roots as `√(...)`, limits as scripts; the printed rows are in the block's `lines[].rows`) or `several lines in reading order` (aligned rows, or stacked parts whose bar was not found). `continues` names the equation that holds the left side, on a line of a derivation that begins with its relation sign (`= ...`, `≤ ...`). The id counts the displayed formulas of the paper, with and without a number: formula (6) may be `e8` |
| `algorithms` | The floats captioned "Algorithm N": `id` (`a1`), `label`, `caption`, `steps` (one printed line each, scripts marked), `step_boxes` (the box of each step), `step_indents` (how far each step is set in, in points, the column of the line numbers left out: the body of a loop stands further in than its head), `page`, `bbox`, `block_id`, `basis`, `evidence`, `caption_evidence` |
| `footnotes` | `id`, `mark`, `text`, `page`, `bbox`, `block_id`, `basis`, `evidence`; `referenced_from` (block ids) when the mark was found as a superscript in the text of the page; `continued` (`page`, `bbox`, `block_id` of each further part) when the footnote goes on at the foot of the next page or column, or in a block of its own directly under it, its text joined into one. A number that opens a footnote is written as its raised mark (`^{3} In all cases ...`), also where the tool did not report it as raised; `plain` then keeps the text as stored. "3. Text", as some journals set a footnote, stays as printed |
| `references` | `id`, `label` (the number of the entry, or its key in a list that uses keys: `BCV13`, `VLL+10`; `null` in a list without markers), `text`, `year`, `doi`, `arxiv`, `page`, `bbox`, `block_ids`, `evidence` |
| `furniture` | Headers, footers and page numbers kept out of the text: `id`, `kind`, `page`, `text`, `bbox`, `basis`; `printed_page` on a page number |
| `margin_text` | Text that does not run left to right and belongs to no figure: `page`, `text`, `bbox`, `basis`, `in_margin`. `in_margin: true` is text in the outer margin of the page, such as the stamp of a preprint server; only that is given to a contract field for headers and footers. It is no part of the text; `find` searches it, and `page N` lists it |
| `reading_order` | The block ids in order |
| `quality`, `uncertainty` | As in result.json |
| `log` | The steps of the run with their times |

Block roles: `title`, `authors`, `affiliation`, `abstract`, `keywords`, `front_matter`,
`heading`, `paragraph`, `list_item`, `figure_caption`, `table_caption`, `algorithm_caption`,
`figure`, `table`, `table_note`, `equation`, `algorithm` (the steps of an algorithm float, one per
line), `footnote`, `reference`, `code`.

## Other files

| File | Content |
| --- | --- |
| `document.md` | The text in reading order as Markdown; after every block an HTML comment with its id, page and box |
| `evidence_index.md` | One line per block: id, page, box, role, column, basis, first words |
| `tables/tN.md`, `.html`, `.csv` | Each table. The HTML keeps merged cells; Markdown and CSV put a merged cell's text in its first cell |
| `pages/page-NNN.png` | Page pictures at 110 dots per inch with every block outlined and labelled over its top left corner with the last part of its id and its role: `b12 table` on `page-008.png` is block `p8-b12`. Up to 40 pages; needs PyMuPDF, or Pillow with a page renderer |
| `run_log.txt` | The tools found on the machine and the steps of the run |
| `doc-2/`, `doc-3/`, ... | The same files for further PDFs of the case |
