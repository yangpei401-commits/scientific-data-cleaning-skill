#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extract tables from a PDF with provenance (page/table/engine).

Usage:
    python scripts/extract_pdf_tables.py --pdf /input/paper.pdf --outdir /app/work/pdf_tables

Engines tried in order:
  1) pdfplumber (if installed) - real table extraction with bbox
  2) pdftotext -layout (poppler CLI) - heuristic block extraction, page-level
     text saved as well for auditable fallback
If no engine is available, writes manifest status=blocked_missing_dependency
and exits 2. Never invents table values; extracted cells are written as strings.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

VERSION = "1.0.0"


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def clean_cell(v):
    if v is None:
        return ""
    return str(v).replace("\n", " ").strip()


def write_table(rows, path):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        for row in rows:
            w.writerow([clean_cell(c) for c in row])


def via_pdfplumber(pdf, outdir, manifest):
    import pdfplumber  # type: ignore
    pages_meta = []
    total = 0
    with pdfplumber.open(pdf) as doc:
        manifest["engine"] = "pdfplumber"
        manifest["pages"] = len(doc.pages)
        for pi, page in enumerate(doc.pages, 1):
            tables = page.extract_tables() or []
            for ti, table in enumerate(tables, 1):
                rows = [[clean_cell(c) for c in r] for r in table if any(clean_cell(c) for c in r)]
                if not rows:
                    continue
                rel = f"page{pi}_table{ti}.csv"
                p = os.path.join(outdir, rel)
                write_table(rows, p)
                pages_meta.append({"page": pi, "table": ti, "file": rel,
                                   "rows": len(rows), "columns": max(len(r) for r in rows),
                                   "sha256": sha(p),
                                   "bbox": [round(x, 2) for x in page.bbox] if page.bbox else None})
                total += 1
    manifest["tables"] = pages_meta
    manifest["table_count"] = total
    manifest["status"] = "ok" if total else "text_only"
    if not total:
        manifest["warnings"].append("pdfplumber found no tables; inspect PDF manually or use text pages")


def via_pdftotext(pdf, outdir, manifest):
    exe = shutil.which("pdftotext")
    if not exe:
        raise FileNotFoundError("pdftotext not found")
    proc = subprocess.run([exe, "-layout", pdf, "-"], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-1000:])
    manifest["engine"] = "pdftotext-layout (heuristic)"
    pages = proc.stdout.split("\f")
    tables = []
    warnings = manifest["warnings"]
    for pi, page_text in enumerate(pages, 1):
        if not page_text.strip():
            continue
        text_path = os.path.join(outdir, f"page{pi}_text.txt")
        open(text_path, "w", encoding="utf-8").write(page_text)
        lines = page_text.splitlines()
        # contiguous lines containing at least 2 runs of 2+ spaces => candidate table block
        block = []

        def flush(block_lines, block_idx):
            if len(block_lines) < 2:
                return
            rows = []
            for ln in block_lines:
                parts = [p.strip() for p in re.split(r"\s{2,}", ln.strip()) if p.strip()]
                if len(parts) >= 2:
                    rows.append(parts)
            if len(rows) < 2:
                return
            ncol = max(len(r) for r in rows)
            rows = [r + [""] * (ncol - len(r)) for r in rows]
            rel = f"page{pi}_table{len([t for t in tables if t['page'] == pi]) + 1}.csv"
            p = os.path.join(outdir, rel)
            write_table(rows, p)
            tables.append({"page": pi, "table": block_idx, "file": rel,
                           "rows": len(rows), "columns": ncol, "sha256": sha(p),
                           "text_file": f"page{pi}_text.txt", "bbox": None,
                           "extraction_note": "heuristic whitespace columns; verify against page text"})

        block_idx = 0
        for ln in lines:
            if len(re.findall(r"\S{1,}\s{2,}\S{1,}", ln)) >= 1 and len(re.split(r"\s{2,}", ln.strip())) >= 2:
                block.append(ln)
            else:
                if len(block) >= 2:
                    block_idx += 1
                    flush(block, block_idx)
                block = []
        if len(block) >= 2:
            block_idx += 1
            flush(block, block_idx)
    manifest["tables"] = tables
    manifest["table_count"] = len(tables)
    manifest["status"] = "ok" if tables else "text_only"
    if not tables:
        warnings.append("no heuristic tables detected; page text files saved for Agent/PDF parsing")
    else:
        warnings.append("heuristic whitespace extraction; verify each table against page text before use")


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract PDF tables with provenance")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--engine", default="auto", choices=["auto", "pdfplumber", "pdftotext"])
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    manifest = {"version": VERSION, "pdf": os.path.abspath(args.pdf),
                "pdf_sha256": sha(args.pdf), "generated_at": datetime.now(timezone.utc).isoformat(),
                "status": "failed", "engine": None, "tables": [], "table_count": 0,
                "warnings": [], "errors": []}
    try:
        if args.engine in ("auto", "pdfplumber"):
            try:
                via_pdfplumber(args.pdf, args.outdir, manifest)
            except ImportError:
                if args.engine == "pdfplumber":
                    raise
                via_pdftotext(args.pdf, args.outdir, manifest)
        else:
            via_pdftotext(args.pdf, args.outdir, manifest)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "pdftotext not found" in msg or "No module named" in msg:
            manifest["status"] = "blocked_missing_dependency"
            manifest["errors"].append(msg)
        else:
            manifest["status"] = "failed"
            manifest["errors"].append(msg)
    json.dump(manifest, open(os.path.join(args.outdir, "pdf_extract_manifest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps({k: manifest[k] for k in
                      ("status", "engine", "table_count", "pdf_sha256", "warnings", "errors")},
                     ensure_ascii=False, indent=2))
    return 0 if manifest["status"] in ("ok", "text_only") else (2 if manifest["status"] == "blocked_missing_dependency" else 1)


if __name__ == "__main__":
    sys.exit(main())
