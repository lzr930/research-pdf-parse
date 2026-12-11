# Examples — interface only

`case.json` and `result.json` here are a **worked illustration of the interface**, produced
by running this pipeline on `bench/cases/two_column.pdf` (a page I authored, not a task
case). They are marked `"example": true` and must not be read as a formal case result.

What they are good for:

- showing the exact JSON the harness should receive (`case_id`, answer fields, citations
  with a verbatim quote, status, uncertainty, provenance);
- showing that the quote in `citations` is a substring of the cited block, which is the
  property that makes the answer checkable;
- showing that `status` / `uncertainty` come straight through from the parser instead of
  being rewritten to look clean.

Run it yourself:

```bash
python bench/make_cases.py
python scripts/pdfparse.py bench/cases/two_column.pdf --out bench/runs/two_column \
       --case-json examples/case.json
python scripts/selfcheck.py bench/runs/two_column/result.json
```

The question in `case.json` is answered in `result.json` with one citation, `[p2-b17]`,
whose block text is quoted in full under `citations[0].quote`.
