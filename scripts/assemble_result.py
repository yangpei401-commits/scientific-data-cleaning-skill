#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble result.json + evidence files + optional figure artifacts.

Usage:
    python scripts/assemble_result.py --case /input/case.json \
        --workdir /app/work/cleaned --outdir /app/output \
        [--figures-dir /app/work/figures] \
        [--extra contract_values.json] [--status ok|partial|failed] \
        [--uncertainty "..."]

Copies cleaning evidence and figure artifacts to --outdir, builds a standard
result.json, includes every output_contract field (from standard values,
--extra JSON, or conservative name heuristics), runs strict validation, and
writes assemble_report.json. Unknown contract fields become null and are listed
in contract_fill_required; supply them via --extra, never fabricate values.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from validate_result import collect_required, collect_specs, find_case_id, validate  # noqa: E402

COPY_FILES = [
    "cleaned_table.csv", "quality_report.md", "change_log.json",
    "consistency_check.json", "summary.json", "input_manifest.json",
    "rules_used.json", "rules_validation.json", "encoding_report.json", "run.log",
]
COPY_PREFIXES = ["raw_snapshot."]


def load_json(path, default=None):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def heuristic_value(key: str, result: dict, changes: list, summary: dict):
    k = key.lower()
    if "case" in k or k == "id":
        return result.get("case_id")
    if "status" in k:
        return result.get("status")
    if "missing" in k:
        return result.get("anomalies", {}).get("missing")
    if "outlier" in k:
        return result.get("anomalies", {}).get("outliers")
    if "duplicate" in k or "dedup" in k:
        return result.get("anomalies", {}).get("duplicates")
    if "quality" in k or "report" in k:
        return result.get("quality_report")
    if "clean" in k:
        return result.get("cleaned_table")
    if "change" in k:
        return result.get("changes")
    if "rule" in k:
        return result.get("rules")
    if "unit" in k:
        return [c for c in changes if c.get("kind") == "unit_convert"]
    if "encod" in k or "mojibake" in k or "乱码" in key:
        return [c for c in changes if str(c.get("kind", "")).startswith("mojibake")]
    if "date" in k:
        return [c for c in changes if str(c.get("kind", "")).startswith("date_")]
    if "source" in k:
        return result.get("sources")
    if "uncertain" in k or "limit" in k:
        return result.get("uncertainty")
    if "stat" in k or "summary" in k:
        return result.get("results")
    if "field" in k:
        return summary.get("field_stats", result.get("results", {}).get("field_stats"))
    if "dist" in k or "iqr" in k:
        return summary.get("distribution_check")
    if "row" in k:
        return summary.get("rows")
    if "col" in k:
        return summary.get("columns")
    if "consistent" in k:
        return summary.get("consistent")
    if "figure" in k or "chart" in k or "plot" in k:
        return result.get("figures")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble result.json and copy evidence files")
    ap.add_argument("--case", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--figures-dir", default=None)
    ap.add_argument("--extra", default=None)
    ap.add_argument("--status", default=None, choices=["ok", "partial", "failed"])
    ap.add_argument("--uncertainty", default=None)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    workdir = os.path.abspath(args.workdir)
    outdir = os.path.abspath(args.outdir)

    case = load_json(args.case, {}) or {}
    case_id = find_case_id(case)
    contract = None
    if isinstance(case, dict):
        contract = case.get("output_contract", case.get("outputContract"))
        if contract is None and isinstance(case.get("input"), dict):
            contract = case["input"].get("output_contract", case["input"].get("outputContract"))
    contract_fields = collect_required(contract)
    contract_specs = collect_specs(contract)

    summary = load_json(os.path.join(workdir, "summary.json"), {}) or {}
    manifest = load_json(os.path.join(workdir, "input_manifest.json"), {}) or {}
    rules_used = load_json(os.path.join(workdir, "rules_used.json"), {}) or {}
    changes = load_json(os.path.join(workdir, "change_log.json"), []) or []
    consistency = load_json(os.path.join(workdir, "consistency_check.json"), {}) or {}

    # 1) copy evidence files
    copied = []
    for name in COPY_FILES:
        src = os.path.join(workdir, name)
        if os.path.exists(src):
            shutil.copyfile(src, os.path.join(outdir, name))
            copied.append(name)
    for name in os.listdir(workdir):
        if any(name.startswith(p) for p in COPY_PREFIXES):
            shutil.copyfile(os.path.join(workdir, name), os.path.join(outdir, name))
            copied.append(name)
    if rules_used.get("rules") is not None:
        json.dump(rules_used["rules"], open(os.path.join(outdir, "rules.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        copied.append("rules.json")

    # 1b) optional figure artifacts (binary outputs are runtime artifacts)
    figures_info = None
    fig_dir = args.figures_dir or os.path.join(workdir, "figures")
    if os.path.isdir(fig_dir) and os.listdir(fig_dir):
        dst = os.path.join(outdir, "figures")
        os.makedirs(dst, exist_ok=True)
        for name in os.listdir(fig_dir):
            src = os.path.join(fig_dir, name)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(dst, name))
        fig_manifest = load_json(os.path.join(outdir, "figures", "figure_manifest.json"), {}) or {}
        fig_check = load_json(os.path.join(outdir, "figures", "figure_check.json"), {}) or {}
        figures_info = {
            "directory": "figures",
            "manifest": "figures/figure_manifest.json" if fig_manifest else None,
            "check": "figures/figure_check.json" if fig_check else None,
            "count": len(fig_manifest.get("figures", [])) if isinstance(fig_manifest, dict) else None,
            "status": fig_check.get("status") if isinstance(fig_check, dict) else None,
        }

    # 2) standard result
    field_stats = summary.get("field_stats", [])
    missing = {s.get("field"): s.get("missing") for s in field_stats if isinstance(s, dict)}
    outliers = [c for c in changes if c.get("kind") == "outlier"]
    duplicates = summary.get("duplicate_group_details", {})
    status = args.status or summary.get("status") or "partial"
    if status not in ("ok", "partial", "failed"):
        status = "partial"
    if summary.get("status") in ("empty_or_unreadable", None):
        status = args.status or "partial"

    result = {
        "case_id": case_id,
        "status": status,
        "input": {
            "files": [manifest.get("input_file")] if manifest.get("input_file") else [],
            "sha256": {manifest.get("input_file"): manifest.get("input_sha256")} if manifest.get("input_file") else {},
            "version": manifest.get("script_version"),
            "raw_snapshot": manifest.get("raw_snapshot"),
            "input_manifest": "input_manifest.json",
        },
        "cleaned_table": "cleaned_table.csv",
        "results": {
            "rows": summary.get("rows"),
            "columns": summary.get("columns"),
            "field_stats": field_stats,
            "distribution_check": summary.get("distribution_check", {}),
            "date_converted": summary.get("date_converted", 0),
            "date_invalid": summary.get("date_invalid", 0),
            "rounded_with_sig_figs": summary.get("rounded_with_sig_figs", 0),
            "headers": summary.get("headers", []),
        },
        "quality_report": "quality_report.md",
        "consistency_check": "consistency_check.json",
        "changes": {"count": len(changes), "log": "change_log.json"},
        "anomalies": {
            "missing": missing,
            "outliers": outliers,
            "duplicates": duplicates,
            "unexplained": [],
        },
        "rules": "rules.json",
        "sources": ["input_manifest.json", "rules.json", "rules_validation.json",
                    "change_log.json", "consistency_check.json", "quality_report.md", "run.log"],
        "uncertainty": args.uncertainty or (
            "机械清洗与一致性断言已完成；涉及主观判断的异常/重复处置见 quality_report.md 与 change_log.json。"
            "未对缺失或无效源值做任何填补，未推断总体统计。"),
        "consistency": {"consistent": consistency.get("consistent"),
                        "file": "consistency_check.json"},
    }
    if figures_info:
        result["figures"] = figures_info
        result["sources"].append("figures/figure_manifest.json")
    if summary.get("unit_warnings"):
        result["warnings"] = summary["unit_warnings"]

    # 3) merge --extra (contract-specific values supplied by the Agent)
    extra = load_json(args.extra, {}) if args.extra else {}
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k == "anomalies" and isinstance(v, dict):
                result["anomalies"].update(v)
            else:
                result[k] = v

    # 4) include every output_contract field
    fill_required = []
    for key in contract_fields:
        if key in result and result[key] is not None and result[key] != "":
            continue
        val = heuristic_value(key, result, changes, summary)
        if val is not None and val != "":
            result[key] = val
        elif key not in result:
            result[key] = None
            fill_required.append(key)
    # type coercion for declared simple types when unambiguous
    for key, spec in contract_specs.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("type"), str):
            continue
        if key in result and result[key] is not None:
            t = spec["type"].lower()
            v = result[key]
            if t in ("number", "integer") and isinstance(v, str):
                try:
                    result[key] = float(v) if t == "number" else int(float(v))
                except ValueError:
                    pass
    if fill_required:
        result["contract_fill_required"] = fill_required
        if isinstance(result.get("uncertainty"), str):
            result["uncertainty"] += " 待补充的契约字段: " + ", ".join(fill_required) + "。"

    result_path = os.path.join(outdir, "result.json")
    json.dump(result, open(result_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # 5) strict validation
    val_report = validate(args.case, result_path)
    json.dump(val_report, open(os.path.join(outdir, "validate_result.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    rc = 0 if val_report.get("ok") else 1

    out = {
        "result": result_path,
        "copied_files": copied,
        "contract_fields": contract_fields,
        "contract_fill_required": fill_required,
        "validate_exit": rc,
        "validate_errors": val_report.get("errors", []),
        "figures": figures_info,
        "note": "contract_fill_required 非空时，用 --extra <json> 提供这些字段的真实值后重新运行；不要留 null。",
    }
    json.dump(out, open(os.path.join(outdir, "assemble_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if (not fill_required and rc == 0) else 2


if __name__ == "__main__":
    sys.exit(main())
