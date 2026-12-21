#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Parse a data dictionary and optional workorder into a reviewable rules draft.

Usage:
    python scripts/parse_dictionary.py --dictionary /input/dictionary.md \
        --out /app/work/rules_draft.json [--workorder /input/task.md] \
        [--report /app/work/dictionary_parse_report.json]

This is a helper, not an oracle: every extracted field must be checked by the
Agent against the original dictionary/workorder before use. Unparsed lines are
reported, never silently discarded.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re


FIELD_ALIASES = {
    "name": ["name", "field", "field_name", "字段", "字段名", "变量", "变量名"],
    "alias": ["alias", "aliases", "别名", "同义词", "synonym"],
    "unit": ["unit", "units", "单位", "原始单位"],
    "to_unit": ["to_unit", "target_unit", "目标单位", "output_unit"],
    "factor": ["factor", "conversion_factor", "换算因子", "系数"],
    "qc_min": ["qc_min", "min", "minimum", "valid_min", "下限", "最小值"],
    "qc_max": ["qc_max", "max", "maximum", "valid_max", "上限", "最大值"],
    "sig_figs": ["sig_figs", "significant_figures", "有效数字"],
    "type": ["type", "dtype", "datatype", "类型"],
    "parse_date": ["parse_date", "is_date"],
    "date_formats": ["date_formats", "date_format"],
    "source_timezone": ["source_timezone", "source_tz"],
    "to_timezone": ["to_timezone", "timezone", "target_tz"],
    "nonnegative": ["nonnegative", "non_negative"],
}


def _canon_key(k):
    kl = str(k).strip().lower().replace(" ", "_")
    for canon, aliases in FIELD_ALIASES.items():
        if kl == canon.lower() or kl in [a.lower() for a in aliases]:
            return canon
    return kl


def _coerce_spec(v):
    if isinstance(v, dict):
        out = {}
        for k, val in v.items():
            ck = _canon_key(k)
            if ck in ("alias",) and isinstance(val, str):
                val = [x.strip() for x in re.split(r"[,;/，；、]", val) if x.strip()]
            if ck in ("qc_min", "qc_max", "factor"):
                try:
                    val = float(val)
                except (TypeError, ValueError):
                    pass
            elif ck == "sig_figs":
                try:
                    val = int(val)
                except (TypeError, ValueError):
                    pass
            elif ck in ("nonnegative", "parse_date") and isinstance(val, str):
                val = val.strip().lower() in ("1", "true", "yes", "y", "是")
            out[ck] = val
        return out
    if isinstance(v, str):
        return {"name": v.strip()}
    return None


def parse_json_dictionary(obj):
    fields = []
    warnings = []
    if isinstance(obj, list):
        for item in obj:
            sp = _coerce_spec(item)
            if sp and sp.get("name"):
                fields.append(sp)
        return fields, warnings
    if isinstance(obj, dict):
        # explicit fields list/dict
        cand = obj.get("fields") or obj.get("columns") or obj.get("variables")
        if isinstance(cand, list):
            fields = [s for s in (_coerce_spec(x) for x in cand) if s and s.get("name")]
        elif isinstance(cand, dict):
            for name, sp in cand.items():
                if isinstance(sp, dict):
                    d = _coerce_spec(sp)
                    d.setdefault("name", str(name))
                    fields.append(d)
                else:
                    fields.append({"name": str(name)})
        else:
            # dict of field -> spec
            for name, sp in obj.items():
                if name.lower() in ("missing_types", "dedup_keys", "normalize_keys", "schema"):
                    continue
                if isinstance(sp, dict):
                    d = _coerce_spec(sp)
                    d.setdefault("name", str(name))
                    fields.append(d)
        return fields, warnings
    return fields, warnings


def _table_to_fields(text):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return [], lines
    # markdown pipe table or CSV/TSV
    if "|" in lines[0] and re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[1]):
        cleaned = [ln.strip().strip("|") for ln in [lines[0]] + lines[2:]]
        reader = csv.reader(cleaned, delimiter="|")
        rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
    else:
        delim = "\t" if lines[0].count("\t") >= lines[0].count(",") else ","
        reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
        rows = [[c.strip() for c in r] for r in reader if any(c.strip() for c in r)]
    if len(rows) < 2:
        return [], lines
    header = [_canon_key(h) for h in rows[0]]
    fields = []
    unparsed = []
    for r in rows[1:]:
        if not any(x.strip() for x in r):
            continue
        rec = {}
        for h, val in zip(header, r):
            if val.strip() == "":
                continue
            if h == "alias":
                rec[h] = [x.strip() for x in re.split(r"[,;/，；、]", val) if x.strip()]
            elif h in ("qc_min", "qc_max", "factor"):
                try:
                    rec[h] = float(val)
                except ValueError:
                    rec[h] = val
            elif h == "sig_figs":
                try:
                    rec[h] = int(float(val))
                except ValueError:
                    rec[h] = val
            else:
                rec[h] = val.strip()
        if rec.get("name"):
            fields.append(rec)
        else:
            unparsed.append(",".join(r))
    return fields, unparsed


def parse_text_dictionary(text):
    fields, unparsed = _table_to_fields(text)
    if fields:
        return fields, unparsed
    # fallback: lines like "Hb (hemoglobin): unit=g/L, qc_min=30, qc_max=200"
    fields = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^[-*]?\s*([^:：]{1,60})[:：]\s*(.+)$", s)
        if not m:
            unparsed.append(s)
            continue
        name, rest = m.group(1).strip(), m.group(2).strip()
        rec = {"name": name, "description": rest}
        if re.search(r"\bunit\b|单位", rest, re.I):
            mu = re.search(r"(?:unit|单位)\s*[=:：]\s*([^\s,;，；]+)", rest, re.I)
            if mu:
                rec["unit"] = mu.group(1)
        for p in ("qc_min", "min", "qc_max", "max", "factor"):
            mm = re.search(rf"\b{p}\s*[=:：]\s*([+-]?\d+(?:\.\d+)?)", rest, re.I)
            if mm:
                rec["qc_min" if p in ("qc_min", "min") else "qc_max" if p in ("qc_max", "max") else "factor"] = float(mm.group(1))
        fields.append(rec)
    return fields, unparsed


def scan_workorder(text):
    files = []
    for m in re.finditer(r"[`'\"]([^`'\"\n]+?\.(?:csv|tsv|xlsx|json|md|txt|png|pdf|svg|log))[`'\"]", text, re.I):
        if m.group(1) not in files:
            files.append(m.group(1))
    keywords = {
        "missing": r"缺失|missing|NA|-999|<LOD",
        "outlier": r"异常|outlier|QC",
        "duplicate": r"重复|duplicate|dedup",
        "encoding": r"编码|乱码|encoding|mojibake",
        "unit": r"单位|unit|mg/L|g/L|μ|ug",
        "date": r"日期|时间|date|time|时区",
        "figure": r"图|figure|chart|plot|png|pdf|svg",
        "statistics": r"统计|均值|中位数|mean|median|SD|stat",
        "report": r"报告|report|quality",
    }
    hits = {k: bool(re.search(v, text, re.I)) for k, v in keywords.items()}
    return {"mentioned_files": files, "requirement_signals": hits}


def build_requirements_checklist(text):
    """Extract explicit deliverable/processing requirements as a checklist."""
    lines = [ln.strip(" -*\t") for ln in text.splitlines() if ln.strip()]
    must = [ln for ln in lines if re.search(
        r"必须|务必|必须包含|必须输出|must|required|should|需|要求", ln, re.I)]
    outputs = []
    for m in re.finditer(r"[`'\"]([^`'\"\n]+?\.(?:csv|tsv|xlsx|json|md|txt|png|pdf|svg|log))[`'\"]", text, re.I):
        if m.group(1) not in outputs:
            outputs.append(m.group(1))
    return {
        "must_requirements": must[:100],
        "mentioned_output_files": outputs,
        "checklist": [{"item": ln, "done": False, "evidence": ""} for ln in must[:100]],
        "note": "Agent must explicitly mark each item done with an output path/field; do not assume completion.",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Parse data dictionary into rules draft")
    ap.add_argument("--dictionary", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--workorder", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args()

    ext = os.path.splitext(args.dictionary)[1].lower()
    report = {"dictionary": os.path.abspath(args.dictionary), "fields": 0, "warnings": [],
              "unparsed_lines": [], "workorder": None}
    fields = []
    unparsed = []
    try:
        text = open(args.dictionary, encoding="utf-8-sig", errors="replace").read()
    except OSError as e:
        report["warnings"].append(f"cannot read dictionary: {e}")
        text = ""
    if text:
        if ext == ".json":
            try:
                fields, warnings = parse_json_dictionary(json.loads(text))
                report["warnings"].extend(warnings)
                unparsed = []
            except Exception as e:  # noqa: BLE001
                report["warnings"].append(f"JSON parse failed, falling back to text: {e}")
                fields, unparsed = parse_text_dictionary(text)
        else:
            fields, unparsed = parse_text_dictionary(text)
    # normalize aliases and drop empties
    clean_fields = []
    for f in fields:
        if not f.get("name"):
            continue
        if isinstance(f.get("alias"), str):
            f["alias"] = [x.strip() for x in re.split(r"[,;/，；、]", f["alias"]) if x.strip()]
        for k in list(f):
            if f[k] in ("", None):
                del f[k]
        clean_fields.append(f)
    rules = {"encoding": "auto", "delimiter": "auto", "fields": clean_fields,
             "dedup_keys": [], "normalize_keys": ["lower", "strip", "unicode_nfkc"]}
    # copy top-level rules keys if source was JSON
    if ext == ".json":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for k in ("missing_types", "dedup_keys", "normalize_keys", "delimiter", "encoding"):
                    if k in obj:
                        rules[k] = obj[k]
        except Exception:
            pass
    report["fields"] = len(clean_fields)
    report["field_names"] = [f.get("name") for f in clean_fields]
    report["unparsed_lines"] = unparsed[:200]
    if not clean_fields:
        report["warnings"].append("no fields parsed; inspect dictionary format and write rules.json manually")
    if args.workorder:
        try:
            wtext = open(args.workorder, encoding="utf-8-sig", errors="replace").read()
            wo = scan_workorder(wtext)
            req = build_requirements_checklist(wtext)
            wo["requirements_checklist"] = req
            report["workorder"] = wo
            if wo.get("mentioned_files"):
                rules["_workorder_mentioned_files"] = wo["mentioned_files"]
            req_path = os.path.join(os.path.dirname(os.path.abspath(args.report or args.out or ".")),
                                    "requirements_checklist.json")
            json.dump(req, open(req_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
            report["requirements_checklist"] = os.path.abspath(req_path)
        except OSError as e:
            report["warnings"].append(f"cannot read workorder: {e}")

    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.dictionary)), "rules_draft.json")
    json.dump(rules, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    report["rules_draft"] = os.path.abspath(out)
    rep = args.report or os.path.join(os.path.dirname(os.path.abspath(out)), "dictionary_parse_report.json")
    json.dump(report, open(rep, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if clean_fields else 1


if __name__ == "__main__":
    raise SystemExit(main())
