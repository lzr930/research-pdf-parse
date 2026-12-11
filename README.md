# research-pdf-parse

A skill for agents that have to **read a scientific PDF and cite what they read**.

Two-column journal pages break naive extraction: the content stream is not in reading
order, so `extract_text()` returns the left and right columns interleaved — sentences that
were never written, quoted with full confidence. This skill reads the page geometry
instead of the stream, keeps a page/bbox for every block, and reports what it could not
read instead of filling the gap.

```
status  success
pages   12        blocks 118      characters 41022
tables  3         equations 7     references 41
checks  every-block-has-page-and-bbox ✓  no-running-head-in-body ✓  reading-order-is-monotonic ✓
```

## Measured, not asserted

Same PDF, same machine, one difference — the skill.

| | baseline `get_text()` | this skill |
|---|---|---|
| two-column order inversions | 4 | **0** |
| sentences glued across a column break | 5 | **0** |
| running head leaked into body | yes | **no** |
| table cells as a grid | none | **100% of 30, `header_rows: 2`** |
| equations with their number attached | 0 of 3 | **3 of 3** |
| section tree | none | **6 of 6, levels match** |
| bibliography entries | none | **4 of 4** |
| image-only page | nothing said | **explicit `no-text-layer`, severity high** |

Corpus, metric definitions, and the threats to validity are in `docs/BENCHMARK.md`. The
honest caveat is there too: the corpus is synthetic and small. It shows the failure modes
are handled; it does not prove anything about an unseen paper.

## Quick start

```bash
pip install pymupdf
python scripts/pdfparse.py --doctor                     # what this machine can do
python scripts/pdfparse.py paper.pdf --out parse/      # parse
python scripts/selfcheck.py parse/result.json          # verify the record
```

Then answer from `parse/result.json`, citing block ids `[p4-b2]`. See `SKILL.md` for the
agent-facing rules and `rules/answer_contract.md` for the output the harness expects.

## Layout

```
SKILL.md                 the skill itself: when to use, how to call, how to answer
scripts/pdfparse.py      the parser (single file, no model, deterministic)
scripts/selfcheck.py     contract checker for result.json
bench/make_cases.py      authors the synthetic corpus (text only; PDFs built at run time)
bench/evaluate.py        baseline comparison, writes bench/report/
src/reproduce.py         one command: corpus -> parse -> selfcheck -> compare -> characterization
docs/METHOD.md           how the layout analysis works, and what failed before it did
docs/USAGE.md            step by step, flags, troubleshooting
docs/LIMITS.md           envelope, failure modes, what not to claim
docs/BENCHMARK.md        numbers, metric definitions, threats to validity
rules/answer_contract.md how to merge the case contract into /app/output/result.json
examples/                a worked interface example (marked as an example)
```

## Reproduce everything

```bash
python src/reproduce.py     # ~13 s: corpus, 5 parses, self-check, comparison
```

Writes `execution/run_log.md`, `execution/run.json`, `results/`, `characterization.json`,
`bench/report/benchmark.md`.

## Dependencies

Required: Python ≥ 3.9, PyMuPDF ≥ 1.24 (`pip install pymupdf`).
Optional: `pdfplumber` (table fallback), `tesseract` + `pytesseract` (image-only pages).
Without OCR, image pages are reported unread — by design.

## Licence and provenance

Methods used: recursive XY-cut as a documented fallback; the primary order is a
spanning-element band split with column-major reading, which is the change that removes the
interleaving. No third-party code is vendored; no model is called at parse time.
