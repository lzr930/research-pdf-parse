# Reproduction run log

`python src/reproduce.py` on the machine that built this pack. Identical to a plain `.log`, kept as `.md` because `outputs/**` is validated as Skill resources and `.log` is not an accepted extension.

```text
[   0.00s] research-pdf-parse :: reproduction
[   0.00s] started      2026-12-11T06:00:47+00:00
[   0.17s] python       3.13.14 on Windows-11-10.0.26300-SP0
[   0.17s] repo root    C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission

[   0.17s] == 1. backend doctor
[   0.17s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py --doctor
[   1.41s]   | {
[   1.41s]   |   "python": "3.13.14",
[   1.41s]   |   "pymupdf": "2.2",
[   1.41s]   |   "pdfplumber": true,
[   1.41s]   |   "pypdf": false,
[   1.41s]   |   "pillow": true,
[   1.41s]   |   "numpy": true,
[   1.41s]   |   "ocr": {
[   1.41s]   |     "pytesseract": false,
[   1.41s]   |     "rapidocr_onnxruntime": false,
[   1.41s]   |     "easyocr": false
[   1.41s]   |   },
[   1.41s]   |   "tables": "pymupdf.find_tables"
[   1.41s]   | }
[   1.41s]   | 
[   1.41s]   | NOTE: no OCR engine found. Scanned pages will be reported as unread (status=partial), never guessed. Options: pip install pytesseract + tesseract binary.
[   1.41s]   -> exit 0

[   1.41s] == 2. author the synthetic corpus
[   1.41s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe bench/make_cases.py
[   2.44s]   | {
[   2.44s]   |   "ok": true,
[   2.44s]   |   "dir": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\bench\\cases",
[   2.44s]   |   "files": [
[   2.44s]   |     "equations.pdf",
[   2.44s]   |     "expected.json",
[   2.44s]   |     "scanned.pdf",
[   2.44s]   |     "sections_refs.pdf",
[   2.44s]   |     "table_merged.pdf",
[   2.44s]   |     "two_column.pdf"
[   2.44s]   |   ]
[   2.44s]   | }
[   2.44s]   -> exit 0

[   2.44s] == 3. parse every case
[   2.44s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\bench\cases\two_column.pdf --out C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\two_column
[   4.60s]   | {
[   4.60s]   |   "status": "success",
[   4.60s]   |   "pages": 2,
[   4.60s]   |   "blocks": 21,
[   4.60s]   |   "chars": 2417,
[   4.60s]   |   "tables": 0,
[   4.60s]   |   "figures": 0,
[   4.60s]   |   "sections": 4,
[   4.60s]   |   "references": 0,
[   4.60s]   |   "warnings": 1,
[   4.60s]   |   "out": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\two_column"
[   4.60s]   | }
[   4.60s]   -> exit 0
[   4.61s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\bench\cases\table_merged.pdf --out C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\table_merged
[   6.83s]   | {
[   6.83s]   |   "status": "success",
[   6.83s]   |   "pages": 1,
[   6.83s]   |   "blocks": 2,
[   6.83s]   |   "chars": 199,
[   6.83s]   |   "tables": 1,
[   6.83s]   |   "figures": 0,
[   6.83s]   |   "sections": 0,
[   6.83s]   |   "references": 0,
[   6.83s]   |   "warnings": 1,
[   6.83s]   |   "out": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\table_merged"
[   6.83s]   | }
[   6.83s]   -> exit 0
[   6.84s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\bench\cases\equations.pdf --out C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\equations
[   9.05s]   | {
[   9.05s]   |   "status": "success",
[   9.05s]   |   "pages": 1,
[   9.05s]   |   "blocks": 7,
[   9.05s]   |   "chars": 447,
[   9.05s]   |   "tables": 0,
[   9.05s]   |   "figures": 0,
[   9.05s]   |   "sections": 1,
[   9.05s]   |   "references": 0,
[   9.05s]   |   "warnings": 0,
[   9.05s]   |   "out": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\equations"
[   9.05s]   | }
[   9.05s]   -> exit 0
[   9.05s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\bench\cases\sections_refs.pdf --out C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\sections_refs
[  11.24s]   | {
[  11.24s]   |   "status": "success",
[  11.24s]   |   "pages": 1,
[  11.24s]   |   "blocks": 18,
[  11.24s]   |   "chars": 1486,
[  11.24s]   |   "tables": 0,
[  11.24s]   |   "figures": 0,
[  11.24s]   |   "sections": 6,
[  11.24s]   |   "references": 4,
[  11.24s]   |   "warnings": 0,
[  11.24s]   |   "out": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\sections_refs"
[  11.24s]   | }
[  11.24s]   -> exit 0
[  11.24s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/pdfparse.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\bench\cases\scanned.pdf --out C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\scanned
[  13.47s]   | {
[  13.47s]   |   "status": "failed",
[  13.47s]   |   "pages": 1,
[  13.47s]   |   "blocks": 0,
[  13.47s]   |   "chars": 0,
[  13.47s]   |   "tables": 0,
[  13.47s]   |   "figures": 1,
[  13.47s]   |   "sections": 0,
[  13.47s]   |   "references": 0,
[  13.47s]   |   "warnings": 1,
[  13.47s]   |   "out": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\scanned"
[  13.47s]   | }
[  13.47s]   -> exit 2

[  13.47s] == 4. self check against the output contract
[  13.47s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe scripts/selfcheck.py C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\two_column\result.json C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\table_merged\result.json C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\equations\result.json C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\sections_refs\result.json C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results\scanned\result.json
[  13.93s]   | {
[  13.93s]   |   "file": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\two_column\\result.json",
[  13.93s]   |   "file_status": "success",
[  13.93s]   |   "passed": 29,
[  13.93s]   |   "failed": [],
[  13.93s]   |   "warnings": [],
[  13.93s]   |   "ok": true
[  13.93s]   | }
[  13.93s]   | {
[  13.93s]   |   "file": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\table_merged\\result.json",
[  13.93s]   |   "file_status": "success",
[  13.93s]   |   "passed": 27,
[  13.93s]   |   "failed": [],
[  13.93s]   |   "warnings": [],
[  13.93s]   |   "ok": true
[  13.93s]   | }
[  13.93s]   | {
[  13.93s]   |   "file": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\equations\\result.json",
[  13.93s]   |   "file_status": "success",
[  13.93s]   |   "passed": 26,
[  13.93s]   |   "failed": [],
[  13.93s]   |   "warnings": [],
[  13.93s]   |   "ok": true
[  13.93s]   | }
[  13.93s]   | {
[  13.93s]   |   "file": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\sections_refs\\result.json",
[  13.93s]   |   "file_status": "success",
[  13.93s]   |   "passed": 31,
[  13.93s]   |   "failed": [],
[  13.93s]   |   "warnings": [],
[  13.93s]   |   "ok": true
[  13.93s]   | }
[  13.93s]   | {
[  13.93s]   |   "file": "C:\\Users\\lizongrui\\WorkBuddy\\2026-12-11-12-41-40\\product-arena-08-3027d350\\submission\\results\\scanned\\result.json",
[  13.93s]   |   "file_status": "failed",
[  13.93s]   |   "passed": 25,
[  13.93s]   |   "failed": [],
[  13.93s]   |   "warnings": [],
[  13.93s]   |   "ok": true
[  13.93s]   | }
[  13.93s]   -> exit 0

[  13.93s] == 5. compare against the naive baseline
[  13.93s] $ C:\Users\lizongrui\.workbuddy\binaries\python\versions\3.13.12\python.exe bench/evaluate.py --cases bench/cases --runs C:\Users\lizongrui\WorkBuddy\2026-12-11-12-41-40\product-arena-08-3027d350\submission\results --out bench/report
[  14.74s]   | # Measured result (synthetic corpus)
[  14.74s]   | 
[  14.74s]   | Ground truth is authored, not judged. Baseline is the agent's default move:
[  14.74s]   | `page.get_text("text")` straight out of PyMuPDF.
[  14.74s]   | 
[  14.74s]   | ## Reading order (two-column page, 10 marked paragraphs)
[  14.74s]   | 
[  14.74s]   | | extractor | inversions | adjacency errors | exact order | running-head leak |
[  14.74s]   | |---|---|---|---|---|
[  14.74s]   | | baseline `get_text` (stream order) | 4 | 5 | 0/1 | 1/1 |
[  14.74s]   | | baseline `get_text(sort=True)` | 4 | 5 | 0/1 | 1/1 |
[  14.74s]   | | this skill | 0 | 0 | 1/1 | 0/1 |
[  14.74s]   | 
[  14.74s]   | ## Table structure
[  14.74s]   | 
[  14.74s]   | | case | cell accuracy | structured rows |
[  14.74s]   | |---|---|---|
[  14.74s]   | | table-merged-header | 100.0% | True |
[  14.74s]   | 
[  14.74s]   | ## Equations
[  14.74s]   | 
[  14.74s]   | | case | skill: formula+label together | baseline: same | baseline: formula text visible anywhere |
[  14.74s]   | |---|---|---|---|
[  14.74s]   | | equations-greek | 3/3 | 0/3 | 3/3 |
[  14.74s]   | 
[  14.74s]   | ## Section hierarchy, bibliography, footnotes
[  14.74s]   | 
[  14.74s]   | | case | sections found/expected | levels match | refs found/expected | footnotes |
[  14.74s]   | |---|---|---|---|---|
[  14.74s]   | | single-column-structure | 6/6 | True | 4/4 | 1/1 |
[  14.74s]   | 
[  14.74s]   | ## Image-only page
[  14.74s]   | 
[  14.74s]   | The correct behaviour is to report the page as unread, not to invent text.
[  14.74s]   | 
[  14.74s]   | - status `failed`, characters `0`, uncertainty `no-text-layer`
[  14.74s]   | 
[  14.74s]   -> exit 0

[  14.74s] == 6. characterization
[  14.74s] wrote characterization.json  (7 deviations, 5 failure modes)
[  14.74s] wall time    14.7s
[  14.74s] selfcheck    PASS
[  14.74s] done
```
