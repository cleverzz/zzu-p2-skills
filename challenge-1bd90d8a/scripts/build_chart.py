#!/usr/bin/env python3
"""Render chart from workdir/chart_spec.json + source data.

Outputs in --outdir:
  chart.svg   vector, real text (svg.fonttype='none'), grouped per series/panel
  chart.png   raster preview at preset dpi/width
  mapping.json  every glyph's source (file, column, row, value) + figure geometry

The mapping is the audit trail: validator recomputes geometry from raw data
and compares against what was actually drawn.
"""
import argparse, json, os, sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

FONT_FALLBACK = ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "PingFang SC", "DejaVu Sans"]

def pick_font(report):
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in FONT_FALLBACK:
        if name in available:
            report.append({"check": "font", "requested": FONT_FALLBACK, "used": name, "fallback": name != FONT_FALLBACK[0]})
            return name
    report.append({"check": "font", "requested": FONT_FALLBACK, "used": "DejaVu Sans", "fallback": True,
                   "warning": "no CJK font found; CJK labels may render as boxes"})
    return "DejaVu Sans"

def load_df(path):
    import pandas as pd
    low = path.lower()
    if low.endswith(".csv"):
        return pd.read_csv(path)
    if low.endswith(".tsv"):
        return pd.read_csv(path, sep="\t")
    if low.endswith(".json"):
        return pd.read_json(path)
    if low.endswith(".xlsx"):
        return pd.read_excel(path)
    raise ValueError(f"unsupported data file: {path}")

def apply_style(preset):
    plt.rcParams.update({
        "svg.fonttype": "none",           # keep real <text> in SVG (editable)
        "font.size": preset.get("font_size_pt", 9),
        "axes.linewidth": preset.get("axes_linewidth", 0.8),
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.labelsize": preset.get("font_size_pt", 9) - 1,
        "ytick.labelsize": preset.get("font_size_pt", 9) - 1,
        "legend.frameon": False,
        "figure.dpi": 100, "savefig.dpi": preset.get("dpi", 300),
        "savefig.bbox": "tight",
    })

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--outdir", required=True)
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--styles", default=os.path.join(os.path.dirname(__file__), "..", "resources", "chart_styles.json"))
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    spec = json.load(open(os.path.join(a.workdir, "chart_spec.json"), encoding="utf-8"))
    styles = json.load(open(a.styles, encoding="utf-8"))
    preset = styles.get(spec.get("style_preset", "single_column_300dpi"), {})
    report = []
    apply_style(preset)
    plt.rcParams["font.family"] = pick_font(report)

    if spec.get("error") or not spec.get("data_file"):
        json.dump({"error": spec.get("error", "no data_file"), "report": report},
                  open(os.path.join(a.outdir, "mapping.json"), "w", encoding="utf-8"), indent=2)
        print("no plottable spec; wrote mapping.json with error")
        return

    df = load_df(os.path.join(a.materials, spec["data_file"]))
    mapping = {"data_file": spec["data_file"], "chart_type": spec["chart_type"],
               "elements": [], "report": report}
    width_in = preset.get("width_mm", 85) / 25.4
    fig, ax = plt.subplots(figsize=(width_in, width_in * 0.75))
    ctype = spec["chart_type"]
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    ycols = spec.get("series_columns")  # wide format

    if ctype == "line" and ycols and xcol:
        for yc in ycols:
            g = df.sort_values(xcol)
            ax.plot(g[xcol], g[yc], marker="o", label=str(yc))
            for ridx, v in zip(g.index, g[yc]):
                mapping["elements"].append({"kind": "point", "series": str(yc),
                                            "source": {"column": yc, "row": int(ridx),
                                                       "value": float(v) if v == v else None}})
        ax.legend()
    elif ctype == "bar" and ycols and xcol:
        xs = list(df[xcol])
        n = len(ycols); w = 0.8 / n
        for si, yc in enumerate(ycols):
            vals = [float(v) if v == v else None for v in df[yc]]
            drawn = [v if v is not None else 0 for v in vals]
            pos = [i + (si - (n - 1) / 2) * w for i in range(len(xs))]
            bars = ax.bar(pos, drawn, width=w, label=str(yc))
            for rect, v, r in zip(bars, vals, df.index):
                mapping["elements"].append({"kind": "bar", "series": str(yc),
                                            "source": {"column": yc, "row": int(r), "value": v},
                                            "skipped_null": v is None})
        ax.set_xticks(range(len(xs)))
        ax.set_xticklabels([str(x) for x in xs],
                           rotation=0 if max(len(str(x)) for x in xs) < 8 else 30,
                           ha="right" if max(len(str(x)) for x in xs) >= 8 else "center")
        ax.legend()
    elif ctype == "bar" and xcol and ycol:
        groups = df.groupby([xcol] + ([scol] if scol else []), dropna=False)
        # simple grouped bar
        import numpy as np
        xs = list(df[xcol].dropna().unique())
        series_vals = list(df[scol].dropna().unique()) if scol else ["value"]
        n = len(series_vals); w = 0.8 / n
        for si, sv in enumerate(series_vals):
            heights, rows_used = [], []
            for xi, xv in enumerate(xs):
                sel = df[(df[xcol] == xv) & (df[scol] == sv)] if scol else df[df[xcol] == xv]
                v = sel[ycol].iloc[0] if len(sel) and sel[ycol].notna().iloc[0] else None
                heights.append(v); rows_used.append(int(sel.index[0]) if len(sel) else None)
            pos = [i + (si - (n - 1) / 2) * w for i in range(len(xs))]
            drawn = [h if h is not None else 0 for h in heights]
            bars = ax.bar(pos, drawn, width=w, label=str(sv))
            for rect, h, r in zip(bars, heights, rows_used):
                mapping["elements"].append({
                    "kind": "bar", "series": str(sv),
                    "source": {"column": ycol, "row": r, "value": h},
                    "figure_y": float(rect.get_height()) if h is not None else None,
                    "skipped_null": h is None})
        ax.set_xticks(range(len(xs))); ax.set_xticklabels([str(x) for x in xs], rotation=0 if max(map(len, map(str, xs))) < 8 else 30, ha="right" if max(map(len, map(str, xs))) >= 8 else "center")
        ax.legend(title=scol)
    elif ctype == "line" and xcol and ycol:
        if scol:
            for sv, g in df.groupby(scol):
                g = g.sort_values(xcol)
                line, = ax.plot(g[xcol], g[ycol], marker="o", label=str(sv))
                for ridx, v in zip(g.index, g[ycol]):
                    mapping["elements"].append({"kind": "point", "series": str(sv),
                                                "source": {"column": ycol, "row": int(ridx), "value": float(v) if v == v else None}})
            ax.legend(title=scol)
        else:
            g = df.sort_values(xcol)
            ax.plot(g[xcol], g[ycol], marker="o")
            for ridx, v in zip(g.index, g[ycol]):
                mapping["elements"].append({"kind": "point", "series": None,
                                            "source": {"column": ycol, "row": int(ridx), "value": float(v) if v == v else None}})
    elif ctype == "heatmap":
        num_cols = [c for c in df.columns if str(df[c].dtype).startswith(("int", "float"))]
        cat_col = next((c for c in df.columns if c not in num_cols), None)
        mat = df[num_cols].astype(float)
        im = ax.imshow(mat.values, aspect="auto", cmap="viridis")
        ax.set_xticks(range(len(num_cols))); ax.set_xticklabels(num_cols, rotation=30, ha="right")
        if cat_col:
            ax.set_yticks(range(len(df))); ax.set_yticklabels([str(v) for v in df[cat_col]])
        fig.colorbar(im, ax=ax)
        for i in range(mat.shape[0]):
            for j in range(mat.shape[1]):
                v = mat.values[i, j]
                mapping["elements"].append({"kind": "cell", "row": i, "column": num_cols[j],
                                            "source": {"column": num_cols[j], "row": int(df.index[i]),
                                                       "value": float(v) if v == v else None}})
    elif ctype == "scatter" and xcol and ycol:
        sc = ax.scatter(df[xcol], df[ycol], s=18)
        for ridx, xv, yv in zip(df.index, df[xcol], df[ycol]):
            mapping["elements"].append({"kind": "point",
                                        "source": {"x": {"column": xcol, "row": int(ridx), "value": float(xv) if xv == xv else None},
                                                   "y": {"column": ycol, "row": int(ridx), "value": float(yv) if yv == yv else None}}})
    else:
        mapping["error"] = f"unsupported or underspecified chart_type={ctype}"
        print(mapping["error"])

    if "error" not in mapping:
        if xcol: ax.set_xlabel(xcol)
        if ycol: ax.set_ylabel(ycol)
        title = spec.get("title")
        if title: ax.set_title(title)
    fig.savefig(os.path.join(a.outdir, "chart.svg"))
    fig.savefig(os.path.join(a.outdir, "chart.png"))
    spec_out = dict(spec); spec_out["rendered"] = ["chart.svg", "chart.png"]
    json.dump(spec_out, open(os.path.join(a.outdir, "chart_spec.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(mapping, open(os.path.join(a.outdir, "mapping.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"wrote chart.svg/chart.png/mapping.json; elements={len(mapping['elements'])}")

if __name__ == "__main__":
    main()
