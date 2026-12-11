# How it works

Six stages. Each one exists because a simpler version of it failed on a real page.

## 1. Read the page as boxes, not as a string

`page.get_text("dict")` gives blocks → lines → spans, each with a bbox, a font name and a
size. Everything downstream works on **lines**, because a line is the smallest unit whose
left edge and baseline both mean something.

`lines_from_pymupdf()` keeps, per line: text (whitespace-normalised), bbox, size, font,
bold, italic, superscript. Bold and italic are taken from the span flags *and* from the
font name, because one of the two is missing more often than you would like.

## 2. Decide the reading order from geometry

This is the part that decides whether the output is usable.

**First attempt (in the repo's history, and in every naive extractor): recursive XY-cut
on the whole page.** It splits at the widest empty horizontal band, then vertically, and
recurses. On a two-column page where both columns happen to end a paragraph at the same
height, the widest empty band is *horizontal*, so the page is split into strips and each
strip is read left-then-right. The output is interleaved: `…catalyst was | S02 The shift |
measured after each cycle…`. Measured on the corpus in `bench/`, that is 4 inversions and
5 adjacency errors out of 10 paragraphs.

**What replaced it** (`order_page`, `_read_band`):

1. Take only *narrow* lines (width ≤ 62% of the page) and look for a vertical empty band
   in them. A title or an abstract line is wide and would mask the gutter, which is why
   the wide lines are excluded from this search rather than from the result.
2. If no such band exists → single column. Fall back to XY-cut, which is correct there.
3. If it exists, that is the gutter. **Every line that overlaps the gutter is a spanning
   element** (title, abstract banner, a full-width heading, a table crossing both
   columns) and becomes a hard separator.
4. Cut the page into horizontal bands at those separators. Inside each band read the left
   column top-to-bottom, then the right column top-to-bottom — that is how the page is
   actually read, and it is not what an XY-cut produces.
5. Inside a band, a short centred line that lands in the gutter (a folio, a note) does
   **not** disqualify the column model; only substantial straddling lines do. This one
   check was the difference between "works on the corpus" and "falls back to XY-cut on
   every page with a page number at the bottom centre".

`document.columns_per_page` and `qc.column_switches` let a reviewer confirm the model was
applied instead of hoping it was.

## 3. Remove page furniture before it becomes a sentence

A running head is in the top 8.5% of the page and repeats. The rule (`strip_running_heads`):

- a line inside the top/bottom margin band whose **digit-collapsed shape** repeats on at
  least `max(2, 40%)` of the pages is furniture; the shape collapses digits to `#` and
  letters to `a`, so "Vol. 12 (2026)" on page 3 and "Vol. 12 (2026)" on page 9 match;
- a bare folio (`1`, `iv`, `12`) inside the margin band is furniture even on one page.

Both are reported in `running_heads_removed[]` with the page and the reason, so the removal
is auditable rather than invisible. The threshold is 2 pages rather than 3 because a
two-page document is a normal input and a three-page minimum silently kept the header —
that was a bug found by parsing the corpus, not by reading the code.

## 4. Join lines into paragraphs — three signals, in order

`group_blocks()`. The naive version ("same left edge and a small gap") glues every
indented paragraph to the one before it, because an indent moves the left edge by exactly
the amount that rule tolerates. The signals actually used:

| signal | rule | why |
|---|---|---|
| typography | size differs by > 0.4 pt, or bold differs | a heading, a caption, a footnote |
| vertical rhythm | gap > median gap for that (page, column) + max(2 pt, 0.3 × size) | continuation lines repeat the same baseline spacing; a paragraph break does not |
| indent direction | next line starts > 3 pt to the *right* of the previous | that is an indented opening, not a continuation |
| explicit | caption / `N.N` heading / `(n)` equation label at line start | these always start a block |

The indent test is directional on purpose: the **second** line of an indented paragraph
moves *left*, back to the margin, and must not split. A symmetric "same x" test gets this
backwards and produces one block per line.

## 5. Rebuild the objects

- **Equations.** A formula and its number are two text objects on one baseline. A number
  line alone (`(1)`, 4 pt wide) would become its own one-character block. `merge_equation_labels`
  re-attaches it when the baselines match within 0.6 line heights and there is a gap of
  more than 6 pt. The merged line is then classified `equation`; the raw string stays
  authoritative and `latex_hint` is only a hint.
- **Tables.** `page.find_tables()` gives a bbox, a grid and per-cell text. Lines inside a
  table bbox are *removed from the body flow* and reported under `tables[]` instead, with
  an informational note saying how many moved — otherwise every cell is counted twice.
  `header_rows` counts leading rows with no numeric cell, capped at 3.
- **Continued tables.** A table on page *n+1* whose left/right edges and column count
  match the one at the bottom of page *n* is merged, with `parts[]` recording each page.
- **Captions.** `Figure 3.` / `Table 2.` blocks are matched to the nearest object of the
  same kind within 160 pt, above or below, and the direction is recorded (`placement`).
  A caption with no candidate is reported in `caption_issues[]` — it is not paired with a
  guess.
- **Bibliography.** Entries are collected **line by line**, not block by block, and split
  at `[n]` markers even when the marker is in the middle of a line, because a block that
  hits a page limit holds the tail of one entry and the head of the next. The first
  version split on block boundaries and found 1 entry out of 4.
- **Footnotes.** Smaller than body text, in the lower half, **and** opening with a
  footnote marker (`1 `, `†`, `*`). Without the marker test, a bibliography set in smaller
  type is misread as a page of footnotes.

## 6. Say what could not be read

`uncertainty[]` is not decoration. It is written when:

- a page has fewer than 30 characters and no OCR engine is installed (`no-text-layer`,
  severity `high`) — the page is then *absent* from `blocks`, never paraphrased;
- OCR ran (`origin: "ocr:<engine>"`) so downstream knows the text is inferred from pixels;
- a caption has no object, a table extraction raised, a figure detection raised;
- the document is encrypted and the empty password failed (`status: "failed"`, with reason).

`status` is derived from those: any `high`/`medium` warning or less than half the pages
readable → `partial`; no text at all → `failed`; otherwise `success`. An informational
note (lines moved into a table) does **not** downgrade the status — the earlier version
did, and every table page came out `partial` for a non-problem.

## Determinism

No model is called. Same PDF + same library versions → byte-identical `result.json`. The
only run-dependent fields are `generator.run_at` and the input hash. That is deliberate:
a scored "did you read it correctly" task should not depend on sampling temperature.

## Library versions

PyMuPDF ≥ 1.24 (imported as `pymupdf`, falling back to `fitz`), Python ≥ 3.9. `pdfplumber`
and `pytesseract` are optional; `scripts/pdfparse.py --doctor` reports exactly which of
them this interpreter has, and the record embeds that report under `input.backend`.
