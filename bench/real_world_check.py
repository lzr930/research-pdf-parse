#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Structural sanity check on a real paper, for use by a reviewer.

The scored corpus is synthetic (bench/make_cases.py) because the platform owns the
real cases.  This script is the counterweight: point it at any journal PDF and it
prints the structural indicators a reader would check by hand — was the column model
applied, did the section levels come out monotone, how many references were split,
which pages could not be read.

It does **not** score anything: there is no ground truth for an arbitrary paper.
It reports, so a human can judge.

    python bench/real_world_check.py path/to/paper.pdf
    python bench/real_world_check.py path/to/paper.pdf --json out.json
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import pdfparse  # noqa: E402


def check(pdf: Path) -> dict:
    with tempfile.TemporaryDirectory() as td:
        result = pdfparse.assemble(pdf)
    doc = result["document"]
    secs = result["structure"]["sections"]
    levels = [s["level"] for s in secs]
    # levels should never jump by more than one: a jump means a heading was missed
    jumps = [(levels[i - 1], levels[i]) for i in range(1, len(levels))
             if levels[i] - levels[i - 1] > 1]
    kinds: dict[str, int] = {}
    for b in result["blocks"]:
        kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
    return {
        "file": pdf.name,
        "sha256_16": result["input"]["sha256"][:16],
        "status": result["status"],
        "reason": result["status_reason"],
        "pages": doc["page_count"],
        "columns_per_page": doc["columns_per_page"],
        "pages_with_two_columns": sum(1 for c in doc["columns_per_page"] if c == 2),
        "title": result["structure"]["title"],
        "authors": [a["text"][:120] for a in result["structure"]["authors"]],
        "affiliations": len(result["structure"]["affiliations"]),
        "abstract_chars": len((result["structure"]["abstract"] or {}).get("text", "")),
        "sections": len(secs),
        "section_level_jumps": jumps,
        "first_sections": [(s["level"], s["title"][:48]) for s in secs[:10]],
        "references": result["structure"]["references"]["count"],
        "tables": len(result["tables"]),
        "table_header_rows": [t.get("header_rows") for t in result["tables"][:6]],
        "figures": len(result["figures"]),
        "equations": len(result["equations"]),
        "footnotes": len(result["footnotes"]),
        "captions": kinds.get("caption", 0),
        "figure_labels": kinds.get("figure-label", 0),
        "blocks": len(result["blocks"]),
        "characters": result["qc"]["characters"],
        "checks": {c["id"]: c["pass"] for c in result["qc"]["checks"]},
        "uncertainty": [(u.get("page"), u.get("code")) for u in result["uncertainty"]][:12],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    out = []
    for p in args.pdf:
        path = Path(p)
        if not path.is_file():
            print(f"missing: {path}", file=sys.stderr)
            continue
        rep = check(path)
        out.append(rep)
        if not args.quiet:
            print(f"\n=== {rep['file']} ({rep['sha256_16']})")
            print(f"  status          {rep['status']} — {rep['reason']}")
            print(f"  pages           {rep['pages']}  (two-column pages: {rep['pages_with_two_columns']})")
            print(f"  title           {rep['title']}")
            print(f"  authors         {', '.join(rep['authors'])[:110] or '(none)'}")
            print(f"  sections        {rep['sections']}   level jumps: {rep['section_level_jumps'] or 'none'}")
            for lv, t in rep["first_sections"][:6]:
                print(f"    L{lv}  {t}")
            print(f"  references      {rep['references']}   tables {rep['tables']}   figures {rep['figures']}")
            print(f"  equations       {rep['equations']}   footnotes {rep['footnotes']}   captions {rep['captions']}")
            print(f"  blocks/chars    {rep['blocks']} / {rep['characters']}")
            print(f"  checks          {rep['checks']}")
            if rep["uncertainty"]:
                print(f"  uncertainty     {rep['uncertainty'][:6]}")
    if args.json:
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
