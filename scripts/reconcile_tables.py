#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reconcile several cleaned tables by a normalized primary key.

Usage:
    python scripts/reconcile_tables.py --outdir /app/work/reconciled \
        --table t1=/app/work/t1/cleaned_table.csv \
        --table t2=/app/work/t2/cleaned_table.csv \
        --key sample_id [--keys id,date] [--merged]

Outputs cross_table_report.json and (with --merged) reconciled_table.csv.
It never imputes values. Conflicts between tables are flagged and retained with
source provenance; no row is silently dropped.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import unicodedata
from datetime import datetime, timezone

VERSION = "1.0.0"


def norm_text(s):
    s = unicodedata.normalize("NFKC", "" if s is None else str(s)).strip()
    return s


def norm_key(s, ops):
    t = norm_text(s)
    for op in ops:
        if op == "lower":
            t = t.lower()
        elif op == "strip":
            t = t.strip()
        elif op == "nfkc":
            t = unicodedata.normalize("NFKC", t)
        elif op == "collapse_space":
            t = " ".join(t.split())
    return t


def read_table(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    header = list(rows[0].keys()) if rows else []
    return header, rows


def main() -> int:
    ap = argparse.ArgumentParser(description="Cross-table primary-key reconciliation")
    ap.add_argument("--table", action="append", required=True,
                    help="name=path/to/cleaned_table.csv (repeatable)")
    ap.add_argument("--key", default=None, help="comma-separated key columns (alias of --keys)")
    ap.add_argument("--keys", default=None)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--merged", action="store_true")
    ap.add_argument("--normalize", default="lower,strip,nfkc")
    ap.add_argument("--key-map", default=None,
                    help="per-table key override: 't1=sample_id;t2=id,visit_date'")
    ap.add_argument("--prefer-table", default=None,
                    help="table whose non-empty value wins on conflict")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    key_spec = args.keys or args.key
    if not key_spec:
        raise SystemExit("--key or --keys is required (comma-separated)")
    key_cols = [k.strip() for k in key_spec.split(",") if k.strip()]
    key_map = {}
    if args.key_map:
        for pair in args.key_map.split(";"):
            if "=" in pair:
                tn, ks = pair.split("=", 1)
                key_map[tn.strip()] = [x.strip() for x in ks.split(",") if x.strip()]
    ops = [x.strip() for x in args.normalize.split(",") if x.strip()]

    tables = []
    for spec in args.table:
        if "=" not in spec:
            raise SystemExit(f"bad --table {spec!r}; expected name=path")
        name, path = spec.split("=", 1)
        header, rows = read_table(path)
        tables.append({"name": name, "path": path, "header": header, "rows": rows})
    if not tables:
        raise SystemExit("no tables supplied")

    report = {"version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
              "key_columns": key_cols, "key_map": key_map, "prefer_table": args.prefer_table,
              "normalize": ops, "tables": [],
              "keys_in_all_tables": 0, "keys_in_multiple_tables": 0,
              "keys_with_conflicts": 0, "conflicts": [], "within_table_duplicates": {}}
    groups = {}
    for t in tables:
        header = t["header"]
        t_keys = key_map.get(t["name"], key_cols)
        resolved = []
        for k in t_keys:
            match = next((h for h in header if h.lower() == k.lower()), None)
            resolved.append(match)
        if any(h is None for h in resolved):
            raise SystemExit(f"table {t['name']}: key columns {t_keys} not all found in {header}")
        t["key_columns"] = resolved
        t["resolved_keys"] = resolved
        tinfo = {"name": t["name"], "path": os.path.abspath(t["path"]), "rows": len(t["rows"]),
                 "columns": header, "key_columns": resolved}
        seen = {}
        for ridx, row in enumerate(t["rows"], 1):
            kv = tuple(norm_key(row.get(h, ""), ops) for h in resolved)
            seen.setdefault(kv, []).append(ridx)
            groups.setdefault(kv, []).append({"table": t["name"], "row": ridx, "data": row})
        dups = {str(k): v for k, v in seen.items() if len(v) > 1}
        tinfo["duplicate_key_groups"] = len(dups)
        tinfo["duplicate_key_details"] = dups
        if dups:
            report["within_table_duplicates"][t["name"]] = dups
        report["tables"].append(tinfo)

    all_tables = {t["name"] for t in tables}
    report["keys_in_all_tables"] = sum(1 for g in groups.values()
                                        if {x["table"] for x in g} == all_tables)
    report["keys_in_multiple_tables"] = sum(1 for g in groups.values()
                                            if len({x["table"] for x in g}) > 1)
    table_order = [t["name"] for t in tables]
    if args.prefer_table and args.prefer_table in table_order:
        table_order = [args.prefer_table] + [x for x in table_order if x != args.prefer_table]
    merged_header = []
    for t in tables:
        for h in t["header"]:
            if h not in merged_header and not h.startswith("_"):
                merged_header.append(h)
    extra_cols = ["_key", "_source_tables", "_source_rows", "_conflict", "_conflict_fields"]
    merged_rows = []
    for kv in sorted(groups.keys()):
        members = groups[kv]
        sources = []
        for item in members:
            if item["table"] not in sources:
                sources.append(item["table"])
        source_rows = "; ".join(f"{m['table']}:{m['row']}" for m in members)
        # deterministic primary: table order, then row order
        members_sorted = sorted(members, key=lambda x: (table_order.index(x["table"]), x["row"]))
        primary = members_sorted[0]["data"]
        out = {}
        conflict_fields = []
        for h in merged_header:
            vals = []
            for m in members_sorted:
                v = m["data"].get(h)
                if v not in (None, ""):
                    vals.append((v, m["table"], m["row"]))
            if not vals:
                out[h] = ""
                continue
            first = vals[0][0]
            distinct = []
            for v, _, _ in vals:
                if v not in distinct:
                    distinct.append(v)
            if len(distinct) > 1:
                conflict_fields.append(h)
                # keep primary table's value; record all alternatives in report
            out[h] = first
        out["_key"] = "|".join(kv)
        out["_source_tables"] = ";".join(sources)
        out["_source_rows"] = source_rows
        out["_conflict"] = "true" if conflict_fields else "false"
        out["_conflict_fields"] = ";".join(conflict_fields)
        merged_rows.append(out)
        if conflict_fields:
            report["conflicts"].append({
                "key": list(kv), "fields": conflict_fields,
                "values": {h: [{"value": v, "table": t, "row": r}
                               for v, t, r in
                               [(m["data"].get(h), m["table"], m["row"]) for m in members_sorted]
                               if v not in (None, "")] for h in conflict_fields},
                "resolution": "kept primary table's first non-empty value; flagged _conflict=true; no value overwritten in source tables",
            })
    report["keys_with_conflicts"] = len(report["conflicts"])
    report["total_unique_keys"] = len(groups)
    report["merged_table"] = "reconciled_table.csv" if args.merged else None
    report["status"] = "ok"
    json.dump(report, open(os.path.join(args.outdir, "cross_table_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    if args.merged:
        with open(os.path.join(args.outdir, "reconciled_table.csv"), "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=merged_header + extra_cols)
            w.writeheader()
            w.writerows(merged_rows)
    print(json.dumps({k: report[k] for k in
                      ("status", "total_unique_keys", "keys_in_all_tables",
                       "keys_in_multiple_tables", "keys_with_conflicts", "merged_table")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
