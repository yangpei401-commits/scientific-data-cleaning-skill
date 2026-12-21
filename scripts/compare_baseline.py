#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run a deterministic naive baseline vs this Skill on one table and report metrics.

Usage:
    python scripts/compare_baseline.py --input examples/demo_case/example_input.csv \
        --rules examples/demo_case/example_rules.json --outdir /tmp/comparison

This is a demonstration/verification helper. It does NOT claim any official
benchmark score; it reports objective differences on the supplied table:
naive mean-imputation mistakes, exact-row-only dedup, no mojibake/unit handling,
while the Skill output is produced by clean_tabular.py on the same input/rules.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from collections import Counter

VERSION = "1.0.0"


def parse_num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def naive_baseline(input_path, outdir):
    """Generic naive cleaning: mean-impute numeric missing, drop exact duplicate rows."""
    t0 = time.time()
    with open(input_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    header = list(rows[0].keys()) if rows else []
    # exact duplicate detection
    seen = set()
    exact_dup_rows = 0
    kept = []
    for r in rows:
        sig = tuple(r.get(h, "") for h in header)
        if sig in seen:
            exact_dup_rows += 1
            continue
        seen.add(sig)
        kept.append(dict(r))
    # naive numeric imputation (treats -999 as numeric; ignores NA/<LOD)
    imputed = 0
    numeric_cols = []
    for h in header:
        nums = [parse_num(r.get(h)) for r in kept]
        numeric_cols.append(sum(1 for x in nums if x is not None) > 0 and
                            any(x is not None for x in nums))
    for ci, h in enumerate(header):
        if not numeric_cols[ci]:
            continue
        vals = []
        for r in kept:
            x = parse_num(r.get(h))
            if x is not None:
                vals.append(x)
        if not vals:
            continue
        mean = sum(vals) / len(vals)
        for r in kept:
            x = parse_num(r.get(h))
            if x is None:
                r[h] = repr(mean)
                imputed += 1
    out_path = os.path.join(outdir, "baseline_cleaned.csv")
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(kept)
    return {"rows_in": len(rows), "rows_out": len(kept),
            "exact_duplicate_rows_dropped": exact_dup_rows,
            "numeric_cells_imputed_with_mean": imputed,
            "mojibake_cells_repaired": 0, "unit_conversions_done": 0,
            "elapsed_s": round(time.time() - t0, 4), "output": out_path}


def run_skill(input_path, rules_path, outdir):
    t0 = time.time()
    clean = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clean_tabular.py")
    skill_out = os.path.join(outdir, "skill_cleaned")
    proc = subprocess.run([sys.executable, clean, "--data", input_path,
                           "--rules", rules_path, "--outdir", skill_out],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("clean_tabular failed: " + proc.stderr[-2000:])
    summary = json.load(open(os.path.join(skill_out, "summary.json"), encoding="utf-8"))
    changes = json.load(open(os.path.join(skill_out, "change_log.json"), encoding="utf-8"))
    return {"status": summary.get("status"), "rows": summary.get("rows"),
            "changes": len(changes),
            "missing_marked": summary.get("missing_total"),
            "outliers_flagged": summary.get("outliers"),
            "duplicate_groups": summary.get("duplicate_groups"),
            "duplicate_rows": summary.get("duplicate_rows"),
            "mojibake_cells_repaired": sum(1 for c in changes
                                           if str(c.get("kind", "")).startswith("mojibake")),
            "unit_conversions_done": sum(1 for c in changes if c.get("kind") == "unit_convert"),
            "consistent": summary.get("consistent"),
            "elapsed_s": round(time.time() - t0, 4), "output": skill_out}


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare naive baseline vs Skill")
    ap.add_argument("--input", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    base = naive_baseline(args.input, args.outdir)
    skill = run_skill(args.input, args.rules, args.outdir)
    report = {
        "version": VERSION,
        "disclaimer": "Synthetic/demo comparison only; not an official benchmark, not a claim about hidden cases or official scores.",
        "input": os.path.abspath(args.input),
        "rules": os.path.abspath(args.rules),
        "baseline_naive": base,
        "skill": skill,
        "objective_differences": {
            "missing_values_imputed_by_baseline": base["numeric_cells_imputed_with_mean"],
            "missing_values_marked_by_skill": skill["missing_marked"],
            "exact_duplicate_rows_dropped_by_baseline": base["exact_duplicate_rows_dropped"],
            "duplicate_rows_grouped_by_skill": skill["duplicate_rows"],
            "mojibake_repaired_by_skill": skill["mojibake_cells_repaired"],
            "unit_conversions_by_skill": skill["unit_conversions_done"],
            "report_table_consistency_skill": skill["consistent"],
        },
        "status": "ok",
    }
    json.dump(report, open(os.path.join(args.outdir, "baseline_comparison.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    md = ["# 合成示例：naive 基线 vs 本 Skill", "",
          "> 仅对给定表运行，非正式 benchmark、非隐藏案例结果，也不代表官方分数。", "",
          "| 指标 | naive 基线 | 本 Skill |", "|-|-|-|",
          f"| 数值列均值填补单元格数 | {base['numeric_cells_imputed_with_mean']} | 0（只标记） |",
          f"| 缺失标记总数 | 未分类 | {skill['missing_marked']} |",
          f"| 近似重复识别（组/行） | 仅整行去重 {base['exact_duplicate_rows_dropped']} 行 | {skill['duplicate_groups']} 组 / {skill['duplicate_rows']} 行 |",
          f"| 乱码修复 | {base['mojibake_cells_repaired']} | {skill['mojibake_cells_repaired']} |",
          f"| 单位换算 | {base['unit_conversions_done']} | {skill['unit_conversions_done']} |",
          f"| 报告-表一致性断言 | 无 | {skill['consistent']} |", "",
          f"基线输出：`baseline_cleaned.csv`；Skill 输出：`skill_cleaned/`。"]
    open(os.path.join(args.outdir, "baseline_comparison.md"), "w", encoding="utf-8").write("\n".join(md))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
