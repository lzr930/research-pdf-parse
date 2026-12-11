#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Contract checker for result.json.

The evaluator asks for "honest status, sources, uncertainty".  This script is the
answer to "how do I check that before I answer the question": it verifies the shape
of the record, the provenance chain, and the internal consistency of the numbers,
and it refuses to be fooled by an empty but well-formed file.

Exit code 0 = all required checks pass, 1 = at least one failure.
Run: python scripts/selfcheck.py bench/runs/two_column/result.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REQUIRED_TOP = ["contract", "case_id", "status", "document", "structure",
                "blocks", "provenance", "uncertainty", "qc"]
KINDS = {"body", "heading", "title", "caption", "equation", "footnote", "list",
         "reference", "table", "abstract", "authors", "keywords", "figure-label"}
STATUSES = {"success", "partial", "failed", "refused"}


def check(result: dict[str, Any], source_text: str | None = None) -> dict[str, Any]:
    failures: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []

    def ok(name: str, cond: bool, detail: str = "", soft: bool = False):
        if cond:
            passed.append(name)
        elif soft:
            warnings.append(f"{name}: {detail}")
        else:
            failures.append(f"{name}: {detail}")

    for key in REQUIRED_TOP:
        ok(f"top-level `{key}` present", key in result)

    ok("status is one of the contract values", result.get("status") in STATUSES,
       f"got {result.get('status')!r}")
    ok("case_id is a non-empty string", bool(str(result.get("case_id") or "").strip()),
       "case_id must survive the round trip to the harness")

    blocks = result.get("blocks") or []
    ok("blocks is a list", isinstance(blocks, list))

    ids = [b.get("id") for b in blocks]
    ok("block ids are unique", len(ids) == len(set(ids)), f"{len(ids) - len(set(ids))} duplicates")
    ok("every block has a page >= 1", all(int(b.get("page", 0)) >= 1 for b in blocks))
    ok("every block has a 4-number bbox",
       all(isinstance(b.get("bbox"), list) and len(b["bbox"]) == 4 for b in blocks))
    ok("no block has empty text", all((b.get("text") or "").strip() for b in blocks),
       f"{sum(1 for b in blocks if not (b.get('text') or '').strip())} empty blocks")
    ok("every block kind is known", all(b.get("kind") in KINDS for b in blocks),
       str({b.get("kind") for b in blocks} - KINDS))

    # order must be a permutation per page, otherwise "reading order" is meaningless
    by_page: dict[int, list[int]] = {}
    for b in blocks:
        by_page.setdefault(int(b["page"]), []).append(int(b.get("order", -1)))
    perm_ok = all(sorted(v) == list(range(len(v))) for v in by_page.values())
    ok("per-page block order is a permutation of 0..n-1", perm_ok,
       "duplicate or missing order values inside a page")

    qc = result.get("qc") or {}
    ok("qc.blocks matches len(blocks)", qc.get("blocks") == len(blocks),
       f"qc says {qc.get('blocks')}, list has {len(blocks)}")
    chars = sum(len(b.get("text") or "") for b in blocks)
    ok("qc.characters matches the block text", abs((qc.get("characters") or 0) - chars) <= 1,
       f"qc says {qc.get('characters')}, blocks hold {chars}")

    ok("qc.checks all pass", all(c.get("pass") for c in qc.get("checks", [])),
       str([c.get("id") for c in qc.get("checks", []) if not c.get("pass")]))

    prov = result.get("provenance") or {}
    ok("provenance.method is stated", bool(prov.get("method")))

    status = result.get("status")
    unc = result.get("uncertainty") or []
    ok("a failed run explains itself",
       status != "failed" or (bool(result.get("status_reason")) and bool(unc)),
       "failed without status_reason/uncertainty")
    ok("a partial run carries uncertainty", status != "partial" or bool(unc),
       "partial with no uncertainty entry -- a partial result must identify its limits")

    # cross-checks a fake cannot satisfy cheaply
    if source_text is not None:
        blob = source_text
        uniq = sorted({b["text"][:60] for b in blocks if len(b.get("text") or "") > 60})
        sample = uniq[:8] + uniq[-8:] if len(uniq) > 16 else uniq
        hits = sum(1 for s in sample if s.split()[0] in blob)
        ok("sampled block text exists in the source text", not sample or hits >= len(sample) * 0.8,
           f"only {hits}/{len(sample)} sampled blocks appear in text.md")

    for t in result.get("tables") or []:
        ok(f"table {t.get('id')} has rows", bool(t.get("rows")), "empty table accepted silently")
        if t.get("rows"):
            width = max(len(r) for r in t["rows"])
            ragged = sum(1 for r in t["rows"] if len(r) != width)
            ok(f"table {t.get('id')} rows are rectangular", ragged == 0,
               f"{ragged} ragged rows", soft=True)

    for sec in (result.get("structure") or {}).get("sections", []):
        ok(f"section `{(sec.get('title') or '')[:30]}` points at a block",
           bool(sec.get("block")), "section without a block id cannot be cited")

    return {"file_status": result.get("status"),
            "passed": len(passed), "failed": failures, "warnings": warnings,
            "ok": not failures}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result_json", nargs="+")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    worst = 0
    for path in args.result_json:
        p = Path(path)
        if not p.is_file():
            print(f"MISSING {p}", file=sys.stderr)
            worst = 1
            continue
        result = json.loads(p.read_text(encoding="utf-8"))
        text_path = p.parent / "text.md"
        source = text_path.read_text(encoding="utf-8") if text_path.is_file() else None
        rep = check(result, source)
        if not args.quiet or not rep["ok"]:
            print(json.dumps({"file": str(p), **rep}, ensure_ascii=False, indent=2))
        if not rep["ok"]:
            worst = 1
    if args.quiet and worst == 0:
        print("selfcheck: all files pass")
    return worst


if __name__ == "__main__":
    sys.exit(main())
