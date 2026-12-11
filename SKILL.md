---
name: research-pdf-parse
description: Layout-aware reading of scientific PDFs for an agent that must answer questions and cite evidence. Use when a task hands you a research paper PDF and asks you to read, translate, extract, summarise or verify something in it, or when you must produce a structured record of a document (sections, tables, equations, captions, references) with page-level provenance. Handles two-column reading order, running heads, merged-cell tables, equation labels, bibliography splitting and image-only pages without inventing text.
version: 1.2.1
entry: scripts/pdfparse.py
---

# research-pdf-parse

A PDF is not a string. It is a set of glyphs at coordinates plus a content stream whose
order often has nothing to do with the order a human reads. An agent that calls
`extract_text()` and answers from the result will confidently quote a sentence that was
never written, because the left and right columns of a journal page came out interleaved.

This skill turns a paper into a **citable structure**: every block keeps its page, its
bounding box and its column, so an answer can point at `p4-b2` instead of at "the paper".
It never fills a gap it cannot read — an unreadable page is reported as unread.

## When to use it

Use it when any of these is true:

- the input is a `.pdf` and the task asks you to read, quote, translate, extract, compare
  or verify something in it;
- the answer will be judged on fidelity to the original ("逐字", "verbatim", "exactly as
  printed", "which page");
- the document is a journal article: two columns, running heads, tables, numbered
  equations, a bibliography;
- you need a machine-readable record of the document rather than prose.

Do **not** use it for: a PDF you only need to count pages on, an image file, a Word/LaTeX
source, or a PDF that is already accompanied by a trustworthy structured text layer.

## The 30-second path

```bash
# 0. what can this machine actually do? (never skip; OCR may be absent)
python scripts/pdfparse.py --doctor

# 1. parse; --case-json copies case_id straight through to the result
python scripts/pdfparse.py /input/paper.pdf \
       --out /app/work/parse \
       --case-json /input/case.json

# 2. read the shape before you read the text
python - <<'PY'
import json
d = json.load(open('/app/work/parse/result.json'))
print(d['status'], d['status_reason'])
print(d['qc'])
print([ (b['id'], b['kind'], b['text'][:60]) for b in d['blocks'][:10] ])
PY

# 3. answer from blocks, cite [p<page>-b<n>], write /app/output/result.json
```

`--out` receives:

| file | what it is |
|---|---|
| `result.json` | the whole record: status, structure, blocks, tables, figures, equations, footnotes, provenance, uncertainty |
| `text.md` | reading-order plain text, one block per line, prefixed with its block id |
| `sections.json` | the section list (level, title, block, page) |
| `tables/<id>.md`, `tables/<id>.csv` | each table as a grid |
| `evidence_map.json` | block id → page → preview, for citation lookup |

## What the record looks like

```jsonc
{
  "contract": "research-pdf-parse/result@1",
  "case_id": "…",                     // copied from case.json when given
  "status": "success",                // success | partial | failed | refused
  "status_reason": "…",
  "document": { "page_count": 12, "body_font_size": 9.5, "columns_per_page": [2,2,1] },
  "structure": {
    "title": "…", "authors": [...], "abstract": {…}, "keywords": [...],
    "sections": [ {"title":"2. Methods","level":1,"block":"p3-b4","page":3} ],
    "references": { "count": 41, "entries": [...] }
  },
  "blocks": [
    {"id":"p4-b2","page":4,"bbox":[56.0,120.4,285.1,180.9],"column":0,"order":1,
     "kind":"body","text":"…","char_count":612}
  ],
  "tables": [ {"id":"p5-t1","page":5,"bbox":[…],"n_rows":9,"n_cols":5,
               "header_rows":2,"rows":[[…]],"captions":[…] } ],
  "figures": [ {"id":"p2-fig1","page":2,"bbox":[…],"kind":"raster-image","captions":[…] } ],
  "equations": [ {"id":"p6-b3","number":"2","raw":"k = A exp(-Ea/RT) (2)","latex_hint":"…"} ],
  "footnotes": [ {"id":"p1-b9","page":1,"text":"…"} ],
  "provenance": { "method": "…", "page_furniture_rule": "…", "table_rule": "…" },
  "uncertainty": [ {"page":7,"code":"no-text-layer","detail":"…","severity":"high"} ],
  "qc": { "blocks": 118, "characters": 41022, "checks":[{"id":"…","pass":true}] },
  "plain_text": "…"
}
```

`kind` is one of `title | authors | abstract | keywords | heading | body | list | caption |
equation | footnote | reference | table`.

## House rules for answering (read these before you write prose)

1. **Cite at block level.** Every sentence that states a fact from the paper ends with
   `[p4-b2]`. Never cite a page number alone, and never cite a block you did not read.
2. **Quote through the block, not through memory.** Copy the string out of
   `result.json`, not out of the rendered page image: the image is what the reader saw,
   the string is what the file says, and when they differ the task usually wants the file.
3. **Order is evidence.** `blocks` is already in reading order (`order`, dense per page).
   If you assemble a quotation from two blocks, they must be adjacent in `order` *and* in
   the same `column`, or you are joining two different paragraphs.
4. **A hyphen at a line end is kept.** `extras.line_end_hyphens` counts them. Do not
   "fix" them silently; if a word matters, say you kept it as printed.
5. **Absence is an answer.** If the fact is not in any block, write that it is not
   reported — do not fill it from background knowledge. `structure.references.count == 0`
   means no bibliography was found, not that the paper has none.
6. **Downgrade honestly.** `status: "partial"` requires a matching entry in
   `uncertainty[]`; say which pages or objects you could not read, and why.

## Handling the awkward cases

| situation | signal | what to do |
|---|---|---|
| scanned page, no text layer | `uncertainty[] code=no-text-layer` | report the page as unread; never paraphrase from the image as if it were text |
| OCR available but poor | `document.origins[] origin="ocr:…"`, blocks may show `confidence` | quote, but mark `origin` in your answer and lower confidence |
| encrypted PDF | `status="failed"`, reason `encrypted PDF` | report it; do not brute force |
| borderless table | no `tables[]` entry for a region you can see in the image | say the table could not be structured; quote its cells from body blocks if they survived |
| caption with no object | `caption_issues[]` | mention the orphan caption instead of pairing it with a guess |
| three columns | `document.columns_per_page` shows `1` but text looks interleaved | trust `qc.checks`, re-read `text.md`, and flag the layout as unhandled |
| characters look wrong | soft hyphens, ligatures, `\u00ad` | keep them; note the encoding issue rather than rewriting the text |

## Writing the harness output

The harness expects `/app/output/result.json` carrying `case_id` and **every field the
case's `output_contract` asks for**. Do this, in this order:

1. start from the parse record (`/app/work/parse/result.json`) — it is the evidence base;
2. add the answer fields the contract names (`answer`, `translation`, `fields`, …) and
   give each one the block ids it rests on;
3. keep `status`, `status_reason`, `uncertainty`, `provenance` — a claim without a source
   is not a result;
4. put any editable text artifact (markdown/HTML/CSV) next to it under `/app/output/`.

If a contract field cannot be filled, write `null` **and** add an `uncertainty` entry that
says why. An empty string is not the same as "not reported".

See `rules/answer_contract.md` for a filled-in shape and `examples/` for a runnable pair.

## Checking your own work

```bash
python scripts/selfcheck.py /app/work/parse/result.json     # contract + provenance
python bench/evaluate.py                                    # only in the source repo
```

`selfcheck.py` fails on: missing top-level fields, duplicate block ids, an empty block, an
unknown `kind`, a non-dense per-page `order`, `qc.blocks` disagreeing with the list, a
`failed` run with no reason, a `partial` run with no uncertainty, and sampled block text
that does not appear in `text.md`. Run it before you believe your own output.

## Limits (stated, not discovered by the grader)

- Two columns are handled well; three or more fall back to XY-cut and can band-interleave.
- Tables need ruling lines. Borderless and image-only tables are not structured.
- OCR quality is the engine's, not this skill's; with no engine installed image pages are
  unread, by design.
- Equations are kept as raw text plus a conservative LaTeX hint. This is not a formula
  parser: it does not claim `E = mc^2` is a well-formed expression tree.
- Broken `ToUnicode` maps are preserved verbatim, not repaired. Repairing them would mean
  changing characters that are really in the file.

Full detail: `docs/METHOD.md` (how it works), `docs/LIMITS.md` (edge cases),
`docs/BENCHMARK.md` (measured numbers and how to reproduce them).
