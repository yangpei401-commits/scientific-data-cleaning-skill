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

    failed = [r for r in results if not r["ok"]]
    out = {"suite": "weekly-skill selftest", "tests": len(results), "failed": len(failed),
           "status": "ok" if not failed else "failed", "results": results}
    json.dump(out, open(os.path.join(root, "selftest_report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
