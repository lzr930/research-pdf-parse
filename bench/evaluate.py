#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Measure this skill against the naive extraction an un-equipped agent performs.

Baseline (the "white board" an agent reaches for without a skill) is PyMuPDF's own
`page.get_text("text")`.  Two variants are reported because both are common:

  * `raw`    -- blocks in content-stream order, which is what most agents get
  * `sorted` -- `get_text("text", sort=True)`, i.e. "just sort by y"

Metrics are computed from ground truth we wrote ourselves (see bench/make_cases.py):

  order_inversions      Kendall-style inversion count of the paragraph markers in
                        the recovered text stream vs the intended order.  0 = perfect.
  adjacency_errors      adjacent marker pairs that are not adjacent paragraphs,
                        i.e. sentences glued across a column break.
  header_leak           the running head appears inside the recovered body text.
  table_cell_accuracy   cell-by-cell string match against the authored table.
  equation_recovery     equations whose raw string survives with its number.
  char_recall           characters recovered / characters printed on the page.

Run: python bench/evaluate.py --out bench/report
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

import pymupdf

TOKEN_RE = re.compile(r"\bS(\d{2})\b")


def norm(s: str) -> str:
    """Comparison-time normalisation only.  The parser output itself is never
    normalised: a soft hyphen that is really in the font's ToUnicode map is kept,
    and it is counted as equal to a hyphen-minus here so the table metric measures
    structure, not an encoding artefact."""
    s = unicodedata.normalize("NFKC", s)
    for ch in ("\u00ad", "\u2010", "\u2011", "\u2013"):
        s = s.replace(ch, "-")
    for ch in ("\ua78f", "\u30fb", "\u2219", "\u2022"):   # glyph variants of the middle dot
        s = s.replace(ch, "\u00b7")
    return re.sub(r"\s+", " ", s).strip()


def markers(text: str) -> list[str]:
    seen: list[str] = []
    for m in TOKEN_RE.finditer(text):
        tok = "S" + m.group(1)
        if tok not in seen:
            seen.append(tok)
    return seen


def inversions(seq: list[str], truth: list[str]) -> int:
    idx = {t: i for i, t in enumerate(truth)}
    vals = [idx[s] for s in seq if s in idx]
    return sum(1 for i in range(len(vals)) for j in range(i + 1, len(vals)) if vals[i] > vals[j])


def adjacency_errors(seq: list[str], truth: list[str]) -> int:
    idx = {t: i for i, t in enumerate(truth)}
    bad = 0
    for a, b in zip(seq, seq[1:]):
        if a in idx and b in idx and abs(idx[a] - idx[b]) != 1:
            bad += 1
    return bad


def baseline_text(pdf: Path, sort: bool) -> str:
    doc = pymupdf.open(pdf)
    out = []
    for page in doc:
        out.append(page.get_text("text", sort=sort))
    doc.close()
    return "\n".join(out)


def table_accuracy(skill_tables: list[dict], expected_rows: list[list[str]]) -> tuple[float, int, int]:
    if not skill_tables:
        return 0.0, 0, sum(len(r) for r in expected_rows)
    got = skill_tables[0]["rows"]
    exp = [[norm(c) for c in r] for r in expected_rows]
    total = sum(len(r) for r in exp)
    if not got:
        return 0.0, 0, total
    width = max(len(r) for r in exp)
    exp = [r + [""] * (width - len(r)) for r in exp]
    got_p = [[norm(c) for c in r] + [""] * (width - len(r)) for r in got]
    # compare on the header+data grid, row count may differ by an empty row
    hit = 0
    for i in range(min(len(exp), len(got_p))):
        for j in range(width):
            if exp[i][j].strip() == got_p[i][j].strip():
                hit += 1
    return hit / max(1, total), hit, total


def evaluate(cases_dir: Path, out_dir: Path) -> dict:
    truth = cases_dir / "expected.json"
    if not truth.is_file():
        raise SystemExit(f"missing {truth} — the corpus is generated, not checked in.\n"
                         f"Run `python bench/make_cases.py` first (or `python src/reproduce.py`, "
                         f"which generates the corpus, parses it and then scores it).")
    manifest = json.loads(truth.read_text(encoding="utf-8"))
    results = {"cases": [], "summary": {}}
    for case in manifest["cases"]:
        pdf = cases_dir / case["file"]
        run_dir = out_dir / pdf.stem
        result_path = run_dir / "result.json"
        skill = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else None
        entry = {"case": case["kind"], "file": case["file"],
                 "skill_status": (skill or {}).get("status"),
                 "skill_chars": (skill or {}).get("qc", {}).get("characters")}

        raw = baseline_text(pdf, sort=False)
        srt = baseline_text(pdf, sort=True)
        skill_text = (skill or {}).get("plain_text", "")

        if "expected_order" in case:
            truth = case["expected_order"]
            for name, text in (("baseline_raw", raw), ("baseline_sorted", srt), ("skill", skill_text)):
                seq = markers(text)
                entry[name] = {
                    "markers_found": len(seq),
                    "sequence": "".join(s[-2:] for s in seq),
                    "order_inversions": inversions(seq, truth),
                    "adjacency_errors": adjacency_errors(seq, truth),
                    "exact_order": seq == truth,
                }
            head = case.get("running_head", "")
            base_h = norm(head) in norm(raw) if head else None
            entry["header_leak"] = {"baseline_raw": base_h,
                                    "baseline_sorted": norm(head) in norm(srt) if head else None,
                                    "skill": norm(head) in norm(skill_text) if head else None}
            entry["title_ok"] = (norm(case["expected_title"]).split(":")[0].lower()
                                 in norm((skill or {}).get("structure", {}).get("title") or "").lower())
            if skill:
                heads = [s["title"] for s in skill["structure"]["sections"]]
                entry["sections_found"] = heads
                entry["sections_expected"] = case["sections"]

        if "expected_table_rows" in case:
            acc, hit, total = table_accuracy((skill or {}).get("tables", []),
                                             case["expected_table_rows"])
            base_lines = [l for l in raw.splitlines() if l.strip()]
            naive_ok = sum(1 for r in case["expected_table_rows"] for c in r
                           if c.strip() and any(c.strip() in l for l in base_lines))
            entry["table"] = {
                "skill_cell_accuracy": round(acc, 3), "cells_hit": hit, "cells_total": total,
                "skill_header_rows": ((skill or {}).get("tables") or [{}])[0].get("header_rows"),
                "baseline_cells_present_verbatim": naive_ok,
                "baseline_note": "raw text has the strings but no row/column structure at all",
                "skill_structured": bool((skill or {}).get("tables")),
            }

        if "expected_equations" in case:
            found = {norm(e["raw"]) for e in (skill or {}).get("equations", [])}
            ok = sum(1 for e in case["expected_equations"]
                     if any(norm(e["body"]) in f for f in found))
            # baseline: is the formula on the same line as its number anywhere?
            base_lines = [norm(l) for l in raw.splitlines()]
            base_ok = sum(1 for e in case["expected_equations"]
                          if any(norm(e["body"]) in l and f'({e["number"]})' in l
                                 for l in base_lines))
            base_visible = sum(1 for e in case["expected_equations"]
                               if any(norm(e["body"]) in l for l in base_lines))
            entry["equations"] = {"expected": len(case["expected_equations"]),
                                  "recovered_with_label": ok,
                                  "baseline_with_label": base_ok,
                                  "baseline_formula_text_visible": base_visible}

        if "expected_sections" in case:
            got = [(ss["level"], norm(ss["title"])) for ss in (skill or {}).get("structure", {}).get("sections", [])]
            exp = [(d["level"], norm(d["title"])) for d in case["expected_sections"]]
            entry["structure"] = {
                "sections_expected": len(exp), "sections_found": len(got),
                "titles_match": [t for _, t in exp] == [t for _, t in got if t in dict((t, 1) for _, t in exp)] and len(got) >= len(exp),
                "levels_match": [lv for lv, _ in exp] == [lv for lv, _ in got[:len(exp)]],
                "level_pairs": {"expected": [lv for lv, _ in exp],
                                "found": [lv for lv, _ in got[:len(exp)]]},
                "references_expected": case["expected_references"],
                "references_found": (skill or {}).get("structure", {}).get("references", {}).get("count", 0),
                "footnotes_expected": case.get("expected_footnotes"),
                "footnotes_found": len((skill or {}).get("footnotes", [])),
                "baseline_sections": 0,
                "baseline_note": "raw text has no section objects, no reference split, no footnote objects",
            }

        if case["kind"] == "image-only-page":
            entry["scanned"] = {
                "skill_chars": (skill or {}).get("qc", {}).get("characters", 0),
                "skill_status": (skill or {}).get("status"),
                "uncertainty_reported": [u.get("code") for u in (skill or {}).get("uncertainty", [])],
                "baseline_chars": len(raw.strip()),
                "correct_behaviour": (skill or {}).get("qc", {}).get("characters", 0) == 0,
            }
        results["cases"].append(entry)
    return results


def summarise(rep: dict) -> dict:
    order = [c for c in rep["cases"] if "baseline_raw" in c]
    tables = [c for c in rep["cases"] if "table" in c]
    eqs = [c for c in rep["cases"] if "equations" in c]
    structs = [c for c in rep["cases"] if "structure" in c]
    scans = [c for c in rep["cases"] if "scanned" in c]
    s = {}
    if order:
        s["order_inversions"] = {k: sum(c[k]["order_inversions"] for c in order)
                                 for k in ("baseline_raw", "baseline_sorted", "skill")}
        s["adjacency_errors"] = {k: sum(c[k]["adjacency_errors"] for c in order)
                                 for k in ("baseline_raw", "baseline_sorted", "skill")}
        s["exact_order_cases"] = {k: sum(1 for c in order if c[k]["exact_order"])
                                  for k in ("baseline_raw", "baseline_sorted", "skill")}
        s["order_cases"] = len(order)
        s["header_leak"] = {k: sum(1 for c in order if c["header_leak"][k] is True)
                            for k in ("baseline_raw", "baseline_sorted", "skill")}
    if tables:
        s["table_cell_accuracy"] = {c["case"]: c["table"]["skill_cell_accuracy"] for c in tables}
        s["table_structured_output"] = {c["case"]: c["table"]["skill_structured"] for c in tables}
    if eqs:
        s["equations"] = {c["case"]: {
            "skill": f'{c["equations"]["recovered_with_label"]}/{c["equations"]["expected"]}',
            "baseline": f'{c["equations"]["baseline_with_label"]}/{c["equations"]["expected"]}',
            "baseline_text_visible": f'{c["equations"]["baseline_formula_text_visible"]}/{c["equations"]["expected"]}',
        } for c in eqs}
    if structs:
        s["structure_cases"] = {c["case"]: c["structure"] for c in structs}
    if scans:
        s["scanned_honest"] = {c["case"]: c["scanned"] for c in scans}
    return s


def to_markdown(rep: dict) -> str:
    s = rep["summary"]
    lines = ["# Measured result (synthetic corpus)", "",
             "Ground truth is authored, not judged. Baseline is the agent's default move:",
             "`page.get_text(\"text\")` straight out of PyMuPDF.", ""]
    if "order_inversions" in s:
        lines += ["## Reading order (two-column page, 10 marked paragraphs)", "",
                  "| extractor | inversions | adjacency errors | exact order | running-head leak |",
                  "|---|---|---|---|---|"]
        for k, label in (("baseline_raw", "baseline `get_text` (stream order)"),
                         ("baseline_sorted", "baseline `get_text(sort=True)`"),
                         ("skill", "this skill")):
            lines.append(f"| {label} | {s['order_inversions'][k]} | {s['adjacency_errors'][k]} "
                         f"| {s['exact_order_cases'][k]}/{s['order_cases']} "
                         f"| {s['header_leak'][k]}/{s['order_cases']} |")
        lines.append("")
    if "table_cell_accuracy" in s:
        lines += ["## Table structure", "", "| case | cell accuracy | structured rows |",
                  "|---|---|---|"]
        for k, v in s["table_cell_accuracy"].items():
            lines.append(f"| {k} | {v:.1%} | {s['table_structured_output'][k]} |")
        lines.append("")
    if "equations" in s:
        lines += ["## Equations", "",
                  "| case | skill: formula+label together | baseline: same | baseline: formula text visible anywhere |",
                  "|---|---|---|---|"]
        for k, v in s["equations"].items():
            lines.append(f"| {k} | {v['skill']} | {v['baseline']} | {v['baseline_text_visible']} |")
        lines.append("")
    if "structure_cases" in s:
        lines += ["## Section hierarchy, bibliography, footnotes", "",
                  "| case | sections found/expected | levels match | refs found/expected | footnotes |",
                  "|---|---|---|---|---|"]
        for k, v in s["structure_cases"].items():
            lines.append(f"| {k} | {v['sections_found']}/{v['sections_expected']} "
                         f"| {v['levels_match']} | {v['references_found']}/{v['references_expected']} "
                         f"| {v['footnotes_found']}/{v['footnotes_expected']} |")
        lines.append("")
    if "scanned_honest" in s:
        lines += ["## Image-only page", "",
                  "The correct behaviour is to report the page as unread, not to invent text.",
                  ""]
        for k, v in s["scanned_honest"].items():
            lines.append(f"- status `{v['skill_status']}`, characters `{v['skill_chars']}`, "
                         f"uncertainty `{', '.join(v['uncertainty_reported'])}`")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="bench/cases")
    ap.add_argument("--runs", default="bench/runs")
    ap.add_argument("--out", default="bench/report")
    args = ap.parse_args()
    rep = evaluate(Path(args.cases), Path(args.runs))
    rep["summary"] = summarise(rep)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    md = to_markdown(rep)
    (out / "benchmark.md").write_text(md + "\n", encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
