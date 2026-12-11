# Benchmark: what was measured, and how to re-measure it

## Why this benchmark exists

The scored question is whether loading this skill improves the reading an agent does. That
claim is only worth anything if it comes with a comparison. The platform runs its own three
fixed cases; I cannot see them, so I built a corpus whose failure modes are known exactly
and whose ground truth I authored. Everything below is reproducible in about thirteen
seconds:

```bash
python src/reproduce.py     # regenerates corpus, parses, self-checks, compares
python bench/evaluate.py    # prints the table again from the saved runs
```

Raw numbers: `bench/report/benchmark.json`. The corpus generator is `bench/make_cases.py`
(text only, no checked-in binaries — the PDFs are built at run time).

## The baseline

"Without the skill" has to mean something concrete. Here it is the single most common
move an agent makes when handed a PDF:

```python
doc = pymupdf.open(pdf)
text = "\n".join(page.get_text("text") for page in doc)
```

Two variants are reported: `raw` (content-stream order) and `sort=True` ("just sort the
blocks by y"). Both are reported because both are what people actually do, and reporting
only the weaker one would be a rigged comparison.

## Result

| dimension | baseline `get_text` | baseline `get_text(sort=True)` | this skill |
|---|---|---|---|
| two-column reading order, inversions (lower is better) | 4 | 4 | **0** |
| adjacency errors: sentences glued across a column break | 5 | 5 | **0** |
| exact paragraph order recovered | 0 of 1 pages | 0 of 1 pages | **1 of 1** |
| running head leaked into the body | yes | yes | **no** |
| table cell grid, merged two-level header | strings present, no grid at all | same | **100% of 30 cells, `header_rows: 2`** |
| equations: formula and its number on one unit | 0 of 3 (formula text is visible 3 of 3, but the number is always on its own line) | 0 of 3 | **3 of 3** |
| section tree | 0 sections (no structure at all) | 0 | **6 of 6, levels match element by element** |
| bibliography entries | 0 (one undifferentiated blob) | 0 | **4 of 4, with year** |
| footnote objects | 0 | 0 | **1 of 1** |
| image-only page | 0 characters (nothing, silently) | 0 | **0 characters + explicit `no-text-layer` entry** |

The interleaved baseline is the important row. It is not a formatting annoyance: it is
`…the catalyst was | S02 The shift is reproducible… | measured after each cycle…`, i.e. a
sentence that does not exist in the paper, quoted with full confidence.

On the image-only page both sides emit zero characters. The difference is that the
baseline says nothing about it, so the agent answers from an empty string; this skill puts
the page in `uncertainty[]` with severity `high`, so the agent reports the gap.

## How each metric is computed

- **inversions** — Kendall-style count of inverted pairs in the recovered order of the
  paragraph markers `S01…S10` relative to the authored order. 0 = perfect.
- **adjacency errors** — adjacent marker pairs in the recovered stream that are not
  adjacent paragraphs in the truth. This catches gluing without punishing a missing item.
- **exact order** — the recovered marker sequence equals the truth sequence.
- **running-head leak** — the running head string appears anywhere in the recovered body.
- **cell accuracy** — cell-by-cell string match on the 6×5 grid, after collapsing glyph
  variants (soft hyphen ≡ hyphen-minus, U+A78F ≡ U+00B7). Normalisation happens **only in
  the comparison**; the parser itself never rewrites a character.
- **sections** — titles compared in order, levels compared element by element.
- **references** — count of entries after the `References` heading, plus the year parsed
  from each.


## Real-world sanity check (not scored)

The synthetic corpus controls the ground truth; two real papers check that none of that
was wishful thinking. Neither is a benchmark — there is no ground truth for an arbitrary
paper — so this is a **structural report a human can audit**, not a score.

| paper | `arXiv:1512.03385v1` (ResNet, CVPR) | `arXiv:1706.03762v7` (Transformer, NeurIPS) |
|---|---|---|
| sha256 (16) | `1e0651b6810ecba3` | `bdfaa68d8984f0dc` |
| status | success, 12 pages | success, 15 pages |
| two-column pages detected | 10 of 12 | 0 of 15 (the paper is single column throughout — correct for NeurIPS) |
| title | Deep Residual Learning for Image Recognition | Attention Is All You Need |
| authors | Kaiming He, Xiangyu Zhang, Shaoqing Ren, Jian Sun | all 8, with the `∗`/`†` markers kept |
| sections / level jumps | 19 / one jump (1→3) | 25 / none |
| references | 50 | 40 |
| tables / figures / captions | 13 / 4 / 27 | 4 / 6 / 10 |
| equations | 2 numbered | 2 numbered (the multi-line eq. 1 is not attributed — see limits) |
| qc checks | all 5 pass | all 5 pass |

Five things this check caught that the synthetic corpus did not:

1. **The title was the arXiv margin stamp.** `arXiv:1512.03385v1 [cs.CV] 10 Dec 2015` is
   large, at the top, and left of the text block. It is now excluded by a stamp test plus a
   margin-position test.
2. **Every line that contained an inline formula looked bold.** A single glyph set in
   CMBX set the "any span is bold" flag, which then defeated paragraph merging. Bold is
   now a character-weighted majority of the line.
3. **One visual line arrived as two text objects** ("…dimensions). So" / "part. The
   degradation problem…"), which defeated both the paragraph merge and the justification
   test. Same-baseline fragments are now joined before anything else looks at them.
4. **Strict "empty gutter" detection failed on every real page**, because one spanning
   caption or one equation crossing the middle was enough to close the band. The gutter is
   now found by coverage sweep with a 6% crossing tolerance. Without this fix, nine of the
   twelve ResNet pages were read as single column (now ten).
5. **A word-cloud figure was read as two columns.** Transformer pp. 14–15 are a scatter of
   single words inside a diagram — `what`, `Law`, `just this`. A coverage sweep through that
   scatter still finds a sparsest band, so the page was split into a "left column" and a
   "right column" that do not exist, and the reading order jumped left-right-left 258 times.
   The gutter is now only accepted on a page whose fragments are actually near a column
   width (≥8% of them ≥0.30 of the page width); both pages are single column now, and
   `qc.column_switches` on that paper is 0. `column` ids also come from that same gutter
   instead of an unconditional split at `page_width / 2`, so `column_switches` measures the
   reading order and not the geometry.

Reproduce on your own PDF:

```bash
python bench/real_world_check.py path/to/paper.pdf
```

It prints the same fields as the table above, and nothing else: no score, no verdict.

The two papers are **not** in this repository — they are third-party PDFs, and the
submission pack is text-only by rule. The script takes any local path.

## Threats to validity — read this before quoting a number

1. **The corpus is synthetic.** Five cases, authored by me, with ground truth I wrote. It
   demonstrates that the failure modes are handled; it does not prove anything about an
   unseen journal PDF. The platform's three cases are the real test and I do not claim to
   have seen them.
2. **Small n.** One two-column span, one table, one bibliography. Per-metric sample sizes
   are 1. Do not read "100%" as "always".
3. **The baseline is honest but not maximal.** `get_text` is the common default, not the
   best possible naive method. A hand-written XY-cut would beat it; that comparison is not
   made here because the point is the default path, not the ceiling.
4. **Stream order was authored to be adversarial.** The generator emits lines across the
   page (row-major) instead of column-major, which is a real producer behaviour but not the
   only one. A PDF whose stream is already column-major would score the baseline better and
   shrink the measured gain.
5. **No timing claim.** `src/reproduce.py` reports wall time (about 13 s for 5 cases
   including corpus generation), but that is not a controlled efficiency measurement and
   should not be quoted as one. The deterministic claim is about output identity, not speed.
6. **Equation `latex_hint` is not scored.** Only the raw string and its re-attached label
   are checked. A formula that needs real LaTeX structure is out of scope.

## Reproducing on a different machine

```bash
python scripts/pdfparse.py --doctor          # versions land in execution/run.json
python src/reproduce.py
```

`execution/run.json` records the Python version, platform, backend capability report, the
wall-clock window and the SHA-256 (16 hex) of every `result.json`. If a number differs on
your machine, that file is where to look first.
