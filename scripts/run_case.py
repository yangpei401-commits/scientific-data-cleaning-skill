#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command orchestrator for a cleaning case.

Usage:
    python scripts/run_case.py --case /input/case.json --input-dir /input \
        --workdir /app/work --outdir /app/output \
        [--rules rules.json] [--figure-spec figure_spec.json] [--extra contract_values.json]

Discovers data/dictionary/workorder/PDF files, parses dictionary to a draft
rules.json when --rules is not supplied (draft must be reviewed), cleans each
table, reconciles multiple tables, exports/checks figures when requested, then
assembles result.json and runs check_deliverables.py. Writes environment_report,
run_plan, run_summary and preserves all intermediate outputs under --workdir.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "1.0.0"
DATA_EXTS = (".csv", ".tsv", ".xlsx", ".xlsm", ".xls", ".json")
PDF_EXT = ".pdf"


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def safe_stem(path):
    s = os.path.splitext(os.path.basename(path))[0]
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in s)


def discover(input_dir, case_path):
    data, dicts, pdfs, workorders, others = [], [], [], [], []
    excluded_dirs = {"expected_output", "output", "work", ".git", "__pycache__", "figures"}
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = [d for d in dirs if d not in excluded_dirs]
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, input_dir).replace("\\", "/")
            low = name.lower()
            if os.path.abspath(full) == os.path.abspath(case_path):
                continue
            if low in ("task.md", "workorder.md", "workorder.txt") or "workorder" in low:
                workorders.append(full)
            elif "dict" in low or "字典" in name:
                dicts.append(full)
            elif low.endswith(PDF_EXT):
                pdfs.append(full)
            elif low.endswith((".csv", ".tsv", ".xlsx", ".xlsm", ".xls")) and "rules" not in low:
                data.append(full)
            elif low.endswith(".json"):
                if "rules" in low or "case" in low or "figure" in low or "contract" in low:
                    others.append(full)
                else:
                    data.append(full)
            else:
                others.append(full)
    return {"data": data, "dictionaries": dicts, "pdfs": pdfs,
            "workorders": workorders, "others": others}


def environment_report():
    report = {"version": VERSION, "python": sys.version,
              "platform": sys.platform, "executables": {}, "modules": {}}
    for exe in ("pdftotext", "pdfinfo", "gswin64c", "gs"):
        report["executables"][exe] = shutil.which(exe)
    for mod in ("matplotlib", "numpy", "pandas", "openpyxl", "pdfplumber", "camelot", "pypdf"):
        try:
            m = __import__(mod)
            report["modules"][mod] = getattr(m, "__version__", "available")
        except Exception:  # noqa: BLE001
            report["modules"][mod] = None
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="One-command case orchestrator")
    ap.add_argument("--case", required=True)
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--rules", default=None)
    ap.add_argument("--figure-spec", default=None)
    ap.add_argument("--extra", default=None)
    ap.add_argument("--key", default=None)
    ap.add_argument("--reconcile", action="store_true", default=True)
    args = ap.parse_args()
    case = json.load(open(args.case, encoding="utf-8"))
    os.makedirs(args.workdir, exist_ok=True)
    os.makedirs(args.outdir, exist_ok=True)
    env = environment_report()
    json.dump(env, open(os.path.join(args.workdir, "environment_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    inv = discover(os.path.abspath(args.input_dir), args.case)
    plan = {"version": VERSION, "case": os.path.abspath(args.case),
            "input_dir": os.path.abspath(args.input_dir), "inventory": inv,
            "steps": [], "warnings": []}
    summary = {"status": "failed", "case_id": None, "cleaned_tables": [], "figures": None,
               "cross_table": None, "assemble_exit": None, "deliverables_exit": None,
               "warnings": [], "errors": []}

    def call(step, cmd):
        plan["steps"].append({"step": step, "cmd": cmd})
        rc, out, err = run(cmd)
        if rc != 0:
            summary["errors"].append({"step": step, "exit": rc, "stderr": err[-1500:]})
        return rc, out, err

    # 1) rules
    rules_path = args.rules
    if not rules_path:
        if inv["dictionaries"]:
            draft = os.path.join(args.workdir, "rules_draft.json")
            cmd = [sys.executable, os.path.join(HERE, "parse_dictionary.py"),
                   "--dictionary", inv["dictionaries"][0], "--out", draft]
            if inv["workorders"]:
                cmd += ["--workorder", inv["workorders"][0]]
            rc, _, _ = call("parse_dictionary", cmd)
            if rc == 0 and os.path.isfile(draft):
                rules_path = draft
                summary["warnings"].append("rules_draft.json auto-generated; Agent must review against dictionary before trusting")
        if not rules_path:
            summary["status"] = "rules_required"
            summary["errors"].append({"step": "rules", "message": "no --rules and no parseable dictionary"})
            json.dump(plan, open(os.path.join(args.workdir, "run_plan.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=2)
            json.dump(summary, open(os.path.join(args.outdir, "run_summary.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=2)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 1
    rules = json.load(open(rules_path, encoding="utf-8"))
    summary["rules"] = os.path.abspath(rules_path)

    # 2) PDFs -> tables
    data_files = list(inv["data"])
    for pdf in inv["pdfs"]:
        od = os.path.join(args.workdir, "pdf_" + safe_stem(pdf))
        rc, _, _ = call("extract_pdf_tables", [sys.executable, os.path.join(HERE, "extract_pdf_tables.py"),
                                               "--pdf", pdf, "--outdir", od])
        manifest = os.path.join(od, "pdf_extract_manifest.json")
        if os.path.isfile(manifest):
            m = json.load(open(manifest, encoding="utf-8"))
            for t in m.get("tables", []):
                data_files.append(os.path.join(od, t["file"]))
            if m.get("status") != "ok":
                summary["warnings"].append(f"PDF extraction status={m.get('status')} for {pdf}")

    # 3) clean each table
    cleaned = []
    for data_path in data_files:
        od = os.path.join(args.workdir, "clean_" + safe_stem(data_path))
        rc, _, _ = call("clean_tabular", [sys.executable, os.path.join(HERE, "clean_tabular.py"),
                                          "--data", data_path, "--rules", rules_path, "--outdir", od])
        if rc == 0 and os.path.isfile(os.path.join(od, "cleaned_table.csv")):
            cleaned.append({"name": safe_stem(data_path), "data": data_path, "dir": od})
        elif rc != 0:
            summary["warnings"].append(f"clean failed for {data_path}")
    summary["cleaned_tables"] = [{"name": c["name"], "dir": c["dir"]} for c in cleaned]
    if not cleaned:
        summary["status"] = "cleaning_failed"
        json.dump(summary, open(os.path.join(args.workdir, "run_summary.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1
    main_dir = cleaned[0]["dir"]

    # 4) multi-table reconciliation
    extra_data = {}
    if len(cleaned) > 1 and args.reconcile:
        key_cols = args.key or (rules.get("dedup_keys") or [None])[0]
        if key_cols:
            rec_dir = os.path.join(args.workdir, "reconciled")
            cmd = [sys.executable, os.path.join(HERE, "reconcile_tables.py"), "--outdir", rec_dir,
                   "--key", key_cols, "--merged"]
            for c in cleaned:
                cmd += ["--table", f"{c['name']}={os.path.join(c['dir'], 'cleaned_table.csv')}"]
            rc, _, _ = call("reconcile_tables", cmd)
            if rc == 0:
                summary["cross_table"] = rec_dir
                for fn in ("cross_table_report.json", "reconciled_table.csv"):
                    src = os.path.join(rec_dir, fn)
                    if os.path.isfile(src):
                        shutil.copyfile(src, os.path.join(args.outdir, fn))
                extra_data["cross_table_report"] = "cross_table_report.json"
                extra_data["reconciled_table"] = "reconciled_table.csv"
                extra_data["reconcile_note"] = "main result/quality_report describe the first table; see cross_table_report for multi-table conflicts"
                summary["warnings"].append(f"multiple tables: main result uses {cleaned[0]['name']}; see cross_table_report.json")
        else:
            summary["warnings"].append("multiple tables but no key/dedup_keys; reconciliation skipped")

    # 5) figures
    fig_spec = args.figure_spec
    if not fig_spec:
        for cand in [os.path.join(os.path.dirname(os.path.abspath(args.case)), "figure_spec.json"),
                     os.path.join(args.input_dir, "figure_spec.json")]:
            if os.path.isfile(cand):
                fig_spec = cand
                break
    if fig_spec:
        fig_dir = os.path.join(args.workdir, "figures")
        rc, _, _ = call("export_figures", [sys.executable, os.path.join(HERE, "export_figures.py"),
                                           "--spec", fig_spec, "--workdir", main_dir, "--outdir", fig_dir])
        if rc == 0:
            rc2, _, _ = call("check_figure_files", [sys.executable, os.path.join(HERE, "check_figure_files.py"),
                                                    "--figures-dir", fig_dir, "--require-formats", "png,pdf,svg"])
            summary["figures"] = {"spec": os.path.abspath(fig_spec), "dir": fig_dir,
                                  "export_exit": rc, "check_exit": rc2}
        else:
            summary["figures"] = {"spec": os.path.abspath(fig_spec), "dir": fig_dir,
                                  "export_exit": rc, "check_exit": None}
            summary["warnings"].append("figure export failed; see environment/figure manifest")
    # 6) assemble
    extra_path = args.extra
    if extra_data:
        merged_extra = {}
        if args.extra and os.path.isfile(args.extra):
            merged_extra.update(json.load(open(args.extra, encoding="utf-8")))
        merged_extra.update(extra_data)
        extra_path = os.path.join(args.workdir, "contract_values.auto.json")
        json.dump(merged_extra, open(extra_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    cmd = [sys.executable, os.path.join(HERE, "assemble_result.py"), "--case", args.case,
           "--workdir", main_dir, "--outdir", args.outdir]
    if summary.get("figures") and summary["figures"].get("export_exit") == 0:
        cmd += ["--figures-dir", summary["figures"]["dir"]]
    if extra_path:
        cmd += ["--extra", extra_path]
    rc, _, _ = call("assemble_result", cmd)
    summary["assemble_exit"] = rc
    # copy environment report/plan before gate so output manifest includes them
    shutil.copyfile(os.path.join(args.workdir, "environment_report.json"),
                    os.path.join(args.outdir, "environment_report.json"))
    json.dump(plan, open(os.path.join(args.workdir, "run_plan.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    shutil.copyfile(os.path.join(args.workdir, "run_plan.json"),
                    os.path.join(args.outdir, "run_plan.json"))
    # 7) final gate
    rc2, _, _ = call("check_deliverables", [sys.executable, os.path.join(HERE, "check_deliverables.py"),
                                            "--case", args.case, "--outdir", args.outdir,
                                            "--skill-dir", HERE + os.sep + ".."])
    summary["deliverables_exit"] = rc2
    summary["status"] = "ok" if (rc == 0 and rc2 == 0) else "partial"
    summary["finished_at"] = datetime.now(timezone.utc).isoformat()
    json.dump(summary, open(os.path.join(args.outdir, "run_summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
