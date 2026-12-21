#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Strict check that result.json honours output_contract, types, case_id and references.

Usage:
    python scripts/validate_result.py --case /input/case.json --result /app/output/result.json

Writes validate_result.json next to result.json and exits nonzero on errors.
Checks:
  - case_id equals case.json's case_id (when present)
  - every output_contract field is present, non-null, non-empty
  - simple contract `type` declarations (string/number/integer/boolean/array/object)
  - status is one of ok/partial/failed when present
  - referenced relative artifact paths exist next to result.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

META_KEYS = {"type", "description", "version", "title", "notes", "required", "fields",
             "properties", "schema", "output_contract", "outputContract", "items",
             "enum", "format", "example", "default"}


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


def collect_specs(contract):
    """Return {field_name: spec_dict_or_description} for top-level fields."""
    specs = {}
    if isinstance(contract, dict):
        for key in ("fields", "required", "required_fields", "properties", "schema"):
            if key in contract:
                specs.update(collect_specs(contract[key]))
        for k, v in contract.items():
            if k in META_KEYS:
                continue
            if isinstance(v, dict) and any(m in v for m in ("name", "field", "key")):
                nm = str(v.get("name") or v.get("field") or v.get("key"))
                specs.setdefault(nm, v)
            else:
                specs.setdefault(str(k), v)
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                specs.setdefault(item, {})
            elif isinstance(item, dict):
                nm = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if nm:
                    specs.setdefault(str(nm), item)
                elif "properties" in item:
                    specs.update(collect_specs(item))
    return specs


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


def collect_nested_checks(contract):
    """Walk a JSON-Schema-like output_contract and return (path, spec, required)."""
    out = []

    def walk(node, prefix):
        if not isinstance(node, dict):
            return
        props = node.get("properties")
        if isinstance(props, dict):
            req = set(node.get("required", []) or [])
            for k, v in props.items():
                path = f"{prefix}.{k}" if prefix else k
                out.append((path, v, k in req))
                walk(v, path)
        items = node.get("items")
        if isinstance(items, dict):
            walk(items, prefix + "[]")

    if isinstance(contract, dict) and ("properties" in contract or str(contract.get("type", "")).lower() == "object"):
        walk(contract, "")
    return out


def _get_path(data, path):
    cur = data
    for part in path.split("."):
        if part.endswith("[]"):
            cur = cur.get(part[:-2]) if isinstance(cur, dict) else None
            return None, False  # array item checks handled separately if needed
        if not isinstance(cur, dict) or part not in cur:
            return None, False
        cur = cur[part]
    return cur, True


def _type_ok(value, expected: str) -> bool:
    t = expected.lower()
    if t == "string":
        return isinstance(value, str)
    if t in ("number", "float"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "array":
        return isinstance(value, list)
    if t == "object":
        return isinstance(value, dict)
    if t == "null":
        return value is None
    return True  # unknown/union type: do not reject


def _is_path_like(s: str) -> bool:
    if not isinstance(s, str) or not s or "://" in s or "\n" in s or len(s) > 260:
        return False
    low = s.lower()
    return any(low.endswith(ext) for ext in
               (".csv", ".tsv", ".json", ".md", ".txt", ".log", ".png", ".pdf",
                ".svg", ".jpg", ".jpeg", ".xlsx", ".yaml", ".yml"))


def _walk_paths(obj, out):
    if isinstance(obj, str) and _is_path_like(obj):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk_paths(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_paths(v, out)


def validate(case_path: str, result_path: str) -> dict:
    report = {"case": case_path, "result": result_path, "ok": False, "valid": False,
              "errors": [], "warnings": [], "missing_fields": [], "empty_fields": [],
              "type_errors": [], "nested_checks": [], "nested_missing": [],
              "nested_empty": [], "nested_type_errors": [],
              "checked_fields": [], "contract_types": {},
              "case_id": {"expected": None, "actual": None, "ok": None},
              "referenced_files": [], "missing_files": []}
    try:
        case = json.load(open(case_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        report["errors"].append(f"cannot read case.json: {e}")
        case = {}
    try:
        result = json.load(open(result_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        report["errors"].append(f"cannot read result.json: {e}")
        result = {}

    expected_id = find_case_id(case) if isinstance(case, dict) else None
    actual_id = result.get("case_id") if isinstance(result, dict) else None
    if expected_id is not None:
        report["case_id"] = {"expected": expected_id, "actual": actual_id,
                             "ok": str(actual_id) == expected_id}
        if not report["case_id"]["ok"]:
            report["errors"].append(f"case_id mismatch: expected {expected_id}, got {actual_id}")
    else:
        report["case_id"] = {"expected": None, "actual": actual_id,
                             "ok": bool(actual_id)}
        if not actual_id:
            report["warnings"].append("case.json has no case_id and result.json has none either")

    contract = None
    if isinstance(case, dict):
        contract = case.get("output_contract", case.get("outputContract"))
        if contract is None and isinstance(case.get("input"), dict):
            contract = case["input"].get("output_contract", case["input"].get("outputContract"))
    required = collect_required(contract)
    specs = collect_specs(contract)
    report["checked_fields"] = required
    report["contract_types"] = {}
    if isinstance(result, dict):
        for k in required:
            if k not in result:
                report["missing_fields"].append(k)
                continue
            val = result.get(k)
            if val is None or val == "":
                report["empty_fields"].append(k)
        for k, spec in specs.items():
            if isinstance(spec, dict) and isinstance(spec.get("type"), str):
                report["contract_types"][k] = spec["type"]
                if k in result and result[k] is not None and not _type_ok(result[k], spec["type"]):
                    report["type_errors"].append(
                        {"field": k, "expected": spec["type"], "actual": type(result[k]).__name__})
    else:
        report["missing_fields"] = list(required)
        report["errors"].append("result.json is not a JSON object")

    # nested JSON-Schema-like checks (properties / required / items)
    if isinstance(result, dict):
        for path, spec, req in collect_nested_checks(contract):
            if "[]" in path:
                continue
            report["nested_checks"].append({"path": path, "required": req,
                                            "type": spec.get("type") if isinstance(spec, dict) else None})
            val, present = _get_path(result, path)
            if not present:
                if req:
                    report["nested_missing"].append(path)
                continue
            if val is None or val == "":
                if req:
                    report["nested_empty"].append(path)
                continue
            if isinstance(spec, dict) and isinstance(spec.get("type"), str):
                if not _type_ok(val, spec["type"]):
                    report["nested_type_errors"].append(
                        {"path": path, "expected": spec["type"], "actual": type(val).__name__})

    if report["missing_fields"]:
        report["errors"].append("missing output_contract fields: " + ", ".join(report["missing_fields"]))
    if report["empty_fields"]:
        report["errors"].append("empty/null output_contract fields: " + ", ".join(report["empty_fields"]))
    if report["type_errors"]:
        report["errors"].append("contract type errors: " + ", ".join(
            f"{e['field']} expected {e['expected']} got {e['actual']}" for e in report["type_errors"]))
    if report["nested_missing"]:
        report["errors"].append("missing nested contract fields: " + ", ".join(report["nested_missing"]))
    if report["nested_empty"]:
        report["errors"].append("empty nested contract fields: " + ", ".join(report["nested_empty"]))
    if report["nested_type_errors"]:
        report["errors"].append("nested contract type errors: " + ", ".join(
            f"{e['path']} expected {e['expected']} got {e['actual']}"
            for e in report["nested_type_errors"]))

    if isinstance(result, dict):
        if "status" not in result:
            report["warnings"].append("result.json has no status field (ok/partial/failed)")
        elif result.get("status") not in ("ok", "partial", "failed"):
            report["errors"].append(f"invalid status: {result.get('status')!r}")

    result_dir = os.path.dirname(os.path.abspath(result_path))
    referenced = []
    if isinstance(result, dict):
        _walk_paths(result, referenced)
    seen = set()
    uniq = []
    for p in referenced:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    report["referenced_files"] = uniq
    missing_files = []
    for p in uniq:
        full = p if os.path.isabs(p) else os.path.join(result_dir, p)
        if not os.path.exists(full):
            missing_files.append(p)
    report["missing_files"] = missing_files
    if missing_files:
        report["warnings"].append("referenced files not found next to result.json: " + ", ".join(missing_files))

    report["ok"] = len(report["errors"]) == 0
    report["valid"] = report["ok"]
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate result.json against case.json output_contract")
    ap.add_argument("--case", required=True)
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    report = validate(args.case, args.result)
    result_dir = os.path.dirname(os.path.abspath(args.result))
    out_path = args.out or os.path.join(result_dir, "validate_result.json")
    try:
        json.dump(report, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except OSError as e:
        report["warnings"].append(f"cannot write validation report: {e}")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
