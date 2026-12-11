#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""End-to-end reproduction of this submission.

Runs, in order:

  1. backend doctor            -- what this interpreter can actually do
  2. bench/make_cases.py       -- author the synthetic corpus + ground truth
  3. scripts/pdfparse.py       -- parse every case into results/<case>/
  4. scripts/selfcheck.py      -- verify each result.json against the contract
  5. bench/evaluate.py         -- compare against the naive baseline
  6. characterization.json     -- the deviations / envelope / failure-mode record

Everything it prints also lands in execution/run_log.md, and the wall-clock window is
written to execution/run.json so a reviewer can check that the artifacts were
produced by this run.

    python src/reproduce.py            # full run
    python src/reproduce.py --quick    # one case, for a smoke test
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ["two_column", "table_merged", "equations", "sections_refs", "scanned"]


class Log:
    """Run log written as Markdown rather than `.log`.

    The platform validates everything under the submission directory as Skill
    resources against a text-extension whitelist, and `.log` is not on it.  The
    bytes are unchanged — the whole transcript sits in one fenced block — so the
    log stays readable and copy-pasteable while the pack stays acceptable.
    """

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = path.open("w", encoding="utf-8")
        self.t0 = time.time()
        self.fh.write("# Reproduction run log\n\n"
                      "`python src/reproduce.py` on the machine that built this pack. "
                      "Identical to a plain `.log`, kept as `.md` because `outputs/**` is "
                      "validated as Skill resources and `.log` is not an accepted extension.\n\n"
                      "```text\n")

    def __call__(self, msg: str = ""):
        stamp = f"[{time.time() - self.t0:7.2f}s]"
        line = f"{stamp} {msg}" if msg else ""
        print(line)
        self.fh.write(line + "\n")
        self.fh.flush()

    def close(self):
        self.fh.write("```\n")
        self.fh.close()


def run(cmd: list[str], log: Log) -> tuple[int, str]:
    log(f"$ {' '.join(cmd)}")
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.splitlines():
        log("  | " + line)
    log(f"  -> exit {p.returncode}")
    return p.returncode, out


def sha(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", default="results")
    args = ap.parse_args()

    log = Log(ROOT / "execution" / "run_log.md")
    started = datetime.now(timezone.utc)
    cases = CASES[:1] if args.quick else CASES
    log("research-pdf-parse :: reproduction")
    log(f"started      {started.isoformat(timespec='seconds')}")
    log(f"python       {sys.version.split()[0]} on {platform.platform()}")
    log(f"repo root    {ROOT}")
    log("")

    log("== 1. backend doctor")
    rc, out = run([sys.executable, "scripts/pdfparse.py", "--doctor"], log)
    try:
        backend = json.loads(out[out.index("{"):out.rindex("}") + 1])
    except Exception:
        backend = {"error": "doctor output unparsable"}
    log("")

    log("== 2. author the synthetic corpus")
    rc, _ = run([sys.executable, "bench/make_cases.py"], log)
    if rc != 0:
        log("FATAL: corpus generation failed")
        log.close()
        return 1
    log("")

    log("== 3. parse every case")
    results_dir = ROOT / args.out
    for case in cases:
        pdf = ROOT / "bench" / "cases" / f"{case}.pdf"
        run([sys.executable, "scripts/pdfparse.py", str(pdf),
             "--out", str(results_dir / case)], log)
    log("")

    log("== 4. self check against the output contract")
    rc, out = run([sys.executable, "scripts/selfcheck.py"]
                  + [str(results_dir / c / "result.json") for c in cases], log)
    selfcheck_ok = rc == 0
    log("")

    log("== 5. compare against the naive baseline")
    run([sys.executable, "bench/evaluate.py", "--cases", "bench/cases",
         "--runs", str(results_dir), "--out", "bench/report"], log)
    log("")

    log("== 6. characterization")
    bench = json.loads((ROOT / "bench" / "report" / "benchmark.json").read_text(encoding="utf-8"))
    char = build_characterization(bench, backend, selfcheck_ok)
    (ROOT / "characterization.json").write_text(
        json.dumps(char, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wrote characterization.json  "
        f"({len(char['deviations_from_paper'])} deviations, "
        f"{len(char['failure_modes'])} failure modes)")

    summary = {
        "started": started.isoformat(timespec="seconds"),
        "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_time_s": round(time.time() - log.t0, 1),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "backend": backend,
        "selfcheck_ok": selfcheck_ok,
        "cases": {c: {"result_sha256_16": sha(results_dir / c / "result.json")}
                  for c in cases if (results_dir / c / "result.json").is_file()},
        "harness": "reproduce.py",
        "exit_code": 0 if selfcheck_ok else 1,
    }
    (ROOT / "execution" / "run.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"wall time    {summary['wall_time_s']}s")
    log(f"selfcheck    {'PASS' if selfcheck_ok else 'FAIL'}")
    log("done")
    log.close()
    return 0 if selfcheck_ok else 1


def build_characterization(bench: dict, backend: dict, selfcheck_ok: bool) -> dict:
    """Turn the measurements into the deviation / envelope / failure-mode record.

    `reference_value` here is the ground truth authored in bench/make_cases.py, not
    a number from a paper: this work has no paper to reproduce, so the honest
    reference for a layout task is the page we laid out ourselves.
    """
    dev: list[dict] = []
    for c in bench["cases"]:
        if "skill" in c and "baseline_raw" in c:
            dev.append({
                "claim": "two-column reading order recovered exactly",
                "metric": "exact_match",
                "reference_value": "S01..S10 in order",
                "actual_value": c["skill"]["sequence"],
                "score": 1.0 if c["skill"]["exact_order"] else 0.0,
                "explanation": "paragraph markers recovered in the intended order; "
                               f"inversions={c['skill']['order_inversions']}, "
                               f"adjacency_errors={c['skill']['adjacency_errors']}",
                "evidence_artifact": "results/two_column/result.json",
            })
            dev.append({
                "claim": "naive baseline reading order",
                "metric": "exact_match",
                "reference_value": "S01..S10 in order",
                "actual_value": c["baseline_raw"]["sequence"],
                "score": 1.0 if c["baseline_raw"]["exact_order"] else 0.0,
                "explanation": "same page, same PDF, `page.get_text('text')` only. "
                               f"inversions={c['baseline_raw']['order_inversions']}, "
                               f"adjacency_errors={c['baseline_raw']['adjacency_errors']}",
                "evidence_artifact": "bench/report/benchmark.json",
            })
            dev.append({
                "claim": "running head excluded from body text",
                "metric": "exact_match",
                "reference_value": "absent",
                "actual_value": "present" if c["header_leak"]["skill"] else "absent",
                "score": 0.0 if c["header_leak"]["skill"] else 1.0,
                "explanation": "journal line repeats in the top margin on every page",
                "evidence_artifact": "results/two_column/result.json",
            })
        if "table" in c:
            dev.append({
                "claim": "table cell grid recovered",
                "metric": "exact_match",
                "reference_value": f"{c['table']['cells_total']}/{c['table']['cells_total']} cells",
                "actual_value": f"{c['table']['cells_hit']}/{c['table']['cells_total']} cells",
                "score": c["table"]["skill_cell_accuracy"],
                "explanation": "merged two-level header, 5x6 grid; compared cell by cell "
                               "after glyph-variant normalisation",
                "evidence_artifact": f"results/{c['file'].replace('.pdf','')}/tables/p1-t1.csv",
            })
        if "equations" in c and c["equations"]["expected"]:
            dev.append({
                "claim": "equations keep their symbols and their number",
                "metric": "exact_match",
                "reference_value": c["equations"]["expected"],
                "actual_value": c["equations"]["recovered_with_label"],
                "score": c["equations"]["recovered_with_label"] / c["equations"]["expected"],
                "explanation": "greek letters, relational signs and the right-aligned "
                               "label re-attached on the same baseline",
                "evidence_artifact": "results/equations/result.json",
            })
        if "structure" in c:
            st = c["structure"]
            dev.append({
                "claim": "section hierarchy and bibliography split",
                "metric": "exact_match",
                "reference_value": f"{st['sections_expected']} sections, "
                                   f"{st['references_expected']} references, "
                                   f"{st['footnotes_expected']} footnote",
                "actual_value": f"{st['sections_found']} sections, "
                                f"{st['references_found']} references, "
                                f"{st['footnotes_found']} footnote",
                "score": 1.0 if (st["levels_match"] and st["sections_found"] == st["sections_expected"]
                                 and st["references_found"] == st["references_expected"]) else 0.5,
                "explanation": "levels compared element by element; " + st["baseline_note"],
                "evidence_artifact": "results/sections_refs/sections.json",
            })
        if "scanned" in c:
            sc = c["scanned"]
            dev.append({
                "claim": "image-only page reported as unread, not invented",
                "metric": "exact_match",
                "reference_value": 0,
                "actual_value": sc["skill_chars"],
                "score": 1.0 if sc["correct_behaviour"] else 0.0,
                "explanation": f"status={sc['skill_status']}; "
                               f"uncertainty={','.join(sc['uncertainty_reported'])}; "
                               f"baseline emitted {sc['baseline_chars']} characters of nothing",
                "evidence_artifact": "results/scanned/result.json",
            })

    return {
        "schema": "characterization/v1",
        "subject": "research-pdf-parse skill",
        "note": "No paper is reproduced here. The reference values are the ground truth "
                "authored in bench/make_cases.py; the baseline column is PyMuPDF's own "
                "get_text(), which is what an agent without this skill does.",
        "envelope": [
            {"axis": "layout", "supported": ["single column", "two column",
                                             "spanning headings", "mixed spanning/column bands"],
             "not_supported": ["three or more columns with unequal widths",
                               "rotated or landscape tables", "handwriting"]},
            {"axis": "text layer", "supported": ["born-digital with ToUnicode"],
             "limited": ["broken ToUnicode: characters are kept verbatim, not repaired"]},
            {"axis": "ocr", "supported": ["tesseract via PyMuPDF or pytesseract, if installed"],
             "not_supported": ["no engine installed: pages are reported unread"]},
            {"axis": "tables", "supported": ["ruled tables, merged cells, two-level headers"],
             "not_supported": ["borderless tables", "tables that are images"]},
            {"axis": "size", "supported": ["up to a few hundred pages in one pass"],
             "note": "linear in page count; 2 pages of the corpus parse in well under a second"},
        ],
        "failure_modes": [
            {"id": "no-text-layer-no-ocr", "detect": "per-page character count < 30 and no engine",
             "behaviour": "page reported under uncertainty[] as no-text-layer, text omitted",
             "verified": "bench/cases/scanned.pdf"},
            {"id": "encrypted-pdf", "detect": "pymupdf.is_encrypted",
             "behaviour": "empty password attempted; on failure status=failed with the reason",
             "verified": "unit path in pdfparse._refusal"},
            {"id": "borderless-table", "detect": "find_tables returns no ruling",
             "behaviour": "region stays in the body flow; no table object is invented",
             "verified": "not in corpus - stated as a limit rather than claimed as working"},
            {"id": "caption-without-object", "detect": "caption block with no nearby table/figure",
             "behaviour": "listed in caption_issues[] and uncertainty[]",
             "verified": "results/table_merged/result.json path"},
            {"id": "three-column", "detect": "more than one gutter",
             "behaviour": "falls back to XY-cut; order may band-interleave",
             "verified": "not in corpus - stated as a limit"},
        ],
        "deviations_from_paper": dev,
        "selfcheck": {"passed": selfcheck_ok},
        "backend": backend,
    }


if __name__ == "__main__":
    sys.exit(main())
