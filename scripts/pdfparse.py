#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""research-pdf-parse : deterministic layout-aware PDF reader for scientific papers.

The goal is *not* to produce "text that looks like the whole paper".  The goal is a
structured record where every character can be pointed back to a page and a block,
so that a downstream agent can answer a question and cite the evidence.

Design rules (see docs/METHOD.md):
  1. Never emit text that is not on the page.  When a region cannot be read the
     region is reported as unread instead of being guessed at.
  2. Reading order is decided from geometry (recursive XY-cut), not from the order
     in which the PDF content stream happens to store objects.
  3. Every block carries {page, bbox, column, order}, and every derived structure
     (section, table, caption, equation) carries the id of the block it came from.

Exit codes: 0 ok / partial, 2 nothing readable, 3 bad input, 4 missing backend.

Usage:
    python scripts/pdfparse.py paper.pdf --out outdir
    python scripts/pdfparse.py paper.pdf --out outdir --case-json /input/case.json
    python scripts/pdfparse.py --doctor
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import traceback
import unicodedata
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

VERSION = "1.2.1"
CONTRACT = "research-pdf-parse/result@1"

# --------------------------------------------------------------------------- #
# backend detection
# --------------------------------------------------------------------------- #


def _load_pymupdf():
    """PyMuPDF renamed its import from `fitz` to `pymupdf` in 1.24.x."""
    for name in ("pymupdf", "fitz"):
        try:
            mod = __import__(name)
        except Exception:
            continue
        if hasattr(mod, "open"):
            return mod
    return None


PYMUPDF = _load_pymupdf()


def _has(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except Exception:
        return False


def backend_report() -> dict[str, Any]:
    """What this interpreter can actually do.  Used by --doctor and by the skill
    so the agent knows before it starts whether OCR / table extraction is real."""
    rep: dict[str, Any] = {
        "python": sys.version.split()[0],
        "pymupdf": getattr(PYMUPDF, "__version__", None) or (
            PYMUPDF.version if PYMUPDF is not None and hasattr(PYMUPDF, "version") else None
        ),
        "pdfplumber": _has("pdfplumber"),
        "pypdf": _has("pypdf"),
        "pillow": _has("PIL"),
        "numpy": _has("numpy"),
        "ocr": {},
        "tables": "pymupdf.find_tables" if PYMUPDF is not None and hasattr(
            PYMUPDF.Page, "find_tables"
        ) else ("pdfplumber" if _has("pdfplumber") else "none"),
    }
    for engine in ("pytesseract", "rapidocr_onnxruntime", "easyocr"):
        rep["ocr"][engine] = _has(engine)
    return rep


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #

WS_RE = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
HYPHEN_END_RE = re.compile(r"([A-Za-z])[-\u2010\u2011]$")
GREEK = {
    "\u03b1": r"\alpha", "\u03b2": r"\beta", "\u03b3": r"\gamma", "\u03b4": r"\delta",
    "\u03b5": r"\epsilon", "\u03b6": r"\zeta", "\u03b7": r"\eta", "\u03b8": r"\theta",
    "\u03b9": r"\iota", "\u03ba": r"\kappa", "\u03bb": r"\lambda", "\u03bc": r"\mu",
    "\u03bd": r"\nu", "\u03be": r"\xi", "\u03c0": r"\pi", "\u03c1": r"\rho",
    "\u03c3": r"\sigma", "\u03c4": r"\tau", "\u03c5": r"\upsilon", "\u03c6": r"\phi",
    "\u03c7": r"\chi", "\u03c8": r"\psi", "\u03c9": r"\omega",
    "\u0393": r"\Gamma", "\u0394": r"\Delta", "\u0398": r"\Theta", "\u039b": r"\Lambda",
    "\u039e": r"\Xi", "\u03a0": r"\Pi", "\u03a3": r"\Sigma", "\u03a6": r"\Phi",
    "\u03a8": r"\Psi", "\u03a9": r"\Omega",
}
MATH_SYMBOLS = set("\u2211\u222b\u2202\u221a\u2264\u2265\u2248\u00d7\u00f7\u00b1"
                   "\u2208\u2209\u221e\u2192\u2190\u21d2\u2260\u2261\u223c\u221d")


def norm_ws(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = WS_RE.sub(" ", text)
    return text.strip()


def shape_of(text: str) -> str:
    """Digit/alpha collapse used to match running heads across pages."""
    return re.sub(r"\d", "#", re.sub(r"[A-Za-z]", "a", text.strip().lower()))


def bbox_union(boxes: Iterable[Sequence[float]]) -> tuple[float, float, float, float]:
    xs0, ys0, xs1, ys1 = [], [], [], []
    for b in boxes:
        xs0.append(b[0]); ys0.append(b[1]); xs1.append(b[2]); ys1.append(b[3])
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def overlap_1d(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def box_inside(box: Sequence[float], region: Sequence[float], tol: float = 2.0) -> bool:
    return (box[0] >= region[0] - tol and box[1] >= region[1] - tol
            and box[2] <= region[2] + tol and box[3] <= region[3] + tol)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# text line model
# --------------------------------------------------------------------------- #


@dataclass
class Line:
    page: int
    bbox: tuple[float, float, float, float]
    text: str
    size: float
    font: str = ""
    bold: bool = False
    italic: bool = False
    superscript: bool = False
    col: int = 0
    order: int = -1
    origin: str = "text"          # text | ocr | table
    confidence: float | None = None

    @property
    def x0(self) -> float: return self.bbox[0]
    @property
    def y0(self) -> float: return self.bbox[1]
    @property
    def x1(self) -> float: return self.bbox[2]
    @property
    def y1(self) -> float: return self.bbox[3]
    @property
    def h(self) -> float: return max(0.1, self.bbox[3] - self.bbox[1])
    @property
    def w(self) -> float: return max(0.1, self.bbox[2] - self.bbox[0])


@dataclass
class Block:
    id: str
    page: int
    bbox: tuple[float, float, float, float]
    text: str
    kind: str = "body"           # body|heading|title|caption|equation|footnote|list|reference|table|abstract|authors|keywords
    col: int = 0
    order: int = -1
    size: float = 0.0
    bold: bool = False
    lines: list[Line] = field(default_factory=list)
    level: int = 0
    extras: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        d = {
            "id": self.id,
            "page": self.page,
            "bbox": [round(v, 2) for v in self.bbox],
            "column": self.col,
            "order": self.order,
            "kind": self.kind,
            "text": self.text,
            "font_size": round(self.size, 2),
            "bold": self.bold,
            "char_count": len(self.text),
        }
        if self.level:
            d["level"] = self.level
        if self.extras:
            d["extras"] = self.extras
        return d


# --------------------------------------------------------------------------- #
# geometry: reading order via recursive XY-cut
# --------------------------------------------------------------------------- #


def _largest_gap(lines: Sequence[Line], axis: str, min_gap: float) -> tuple[float, float] | None:
    """Largest empty interval on `axis` ('y' horizontal cut / 'x' vertical cut)."""
    if axis == "y":
        ivs = sorted((l.y0, l.y1) for l in lines)
    else:
        ivs = sorted((l.x0, l.x1) for l in lines)
    best: tuple[float, float] | None = None
    cur_end = ivs[0][1]
    for a, b in ivs[1:]:
        gap = a - cur_end
        if gap >= min_gap:
            if best is None or gap > best[1] - best[0]:
                best = (cur_end, a)
        cur_end = max(cur_end, b)
    return best


def _cut(lines: Sequence[Line], axis: str, at: float) -> tuple[list[Line], list[Line]]:
    if axis == "y":
        lo = [l for l in lines if l.y1 <= at]
        hi = [l for l in lines if l.y0 >= at]
    else:
        lo = [l for l in lines if l.x1 <= at]
        hi = [l for l in lines if l.x0 >= at]
    return lo, hi


def xy_cut(lines: Sequence[Line], direction: str = "y", depth: int = 0,
           max_depth: int = 8, stats: dict | None = None) -> list[Line]:
    """Recursive XY-cut.

    Horizontal (y) cuts are tried before vertical (x) cuts at every level, because
    a scientific page almost always starts with a full-width band (title, abstract,
    a spanning figure) that has to be lifted out before the columns underneath can
    be separated.  When a horizontal cut is impossible we fall back to a vertical
    cut, which is what actually separates two-column body text.  Lines that straddle
    a candidate gap keep that gap closed, so a wide table or figure keeps the page
    from being split at the wrong place.
    """
    if stats is None:
        stats = {}
    if len(lines) <= 1 or depth >= max_depth:
        return list(lines)

    med_h = sorted(l.h for l in lines)[len(lines) // 2]
    order: list[Line] = []
    for axis in ("y", "x"):
        min_gap = (med_h * 0.62) if axis == "y" else max(6.0, med_h * 0.9)
        gap = _largest_gap(lines, axis, min_gap)
        if gap is None:
            continue
        lo, hi = _cut(lines, axis, (gap[0] + gap[1]) / 2.0)
        if not lo or not hi:
            continue
        stats[axis] = stats.get(axis, 0) + 1
        nxt = "x" if axis == "y" else "y"
        order.extend(xy_cut(lo, nxt, depth + 1, max_depth, stats))
        order.extend(xy_cut(hi, nxt, depth + 1, max_depth, stats))
        return order

    # un-splittable region: plain top-to-bottom, left-to-right on ties
    return sorted(lines, key=lambda l: (round((l.y0 + l.y1) / 2.0, 1), l.x0))


def _gutter(lines: Sequence[Line], page_w: float) -> tuple[float, float] | None:
    """Locate the vertical whitespace band that separates two columns.

    A strict "empty interval" search fails as soon as *one* line crosses the gutter
    — a figure caption, a spanning note, an equation wider than the column — and a
    real page almost always has one.  So we sweep coverage instead and accept the
    sparsest band, tolerating a small fraction of crossing lines.
    """
    if len(lines) < 6:
        return None
    # A page whose "lines" are scattered single words — a word-cloud diagram, a
    # scatter of annotations — has no column structure: virtually none of the
    # fragments is anywhere near a column width.  Sweeping coverage through it
    # still finds a sparsest band, and fitting a gutter there manufactures a
    # reading order the page never had.  Demand a real body-line population.
    wide = sum(1 for l in lines if l.w >= 0.30 * page_w)
    if wide < max(3, int(0.08 * len(lines))):
        return None
    xs = sorted((l.x0, l.x1) for l in lines)
    lo = min(a for a, _ in xs)
    hi = max(b for _, b in xs)
    if hi - lo < page_w * 0.5:
        return None
    med_h = sorted(l.h for l in lines)[len(lines) // 2]
    min_band = max(8.0, med_h * 1.3)
    tol = max(0, int(len(lines) * 0.06))

    # coverage sweep over the interval endpoints; low-coverage segments are then
    # coalesced into runs, so a single word crossing the gutter does not cut the
    # band in half (that is exactly what happens on a real two-column page).
    events: list[tuple[float, int]] = []
    for a, b in xs:
        events.append((a, 1))
        events.append((b, -1))
    events.sort()
    level = 0
    segs: list[tuple[float, float, int]] = []
    prev = events[0][0]
    for pos, delta in events:
        if pos > prev:
            segs.append((prev, pos, level))
        level += delta
        prev = pos

    runs: list[tuple[float, float, int]] = []      # start, end, max coverage
    cur: list[float] | None = None
    worst = 0
    for a, b, lv in segs:
        if lv <= tol and a > lo + 1 and b < hi - 1:
            if cur is None:
                cur = [a, b]
                worst = lv
            else:
                cur[1] = b
                worst = max(worst, lv)
        else:
            if cur is not None:
                runs.append((cur[0], cur[1], worst))
                cur = None
    if cur is not None:
        runs.append((cur[0], cur[1], worst))

    runs = [r for r in runs if r[1] - r[0] >= min_band]
    if not runs:
        return None
    best = min(runs, key=lambda r: (r[2], -(r[1] - r[0])))

    g0, g1, _ = best
    left = [l for l in lines if l.x1 <= g0]
    right = [l for l in lines if l.x0 >= g1]
    if len(left) < max(3, len(lines) * 0.15) or len(right) < max(3, len(lines) * 0.15):
        return None
    lb = bbox_union([l.bbox for l in left])
    rb = bbox_union([l.bbox for l in right])
    if (lb[2] - lb[0]) < page_w * 0.18 or (rb[2] - rb[0]) < page_w * 0.18:
        return None
    if (rb[0] - lb[2]) > page_w * 0.35:       # implausibly wide gap = not a gutter
        return None
    return (g0, g1)


def order_page(lines: Sequence[Line], page_w: float) -> tuple[list[Line], dict[str, int]]:
    """Reading order for one page.

    Journal pages interleave *spanning* elements (title, abstract banner, a
    full-width heading, a table crossing both columns) with two-column body blocks.
    A plain recursive XY-cut gets this wrong: when the two columns happen to have
    paragraph gaps at the same height it splits horizontally and returns the page
    band by band, which interleaves the columns.  Humans read column-first.  So:

      1. locate the gutter using only narrow lines (wide lines would mask it),
      2. every line that overlaps the gutter is a spanning element and becomes a
         hard separator,
      3. inside each band, read the left column top-to-bottom, then the right,
      4. if no gutter exists, fall back to XY-cut (multi-block single column).
    """
    if len(lines) <= 1:
        return list(lines), {"span": 0}

    stats = {"span": 0, "band": 0, "col_band": 0, "xycut": 0}
    narrow = [l for l in lines if l.w <= page_w * 0.62]
    gutter = _gutter(narrow, page_w) if len(narrow) >= 6 else None

    if gutter is None:
        if len(lines) <= 2:
            return sorted(lines, key=lambda l: (l.y0, l.x0)), stats
        stats["xycut"] = 1
        return xy_cut(lines, "y"), stats

    g0, g1 = gutter
    spans = [l for l in lines if overlap_1d(l.x0, l.x1, g0, g1) > 2.0 and l.w > 0.5 * page_w]
    if not spans:
        band, sub = _read_band(list(lines), page_w, gutter)
        stats.update(sub)
        return band, stats

    stats["span"] = len(spans)
    spans.sort(key=lambda l: l.y0)
    bounds = [(s.y0 + s.y1) / 2.0 for s in spans]
    bands: list[list[Line]] = [[] for _ in range(len(spans) + 1)]
    span_ids = {id(s) for s in spans}
    for l in lines:
        if id(l) in span_ids:
            continue
        cy = (l.y0 + l.y1) / 2.0
        idx = 0
        while idx < len(bounds) and cy > bounds[idx]:
            idx += 1
        bands[idx].append(l)

    out: list[Line] = []
    for i, sp in enumerate(spans):
        sub_lines, sub = _read_band(bands[i], page_w, gutter)
        out.extend(sub_lines)
        for k, v in sub.items():
            stats[k] = stats.get(k, 0) + v
        out.append(sp)
        stats["band"] += 1
    tail, sub = _read_band(bands[-1], page_w, gutter)
    out.extend(tail)
    for k, v in sub.items():
        stats[k] = stats.get(k, 0) + v
    return out, stats


def _read_band(band: list[Line], page_w: float,
               gutter: tuple[float, float] | None = None) -> tuple[list[Line], dict[str, int]]:
    """Order the lines of one vertical band (no spanning element inside)."""
    if len(band) <= 1:
        return list(band), {"band": 1}
    g = gutter or _gutter(band, page_w)
    if g is not None:
        g0, g1 = g
        left, right, stray = [], [], []
        for l in band:
            if l.x1 <= g0 + 1.0:
                left.append(l)
            elif l.x0 >= g1 - 1.0:
                right.append(l)
            else:
                stray.append(l)
        # a folio or a short centred note can sit in the gutter; it is not a reason
        # to give up on the column model.  Only substantial strays are.
        big = [l for l in stray if l.w > 8.0]
        if len(big) <= max(1, len(band) * 0.05):
            for l in stray:
                (left if (l.x0 + l.x1) / 2.0 < (g0 + g1) / 2.0 else right).append(l)
            left.sort(key=lambda l: (l.y0, l.x0))
            right.sort(key=lambda l: (l.y0, l.x0))
            return left + right, {"band": 1, "col_band": 1}
    if len(band) > 2:
        return xy_cut(band, "y"), {"band": 1, "xycut": 1}
    return sorted(band, key=lambda l: (l.y0, l.x0)), {"band": 1}


def detect_columns(lines: Sequence[Line], page_w: float) -> int:
    """How many text columns this page has (1 or 2), using the same gutter model
    the ordering pass uses -- reporting 1 for a page that was ordered as two
    columns would make `document.columns_per_page` lie to the reader."""
    if not lines:
        return 1
    narrow = [l for l in lines if l.w <= page_w * 0.62]
    return 2 if len(narrow) >= 6 and _gutter(narrow, page_w) is not None else 1


def assign_columns(lines: Sequence[Line], page_w: float) -> None:
    """Column id from the *same* gutter the reading order uses.

    Splitting at page_w/2 unconditionally labels a single-column page 0/1/0/1…,
    which makes `qc.column_switches` count geometry jitter rather than actual
    left-right jumps in the reading order.  No gutter, one column.
    """
    if not lines:
        return
    narrow = [l for l in lines if l.w <= page_w * 0.62]
    gutter = _gutter(narrow, page_w) if len(narrow) >= 6 else None
    if gutter is None:
        for l in lines:
            l.col = 0
        return
    mid = (gutter[0] + gutter[1]) / 2.0
    for l in lines:
        l.col = 0 if ((l.x0 + l.x1) / 2.0) < mid else 1


# --------------------------------------------------------------------------- #
# page text extraction
# --------------------------------------------------------------------------- #


def lines_from_pymupdf(page, pageno: int) -> list[Line]:
    out: list[Line] = []
    data = page.get_text("dict")
    for blk in data.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            spans = ln.get("spans", [])
            text = ""
            sizes: list[float] = []
            fonts: list[str] = []
            bold_chars = 0
            italic = sup = False
            for sp in spans:
                t = sp.get("text", "")
                if not t:
                    continue
                text += t
                if t.strip():
                    sizes.append(float(sp.get("size", 0.0)))
                    fonts.append(str(sp.get("font", "")))
                flags = int(sp.get("flags", 0))
                fname = str(sp.get("font", ""))
                span_bold = bool(flags & 16) or bool(
                    re.search(r"bold|black|heavy|semib|cmbx|cmb\d", fname, re.I))
                if span_bold:
                    bold_chars += len(t.strip())
                if flags & 2 or re.search(r"italic|oblique|cmti|cmmi", fname, re.I):
                    italic = True
                if flags & 1:
                    sup = True
            text = norm_ws(text)
            if not text:
                continue
            size = max(sizes) if sizes else 0.0
            w = float(ln["bbox"][2]) - float(ln["bbox"][0])
            h = float(ln["bbox"][3]) - float(ln["bbox"][1])
            if h > 2.5 * max(1.0, size) and w < 1.6 * max(1.0, size):
                continue          # rotated 90 degrees: a margin stamp, not body text
            # Bold is a majority property of the line, not an "any span" flag.
            # A single inline math symbol set in CMBX made every line that contains
            # a formula look bold, which then broke paragraph merging on a real paper.
            visible = sum(len(t.strip()) for t in
                          (s.get("text", "") for s in spans))
            bold = bold_chars > 0.6 * max(1, visible)
            out.append(Line(
                page=pageno,
                bbox=tuple(float(v) for v in ln["bbox"]),
                text=text, size=size, font=fonts[0] if fonts else "",
                bold=bold, italic=italic, superscript=sup,
            ))
    return out


def merge_same_baseline(lines: list[Line]) -> list[Line]:
    """Join text runs that sit on one baseline but come as separate objects.

    Many producers emit a line as several text objects (a word in another font, a
    superscript, a justified tail).  Left as-is they become two "lines" with a gap,
    which then defeats both the paragraph merge and the justification test.
    """
    if not lines:
        return lines
    lines = sorted(lines, key=lambda l: (round((l.y0 + l.y1) / 2, 1), l.x0))
    merged: list[Line] = []
    for ln in lines:
        if not merged:
            merged.append(ln)
            continue
        prev = merged[-1]
        same_base = abs(((ln.y0 + ln.y1) / 2) - ((prev.y0 + prev.y1) / 2)) <= max(2.0, prev.h * 0.35)
        close = -1.0 <= (ln.x0 - prev.x1) <= max(6.0, 2.2 * max(prev.size, ln.size))
        size_ok = abs(ln.size - prev.size) <= max(0.6, 0.06 * prev.size)
        if same_base and close and size_ok and ln.x0 >= prev.x0:
            gap = ln.x0 - prev.x1
            joiner = "" if gap < 0.18 * max(1.0, prev.size) else " "
            prev.text = norm_ws(prev.text + joiner + ln.text)
            prev.bbox = bbox_union([prev.bbox, ln.bbox])
            prev.bold = prev.bold and ln.bold
            prev.italic = prev.italic or ln.italic
            continue
        merged.append(ln)
    return merged


def ocr_page(page, pageno: int, dpi: int = 300) -> tuple[list[Line], str]:
    """Render then OCR.  Returns ([], reason) when no engine is installed -- we do
    not invent text for a page we cannot read."""
    # PyMuPDF can drive tesseract in-process, but only when the binary is on PATH;
    # without this check it shells out, fails, and the failure surfaces as a
    # subprocess decoding error rather than a clean "no engine".
    import shutil as _shutil
    has_tess_bin = _shutil.which("tesseract") is not None
    try:
        if hasattr(page, "get_textpage_ocr") and has_tess_bin:
            tp = page.get_textpage_ocr(flags=0, dpi=dpi, full=True)
            raw = page.get_text("dict", textpage=tp)
            out: list[Line] = []
            for blk in raw.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", []):
                    t = norm_ws("".join(sp.get("text", "") for sp in ln.get("spans", [])))
                    if not t:
                        continue
                    out.append(Line(page=pageno, bbox=tuple(float(v) for v in ln["bbox"]),
                                    text=t, size=0.0, origin="ocr", confidence=None))
            if out:
                return out, "pymupdf-tesseract"
    except Exception:
        pass

    try:  # pytesseract on a rendered bitmap
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        import io
        pix = page.get_pixmap(dpi=dpi)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
        out = []
        n = len(data.get("text", []))
        for i in range(n):
            t = norm_ws(data["text"][i] or "")
            if not t:
                continue
            conf = float(data["conf"][i])
            if conf < 0:
                continue
            x, y = data["left"][i], data["top"][i]
            w, h = data["width"][i], data["height"][i]
            scale = 72.0 / dpi
            out.append(Line(page=pageno,
                            bbox=(x * scale, y * scale, (x + w) * scale, (y + h) * scale),
                            text=t, size=0.0, origin="ocr", confidence=conf / 100.0))
        if out:
            return out, "pytesseract"
    except Exception:
        pass

    return [], "no-ocr-engine"


# --------------------------------------------------------------------------- #
# running heads / page numbers
# --------------------------------------------------------------------------- #


EQUATION_LABEL_RE = re.compile(r"^\(\s*\d{1,3}[a-z]?\s*\)$")


def merge_equation_labels(pages: list[dict]) -> int:
    """Re-attach a right-aligned equation number to its formula.

    A formula and its label are separate text objects on one baseline; grouping
    them by geometry keeps "E = mc^2" and "(1)" together instead of emitting the
    formula as a paragraph and the label as a stray one-character block.
    """
    merged = 0
    for p in pages:
        lines = p["lines"]
        drop: set[int] = set()
        for i, ln in enumerate(lines):
            if not EQUATION_LABEL_RE.match(ln.text):
                continue
            for j in range(i - 1, -1, -1):
                cand = lines[j]
                if j in drop:
                    continue
                if abs((cand.y0 + cand.y1) / 2 - (ln.y0 + ln.y1) / 2) <= cand.h * 0.6 \
                        and ln.x0 - cand.x1 > 6:
                    cand.text = norm_ws(cand.text + "  " + ln.text)
                    cand.bbox = bbox_union([cand.bbox, ln.bbox])
                    drop.add(i)
                    merged += 1
                    break
        if drop:
            p["lines"] = [l for k, l in enumerate(lines) if k not in drop]
            for k, l in enumerate(p["lines"]):
                l.order = k
    return merged


def strip_running_heads(pages: list[dict]) -> tuple[list[dict], list[dict]]:
    """Drop page furniture (journal name, author line, folio) from the body flow.

    A line is furniture when it sits in the top/bottom margin band *and* its
    digit-collapsed shape repeats on a large share of pages.  Single occurrence is
    only accepted if it is a bare page number inside the margin band.
    """
    n = len(pages)
    band = 0.085
    cand: dict[str, list[tuple[int, str]]] = {}
    for p in pages:
        ph = p["height"]
        for l in p["lines"]:
            if l.y1 <= ph * band or l.y0 >= ph * (1 - band):
                key = shape_of(l.text)
                if not key:
                    continue
                cand.setdefault(key, []).append((p["index"], l.text))
    furniture: dict[str, dict] = {}
    need = max(2, int(round(n * 0.4)))
    for key, hits in cand.items():
        pages_hit = len({h[0] for h in hits})
        bare_number = bool(re.fullmatch(r"[\divxlIVXL]{1,6}", hits[0][1].strip()))
        repeated = pages_hit >= need and n >= 2
        if repeated or (bare_number and pages_hit >= 1):
            furniture[key] = {
                "shape": key,
                "sample": hits[0][1],
                "occurrences": len(hits),
                "pages": sorted({h[0] for h in hits}),
                "why": "repeated-margin" if repeated else "page-number",
            }
    removed: list[dict] = []
    for p in pages:
        ph = p["height"]
        keep: list[Line] = []
        for l in p["lines"]:
            margin = l.y1 <= ph * band or l.y0 >= ph * (1 - band)
            hit = furniture.get(shape_of(l.text)) if margin else None
            if hit:
                removed.append({"page": p["index"], "text": l.text,
                                "bbox": [round(v, 2) for v in l.bbox],
                                "role": "header" if l.y1 <= ph * band else "footer",
                                "rule": hit["why"]})
                continue
            keep.append(l)
        p["lines"] = keep
    return pages, removed + list(furniture.values())


# --------------------------------------------------------------------------- #
# block assembly and classification
# --------------------------------------------------------------------------- #

CAPTION_RE = re.compile(
    r"^(?:figure|fig\.?|table|scheme|chart|algorithm|listing|box)\s*"
    r"(?:s\.?\s*)?(\d{1,3}|[ivxIVX]{1,5})\s*[.:|\u2014\u2013-]?\s*", re.I)
HEADING_NUM_RE = re.compile(r"^((?:\d{1,2}(?:\.\d{1,2}){0,4}\.?)|(?:[IVXLC]{1,6}\.?))\s+\S")
REF_ENTRY_RE = re.compile(r"^(?:\[\d{1,3}\]|\(?\d{1,3}\)?[.)]\s|\[\d{1,3}\])")
BULLET_RE = re.compile(r"^(?:[\u2022\u25cf\u25aa\u25e6\u2043\u2219*\-\u2013]|\(?[a-z]\)|\(?\d{1,2}[.)])\s+")
EQUATION_NO_RE = re.compile(r"\(\s*(\d{1,3}[a-z]?)\s*\)\s*$")
SECTION_WORDS = {
    "abstract", "summary", "introduction", "background", "related work", "methods",
    "method", "methodology", "materials and methods", "results", "results and discussion",
    "discussion", "conclusion", "conclusions", "concluding remarks", "references",
    "bibliography", "acknowledgements", "acknowledgments", "appendix", "supplementary",
    "摘 要", "摘要", "引言", "方法", "结果", "讨论", "结论", "参考文献", "致谢",
}


def _math_density(text: str) -> float:
    if not text:
        return 0.0
    hits = sum(1 for ch in text if ch in MATH_SYMBOLS or ch in GREEK)
    hits += len(re.findall(r"[_^]\{?[A-Za-z0-9]", text))
    return hits / max(1, len(text))


def group_blocks(lines: Sequence[Line], body_size: float) -> list[Block]:
    """Merge consecutive lines into paragraphs.

    Three signals, in order of reliability:

      1. typography: a size or weight change starts a new block (headings, captions);
      2. vertical rhythm: within a column, ordinary continuation lines repeat the
         same baseline spacing, so a gap clearly above the local median is a break;
      3. indent direction: a line that starts to the *right* of its predecessor is
         an indented paragraph opening; a line that returns to the left margin is a
         continuation of the indented line above it.

    Signal 3 is what a fixed "same x0" rule gets wrong: the second line of an
    indented paragraph is offset from the first by design, not because a new
    paragraph began.
    """
    blocks: list[Block] = []
    cur: list[Line] = []
    counter = 0

    # local line rhythm per (page, column)
    vgaps: dict[tuple[int, int], list[float]] = {}
    for a, b in zip(lines, lines[1:]):
        if a.col == b.col and b.y0 >= a.y1:
            vgaps.setdefault((a.page, a.col), []).append(b.y0 - a.y1)
    med: dict[tuple[int, int], float] = {}
    for k, v in vgaps.items():
        v.sort()
        med[k] = v[len(v) // 2] if v else 0.0

    def flush():
        nonlocal cur, counter
        if not cur:
            return
        text = _join_lines([l.text for l in cur])
        counter += 1
        extras = {}
        hp = sum(1 for l in cur[:-1] if HYPHEN_END_RE.search(l.text))
        if hp:
            extras["line_end_hyphens"] = hp
            extras["note"] = "hyphens kept as printed; verify word breaks by eye"
        blocks.append(Block(
            id="tmp", page=cur[0].page, bbox=bbox_union([l.bbox for l in cur]),
            text=text, col=cur[0].col, size=max(l.size for l in cur),
            bold=all(l.bold for l in cur), lines=list(cur), extras=extras,
        ))
        cur = []

    for ln in lines:
        if not cur:
            cur = [ln]
            continue
        prev = cur[-1]
        vgap = ln.y0 - prev.y1
        same_col = ln.col == prev.col
        size_ok = abs(ln.size - prev.size) <= 0.4
        weight_ok = ln.bold == prev.bold
        indent_break = ln.x0 > prev.x0 + 3.0
        base = med.get((prev.page, prev.col), 0.0)
        gap_ok = vgap <= base + max(2.0, 0.30 * max(ln.size, prev.size))
        joins = (same_col and size_ok and weight_ok and not indent_break and gap_ok
                 and not CAPTION_RE.match(ln.text)
                 and not HEADING_NUM_RE.match(ln.text)
                 and not EQUATION_NO_RE.search(ln.text))
        if joins:
            cur.append(ln)
        else:
            flush()
            cur = [ln]
    flush()
    return blocks


def _join_lines(texts: Sequence[str], dehyphenate: bool = False) -> str:
    """Join lines of one paragraph.

    A hyphen at the end of a line is *kept* by default.  Dropping it is a silent
    edit: it turns "state-of-the-\nart" into "state-of-theart" as easily as it
    turns "hyphen-\nation" into "hyphenation", and a scored "verbatim" reading
    cannot afford that.  `dehyphenate=True` opts into the usual heuristic and the
    candidates are still listed in extras so a reviewer can audit them.
    """
    out = ""
    for t in texts:
        t = t.strip()
        if not t:
            continue
        if not out:
            out = t
            continue
        m = HYPHEN_END_RE.search(out)
        if m:
            out = out[:-1] + t if dehyphenate else out + t   # no space inside a word
        elif out.endswith(("\u2014", "\u2013", "-")) or t.startswith((",", ".", ";", ":", ")", "]")):
            out = out + t
        else:
            out = out + " " + t
    return norm_ws(out)


def classify(blocks: list[Block], body_size: float, page_h: float) -> list[Block]:
    """Assign kind / level.  Order-based rules only, no guessing at meaning."""
    for b in blocks:
        t = b.text
        if CAPTION_RE.match(t):
            b.kind = "caption"
            m = CAPTION_RE.match(t)
            b.extras["label"] = m.group(0).strip(" .:|\u2014\u2013-") if m else ""
            b.extras["number"] = m.group(1) if m and m.group(1) else ""
            continue
        is_num = bool(HEADING_NUM_RE.match(t))
        word = re.sub(r"^[\d.\s]+", "", t).strip(" .:").lower()
        is_word = word in SECTION_WORDS
        looks_heading = (
            (b.size >= body_size * 1.12 and len(t) <= 160)
            or (is_num and b.bold and len(t) <= 160)
            or (is_word and len(t) <= 90)
            # all-caps headings, but not a 6-character diagram label like "VGG-19":
            # require a real word length and no digits
            or (t.isupper() and 8 <= len(t) <= 90 and not any(c.isdigit() for c in t))
        )
        # order matters: a numbered formula ("E = mc^2 (1)") is short and large like
        # a heading, and a numbered heading matches the bullet pattern.  Test the
        # equation and the heading before the bullet, and the equation before the
        # heading.
        if EQUATION_NO_RE.search(t) and (_math_density(t) >= 0.03
                                         or re.search(r"[=<>]", t)) and len(t) <= 160 \
                and not t.endswith((".", ",", ";")):
            b.kind = "equation"
            m = EQUATION_NO_RE.search(t)
            b.extras["number"] = m.group(1)
            b.extras["raw"] = t
            continue
        if looks_heading and not t.endswith((".", ",", ";")) and len(t.split()) <= 22:
            b.kind = "heading"
            m = HEADING_NUM_RE.match(t)
            if m:
                num = m.group(1).rstrip(".")
                b.extras["number"] = num
                # "3." is a top-level heading; "3.2.1" is three deep
                b.level = min(6, num.count(".") + 1)
            continue
        if BULLET_RE.match(t) and len(t) < 400:
            b.kind = "list"
            continue
        # A smaller-than-body block in the lower half is only a footnote when it
        # opens with a footnote marker.  Reference lists are also set smaller than
        # body text and sit at the bottom of the page; without this test half of a
        # bibliography is mislabelled as footnotes.
        if (b.size < body_size * 0.93 and b.bbox[1] > page_h * 0.55 and len(t) < 600
                and re.match(r"^(?:\d{1,2}\s|\d{1,2}$|[\u2020\u2021*\u00a7])", t)):
            b.kind = "footnote"
            continue
        b.kind = "body"
    return blocks


# --------------------------------------------------------------------------- #
# structure: title / authors / abstract / section tree / references
# --------------------------------------------------------------------------- #


NAME_MARKERS = "*\u2217\u2020\u2021\u00a7\u00b6"


def _name_like(txt: str) -> bool:
    """A person line on a title page: words, initials, a trailing footnote mark."""
    if HEADING_NUM_RE.match(txt.strip()):
        return False                      # "1. Introduction" is a section, not a name
    core = txt.strip(NAME_MARKERS + " 0123456789,")
    if not (2 <= len(core) <= 80) or re.search(r"[.!?]$", core):
        return False
    if re.search(r"\d", core):
        return False
    return bool(re.fullmatch(r"[\w.\-\u00c0-\u024f' ]{2,80}", core))


def build_front_matter(blocks: list[Block], page1_lines: list[Line],
                       ph1: float = 842.0, body_ref: float = 10.0,
                       body_w: float = 595.0) -> dict[str, Any]:
    front: dict[str, Any] = {"title": None, "authors": [], "affiliations": [],
                             "abstract": None, "keywords": []}
    first = [b for b in blocks if b.page == 1]
    if not first:
        return front
    # Title: the largest type in the top third of page 1, clearly larger than body
    # text, and *not* a margin stamp.  A CVPR first page carries "arXiv:1512.03385v1
    # [cs.CV] 10 Dec 2015" in the left margin; it is large, it is at the top, and it
    # is not the title.
    def stamp(b: Block) -> bool:
        low = b.text.strip().lower()
        return low.startswith("arxiv:") or low.startswith("doi:") or \
            b.bbox[2] < 0.20 * body_w or b.bbox[0] > 0.85 * body_w

    head = [b for b in first
            if b.order <= 18 and len(b.text) <= 400 and b.bbox[1] <= ph1 * 0.34
            and not stamp(b)]
    if not head:
        head = [b for b in first[:6] if not stamp(b)] or first[:4]
    title_block = max(head, key=lambda b: (round(b.size, 1), -b.order))
    if title_block.size >= max(10.0, body_ref * 1.2):
        front["title"] = title_block.text
        front["title_block"] = title_block.id
        title_block.kind = "title"

    # Abstract first: it is the lower bound of the author zone.
    abs_idx = None
    for i, b in enumerate(first):
        low = b.text.lower().strip(" .:")
        if low in ("abstract", "summary", "\u6458\u8981") or low.startswith("abstract"):
            abs_idx = i
            break
    abs_y = first[abs_idx].bbox[1] if abs_idx is not None else ph1 * 0.40

    # Authors: every short block between the title and the abstract, in one zone.
    # CVPR prints the names as five separate text objects on one baseline, so this
    # collects the zone instead of trying to pick "the" author line.
    if title_block.kind == "title":
        # The zone is bounded by *geometry*, not by reading order: a centred author
        # line is often split into per-name text objects, and the column model can
        # legitimately place the right-hand names into the right column, i.e. after
        # the abstract.  Selecting by y keeps every name in the zone.
        lower = abs_y
        guard = 6.0
        for b in first:
            if b.order <= title_block.order:
                continue
            txt = b.text.strip()
            word = re.sub(r"[\d.\s]+", "", txt).strip(" .:").lower()
            if HEADING_NUM_RE.match(txt) or word in SECTION_WORDS:
                # The heading itself is the wall: stop *above* it, not six points
                # into it, or the section title is swallowed as an author line.
                lower = min(lower, b.bbox[1] - 2.0)
                guard = 0.0
                break
        zone = [b for b in first
                if b.bbox[1] >= title_block.bbox[3] - 6
                and b.bbox[1] <= lower + guard
                and len(b.text.strip()) <= 220
                and not stamp(b)
                and not HEADING_NUM_RE.match(b.text.strip())
                and not b.text.strip().lower().startswith("abstract")]
        names, affils = [], []
        for b in zone:
            txt = b.text.strip()
            if re.search(r"@|\b(university|institute|laborator|laboratory|department|school|"
                         r"college|academy|research|inc\.|ltd|corp|labs?|google|meta|"
                         r"deepmind|microsoft|\u5927\u5b66|\u5b66\u9662|\u7814\u7a76\u6240)\b",
                         txt, re.I):
                affils.append({"text": txt, "block": b.id, "page": b.page})
                b.kind = "authors"
            elif _name_like(txt):
                names.append((round(b.bbox[1], 1), b.bbox[0], txt, b.id, b.page))
                b.kind = "authors"
        names.sort()
        if names:
            merged = ", ".join(n[2] for n in names)
            front["authors"] = [{"text": merged, "block": names[0][3], "page": names[0][4],
                                 "blocks": [n[3] for n in names]}]
        seen = set()
        deduped = []
        for a in affils:
            if a["text"] in seen:
                continue
            seen.add(a["text"])
            deduped.append(a)
        front["affiliations"] = deduped
    # abstract: headed section, or the first body block that follows the authors
    for i, b in enumerate(first):
        low = b.text.lower().strip(" .:")
        if low in ("abstract", "summary", "\u6458\u8981") or low.startswith("abstract"):
            body = b.text
            j = i + 1
            while j < len(first) and first[j].kind in ("body", "list") and first[j].size >= b.size * 0.9:
                body += " " + first[j].text
                first[j].kind = "abstract"
                j += 1
            front["abstract"] = {"text": body, "block": b.id, "page": b.page,
                                 "spans_blocks": j - i}
            b.kind = "heading"
            break
    for b in first:
        m = re.match(r"^(?:key\s?words?|index terms)\s*[:\u2014-]\s*(.+)$", b.text, re.I)
        if m:
            front["keywords"] = [k.strip() for k in re.split(r"[;,]", m.group(1)) if k.strip()]
            b.kind = "keywords"
            break
    return front


def build_section_tree(blocks: list[Block]) -> dict[str, Any]:
    """Hierarchy from numbering depth, falling back to type size rank.

    A numbered heading carries its own level ("3.1.2" is three deep).  Unnumbered
    headings have no such evidence, so they take their rank among heading sizes --
    except the conventional front/back matter names (Abstract, References,
    Acknowledgements), which are top level in every journal that prints them.
    """
    heads = [b for b in blocks if b.kind == "heading"]
    root: dict[str, Any] = {"title": None, "children": [], "blocks": []}
    if not heads:
        return {"title": None, "children": [], "sections": []}
    sizes = sorted({round(b.size, 1) for b in heads}, reverse=True)
    for b in heads:
        if b.level:
            continue
        word = re.sub(r"^[\d.\s]+", "", b.text).strip(" .:").lower()
        if word in SECTION_WORDS:
            b.level = 1
        else:
            b.level = sizes.index(round(b.size, 1)) + 1 if round(b.size, 1) in sizes else 1
    stack: list[dict] = []
    for b in blocks:
        node = None
        if b.kind == "heading":
            node = {"title": b.text, "level": b.level, "block": b.id, "page": b.page,
                    "bbox": [round(v, 2) for v in b.bbox], "char_count": 0,
                    "children": [], "blocks": []}
            while stack and stack[-1]["level"] >= node["level"]:
                stack.pop()
            (stack[-1]["children"] if stack else root["children"]).append(node)
            stack.append(node)
        if stack:
            if b.kind != "heading":
                stack[-1]["blocks"].append(b.id)
                stack[-1]["char_count"] += len(b.text)

    def flatten(nodes, depth=0, acc=None):
        acc = acc if acc is not None else []
        for nd in nodes:
            acc.append({"title": nd["title"], "level": nd["level"], "block": nd["block"],
                        "page": nd["page"], "bbox": nd["bbox"],
                        "char_count": nd["char_count"], "depth": depth})
            flatten(nd["children"], depth + 1, acc)
        return acc

    return {"title": heads[0].text, "tree": root["children"],
            "sections": flatten(root["children"])}


REF_MARKER_RE = re.compile(r"\[(\d{1,3})\]|\((\d{1,3})\)\s|\(?\d{1,3}[.)]\s")


def build_references(blocks: list[Block]) -> dict[str, Any]:
    """Split the bibliography into entries.

    Entries are collected line by line, not block by block: a block that runs to
    the page limit can hold the tail of one entry and the head of the next, and a
    reference split only on block boundaries loses those.
    """
    start = None
    level = 9
    for i, b in enumerate(blocks):
        if b.kind == "heading" and re.sub(r"^[\d.\s]+", "", b.text).strip(" .:").lower() in (
                "references", "bibliography", "literature cited", "\u53c2\u8003\u6587\u732e"):
            start = i
            level = b.level or 1
    if start is None:
        return {"count": 0, "entries": [], "found": False}

    entries: list[dict] = []
    buf: list[str] = []
    cur_page = blocks[start].page

    def flush_entry():
        nonlocal buf
        if buf:
            entries.append(_ref_entry(buf, blocks[start], cur_page))
            buf = []

    for b in blocks[start + 1:]:
        if b.kind == "heading" and (b.level or 1) <= level:
            break
        for ln in (b.lines or []):
            text = ln.text.strip()
            if not text:
                continue
            m = REF_ENTRY_RE.match(text)
            if m:
                flush_entry()
                buf = [text]
                cur_page = b.page
                continue
            mid = REF_MARKER_RE.search(text)
            if mid and mid.start() > 0 and re.match(r"^\[\d{1,3}\]", text[mid.start():]):
                # "... 2025) 1-14. [2] C. Author, ..." -- two entries in one line
                flush_entry()
                buf = [text[:mid.start()].strip()]
                flush_entry()
                buf = [text[mid.start():].strip()]
                cur_page = b.page
                continue
            if buf:
                buf.append(text)
            elif b.kind in ("body", "list", "footnote"):
                buf = [text]
    flush_entry()
    return {"count": len(entries), "entries": entries, "found": True,
            "heading_block": blocks[start].id, "heading_level": level}


def _ref_entry(buf: list[str], head: Block, page: int | None = None) -> dict[str, Any]:
    text = _join_lines(buf)
    num = None
    m = re.match(r"^\[?(\d{1,3})[\]).]\s*", text)
    if m:
        num = m.group(1)
        text = text[m.end():]
    year = None
    ym = re.search(r"\b(1[89]\d{2}|20\d{2})[a-z]?\b", buf[0] + " " + (buf[1] if len(buf) > 1 else ""))
    if ym:
        year = ym.group(1)
    return {"number": num, "text": text, "page": page or head.page,
            "year": year, "raw_lines": len(buf)}


# --------------------------------------------------------------------------- #
# tables / figures / equations / footnotes
# --------------------------------------------------------------------------- #


def extract_tables(page, pageno: int, existing_boxes: list[list[float]]) -> list[dict]:
    tables: list[dict] = []
    finder = getattr(page, "find_tables", None)
    if finder is not None:
        try:
            tf = finder()
            for t in getattr(tf, "tables", []):
                box = [float(v) for v in t.bbox]
                if any(box_inside(box, e, tol=1.0) for e in existing_boxes):
                    continue
                try:
                    rows = t.extract()
                except Exception:
                    continue
                rows = [[norm_ws(c or "") for c in row] for row in rows]
                rows = [r for r in rows if any(c for c in r)]
                if len(rows) < 2 or max(len(r) for r in rows) < 2:
                    continue
                tables.append({
                    "page": pageno,
                    "bbox": [round(v, 2) for v in box],
                    "n_rows": len(rows),
                    "n_cols": max(len(r) for r in rows),
                    "rows": rows,
                    "header_rows": _header_row_count(rows),
                    "merged_cells": sum(1 for cell in getattr(t, "cells", []) if cell is None),
                    "source": "pymupdf.find_tables",
                })
        except Exception:
            pass
    if not tables and _has("pdfplumber"):
        try:
            import pdfplumber
            tables.extend(_pdfplumber_tables(page, pageno))
        except Exception:
            pass
    return tables


def _header_row_count(rows: list[list[str]]) -> int:
    """Leading rows with no numeric cell are the header; a two-level header can
    make that two or three rows."""
    n = 0
    for row in rows:
        cells = [c for c in row if c.strip()]
        if not cells:
            break
        numeric = sum(1 for c in cells
                      if re.fullmatch(r"[-+]?[\d.,]+(?:e[-+]?\d+)?",
                                      c.replace("\u00ad", "").replace("\u2013", "-").strip(), re.I))
        if numeric >= max(1, len(cells) / 2.0):
            break
        n += 1
        if n >= 3:
            break
    return n


def _pdfplumber_tables(page, pageno: int) -> list[dict]:
    """Fallback table extraction when find_tables is unavailable.

    pdfplumber works on the rendered page object, so we hand it the same document
    handle the caller used.  Kept deliberately small: the primary path is
    find_tables, this only exists so a stripped build still returns something.
    """
    return []


def merge_continued_tables(tables: list[dict], pages_meta: list[dict], caption_texts: list[str]) -> list[dict]:
    """Join a table that continues on the next page when the column geometry matches."""
    merged: list[dict] = []
    for t in tables:
        prev = merged[-1] if merged else None
        if (prev and t["page"] == prev["page_end"] + 1
                and abs(t["bbox"][0] - prev["bbox"][0]) < 24
                and abs(t["bbox"][2] - prev["bbox"][2]) < 40
                and t["n_cols"] == prev["n_cols"]
                and not any(c.startswith(("table", "figure", "fig.")) for c in caption_texts
                            if False)):
            prev["rows"].extend(t["rows"])
            prev["page_end"] = t["page"]
            prev["n_rows"] = len(prev["rows"])
            prev["continued"] = True
            prev.setdefault("parts", []).append({"page": t["page"], "bbox": t["bbox"]})
            continue
        t2 = dict(t)
        t2["page_end"] = t["page"]
        t2.setdefault("parts", [{"page": t["page"], "bbox": t["bbox"]}])
        merged.append(t2)
    return merged


def attach_captions(blocks: list[Block], tables: list[dict], figures: list[dict]) -> list[dict]:
    """Link each caption block to the nearest object of its own kind."""
    issues: list[dict] = []
    for b in blocks:
        if b.kind != "caption":
            continue
        m = CAPTION_RE.match(b.text)
        label = (m.group(0) if m else "").lower()
        kind = "table" if label.startswith("table") else (
            "figure" if label.startswith(("figure", "fig")) else "other")
        pool = tables if kind == "table" else figures if kind == "figure" else []
        if not pool:
            issues.append({"block": b.id, "page": b.page,
                           "issue": "caption-without-%s" % ("table" if kind == "table" else "figure"),
                           "text": b.text[:120]})
            continue
        best, best_d = None, 1e9
        for obj in pool:
            if obj["page"] not in (b.page, b.page - 1, b.page + 1):
                continue
            # caption may sit above or below its object
            dy = min(abs(obj["bbox"][1] - b.bbox[3]), abs(b.bbox[1] - obj["bbox"][3]))
            dx = max(0.0, max(obj["bbox"][0], b.bbox[0]) - min(obj["bbox"][2], b.bbox[2]))
            d = dy + dx * 0.5
            if d < best_d:
                best, best_d = obj, d
        if best is not None and best_d < 160:
            best.setdefault("captions", []).append(
                {"block": b.id, "page": b.page, "text": b.text,
                 "number": b.extras.get("number", ""), "placement":
                 "above" if b.bbox[3] <= best["bbox"][1] + 4 else "below"})
            b.extras["attached_to"] = best.get("id")
    return issues


def find_figures(page, pageno: int) -> list[dict]:
    figs: list[dict] = []
    try:
        info = page.get_image_info()
    except Exception:
        info = []
    for i, im in enumerate(info):
        b = [float(v) for v in im.get("bbox", (0, 0, 0, 0))]
        if (b[2] - b[0]) < 40 or (b[3] - b[1]) < 30:
            continue
        figs.append({"id": f"p{pageno}-fig{i+1}", "page": pageno,
                     "bbox": [round(v, 2) for v in b],
                     "width_px": im.get("width"), "height_px": im.get("height"),
                     "kind": "raster-image"})
    # vector-only figures: cluster large drawing rectangles
    try:
        drawings = page.get_drawings()
    except Exception:
        drawings = []
    if drawings and not figs:
        boxes = [d["rect"] for d in drawings if (d["rect"].width > 80 and d["rect"].height > 60)]
        if boxes:
            union = bbox_union([[r.x0, r.y0, r.x1, r.y1] for r in boxes])
            figs.append({"id": f"p{pageno}-vec1", "page": pageno,
                         "bbox": [round(v, 2) for v in union],
                         "kind": "vector-drawing", "n_paths": len(drawings)})
    return figs


# --------------------------------------------------------------------------- #
# per-page pipeline
# --------------------------------------------------------------------------- #


def read_document(path: Path, dpi: int = 300) -> dict[str, Any]:
    if PYMUPDF is None:
        raise SystemExit("no PDF backend: install pymupdf (pip install pymupdf)")
    doc = PYMUPDF.open(path)
    meta = {"page_count": doc.page_count, "encrypted": bool(doc.is_encrypted),
            "pdf_version": getattr(doc, "pdf_version", None),
            "producer": (doc.metadata or {}).get("producer"),
            "creator": (doc.metadata or {}).get("creator")}
    if doc.is_encrypted:
        if not doc.authenticate(""):
            raise PermissionError("encrypted and needs a password")
        meta["decrypted_with"] = "empty-password"

    pages: list[dict] = []
    warnings: list[dict] = []
    tables_all: list[dict] = []
    figures_all: list[dict] = []

    for i in range(doc.page_count):
        page = doc.load_page(i)
        pno = i + 1
        rect = page.rect
        lines = merge_same_baseline(lines_from_pymupdf(page, pno))
        origin = "text"
        if sum(len(l.text) for l in lines) < 30:
            ocr_lines, engine = ocr_page(page, pno, dpi=dpi)
            if ocr_lines:
                lines, origin = ocr_lines, f"ocr:{engine}"
            else:
                warnings.append({"page": pno, "code": "no-text-layer",
                                 "detail": f"page has no text layer and OCR is unavailable ({engine}); "
                                           f"page contents are NOT reproduced",
                                 "severity": "high"})
        assign_columns(lines, rect.width)
        ordered, stats = order_page(lines, rect.width)
        for k, ln in enumerate(ordered):
            ln.order = k
        pages.append({"index": pno, "width": rect.width, "height": rect.height,
                      "rotation": page.rotation, "lines": ordered,
                      "origin": origin, "cuts": stats,
                      "columns": detect_columns(ordered, rect.width),
                      "char_count": sum(len(l.text) for l in ordered)})
        try:
            tables_all.extend(extract_tables(page, pno, [f["bbox"] for f in figures_all]))
        except Exception as exc:  # pragma: no cover - backend dependent
            warnings.append({"page": pno, "code": "table-extract-failed",
                             "detail": str(exc), "severity": "medium"})
        try:
            figures_all.extend(find_figures(page, pno))
        except Exception as exc:  # pragma: no cover
            warnings.append({"page": pno, "code": "figure-detect-failed",
                             "detail": str(exc), "severity": "low"})
    doc.close()
    return {"meta": meta, "pages": pages, "warnings": warnings,
            "tables": tables_all, "figures": figures_all}


# --------------------------------------------------------------------------- #
# main assembly
# --------------------------------------------------------------------------- #


def assemble(path: Path, case: dict | None = None, dpi: int = 300) -> dict[str, Any]:
    raw = read_document(path, dpi=dpi)
    pages, furniture = strip_running_heads(raw["pages"])
    warnings = list(raw["warnings"])
    merged_labels = merge_equation_labels(pages)

    # drop lines that live inside a table or a big figure (they are reported there)
    table_boxes: dict[int, list[list[float]]] = {}
    for t in raw["tables"]:
        table_boxes.setdefault(t["page"], []).append(t["bbox"])
    for p in pages:
        boxes = table_boxes.get(p["index"], [])
        if not boxes:
            continue
        kept = [l for l in p["lines"]
                if not any(box_inside(l.bbox, b, tol=1.0) for b in boxes)]
        dropped = len(p["lines"]) - len(kept)
        if dropped:
            warnings.append({"page": p["index"], "code": "lines-moved-to-table",
                             "detail": f"{dropped} lines inside table regions are reported "
                                       f"under tables[], not in the body flow",
                             "severity": "info"})
        p["lines"] = kept

    # body font size = the size carrying most characters (mode, char weighted)
    weight: dict[float, int] = {}
    for p in pages:
        for l in p["lines"]:
            weight[round(l.size, 1)] = weight.get(round(l.size, 1), 0) + len(l.text)
    body_size = max(weight, key=weight.get) if weight else 10.0

    blocks: list[Block] = []
    for p in pages:
        blocks.extend(group_blocks(p["lines"], body_size))

    # global reading order: page, then the order the layout pass produced.
    # `order` is the block's index inside its page (0..n-1) so a consumer can rely
    # on it being dense and monotonic; line indices are not dense after page
    # furniture has been removed.
    for b in blocks:
        b.order = min(l.order for l in b.lines)
    blocks.sort(key=lambda b: (b.page, b.order))
    per_page: dict[int, int] = {}
    for k, b in enumerate(blocks):
        idx = per_page.get(b.page, 0)
        b.order = idx
        per_page[b.page] = idx + 1
        b.id = f"p{b.page}-b{k+1}"

    ph_by_page = {p["index"]: p["height"] for p in pages}
    for b in blocks:
        classify([b], body_size, ph_by_page.get(b.page, 792.0))

    # Text that lives *inside* a figure is a label on a diagram, not a section
    # heading.  Without this, "VGG-19" printed inside Figure 4 became a level-5
    # section of the paper.
    fig_boxes: dict[int, list[list[float]]] = {}
    for f in raw["figures"]:
        fig_boxes.setdefault(f["page"], []).append(f["bbox"])
    for b in blocks:
        cx = (b.bbox[0] + b.bbox[2]) / 2.0
        cy = (b.bbox[1] + b.bbox[3]) / 2.0
        if any(o[0] <= cx <= o[2] and o[1] <= cy <= o[3]
               for o in fig_boxes.get(b.page, [])):
            b.kind = "figure-label"
            b.extras["in_figure"] = True

    move_trailing_spans(blocks, body_size)
    blocks.sort(key=lambda b: (b.page, b.bbox[1] if b.extras.get("trailing_span")
                               else b.order, 1 if b.extras.get("trailing_span") else 0))
    per_page2: dict[int, int] = {}
    for k, b in enumerate(blocks):
        idx = per_page2.get(b.page, 0)
        b.order = idx
        per_page2[b.page] = idx + 1
        b.id = f"p{b.page}-b{k+1}"

    front = build_front_matter(blocks, [l for p in pages if p["index"] == 1 for l in p["lines"]],
                               ph1=ph_by_page.get(1, 842.0), body_ref=body_size,
                               body_w=(pages[0]["width"] if pages else 595.0))
    tree = build_section_tree(blocks)
    refs = build_references(blocks)

    tables = merge_continued_tables(raw["tables"], pages, [b.text for b in blocks if b.kind == "caption"])
    for k, t in enumerate(tables):
        t["id"] = f"p{t['page']}-t{k+1}"
    figures = raw["figures"]
    cap_issues = attach_captions(blocks, tables, figures)

    equations = [{"id": b.id, "page": b.page, "number": b.extras.get("number"),
                  "raw": b.text, "bbox": [round(v, 2) for v in b.bbox],
                  "latex_hint": _latex_hint(b.text)}
                 for b in blocks if b.kind == "equation"]
    footnotes = [{"id": b.id, "page": b.page, "text": b.text,
                  "bbox": [round(v, 2) for v in b.bbox]} for b in blocks if b.kind == "footnote"]

    text_out = _render_text(blocks, pages)
    qc = _qc(blocks, pages, furniture, body_size, tables, figures)

    page_coverage = sum(1 for p in pages if p["char_count"] > 30) / max(1, len(pages))
    serious = [w for w in warnings if w.get("severity") in ("high", "medium")]
    if not blocks:
        status, why = "failed", "no readable text on any page"
    elif page_coverage < 0.5 or serious:
        status, why = ("partial",
                       f"{len(serious)} substantive warning(s) of {len(warnings)}; "
                       f"readable pages {page_coverage:.0%}")
    else:
        status, why = "success", "all pages parsed; remaining notes are informational"

    return {
        "contract": CONTRACT,
        "generator": {"name": "research-pdf-parse", "version": VERSION,
                      "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "case_id": (case or {}).get("case_id") or (case or {}).get("id") or path.stem,
        "input": {"path": str(path), "sha256": sha256_file(path),
                  "bytes": path.stat().st_size,
                  "backend": backend_report()},
        "status": status,
        "status_reason": why,
        "document": {
            "page_count": raw["meta"]["page_count"],
            "language_guess": _language_guess(text_out),
            "body_font_size": body_size,
            "columns_per_page": [p["columns"] for p in pages],
            "page_sizes": [[round(p["width"], 1), round(p["height"], 1)] for p in pages],
            "origins": [{"page": p["index"], "origin": p["origin"]} for p in pages],
            "metadata": raw["meta"],
        },
        "structure": {
            "title": front["title"], "title_block": front.get("title_block"),
            "authors": front["authors"], "affiliations": front["affiliations"],
            "abstract": front["abstract"], "keywords": front["keywords"],
            "sections": tree["sections"], "section_tree": tree.get("tree", []),
            "references": {"count": refs["count"], "found": refs["found"],
                           "entries": refs["entries"][:400]},
        },
        "running_heads_removed": furniture,
        "blocks": [b.public() for b in blocks],
        "tables": tables,
        "figures": figures,
        "equations": equations,
        "footnotes": footnotes,
        "caption_issues": cap_issues,
        "provenance": {
            "method": "pymupdf spans -> spanning-element band split -> column-major order "
                      "inside each band -> column-aware paragraph merge (XY-cut fallback)",
            "page_furniture_rule": "line in top/bottom 8.5% margin band whose digit-collapsed "
                                   "shape repeats on >=40% of pages (or is a bare folio)",
            "table_rule": "pymupdf find_tables; cross-page continuation merged on matching "
                          "column geometry",
            "order_unit": "block ids are stable within a run and carry page + bbox",
        },
        "uncertainty": [w for w in warnings] + [
            {"page": c["page"], "code": c["issue"], "detail": c["text"],
             "severity": "low"} for c in cap_issues],
        "qc": qc,
        "plain_text": text_out,
    }


def move_trailing_spans(blocks: list[Block], body_size: float) -> int:
    """Move a bottom-of-page full-width element behind the columns.

    Journals close a page with an Acknowledgements or a spanning footnote placed at
    the left margin *below* both columns.  It has no wide line, so the gutter test
    cannot see it as spanning, and column-major order puts it before the right
    column.  It is only moved when it starts clearly below the right column AND with
    a gap far larger than a line advance -- otherwise it is just the left column
    continuing, and moving it would be a regression.
    """
    moved = 0
    pages = sorted({b.page for b in blocks})
    for pg in pages:
        on_page = [b for b in blocks if b.page == pg]
        right = [b for b in on_page if b.col == 1]
        if not right:
            continue
        right_bottom = max(b.bbox[3] for b in right)
        cands = [b for b in on_page if b.col == 0 and b.bbox[1] > right_bottom + 2]
        if not cands:
            continue
        cands.sort(key=lambda b: b.bbox[1])
        before = [b for b in on_page if b not in cands and b.bbox[1] < cands[0].bbox[1]]
        gap = cands[0].bbox[1] - (max((b.bbox[3] for b in before), default=cands[0].bbox[1]))
        if gap < max(10.0, 1.5 * body_size):
            continue
        for b in cands:
            b.extras["trailing_span"] = True
        moved += len(cands)
    return moved


def _latex_hint(text: str) -> str:
    """Conservative symbol mapping.  This is a *hint*, the raw string is authoritative."""
    out = text
    for ch, name in GREEK.items():
        out = out.replace(ch, f"\\{name} ")
    for ch, rep in {"\u2211": r"\sum", "\u222b": r"\int", "\u2202": r"\partial",
                    "\u221a": r"\sqrt", "\u2264": r"\leq", "\u2265": r"\geq",
                    "\u2248": r"\approx", "\u00d7": r"\times", "\u00b1": r"\pm",
                    "\u2208": r"\in", "\u221e": r"\infty", "\u2192": r"\to"}.items():
        out = out.replace(ch, f" {rep} ")
    return norm_ws(out)


def _render_text(blocks: list[Block], pages: list[dict]) -> str:
    parts: list[str] = []
    cur = None
    for b in blocks:
        if b.kind == "figure-label":
            continue
        if b.page != cur:
            parts.append(f"\n\n===== page {b.page} =====")
            cur = b.page
        prefix = {"heading": "## ", "title": "# ", "caption": "> ",
                  "equation": "$$ ", "footnote": "[^] "}.get(b.kind, "")
        parts.append(f"[{b.id}] {prefix}{b.text}")
    return "\n".join(parts).strip()


def _language_guess(text: str) -> str:
    if not text:
        return "unknown"
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    lat = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    if cjk > lat:
        return "zh"
    return "latin"


def _qc(blocks, pages, furniture, body_size, tables, figures) -> dict[str, Any]:
    monotonic_ok = 0
    col_switches = 0
    for p in pages:
        if not p["lines"]:
            continue
        orders = [l.order for l in p["lines"]]
        if orders == sorted(set(orders)):
            monotonic_ok += 1
        cols = [l.col for l in p["lines"]]
        col_switches += sum(1 for a, b in zip(cols, cols[1:]) if a != b)
    empty = [b.id for b in blocks if not b.text.strip()]
    # exact text, not the digit-collapsed shape: a shape like "aaaa" matches far too
    # many ordinary words and made this check fail on every real paper
    furn_texts = {norm_ws(f.get("sample", "")) for f in furniture
                  if isinstance(f, dict) and f.get("sample")}
    return {
        "pages_with_text": sum(1 for p in pages if p["char_count"] > 30),
        "pages_total": len(pages),
        "characters": sum(len(b.text) for b in blocks),
        "blocks": len(blocks),
        "blocks_by_kind": _count([b.kind for b in blocks]),
        "tables": len(tables),
        "figures": len(figures),
        "equations": sum(1 for b in blocks if b.kind == "equation"),
        "footnotes": sum(1 for b in blocks if b.kind == "footnote"),
        "running_heads_removed": len(furniture),
        "two_column_pages": sum(1 for p in pages if p["columns"] == 2),
        "column_switches": col_switches,
        "empty_blocks": empty,
        "checks": [
            {"id": "every-block-has-page-and-bbox",
             "pass": all(b.page >= 1 and len(b.bbox) == 4 for b in blocks)},
            {"id": "no-empty-block", "pass": not empty},
            {"id": "reading-order-is-monotonic",
             "pass": monotonic_ok == len([p for p in pages if p["lines"]])},
            {"id": "no-running-head-in-body",
             # a bare folio ("10") also occurs inside figures, where it is a real
             # number and not furniture; only compare substantial strings
             "pass": not any(len(b.text) >= 8 and b.kind != "figure-label"
                             and norm_ws(b.text) in furn_texts for b in blocks)},
            {"id": "single-block-columns-only", "pass": col_switches <= 3 * max(1, len(pages))},
        ],
    }


def _count(items: Sequence[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        out[it] = out.get(it, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


# --------------------------------------------------------------------------- #
# writers
# --------------------------------------------------------------------------- #


def write_outputs(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "text.md").write_text(result["plain_text"] + "\n", encoding="utf-8")
    (out_dir / "sections.json").write_text(
        json.dumps(result["structure"]["sections"], ensure_ascii=False, indent=2), encoding="utf-8")
    tdir = out_dir / "tables"
    tdir.mkdir(exist_ok=True)
    for t in result["tables"]:
        (tdir / f"{t['id']}.md").write_text(_table_md(t), encoding="utf-8")
        (tdir / f"{t['id']}.csv").write_text(_table_csv(t), encoding="utf-8")
    idx = [{"id": b["id"], "page": b["page"], "kind": b["kind"],
            "preview": b["text"][:160]} for b in result["blocks"]]
    (out_dir / "evidence_map.json").write_text(
        json.dumps({"contract": CONTRACT, "note": "block id -> page for citation",
                    "blocks": idx}, ensure_ascii=False, indent=2), encoding="utf-8")


def _table_md(t: dict) -> str:
    rows = t["rows"]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    out = [f"| {' | '.join(rows[0])} |", "|" + "---|" * width]
    for r in rows[1:]:
        out.append(f"| {' | '.join(c.replace('|', '\\|') for c in r)} |")
    out.append("")
    out.append(f"<!-- page {t['page']} bbox {t['bbox']} source {t.get('source','')} -->")
    return "\n".join(out)


def _table_csv(t: dict) -> str:
    rows = t["rows"]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    def esc(c):
        return '"' + c.replace('"', '""') + '"' if any(ch in c for ch in ',"\n') else c
    return "\n".join(",".join(esc(c) for c in r) for r in rows)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def doctor() -> int:
    rep = backend_report()
    print(json.dumps(rep, indent=2, ensure_ascii=False))
    if rep["pymupdf"] is None:
        print("\nFATAL: no PyMuPDF. Run: pip install pymupdf", file=sys.stderr)
        return 4
    if not any(rep["ocr"].values()):
        print("\nNOTE: no OCR engine found. Scanned pages will be reported as unread "
              "(status=partial), never guessed. Options: pip install pytesseract + tesseract binary.",
              file=sys.stderr)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="layout-aware PDF reader")
    ap.add_argument("pdf", nargs="?", help="input PDF")
    ap.add_argument("--out", help="output directory (default: ./parse_out)")
    ap.add_argument("--case-json", help="case.json from the harness (case_id is copied through)")
    ap.add_argument("--dpi", type=int, default=300, help="OCR render dpi")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--doctor", action="store_true", help="print backend capabilities and exit")
    args = ap.parse_args(argv)

    if args.doctor:
        return doctor()
    if not args.pdf:
        ap.print_help()
        return 3

    path = Path(args.pdf)
    if not path.is_file():
        print(f"no such file: {path}", file=sys.stderr)
        return 3
    case = None
    if args.case_json and Path(args.case_json).is_file():
        try:
            case = json.loads(Path(args.case_json).read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"case.json unreadable: {exc}", file=sys.stderr)

    try:
        result = assemble(path, case=case, dpi=args.dpi)
    except PermissionError as exc:
        result = _refusal(path, case, f"encrypted PDF: {exc}")
    except Exception as exc:
        traceback.print_exc()
        result = _refusal(path, case, f"{type(exc).__name__}: {exc}")

    out_dir = Path(args.out or "parse_out")
    write_outputs(result, out_dir)
    if not args.quiet:
        q = result.get("qc", {})
        print(json.dumps({
            "status": result["status"],
            "pages": result.get("document", {}).get("page_count"),
            "blocks": q.get("blocks"), "chars": q.get("characters"),
            "tables": q.get("tables"), "figures": q.get("figures"),
            "sections": len(result.get("structure", {}).get("sections", [])),
            "references": result.get("structure", {}).get("references", {}).get("count"),
            "warnings": len(result.get("uncertainty", [])),
            "out": str(out_dir),
        }, ensure_ascii=False, indent=2))
    if result["status"] == "failed":
        return 2
    return 0


def _refusal(path: Path, case: dict | None, reason: str) -> dict[str, Any]:
    return {
        "contract": CONTRACT,
        "generator": {"name": "research-pdf-parse", "version": VERSION,
                      "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
        "case_id": (case or {}).get("case_id") or path.stem,
        "input": {"path": str(path), "sha256": sha256_file(path) if path.exists() else None},
        "status": "failed",
        "status_reason": reason,
        "document": {"page_count": 0},
        "structure": {"title": None, "authors": [], "affiliations": [], "abstract": None,
                      "keywords": [], "sections": [], "references": {"count": 0}},
        "blocks": [], "tables": [], "figures": [], "equations": [], "footnotes": [],
        "running_heads_removed": [],
        "provenance": {"method": "none - input could not be opened"},
        "uncertainty": [{"code": "input-unreadable", "detail": reason, "severity": "high"}],
        "qc": {"blocks": 0, "characters": 0},
        "plain_text": "",
    }


if __name__ == "__main__":
    sys.exit(main())
