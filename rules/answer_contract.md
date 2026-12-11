# Answer contract

The harness installs this skill, hands the agent `/input/case.json` plus the task text, and
scores `/app/output/result.json`. That file must contain **`case_id` and every field the
case's own `output_contract` names**. This document is the shape I hand in, and the recipe
for merging the contract's fields into it.

## Two layers, kept apart

```
layer 1  evidence   /app/work/parse/result.json     what the file says  (never edited)
layer 2  answer     /app/output/result.json         what I concluded    (cites layer 1)
```

Do not overwrite layer 1. If a later step disagrees with it, the disagreement belongs in
layer 2 as an uncertainty entry, because layer 1 is the only thing that can be re-checked.

## Layer 2 shape

```jsonc
{
  "case_id": "case-3",                       // required, copied through unchanged
  "skill": {"name": "research-pdf-parse", "version": "1.2.0",
            "input_sha256": "…", "pages": 12},

  // ---- whatever the case's output_contract asks for, verbatim ----
  "answer": "…",                              // prose answer, each claim cited
  "fields": {"activation_energy_kJ_mol": 62}, // structured extractions
  "translation": null,                        // null when not asked for

  // ---- evidence for each answer field ----
  "citations": [
    {"claim": "apparent activation energy is 62 kJ/mol",
     "blocks": ["p2-b5"], "page": 2,
     "quote": "The apparent activation energy is 62 kJ per mole with a confidence …"}
  ],

  // ---- honesty ----
  "status": "success",                        // success | partial | failed | refused
  "status_reason": "all 12 pages read; no OCR needed",
  "uncertainty": [
    {"page": 7, "code": "table-unstructured",
     "detail": "Table 3 is borderless; its cells were quoted from body blocks instead",
     "severity": "medium"}
  ],
  "provenance": {
    "method": "research-pdf-parse 1.2.0 (band split + column-major order)",
    "extracted_at": "2026-12-11T05:12:44Z",
    "parser_record": "work/parse/result.json"
  }
}
```

## Rules

1. `case_id` must be the one from `case.json`. A result that loses it cannot be scored.
2. Every `citations[].blocks` id must exist in layer 1. A citation to a block that does not
   exist is worse than no citation: it looks checkable and is not.
3. `quote` must be a **substring of that block's `text`**, not a paraphrase. Verify it with
   `assert quote in block_text`.
4. A contract field you cannot fill → `null` + an `uncertainty` entry. Never `""`, never a
   plausible guess.
5. `status: "partial"` requires a non-empty `uncertainty`. `status: "failed"` requires a
   `status_reason` explaining what could not be opened or read.
6. Do not put keys, tokens or credentials in any submitted file.

## Minimal writer

```python
import json, pathlib

parse = json.loads(pathlib.Path('/app/work/parse/result.json').read_text())
by_id = {b['id']: b for b in parse['blocks']}
case  = json.loads(pathlib.Path('/input/case.json').read_text())

def cite(block_id):
    assert block_id in by_id, f"unknown block {block_id}"
    return {"blocks": [block_id], "page": by_id[block_id]['page'],
            "quote": by_id[block_id]['text'][:240]}

out = {
    "case_id": case.get("case_id") or case.get("id"),
    "skill": {"name": "research-pdf-parse", "version": parse["generator"]["version"],
              "input_sha256": parse["input"]["sha256"],
              "pages": parse["document"]["page_count"]},
    "answer": "...",                       # fill from the contract
    "citations": [cite("p2-b5")],
    "status": parse["status"],
    "status_reason": parse["status_reason"],
    "uncertainty": parse["uncertainty"],
    "provenance": {"method": parse["provenance"]["method"],
                   "parser_record": "work/parse/result.json"},
}
pathlib.Path('/app/output').mkdir(parents=True, exist_ok=True)
pathlib.Path('/app/output/result.json').write_text(
    json.dumps(out, ensure_ascii=False, indent=2))
```

Then run `python scripts/selfcheck.py /app/work/parse/result.json` — it checks layer 1, and
it fails loudly if the evidence base itself is inconsistent.

## Worked example

`examples/case.json` and `examples/result.json` are a real pair produced from
`bench/cases/two_column.pdf` by this pipeline. They are an **illustration of the interface**,
not a formal case result, and `examples/README.md` says so as well.
