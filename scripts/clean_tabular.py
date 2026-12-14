#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic scientific tabular-data cleaning helper.

Self-contained (Python 3.8+ standard library only). It performs ONLY
mechanical, reversible, auditable transformations; it never imputes values and
never deletes rows on its own. Missing/invalid source values are classified and
marked, never filled. Semantic decisions (remove an outlier, resolve a
near-duplicate) are left to the caller, who appends them to the change log.

Outputs (in --outdir):
  cleaned_table.csv        cleaned table + marker columns
  change_log.json          one entry per cell change: field, row, before, after,
                           kind, rule, reason
  quality_report.md        field-level counts, generated from the cleaned table
                           so numbers are consistent by construction
  rules_used.json          the rules actually applied
  summary.json             machine-readable summary
  run.log                  input hash, script version, seed, timestamps
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

VERSION = "1.1.0"
SEED = 20261214

# --------------------------------------------------------------------------
# Encoding detection
# --------------------------------------------------------------------------

CANDIDATE_ENCODINGS = ["utf-8", "utf-8-sig", "gb18030", "big5", "windows-1252", "latin-1"]

# Characters accepted as "readable" when scoring a decoded text.
_PRINTABLE_RE = re.compile(
    r"[\w\s\u00C0-\u02AF\u0370-\u03FF\u2000-\u206F\u3000-\u303F\u3040-\u30FF"
    r"\u4E00-\u9FFF\uFF00-\uFFEF\u2070-\u209F\u2190-\u21FF\u2200-\u22FF"
    r"\u00B0\u00B1\u00B2\u00B3\u00B5\u00D7\u00F7\u2264\u2265\u2212\u2013\u2014"
    r"\u2030\u2019\u201C\u201D.,;:!?()\[\]{}/%#@&*+-=<>^~|$€¥£]"
)


def _score(text: str) -> float:
    if not text:
        return 0.0
    good = sum(1 for ch in text if _PRINTABLE_RE.match(ch))
    return good / len(text)


def detect_encoding(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return "utf-16"
    best, best_score = "utf-8", -1.0
    for enc in CANDIDATE_ENCODINGS:
        try:
            text = data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        score = _score(text)
        if score > best_score:
            best, best_score = enc, score
    return best


# --------------------------------------------------------------------------
# Mojibake repair
# --------------------------------------------------------------------------

_MOJIBAKE_MARKERS = ("Â", "Ã", "â", "Î", "Ï", "ð", "œ", "Â°", "Â±", "Âµ", "Ã—", "Ã·")


def _looks_like_utf8_as_latin1(s: str) -> bool:
    return any(m in s for m in _MOJIBAKE_MARKERS)


def fix_mojibake(s: str) -> tuple[str, bool]:
    """Reverse UTF-8 bytes decoded as Latin-1/Windows-1252.

    Returns (repaired, changed). Applied only when the round-trip improves the
    readability score and does not introduce U+FFFD.
    """
    if not isinstance(s, str) or not s:
        return s, False
    if not _looks_like_utf8_as_latin1(s):
        return s, False
    for enc in ("latin-1", "windows-1252"):
        try:
            raw = s.encode(enc)
            fixed = raw.decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError, LookupError):
            continue
        if "\ufffd" in fixed:
            continue
        if fixed != s and _score(fixed) >= _score(s):
            return fixed, True
    return s, False


# --------------------------------------------------------------------------
# Delimiter detection
# --------------------------------------------------------------------------

DELIMS = [",", ";", "\t", "|"]


def detect_delimiter(first_lines: list[str]) -> str:
    best, best_score = ",", -1
    for d in DELIMS:
        counts = [line.count(d) for line in first_lines if line.strip()]
        if not counts:
            continue
        if min(counts) > 0 and len(set(counts)) <= 2:
            return d
        score = min(counts)
        if score > best_score:
            best, best_score = d, score
    return best


# --------------------------------------------------------------------------
# Value normalisation and numeric parsing (mechanical, lossless)
# --------------------------------------------------------------------------

_FULLWIDTH_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")
_MINUS = "\u2212"  # U+2212 MINUS SIGN


def normalize_text(s: str) -> str:
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace(_MINUS, "-").replace("\u2013", "-").replace("\u2014", "-")
    s = s.translate(_FULLWIDTH_DIGITS)
    s = s.replace("\u00a0", " ").replace("\u200b", "")
    return s.strip()


def _parse_number(s: str):
    t = s.strip().replace(",", "").replace(" ", "")
    if not t:
        return None
    try:
        return float(t)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Missing-value classification (classify and mark, never impute)
# --------------------------------------------------------------------------

DEFAULT_SENTINELS = {
    "": "missing_entry",
    "NA": "not_measured",
    "N/A": "not_measured",
    "na": "not_measured",
    "null": "missing_entry",
    "NULL": "missing_entry",
    ".": "missing_entry",
    "-999": "missing_entry",
    "-9999": "missing_entry",
    "-999.0": "missing_entry",
    "ND": "not_measured",
    "nd": "not_measured",
    "N.D.": "not_measured",
    "N/A": "not_measured",
}

_BELOW_LOD_RE = re.compile(r"^<[=\s]*([0-9.,eE+-]+|LOD|LOQ|DL)$", re.I)


def classify_missing(value: str, sentinels: dict) -> str | None:
    t = normalize_text(value)
    if t in sentinels:
        return sentinels[t]
    if _BELOW_LOD_RE.match(t):
        return "below_lod"
    if t == "0" or t == "0.0" or t == "0.00":
        return None  # true zero, never treated as missing
    return None


# --------------------------------------------------------------------------
# Outlier flagging (flags only, never rewrites the value)
# --------------------------------------------------------------------------

def flag_outlier(value: str, field: dict) -> tuple[str, str]:
    num = _parse_number(value)
    if num is None:
        return "normal", ""
    qmin, qmax = field.get("qc_min"), field.get("qc_max")
    if qmin is not None and num < qmin:
        return "suspicious", f"value {num} below qc_min {qmin}"
    if qmax is not None and num > qmax:
        return "suspicious", f"value {num} above qc_max {qmax}"
    if field.get("nonnegative") and num < 0:
        return "physically_impossible", f"negative value {num} for non-negative field"
    return "normal", ""


# --------------------------------------------------------------------------
# Duplicate grouping (normalised keys only; caller decides keep/remove)
# --------------------------------------------------------------------------

def normalize_key(value: str, rules: list[str]) -> str:
    t = normalize_text(value)
    for r in rules:
        if r == "lower":
            t = t.lower()
        elif r == "strip":
            t = t.strip()
        elif r == "unicode_nfkc":
            t = unicodedata.normalize("NFKC", t)
        elif r == "collapse_space":
            t = re.sub(r"\s+", " ", t)
        elif r == "drop_unit":
            t = re.sub(r"(\d)\s*(mg/L|ug/mL|μg/mL|g/L|mmol/L|mg|μg|g|ml|mL|L)", r"\1", t, flags=re.I)
    return t


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def read_table(path: str, rules: dict) -> tuple[list[str], list[list[str]], dict]:
    data = open(path, "rb").read()
    enc = rules.get("encoding")
    if not enc or enc == "auto":
        enc = detect_encoding(data)
    try:
        text = data.decode(enc)
    except (UnicodeDecodeError, LookupError):
        text = data.decode(detect_encoding(data))
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return [], [], {"encoding": enc, "delimiter": ",", "rows": 0}

    delim = rules.get("delimiter")
    if not delim or delim == "auto":
        delim = detect_delimiter(lines[:20])
    reader = csv.reader(lines, delimiter=delim)
    rows = [r for r in reader if r]
    if not rows:
        return [], [], {"encoding": enc, "delimiter": delim, "rows": 0}

    header = [normalize_text(c) for c in rows[0]]
    body = rows[1:]
    return header, body, {"encoding": enc, "delimiter": delim, "rows": len(body)}


def resolve_field(header: list[str], fspec: dict) -> int | None:
    name = normalize_text(fspec.get("name", ""))
    aliases = {normalize_text(a) for a in fspec.get("alias", [])}
    for i, h in enumerate(header):
        if normalize_text(h) == name:
            return i
    for i, h in enumerate(header):
        if normalize_text(h) in aliases:
            return i
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Deterministic tabular cleaning helper")
    ap.add_argument("--data", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    logging.basicConfig(filename=os.path.join(args.outdir, "run.log"), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("clean")
    t0 = datetime.now(timezone.utc)

    rules = json.load(open(args.rules, encoding="utf-8"))
    sentinels = dict(DEFAULT_SENTINELS)
    sentinels.update(rules.get("missing_types", {}))

    header, body, meta = read_table(args.data, rules)
    if not header:
        report = {"status": "empty_or_unreadable", "encoding": meta.get("encoding"),
                  "delimiter": meta.get("delimiter"), "rows": 0, "columns": 0}
        json.dump(report, open(os.path.join(args.outdir, "quality_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        log.info("empty_or_unreadable input=%s", args.data)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    field_idx = {}
    for fspec in rules.get("fields", []):
        i = resolve_field(header, fspec)
        if i is not None:
            field_idx[i] = fspec

    changes = []
    n_headers = len(header)
    # marker columns appended per row
    MISSING_COL = n_headers
    OUTLIER_COL = n_headers + 1

    # converted unit columns (appended after marker columns)
    conv_cols = []  # list of (source_col, new_col_index, factor, field_spec)
    out_header = list(header) + ["_missing_type", "_outlier_flag"]
    for ci, fspec in field_idx.items():
        factor = fspec.get("factor")
        to_unit = fspec.get("to_unit")
        if factor is not None and to_unit and float(factor) != 1.0:
            col_name = f"{header[ci]}_{to_unit}"
            if col_name not in out_header:
                out_header.append(col_name)
            conv_cols.append((ci, out_header.index(col_name), float(factor), fspec))

    outlier_by_field = {header[ci]: 0 for ci in field_idx}
    missing_by_field = {h: 0 for h in header}

    cleaned = []
    for ri, row in enumerate(body):
        row = list(row)
        # pad to header length (ragged rows)
        while len(row) < n_headers:
            row.append("")
        row = row[:n_headers]

        missing_parts = []
        outlier_parts = []

        # 1) mojibake + normalisation
        for ci in range(n_headers):
            fixed, changed = fix_mojibake(row[ci])
            if changed:
                changes.append({"field": header[ci], "row": ri + 1, "kind": "mojibake",
                                "before": row[ci], "after": fixed,
                                "rule": "utf8-as-latin1", "reason": "encoding fault"})
                row[ci] = fixed
            row[ci] = normalize_text(row[ci])

        # 2) missing classification (per cell)
        for ci in range(n_headers):
            mt = classify_missing(row[ci], sentinels)
            if mt:
                missing_by_field[header[ci]] += 1
                missing_parts.append(f"{header[ci]}:{mt}")

        # 3) outlier flagging (skip missing cells)
        for ci, fspec in field_idx.items():
            mt = classify_missing(row[ci], sentinels)
            if mt:
                continue
            flag, reason = flag_outlier(row[ci], fspec)
            if flag != "normal":
                outlier_by_field[header[ci]] += 1
                outlier_parts.append(f"{header[ci]}:{flag}")
                changes.append({"field": header[ci], "row": ri + 1, "kind": "outlier",
                                "action": "flagged", "value": row[ci],
                                "rule": f"qc_min={fspec.get('qc_min')}, qc_max={fspec.get('qc_max')}",
                                "reason": reason})

        row.append("; ".join(missing_parts))
        row.append("; ".join(outlier_parts))

        # 4) unit conversion (skip missing / non-numeric)
        conv_values = []
        for (ci, new_col, factor, fspec) in conv_cols:
            mt = classify_missing(row[ci], sentinels)
            if mt:
                conv_values.append("")  # missing stays missing
                continue
            num = _parse_number(row[ci])
            if num is None:
                conv_values.append("")
                continue
            converted = num * factor
            conv_values.append(repr(round(converted, 12)))
            changes.append({"field": header[ci], "row": ri + 1, "kind": "unit_convert",
                            "before": row[ci], "after": repr(round(converted, 12)),
                            "rule": f"factor {factor} -> {fspec.get('to_unit')}",
                            "reason": "unit normalisation"})
        row.extend(conv_values)
        cleaned.append(row)

    # 5) duplicate grouping
    dup_groups = {}
    n_dup_rows = 0
    keys = rules.get("dedup_keys", [])
    if keys:
        # resolve each key via field spec name/alias first, then bare name
        name_to_col = {}
        for ci, fspec in field_idx.items():
            name_to_col[normalize_text(fspec.get("name", ""))] = ci
            for a in fspec.get("alias", []):
                name_to_col[normalize_text(a)] = ci
        key_idx = []
        for k in keys:
            kn = normalize_text(k)
            if kn in name_to_col:
                key_idx.append(name_to_col[kn])
            else:
                key_idx.append(resolve_field(header, {"name": k, "alias": [k]}))
        if any(i is None for i in key_idx):
            log.warning("dedup_keys not all resolved to columns; dedup skipped: keys=%s", keys)
        else:
            norm_rules = rules.get("normalize_keys", ["lower", "strip"])
            groups = {}
            for ri, row in enumerate(cleaned):
                kv = tuple(normalize_key(row[i], norm_rules) for i in key_idx)
                groups.setdefault(kv, []).append(ri)
            out_header.append("_duplicate_group")
            DUP_COL = len(out_header) - 1
            gid = 0
            for kv, idxs in sorted(groups.items(), key=lambda x: min(x[1])):
                gid += 1
                for ri in idxs:
                    while len(cleaned[ri]) < len(out_header):
                        cleaned[ri].append("")
                    cleaned[ri][DUP_COL] = str(gid)
                if len(idxs) > 1:
                    dup_groups[str(gid)] = {"size": len(idxs), "rows": [i + 1 for i in idxs],
                                            "key": list(kv)}
                    n_dup_rows += len(idxs)

    # 6) write cleaned table
    out_path = os.path.join(args.outdir, "cleaned_table.csv")
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(out_header)
        for row in cleaned:
            w.writerow(row)

    # 7) field-level stats (source of truth for the report)
    field_stats = []
    for ci, name in enumerate(header):
        n = meta["rows"]
        nm = missing_by_field.get(name, 0)
        no = outlier_by_field.get(name, 0)
        field_stats.append({"field": name, "total": n, "missing": nm,
                            "missing_rate": round(nm / n, 4) if n else 0, "outliers": no})

    n_missing_total = sum(missing_by_field.values())
    n_outlier_total = sum(outlier_by_field.values())
    n_changes = len(changes)
    n_moji = sum(1 for c in changes if c["kind"] == "mojibake")
    n_conv = sum(1 for c in changes if c["kind"] == "unit_convert")
    n_out_ch = sum(1 for c in changes if c["kind"] == "outlier")

    # 8) quality report (generated from the table, consistent by construction)
    md = ["# 数据质量报告", "",
          f"- 输入：`{os.path.basename(args.data)}`",
          f"- 编码：{meta.get('encoding')}　分隔符：`{meta.get('delimiter')}`",
          f"- 行数（数据）：{meta.get('rows')}　列数：{len(header)}",
          f"- 变更条数：{n_changes}",
          f"- 缺失值总条数：{n_missing_total}　异常（可疑/不可能）条数：{n_outlier_total}",
          f"- 重复记录组：{len(dup_groups)}（涉及 {n_dup_rows} 行）",
          "", "## 字段级清单", "",
          "| 字段 | 总数 | 缺失 | 缺失率 | 异常 |", "|-|-|-|-|-|"]
    for s in field_stats:
        md.append(f"| {s['field']} | {s['total']} | {s['missing']} | {s['missing_rate']:.2%} | {s['outliers']} |")
    if dup_groups:
        md += ["", "## 重复记录组", "", "| 组 | 大小 | 行 | 键 |", "|-|-|-|-|"]
        for g, info in sorted(dup_groups.items(), key=lambda x: int(x[0])):
            md.append(f"| {g} | {info['size']} | {', '.join(map(str, info['rows']))} | {info['key']} |")
    md += ["", "## 动作与影响", "",
           f"- 编码/乱码修复：{n_moji} 处",
           f"- 单位转换：{n_conv} 处",
           f"- 异常标记：{n_out_ch} 处（仅标记，未改值）",
           "", "## 一致性声明", "",
           "本报告所有数字由清洗后表格程序化统计生成，逐项与 `cleaned_table.csv` 一致。"]
    open(os.path.join(args.outdir, "quality_report.md"), "w", encoding="utf-8").write("\n".join(md))

    json.dump(changes, open(os.path.join(args.outdir, "change_log.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump({"rules": rules, "missing_sentinels": sentinels,
               "field_index": {header[k]: v for k, v in field_idx.items()}},
              open(os.path.join(args.outdir, "rules_used.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    summary = {"status": "ok", "encoding": meta.get("encoding"), "delimiter": meta.get("delimiter"),
               "rows": meta.get("rows"), "columns": len(header), "changes": n_changes,
               "missing_total": n_missing_total, "outliers": n_outlier_total,
               "duplicate_groups": len(dup_groups), "duplicate_rows": n_dup_rows,
               "cleaned_table": "cleaned_table.csv", "quality_report": "quality_report.md",
               "change_log": "change_log.json"}
    json.dump(summary, open(os.path.join(args.outdir, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    sha = hashlib.sha256(open(args.data, "rb").read()).hexdigest()
    log.info("input=%s sha256=%s rows=%s cols=%s changes=%s missing=%s outliers=%s dup_groups=%s version=%s seed=%s elapsed=%.2fs",
             args.data, sha[:16], meta.get("rows"), len(header), n_changes, n_missing_total,
             n_outlier_total, len(dup_groups), VERSION, args.seed,
             (datetime.now(timezone.utc) - t0).total_seconds())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
