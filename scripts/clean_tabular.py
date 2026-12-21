#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic scientific tabular-data cleaning helper.

Self-contained (Python 3.8+ standard library only). It performs ONLY
mechanical, reversible, auditable transformations; it never imputes values and
never deletes rows on its own. Missing/invalid source values are classified and
marked, never filled. Semantic decisions (remove an outlier, resolve a
near-duplicate) are left to the caller, who appends them to the change log.

Outputs (in --outdir):
  raw_snapshot.<ext>       byte-identical copy of the original input
  input_manifest.json      input size/SHA-256, rules hash, script version, seed
  cleaned_table.csv        cleaned table + marker columns
  change_log.json          one entry per cell change: field, row, before, after,
                           kind, rule, reason
  quality_report.md        field-level counts, generated from the cleaned table
                           so numbers are consistent by construction
  consistency_check.json   re-reads cleaned_table.csv and asserts every report
                           count equals the table count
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
import shutil
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone

VERSION = "1.6.0"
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
    # UTF-16 without BOM: lots of NUL bytes in the first block.
    head = data[:400]
    if head and head.count(b"\x00") > max(8, len(head) // 5):
        best_u16, best_s = None, -1.0
        for enc in ("utf-16-le", "utf-16-be"):
            try:
                text = data.decode(enc)
            except UnicodeDecodeError:
                continue
            score = _score(text)
            if score > best_s:
                best_u16, best_s = enc, score
        if best_u16:
            return best_u16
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
# Mojibake repair (UTF-8 bytes decoded as Latin-1 / Windows-1252)
# --------------------------------------------------------------------------

def fix_mojibake(s: str) -> tuple[str, bool]:
    """Reverse UTF-8 bytes that were decoded as Latin-1/Windows-1252.

    Works generically: encode the string back to bytes with the legacy codec
    and decode the bytes as UTF-8. Legitimate non-ASCII text whose legacy bytes
    are not valid UTF-8 (e.g. "°", "±", "μ", "é") is left untouched; mojibake
    such as "Â±" -> "±", "Î¼" -> "μ", "ä¸" -> "中" is repaired. Applied only
    when the round-trip is valid UTF-8 without U+FFFD and readability does not
    drop. Up to two rounds handle double-encoding.
    """
    if not isinstance(s, str) or not s or s.isascii():
        return s, False
    cur = s
    changed_any = False
    for _ in range(2):
        improved = False
        for enc in ("latin-1", "windows-1252"):
            try:
                raw = cur.encode(enc)
                fixed = raw.decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError, LookupError):
                continue
            if "\ufffd" in fixed:
                continue
            if fixed != cur and _score(fixed) >= _score(cur):
                cur = fixed
                improved = True
                changed_any = True
                break
        if not improved:
            break
    return cur, changed_any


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

_NUM_LEAD_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*[^\d\s].*$")


def normalize_text(s: str) -> str:
    if s is None:
        return ""
    s = str(s)
    # Excel text-storage wrapper, e.g. ="120" -> 120
    if len(s) >= 3 and s.startswith('="') and s.endswith('"'):
        s = s[2:-1]
    # control characters that break CSV/display
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", s)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace(_MINUS, "-").replace("\u2013", "-").replace("\u2014", "-")
    s = s.translate(_FULLWIDTH_DIGITS)
    s = s.replace("\u00a0", " ").replace("\u200b", "").replace("\u2060", "")
    return s.strip()


def _to_float(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_number(s: str):
    """Parse a numeric cell. Accepts thousands commas and a trailing unit,
    e.g. '1,234.5' or '120 g/L'. Returns float or None.

    Non-single values are deliberately NOT parsed: ranges ('10-20'), summaries
    ('5.2 ± 0.4'), and censored comparisons ('<LOD', '>100') return None so
    they are never mistaken for a single measurement.
    """
    if s is None:
        return None
    t = str(s).strip()
    if not t:
        return None
    if "±" in t or "+/-" in t or re.search(r"\d\s*[-–—~]\s*\d", t):
        return None
    if t[0] in "<>≤≥":
        return None
    compact = t.replace(" ", "")
    # comma-decimal (e.g. 5,2) vs thousands separator (e.g. 1,234.5)
    if re.fullmatch(r"[+-]?\d+,\d{1,2}", compact) and "." not in compact:
        compact = compact.replace(",", ".")
    else:
        compact = compact.replace(",", "")
    try:
        return float(compact)
    except ValueError:
        pass
    m = _NUM_LEAD_RE.match(t)
    if m:
        try:
            return float(m.group(1))
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------
# Missing-value classification (classify and mark, never impute)
# --------------------------------------------------------------------------

DEFAULT_SENTINELS = {
    "": "missing_entry",
    "NA": "not_measured",
    "N/A": "not_measured",
    "N.A.": "not_measured",
    "na": "not_measured",
    "n/a": "not_measured",
    "null": "missing_entry",
    "NULL": "missing_entry",
    "None": "missing_entry",
    "none": "missing_entry",
    "nan": "missing_entry",
    "NaN": "missing_entry",
    "NAN": "missing_entry",
    ".": "missing_entry",
    "...": "missing_entry",
    "…": "missing_entry",
    "-": "missing_entry",
    "--": "missing_entry",
    "—": "missing_entry",
    "–": "missing_entry",
    "-999": "missing_entry",
    "-9999": "missing_entry",
    "-999.0": "missing_entry",
    "-999.00": "missing_entry",
    "#N/A": "missing_entry",
    "#N/A N/A": "missing_entry",
    "#VALUE!": "missing_entry",
    "ND": "not_measured",
    "nd": "not_measured",
    "N.D.": "not_measured",
    "未检测": "not_measured",
    "未测": "not_measured",
    "未测定": "not_measured",
    "missing": "not_measured",
    "未检出": "below_lod",
    "低于检出限": "below_lod",
    "低于检测限": "below_lod",
    "不能计算": "missing_entry",
    "无法计算": "missing_entry",
}

_BELOW_LOD_RE = re.compile(r"^(?:<|<=|≤)\s*([0-9.,eE+-]+|LOD|LOQ|DL|BLQ)?$", re.I)
_BLQ_RE = re.compile(r"^(?:BLQ|LOQ|LOD|DL)$", re.I)


def classify_missing(value: str, sentinels: dict) -> str | None:
    t = normalize_text(value)
    if t in sentinels:
        return sentinels[t]
    # case-insensitive fallback for sentinel spellings
    tl = t.lower()
    for k, v in sentinels.items():
        if str(k).strip().lower() == tl and k != "":
            return v
    if _BELOW_LOD_RE.match(t) or _BLQ_RE.match(t):
        return "below_lod"
    if t in ("0", "0.0", "0.00", "0.000"):
        return None  # true zero, never treated as missing
    return None


# --------------------------------------------------------------------------
# Outlier flagging (flags only, never rewrites the value)
# --------------------------------------------------------------------------

def flag_outlier(value: str, field: dict) -> tuple[str, str]:
    num = _parse_number(value)
    if num is None:
        return "normal", ""
    qmin = _to_float(field.get("qc_min", field.get("min", field.get("valid_min"))))
    qmax = _to_float(field.get("qc_max", field.get("max", field.get("valid_max"))))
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
# Dates, significant figures, unit-factor sanity checks
# --------------------------------------------------------------------------

def _format_sig(value: float, sig: int) -> str:
    if sig is None or sig <= 0:
        return repr(round(value, 12))
    return format(value, f".{int(sig)}g")


def _normalize_unit(u: str) -> str:
    return (normalize_text(u or "").replace("µ", "μ").replace("ug", "μg")
            .replace(" ", "").lower())


_UNIT_FACTORS = {
    ("g/l", "mg/l"): 1000.0, ("mg/l", "g/l"): 0.001,
    ("g/l", "g/dl"): 0.1, ("g/dl", "g/l"): 10.0,
    ("mg/l", "mg/dl"): 0.1, ("mg/dl", "mg/l"): 10.0,
    ("mg/l", "μg/ml"): 1.0, ("μg/ml", "mg/l"): 1.0,
    ("g/l", "μg/ml"): 1000.0, ("μg/ml", "g/l"): 0.001,
    ("g/dl", "mg/dl"): 10.0, ("mg/dl", "g/dl"): 0.1,
}


def unit_factor_warning(unit: str, to_unit: str, factor: float) -> str | None:
    if not unit or not to_unit or factor is None:
        return None
    key = (_normalize_unit(unit), _normalize_unit(to_unit))
    expected = _UNIT_FACTORS.get(key)
    if expected is not None and abs(factor - expected) > 1e-6 * max(1.0, abs(expected)):
        return f"factor {factor} for {unit} -> {to_unit} differs from conventional {expected}"
    return None


def _parse_date(value: str, fspec: dict) -> tuple[str | None, str | None]:
    """Return (iso_string, error_reason). Supports ISO and common formats."""
    t = normalize_text(value)
    if not t:
        return None, None
    # Excel serial date (1900 date system)
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        try:
            serial = float(t)
            if 1 <= serial <= 2958465:
                dt = datetime(1899, 12, 30) + timedelta(days=serial)
                return dt.isoformat(), None
        except ValueError:
            pass
    fmts = fspec.get("date_formats") or [
        "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d/%m/%Y", "%m/%d/%Y",
        "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%d-%b-%Y", "%b %d, %Y",
    ]
    dt = None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        for fmt in fmts:
            try:
                dt = datetime.strptime(t, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None, "unparseable_date"
    src_tz = fspec.get("source_timezone")
    dst_tz = fspec.get("to_timezone", fspec.get("timezone"))
    if src_tz and dt.tzinfo is None:
        try:
            from zoneinfo import ZoneInfo
            dt = dt.replace(tzinfo=ZoneInfo(src_tz))
        except Exception:
            pass
    if dst_tz and dt.tzinfo is not None:
        try:
            from zoneinfo import ZoneInfo
            dt = dt.astimezone(ZoneInfo(dst_tz))
        except Exception:
            pass
    return dt.isoformat(), None


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def _read_xlsx_rows(path: str, sheet_spec=None) -> list[list[str]]:
    """Read one .xlsx sheet as strings using only the standard library."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"):
                shared.append("".join(t.text or "" for t in si.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        ns_r = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        sheets = [(s.attrib.get("name", ""), s.attrib.get(ns_r, ""))
                  for s in wb.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet")]
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        relmap = {r.attrib.get("Id"): r.attrib.get("Target", "") for r in rels}
        if not sheets:
            return []
        chosen = None
        if sheet_spec is None:
            chosen = sheets[0]
        else:
            for idx, sh in enumerate(sheets, 1):
                if str(sheet_spec) == str(idx) or str(sheet_spec) == sh[0]:
                    chosen = sh
                    break
        if chosen is None:
            chosen = sheets[0]
        target = relmap.get(chosen[1], "worksheets/sheet1.xml")
        if target.startswith("/"):
            target = target.lstrip("/")
        elif not target.startswith("xl/"):
            target = "xl/" + target
        target = os.path.normpath(target).replace("\\", "/")
        root = ET.fromstring(z.read(target))
        rows = []
        main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for row in root.iter(main + "row"):
            cells = {}
            maxc = 0
            for c in row.findall(main + "c"):
                ref = c.attrib.get("r", "A1")
                letters = re.match(r"[A-Z]+", ref.upper())
                if not letters:
                    continue
                ci = 0
                for ch in letters.group(0):
                    ci = ci * 26 + (ord(ch) - 64)
                ci -= 1
                t = c.attrib.get("t")
                v = c.find(main + "v")
                val = v.text if v is not None and v.text is not None else ""
                if t == "s" and val:
                    try:
                        val = shared[int(val)]
                    except (ValueError, IndexError):
                        val = ""
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(main + "t"))
                elif t == "b":
                    val = "TRUE" if val == "1" else "FALSE"
                elif t == "e":
                    val = val or "#ERROR"
                cells[ci] = val
                maxc = max(maxc, ci + 1)
            rows.append([cells.get(i, "") for i in range(maxc)])
        return rows


def _apply_skip_and_header_rows(rows: list[list[str]], rules: dict, meta: dict):
    """Apply skip_rows / skip_footer_rows / header_rows to raw rows."""
    skip = rules.get("skip_rows")
    if isinstance(skip, int) and skip > 0:
        rows = rows[skip:]
    elif isinstance(skip, list):
        drop = {int(x) for x in skip if isinstance(x, int) or str(x).isdigit()}
        rows = [r for i, r in enumerate(rows, 1) if i not in drop]
    footer = rules.get("skip_footer_rows")
    if isinstance(footer, int) and footer > 0 and footer < len(rows):
        rows = rows[:-footer]
    header_rows = rules.get("header_rows", rules.get("header_row", 1))
    try:
        header_rows = max(1, int(header_rows))
    except (TypeError, ValueError):
        header_rows = 1
    rows = [r for r in rows if any(normalize_text(c) for c in r)]
    if not rows:
        return [], [], {"encoding": meta.get("encoding"), "delimiter": meta.get("delimiter"),
                        "rows": 0, "header_changes": []}
    header, header_changes = [], []
    if header_rows > 1:
        ncol = max(len(r) for r in rows[:header_rows])
        for ci in range(ncol):
            parts = []
            for r in rows[:header_rows]:
                cell = r[ci] if ci < len(r) else ""
                fixed, changed = fix_mojibake(cell)
                norm = normalize_text(fixed)
                if norm and (not parts or parts[-1] != norm):
                    parts.append(norm)
                if changed:
                    header_changes.append({"col": ci + 1, "before": cell, "after": norm})
            header.append(" ".join(parts))
    else:
        for ci, cell in enumerate(rows[0]):
            fixed, changed = fix_mojibake(cell)
            norm = normalize_text(fixed)
            if changed:
                header_changes.append({"col": ci + 1, "before": cell, "after": norm})
            header.append(norm)
    body = rows[header_rows:]
    meta = dict(meta)
    meta.update({"rows": len(body), "header_changes": header_changes})
    return header, body, meta


def read_table(path: str, rules: dict) -> tuple[list[str], list[list[str]], dict]:
    ext = os.path.splitext(path)[1].lower()
    meta = {"encoding": "xlsx", "delimiter": "xlsx"}
    if ext == ".json":
        try:
            obj = json.load(open(path, encoding="utf-8"))
            if isinstance(obj, dict):
                for k in ("data", "rows", "records", "fields", "items"):
                    if isinstance(obj.get(k), list):
                        obj = obj[k]
                        break
            if isinstance(obj, list) and obj and isinstance(obj[0], dict):
                header = []
                for item in obj:
                    for k in item:
                        if k not in header:
                            header.append(str(k))
                rows = [[str(item.get(h, "")) if item.get(h) is not None else "" for h in header]
                        for item in obj]
                return _apply_skip_and_header_rows(rows, rules, {"encoding": "json", "delimiter": "json"})
            meta["error"] = "json_not_tabular_list_of_objects"
            return [], [], meta
        except Exception as exc:  # noqa: BLE001
            meta["error"] = f"json_read_error: {exc}"
            return [], [], meta
    if ext in (".xlsx", ".xlsm"):
        try:
            rows = _read_xlsx_rows(path, rules.get("sheet", rules.get("sheet_name")))
        except Exception as exc:  # corrupt zip/xml -> honest empty result
            meta["error"] = f"xlsx_read_error: {exc}"
            return [], [], meta
        return _apply_skip_and_header_rows(rows, rules, meta)

    data = open(path, "rb").read()
    enc = rules.get("encoding")
    if not enc or enc == "auto":
        enc = detect_encoding(data)
    try:
        text = data.decode(enc)
    except (UnicodeDecodeError, LookupError):
        enc = detect_encoding(data)
        text = data.decode(enc)
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")

    raw_lines = text.splitlines()
    lines = [ln for ln in raw_lines if ln.strip()]
    if not lines:
        return [], [], {"encoding": enc, "delimiter": ",", "rows": 0, "header_changes": []}

    delim = rules.get("delimiter")
    # Markdown pipe table: header | --- | --- | rows
    md_sep = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
    md_table = len(lines) >= 2 and "|" in lines[0] and bool(md_sep.match(lines[1]))
    if md_table:
        lines = [lines[0]] + lines[2:]
        lines = [ln.strip().strip("|").strip() for ln in lines]
        delim = "|"
    elif not delim or delim == "auto":
        delim = detect_delimiter(lines[:20])
    reader = csv.reader(lines, delimiter=delim)
    rows = [r for r in reader if r]
    if not rows:
        return [], [], {"encoding": enc, "delimiter": delim, "rows": 0, "header_changes": []}
    meta.update({"encoding": enc, "delimiter": delim})
    return _apply_skip_and_header_rows(rows, rules, meta)


def _header_base(h: str) -> str:
    """Strip a trailing unit annotation, e.g. 'Hb (g/L)' -> 'hb'."""
    t = normalize_text(h).lower()
    t = re.sub(r"\s*[\(\[].*?[\)\]]\s*$", "", t)
    return t.strip()


def resolve_field(header: list[str], fspec: dict) -> int | None:
    name = normalize_text(fspec.get("name", ""))
    aliases = [normalize_text(a) for a in fspec.get("alias", [])]
    keys = [k for k in [name] + aliases if k]
    if not keys:
        return None
    # 1) exact name
    for i, h in enumerate(header):
        if normalize_text(h) == name:
            return i
    # 2) exact alias (case-insensitive)
    alias_l = {a.lower() for a in aliases}
    for i, h in enumerate(header):
        if normalize_text(h).lower() in alias_l:
            return i
    # 3) header with a trailing unit annotation, e.g. 'Hb (g/L)' / '血红蛋白 [g/L]'
    key_bases = {_header_base(k) for k in keys}
    for i, h in enumerate(header):
        if _header_base(h) in key_bases:
            return i
    # 4) prefixed/unit form, e.g. 'Hb_g/L' or 'CRP mg/L'
    for i, h in enumerate(header):
        hl = normalize_text(h).lower()
        for k in keys:
            kl = normalize_text(k).lower()
            if hl.startswith(kl + " ") or hl.startswith(kl + "_") or hl.startswith(kl + "("):
                return i
    # 5) multi-row header token match, e.g. 'Value Hb' / 'Sample ID'
    key_tokens = {_header_base(k) for k in keys} | alias_l
    for i, h in enumerate(header):
        tokens = re.split(r"[\s_/|]+", normalize_text(h).lower())
        if any(tok in key_tokens for tok in tokens if tok):
            return i
    return None


# --------------------------------------------------------------------------
# Auxiliary distribution diagnostics (descriptive only; never changes values)
# --------------------------------------------------------------------------

def _median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def distribution_diagnostics(cleaned: list[list[str]], header: list[str], field_idx: dict,
                             sentinels: dict) -> dict:
    """Tukey-style 3*IQR fences on the cleaned numeric values.

    Reported for methodology transparency only: it does NOT alter values and
    does NOT change `_outlier_flag` (QC bounds remain authoritative).
    """
    out = {}
    for ci, fspec in field_idx.items():
        vals = []
        for ri, row in enumerate(cleaned):
            if ci >= len(row):
                continue
            cell = row[ci]
            if classify_missing(cell, sentinels):
                continue
            num = _parse_number(cell)
            if num is not None:
                vals.append((ri + 1, num))
        if len(vals) < 4:
            continue
        nums = [v for _, v in vals]
        s = sorted(nums)
        mid = len(s) // 2
        lower = s[:mid]
        upper = s[mid:] if len(s) % 2 == 0 else s[mid + 1:]
        if not lower or not upper:
            continue
        q1, q3 = _median(lower), _median(upper)
        iqr = q3 - q1
        if iqr <= 0:
            continue
        lf, uf = q1 - 3 * iqr, q3 + 3 * iqr
        extremes = [{"row": r, "value": v} for r, v in vals if v < lf or v > uf]
        out[header[ci]] = {
            "n_numeric": len(nums), "min": min(nums), "max": max(nums),
            "q1": round(q1, 6), "q3": round(q3, 6), "iqr": round(iqr, 6),
            "lower_fence_3iqr": round(lf, 6), "upper_fence_3iqr": round(uf, 6),
            "extreme_rows": extremes,
            "note": "auxiliary 3*IQR diagnostic only; does not modify values or _outlier_flag",
        }
    return out


# --------------------------------------------------------------------------
# Consistency check: re-read the written table and compare with report counts
# --------------------------------------------------------------------------

def verify_consistency(out_path: str, header: list[str], n_rows: int, sentinels: dict,
                       missing_expected: dict, outlier_expected: dict,
                       dup_groups_expected: dict) -> dict:
    with open(out_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    checks = {"row_count": {"expected": n_rows, "actual": len(rows)}}
    ok = len(rows) == n_rows

    for name in header:
        # missing counts straight from the written cells
        actual_missing = sum(1 for r in rows if classify_missing(r.get(name, ""), sentinels))
        exp = missing_expected.get(name, 0)
        checks.setdefault("missing", {})[name] = {"expected": exp, "actual": actual_missing,
                                                  "ok": exp == actual_missing}
        ok = ok and exp == actual_missing
        # outlier counts from the marker column
        actual_out = 0
        for r in rows:
            marker = r.get("_outlier_flag", "") or ""
            for part in [p.strip() for p in marker.split(";") if p.strip()]:
                if part.startswith(name + ":"):
                    actual_out += 1
        exp_o = outlier_expected.get(name, 0)
        checks.setdefault("outliers", {})[name] = {"expected": exp_o, "actual": actual_out,
                                                   "ok": exp_o == actual_out}
        ok = ok and exp_o == actual_out

    if "_duplicate_group" in (rows[0].keys() if rows else []):
        from collections import Counter
        cnt = Counter(r.get("_duplicate_group", "") for r in rows if r.get("_duplicate_group", ""))
        actual_groups = sum(1 for v in cnt.values() if v > 1)
    else:
        actual_groups = 0
    checks["duplicate_groups"] = {"expected": len(dup_groups_expected), "actual": actual_groups,
                                  "ok": len(dup_groups_expected) == actual_groups}
    ok = ok and len(dup_groups_expected) == actual_groups

    checks["consistent"] = ok
    return checks


def encoding_report(data: bytes, chosen: str) -> dict:
    """Report readability scores for candidate encodings (audit only)."""
    candidates = []
    for enc in ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be",
                "gb18030", "big5", "windows-1252", "latin-1"]:
        try:
            text = data.decode(enc)
            candidates.append({"encoding": enc, "score": round(_score(text), 4),
                               "chars": len(text), "ok": True})
        except (UnicodeDecodeError, LookupError):
            candidates.append({"encoding": enc, "score": 0.0, "chars": 0, "ok": False})
    return {"chosen": chosen, "candidates": candidates}


def validate_rules(rules: dict) -> dict:
    errors, warnings = [], []
    if not isinstance(rules, dict):
        return {"valid": False, "errors": ["rules.json must be a JSON object"], "warnings": []}
    fields = rules.get("fields")
    if not isinstance(fields, list):
        errors.append("rules.fields must be a list")
        fields = []
    allowed_missing = {"not_measured", "below_lod", "missing_entry"}
    if "missing_types" in rules:
        if not isinstance(rules["missing_types"], dict):
            errors.append("missing_types must be an object")
        else:
            for k, v in rules["missing_types"].items():
                if v not in allowed_missing:
                    errors.append(f"missing_types[{k!r}]={v!r} not in {sorted(allowed_missing)}")
    for i, f in enumerate(fields):
        if not isinstance(f, dict):
            errors.append(f"fields[{i}] must be an object")
            continue
        name = f.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"fields[{i}].name missing/empty")
        for k in ("factor", "conversion_factor", "qc_min", "qc_max", "min", "max"):
            if k in f and f[k] not in (None, ""):
                if _to_float(f[k]) is None:
                    errors.append(f"fields[{i}].{k} is not numeric: {f[k]!r}")
        if "sig_figs" in f and f["sig_figs"] not in (None, ""):
            try:
                if int(f["sig_figs"]) < 1:
                    errors.append(f"fields[{i}].sig_figs must be >= 1")
            except (TypeError, ValueError):
                errors.append(f"fields[{i}].sig_figs is not an integer")
        if "missing_types" in f:
            if not isinstance(f["missing_types"], dict):
                errors.append(f"fields[{i}].missing_types must be an object")
            else:
                for k, v in f["missing_types"].items():
                    if v not in allowed_missing:
                        errors.append(f"fields[{i}].missing_types[{k!r}]={v!r} invalid")
        if "type" in f and str(f["type"]).lower() not in (
                "string", "number", "integer", "float", "date", "datetime", "date_time", "boolean"):
            errors.append(f"fields[{i}].type unsupported: {f['type']!r}")
        if "alias" in f and not isinstance(f["alias"], (list, str)):
            errors.append(f"fields[{i}].alias must be a list or string")
        known = {"name", "alias", "unit", "to_unit", "target_unit", "factor", "conversion_factor",
                 "qc_min", "qc_max", "min", "max", "valid_min", "valid_max", "nonnegative",
                 "sig_figs", "type", "parse_date", "date_formats", "source_timezone",
                 "to_timezone", "timezone", "missing_types", "description"}
        for k in f:
            if k not in known:
                warnings.append(f"fields[{i}] has unknown key {k!r}")
    for k in ("header_rows", "header_row", "skip_footer_rows"):
        if k in rules and rules[k] not in (None, ""):
            try:
                if int(rules[k]) < 0:
                    errors.append(f"{k} must be >= 0")
            except (TypeError, ValueError):
                errors.append(f"{k} is not an integer")
    if "skip_rows" in rules and not isinstance(rules["skip_rows"], (int, list)):
        errors.append("skip_rows must be an integer or list")
    if "dedup_keys" in rules and not isinstance(rules["dedup_keys"], list):
        errors.append("dedup_keys must be a list")
    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings,
            "field_count": len(fields)}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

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

    # --- raw snapshot + input manifest (bytes untouched) ---
    raw_bytes = open(args.data, "rb").read()
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    rs_name = "raw_snapshot" + (os.path.splitext(args.data)[1] or ".dat")
    shutil.copyfile(args.data, os.path.join(args.outdir, rs_name))
    rules_bytes = open(args.rules, "rb").read()
    manifest = {
        "input_file": os.path.basename(args.data),
        "input_bytes": len(raw_bytes),
        "input_sha256": raw_sha,
        "raw_snapshot": rs_name,
        "rules_file": os.path.basename(args.rules),
        "rules_sha256": hashlib.sha256(rules_bytes).hexdigest(),
        "script_version": VERSION,
        "seed": args.seed,
    }
    json.dump(manifest, open(os.path.join(args.outdir, "input_manifest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    rules = json.load(open(args.rules, encoding="utf-8"))
    rules_val = validate_rules(rules)
    json.dump(rules_val, open(os.path.join(args.outdir, "rules_validation.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    if not rules_val.get("valid"):
        log.error("rules validation failed: %s", rules_val.get("errors"))
        print(json.dumps({"status": "invalid_rules", "rules_validation": rules_val},
                         ensure_ascii=False, indent=2))
        return 1
    sentinels = dict(DEFAULT_SENTINELS)
    sentinels.update(rules.get("missing_types", {}))

    header, body, meta = read_table(args.data, rules)
    if meta.get("encoding") not in (None, "xlsx", "json"):
        enc_rep = encoding_report(raw_bytes, meta.get("encoding"))
        meta["encoding_scores"] = enc_rep.get("candidates")
        json.dump(enc_rep, open(os.path.join(args.outdir, "encoding_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    if not header:
        report = {"status": "empty_or_unreadable", "encoding": meta.get("encoding"),
                  "delimiter": meta.get("delimiter"), "rows": 0, "columns": 0,
                  "raw_snapshot": rs_name, "input_sha256": raw_sha}
        json.dump(report, open(os.path.join(args.outdir, "quality_report.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        log.info("empty_or_unreadable input=%s sha256=%s", args.data, raw_sha[:16])
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    field_idx = {}
    field_warnings = []
    for fspec in rules.get("fields", []):
        i = resolve_field(header, fspec)
        matches = [j for j in range(len(header)) if resolve_field([header[j]], fspec) == 0]
        if len(matches) > 1:
            field_warnings.append({
                "field": fspec.get("name"), "chosen": i,
                "matches": [{"column_index": j + 1, "header": header[j]} for j in matches],
                "warning": "ambiguous field match; verify chosen column against dictionary",
            })
            log.warning("ambiguous field match for %s: %s", fspec.get("name"), matches)
        if i is not None:
            field_idx[i] = fspec
    field_sentinels = {}
    for ci, fspec in field_idx.items():
        fs = dict(sentinels)
        fs.update(fspec.get("missing_types", {}) or {})
        field_sentinels[ci] = fs

    changes = []
    for hc in meta.get("header_changes", []):
        changes.append({"field": hc["before"], "row": 0, "kind": "mojibake_header",
                        "before": hc["before"], "after": hc["after"],
                        "rule": "utf8-as-latin1", "reason": "encoding fault (header)"})

    n_headers = len(header)
    # marker columns appended per row
    MISSING_COL = n_headers
    OUTLIER_COL = n_headers + 1

    # converted unit columns (appended after marker columns)
    conv_cols = []  # list of (source_col, new_col_index, factor, field_spec)
    date_cols = []  # list of (source_col, new_col_index, field_spec)
    unit_warnings = []
    out_header = list(header) + ["_missing_type", "_outlier_flag"]
    # all unit columns first, then all date columns (must match row.extend order)
    for ci, fspec in field_idx.items():
        factor = _to_float(fspec.get("factor", fspec.get("conversion_factor")))
        to_unit = fspec.get("to_unit", fspec.get("target_unit"))
        if factor is not None and to_unit and factor != 1.0:
            col_name = f"{header[ci]}_{to_unit}"
            if col_name not in out_header:
                out_header.append(col_name)
            conv_cols.append((ci, out_header.index(col_name), factor, fspec))
        warn = unit_factor_warning(fspec.get("unit"), to_unit, factor)
        if warn:
            unit_warnings.append({"field": header[ci], "warning": warn})
    for ci, fspec in field_idx.items():
        is_date = str(fspec.get("type", "")).lower() in ("date", "datetime", "date_time") or fspec.get("parse_date")
        if is_date:
            col_name = f"{header[ci]}_iso"
            if col_name not in out_header:
                out_header.append(col_name)
            date_cols.append((ci, out_header.index(col_name), fspec))

    outlier_by_field = {header[ci]: 0 for ci in field_idx}
    missing_by_field = {h: 0 for h in header}
    n_date_ok = 0
    n_date_bad = 0
    n_sig_rounded = 0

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

        # 2) missing classification (per cell; field-level sentinels override global)
        for ci in range(n_headers):
            mt = classify_missing(row[ci], field_sentinels.get(ci, sentinels))
            if mt:
                missing_by_field[header[ci]] += 1
                missing_parts.append(f"{header[ci]}:{mt}")

        # 3) outlier flagging (skip missing cells)
        for ci, fspec in field_idx.items():
            mt = classify_missing(row[ci], field_sentinels.get(ci, sentinels))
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
            mt = classify_missing(row[ci], field_sentinels.get(ci, sentinels))
            if mt:
                conv_values.append("")  # missing stays missing
                continue
            num = _parse_number(row[ci])
            if num is None:
                conv_values.append("")
                continue
            converted = num * factor
            unrounded = repr(round(converted, 12))
            sig = fspec.get("sig_figs")
            after_str = _format_sig(converted, int(sig)) if sig not in (None, "") else unrounded
            if sig not in (None, ""):
                n_sig_rounded += 1
            conv_values.append(after_str)
            entry = {"field": header[ci], "row": ri + 1, "kind": "unit_convert",
                     "before": row[ci], "after": after_str,
                     "value_unrounded": unrounded,
                     "rule": f"factor {factor} -> {fspec.get('to_unit', fspec.get('target_unit'))}",
                     "reason": "unit normalisation"}
            if sig not in (None, ""):
                entry["sig_figs"] = int(sig)
            changes.append(entry)
        row.extend(conv_values)

        # 4b) date/datetime normalisation (preserve raw; add _iso column)
        date_values = []
        for (ci, new_col, fspec) in date_cols:
            mt = classify_missing(row[ci], field_sentinels.get(ci, sentinels))
            if mt:
                date_values.append("")
                continue
            iso, err = _parse_date(row[ci], fspec)
            if iso is None and err is None:
                date_values.append("")
                continue
            date_values.append(iso or "")
            if iso:
                n_date_ok += 1
                changes.append({"field": header[ci], "row": ri + 1, "kind": "date_convert",
                                "before": row[ci], "after": iso,
                                "rule": "date_format/timezone", "reason": "date normalisation"})
            else:
                n_date_bad += 1
                changes.append({"field": header[ci], "row": ri + 1, "kind": "date_invalid",
                                "before": row[ci], "after": "",
                                "rule": "date_format/timezone", "reason": err or "invalid_date"})
        row.extend(date_values)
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
    n_moji = sum(1 for c in changes if str(c["kind"]).startswith("mojibake"))
    n_conv = sum(1 for c in changes if c["kind"] == "unit_convert")
    n_out_ch = sum(1 for c in changes if c["kind"] == "outlier")
    n_date_convert = sum(1 for c in changes if c["kind"] == "date_convert")
    n_date_invalid = sum(1 for c in changes if c["kind"] == "date_invalid")

    # 7b) consistency check: re-read written table and compare with the stats above
    consistency = verify_consistency(out_path, header, meta["rows"], sentinels,
                                     missing_by_field, outlier_by_field, dup_groups)
    json.dump(consistency, open(os.path.join(args.outdir, "consistency_check.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    if not consistency.get("consistent"):
        log.warning("consistency check FAILED: %s", consistency)

    # 7c) auxiliary distribution diagnostics (transparency only; never alters values)
    distribution = distribution_diagnostics(cleaned, header, field_idx, sentinels)

    # 8) quality report (generated from the table, consistent by construction)
    md = ["# 数据质量报告", "",
          f"- 输入：`{os.path.basename(args.data)}`（SHA-256 `{raw_sha}`）",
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
    if distribution:
        md += ["", "## 分布诊断（辅助，不改值）", "",
               "| 字段 | n(数值) | 最小 | 最大 | Q1 | Q3 | IQR | 3×IQR 外极值行 |", "|-|-|-|-|-|-|-|-|"]
        for fld, d in distribution.items():
            er = ", ".join(str(e["row"]) for e in d["extreme_rows"]) or "无"
            md.append(f"| {fld} | {d['n_numeric']} | {d['min']} | {d['max']} | {d['q1']} | {d['q3']} | {d['iqr']} | {er} |")
        md += ["", "注：分布诊断仅为辅助方法学记录，不修改任何数值，也不覆盖 QC 上下限的 `_outlier_flag`。"]
    md += ["", "## 动作与影响", "",
           f"- 编码/乱码修复：{n_moji} 处",
           f"- 单位转换：{n_conv} 处（按 sig_figs 舍入 {n_sig_rounded} 处，原值已保留）",
           f"- 日期标准化：{n_date_convert} 处（无法解析 {n_date_invalid} 处）",
           f"- 异常标记：{n_out_ch} 处（仅标记，未改值）"]
    if unit_warnings:
        md += ["", "## 规则告警（未改值）", ""]
        for w in unit_warnings:
            md.append(f"- `{w['field']}`：{w['warning']}")
    if field_warnings:
        md += ["", "## 字段匹配告警（需人工核对）", ""]
        for w in field_warnings:
            cols = ", ".join(f"{m['column_index']}:{m['header']}" for m in w["matches"])
            md.append(f"- `{w['field']}` 匹配到多列（{cols}），脚本选用第 {w['chosen'] + 1} 列；请对照数据字典确认。")
    md += [
           "", "## 一致性声明", "",
           ("经 `consistency_check.json` 重读清洗表逐项断言：本报告所有数字与 `cleaned_table.csv` 一致（已通过）。"
            if consistency.get("consistent") else
            "警告：一致性自检未通过，请查看 `consistency_check.json`；本报告数字与结果表不一致，需修正后再交付。")]
    open(os.path.join(args.outdir, "quality_report.md"), "w", encoding="utf-8").write("\n".join(md))

    json.dump(changes, open(os.path.join(args.outdir, "change_log.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    json.dump({"rules": rules, "missing_sentinels": sentinels,
               "field_index": {header[k]: v for k, v in field_idx.items()}},
              open(os.path.join(args.outdir, "rules_used.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    summary = {"status": "ok" if consistency.get("consistent") else "partial", "encoding": meta.get("encoding"),
               "delimiter": meta.get("delimiter"),
               "rows": meta.get("rows"), "columns": len(header), "changes": n_changes,
               "missing_total": n_missing_total, "outliers": n_outlier_total,
               "duplicate_groups": len(dup_groups), "duplicate_rows": n_dup_rows,
               "consistent": bool(consistency.get("consistent")),
               "raw_snapshot": rs_name,
               "field_stats": field_stats,
               "duplicate_group_details": dup_groups,
               "distribution_check": distribution,
               "date_converted": n_date_convert, "date_invalid": n_date_invalid,
               "rounded_with_sig_figs": n_sig_rounded,
               "unit_warnings": unit_warnings,
               "field_warnings": field_warnings,
               "encoding_scores": meta.get("encoding_scores"),
               "rules_valid": True,
               "headers": header,
               "cleaned_table": "cleaned_table.csv", "quality_report": "quality_report.md",
               "change_log": "change_log.json", "consistency_check": "consistency_check.json"}
    json.dump(summary, open(os.path.join(args.outdir, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    log.info("input=%s sha256=%s rows=%s cols=%s changes=%s missing=%s outliers=%s dup_groups=%s consistent=%s version=%s seed=%s elapsed=%.2fs",
             args.data, raw_sha[:16], meta.get("rows"), len(header), n_changes, n_missing_total,
             n_outlier_total, len(dup_groups), consistency.get("consistent"), VERSION, args.seed,
             (datetime.now(timezone.utc) - t0).total_seconds())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
