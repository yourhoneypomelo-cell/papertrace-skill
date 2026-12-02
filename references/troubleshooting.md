# Troubleshooting: each failure and what to do

Every run ends with a `result.json` that holds `case_id`, every contract field, a status and
the reason, also when the PDF cannot be read. Nothing below is repaired by guessing.

## Exit codes

| Command | Code | Meaning |
| --- | --- | --- |
| `run` | 0 | Parsed; the status is `success` or `partial` |
| `run` | 3 | No PDF was found, or the PDF could not be read; `result.json` holds status `failed` and the reason |
| `run` | 4 | Internal error; the trace is printed and a `result.json` with status `failed` is written |
| `finalize` | 0 | `FINAL OK` |
| `finalize` | 1 | `NOT FINAL`: the problems are listed |
| `show`, `page`, `table`, `get` | 1 | Unknown id, page, table or field; the valid ones are listed |
| any | 2 | Nothing to work on yet (`run` first), or a wrong argument |

## What `run` reports

| Report line or code | Severity | Cause | What to do |
| --- | --- | --- | --- |
| `no PDF was found` (`no_pdf`) | blocker | The case names no file that exists and the input folder holds no PDF | `ls -R /input`, then `pt.py run --pdf PATH`. A file without the `.pdf` extension is found by its `%PDF-` header |
| `encrypted` | blocker | The PDF asks for a password. The program has tried an empty one, the keys `password` and `pdf_password` of case.json, a sentence such as "password is ..." in task.md, and every text file of the case folder that states "password: ..." | Only if the task gives a password in another way: `pt.py run --password VALUE`. Without one, `pt.py finalize`: it passes with the status `failed`, the fields of the parse stay `null`, and each question of task.md is already answered "cannot be determined" with this reason. Fill nothing from memory |
| `encrypted_opened` | info | The PDF was encrypted and opened with an empty or given password | Nothing; it is recorded in `sources` |
| `extraction_not_permitted` | blocker | Poppler refuses to extract text from a protected file | Another backend may read it: `pt.py doctor`, then `--backend pymupdf` or `--backend pdfminer` |
| `not_a_pdf`, `no_pdf_header` | blocker, warning | The file is something else, or bytes precede the PDF header | Check the file type: `head -c 8 FILE`. The tools are still tried when only the header is off |
| `empty_file`, `unreadable_file` | blocker | Zero bytes, or the file cannot be opened | Report it; there is nothing to parse |
| `open_failed`, `repaired` | blocker, warning | The file is damaged. `repaired` means a tool rebuilt it while reading | For `open_failed` try the other backends with `--backend`. For `repaired` compare the page count and the last pages with the file |
| `no_backend` | blocker | No PDF text tool on the machine | `pt.py doctor` lists what is there. Any one of PyMuPDF, pdfminer.six, pypdf or the poppler tools is enough |
| `no_pages` | blocker | The file opens but holds no page | Report it |
| `pages_not_read`, `time_budget` | warning, blocker | The time budget ran out before all pages were read | The result names the pages. Run again with `--time-budget SECONDS` if time is left, or with `--no-overlays` |
| `OCR N pages` (`ocr_text`) | info or warning | Pages had no usable text layer and were read by tesseract | Treat the words in `quality.ocr.lowest` as uncertain and say so. Do not correct them from memory |
| `ocr_unavailable` | warning | Pages have no text layer and tesseract or a page renderer is missing | Those pages are unread and the status is `partial` or `failed`. Report the pages |
| `garbled_text_layer` | blocker | The font encoding is broken: the text layer holds private-use characters or `(cid:n)` codes, and OCR was not possible | The text of those pages is not reliable. Report the pages; do not rebuild the words |
| `unmapped_glyphs` | info | Some glyphs have no Unicode value, usually large brackets in formulas, sometimes the spaces of a label inside a figure | A glyph that stands by itself is left out and counted. One between the letters of a word stays as the sign `�`: `pt.py find --regex "\ufffd"` shows where. Check formulas and labels on those pages against `pages/page-NNN.png`, and do not quote a word that holds the sign as if it were whole |
| `font_signs_put_back` | info | The paper is set with the Founder typesetting system, as many Chinese journals are. Its Western faces (fonts `E-BZ`, `E-BX`, `E-HZ` and their relatives) hold the digits, Latin letters and signs, and the file reports many of their signs as Chinese characters: 郾 for the decimal point, 鄄 for the hyphen, 益 for ℃, 滋 for μ, 伊 for ×, 依 for ±, 摇 for a blank. A copy of the text out of a viewer reads "5郾63 mm", "20 益", "滋g/L" | Nothing: each sign was put back by its code, in these fonts only, where no Chinese character can stand ("5.63 mm", "20 ℃", "μg/L"). The count and the pages are in the note. A sign of these fonts that the table does not know stays as the file reports it: compare a formula that looks odd with `pages/page-NNN.png` |
| `weaker tool: poppler gives ...`, `weaker tool: pypdf gives ...` (report line) | - | The machine has neither PyMuPDF nor pdfminer. Poppler reports words, not single characters, and no short rules: the rows of a formula stay in the order they are printed, and fewer headings are told apart by their type. pypdf reports no positions | Run the `pip install` line that the report prints, once, and then `pt.py run` again. When the install fails (no network, no permission), go on with the result and keep the limit in your answer |
| `located_by_page` | warning | Only pypdf is available, which gives no positions | Evidence is by page; tables are not rebuilt. Say so |
| `layout_failed` | warning | One page could not be laid out | The page is named; its words are still in the text in file order |
| `words_unplaced` | warning | Some extracted words are in no block, table, figure or furniture row | `quality.coverage` has the count. Look at the pages with figures or unusual layout |
| `title_not_found` | warning | No block stands out as the title; when the PDF's own information names a title, the message quotes it | `pt.py page 1` shows the first page; set the field with `set FIELD --blocks ID` if the task needs it |
| `authors_not_found`, `abstract_not_found` | info | No author line or abstract was recognized; nothing was assumed to be one | The same |
| `backend_note` | info | A remark of the extraction tool, passed on as it is | Read it; it names the page or object |
| `section_number_gap` | warning | A top-level section number is missing among the headings | `pt.py find "3 "` or `pt.py outline`; a heading may have been read as text |
| `subsection_number_gap` | warning | Under one section a later subsection number was found but an earlier one was not: 3.1.3 without 3.1.1 | The message names the numbers. `pt.py find "3.1.1"` shows the paragraph that begins with the heading; name it when the task asks for the sections |
| `agent_note` | info or warning | A defect or a limit that the agent recorded with `pt.py note` | Read it: it is the agent's own observation, with the page and id it concerns |
| `equation_number_gap`, `figure_label_gap`, `table_label_gap`, `reference_number_gap` | info | A number in a series was not found | `pt.py find` for it; keep it under uncertainty if it stays missing |
| `equations_inline` | info | Displayed formulas hold fractions, roots or operators with limits. Each is written on one line: a fraction as `a/b`, a root with its radicand after the sign, limits as subscript and superscript of their operator | Quote `equations[].text`, which has the scripts marked (`∑_{i=1}^{N} x_{i}`); `equations[].plain` is the same without the marks. The rows as printed are in `blocks[].lines[].rows`; compare with `pages/page-NNN.png` when the task is about the layout of a formula |
| `equations_flattened` | info | Displayed formulas span several lines: aligned rows, or stacked parts whose fraction bar was not found (the poppler tools report no short rules). The symbols are in reading order, one printed row per line | State it when the task is about formulas; `equations[].lines` is the number of rows and the box is in `equations[].bbox` |
| `formulas_in_text` | info | A line of running text holds a small fraction, a root or an operator with limits. That line is written from left to right in the same way, so the sentence stays in one piece | Nothing in most cases. The rows as printed are in `blocks[].lines[].rows` of the blocks named under `ids` |
| a page note `formula glyphs: ... failed and was skipped` or `formula rows not joined` | info | One step of the formula handling failed on that page; the page was read without it | The text of the page is complete, but accents, root signs or stacked rows on it may be as a plain reading returns them. Check its formulas against the page picture |
| `table_issue` | warning or info | A table needed an assumption: an assumed header row, joined lines in a ruled row, no caption | `pt.py table tN --format cells`; compare with `pages/page-NNN.png` |
| `table_low_confidence` | warning | Few rows or sparse cells: the grid may be wrong | The same check |
| `table_body_not_found` | warning | A table caption has no table body next to it, often an image without OCR | Report the caption and the page |
| `figure_region_not_located` | info | A figure caption was found but not the graphic | The box is that of the caption |
| `references_split_by_layout` | info or warning | The reference list has no numeric markers; entries follow the indentation and spacing of the list. `info`: every entry looks whole. `warning`: the entries named under `ids` do not (a few words only, a start in lower case, or no full stop where the others have one) | For a warning, `pt.py show rN` for each id and for the entry before it: the two may be one entry. Quote a reference from `show`, and say so when it is one of those named |
| `page_number_anomaly` | warning | Printed page numbers do not follow the PDF pages by one fixed offset | Pages may be missing, duplicated or out of order. Locators always use PDF page numbers |
| `overlays` | info | Page pictures were skipped or stopped early: no renderer, little time left, or more than 40 pages. The message says how many pages were drawn | Nothing; the result does not depend on them |
| `nothing_flagged` | info | The checks found nothing to flag | The entry says what was checked and what was not |
| `internal_error` | blocker | A bug | The trace is in the output and in `run_log.txt`. Try `--backend poppler` or `--backend pdfminer` |
| `in_progress` | warning | `result.json` is the partial file written at the start of a run that was stopped from outside before it ended | Run `pt.py run` again; with little time left add `--no-overlays` |

The report prints each note in full, up to ten of each kind, with the first six ids of a note.
`pt.py show notes` prints every note with all the ids it concerns.

## What `run` says about the contract

| Line | Meaning | What to do |
| --- | --- | --- |
| `NEEDS YOU (n): ...` | Contract fields the program cannot know | Fill each with `set`. For a value the PDF does not state: `set FIELD --not-reported "why"` |
| `matched by similar name, confirm` | A field was filled because its name resembles a known one | Check that this is what task.md means; replace it with `set` if not |
| `general names, filled with the nearest part of the parse` | `summary`, `method`, `result` and similar names can mean something else in the task | Read the contract's words printed under the line; replace the value with `set` if the task asks for something else |
| `status: success (written as run_status: completed)` | The contract has its own status field and its own words; the result carries those, and `set` and `finalize` keep them | Nothing |
| `ids are not printed numbers: t2 has no caption, t3 is Table 2` | A table or a figure without a caption shifts the ids of those after it, so `t3` is not Table 3 | Name a table or figure by its printed label in quotes (`table "Table 2"`); the first line of the output shows its id, and that id goes into the evidence |
| `self-checks: 5 of 5 pass (the numbers of ... run without a gap; nothing else is checked by them)` | The five checks look for a missing number in the series of sections, equations, figures, tables and references | They say nothing about the text of a footnote or the cells of a table: read what the task rests on |
| `task.md in full (n characters): ... (end of task.md)` | The task as it is written, printed so that reading it costs no further request. A task of more than 6000 characters is not printed whole; the line then says so | Read it there. Without the closing line, read the file |
| `QUESTIONS in task.md: n, to be answered in the field ...` | task.md asks n questions. Each is printed with what it names, as the parse holds it: the head and the matching rows of a table, a formula, a caption, the steps of an algorithm, a reference, the subsections of a section, or the places where its own words stand in the paper. Nothing is answered for you | Fill the file the line under `NEXT` names (`/app/work/answers.json`), then run the `set` command printed there. `pt.py questions` prints the list again, `pt.py questions 3` one question in full |
| `"GPU" NOT in the paper` under a question | A word of the question stands nowhere in the blocks, the table cells, the words inside figures and the page furniture | The paper does not report it under that word. Try other words for the same thing with `find --regex "a\|b\|c"`, then answer "not reported" |
| `X: nothing in the parse carries this label` under a question | The question names "Table 9" and the parse holds no item with that label | `pt.py show tables` (or the kind in question) lists what there is; the paper may print the label in another way, or the item may not exist: say so in the answer |
| `NEXT, in this order` | The steps that are left, each a complete command | Do them in that order |
| `NEXT, in this order (nothing of the PDF could be read; ...)` | The status is `failed`. The first line says what could still help (a password, another file), the second is `finalize` | If nothing helps, run `finalize`: failed with its reason is a complete and honest result |
| `the PDF is encrypted; it opened with the password that FILE states` | A text file of the case folder states the password, and it opened the PDF | Nothing |
| `FIELD: nothing of the PDF could be read, so each question of task.md is answered "cannot be determined"` | In a failed run the program wrote the answers field itself: one item for each question, with the reason | Nothing. If a later `run` reads the PDF, the field is empty again and yours to fill |
| `filled but empty` | The parse found nothing for a known field, for example no tables, or no headers, footers and page numbers at all | `pt.py show footnotes` (or `tables`, `figures`, `equations`, `algorithms`, `references`, `furniture`) prints, where there is none, what the parse takes for one; judge from that and from `pt.py find`. An empty list is the honest value when the paper has none |
| `also written: full_text (...)` | The contract names structures (sections, tables, equations, ...) and no field that holds the text; a task may still ask for the text in reading order. The whole text, without page furniture, is written as `full_text` beside the contract fields | Nothing. It is not a field of the contract and `finalize` does not count it |
| `FILES TO WRITE (n)` | The case names output files that are not in the output folder | Copy or build them from `document.md`, `evidence_index.md` and `tables/` |
| `no output_contract found` | `case.json` has no contract the program recognizes | The default layout is written. Read `case.json` and task.md, and add what they ask for with `set NAME ...` |
| `case.json holds no case id` | No `case_id`, `id` or similar key | `set case_id --text VALUE` with the id the task gives |

## What `set` and `note` say

| Line | Meaning | What to do |
| --- | --- | --- |
| `N quotations put in from the parse: eq 8, t4 r3 c2` | Ids or printed labels in double square brackets inside a text of the value (`[[eq 8]]`) were replaced by the text of those items: the text of a block, equation, footnote or reference, a table cell, a step of an algorithm, the caption of a table, figure or algorithm, the heading of a section. `[[p7-b13: on two GPUs]]` was replaced by these words alone, after the block was seen to hold them | Nothing. The change log lists the ids under `quoted`. A value copied from the parse with `--table`, `--blocks` or `--from-doc` is left as it is. When the value names no evidence, `N quoted items became locators of its evidence` follows: what it quotes is its evidence |
| `in double brackets but not found in the parse, left as written: [[e99]]` | What stands in the brackets reads as an id or a label, and nothing has it; or it names words of an item (`[[p7-b13: on two GPU]]`) that the item does not hold | Look it up again (`show equations`, `show p7-b13`, `find`), correct the value and `set` it once more. Words in double brackets that are no id are left alone without this line |
| `in parentheses and as long as a paragraph, so kept as the id of the place and not put in: p7-b13` | `([[p7-b13]])` stood in a text, and block p7-b13 is longer than 240 characters. A paragraph in parentheses is where a statement comes from, not a quotation, so the text now reads `(p7-b13)` | Nothing, when you meant the place: see that the block is named under the evidence too. For some of its words write `[[p7-b13: the words]]`; for the whole paragraph write `[[p7-b13]]` outside parentheses |
| `N ids inside the value became locators with page and box` | Ids under an `evidence` key of the value were found in the parse; a printed label (`"Table 4"`, `"eq 8"`, `"ref 16"`) counts as the id of its item | Nothing. Each answer now holds `{id, page, bbox, snippet}`, and the same locators stand in the top-level evidence with the place they support, such as `answers[2]` |
| `these look like ids but match nothing, left as written: ...` | An id such as `p9-b99` or `t14` does not exist | Look the id up again with `find` or `page N`, then `set` the value once more |
| `unknown ids, no locator added: ...` | The same for ids after `--evidence` | The same |
| `quoted words not found in their block, so the whole block is the place` | After a block id and a colon stood words that the block does not hold (`"p7-b13: on two GPU"`) | Quote the words as `show p7-b13` prints them, then `set` the value once more; or leave the block as the place |
| `no evidence given` | A value was written without any id | Name the blocks or tables it rests on |
| `TO MEND: answer N is empty` | The value answers the questions of task.md and item N has no answer, or the value has fewer items than there are questions | Write the answer in the file and run the same `set` again. What the paper does not say is answered "not reported" |
| `TO MEND: answer N has no evidence` | Item N names no id under its evidence key | Add the ids it rests on; for something the paper does not report, a sentence that says what was searched is evidence too |
| `TO MEND: answer N still holds [[e7]]` | An id in double brackets matched nothing, so it stands in the answer as typed | Take the id from the lines under the question, from `show` or `table` |
| `TO MEND: answer N still holds [[p7-b13: on two GPU]]: the item is there, and it does not hold the words after the colon` | The block exists and reads differently from the words you typed | Copy the words from `show p7-b13`; or take the brackets away, write the sentence in your own words and keep `p7-b13` under the evidence |
| `TO MEND: answer N cites "t9 r3 c2", which names nothing in the parse` | An entry under the evidence key of item N reads as an id and no item of the parse has it (a table, row, cell or block that does not exist) | Take the id from the lines under the question, from `show` or `table`, and run the same `set` again |
| `NOTE: answer N gives 0.39, which the paper does not hold in this form` | A number of the answer (with a decimal point, or of three digits and more) stands nowhere in the paper: a slip of the hand, or your own count. A `NOTE` does not stop the result, because no edit makes a count of your own stand in the paper | Compare with `show` or `table`; correct a slip and run the same `set` again. A number you counted or worked out stays: `finalize` passes and records the note under uncertainty with the code `answer_as_delivered` |
| `N answers, each with text and evidence` | Every item has an answer and evidence | Go on with `finalize` |
| `X.json was not valid JSON as written: ...` | The file had a code fence around it, a comma before a closing bracket, or quotation marks and line breaks inside a text that were not escaped. It was mended and set | Look at the value with `pt.py get FIELD` to see that each text ends where you meant it to |
| `not set: X.json is not valid JSON: ... line N reads: ...` | The file is meant as JSON and could not be mended. Nothing was written | Mend the place the line shows (often a missing comma between two items) and run the same `set` again |
| `NEXT: ...` | The last line of `set` names the next command | Run it |
| `noted under uncertainty (warning)` | `pt.py note "text" --id t3` recorded your observation; `--id p14-b4,p14-b12` names several items, `--page N` and `--severity info` are the other options. Under a contract with its own name for the field the line names that field: `noted under limitations` | Nothing. Use it for a defect of the parse or a limit of an answer that a reader must know |

A cell of a table is written `t3 r6 c3`: table, row and column as `table --format cells` prints
them. A step of an algorithm is written `a1 step 15`, counted as `show a1` numbers the lines of
the float, which is not the number that may be printed in the line. A sentence under an
`evidence` key is left as it is: only ids are turned into locators.

## Looking things up

| You want | Command |
| --- | --- |
| What each field of `result.json` holds, or one field in full | `pt.py get`, `pt.py get FIELD`, `pt.py get answers[0].evidence` |
| A table, figure, algorithm, equation, section, reference or footnote by the label printed in the paper | `pt.py show "Table 3"`, `"Figure 2"`, `"Algorithm 1"`, `"eq 8"`, `"section 3.1"`, `"ref 16"` (or `"ref BCV13"`), `"footnote 4"`. The id of an equation is its place among the displayed formulas, not its printed number |
| Every item of one kind on one line each | `pt.py show equations` (also `tables`, `figures`, `algorithms`, `footnotes`, `references`, `sections`, `furniture`, `notes`). Where a kind has no item, the line under the count says what the parse takes for one |
| Where some words are | `pt.py find "words"`: blocks, table cells, words inside figures, page furniture and text in the margin. Capitals and small letters count as the same, a plural as its word, and signs that look alike as one (− and -, ϵ and ε, ∼ and ~, ‖ and ∥); hits where the words stand by themselves come first, then hits inside longer words, twenty unless `--limit N` asks for more. With no hit, the second line says what was searched. Other words for the same thing go in one `--regex "a\|b\|c"` |
| Everything on one page | `pt.py page 5` lists the blocks with their first words and what was kept out of the text; `--full` prints each block whole. A block that opens with bold words set as an inline heading says so |
| The formula as it is printed, row by row | `pt.py show eN`: the one-line form, then the printed rows under it |
| The rows a group label heads, and the cells in bold type | `pt.py table tN`: the lines `row groups` and `in bold type` under the caption; `--format cells` marks each such cell |

## What `finalize` says

| Line | What to do |
| --- | --- |
| `contract field X is empty` | `set X ...`, or `set X --not-reported "why"` |
| `contract field X is missing` | `result.json` was written or edited by hand and has lost the field. Run `pt.py run` again: it writes every field anew and keeps the answers file in the work folder. Then `set` your values again and `finalize`. The `NEXT:` line says the same |
| `case_id is empty` | `set case_id --text VALUE` |
| `result.json is not valid JSON` | The file was edited by hand. Run `pt.py run` again, then use `set` |
| `answer N is empty` | An answer to a question of task.md has no text, so the result is not final. Write it in the answers file, `set` the field again, then `finalize` |
| `... If it is to stay so, run finalize once more: it then passes and records this as a limit` | A weak point of an answer, said once: no evidence, an id that matched nothing, a number that the paper does not hold. Mend it and `set` again. If it is right as it stands, run `finalize` again: it passes, and the point is recorded under uncertainty with the code `answer_as_delivered` |
| `warning: left as it is after it was said once: ...` | The weak point above was left and has been accepted. State it among the limits in your answer |
| `NEXT: the case is done ...` | The last line under `FINAL OK`. Give your closing answer and run no more commands |
| `warning: contract field X is empty ([]): the parse found nothing for it` | An empty list or text under `FINAL OK`. It asks for nothing: leave it when the paper has none. The status is not lowered by it |
| `parsed: 12 pages \| 21 sections, 15 tables, ...` | The counts of the parse, for your closing answer |
| `limits to state in your answer (uncertainty): 3 warning; in full: get uncertainty` | How many notes the result carries, under the name the contract gives that field. State the warnings in your answer |
| `warning: case.json names the output file ...` | Write the file if the task asks for it |

## The machine

| Symptom | What to do |
| --- | --- |
| `python3: command not found` | Try `python` |
| `document.json not found` | The lookup commands need a finished `run`. Outside the evaluator pass the same `--output` and `--work` to every command, or set `PAPERTRACE_OUTPUT` and `PAPERTRACE_WORK` |
| The run is slow | `--no-overlays` skips the page pictures; `--no-ocr` skips OCR, and unread pages are then reported |
| A stronger PDF library is in another Python | `run` starts itself again under that interpreter when the current one has neither PyMuPDF nor pdfplumber. `--no-reexec` turns this off |
| A tool misbehaves | `PAPERTRACE_DISABLE=fitz,pdftotext` hides modules or tools for one run, so the next backend is used |
| Check the installation | `pt.py doctor` lists modules, tools and OCR languages; `pt.py selftest` parses a generated two-column sample and checks 17 facts |

## Where a person takes over

`handover` in `result.json` lists what to look at first, most serious first, with page and id.
`pages/page-NNN.png` shows every block outlined and numbered in reading order, so a wrong
column order or a wrong role is visible at a glance. `evidence_index.md` gives the box and the
basis of every block.
