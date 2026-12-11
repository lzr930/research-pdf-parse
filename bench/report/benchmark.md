# Measured result (synthetic corpus)

Ground truth is authored, not judged. Baseline is the agent's default move:
`page.get_text("text")` straight out of PyMuPDF.

## Reading order (two-column page, 10 marked paragraphs)

| extractor | inversions | adjacency errors | exact order | running-head leak |
|---|---|---|---|---|
| baseline `get_text` (stream order) | 4 | 5 | 0/1 | 1/1 |
| baseline `get_text(sort=True)` | 4 | 5 | 0/1 | 1/1 |
| this skill | 0 | 0 | 1/1 | 0/1 |

## Table structure

| case | cell accuracy | structured rows |
|---|---|---|
| table-merged-header | 100.0% | True |

## Equations

| case | skill: formula+label together | baseline: same | baseline: formula text visible anywhere |
|---|---|---|---|
| equations-greek | 3/3 | 0/3 | 3/3 |

## Section hierarchy, bibliography, footnotes

| case | sections found/expected | levels match | refs found/expected | footnotes |
|---|---|---|---|---|
| single-column-structure | 5/6 | False | 4/4 | 1/1 |

## Image-only page

The correct behaviour is to report the page as unread, not to invent text.

- status `failed`, characters `0`, uncertainty `no-text-layer`

