#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate the synthetic layout corpus used to measure this skill.

Why synthetic: the evaluation platform owns the three real cases, so we cannot
ship them.  To have *any* measurable evidence we author PDFs whose failure modes
are known exactly, and whose ground truth we control:

  * lines are emitted to the content stream in an order that is NOT the visual
    order (line-by-line across the page).  This is the documented "-layout"
    failure of naive extraction: two columns come out interleaved.  A geometry
    based reader is immune, a stream-order reader is not.
  * running heads and folios are present, so header/footer leakage is measurable.
  * one table has merged cells and a two-level header.
  * one page is image-only, to test the honest-unread path rather than OCR luck.

Output: bench/cases/*.pdf + bench/cases/expected.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pymupdf

W, H = 595.0, 842.0          # A4 portrait, points
MARGIN = 56.0
GUTTER = 24.0
COL_W = (W - 2 * MARGIN - GUTTER) / 2.0
LEFT_X = MARGIN
RIGHT_X = MARGIN + COL_W + GUTTER
BODY = 9.5
LEADING = 12.4


def pick_font() -> tuple[str, str | None, str, str | None]:
    """Regular + bold fonts with Greek coverage so equations keep their symbols."""
    pairs = [
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        ("/Library/Fonts/Arial.ttf", "/Library/Fonts/Arial Bold.ttf"),
    ]
    for reg, bold in pairs:
        if Path(reg).is_file():
            return "F0", reg, "F1", bold if Path(bold).is_file() else None
    return "helv", None, "hebo", None


FONTNAME, FONTFILE, FONTBOLD, FONTBOLDFILE = pick_font()

_INSERTED: dict[int, set[str]] = {}


def _font(page, bold: bool = False):
    """Register the font on this page once; return the font name to draw with."""
    name = FONTBOLD if bold else FONTNAME
    path = FONTBOLDFILE if bold else FONTFILE
    if not path:
        return name
    key = id(page)
    if name not in _INSERTED.setdefault(key, set()):
        try:
            page.insert_font(fontname=name, fontfile=path)
            _INSERTED[key].add(name)
        except Exception:
            return FONTNAME
    return name


def text_w(text: str, size: float, bold: bool = False) -> float:
    try:
        return pymupdf.get_text_length(text, fontname=FONTBOLD if bold else FONTNAME, fontsize=size)
    except Exception:
        return len(text) * size * 0.5


def wrap(text: str, width: float, size: float, bold: bool = False) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for wd in words:
        cand = (cur + " " + wd).strip()
        if text_w(cand, size, bold) <= width or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def draw_line(page, x, y, text, size=BODY, bold=False, name=None):
    page.insert_text((x, y), text, fontname=name or _font(page, bold), fontsize=size,
                     color=(0, 0, 0))


def draw_wrapped(page, x, y, width, text, size=BODY, bold=False, leading=LEADING):
    name = _font(page, bold)
    for ln in wrap(text, width, size, bold):
        draw_line(page, x, y, ln, size, bold, name)
        y += leading
    return y


BODY_PARAS = {
    1: {
        "L": [
            "S01 Surface reconstruction of the catalyst was measured after each "
            "cycle by X-ray photoelectron spectroscopy. The binding energy of the "
            "metal centre shifted by 0.4 eV, which we attribute to oxygen loss.",
            "S02 The shift is reproducible across three independent batches, and "
            "the standard deviation of the fitted peak position stays below "
            "0.05 eV, so the effect is well above instrumental drift.",
        ],
        "R": [
            "S03 Reaction rates were extracted from the differential reactor at "
            "conversion below five percent so that the plug flow assumption holds "
            "over the whole bed length.",
            "S04 Selectivity toward the desired product exceeds ninety percent "
            "for every sample, and no sintering is visible in the electron "
            "micrographs taken after twenty hours on stream.",
        ],
        "L2": [
            "S05 A control sample kept under inert atmosphere shows no shift at "
            "all, which rules out beam damage as the origin of the observation.",
        ],
        "R2": [
            "S06 Turnover frequencies normalised per surface metal atom cluster "
            "within a factor of 1.3, so the active site count is comparable.",
        ],
    },
    2: {
        "L": [
            "S07 Kinetic orders were obtained by varying the partial pressure of "
            "each reactant while holding the others fixed, and fitting the "
            "logarithm of the rate against the logarithm of the pressure.",
            "S08 The apparent activation energy is 62 kJ per mole with a "
            "confidence interval of plus or minus 4 kJ per mole from the "
            "Arrhenius fit over five temperatures.",
        ],
        "R": [
            "S09 Apparent orders of one half in oxygen and zero in the hydrocarbon "
            "indicate that oxygen dissociation is rate limiting on this surface.",
            "S10 This assignment agrees with the isotopic exchange experiment "
            "reported in the supplementary information of our earlier study.",
        ],
    },
}


def _emit_rows(page, rows):
    """Draw pre-positioned rows in list order: row0-L, row0-R, row1-L, ...

    Deliberately not the visual order (column-major).  This reproduces the stream
    order a real producer can emit, which is what makes naive extraction interleave.
    """
    name = _font(page)
    for x, y, txt in rows:
        draw_line(page, x, y, txt, BODY, False, name)


def build_two_column(path: Path) -> dict:
    doc = pymupdf.open()
    truth_order = ["S01", "S02", "S03", "S04", "S05", "S06",
                   "S07", "S08", "S09", "S10"]

    # ---------------- page 1 ----------------
    page = doc.new_page(width=W, height=H)
    _font(page)
    draw_line(page, MARGIN, 40, "Journal of Synthetic Layout Studies, Vol. 12 (2026)", 7.5)
    draw_line(page, W / 2 - 2, 812, "1", 8)

    draw_wrapped(page, MARGIN, 96, W - 2 * MARGIN,
                 "Column-interleaving in Layout Extraction: A Controlled Study", 17, True, 21)
    draw_wrapped(page, MARGIN, 140, W - 2 * MARGIN,
                 "A. Author, B. Author and C. Author", 9, False, 12)
    draw_wrapped(page, MARGIN, 156, W - 2 * MARGIN,
                 "Department of Synthetic Chemistry, Example University, "
                 "1000 Example City, Country", 8.5, False, 11)
    y = draw_wrapped(page, MARGIN, 186, W - 2 * MARGIN, "Abstract", 10, True, 13)
    y = draw_wrapped(page, MARGIN, y + 4, W - 2 * MARGIN,
                     "Two-column journal pages are the most common layout in the physical "
                     "sciences and the most common source of extraction error. When the "
                     "content stream does not follow the visual order, a naive reader "
                     "returns the two columns interleaved, producing sentences that were "
                     "never written. We quantify that failure on a controlled page and "
                     "show that a geometry first reader removes it entirely.", 9, False, 11.8)
    y = draw_wrapped(page, MARGIN, y + 4, W - 2 * MARGIN,
                     "Keywords: layout analysis; reading order; two column; evaluation", 8.5)

    rows, bottom = _column_rows(1, ["S01", "S02"], ["S03", "S04"], y + 30)
    _emit_rows(page, rows)

    head_y = bottom + 34
    draw_wrapped(page, MARGIN, head_y, W - 2 * MARGIN, "2. Experimental Methods", 11, True, 14)
    rows2, bottom2 = _column_rows(1, ["S05"], ["S06"], head_y + 26)
    _emit_rows(page, rows2)

    draw_wrapped(page, MARGIN, bottom2 + 24, W - 2 * MARGIN,
                 "Fig. 1. Artist's impression of the reactor used throughout.", 8)

    # ---------------- page 2 ----------------
    page = doc.new_page(width=W, height=H)
    _font(page)
    draw_line(page, MARGIN, 40, "Journal of Synthetic Layout Studies, Vol. 12 (2026)", 7.5)
    draw_line(page, W / 2 - 2, 812, "2", 8)
    draw_wrapped(page, MARGIN, 90, W - 2 * MARGIN, "3. Results and Discussion", 11, True, 14)
    rows3, bottom3 = _column_rows(2, ["S07", "S08"], ["S09", "S10"], 118)
    _emit_rows(page, rows3)
    acc_y = bottom3 + 40
    draw_wrapped(page, MARGIN, acc_y, W - 2 * MARGIN, "Acknowledgements", 10, True, 13)
    draw_wrapped(page, MARGIN, acc_y + 16, W - 2 * MARGIN,
                 "The authors thank the synthetic layout facility for beam time.", 9)

    doc.set_metadata({"title": "Column-interleaving in Layout Extraction",
                      "author": "A. Author", "producer": "make_cases.py"})
    doc.save(path)
    doc.close()
    return {"file": path.name, "kind": "two-column-interleaved",
            "expected_order": truth_order,
            "running_head": "Journal of Synthetic Layout Studies, Vol. 12 (2026)",
            "expected_title": "Column-interleaving in Layout Extraction: A Controlled Study",
            "sections": ["Abstract", "2. Experimental Methods", "3. Results and Discussion",
                         "Acknowledgements"]}


def _column_rows(pageno: int, left_ids, right_ids, y_start: float, indent: float = 12.0,
                 para_gap: float = 6.0) -> tuple[list[tuple[float, float, str]], float]:
    """Pre-compute absolute positions, one row list per column, aligned by index."""
    cols: dict[str, list[tuple[float, float, str]]] = {"L": [], "R": []}
    bottom = y_start
    for side, ids, x in (("L", left_ids, LEFT_X), ("R", right_ids, RIGHT_X)):
        y = y_start
        for n, sid in enumerate(ids):
            pool = [t for group in BODY_PARAS[pageno].values() for t in group]
            text = next(p for p in pool if p.startswith(sid))
            ind = indent if n else 0.0
            for ln in wrap(text, COL_W - ind, BODY):
                cols[side].append((x + ind, y, ln))
                ind = 0.0
                y += LEADING
            y += para_gap
        bottom = max(bottom, y)
    rows = []
    n = max(len(cols["L"]), len(cols["R"]))
    for i in range(n):
        for side in ("L", "R"):
            if i < len(cols[side]):
                rows.append(cols[side][i])
    rows.sort(key=lambda r: (r[1], 0 if r[0] < W / 2 else 1))   # keep visual sanity
    return rows, bottom


# row 0, col 2 is covered by the merged "Pretreatment" header, so it holds no text
TABLE_ROWS = [
    ["Sample", "Pretreatment", "", "Rate", "Selectivity"],
    ["", "T (K)", "Gas", "mol g-1 s-1", "%"],
    ["S1", "573", "O2", "1.4e-4", "92"],
    ["S2", "573", "O2", "1.3e-4", "91"],
    ["S3", "673", "O2", "2.1e-4", "88"],
    ["S4", "673", "H2", "0.7e-4", "95"],
]
# merge map: (row, col) -> (rowspan, colspan) for the header block
TABLE_MERGES = {(0, 1): (1, 2)}
TABLE_ROW_H = 20.0


def build_table(path: Path) -> dict:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    _font(page)
    draw_line(page, MARGIN, 40, "Journal of Synthetic Layout Studies, Vol. 12 (2026)", 7.5)
    draw_line(page, W / 2 - 12, 812, "3", 8)
    draw_wrapped(page, MARGIN, 96, W - 2 * MARGIN,
                 "Table 1. Rate and selectivity after each pretreatment. "
                 "Values are averages of three runs; merged header cells group the "
                 "two pretreatment conditions.", 8.5, False, 11)

    x0, y0 = MARGIN, 140.0
    n_rows, n_cols = len(TABLE_ROWS), 5
    col_w = [96.0, 70.0, 70.0, 96.0, 88.0]
    col_x = [x0]
    for w in col_w:
        col_x.append(col_x[-1] + w)
    grid_bottom = y0 + n_rows * TABLE_ROW_H

    # merged header: draw the outer box only, so the two sub-columns are separated
    # below it -- merged-cell handling is exactly what we want to test
    for r in range(n_rows + 1):
        page.draw_line((x0, y0 + r * TABLE_ROW_H), (x0 + sum(col_w), y0 + r * TABLE_ROW_H),
                       width=0.7)
    for c in range(n_cols + 1):
        top = y0
        bottom = grid_bottom
        if c == 2:
            top = y0 + TABLE_ROW_H        # the merged header spans cols 1-2
        page.draw_line((col_x[c], top), (col_x[c], bottom), width=0.7)

    for r, row in enumerate(TABLE_ROWS):
        for c, cell in enumerate(row):
            if not cell:
                continue
            if (r, c) == (0, 2):          # merged header: text lives in the left cell
                continue
            if (r, c) == (0, 1):
                page.insert_text((col_x[1] + 3, y0 + r * TABLE_ROW_H + 13), cell,
                                 fontname=_font(page), fontsize=7.5)
                continue
            page.insert_text((col_x[c] + 3, y0 + r * TABLE_ROW_H + 13), cell,
                             fontname=_font(page), fontsize=7.5)
    doc.save(path)
    doc.close()
    return {"file": path.name, "kind": "table-merged-header",
            "expected_table_rows": TABLE_ROWS,
            "expected_merges": [{"row": 0, "col": 1, "colspan": 2}],
            "expected_header_rows": 2,
            "expected_caption_prefix": "Table 1."}


EQUATIONS = [
    ("E = m c^2", "(1)"),
    ("\u03b1 + \u03b2 = \u03b3  \u00b7  \u0394H", "(2)"),
    ("k = A exp(-Ea / R T)   \u2264  k max", "(3)"),
]


def build_equation(path: Path) -> dict:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    _font(page)
    draw_line(page, MARGIN, 40, "Journal of Synthetic Layout Studies, Vol. 12 (2026)", 7.5)
    draw_line(page, W / 2 - 12, 812, "4", 8)
    draw_wrapped(page, MARGIN, 96, W - 2 * MARGIN, "4. Kinetic Model", 11, True, 14)
    y = draw_wrapped(page, MARGIN, 118, W - 2 * MARGIN,
                     "The rate law follows from the equilibrium assumption. Writing the "
                     "mass balance for the surface intermediate gives the expressions "
                     "below, where the symbols keep their usual meaning.", 9.5, False, 12.4)
    y += 16
    for body, num in EQUATIONS:
        wdt = text_w(body, 11)
        page.insert_text((W / 2 - wdt / 2, y), body, fontname=_font(page), fontsize=11)
        page.insert_text((W - MARGIN - 26, y), num, fontname=_font(page), fontsize=9)
        y += 34
    draw_wrapped(page, MARGIN, y + 10, W - 2 * MARGIN,
                 "Equation (2) is the only one that carries an entropy term; the others "
                 "are isothermal and therefore depend on temperature through k alone.", 9.5)
    doc.save(path)
    doc.close()
    return {"file": path.name, "kind": "equations-greek",
            "expected_equations": [{"body": b, "number": n.strip("()")} for b, n in EQUATIONS]}


SECTION_PLAN = [
    (1, "1. Introduction", 12.0),
    (2, "1.1 Background", 10.5),
    (2, "1.2 Scope of this work", 10.5),
    (1, "2. Methods", 12.0),
    (2, "2.1 Apparatus", 10.5),
]

PARA = {
    "1. Introduction": "Reading order is not a property of the text stream; it is a "
                       "property of the page. A reader that ignores the page has to "
                       "guess, and a guess that is wrong cannot be detected downstream.",
    "1.1 Background": "Earlier work on layout analysis used the XY-cut recursion, which "
                      "fails when two columns share a paragraph boundary, exactly the "
                      "case a journal produces on almost every page.",
    "1.2 Scope of this work": "We restrict ourselves to born-digital journal pages with "
                              "a text layer, and report image-only pages as unread rather "
                              "than guessing at their content.",
    "2. Methods": "Each page is segmented at spanning elements, then read column by "
                  "column inside each band, and every block keeps its page and bbox.",
    "2.1 Apparatus": "All measurements were made with the tool versions recorded in the "
                     "run log, so a second run can reproduce the numbers.",
}

REFERENCES = [
    "[1] A. Author, B. Author, Layout aware extraction of journal articles, "
    "Journal of Synthetic Layout Studies 11 (2025) 1-14.",
    "[2] C. Author, Reading order recovery with recursive XY-cut, "
    "Proceedings of the Layout Workshop (2024) 33-41.",
    "[3] D. Author, E. Author, Tables that cross a page break, "
    "Journal of Synthetic Layout Studies 12 (2026) 55-70.",
    "[4] F. Author, A note on running heads and folios, Technical Report TR-99, "
    "Example University, 2023.",
]


def build_sections_refs(path: Path) -> dict:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    _font(page)
    draw_line(page, MARGIN, 40, "Journal of Synthetic Layout Studies, Vol. 12 (2026)", 7.5)
    draw_line(page, W / 2 - 2, 812, "5", 8)
    draw_wrapped(page, MARGIN, 96, W - 2 * MARGIN,
                 "Structure Recovery in Single Column Articles", 16, True, 20)
    draw_wrapped(page, MARGIN, 132, W - 2 * MARGIN,
                 "A. Author and B. Author", 9, False, 12)
    y = 158
    for level, title, size in SECTION_PLAN:
        draw_wrapped(page, MARGIN, y, W - 2 * MARGIN, title, size, True, size + 3.5)
        y += size + 9
        y = draw_wrapped(page, MARGIN, y, W - 2 * MARGIN, PARA[title], 9.5, False, 12.4)
        y += 10
    y += 14
    draw_wrapped(page, MARGIN, y, W - 2 * MARGIN, "References", 11, True, 14)
    y += 18
    for ref in REFERENCES:
        for j, ln in enumerate(wrap(ref, W - 2 * MARGIN - 16, 8.5)):
            draw_line(page, MARGIN + (16 if j else 0.0), y, ln, 8.5, False, _font(page))
            y += 10.4
        y += 3
    draw_wrapped(page, MARGIN, 762, W - 2 * MARGIN,
                 "1 Corresponding author. Email: a.author@example.edu. "
                 "This work was supported by grant 12345.", 7.5)
    doc.save(path)
    doc.close()
    return {"file": path.name, "kind": "single-column-structure",
            "expected_sections": [{"level": lv, "title": t} for lv, t, _ in SECTION_PLAN]
                                 + [{"level": 1, "title": "References"}],
            "expected_references": len(REFERENCES),
            "expected_footnotes": 1}


def build_scanned(source: Path, path: Path) -> dict:
    """Render a page to an image and wrap it in a PDF with no text layer."""
    src = pymupdf.open(source)
    page = src.load_page(0)
    pix = page.get_pixmap(dpi=200)
    png = path.with_suffix(".png")
    pix.save(png)
    out = pymupdf.open()
    pg = out.new_page(width=W, height=H)
    pg.insert_image(pymupdf.Rect(0, 0, W, H), filename=str(png))
    out.save(path)
    out.close()
    src.close()
    png.unlink(missing_ok=True)
    return {"file": path.name, "kind": "image-only-page",
            "note": "no text layer; a correct run must report the page as unread "
                    "instead of inventing text"}


def main() -> int:
    here = Path(__file__).resolve().parent
    outdir = here / "cases"
    outdir.mkdir(parents=True, exist_ok=True)
    manifest = {"generator": "bench/make_cases.py", "font": FONTFILE or "helv",
                "cases": []}
    manifest["cases"].append(build_two_column(outdir / "two_column.pdf"))
    manifest["cases"].append(build_table(outdir / "table_merged.pdf"))
    manifest["cases"].append(build_equation(outdir / "equations.pdf"))
    manifest["cases"].append(build_sections_refs(outdir / "sections_refs.pdf"))
    manifest["cases"].append(build_scanned(outdir / "two_column.pdf", outdir / "scanned.pdf"))
    (outdir / "expected.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "dir": str(outdir),
                      "files": sorted(p.name for p in outdir.iterdir())},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
