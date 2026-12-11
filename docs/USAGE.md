# Usage

## Prerequisites

| requirement | version | install |
|---|---|---|
| Python | ≥ 3.9 | – |
| PyMuPDF | ≥ 1.24 | `pip install pymupdf` |
| pdfplumber | optional | `pip install pdfplumber` (table fallback) |
| tesseract binary + pytesseract | optional | `apt-get install tesseract-ocr && pip install pytesseract` |

Check before anything else:

```bash
python scripts/pdfparse.py --doctor
```

It prints a JSON capability report and exits non-zero if PyMuPDF is missing. When no OCR
engine is present it says so explicitly — image-only pages will then be reported as unread
rather than guessed at. That is the intended behaviour, not a failure to fix.

## Parse one document

```bash
python scripts/pdfparse.py /path/to/paper.pdf --out /app/work/parse
```

Options:

| flag | default | meaning |
|---|---|---|
| `--out DIR` | `./parse_out` | where `result.json`, `text.md`, `sections.json`, `tables/` go |
| `--case-json FILE` | – | copy `case_id` (and `id`) from the harness case into the result |
| `--dpi N` | 300 | render resolution for the OCR path |
| `--quiet` | off | suppress the one-line summary on stdout |
| `--doctor` | – | print capabilities and exit |

Exit codes: `0` success or partial · `2` nothing readable · `3` bad input path · `4` no
backend.

## Read the result in the right order

1. `status` and `status_reason` — is this document fully read?
2. `qc.checks` — do the internal consistency checks pass?
3. `document.columns_per_page` — was the two-column model applied where it should be?
4. `structure` — title, sections, references: this is your map.
5. `blocks` — the text, in reading order, each with a page and a bbox.
6. `uncertainty` — what is missing, and why.

Do not start at `plain_text`. It is the convenience view, not the record.

## Answer a question with evidence

```python
import json
d = json.load(open('/app/work/parse/result.json'))

def find(q):
    return [b for b in d['blocks'] if q.lower() in b['text'].lower()]

hits = find('activation energy')
for b in hits:
    print(b['id'], f"p{b['page']}", b['text'][:200])

# answer: "The apparent activation energy is 62 kJ/mol [p2-b5]."
```

Cite `[p<page>-b<index>]`. If the claim spans two blocks, they must be adjacent in `order`
and in the same `column`; otherwise you are joining two unrelated paragraphs.

## Use it inside a harness run

```bash
python scripts/pdfparse.py "$PDF" --out /app/work/parse --case-json /input/case.json
python scripts/selfcheck.py /app/work/parse/result.json
# then write /app/output/result.json per rules/answer_contract.md
```

`--case-json` matters: the harness scores on `case_id` surviving into the output.

## Reproduce the benchmark

```bash
python src/reproduce.py          # 5 synthetic cases, ~13 s
python bench/evaluate.py         # prints the comparison table
```

`src/reproduce.py` regenerates the corpus, parses every case, runs `selfcheck.py`, runs the
baseline comparison, writes `characterization.json` and appends everything to
`execution/run_log.md`.

## Troubleshooting

| symptom | cause | fix |
|---|---|---|
| `no PDF backend` | PyMuPDF missing | `pip install pymupdf` |
| everything `status: partial`, `no-text-layer` | scanned PDF and no OCR engine | install tesseract, or accept the honest unread report |
| text looks interleaved | three-column layout, or a gutter narrower than 1.3 line heights | check `document.columns_per_page`; if it says 1, the layout is outside the envelope |
| one block per line | document has no paragraph gaps and no indents | use `text.md` line-by-line; do not claim paragraph structure |
| `\u00ad` inside words | the font's ToUnicode maps the hyphen to a soft hyphen | keep it; see `docs/LIMITS.md` |
| `tables: 0` on a visible table | borderless or image table | quote cells from body blocks, state that structure was not recovered |
