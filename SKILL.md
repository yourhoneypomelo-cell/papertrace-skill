---
name: paper-pdf-parse
description: Use FIRST for any task that gives /input/case.json, /input/task.md and a PDF (paper, article, scan) and asks to parse, extract, locate or answer with evidence and to write /app/output/result.json. One command parses the PDF into structure that can be checked - text in reading order across columns and pages, sections, tables with rows and cells, equations, captions, footnotes, references, OCR for scans, each with page and box - fills the output contract and prints every next step.
---

# PaperTrace: a scientific PDF as structure you can check

The program parses the PDF, fills `result.json` and prints what to do next. Your part is to run
the commands below in order and to write the answers that task.md asks for. Do not write your
own PDF extraction and do not write `result.json` yourself: both lose the page and box locators
and spend the request budget.

## Do this, in this order

**Step 1. Run the parser. It is your first command.** Do not list folders and do not open the
PDF, `case.json` or `task.md` before it: its report prints task.md in full and says what the
case asks for.

```bash
python3 /skills/weekly-skill/scripts/pt.py run
```

**Step 2. Read the report to its last line and do what stands under `NEXT`.** The lines under
`NEXT` are numbered and complete: do them in that order, one tool call for each command, and
copy the commands as they are printed. Which lines you get depends on the case:

- **The report shows `QUESTIONS in task.md`.** Under every question it prints what the question
  names, as the parse holds it: the row of the table, the formula, the caption, the reference,
  the subsections, or the places where a word of the question stands; for a question about the
  file itself (its pages, text layer or OCR, a password), what the run knows. The file
  `/app/work/answers.json` holds the questions already. With your file tool, write the `answer`
  of each item ([how](#how-to-write-an-answer)), then run the `set` command that `NEXT` prints.
- **The report shows `NEEDS YOU` and no questions.** Each field named there is yours to fill:
  look the value up ([commands](#looking-things-up)), write it into a file with your file tool,
  and run `pt.py set FIELD --file PATH`.
- **The report shows neither.** Every field of the contract is filled. Go to step 3.

**Step 3. Finalize.**

```bash
python3 /skills/weekly-skill/scripts/pt.py finalize
```

It must print `FINAL OK`. If it prints `NOT FINAL`, it lists what is wrong and how to mend it:
do that, then run `finalize` again. A `warning:` line under `FINAL OK` asks for nothing.

**Step 4. Answer in a few lines, in the language of task.md,** and stop: the status, what was
parsed (the line `parsed:`), where the files are, the limits (the line `limits to state`).
After `FINAL OK` run no more commands and change no file.

A case with seven questions takes about eight model requests this way. If time or requests run
short, run `finalize` at once: `result.json` is on disk from step 1 on, and a partial result
that states its limits is a correct outcome.

## Rules

1. **Nothing is invented.** What the PDF does not state is answered "not reported", in the
   language of the task, with the words you searched for. A whole field that the PDF does not
   state is set with `--not-reported "why"`; one the material cannot settle with
   `--cannot-determine "why"`. Labels in `case.json` (field, topic, title) are not evidence:
   only the PDF is.
2. **Words, numbers and formulas of the paper are quoted, not typed.** Write `[[id]]` where they
   belong and the program puts the text in, sign for sign. Typed by hand, ϵ becomes ε and −
   becomes - without anybody seeing it.
3. **Every answer carries evidence:** the ids of the items it rests on. The program turns each
   id into a locator with page and box.
4. **`result.json` is changed only through `pt.py set` and `pt.py note`.** Do not edit it, do not
   overwrite it, and do not `set` a field that the report lists as filled unless task.md asks
   for something else under that name.
5. **Status stays honest.** `set` and `finalize` keep it: `success` only when every page was
   read and nothing the task asks for is left empty, else `partial` or `failed` with the reason.

## How to write an answer

The file that `run` prepared, `/app/work/answers.json`, is a list with one item for each
question. An item as it is prepared, and the same item filled in:

```json
{"question": "What does formula (8) say, and what is the value in Table 4 for it?",
 "answer": "",
 "evidence": ["e8", "t4"]}
```

```json
{"question": "What does formula (8) say, and what is the value in Table 4 for it?",
 "answer": "Formula (8) reads [[e8]] (page 5). Table 4 gives [[t4 r3 c2]] for it.",
 "evidence": ["e8", "t4", "t4 r3 c2"]}
```

- Change only the text of `answer`, and add ids to `evidence`. Keep the question and the ids
  that are there. Keep the file valid JSON: inside a text use the marks “ ” or ' ', not ".
- Take the ids from the lines under the question in the report. `[[e8]]` is the text of formula
  e8, `[[t4 r3 c2]]` the cell in row 3, column 2 of table t4, `[[t4 r3]]` the whole row,
  `[[a1 step 4]]` one step of an algorithm, `[[r16]]` a reference, `[[fn2]]` a footnote, `[[s4]]`
  the heading of a section with its number, such as "2.1 Problem scenario" (written after that
  number, as in `2.1 [[s4]]`, it gives the title alone). `[[t4]]`, `[[f2]]` and `[[a1]]` are the
  captions of the table, the figure and the algorithm. A printed label works wherever an id
  does: `[[Table 4]]`, `[[eq 8]]`, `[[ref 16]]`. `[[title]]`, `[[authors]]` and `[[abstract]]`
  are the title, the names of the authors and the abstract, each as a whole, also where it
  stands in several blocks.
- A block of text: `[[p7-b2]]` is the whole text of block p7-b2, which suits a short block. From
  a long paragraph take only the words you need: `[[p7-b13: on two GPUs]]` puts in these words,
  once the program has seen that the block holds them. To say where something stands without
  quoting it, use no brackets: name the block under `evidence`.
- Evidence ids: a block `p6-b15`, a table `t4`, one cell `t4 r3 c2`, a figure `f2`, an equation
  `e1`, an algorithm `a1` or one step `a1 step 4`, a section `s4`, a footnote `fn2`, a reference
  `r10`, and `title`, `authors`, `abstract`. For one sentence of a long paragraph add its words
  after the block id:
  `"p7-b13: on two GPUs"`. Never type pages and boxes by hand.
- When the lines under a question do not hold the answer, look it up first
  ([commands](#looking-things-up)), then write the answer with the ids you found.
- When the paper does not say it: `"answer": "not reported: the paper names no GPU model; searched
  GPU, NVIDIA, graphics card"`. The evidence is the passage that comes nearest, or the sentence
  about the search that the file already holds.
- Then run the command under `NEXT`: `pt.py set FIELD --file /app/work/answers.json`. It prints
  `TO MEND:` for each answer that is empty, has no evidence or holds an id that matches nothing:
  mend the file and run the same `set` again. It prints `NOTE:` for a number that the paper does
  not hold: correct it if it is a slip of the hand, and run the same `set` again. A number that
  you counted or worked out yourself stays: `finalize` passes and records the note under
  uncertainty.

## Looking things up

Each command is one request. Several lookups fit into one call when the shell allows it.

```bash
python3 /skills/weekly-skill/scripts/pt.py questions
python3 /skills/weekly-skill/scripts/pt.py table "Table 2"
python3 /skills/weekly-skill/scripts/pt.py table t4 --format cells
python3 /skills/weekly-skill/scripts/pt.py show "eq 8" "Figure 3" "section 3.1" "ref 16" "footnote 4"
python3 /skills/weekly-skill/scripts/pt.py show p3-b12 e1 a1 s4
python3 /skills/weekly-skill/scripts/pt.py show equations
python3 /skills/weekly-skill/scripts/pt.py find "words of the paper"
python3 /skills/weekly-skill/scripts/pt.py find --regex "GPU|graphics card|CUDA|hardware"
python3 /skills/weekly-skill/scripts/pt.py outline
python3 /skills/weekly-skill/scripts/pt.py page 5 --full
python3 /skills/weekly-skill/scripts/pt.py get
python3 /skills/weekly-skill/scripts/pt.py get answers
```

- `questions` prints the questions of task.md again, each with what it names; `questions 3`
  prints question 3 alone and in full.
- `table` prints a table with its id, page, size and confidence, its row groups (a row that only
  names the rows under it) and its cells in bold type. `--format cells` lists every cell with
  row, column, spans and box. Before you quote a value, see that it stands under the right head.
- `show` prints an item in full, by id or by its printed label in quotes. A kind lists every
  item of it: `equations`, `tables`, `figures`, `algorithms`, `footnotes`, `references`,
  `sections`, `furniture`, `notes`. For a section it lists the subsections, then its text.
- **An id is a place in the paper, not a printed number.** Formula (8) is `show "eq 8"`, not
  `show e8`; where a table has no caption, `t7` is Table 6. Name things by their printed label
  in quotes and take the id from the first line of the output.
- `find` searches the blocks, the table cells, the words inside figures and the page furniture.
  Capitals do not matter, a plural counts as its word, look-alike signs (− and -, ϵ and ε)
  count as the same. `--limit N` shows more than twenty hits, `--page N` and `--role R` narrow
  it. No hit means the PDF does not use these words: try other words for the same thing in one
  `--regex "a|b|c"`, then answer "not reported".
- `page N` lists the blocks of a page, `--full` with their whole text. `outline` is the section
  tree.
- `get` says what each field of `result.json` holds; `get FIELD` prints one (`get answers`,
  `get authors`, `get answers[0].evidence`; `--max-chars N` for a long one, `--full` with every
  box). Do not print `result.json` or `document.json`: they are large.

## Other ways to set a field

```bash
python3 /skills/weekly-skill/scripts/pt.py set key_table --table t4:rows
python3 /skills/weekly-skill/scripts/pt.py set method_summary --text "..." --evidence p3-b4,p3-b5
python3 /skills/weekly-skill/scripts/pt.py set funding --not-reported "the paper has no funding statement"
python3 /skills/weekly-skill/scripts/pt.py note "Table 3: the header of column 2 is cut off in the PDF" --id t3
```

- `set` writes one field; dots and `[n]` reach inside (`answers[0].answer`). Besides `--file` it
  takes `--text "..."`, `--json '...'`, `--table tN` (also `tN:rows`, `tN:markdown`),
  `--blocks p3-b4,p3-b5` and `--from-doc`. `--evidence ID,ID` cites for the field as a whole.
  Under an `"evidence"` key inside a value, ids become locators by themselves.
- `note` records under `uncertainty` a defect or a limit that you saw yourself; `--id` takes the
  ids it concerns, `--page N` a page. What you checked and found right is `--severity info`.
- If task.md or the line `FILES TO WRITE` names more output files, copy them from `/app/output`
  (`document.md`, `evidence_index.md`, `tables/t1.csv`, ...) instead of writing them by hand.

## How the text is written

`text` is the text as it reads, with raised and lowered parts marked: `128^{2}`, `x_{i}`,
`∑_{i=1}^{N}`. A fraction is `a/b`, in parentheses where a factor follows it (`(1/N) ∑ x`), a
root is `√(...)`, the cases of a definition are `{a if x; b if y}`. Small capitals read as
lower-case letters. `plain` holds the characters as the file stores them, without the marks
(`1282`, `xi`). Do not rewrite a formula as LaTeX from memory: quote it with `[[id]]`.

## What the report tells you

| Line in the report | Meaning | What to do |
| --- | --- | --- |
| `status: success` | Every page read, every extracted word placed, nothing left to fill | Go to step 3 |
| `status: success (written as run_status: completed)` | The contract names its own status field and words; the result carries those | Nothing: `set` and `finalize` keep that field |
| `status: partial` | Contract fields still empty, or some pages unread | Do the lines under `NEXT`; keep the limits in your answer |
| `QUESTIONS in task.md: N` | task.md asks N questions; each is printed with what it names | Fill `/app/work/answers.json`, then the `set` line under `NEXT` |
| `NEEDS YOU (N): ...` | Contract fields the parser cannot know | Fill each with `set` |
| `status: failed` | Nothing of the PDF could be read; the reason stands in the next line | `run` has finalized the result already (`FINAL OK`, status failed): that is the honest result. Each question of task.md is answered "cannot be determined" with the reason. Fill nothing from memory; go to step 4 |
| `status: failed` with `encrypted` | The PDF needs a password, and none that opens it stands in task.md, in case.json or in a text file of the case folder | Only if the task gives a password in another way: `pt.py run --password VALUE`, then `pt.py finalize`. Otherwise nothing: the result is final |
| `the PDF is encrypted; it opened with the password that FILE states` | A note in the case folder gave the password | Nothing |
| `no PDF was found` | The case names no readable PDF | `ls -R /input`, then `pt.py run --pdf PATH` |
| `OCR N pages` | Pages had no usable text layer and were read by OCR | Treat the words under `quality.ocr.lowest` as uncertain and say so |
| `garbled_text_layer` | The font encoding is broken and OCR was not possible | The text of those pages is not reliable: report it, do not repair it by guessing |
| `  ! code (page, id): ...` | A warning of the parse, with the page and id it concerns | Check that place when the task rests on it; keep it in your answer |
| `  i code (ids): ...` | A note of the parse: formulas written on one line, glyphs without Unicode, and the like | Nothing, unless the task is about that part |
| `table_issue`, `table_low_confidence` | A table's grid needed assumptions | `pt.py table tN --format cells`: check that each value stands under its head; if you can view images, compare with `/app/output/pages/page-00N.png` |
| `self-checks: ... not found` | A number is missing in the series of sections, subsections, equations, figures, tables or references | `pt.py find` for it; keep it under uncertainty if it stays missing |
| `ids are not printed numbers: t7 is Table 6 ...` | A table or figure without a caption shifts the ids after it | Name tables and figures by their printed label in quotes |
| `matched by similar name, confirm` | A contract field was filled by name similarity | Check it is what task.md means; replace it with `set` if not |
| `general names, filled with ...` | `summary`, `method`, `result` and similar names were filled from the parse | Replace the value with `set` when task.md asks for something else under that name |
| `filled but empty` | The parse found nothing for a field, for example no tables | `pt.py show footnotes` (or the kind in question) says what the parse takes for one; an empty list is right when the paper has none |
| `also written: full_text` | The contract names no field for the text; the whole text in reading order was added under this name | Nothing |
| `FILES TO WRITE` | case.json names output files that are not in `/app/output` yet | Copy or build them from `document.md`, `evidence_index.md` and `tables/` |
| `TO MEND: ...` after `set` | An answer is empty, has no evidence, or holds an id that matches nothing or words that its block does not hold | Mend the file, run the same `set` again |
| `NOTE: answer N gives ...` after `set` | A number of the answer stands nowhere in the paper: a slip of the hand, or your own count | A slip: correct it and run the same `set` again. Your own count: leave it; `finalize` passes and records the note under uncertainty |
| `NOT FINAL` | Something the contract or the task asks for is missing | Do what it lists, run `finalize` again; what is only weak passes at the second `finalize` and is recorded as a limit |
| `weaker tool: poppler ...` or `pypdf ...` | The machine has no PyMuPDF and no pdfminer: formulas stay in row order, or there are no boxes at all | Run the `pip install` line the report prints, once, then `pt.py run` again; if the install fails, go on and keep the limit in your answer |
| `located_by_page` | Only pypdf was available: text order without boxes | Evidence is by page; say so |

## Paths

The skill folder is the folder that holds this file. The evaluator installs it at
`/skills/weekly-skill`; if that path is missing, use the folder shown under skill resources in
its place. The case is read from `/input`, work files go to `/app/work` and results to
`/app/output`. When a case names other folders, give them to every command: `--input DIR` (for
`run`), `--output DIR` and `--work DIR`. If the report says `no PDF was found`, give the file
with `--pdf PATH`.

## What is written

| File in `/app/output` | Content |
| --- | --- |
| `result.json` | The case result: `case_id`, the contract fields, `document` (the whole parse, when the contract names no structural field) or `full_text` (when it names structures and no field for the text), `status`, `status_reason`, `summary`, `sources`, `evidence`, `uncertainty`, `change_log`, `quality`, `handover`, `artifacts`, `tool`, `contract_report`, and `finalized` once `finalize` has run |
| `document.json` | The full parse: `metadata` (title, authors with the affiliation and e-mail address of each, abstract, keywords), `blocks` in reading order (id, page, bbox, role, text, basis), `sections`, `tables`, `figures`, `equations` (number, text), `algorithms` (caption, steps), `footnotes`, `references`, `furniture`, `margin_text`, `pages`, `quality` |
| `document.md` | The text in reading order as Markdown, a locator after every block |
| `evidence_index.md` | One line per block: id, page, box, role, basis |
| `tables/tN.md`, `.html`, `.csv` | Each table; the HTML keeps merged cells |
| `pages/page-00N.png` | Page pictures with every block outlined and labelled: `b12 table` on `page-008.png` is block `p8-b12` |
| `run_log.txt` | Tools found on the machine and the steps of the run |

`/app/work/answers.json` is the file to fill when task.md asks questions. Locators: `page` is
the 1-based PDF page; `bbox` is `[x0, y0, x1, y1]` in PDF points with the origin at the top
left. Papers of 9 to 25 pages took 3 to 8 seconds to parse on the author's machine, page
pictures included; a scanned page adds a few seconds for OCR.

## More

Read these only when you need them; the steps above are enough for a case.

- `references/troubleshooting.md`: every report line and uncertainty code, and what to do.
- `references/output-schema.md`: every field of `result.json` and `document.json`.
- `references/method.md`: how reading order, tables, formulas and roles are decided, and what is new.
- `references/benchmark.md`: the measured comparison with plain text extraction, and the trial with a weak model.
- `examples/minimal/`: a small case, the commands and an example output, marked as an example.
- `README.md`: usage, method, limits and maintenance, in Chinese.
- `pt.py doctor` lists the PDF tools of the machine. `pt.py selftest` parses a generated
  two-column sample and checks 17 facts. `pt.py benchmark` compares PaperTrace with plain text
  extraction on layouts with a known reading order. `pt.py example DIR` writes the example case.
