#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply explicitly requested workorder actions to a cleaned table with audit.

Usage:
    python scripts/apply_actions.py --cleaned /app/work/cleaned/cleaned_table.csv \
        --outdir /app/work/actions \
        [--outlier-action flag|exclude_rows|winsorize] \
        [--duplicate-action group|drop_duplicates_keep_first|drop_duplicates_keep_last] \
        [--winsorize "Hb:30:200"] [--actions-json actions.json]

Default is flag/group (no change). Actions never overwrite the source cleaned
table; writes actions_table.csv, action_log.json and actions_summary.json.
Every modified/dropped row is recorded with field, row, before, after, rule.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone

VERSION = "1.0.0"


def main() -> int:
    ap = argparse.ArgumentParser(description="Apply explicit workorder actions with audit")
    ap.add_argument("--cleaned", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--actions-json", default=None)
    ap.add_argument("--outlier-action", default=None,
                    choices=["flag", "exclude_rows", "winsorize"])
    ap.add_argument("--duplicate-action", default=None,
                    choices=["group", "drop_duplicates_keep_first", "drop_duplicates_keep_last"])
    ap.add_argument("--winsorize", action="append", default=[], help="field:low:high")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    cfg = {}
    if args.actions_json:
        cfg = json.load(open(args.actions_json, encoding="utf-8"))
    outlier_action = args.outlier_action or cfg.get("outlier_action") or "flag"
    dup_action = args.duplicate_action or cfg.get("duplicate_action") or "group"
    winsor = dict(cfg.get("winsorize", {}))
    for spec in args.winsorize:
        parts = spec.split(":")
        if len(parts) == 3:
            winsor[parts[0]] = {"low": float(parts[1]), "high": float(parts[2])}

    with open(args.cleaned, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    header = list(rows[0].keys()) if rows else []
    log = []
    dropped = set()
    winsorized = 0
    excluded = 0

    # outlier actions
    for ri, row in enumerate(rows):
        flag = str(row.get("_outlier_flag", "")).strip()
        if outlier_action == "exclude_rows" and flag:
            dropped.add(ri)
            excluded += 1
            log.append({"row": ri + 2, "kind": "outlier_exclude_row",
                        "action": "excluded", "before": flag, "after": "",
                        "rule": "workorder:outlier_action=exclude_rows",
                        "reason": "explicit workorder exclusion", "fields": flag})
        elif outlier_action == "winsorize":
            for field, bounds in winsor.items():
                if field not in row:
                    continue
                try:
                    val = float(str(row[field]).replace(",", "").strip())
                except ValueError:
                    continue
                low, high = float(bounds.get("low")), float(bounds.get("high"))
                if val < low:
                    row[field] = repr(low)
                    winsorized += 1
                    log.append({"row": ri + 2, "kind": "outlier_winsorize", "field": field,
                                "action": "clamped", "before": val, "after": low,
                                "rule": f"workorder:winsorize {field} [{low}, {high}]",
                                "reason": "explicit workorder winsorization"})
                elif val > high:
                    row[field] = repr(high)
                    winsorized += 1
                    log.append({"row": ri + 2, "kind": "outlier_winsorize", "field": field,
                                "action": "clamped", "before": val, "after": high,
                                "rule": f"workorder:winsorize {field} [{low}, {high}]",
                                "reason": "explicit workorder winsorization"})

    # duplicate actions
    if dup_action in ("drop_duplicates_keep_first", "drop_duplicates_keep_last") and "_duplicate_group" in header:
        groups = {}
        for ri, row in enumerate(rows):
            g = str(row.get("_duplicate_group", "")).strip()
            if g:
                groups.setdefault(g, []).append(ri)
        for g, idxs in groups.items():
            if len(idxs) <= 1:
                continue
            keep = idxs[0] if dup_action.endswith("first") else idxs[-1]
            for ri in idxs:
                if ri != keep:
                    dropped.add(ri)
                    log.append({"row": ri + 2, "kind": "duplicate_drop_row",
                                "action": "dropped_duplicate", "before": g, "after": "",
                                "rule": f"workorder:duplicate_action={dup_action}",
                                "reason": f"duplicate group {g}; kept row {keep + 2}"})

    out_rows = [r for i, r in enumerate(rows) if i not in dropped]
    out_path = os.path.join(args.outdir, "actions_table.csv")
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(out_rows)
    summary = {"version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
               "source_cleaned_table": os.path.abspath(args.cleaned),
               "rows_in": len(rows), "rows_out": len(out_rows),
               "outlier_action": outlier_action, "duplicate_action": dup_action,
               "winsorize": winsor,
               "rows_excluded": excluded, "cells_winsorized": winsorized,
               "rows_dropped_duplicate": len(dropped) - excluded,
               "action_log_entries": len(log),
               "warnings": [] if not (outlier_action != "flag" or dup_action != "group") else
               ["actions applied per explicit config; update quality_report/result references and document rationale"]}
    json.dump(log, open(os.path.join(args.outdir, "action_log.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump(summary, open(os.path.join(args.outdir, "actions_summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
