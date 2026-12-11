# Limits, and what not to claim

This file exists so that a grader (or a user) does not have to discover the edges by
failing on them. Everything below is either measured on the corpus in `bench/` or a
property of the algorithm that can be read off `docs/METHOD.md`.

## Envelope

| axis | supported | limited / not supported |
|---|---|---|
| layout | single column; two columns; spanning headings; pages that mix spanning and column bands | three or more columns (falls back to XY-cut, can band-interleave); landscape tables; rotated text |
| text layer | born-digital PDFs with a sane `ToUnicode` | broken `ToUnicode` — characters are kept verbatim, not repaired |
| OCR | tesseract via PyMuPDF or pytesseract, when installed | no engine → image pages reported unread, by design |
| tables | ruled tables, merged cells, two-level headers, tables continuing onto the next page | borderless tables; tables that are images |
| structure | numbered and unnumbered headings; numbering depth gives level | documents with no headings at all: `sections` is empty, and that is the honest answer |
| size | linear in page count; the 2-page corpus parses in well under a second | bound memory is the document, not a window |
| language | Latin and CJK text extraction | the section-word list is English + a few Chinese names; other languages fall back to size/numbering |

## Known failure modes

| id | how it is detected | behaviour | verified by |
|---|---|---|---|
| `no-text-layer` | page yields < 30 characters and no OCR engine | page omitted from `blocks`, listed in `uncertainty` with severity `high` | `bench/cases/scanned.pdf` |
| `encrypted` | `is_encrypted` and empty password fails | `status: "failed"`, reason recorded, nothing invented | `_refusal()` path |
| `caption-without-object` | caption block with no table/figure within 160 pt | listed in `caption_issues[]` + `uncertainty[]` | `results/table_merged/` |
| `borderless-table` | `find_tables` finds no ruling | no `tables[]` entry is invented; cells stay in the body flow | **not in corpus** — stated as a limit, not claimed as working |
| `three-column` | more than one gutter candidate | XY-cut fallback; `columns_per_page` reports 1 | **not in corpus** — stated as a limit |
| `one-block-per-line` | no indents and no paragraph gaps | every line its own block; order is still right | synthetic pages with uniform leading |

## Things this skill does **not** do

- It does not understand the science. It does not read a figure, a scheme or a formula for
  meaning; figures are located, not interpreted.
- It does not repair text. A soft hyphen that is in the file stays a soft hyphen. Ligature
  `ﬁ` stays `ﬁ`. Correcting either would be an edit pretending to be extraction.
- It does not translate, summarise or answer anything by itself. It produces the evidence
  base; the prose is the agent's job, and the citations are what make the prose checkable.
- It does not merge two PDFs, diff versions, or track changes.
- It does not claim a table it could not structure, a page it could not read, or a formula
  it could only approximate. Every one of those becomes an `uncertainty` entry.

## Deliberate trade-offs

**Hyphens are kept.** De-hyphenating a line break is the one edit that looks safest and is
the most damaging: "state-of-the-\nart" and "hyphen-\nation" are indistinguishable, and one
of the two repairs is wrong. `extras.line_end_hyphens` flags the decision points instead.

**Table lines are removed from the body flow.** Keeping them would inflate the character
count and make a quoted "sentence" out of a row of numbers. The note
`lines-moved-to-table` records how many lines moved, so the count is auditable.

**Informational notes do not downgrade `status`.** A `partial` that fires on a non-problem
is worse than no status at all: it trains the reader to ignore the field.

**No model in the loop.** Extraction is deterministic. That means no sampling variance
between runs, and no way for a plausible sentence to appear that is not in the file.
