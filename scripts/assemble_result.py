#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble /app/output/result.json and copy evidence files from a cleaning run.

Usage:
    python scripts/assemble_result.py --case /input/case.json \
        --workdir /app/work/cleaned --outdir /app/output \
        [--extra contract_values.json] [--status ok|partial|failed] \
        [--uncertainty "..."]

The script:
  1. copies the evidence files produced by clean_tabular.py to --outdir;
  2. builds a standard result.json (case_id, status, input, cleaned_table,
     results, anomalies, changes, rules, sources, uncertainty);
  3. includes every output_contract field found in case.json (values coming
     from the standard result, from --extra JSON, or heuristic mapping);
  4. runs validate_result.py on the assembled result.

Fields the script cannot infer from the cleaning run are left as null and
listed in result.json["contract_fill_required"]; fill them via --extra (a JSON
object whose keys are the contract field names). Never fabricate values.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

COPY_FILES = [
    "cleaned_table.csv", "quality_report.md", "change_log.json",
    "consistency_check.json", "summary.json", "input_manifest.json",
    "rules_used.json", "run.log",
]
COPY_GLOBS = ["raw_snapshot."]


def load_json(path, default=None):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def find_case_id(case: dict):
    for k in ("case_id", "caseId", "caseID", "id"):
        if isinstance(case.get(k), (str, int)) and str(case.get(k)).strip():
            return str(case.get(k))
    for k in ("case", "input", "meta"):
        sub = case.get(k)
        if isinstance(sub, dict):
            val = find_case_id(sub)
            if val:
                return val
    return None


META_KEYS = {"type", "description", "version", "title", "notes", "required", "fields",
             "properties", "schema", "output_contract", "outputContract"}


def collect_contract_fields(contract):
    names = []
    if contract is None:
        return names
    if isinstance(contract, dict):
        for key in ("fields", "required", "required_fields", "properties", "schema"):
            if key in contract:
                names.extend(collect_contract_fields(contract[key]))
        for k, v in contract.items():
            if k in META_KEYS:
                continue
            if isinstance(v, dict) and any(m in v for m in ("name", "field", "key")):
                names.append(str(v.get("name") or v.get("field") or v.get("key")))
            else:
                names.append(str(k))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                nm = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if nm:
                    names.append(str(nm))
                elif "properties" in item:
                    names.extend(collect_contract_fields(item))
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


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
    if "clean" in k and "table" in k:
        return result.get("cleaned_table")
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
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Assemble result.json and copy evidence files")
    ap.add_argument("--case", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--extra", default=None, help="JSON object with contract-specific fields")
    ap.add_argument("--status", default=None, choices=["ok", "partial", "failed"])
    ap.add_argument("--uncertainty", default=None)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    workdir = os.path.abspath(args.workdir)
    outdir = os.path.abspath(args.outdir)

    case = load_json(args.case, {}) or {}
    case_id = find_case_id(case)
    contract = case.get("output_contract", case.get("outputContract")) if isinstance(case, dict) else None
    if contract is None and isinstance(case.get("input"), dict):
        contract = case["input"].get("output_contract", case["input"].get("outputContract"))
    contract_fields = collect_contract_fields(contract)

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
    for prefix in COPY_GLOBS:
        for name in os.listdir(workdir):
            if name.startswith(prefix):
                shutil.copyfile(os.path.join(workdir, name), os.path.join(outdir, name))
                copied.append(name)
    # rules.json (readable copy of the rules actually applied)
    if rules_used.get("rules") is not None:
        json.dump(rules_used["rules"], open(os.path.join(outdir, "rules.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        copied.append("rules.json")

    # 2) standard result
    field_stats = summary.get("field_stats", [])
    missing = {s.get("field"): s.get("missing") for s in field_stats if isinstance(s, dict)}
    outliers = [c for c in changes if c.get("kind") == "outlier"]
    duplicates = summary.get("duplicate_group_details", {})
    status = args.status or summary.get("status") or "partial"
    if status not in ("ok", "partial", "failed"):
        status = "partial"
    if summary.get("status") == "empty_or_unreadable":
        status = "partial"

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
        "sources": ["input_manifest.json", "rules.json", "change_log.json",
                    "consistency_check.json", "quality_report.md", "run.log"],
        "uncertainty": args.uncertainty or (
            "机械清洗与一致性断言已完成；涉及主观判断的异常/重复处置见 quality_report.md 与 change_log.json。"
            "未对缺失或无效源值做任何填补，未推断总体统计。"),
        "consistency": {"consistent": consistency.get("consistent"),
                        "file": "consistency_check.json"},
    }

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
        if key in result and result[key] is not None:
            continue
        val = heuristic_value(key, result, changes, summary)
        if val is not None:
            result[key] = val
        elif key not in result:
            result[key] = None
            fill_required.append(key)
    if fill_required:
        result["contract_fill_required"] = fill_required
        if isinstance(result.get("uncertainty"), str):
            result["uncertainty"] += " 待补充的契约字段: " + ", ".join(fill_required) + "。"

    result_path = os.path.join(outdir, "result.json")
    json.dump(result, open(result_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    # 5) run validate_result.py if present
    vd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "validate_result.py")
    rc = 0
    if os.path.exists(vd):
        import subprocess
        rc = subprocess.call([sys.executable, vd, "--case", args.case, "--result", result_path])

    out = {
        "result": result_path,
        "copied_files": copied,
        "contract_fields": contract_fields,
        "contract_fill_required": fill_required,
        "validate_exit": rc,
        "note": "contract_fill_required 非空时，用 --extra <json> 提供这些字段的真实值后重新运行；不要留 null。",
    }
    json.dump(out, open(os.path.join(outdir, "assemble_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not fill_required else 2


if __name__ == "__main__":
    sys.exit(main())
