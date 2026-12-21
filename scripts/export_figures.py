#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export publication-style figures from cleaned tabular data.

Usage:
    python scripts/export_figures.py --spec figure_spec.json \
        --workdir /app/work/cleaned --outdir /app/work/figures

The spec JSON is {"figures": [ {...}, ... ]}. Figure fields:
  id, kind (bar|barh|line|scatter|box|hist), x, y, hue, error, agg,
  title, xlabel, ylabel, caption, source_note, panel_label,
  width_mm (89 single / 183 double column), height_mm, dpi (300/600),
  formats (["png","pdf","svg"]), palette, sort, log_y, filename
No statistical imputation is performed. If a bar/line has duplicate x values,
`agg` (mean/median/sum/count) must be specified explicitly; descriptive
aggregation is recorded in the source-data CSV and manifest.

Requires matplotlib for rendering (optional dependency). If unavailable, the
script writes a manifest with status=blocked_missing_dependency and exits 2.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import struct
import sys
from datetime import datetime, timezone

VERSION = "1.1.0"
OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00",
             "#56B4E9", "#F0E442", "#000000"]
SUPPORTED = ("bar", "barh", "line", "scatter", "box", "hist")


def read_csv(path: str):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows, (rows[0].keys() if rows else [])


def _num(v):
    if v is None:
        return None
    t = str(v).strip().replace(",", "")
    if t == "":
        return None
    try:
        return float(t)
    except ValueError:
        return None


def _is_missing(row, col):
    mt = str(row.get("_missing_type", ""))
    if mt:
        for part in mt.split(";"):
            if part.strip().startswith(col + ":"):
                return True
    val = row.get(col)
    if val is None:
        return True
    t = str(val).strip()
    if t == "":
        return True
    return t.lower() in ("na", "n/a", "n.a.", "null", "nan", "nd", "-999", "-9999", "<lod", "<loq")


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _median(xs):
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return None
    m = n // 2
    return s[m] if n % 2 else (s[m - 1] + s[m]) / 2.0


def _sd(xs):
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _agg(vals, mode):
    if mode == "mean":
        return _mean(vals), _sd(vals) / math.sqrt(len(vals)) if len(vals) > 1 else None
    if mode == "median":
        return _median(vals), None
    if mode == "sum":
        return sum(vals), None
    if mode == "count":
        return float(len(vals)), None
    raise ValueError(f"unsupported agg: {mode}")


def _png_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return w, h
    except OSError:
        pass
    return None, None


def _prepare_xy(rows, fig):
    kind = fig.get("kind", "bar")
    xcol, ycol = fig.get("x"), fig.get("y")
    huecol = fig.get("hue")
    if not ycol:
        raise ValueError(f"figure {fig.get('id')}: missing required 'y'")
    if kind != "hist" and not xcol:
        raise ValueError(f"figure {fig.get('id')}: missing required 'x'")
    pts = []
    for r in rows:
        if kind == "hist":
            if _is_missing(r, ycol):
                continue
            val = _num(r.get(ycol))
            if val is None:
                continue
            pts.append({"x": None, "y": val, "hue": r.get(huecol) if huecol else None, "row": r})
        else:
            if _is_missing(r, xcol) or _is_missing(r, ycol):
                continue
            yv = _num(r.get(ycol))
            if yv is None:
                continue
            xv = r.get(xcol)
            pts.append({"x": xv, "y": yv, "hue": r.get(huecol) if huecol else None, "row": r})
    if not pts:
        raise ValueError(f"figure {fig.get('id')}: no plottable rows after excluding missing values")
    return pts


def _plot_one(fig, rows, outdir, default_dpi, plt, np):
    kind = fig.get("kind", "bar")
    if kind not in SUPPORTED:
        raise ValueError(f"unsupported kind {kind}; choose from {SUPPORTED}")
    fid = str(fig.get("id") or "fig1")
    fmt_list = [f.lower() for f in (fig.get("formats") or ["png", "pdf", "svg"])]
    for required_fmt in ("png",):
        if required_fmt not in fmt_list:
            fmt_list.insert(0, required_fmt)
    width_mm = float(fig.get("width_mm", 89.0))
    height_mm = float(fig.get("height_mm", max(45.0, width_mm * 0.68)))
    dpi = int(fig.get("dpi", default_dpi))
    if dpi < 300:
        raise ValueError(f"figure {fid}: dpi={dpi} below 300 (journal minimum)")
    palette = fig.get("palette") or "okabe_ito"
    colors = OKABE_ITO if palette == "okabe_ito" else fig.get("colors") or OKABE_ITO

    pts = _prepare_xy(rows, fig)
    xcol, ycol, huecol = fig.get("x"), fig.get("y"), fig.get("hue")
    agg = fig.get("agg")
    error_spec = fig.get("error")
    if kind in ("bar", "barh", "line") and agg:
        if agg not in ("mean", "median", "sum", "count"):
            raise ValueError(f"figure {fid}: unsupported agg {agg}")
        if error_spec not in (None, "", "none", "sd", "sem"):
            raise ValueError(f"figure {fid}: unsupported error {error_spec}")
    elif error_spec not in (None, "", "none", "sd", "sem") and not isinstance(error_spec, str):
        raise ValueError(f"figure {fid}: unsupported error spec")

    font_warnings = []
    try:
        from matplotlib import font_manager
        avail = {f.name for f in font_manager.fontManager.ttflist}
        cjk = ["Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", "SimHei",
               "WenQuanYi Zen Hei", "PingFang SC"]
        font_list = ["Arial", "DejaVu Sans", "Liberation Sans"] + cjk
        cjk_text = " ".join(str(x or "") for x in (fig.get("title"), fig.get("xlabel"),
                                                   fig.get("ylabel"), fig.get("caption"),
                                                   fig.get("source_note")))
        needs_cjk = bool(re.search(r"[\u4e00-\u9fff]", cjk_text))
        cjk_avail = [f for f in cjk if f in avail]
        if needs_cjk and not cjk_avail:
            font_warnings.append("CJK text present but no CJK font found; glyphs may be missing")
    except Exception:
        font_list = ["Arial", "DejaVu Sans", "Liberation Sans"]
        cjk_avail = []
        needs_cjk = False
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": font_list,
        "font.size": 8,
        "axes.titlesize": 9,
        "axes.labelsize": 8,
        "xtick.labelsize": 7,
        "ytick.labelsize": 7,
        "legend.fontsize": 7,
        "axes.linewidth": 0.8,
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "xtick.direction": "out",
        "ytick.direction": "out",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.dpi": dpi,
        "savefig.dpi": dpi,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
    })
    fig_obj, ax = plt.subplots(figsize=(width_mm / 25.4, height_mm / 25.4))
    source_rows = []
    title = fig.get("title") or ""
    xlabel = fig.get("xlabel") or (xcol or "")
    ylabel = fig.get("ylabel") or ycol
    caption = fig.get("caption") or ""
    if not ylabel:
        raise ValueError(f"figure {fid}: ylabel is required (include units)")
    if not caption:
        raise ValueError(f"figure {fid}: caption is required for reproducibility")

    if kind == "hist":
        vals = [p["y"] for p in pts]
        bins = int(fig.get("bins", 10))
        ax.hist(vals, bins=bins, color=colors[0], edgecolor="white", linewidth=0.6)
        source_rows = [{"bin_index": i, "value": v} for i, v in enumerate(vals)]
    elif kind == "box":
        groups = {}
        for p in pts:
            groups.setdefault(str(p["x"]), []).append(p["y"])
        labels = sorted(groups.keys())
        data = [groups[k] for k in labels]
        bp = ax.boxplot(data, labels=labels, patch_artist=True, widths=0.55,
                        medianprops={"color": "black", "linewidth": 1.0},
                        flierprops={"markersize": 3, "markeredgewidth": 0.6})
        for i, patch in enumerate(bp["boxes"]):
            patch.set_facecolor(colors[i % len(colors)])
            patch.set_alpha(0.75)
            patch.set_edgecolor("black")
            patch.set_linewidth(0.7)
        for lbl, vals in groups.items():
            for v in vals:
                source_rows.append({"x": lbl, "y": v})
    elif kind == "scatter":
        groups = {}
        for p in pts:
            groups.setdefault(str(p["hue"]) if huecol else "", []).append(p)
        for i, (g, gp) in enumerate(groups.items()):
            xs = [_num(p["x"]) if _num(p["x"]) is not None else p["x"] for p in gp]
            ys = [p["y"] for p in gp]
            ax.scatter(xs, ys, s=18, color=colors[i % len(colors)], label=g or None,
                       edgecolors="white", linewidths=0.3, alpha=0.9)
            for p in gp:
                source_rows.append({"x": p["x"], "y": p["y"], "hue": p["hue"]})
        if huecol and len(groups) > 1:
            ax.legend(frameon=False, loc="best")
    else:  # bar, barh, line
        groups = {}
        for p in pts:
            groups.setdefault(str(p["x"]), []).append(p["y"])
        labels = sorted(groups.keys(), key=lambda s: (_num(s) is None, _num(s) if _num(s) is not None else s))
        if fig.get("sort") == "value":
            labels = sorted(labels, key=lambda k: _mean(groups[k]))
        if len(groups) > 1 and any(len(v) > 1 for v in groups.values()) and not agg:
            raise ValueError(f"figure {fid}: duplicate x values found; specify agg explicitly")
        vals, errs = [], []
        for lbl in labels:
            gv = groups[lbl]
            if agg:
                val, sem = _agg(gv, agg)
                if error_spec == "sd":
                    err = _sd(gv)
                elif error_spec == "sem":
                    err = sem
                else:
                    err = None
            else:
                val, err = gv[0], None
            vals.append(val)
            errs.append(err)
            source_rows.append({"x": lbl, "y": val, "n": len(gv),
                                "error": err if err is not None else "",
                                "agg": agg or "none"})
        xs = list(range(len(labels)))
        err_arr = errs if any(e is not None for e in errs) else None
        if kind == "bar":
            ax.bar(xs, vals, yerr=err_arr, color=colors[:len(xs)] or colors,
                   edgecolor="black", linewidth=0.5, capsize=2,
                   error_kw={"elinewidth": 0.7, "capsize": 2})
            ax.set_xticks(xs)
            ax.set_xticklabels(labels, rotation=fig.get("xtick_rotation", 0),
                               ha="right" if fig.get("xtick_rotation") else "center")
        elif kind == "barh":
            ys = list(range(len(labels)))
            ax.barh(ys, vals, xerr=err_arr, color=colors[:len(ys)] or colors,
                    edgecolor="black", linewidth=0.5, capsize=2,
                    error_kw={"elinewidth": 0.7, "capsize": 2})
            ax.set_yticks(ys)
            ax.set_yticklabels(labels)
        else:
            ax.plot(xs, vals, marker="o", markersize=3, linewidth=1.2,
                    color=colors[0], markerfacecolor="white", markeredgewidth=1.0)
            if err_arr:
                ax.errorbar(xs, vals, yerr=err_arr, fmt="none", ecolor="black",
                            elinewidth=0.7, capsize=2)
            ax.set_xticks(xs)
            ax.set_xticklabels(labels, rotation=fig.get("xtick_rotation", 0),
                               ha="right" if fig.get("xtick_rotation") else "center")
    if fig.get("log_y"):
        ax.set_yscale("log")
    if fig.get("ylim"):
        ax.set_ylim(fig["ylim"])
    if fig.get("xlim"):
        ax.set_xlim(fig["xlim"])
    if fig.get("grid"):
        ax.grid(axis="y", color="#DDDDDD", linewidth=0.5, alpha=0.8)
        ax.set_axisbelow(True)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if title:
        ax.set_title(title, loc="left", fontweight="bold")
    if fig.get("panel_label"):
        ax.text(-0.12, 1.06, str(fig["panel_label"]), transform=ax.transAxes,
                fontsize=10, fontweight="bold", va="bottom", ha="left")
    fig_obj.tight_layout(pad=0.3)

    base = fig.get("filename") or fid
    files = []
    for fmt in fmt_list:
        path = os.path.join(outdir, f"{base}.{fmt}")
        metadata = {"Title": title or fid, "Author": "weekly-skill",
                    "Subject": caption, "Creator": f"weekly-skill export_figures {VERSION}"}
        if fmt == "png":
            fig_obj.savefig(path, format="png", dpi=dpi, bbox_inches="tight",
                            pad_inches=0.02, metadata=metadata)
        elif fmt == "pdf":
            fig_obj.savefig(path, format="pdf", bbox_inches="tight",
                            pad_inches=0.02, metadata=metadata)
        elif fmt == "svg":
            fig_obj.savefig(path, format="svg", bbox_inches="tight", pad_inches=0.02,
                            metadata={"Title": title or fid, "Description": caption})
        else:
            raise ValueError(f"figure {fid}: unsupported format {fmt}")
        sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
        rec = {"path": f"{base}.{fmt}", "format": fmt,
               "bytes": os.path.getsize(path), "sha256": sha}
        if fmt == "png":
            w, h = _png_size(path)
            rec.update({"width_px": w, "height_px": h, "dpi": dpi})
        files.append(rec)
    plt.close(fig_obj)

    src_dir = os.path.join(outdir, "sources")
    os.makedirs(src_dir, exist_ok=True)
    src_name = f"{fid}_data.csv"
    src_path = os.path.join(src_dir, src_name)
    if source_rows:
        keys = []
        for r in source_rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        with open(src_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(source_rows)
        src_sha = hashlib.sha256(open(src_path, "rb").read()).hexdigest()
        src_info = {"path": f"sources/{src_name}", "rows": len(source_rows), "sha256": src_sha}
    else:
        src_info = None

    return {
        "id": fid, "kind": kind, "title": title, "caption": caption,
        "source_note": fig.get("source_note", ""),
        "data_file": fig.get("data", ""),
        "data_sha256": fig.get("_data_sha256"),
        "font_warnings": font_warnings,
        "font_family": plt.rcParams.get("font.sans-serif", []),
        "matplotlib_version": plt.matplotlib.__version__,
        "columns": {"x": xcol, "y": ycol, "hue": huecol, "error": error_spec},
        "agg": agg or "none", "n_plotted_rows": len(pts),
        "width_mm": width_mm, "height_mm": height_mm, "dpi": dpi,
        "formats": fmt_list, "panel_label": fig.get("panel_label"),
        "files": files, "source_data": src_info,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Export publication-style scientific figures")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--workdir", default=".", help="directory containing data files (default: spec dir)")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    spec = json.load(open(args.spec, encoding="utf-8"))
    figures = spec.get("figures", [])
    spec_dir = os.path.dirname(os.path.abspath(args.spec))
    workdir = os.path.abspath(args.workdir)
    manifest = {"version": VERSION, "generated_at": datetime.now(timezone.utc).isoformat(),
                "spec": os.path.abspath(args.spec), "status": "ok", "figures": [], "errors": [],
                "warnings": []}
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except Exception as exc:  # noqa: BLE001
        manifest["status"] = "blocked_missing_dependency"
        manifest["errors"].append(f"matplotlib unavailable: {exc}")
        json.dump(manifest, open(os.path.join(args.outdir, "figure_manifest.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 2

    cache = {}
    for fig in figures:
        try:
            data_rel = fig.get("data") or "cleaned_table.csv"
            candidates = [os.path.join(workdir, data_rel), os.path.join(spec_dir, data_rel), data_rel]
            data_path = next((p for p in candidates if os.path.exists(p)), None)
            if not data_path:
                raise FileNotFoundError(f"data file not found: {data_rel}")
            if data_path not in cache:
                cache[data_path] = read_csv(data_path)
            rows, cols = cache[data_path]
            missing_cols = [c for c in (fig.get("x"), fig.get("y"), fig.get("hue"), fig.get("error"))
                            if c and c not in cols]
            if missing_cols:
                raise ValueError(f"columns not found: {missing_cols}")
            fig = dict(fig)
            fig["_data_path"] = data_path
            fig["_data_sha256"] = hashlib.sha256(open(data_path, "rb").read()).hexdigest()
            rec = _plot_one(fig, rows, args.outdir, args.dpi, plt, np)
            rec["data_file"] = data_rel
            manifest["figures"].append(rec)
        except Exception as exc:  # noqa: BLE001
            manifest["errors"].append(f"{fig.get('id', '?')}: {exc}")
    if manifest["errors"]:
        manifest["status"] = "partial" if manifest["figures"] else "failed"
    json.dump(manifest, open(os.path.join(args.outdir, "figure_manifest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    # keep the spec used for reproducibility
    try:
        json.dump(spec, open(os.path.join(args.outdir, "figure_spec_used.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    except OSError:
        pass
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0 if manifest["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
