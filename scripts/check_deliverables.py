#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified final gate for /app/output deliverables.

Usage:
    python scripts/check_deliverables.py --case /input/case.json \
        --outdir /app/output [--skill-dir /skills/weekly-skill] \
        [--min-dpi 300] [--out deliverables_check.json]

Checks required files, non-empty content, UTF-8 decoding, JSON parseability,
result.json contract via validate_result, consistency_check, figure files via
check_figure_files, credential-looking strings, and optional Skill resource
limits (<=50 text files, <=500KB each, <=2MB total). Exits nonzero on errors.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_result import validate as validate_result  # noqa: E402
from check_figure_files import check as check_figures  # noqa: E402

VERSION = "1.0.0"
REQUIRED = ["result.json", "cleaned_table.csv", "quality_report.md", "change_log.json",
            "rules.json", "input_manifest.json", "consistency_check.json", "run.log",
            "validate_result.json"]
JSON_FILES = ["result.json", "change_log.json", "rules.json", "input_manifest.json",
              "consistency_check.json", "validate_result.json", "summary.json"]
SECRET_PATTERNS = [
    re.compile(r"\basp_[A-Za-z0-9]{16,}"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(api[_-]?key|password|secret)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"),
]


def main() -> int:
    ap = argparse.ArgumentParser(description="Final deliverables checker")
    ap.add_argument("--case", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--skill-dir", default=None)
    ap.add_argument("--min-dpi", type=float, default=300)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    outdir = os.path.abspath(args.outdir)
    report = {"version": VERSION, "outdir": outdir, "status": "ok", "errors": [], "warnings": [],
              "files_present": {}, "json_parse": {}, "utf8": {}, "credentials": [],
              "result_validation": None, "consistency_check": None, "figure_check": None,
              "skill_resource_check": None}

    # 1) required files and raw snapshot
    for name in REQUIRED:
        p = os.path.join(outdir, name)
        present = os.path.isfile(p) and os.path.getsize(p) > 0
        report["files_present"][name] = present
        if not present:
            report["errors"].append(f"missing or empty required file: {name}")
    snaps = glob.glob(os.path.join(outdir, "raw_snapshot.*"))
    report["files_present"]["raw_snapshot.*"] = bool(snaps)
    if not snaps:
        report["errors"].append("missing required file: raw_snapshot.*")

    # 2) JSON parse + UTF-8 + secret scan over all text-like files
    text_exts = (".json", ".csv", ".tsv", ".md", ".txt", ".log", ".py", ".svg", ".yaml", ".yml")
    for root, _, files in os.walk(outdir):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, outdir).replace("\\", "/")
            if name.endswith(text_exts):
                try:
                    data = open(full, "rb").read()
                    text = data.decode("utf-8")
                    report["utf8"][rel] = True
                except UnicodeDecodeError as e:
                    report["utf8"][rel] = False
                    report["errors"].append(f"not valid UTF-8: {rel}: {e}")
                    text = ""
                for pat in SECRET_PATTERNS:
                    if pat.search(text):
                        report["credentials"].append(rel)
                        break
            elif name.lower().endswith((".png", ".jpg", ".jpeg", ".pdf")):
                report["utf8"][rel] = "binary-artifact"  # runtime artifacts allowed
    if report["credentials"]:
        report["errors"].append("credential-looking strings found in: " +
                                ", ".join(sorted(set(report["credentials"]))))

    for name in JSON_FILES:
        p = os.path.join(outdir, name)
        if os.path.isfile(p):
            try:
                json.load(open(p, encoding="utf-8"))
                report["json_parse"][name] = True
            except Exception as e:  # noqa: BLE001
                report["json_parse"][name] = False
                report["errors"].append(f"invalid JSON {name}: {e}")

    # 3) result contract validation
    res_path = os.path.join(outdir, "result.json")
    if os.path.isfile(res_path):
        vr = validate_result(args.case, res_path)
        report["result_validation"] = {"ok": vr.get("ok"), "errors": vr.get("errors", []),
                                       "warnings": vr.get("warnings", []),
                                       "missing_fields": vr.get("missing_fields", []),
                                       "missing_files": vr.get("missing_files", [])}
        if not vr.get("ok"):
            report["errors"].extend([f"result contract: {e}" for e in vr.get("errors", [])])

    # 4) consistency check
    cc_path = os.path.join(outdir, "consistency_check.json")
    if os.path.isfile(cc_path):
        try:
            cc = json.load(open(cc_path, encoding="utf-8"))
            report["consistency_check"] = {"consistent": cc.get("consistent")}
            if cc.get("consistent") is not True:
                report["errors"].append("consistency_check.json is not consistent=true")
        except Exception as e:  # noqa: BLE001
            report["errors"].append(f"cannot read consistency_check.json: {e}")

    # 5) figure check (if manifest exists)
    fig_dir = os.path.join(outdir, "figures")
    fig_manifest = os.path.join(fig_dir, "figure_manifest.json")
    if os.path.isfile(fig_manifest):
        fc = check_figures(fig_dir, args.min_dpi, None)
        report["figure_check"] = {"status": fc.get("status"), "errors": fc.get("errors", []),
                                  "figures": len(fc.get("figures", []))}
        if fc.get("status") != "ok":
            report["errors"].extend([f"figure check: {e}" for e in fc.get("errors", [])])
        json.dump(fc, open(os.path.join(fig_dir, "figure_check.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)

    # 6) optional Skill resource limits
    if args.skill_dir:
        files = []
        for root, _, names in os.walk(args.skill_dir):
            for n in names:
                if n.endswith((".py", ".md", ".json", ".txt", ".csv", ".tsv", ".svg", ".yaml", ".yml")):
                    files.append(os.path.join(root, n))
        total = sum(os.path.getsize(f) for f in files)
        max_sz = max((os.path.getsize(f) for f in files), default=0)
        ok = len(files) <= 50 and max_sz <= 500 * 1024 and total <= 2 * 1024 * 1024
        report["skill_resource_check"] = {"files": len(files), "total_bytes": total,
                                          "max_bytes": max_sz, "ok": ok}
        if not ok:
            report["errors"].append(f"Skill resource limits exceeded: {len(files)} files, {total} bytes, max {max_sz}")

    report["status"] = "ok" if not report["errors"] else "failed"
    out = args.out or os.path.join(outdir, "deliverables_check.json")
    json.dump(report, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"status": report["status"], "errors": report["errors"],
                      "warnings": report["warnings"], "figure_check": report["figure_check"],
                      "skill_resource_check": report["skill_resource_check"]},
                     ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
