#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate exported figure files without third-party libraries.

Usage:
    python scripts/check_figure_files.py --figures-dir /app/work/figures \
        [--out /app/work/figures/figure_check.json] [--min-dpi 300] \
        [--require-formats png,pdf,svg]

Checks per figure: manifest completeness (caption, ylabel/columns, source data),
file existence/non-empty, format signatures (PNG/JPEG/PDF/SVG), PNG/JPEG pixel
dimensions, PNG DPI from pHYs, PDF header/EOF, SVG root/dimensions, SHA-256
checksum match, and source-data CSV existence. Writes figure_check.json and
exits nonzero if any error is found.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import sys

VERSION = "1.0.0"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_png(path):
    info = {}
    with open(path, "rb") as f:
        head = f.read(8)
        if head != b"\x89PNG\r\n\x1a\n":
            return None, "bad PNG signature"
        w = h = None
        dpi = None
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            length, ctype = struct.unpack(">I4s", hdr)
            data = f.read(length)
            f.read(4)  # CRC
            if ctype == b"IHDR" and len(data) >= 8:
                w, h = struct.unpack(">II", data[:8])
            elif ctype == b"pHYs" and len(data) >= 9:
                ppux, ppuy, unit = struct.unpack(">IIB", data[:9])
                if unit == 1 and ppux and ppuy:
                    dpi = round((ppux + ppuy) / 2.0 * 0.0254, 2)
            elif ctype == b"IEND":
                break
    info.update({"width_px": w, "height_px": h, "dpi": dpi})
    return info, None


def inspect_jpeg(path):
    data = open(path, "rb").read()
    if not data.startswith(b"\xff\xd8"):
        return None, "bad JPEG signature"
    info = {"width_px": None, "height_px": None, "dpi": None}
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9):
            i += 2
            continue
        seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            info["width_px"], info["height_px"] = w, h
        if marker == 0xE0 and data[i + 4:i + 9] == b"JFIF\x00":
            units = data[i + 11]
            xd, yd = struct.unpack(">HH", data[i + 12:i + 16])
            if units == 1 and xd and yd:
                info["dpi"] = round((xd + yd) / 2.0, 2)
        i += 2 + seglen
    return info, None


def inspect_pdf(path):
    data = open(path, "rb").read()
    if not data.startswith(b"%PDF-"):
        return None, "bad PDF header"
    if b"%%EOF" not in data[-2048:]:
        return None, "PDF missing %%EOF marker"
    m = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*\]", data)
    info = {"pages_marker": data.count(b"/Type /Page"),
            "embedded_fonts": data.count(b"/FontFile"),
            "image_objects": data.count(b"/Subtype /Image")}
    if m:
        x0, y0, x1, y1 = map(float, m.groups())
        info["width_pt"] = x1 - x0
        info["height_pt"] = y1 - y0
        info["width_mm"] = round((x1 - x0) * 25.4 / 72.0, 2)
        info["height_mm"] = round((y1 - y0) * 25.4 / 72.0, 2)
    return info, None


def _svg_len_mm(val):
    if not val:
        return None
    m = re.match(r"\s*([\d.]+)\s*(mm|cm|in|pt|px)?", str(val))
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2) or "px"
    factor = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0, "px": 25.4 / 96.0}[unit]
    return round(num * factor, 2)


def inspect_svg(path):
    text = open(path, encoding="utf-8", errors="replace").read(262144)
    if "<svg" not in text:
        return None, "SVG root element missing"
    tag = re.search(r"<svg[^>]*>", text, re.S | re.I)
    t = tag.group(0) if tag else ""
    w = re.search(r'\bwidth="([^"]+)"', t)
    h = re.search(r'\bheight="([^"]+)"', t)
    vb = re.search(r'\bviewBox="([^"]+)"', t)
    info = {"width_mm": _svg_len_mm(w.group(1)) if w else None,
            "height_mm": _svg_len_mm(h.group(1)) if h else None,
            "has_viewBox": bool(vb),
            "external_refs": bool(re.search(r'(?:href|xlink:href)\s*=\s*["\']https?://', text, re.I)),
            "has_script": bool(re.search(r"<script\b", text, re.I))}
    return info, None


def check(figures_dir: str, min_dpi: float = 300, require_formats=None) -> dict:
    manifest_path = os.path.join(figures_dir, "figure_manifest.json")
    report = {"version": VERSION, "figures_dir": os.path.abspath(figures_dir),
              "manifest": manifest_path, "status": "ok", "errors": [], "warnings": [],
              "figures": []}
    try:
        manifest = json.load(open(manifest_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        report["status"] = "failed"
        report["errors"].append(f"cannot read figure_manifest.json: {e}")
        return report
    if manifest.get("status") not in (None, "ok"):
        report["errors"].append(f"manifest status is {manifest.get('status')!r}")
    figs = manifest.get("figures", [])
    if not figs:
        report["warnings"].append("figure_manifest has no figures")
    for fig in figs:
        fid = fig.get("id", "?")
        fr = {"id": fid, "ok": True, "files": [], "issues": []}
        if not fig.get("caption"):
            fr["issues"].append("missing caption")
        if not fig.get("columns", {}).get("y"):
            fr["issues"].append("missing y column declaration")
        for fw in fig.get("font_warnings", []) or []:
            report["warnings"].append(f"figure {fid}: {fw}")
        if not fig.get("source_data"):
            fr["issues"].append("missing source_data (plotted values not traceable)")
        else:
            sp = os.path.join(figures_dir, fig["source_data"].get("path", ""))
            if not os.path.exists(sp):
                fr["issues"].append(f"source data file missing: {fig['source_data'].get('path')}")
            elif os.path.getsize(sp) == 0:
                fr["issues"].append("source data file is empty")
            elif fig["source_data"].get("sha256") and _sha256(sp) != fig["source_data"]["sha256"]:
                fr["issues"].append("source data sha256 differs from manifest")
        formats = fig.get("formats") or []
        if require_formats:
            for rf in require_formats:
                if rf not in formats:
                    fr["issues"].append(f"required format not declared in manifest: {rf}")
        files = fig.get("files", [])
        seen_fmt = set()
        for frec in files:
            rel = frec.get("path", "")
            full = os.path.join(figures_dir, rel)
            fmt = (frec.get("format") or os.path.splitext(rel)[1].lstrip(".")).lower()
            seen_fmt.add(fmt)
            item = {"path": rel, "format": fmt, "ok": True, "issues": []}
            if not os.path.exists(full):
                item["ok"] = False
                item["issues"].append("file missing")
            elif os.path.getsize(full) == 0:
                item["ok"] = False
                item["issues"].append("file empty")
            else:
                size = os.path.getsize(full)
                item["bytes"] = size
                if frec.get("bytes") and int(frec["bytes"]) != size:
                    item["issues"].append("size differs from manifest")
                if frec.get("sha256") and _sha256(full) != frec["sha256"]:
                    item["ok"] = False
                    item["issues"].append("sha256 differs from manifest")
                info = None
                err = None
                if fmt == "png":
                    info, err = inspect_png(full)
                elif fmt in ("jpg", "jpeg"):
                    info, err = inspect_jpeg(full)
                elif fmt == "pdf":
                    info, err = inspect_pdf(full)
                elif fmt == "svg":
                    info, err = inspect_svg(full)
                else:
                    item["issues"].append(f"unsupported/unknown format: {fmt}")
                if err:
                    item["ok"] = False
                    item["issues"].append(err)
                elif info is not None:
                    item["metadata"] = info
                    if fmt == "png":
                        if info.get("dpi") is None:
                            item["issues"].append("PNG DPI metadata missing (pHYs)")
                        elif info["dpi"] < min_dpi:
                            item["issues"].append(f"PNG DPI {info['dpi']} < {min_dpi}")
                        if not info.get("width_px") or not info.get("height_px"):
                            item["issues"].append("PNG dimensions missing")
                        elif info.get("dpi"):
                            mm_w = info["width_px"] / info["dpi"] * 25.4
                            mm_h = info["height_px"] / info["dpi"] * 25.4
                            item["physical_mm"] = {"width": round(mm_w, 2), "height": round(mm_h, 2)}
                            declared_w = fig.get("width_mm")
                            if declared_w:
                                dev = abs(mm_w - float(declared_w)) / float(declared_w)
                                if dev > 0.20:
                                    item["issues"].append(
                                        f"PNG physical width {mm_w:.1f}mm deviates >20% from declared {declared_w}mm")
                                elif dev > 0.05:
                                    report["warnings"].append(
                                        f"figure {fid} png width {mm_w:.1f}mm differs from declared {declared_w}mm (tight bbox)")
                    elif fmt == "jpeg":
                        if info.get("dpi") is None:
                            item["issues"].append("JPEG DPI metadata missing")
                        elif info["dpi"] < min_dpi:
                            item["issues"].append(f"JPEG DPI {info['dpi']} < {min_dpi}")
                    elif fmt == "pdf":
                        if not info.get("width_mm"):
                            item["issues"].append("PDF MediaBox not found")
                        if not info.get("embedded_fonts"):
                            report["warnings"].append(
                                f"figure {fid} PDF has no embedded font (FontFile marker absent)")
                        if info.get("image_objects"):
                            report["warnings"].append(
                                f"figure {fid} PDF contains {info['image_objects']} raster image object(s)")
                    elif fmt == "svg":
                        if not info.get("has_viewBox"):
                            item["issues"].append("SVG viewBox missing")
                        if info.get("external_refs"):
                            item["issues"].append("SVG contains external http(s) references")
                        if info.get("has_script"):
                            item["issues"].append("SVG contains script elements")
            if not item["ok"]:
                fr["ok"] = False
                fr["issues"].extend([f"{rel}: {i}" for i in item["issues"]])
            fr["files"].append(item)
        missing_fmts = [f for f in formats if f not in seen_fmt]
        if missing_fmts:
            fr["ok"] = False
            fr["issues"].append("missing declared formats: " + ", ".join(missing_fmts))
        if not files:
            fr["ok"] = False
            fr["issues"].append("no exported files listed in manifest")
        if not fr["ok"]:
            report["errors"].append(f"figure {fid}: " + "; ".join(fr["issues"]))
        report["figures"].append(fr)
    normal_formats = {"png", "pdf", "svg"}
    if require_formats:
        report["required_formats"] = list(require_formats)
    else:
        report["required_formats"] = sorted(normal_formats)
    report["min_dpi"] = min_dpi
    report["status"] = "ok" if not report["errors"] else "failed"
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate exported figure files")
    ap.add_argument("--figures-dir", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--min-dpi", type=float, default=300)
    ap.add_argument("--require-formats", default=None,
                    help="comma-separated formats required for every figure, e.g. png,pdf,svg")
    args = ap.parse_args()
    req = [x.strip().lower() for x in args.require_formats.split(",") if x.strip()] if args.require_formats else None
    report = check(args.figures_dir, args.min_dpi, req)
    out = args.out or os.path.join(args.figures_dir, "figure_check.json")
    json.dump(report, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
