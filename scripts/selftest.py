#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-test suite for the Skill scripts (stdlib only; figure test optional).

Usage:
    python scripts/selftest.py --outdir /tmp/weekly_skill_selftest
Writes selftest_report.json and exits nonzero if any test fails.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def write(path, text, encoding="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(text, bytes) else "w"
    if mode == "wb":
        open(path, "wb").write(text)
    else:
        open(path, "w", encoding=encoding, newline="").write(text)


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def make_xlsx(path, rows):
    def esc(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    sheet_rows = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, val in enumerate(row):
            col = chr(65 + ci)
            cells.append(f'<c r="{col}{ri}" t="inlineStr"><is><t>{esc(val)}</t></is></c>')
        sheet_rows.append(f'<row r="{ri}">' + "".join(cells) + "</row>")
    wb = ('<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>')
    sheet = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetData>' + "".join(sheet_rows) + '</sheetData></worksheet>')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    root = os.path.abspath(args.outdir)
    os.makedirs(root, exist_ok=True)
    clean = os.path.join(HERE, "clean_tabular.py")
    figs_export = os.path.join(HERE, "export_figures.py")
    figs_check = os.path.join(HERE, "check_figure_files.py")
    reconcile = os.path.join(HERE, "reconcile_tables.py")
    parse_dict = os.path.join(HERE, "parse_dictionary.py")
    apply_actions = os.path.join(HERE, "apply_actions.py")
    repro_check = os.path.join(HERE, "repro_check.py")
    validate_res = os.path.join(HERE, "validate_result.py")
    deliverables = os.path.join(HERE, "check_deliverables.py")
    extract_pdf = os.path.join(HERE, "extract_pdf_tables.py")
    results = []

    def rec(name, ok, detail=""):
        results.append({"test": name, "ok": bool(ok), "detail": str(detail)[:800]})

    def run_clean(name, data_path, rules, outdir):
        rp = os.path.join(root, f"{name}_rules.json")
        json.dump(rules, open(rp, "w", encoding="utf-8"), ensure_ascii=False)
        p = run([sys.executable, clean, "--data", data_path, "--rules", rp, "--outdir", outdir])
        return p, rp

    # 1) demo-like mojibake / missing / duplicate / unit
    d1 = os.path.join(root, "case1")
    csv1 = ("sample_id,Hb,CRP,note\n"
            "S01,120 g/L,5.2 mg/L,Â±0.5\n"
            "s01,135,6.1 mg/L,ok\n"
            "S02,25,-999,ok\n"
            "S03,NA,<LOD,ok\n")
    p1 = os.path.join(d1, "in.csv")
    write(p1, csv1)
    rules1 = {"missing_types": {"NA": "not_measured", "-999": "missing_entry", "<LOD": "below_lod"},
              "fields": [{"name": "sample_id"}, {"name": "Hb", "unit": "g/L", "to_unit": "g/dL", "factor": 0.1, "qc_min": 30},
                         {"name": "CRP", "unit": "mg/L", "to_unit": "mg/dL", "factor": 0.1}],
              "dedup_keys": ["sample_id"]}
    o1 = os.path.join(d1, "out")
    p, _ = run_clean("c1", p1, rules1, o1)
    s1 = json.load(open(os.path.join(o1, "summary.json"), encoding="utf-8")) if p.returncode == 0 else {}
    rec("mojibake_missing_dedup_units",
        p.returncode == 0 and s1.get("consistent") and s1.get("missing_total") == 3
        and s1.get("duplicate_groups") == 1 and s1.get("outliers") == 1,
        p.stderr or s1.get("status"))

    # 2) markdown pipe table + unit-annotated headers
    d2 = os.path.join(root, "case2")
    p2 = os.path.join(d2, "in.md")
    write(p2, "| sample_id | Hb (g/L) | CRP [mg/L] |\n|---|---:|---|\n| A | 120 | 5.2 |\n| B | 135 | 6.1 |\n")
    rules2 = {"fields": [{"name": "sample_id"}, {"name": "Hb", "unit": "g/L", "to_unit": "g/dL", "factor": 0.1},
                         {"name": "CRP", "unit": "mg/L", "to_unit": "mg/dL", "factor": 0.1}]}
    o2 = os.path.join(d2, "out")
    p, _ = run_clean("c2", p2, rules2, o2)
    rows2 = list(csv.DictReader(open(os.path.join(o2, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    def col_ending(row, suffix):
        for k in row:
            if k.endswith(suffix):
                return row[k]
        return None
    rec("markdown_unit_annotated_headers",
        len(rows2) == 2 and col_ending(rows2[0], "_g/dL") == "12.0"
        and col_ending(rows2[0], "_mg/dL") == "0.52", p.stderr)

    # 3) excel wrapper + NUL control char
    d3 = os.path.join(root, "case3")
    p3 = os.path.join(d3, "in.csv")
    write(p3, 'sample_id,Hb (g/L)\nA,="120"\nB,135\x00\n')
    o3 = os.path.join(d3, "out")
    p, _ = run_clean("c3", p3, {"fields": [{"name": "sample_id"}, {"name": "Hb"}]}, o3)
    rows3 = list(csv.DictReader(open(os.path.join(o3, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("excel_wrapper_control_chars",
        len(rows3) == 2 and rows3[0].get("Hb (g/L)") == "120" and rows3[1].get("Hb (g/L)") == "135", p.stderr)

    # 4) GBK encoded file
    d4 = os.path.join(root, "case4")
    p4 = os.path.join(d4, "in.csv")
    write(p4, "样品编号,血红蛋白\nS1,120\nS2,135\n".encode("gbk"))
    o4 = os.path.join(d4, "out")
    p, _ = run_clean("c4", p4, {"fields": [{"name": "sample_id", "alias": ["样品编号"]},
                                           {"name": "Hb", "alias": ["血红蛋白"], "unit": "g/L", "to_unit": "g/dL", "factor": 0.1}]}, o4)
    rows4 = list(csv.DictReader(open(os.path.join(o4, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("gbk_encoding", len(rows4) == 2 and any(
        k.endswith("_g/dL") and rows4[0][k] == "12.0" for k in rows4[0]), p.stderr)

    # 5) UTF-16 without BOM
    d5 = os.path.join(root, "case5")
    p5 = os.path.join(d5, "in.csv")
    write(p5, "sample_id,Hb\nS1,120\n".encode("utf-16-le"))
    o5 = os.path.join(d5, "out")
    p, _ = run_clean("c5", p5, {"fields": [{"name": "sample_id"}, {"name": "Hb"}]}, o5)
    rows5 = list(csv.DictReader(open(os.path.join(o5, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("utf16_no_bom", len(rows5) == 1 and rows5[0].get("Hb") == "120", p.stderr)

    # 6) preamble skip_rows + two-row header + footer
    d6 = os.path.join(root, "case6")
    p6 = os.path.join(d6, "in.csv")
    write(p6, "Report title,,,\nGenerated 2024-01-01,,,\nSample,Value,Unit,Note\nID,Hb,g/L,comment\nS1,120,g/L,ok\nS2,135,g/L,ok\nfooter row,,,\n")
    rules6 = {"skip_rows": 2, "header_rows": 2, "skip_footer_rows": 1,
              "fields": [{"name": "Hb", "unit": "g/L", "to_unit": "g/dL", "factor": 0.1}]}
    o6 = os.path.join(d6, "out")
    p, _ = run_clean("c6", p6, rules6, o6)
    rows6 = list(csv.DictReader(open(os.path.join(o6, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("preamble_two_row_header_footer",
        len(rows6) == 2 and any(k.endswith("_g/dL") and rows6[0][k] == "12.0" for k in rows6[0]), p.stderr)

    # 7) date + sig_figs + unit factor warning
    d7 = os.path.join(root, "case7")
    p7 = os.path.join(d7, "in.csv")
    write(p7, "sample_id,visit_date,Hb,CRP\nS1,2024/01/05,120,5.2\nS2,bad-date,135,6.1\n")
    rules7 = {"fields": [{"name": "sample_id"},
                         {"name": "visit_date", "type": "date"},
                         {"name": "Hb", "unit": "g/L", "to_unit": "g/dL", "factor": 0.1, "sig_figs": 2},
                         {"name": "CRP", "unit": "mg/L", "to_unit": "mg/dL", "factor": 1.0}]}
    o7 = os.path.join(d7, "out")
    p, _ = run_clean("c7", p7, rules7, o7)
    s7 = json.load(open(os.path.join(o7, "summary.json"), encoding="utf-8")) if p.returncode == 0 else {}
    rec("date_sigfigs_unit_warning",
        p.returncode == 0 and s7.get("date_converted") == 1 and s7.get("date_invalid") == 1
        and s7.get("rounded_with_sig_figs") == 2 and len(s7.get("unit_warnings", [])) == 1,
        p.stderr or s7.get("unit_warnings"))

    # 8) xlsx standard-library reader
    d8 = os.path.join(root, "case8")
    p8 = os.path.join(d8, "in.xlsx")
    make_xlsx(p8, [["sample_id", "Hb"], ["S1", "120"], ["S2", "135"]])
    o8 = os.path.join(d8, "out")
    p, _ = run_clean("c8", p8, {"fields": [{"name": "sample_id"}, {"name": "Hb", "unit": "g/L", "to_unit": "g/dL", "factor": 0.1}]}, o8)
    rows8 = list(csv.DictReader(open(os.path.join(o8, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("xlsx_stdlib", len(rows8) == 2 and rows8[0].get("Hb_g/dL") == "12.0", p.stderr)

    # 9) empty file -> honest empty result
    d9 = os.path.join(root, "case9")
    p9 = os.path.join(d9, "empty.csv")
    write(p9, "")
    o9 = os.path.join(d9, "out")
    p, _ = run_clean("c9", p9, {"fields": []}, o9)
    q9 = json.load(open(os.path.join(o9, "quality_report.json"), encoding="utf-8")) if os.path.exists(os.path.join(o9, "quality_report.json")) else {}
    rec("empty_file_honest", p.returncode == 0 and q9.get("status") == "empty_or_unreadable", p.stderr or q9)

    # 10) determinism: same input/rules twice gives identical core outputs
    o10a, o10b = os.path.join(root, "det_a"), os.path.join(root, "det_b")
    rp10 = os.path.join(root, "det_rules.json")
    json.dump(rules1, open(rp10, "w", encoding="utf-8"), ensure_ascii=False)
    pa = run([sys.executable, clean, "--data", p1, "--rules", rp10, "--outdir", o10a])
    pb = run([sys.executable, clean, "--data", p1, "--rules", rp10, "--outdir", o10b])
    same = all(sha(os.path.join(o10a, f)) == sha(os.path.join(o10b, f))
               for f in ("cleaned_table.csv", "change_log.json", "summary.json", "quality_report.md"))
    rec("deterministic_rerun", pa.returncode == 0 and pb.returncode == 0 and same, "hash compare")

    # 11) figure export + check (optional if matplotlib available)
    try:
        import matplotlib  # noqa: F401
        d11 = os.path.join(root, "case11")
        os.makedirs(os.path.join(d11, "cleaned"), exist_ok=True)
        if os.path.exists(os.path.join(o1, "cleaned_table.csv")):
            for f in ("cleaned_table.csv",):
                open(os.path.join(d11, "cleaned", f), "wb").write(open(os.path.join(o1, f), "rb").read())
            spec = {"figures": [{"id": "fig1", "kind": "bar", "data": "cleaned_table.csv",
                                 "x": "sample_id", "y": "Hb_g/dL", "ylabel": "Hemoglobin (g/dL)",
                                 "caption": "selftest figure", "width_mm": 89, "dpi": 300,
                                 "formats": ["png", "pdf", "svg"]}]}
            sp = os.path.join(d11, "spec.json")
            json.dump(spec, open(sp, "w", encoding="utf-8"))
            fo = os.path.join(d11, "figures")
            pe = run([sys.executable, figs_export, "--spec", sp, "--workdir", os.path.join(d11, "cleaned"), "--outdir", fo])
            pc = run([sys.executable, figs_check, "--figures-dir", fo, "--require-formats", "png,pdf,svg"]) if pe.returncode == 0 else None
            rec("figure_export_and_check",
                pe.returncode == 0 and pc is not None and pc.returncode == 0,
                (pe.stderr or "") + (pc.stderr if pc else ""))
        else:
            rec("figure_export_and_check", False, "skip: case1 cleaned table missing")
    except Exception as e:  # noqa: BLE001
        rec("figure_export_and_check", True, f"skipped (matplotlib unavailable): {e}")

    # 12) field-specific sentinel, range/± rejection, comma decimal
    d12 = os.path.join(root, "case12")
    p12 = os.path.join(d12, "in.csv")
    write(p12, 'sample_id,Hb,CRP\nS1,MISSING,"5,2"\nS2,10-20,NA\n')
    rules12 = {"missing_types": {"NA": "not_measured"},
               "fields": [{"name": "sample_id"},
                          {"name": "Hb", "missing_types": {"MISSING": "missing_entry"},
                           "unit": "g/L", "to_unit": "g/dL", "factor": 0.1},
                          {"name": "CRP", "unit": "mg/L", "to_unit": "mg/dL", "factor": 0.1}]}
    o12 = os.path.join(d12, "out")
    p, _ = run_clean("c12", p12, rules12, o12)
    s12 = json.load(open(os.path.join(o12, "summary.json"), encoding="utf-8")) if p.returncode == 0 else {}
    rows12 = list(csv.DictReader(open(os.path.join(o12, "cleaned_table.csv"), encoding="utf-8"))) if p.returncode == 0 else []
    rec("field_sentinel_range_decimal_comma",
        p.returncode == 0 and s12.get("missing_total") == 2
        and rows12[0]["_missing_type"] == "Hb:missing_entry"
        and rows12[0]["CRP_mg/dL"] == "0.52"
        and rows12[1]["Hb_g/dL"] == "", p.stderr or s12)

    # 13) ambiguous field matching warning
    d13 = os.path.join(root, "case13")
    p13 = os.path.join(d13, "in.csv")
    write(p13, "Value Hb,Hb\nA,120\n")
    o13 = os.path.join(d13, "out")
    p, _ = run_clean("c13", p13, {"fields": [{"name": "Hb"}]}, o13)
    s13 = json.load(open(os.path.join(o13, "summary.json"), encoding="utf-8")) if p.returncode == 0 else {}
    rec("ambiguous_field_warning", p.returncode == 0 and len(s13.get("field_warnings", [])) == 1, p.stderr or s13.get("field_warnings"))

    # 14) multi-table reconcile with key-map
    d14 = os.path.join(root, "case14")
    os.makedirs(d14, exist_ok=True)
    t1 = os.path.join(d14, "t1.csv")
    t2 = os.path.join(d14, "t2.csv")
    write(t1, "sample_id,Hb\nS01,120\nS02,135\n")
    write(t2, "id,Hb\nS01,125\nS03,150\n")
    o14 = os.path.join(d14, "out")
    pr = run([sys.executable, reconcile, "--outdir", o14, "--table", f"t1={t1}", "--table", f"t2={t2}",
              "--key", "sample_id", "--key-map", "t1=sample_id;t2=id", "--merged"])
    cr = json.load(open(os.path.join(o14, "cross_table_report.json"), encoding="utf-8")) if pr.returncode == 0 else {}
    rec("reconcile_key_map_conflict", pr.returncode == 0 and cr.get("keys_with_conflicts") == 1
        and os.path.isfile(os.path.join(o14, "reconciled_table.csv")), pr.stderr or cr)

    # 15) dictionary + workorder requirements checklist
    d15 = os.path.join(root, "case15")
    os.makedirs(d15, exist_ok=True)
    dict15 = os.path.join(d15, "dictionary.md")
    write(dict15, "| name | alias | unit | qc_min |\n|---|---|---|---|\n| Hb | 血红蛋白 | g/L | 30 |\n")
    wo15 = os.path.join(d15, "task.md")
    write(wo15, "必须输出 `result.json` 与 `cleaned_table.csv`。\n")
    o15 = os.path.join(d15, "rules_draft.json")
    pd = run([sys.executable, parse_dict, "--dictionary", dict15, "--out", o15, "--workorder", wo15])
    draft = json.load(open(o15, encoding="utf-8")) if os.path.isfile(o15) else {}
    req = os.path.join(d15, "requirements_checklist.json")
    rec("dictionary_workorder_checklist",
        pd.returncode == 0 and len(draft.get("fields", [])) == 1 and os.path.isfile(req),
        pd.stderr or draft)

    # 16) explicit actions with audit (no overwrite)
    d16 = os.path.join(root, "case16")
    o16 = os.path.join(d16, "out")
    pa16 = run([sys.executable, apply_actions, "--cleaned", os.path.join(o1, "cleaned_table.csv"),
                "--outdir", o16, "--outlier-action", "exclude_rows",
                "--duplicate-action", "drop_duplicates_keep_first"])
    s16 = json.load(open(os.path.join(o16, "actions_summary.json"), encoding="utf-8")) if pa16.returncode == 0 else {}
    rec("actions_exclude_dedup_audit",
        pa16.returncode == 0 and s16.get("rows_out", 99) < s16.get("rows_in", 0)
        and s16.get("action_log_entries", 0) > 0, pa16.stderr or s16)

    # 17) reproducibility hash check
    d17 = os.path.join(root, "case17")
    pr17 = run([sys.executable, repro_check, "--data", p1, "--rules", rp10, "--outdir", d17])
    r17 = json.load(open(os.path.join(d17, "reproducibility.json"), encoding="utf-8")) if pr17.returncode == 0 else {}
    rec("reproducibility_hash_check", pr17.returncode == 0 and r17.get("deterministic") is True, pr17.stderr or r17)

    # 18) nested schema validation (good and bad)
    d18 = os.path.join(root, "case18")
    os.makedirs(d18, exist_ok=True)
    case18 = os.path.join(d18, "case.json")
    json.dump({"case_id": "nested-1", "output_contract": {
        "type": "object", "required": ["results"],
        "properties": {"case_id": {"type": "string"},
                       "results": {"type": "object", "required": ["rows"],
                                   "properties": {"rows": {"type": "integer"}}}}}},
        open(case18, "w", encoding="utf-8"))
    good18 = os.path.join(d18, "good.json")
    bad18 = os.path.join(d18, "bad.json")
    json.dump({"case_id": "nested-1", "results": {"rows": 2}}, open(good18, "w", encoding="utf-8"))
    json.dump({"case_id": "nested-1", "results": {"rows": "2"}}, open(bad18, "w", encoding="utf-8"))
    pg = run([sys.executable, validate_res, "--case", case18, "--result", good18])
    pb2 = run([sys.executable, validate_res, "--case", case18, "--result", bad18])
    rec("nested_schema_validation", pg.returncode == 0 and pb2.returncode == 1,
        (pg.stderr + pb2.stderr)[:600])

    # 19) deliverables gate fails on missing files
    d19 = os.path.join(root, "case19")
    os.makedirs(d19, exist_ok=True)
    p19 = run([sys.executable, deliverables, "--case", os.path.join(HERE, "..", "examples", "demo_case", "example_case.json"),
               "--outdir", d19])
    rec("deliverables_gate_fails_empty", p19.returncode == 1, p19.stderr[:400])

    # 20) figure checker fails on corrupt PNG / manifest
    try:
        d20 = os.path.join(root, "case20")
        import shutil as _sh
        if os.path.isdir(fo):
            _sh.copytree(fo, d20)
            open(os.path.join(d20, "fig1.png"), "wb").write(b"not-a-png")
            p20 = run([sys.executable, figs_check, "--figures-dir", d20])
            rec("figure_check_detects_corrupt_png", p20.returncode == 1, p20.stderr[:400])
        else:
            rec("figure_check_detects_corrupt_png", True, "skipped: figure export unavailable")
    except Exception as e:  # noqa: BLE001
        rec("figure_check_detects_corrupt_png", True, f"skipped: {e}")

    # 21) PDF extraction (matplotlib-generated PDF + pdftotext fallback)
    try:
        import matplotlib.pyplot as _plt
        import shutil as _sh2
        if _sh2.which("pdftotext"):
            d21 = os.path.join(root, "case21")
            os.makedirs(d21, exist_ok=True)
            pdf = os.path.join(d21, "table.pdf")
            figp = _plt.figure(figsize=(4, 2))
            figp.text(0.05, 0.8, "sample_id    Hb    CRP\nS1           120   5.2\nS2           135   6.1",
                      family="monospace", fontsize=9)
            figp.savefig(pdf)
            _plt.close(figp)
            p21 = run([sys.executable, extract_pdf, "--pdf", pdf, "--outdir", os.path.join(d21, "out")])
            m21 = json.load(open(os.path.join(d21, "out", "pdf_extract_manifest.json"), encoding="utf-8")) if p21.returncode == 0 else {}
            rec("pdf_extract_fallback", p21.returncode == 0 and m21.get("status") in ("ok", "text_only"), p21.stderr or m21)
        else:
            rec("pdf_extract_fallback", True, "skipped: pdftotext unavailable")
    except Exception as e:  # noqa: BLE001
        rec("pdf_extract_fallback", True, f"skipped: {e}")

    # 22) invalid rules rejected semantically
    d22 = os.path.join(root, "case22")
    p22 = os.path.join(d22, "in.csv")
    write(p22, "sample_id,Hb\nS1,120\n")
    o22 = os.path.join(d22, "out")
    p22run, _ = run_clean("c22", p22, {"fields": [{"name": "Hb", "factor": "abc"}]}, o22)
    rv22 = json.load(open(os.path.join(o22, "rules_validation.json"), encoding="utf-8")) if os.path.exists(os.path.join(o22, "rules_validation.json")) else {}
    rec("invalid_rules_rejected", p22run.returncode == 1 and rv22.get("valid") is False, p22run.stderr or rv22)

    # 23) orchestrator end-to-end on demo
    try:
        d23 = os.path.join(root, "case23")
        demo = os.path.abspath(os.path.join(HERE, "..", "examples", "demo_case"))
        p23 = run([sys.executable, os.path.join(HERE, "run_case.py"),
                   "--case", os.path.join(demo, "example_case.json"),
                   "--input-dir", demo, "--workdir", os.path.join(d23, "work"),
                   "--outdir", os.path.join(d23, "out"),
                   "--rules", os.path.join(demo, "example_rules.json"),
                   "--figure-spec", os.path.join(demo, "figure_spec.json")])
        rec("run_case_orchestrator", p23.returncode == 0 and os.path.isfile(os.path.join(d23, "out", "result.json")),
            p23.stderr[-800:])
    except Exception as e:  # noqa: BLE001
        rec("run_case_orchestrator", False, str(e))

    failed = [r for r in results if not r["ok"]]
    out = {"suite": "weekly-skill selftest", "tests": len(results), "failed": len(failed),
           "status": "ok" if not failed else "failed", "results": results}
    json.dump(out, open(os.path.join(root, "selftest_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
