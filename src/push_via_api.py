#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Push the working tree to GitHub through the Git Data API.

`git push` cannot reach github.com from this machine (the CONNECT proxy returns
502), while api.github.com is reachable.  So the same commit is created server
side: one tree containing every file, one commit whose parent is the current
remote head, then the branch ref is moved.

Usage: python src/push_via_api.py OWNER/REPO --message "..." [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "__pycache__", "bench/runs", "bench/cases"}


def call(args: list[str], payload: dict | None = None) -> dict:
    cmd = ["gh", "api"] + args
    if payload is not None:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                        encoding="utf-8") as fh:
            json.dump(payload, fh)
            tmp = fh.name
        cmd += ["--input", tmp]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
    finally:
        if payload is not None:
            os.unlink(tmp)
    if p.returncode != 0:
        raise SystemExit(f"gh api failed: {p.stderr.strip()}")
    return json.loads(p.stdout) if p.stdout.strip() else {}


def files() -> list[Path]:
    out = []
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT).as_posix()
        if not p.is_file():
            continue
        if any(rel == d or rel.startswith(d + "/") for d in SKIP_DIRS):
            continue
        if p.suffix.lower() == ".pdf":
            continue          # text-only submission; PDFs are generated at run time
        out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--message", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    fs = files()
    total = sum(p.stat().st_size for p in fs)
    print(f"{len(fs)} files, {total/1024:.0f} KB")

    ref = call([f"repos/{args.repo}/git/ref/heads/master"])
    head = ref["object"]["sha"]
    print("remote head", head[:10])

    entries = []
    for p in fs:
        rel = p.relative_to(ROOT).as_posix()
        entries.append({"path": rel, "mode": "100644", "type": "blob",
                        "content": p.read_text(encoding="utf-8", errors="replace")})
    if args.dry_run:
        print(json.dumps([e["path"] for e in entries], ensure_ascii=False, indent=2))
        return 0

    tree = call([f"repos/{args.repo}/git/trees", "--method", "POST"],
                {"tree": entries})
    print("tree", tree["sha"][:10], "entries", len(tree.get("tree", [])))

    commit = call([f"repos/{args.repo}/git/commits", "--method", "POST"],
                  {"message": args.message, "tree": tree["sha"], "parents": [head]})
    print("commit", commit["sha"][:10])

    call([f"repos/{args.repo}/git/refs/heads/master", "--method", "PATCH"],
         {"sha": commit["sha"], "force": False})
    print("ref moved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
