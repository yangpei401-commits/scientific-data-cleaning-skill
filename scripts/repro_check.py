#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-run clean_tabular.py twice and report hash-level reproducibility.

Usage:
    python scripts/repro_check.py --data <file> --rules rules.json \
        --outdir /app/work/repro [--runs 2]
Writes reproducibility.json with per-file sha256 comparison across runs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

VERSION = "1.0.0"
CORE_FILES = ["cleaned_table.csv", "change_log.json", "summary.json", "quality_report.md",
              "consistency_check.json", "raw_snapshot"]


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description="Reproducibility hash check")
    ap.add_argument("--data", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--runs", type=int, default=2)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    clean = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clean_tabular.py")
    run_dirs = []
    for i in range(1, max(2, args.runs) + 1):
        od = os.path.join(args.outdir, f"run{i}")
        proc = subprocess.run([sys.executable, clean, "--data", args.data, "--rules", args.rules,
                               "--outdir", od], capture_output=True, text=True)
        if proc.returncode != 0:
            report = {"status": "failed", "error": f"run{i} exit {proc.returncode}",
                      "stderr": proc.stderr[-2000:]}
            json.dump(report, open(os.path.join(args.outdir, "reproducibility.json"), "w",
                                   encoding="utf-8"), ensure_ascii=False, indent=2)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1
        run_dirs.append(od)
    files = {}
    all_same = True
    for name in CORE_FILES:
        hashes = []
        for od in run_dirs:
            candidates = [os.path.join(od, name)]
            if name == "raw_snapshot":
                import glob
                candidates = glob.glob(os.path.join(od, "raw_snapshot.*"))
            found = next((p for p in candidates if os.path.isfile(p)), None)
            hashes.append(sha(found) if found else None)
        same = len(set(hashes)) == 1 and hashes[0] is not None
        all_same = all_same and same
        files[name] = {"hashes": hashes, "same": same}
    report = {"version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
              "data": os.path.abspath(args.data), "rules": os.path.abspath(args.rules),
              "runs": len(run_dirs), "core_files": files,
              "deterministic": all_same, "status": "ok" if all_same else "failed",
              "note": "run.log is excluded because it contains timestamps; compared files must be byte-identical across runs."}
    json.dump(report, open(os.path.join(args.outdir, "reproducibility.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if all_same else 1


if __name__ == "__main__":
    raise SystemExit(main())
