#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check that result.json honours the case's output_contract and case_id.

Usage:
    python scripts/validate_result.py --case /input/case.json --result /app/output/result.json

Writes a machine-readable report next to the result (validate_result.json) and
exits nonzero when a required contract field or the case_id is missing. The
output_contract shape is read defensively: a dict of field -> spec, a list of
field names/specs, or a schema with {"fields": [...]} are all understood.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

META_KEYS = {"type", "description", "version", "title", "notes", "required", "fields",
             "properties", "schema", "output_contract", "outputContract"}


def collect_required(contract):
    names = []
    if contract is None:
        return names
    if isinstance(contract, str):
        return [contract]
    if isinstance(contract, dict):
        for key in ("fields", "required", "required_fields", "properties", "schema"):
            if key in contract:
                names.extend(collect_required(contract[key]))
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
                    names.extend(collect_required(item))
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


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


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate result.json against case.json output_contract")
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    report = {"case": args.case, "result": args.result, "ok": False, "missing_fields": [],
              "warnings": [], "checked_fields": [], "case_id": {"expected": None, "actual": None, "ok": None}}
    try:
        case = json.load(open(args.case, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        report["warnings"].append(f"cannot read case.json: {e}")
        case = {}
    try:
        result = json.load(open(args.result, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        report["warnings"].append(f"cannot read result.json: {e}")
        result = {}

    expected_id = find_case_id(case)
    actual_id = result.get("case_id") if isinstance(result, dict) else None
    if expected_id is not None:
        report["case_id"] = {"expected": expected_id, "actual": actual_id,
                             "ok": str(actual_id) == expected_id}
    else:
        report["case_id"] = {"expected": None, "actual": actual_id,
                             "ok": bool(actual_id)}

    contract = None
    if isinstance(case, dict):
        contract = case.get("output_contract", case.get("outputContract"))
        if contract is None and isinstance(case.get("input"), dict):
            contract = case["input"].get("output_contract", case["input"].get("outputContract"))
    required = collect_required(contract)
    report["checked_fields"] = required
    if isinstance(result, dict):
        missing = [k for k in required if k not in result]
    else:
        missing = list(required)
    report["missing_fields"] = missing

    # referenced artifacts should exist relative to the result directory
    result_dir = os.path.dirname(os.path.abspath(args.result))
    referenced = []
    if isinstance(result, dict):
        for key in ("cleaned_table", "quality_report", "change_log", "rules"):
            val = result.get(key)
            if isinstance(val, str) and val:
                referenced.append(val)
    missing_files = [p for p in referenced if not os.path.exists(os.path.join(result_dir, p))]
    if missing_files:
        report["warnings"].append("referenced files not found next to result.json: " + ", ".join(missing_files))

    if not isinstance(result, dict):
        report["warnings"].append("result.json is not a JSON object")
    elif "status" not in result:
        report["warnings"].append("result.json has no status field (ok/partial/failed)")

    report["ok"] = (not missing) and bool(report["case_id"].get("ok"))
    out_path = args.out or os.path.join(result_dir, "validate_result.json")
    try:
        json.dump(report, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except OSError as e:
        report["warnings"].append(f"cannot write validation report: {e}")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
