#!/usr/bin/env python3
"""Render a reviewed chart_spec.json with row-level provenance and real exports."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib import ticker as mticker
import numpy as np
import pandas as pd

from profile_data import load_table

FONT_FALLBACK = ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "PingFang SC", "DejaVu Sans"]
COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#F0E442", "#000000"]


def pick_font(report):
    available = set(f.name for f in font_manager.fontManager.ttflist)
    for name in FONT_FALLBACK:
        if name in available:
            report.append({"check": "font", "requested": FONT_FALLBACK, "used": name,
                           "fallback": name != FONT_FALLBACK[0]})
            return name
    report.append({"check": "font", "requested": FONT_FALLBACK, "used": "DejaVu Sans",
                   "fallback": True, "warning": "No CJK font found; CJK labels may be missing."})
    return "DejaVu Sans"


def apply_style(preset):
    plt.rcParams.update({
        "svg.fonttype": "none", "pdf.fonttype": 42,
        "font.size": preset.get("font_size_pt", 9),
        "axes.linewidth": preset.get("axes_linewidth", 0.8),
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.labelsize": preset.get("font_size_pt", 9) - 1,
        "ytick.labelsize": preset.get("font_size_pt", 9) - 1,
        "legend.frameon": False, "figure.dpi": 100,
        "savefig.dpi": preset.get("dpi", 300),
    })


def plain(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    return value if isinstance(value, (int, float, str, bool)) else str(value)


def numeric(series, column, report):
    converted = pd.to_numeric(series, errors="coerce")
    invalid = series.notna() & converted.isna()
    if invalid.any():
        report.append({"check": "numeric_conversion", "column": column,
                       "warning": "%d nonnumeric values treated as missing and not plotted" % int(invalid.sum()),
                       "rows": [int(x) for x in series.index[invalid]]})
    return converted


def unique_values(series):
    return list(dict.fromkeys(series.dropna().tolist()))


def wrap_labels(values, limit=14):
    result = []
    for value in values:
        text = str(value)
        if len(text) <= limit:
            result.append(text)
        else:
            result.append("\n".join(text[i:i + limit] for i in range(0, min(len(text), 42), limit)))
    return result


def add_bar_mapping(mapping, kind, series, rows, values, value, rect, ycol, xcol=None, xvalue=None,
                    aggregation="none", error=None, panel=None, xrows=None):
    source = {"column": ycol, "rows": [int(r) for r in rows],
              "source_values": [plain(v) for v in values], "value": plain(value),
              "aggregation": aggregation}
    if len(rows) == 1:
        source["row"] = int(rows[0])
    item = {"kind": kind, "series": str(series) if series is not None else None,
            "source": source, "figure_y": plain(value), "skipped_null": value is None,
            "panel": panel, "_rect": rect}
    if xcol:
        item["x_source"] = {"column": xcol, "value": plain(xvalue),
                            "rows": [int(r) for r in (xrows if xrows is not None else rows)]}
    if error is not None:
        item["error"] = error
    mapping["elements"].append(item)


def source_point(xcol, ycol, row, xv, yv):
    return {"x": {"column": xcol, "row": int(row), "value": plain(xv)},
            "y": {"column": ycol, "row": int(row), "value": plain(yv)}}


def error_entry(spec, column, rows, value):
    return {"column": column, "rows": [int(r) for r in rows], "value": plain(value),
            "semantics": spec.get("error_type") or "precomputed error; confirm meaning"}


def place_legend(ax, title=None, handles=None):
    """Keep the legend outside the data area; constrained layout reserves space."""
    kwargs = {"handles": handles} if handles is not None else {}
    labels = ax.get_legend_handles_labels()[1] if handles is None else [h.get_label() for h in handles]
    legend = ax.legend(title=title, loc="lower left", bbox_to_anchor=(0.0, 1.01),
                       ncol=min(3, max(1, len(labels))), borderaxespad=0, **kwargs)
    return legend


def grouped_bars(ax, df, spec, mapping, panel, report):
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    if not xcol or not ycol:
        raise ValueError("long-form bar requires x and y")
    aggregation = spec.get("aggregation", "none")
    xs = unique_values(df[xcol])
    series_values = unique_values(df[scol]) if scol else [None]
    numeric_y = numeric(df[ycol], ycol, report)
    error_col = spec.get("error_column")
    numeric_error = numeric(df[error_col], error_col, report) if error_col else None
    n = max(1, len(series_values))
    width = 0.8 / n
    for series_index, series_value in enumerate(series_values):
        heights, errors, positions = [], [], []
        for x_index, xvalue in enumerate(xs):
            mask = df[xcol].eq(xvalue)
            if scol:
                mask &= df[scol].eq(series_value)
            selected = df.index[mask]
            vals = numeric_y.loc[selected].dropna()
            rows = [int(r) for r in vals.index]
            if len(vals) > 1 and aggregation == "none":
                raise ValueError("%d source rows for x=%r series=%r; set aggregation='mean' only if the task requires it, or choose another chart type" %
                                 (len(vals), xvalue, series_value))
            if aggregation == "mean":
                value = float(vals.mean()) if len(vals) else None
            else:
                value = float(vals.iloc[0]) if len(vals) else None
            heights.append(np.nan if value is None else value)
            positions.append(x_index + (series_index - (n - 1) / 2.0) * width)
            err = None
            if numeric_error is not None and len(vals):
                evalues = numeric_error.loc[selected].dropna()
                err = float(evalues.iloc[0]) if len(evalues) else None
            elif aggregation == "mean" and spec.get("error_type") in ("SD", "SEM") and len(vals) > 1:
                err = float(vals.std(ddof=1))
                if spec["error_type"] == "SEM":
                    err /= math.sqrt(len(vals))
            errors.append(np.nan if err is None else err)
        bars = ax.bar(positions, heights, width=width, yerr=errors,
                      color=COLORS[series_index % len(COLORS)], alpha=0.9,
                      capsize=3 if error_col or spec.get("error_type") in ("SD", "SEM") else 0,
                      label=str(series_value) if scol else None)
        for xvalue, rect, value, err in zip(xs, bars, heights, errors):
            mask = df[xcol].eq(xvalue)
            if scol:
                mask &= df[scol].eq(series_value)
            selected = df.index[mask]
            vals = numeric_y.loc[selected].dropna()
            rows = [int(r) for r in vals.index]
            error = None
            if err is not None and not pd.isna(err):
                error = error_entry(spec, error_col or ycol, rows, err)
            add_bar_mapping(mapping, "bar", series_value, rows, vals.tolist(),
                            None if pd.isna(value) else value, rect, ycol, xcol, xvalue,
                            aggregation, error, panel, xrows=[int(r) for r in selected])
            if not pd.isna(value):
                annotations = []
                if spec.get("show_values", True) and len(xs) * n <= 40:
                    annotations.append("%.4g" % float(value))
                if spec.get("show_n") and len(rows):
                    annotations.append("n=%d" % len(rows))
                if annotations:
                    offset = 0 if pd.isna(err) else err
                    positive = rect.get_height() >= 0
                    label_y = rect.get_y() + rect.get_height() + offset if positive else rect.get_y() - offset
                    ax.text(rect.get_x() + rect.get_width() / 2, label_y, "\n".join(annotations),
                            ha="center", va="bottom" if positive else "top",
                            fontsize=max(6, plt.rcParams["font.size"] - 2))
    ax.set_xticks(range(len(xs)))
    labels = wrap_labels(xs)
    ax.set_xticklabels(labels, rotation=0 if max(len(x) for x in labels) < 12 else 30,
                       ha="center" if max(len(x) for x in labels) < 12 else "right")
    if scol:
        place_legend(ax, scol)


def wide_xy_render(ax, df, spec, mapping, panel, report, chart_type):
    xcol = spec.get("x")
    ycols = spec.get("series_columns") or []
    if not xcol or not ycols:
        raise ValueError("wide-form %s requires x and series_columns" % chart_type)
    ordered = df.sort_values(xcol) if chart_type == "line" else df
    for series_index, ycol in enumerate(ycols):
        yvalues = numeric(ordered[ycol], ycol, report)
        error_col = (spec.get("error_columns") or {}).get(ycol)
        errors = numeric(ordered[error_col], error_col, report) if error_col else None
        label = str(ycol)
        color = COLORS[series_index % len(COLORS)]
        if chart_type == "line":
            artist = ax.errorbar(ordered[xcol], yvalues, yerr=errors, marker="o", label=label,
                                 color=color, capsize=3 if error_col else 0)
        else:
            count = len(ycols)
            width = 0.8 / count
            positions = np.arange(len(ordered)) + (series_index - (count - 1) / 2.0) * width
            artist = ax.bar(positions, yvalues, width=width, yerr=errors, label=label,
                            color=color, capsize=3 if error_col else 0)
        for position, (row, rowdata) in zip(range(len(ordered)), ordered.iterrows()):
            value = yvalues.loc[row]
            err = errors.loc[row] if errors is not None else None
            error = error_entry(spec, error_col, [row], err) if error_col and not pd.isna(err) else None
            if chart_type == "bar":
                rect = artist.patches[position]
                add_bar_mapping(mapping, "bar", ycol, [row], [rowdata[ycol]],
                                None if pd.isna(value) else float(value), rect, ycol, xcol, rowdata[xcol],
                                "none", error, panel)
            else:
                item = {"kind": "point", "series": ycol, "source": source_point(xcol, ycol, row, rowdata[xcol], value),
                        "panel": panel, "skipped_null": pd.isna(value), "_xy": (rowdata[xcol], value), "_ax": ax}
                if error:
                    item["error"] = error
                mapping["elements"].append(item)
        if chart_type == "bar":
            ax.set_xticks(range(len(ordered)))
            labels = wrap_labels(ordered[xcol].tolist())
            ax.set_xticklabels(labels)
    place_legend(ax, spec.get("series_title"))


def long_line_render(ax, df, spec, mapping, panel, report):
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    if not xcol or not ycol:
        raise ValueError("line chart requires x and y")
    numeric_y = numeric(df[ycol], ycol, report)
    error_col = spec.get("error_column")
    numeric_error = numeric(df[error_col], error_col, report) if error_col else None
    groups = df.groupby(scol, dropna=False) if scol else [(None, df)]
    for series_index, (series_value, group) in enumerate(groups):
        group = group.sort_values(xcol)
        if spec.get("aggregation") == "mean":
            rows_grouped = group.groupby(xcol, sort=True)
            xvalues, yvalues, errors, row_lists = [], [], [], []
            for xvalue, part in rows_grouped:
                vals = numeric_y.loc[part.index].dropna()
                xvalues.append(xvalue)
                yvalues.append(float(vals.mean()) if len(vals) else np.nan)
                row_lists.append([int(r) for r in vals.index])
                if numeric_error is not None:
                    ev = numeric_error.loc[part.index].dropna()
                    errors.append(float(ev.iloc[0]) if len(ev) else np.nan)
                elif spec.get("error_type") in ("SD", "SEM") and len(vals) > 1:
                    err = float(vals.std(ddof=1))
                    errors.append(err / math.sqrt(len(vals)) if spec["error_type"] == "SEM" else err)
                else:
                    errors.append(np.nan)
            ax.errorbar(xvalues, yvalues, yerr=errors if error_col or spec.get("error_type") in ("SD", "SEM") else None,
                        marker="o", label=str(series_value) if scol else None,
                        color=COLORS[series_index % len(COLORS)], capsize=3)
            for xvalue, yvalue, err, rows in zip(xvalues, yvalues, errors, row_lists):
                item = {"kind": "point", "series": str(series_value) if scol else None,
                        "source": {"column": ycol, "rows": rows, "source_values": [plain(numeric_y.loc[r]) for r in rows],
                                   "value": yvalue, "aggregation": "mean"},
                        "x_source": {"column": xcol, "value": plain(xvalue), "rows": rows},
                        "aggregation": "mean", "panel": panel, "_xy": (xvalue, yvalue), "_ax": ax}
                if not pd.isna(err):
                    item["error"] = error_entry(spec, error_col or ycol, rows, err)
                mapping["elements"].append(item)
        else:
            ax.errorbar(group[xcol], numeric_y.loc[group.index],
                        yerr=numeric_error.loc[group.index] if numeric_error is not None else None,
                        marker="o", label=str(series_value) if scol else None,
                        color=COLORS[series_index % len(COLORS)], capsize=3 if error_col else 0)
            for row in group.index:
                item = {"kind": "point", "series": str(series_value) if scol else None,
                        "source": source_point(xcol, ycol, row, group.loc[row, xcol], numeric_y.loc[row]),
                        "panel": panel, "skipped_null": pd.isna(numeric_y.loc[row]),
                        "_xy": (group.loc[row, xcol], numeric_y.loc[row]), "_ax": ax}
                if numeric_error is not None and not pd.isna(numeric_error.loc[row]):
                    item["error"] = error_entry(spec, error_col, [row], numeric_error.loc[row])
                mapping["elements"].append(item)
    if scol:
        place_legend(ax, scol)


def scatter_render(ax, df, spec, mapping, panel, report):
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    if not xcol or not ycol:
        raise ValueError("scatter requires x and y")
    xvalues = numeric(df[xcol], xcol, report)
    yvalues = numeric(df[ycol], ycol, report)
    xerr = numeric(df[spec["x_error_column"]], spec["x_error_column"], report) if spec.get("x_error_column") else None
    yerr = numeric(df[spec["y_error_column"]], spec["y_error_column"], report) if spec.get("y_error_column") else None
    groups = df.groupby(scol, dropna=False) if scol else [(None, df)]
    for series_index, (series_value, group) in enumerate(groups):
        ax.errorbar(xvalues.loc[group.index], yvalues.loc[group.index],
                    xerr=xerr.loc[group.index] if xerr is not None else None,
                    yerr=yerr.loc[group.index] if yerr is not None else None,
                    fmt="o", markersize=4, alpha=0.85, label=str(series_value) if scol else None,
                    color=COLORS[series_index % len(COLORS)], capsize=3 if yerr is not None else 0)
        for row in group.index:
            item = {"kind": "point", "series": str(series_value) if scol else None,
                    "source": source_point(xcol, ycol, row, xvalues.loc[row], yvalues.loc[row]),
                    "panel": panel, "skipped_null": pd.isna(xvalues.loc[row]) or pd.isna(yvalues.loc[row]),
                    "_xy": (xvalues.loc[row], yvalues.loc[row]), "_ax": ax}
            if yerr is not None and not pd.isna(yerr.loc[row]):
                item["error"] = error_entry(spec, spec["y_error_column"], [row], yerr.loc[row])
            mapping["elements"].append(item)
    if scol:
        place_legend(ax, scol)


def box_render(ax, df, spec, mapping, panel, report):
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    ycols = spec.get("series_columns")
    group_sources, group_colors = [], []
    if ycols:
        data, labels, positions, row_groups = [], ycols, list(range(len(ycols))), []
        for index, col in enumerate(ycols):
            vals = numeric(df[col], col, report)
            selected = vals.dropna()
            data.append(selected.tolist())
            row_groups.append([int(r) for r in selected.index])
            group_sources.append([{"column": col, "row": int(row), "value": plain(value)}
                                  for row, value in selected.items()])
            group_colors.append(COLORS[index % len(COLORS)])
    else:
        if not ycol or not (xcol or scol):
            raise ValueError("long-form box requires y and x or series")
        if not xcol:
            xcol, scol = scol, None
        xs = unique_values(df[xcol])
        series_values = unique_values(df[scol]) if scol else [None]
        data, labels, positions, row_groups = [], [], [], []
        numeric_y = numeric(df[ycol], ycol, report)
        for si, series_value in enumerate(series_values):
            for xi, xvalue in enumerate(xs):
                mask = df[xcol].eq(xvalue)
                if scol:
                    mask &= df[scol].eq(series_value)
                vals = numeric_y.loc[df.index[mask]].dropna()
                position = xi + 1 + (si - (len(series_values) - 1) / 2.0) * 0.7 / len(series_values)
                data.append(vals.tolist())
                row_groups.append([int(r) for r in vals.index])
                group_sources.append([{"column": ycol, "row": int(row), "value": plain(value)}
                                      for row, value in vals.items()])
                group_colors.append(COLORS[si % len(COLORS)])
                positions.append(position)
                labels.append(str(xvalue) if not scol else "%s\n%s" % (xvalue, series_value))
        for index, (values, rows) in enumerate(zip(data, row_groups)):
            if not values:
                continue
            mapping["elements"].append({"kind": "box_summary", "series": labels[index], "panel": panel,
                "source": {"column": ycol, "rows": rows, "source_values": values},
                "n": len(values), "q1": float(np.percentile(values, 25)),
                "median": float(np.percentile(values, 50)), "q3": float(np.percentile(values, 75))})
    artists = ax.boxplot(data, positions=positions, widths=0.6 if not ycols else 0.7,
                         patch_artist=True, showfliers=True)
    for index, patch in enumerate(artists["boxes"]):
        patch.set_facecolor(group_colors[index])
        patch.set_alpha(0.55)
    for group_index, (values, position) in enumerate(zip(data, positions)):
        if not values:
            continue
        offsets = np.linspace(-0.08, 0.08, len(values)) if len(values) > 1 else [0]
        ax.scatter(np.array([position] * len(values)) + offsets, values, s=8,
                   color=group_colors[group_index], alpha=0.75, zorder=3)
        for reference, offset, value in zip(group_sources[group_index], offsets, values):
            mapping["elements"].append({"kind": "box_raw_point", "series": reference["column"] if ycols else
                                        (labels[group_index].split("\n")[-1] if scol else None),
                "source": reference, "panel": panel, "skipped_null": False,
                "_xy": (position + offset, value), "_ax": ax})
    if ycols:
        ax.set_xticks(positions)
        ax.set_xticklabels(wrap_labels(labels))
    else:
        ax.set_xticks(range(1, len(xs) + 1))
        ax.set_xticklabels(wrap_labels(xs))
        if scol:
            handles = [plt.Line2D([0], [0], marker="s", linestyle="", markersize=8,
                                  markerfacecolor=COLORS[i % len(COLORS)], markeredgecolor=COLORS[i % len(COLORS)],
                                  label=str(value)) for i, value in enumerate(series_values)]
            place_legend(ax, scol, handles)


def heatmap_render(ax, df, spec, mapping, panel, report):
    if spec.get("row") and spec.get("heat_value") and spec.get("x"):
        rowcol, xcol, valuecol = spec["row"], spec["x"], spec["heat_value"]
        duplicated = df.duplicated([rowcol, xcol], keep=False)
        if duplicated.any():
            raise ValueError("heatmap has duplicate row/x cells; set an explicit reviewed aggregation or clean the source")
        values = numeric(df[valuecol], valuecol, report)
        work = df.assign(__value=values)
        matrix = work.pivot(index=rowcol, columns=xcol, values="__value")
        num_cols = list(matrix.columns)
        row_labels = list(matrix.index)
        array = matrix.values.astype(float)
        source_df = work
    else:
        num_cols = spec.get("series_columns") or [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        if not num_cols:
            raise ValueError("heatmap requires numeric series_columns or row/x/heat_value")
        frame = pd.DataFrame({c: numeric(df[c], c, report) for c in num_cols})
        array = frame.values.astype(float)
        rowcol = spec.get("x")
        row_labels = df[rowcol].tolist() if rowcol else list(df.index)
        source_df = df
    image = ax.imshow(array, aspect="auto", cmap="viridis")
    if spec.get("annotate", True) and array.size <= 100:
        finite = array[np.isfinite(array)]
        midpoint = (float(finite.min()) + float(finite.max())) / 2 if finite.size else 0
        for i in range(array.shape[0]):
            for j in range(array.shape[1]):
                if np.isfinite(array[i, j]):
                    ax.text(j, i, "%.4g" % array[i, j], ha="center", va="center",
                            color="white" if array[i, j] < midpoint else "black",
                            fontsize=max(6, plt.rcParams["font.size"] - 1))
    ax.set_xticks(range(len(num_cols)))
    ax.set_xticklabels(wrap_labels(num_cols), rotation=30, ha="right")
    ax.set_yticks(range(len(row_labels)))
    ax.set_yticklabels(wrap_labels(row_labels))
    colorbar = ax.figure.colorbar(image, ax=ax)
    colorbar.set_label(spec.get("colorbar_label") or spec.get("heat_value") or "Value")
    for i in range(array.shape[0]):
        for j in range(array.shape[1]):
            value = array[i, j]
            if spec.get("heat_value"):
                match = source_df[source_df[rowcol].eq(row_labels[i]) & source_df[xcol].eq(num_cols[j])]
                rows = [int(r) for r in match.index]
                source = {"column": valuecol, "rows": rows, "value": plain(value)}
            else:
                row = int(source_df.index[i])
                source = {"column": num_cols[j], "row": row, "value": plain(source_df.loc[row, num_cols[j]])}
            mapping["elements"].append({"kind": "cell", "series": str(num_cols[j]), "source": source,
                                        "panel": panel, "skipped_null": pd.isna(value),
                                        "_xy": (j, i), "_ax": ax})


def finalize_geometry(mapping):
    for element in mapping.get("elements", []):
        rect = element.pop("_rect", None)
        xy = element.pop("_xy", None)
        ax = element.pop("_ax", None)
        if rect is not None:
            bbox = rect.get_window_extent()
            element["display_bbox"] = [float(bbox.x0), float(bbox.y0), float(bbox.x1), float(bbox.y1)]
        if xy is not None and ax is not None:
            try:
                point = ax.transData.transform(xy)
                element["display_xy"] = [float(point[0]), float(point[1])]
            except Exception:
                element["display_xy"] = None


def render():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--styles", default=os.path.join(os.path.dirname(__file__), "..", "resources", "chart_styles.json"))
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    for name in ("chart.svg", "chart.png", "chart.pdf", "chart.tiff", "mapping.json",
                 "validation.json", "chart_caption.txt", "chart_spec.json"):
        path = os.path.join(args.outdir, name)
        if os.path.isfile(path):
            os.remove(path)
    with open(os.path.join(args.workdir, "chart_spec.json"), encoding="utf-8") as f:
        spec = json.load(f)
    with open(args.styles, encoding="utf-8") as f:
        styles = json.load(f)
    preset = styles.get(spec.get("style_preset", "single_column_300dpi"), {})
    report = []
    apply_style(preset)
    plt.rcParams["font.family"] = pick_font(report)
    mapping = {"case_id": spec.get("case_id", "unknown"), "data_file": spec.get("data_file"),
               "chart_type": spec.get("chart_type"), "aggregation": spec.get("aggregation", "none"),
               "error_type": spec.get("error_type"), "elements": [], "report": report, "warnings": []}

    if spec.get("error") or not spec.get("data_file"):
        mapping["error"] = spec.get("error", "no data_file")
        with open(os.path.join(args.outdir, "mapping.json"), "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
        raise ValueError(mapping["error"])
    data_path = os.path.join(args.materials, spec["data_file"])
    df = load_table(data_path, spec.get("sheet_name", 0)).reset_index(drop=True)
    missing_columns = [c for c in [spec.get("x"), spec.get("y"), spec.get("series"), spec.get("facet"),
                                  spec.get("row"), spec.get("heat_value"), spec.get("error_column"),
                                  spec.get("x_error_column"), spec.get("y_error_column")]
                       if c and c not in df.columns]
    missing_columns += [c for c in spec.get("series_columns", []) if c not in df.columns]
    if missing_columns:
        raise ValueError("columns missing from source: %s" % sorted(set(missing_columns)))
    with open(data_path, "rb") as f:
        data_sha256 = hashlib.sha256(f.read()).hexdigest()
    snapshot = "source_data" + os.path.splitext(data_path)[1].lower()
    shutil.copy2(data_path, os.path.join(args.outdir, snapshot))
    mapping["source_sha256"] = data_sha256
    mapping["source_snapshot"] = snapshot

    chart_type = spec.get("chart_type")
    facet = spec.get("facet")
    facet_values = unique_values(df[facet]) if facet else [None]
    if facet and len(facet_values) > 6:
        raise ValueError("facet has %d panels; split explicitly into reviewed groups of at most 6" % len(facet_values))
    n = len(facet_values)
    ncols = n if n <= 3 else int(math.ceil(math.sqrt(n)))
    nrows = int(math.ceil(n / float(ncols)))
    width_in = preset.get("width_mm", 85) / 25.4
    height_in = max(2.5, width_in * 0.72 * nrows)
    fig, axes = plt.subplots(nrows, ncols, figsize=(width_in, height_in),
                             squeeze=False, constrained_layout=True)
    axes_flat = list(axes.flat)
    for index, facet_value in enumerate(facet_values):
        ax = axes_flat[index]
        panel_df = df[df[facet].eq(facet_value)] if facet else df
        panel = str(facet_value) if facet else None
        if chart_type == "bar":
            if spec.get("series_columns"):
                wide_xy_render(ax, panel_df, spec, mapping, panel, report, "bar")
            else:
                grouped_bars(ax, panel_df, spec, mapping, panel, report)
        elif chart_type == "line":
            if spec.get("series_columns"):
                wide_xy_render(ax, panel_df, spec, mapping, panel, report, "line")
            else:
                long_line_render(ax, panel_df, spec, mapping, panel, report)
        elif chart_type == "scatter":
            scatter_render(ax, panel_df, spec, mapping, panel, report)
        elif chart_type == "box":
            box_render(ax, panel_df, spec, mapping, panel, report)
        elif chart_type == "heatmap":
            if facet:
                raise ValueError("heatmap facet is not implicit; create separately reviewed heatmaps")
            heatmap_render(ax, panel_df, spec, mapping, panel, report)
        else:
            raise ValueError("unsupported chart_type=%r" % chart_type)
        xcol, ycol = spec.get("x"), spec.get("y")
        if chart_type != "heatmap":
            ax.set_xlabel(spec.get("x_label") or (xcol or ""))
            default_y = ycol or ("Value" if spec.get("series_columns") else "")
            ax.set_ylabel(spec.get("y_label") or default_y)
            if spec.get("x_integer"):
                ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
        else:
            ax.set_xlabel(spec.get("x_label") or (spec.get("x") or ""))
            ax.set_ylabel(spec.get("y_label") or (spec.get("row") or ""))
        if facet:
            ax.set_title("%s = %s" % (facet, facet_value), pad=58 if ax.get_legend() else 0)
            ax.text(-0.20, 1.14, chr(65 + index), transform=ax.transAxes,
                    fontweight="bold", va="top")
    for ax in axes_flat[n:]:
        ax.set_visible(False)
    if spec.get("title"):
        fig.suptitle(spec["title"])
    if spec.get("error_type") or spec.get("error_column") or spec.get("error_columns"):
        fig.text(0.99, 0.005, "Error bars: %s" % (spec.get("error_description") or spec.get("error_type") or "precomputed; meaning requires confirmation"),
                 ha="right", va="bottom", fontsize=max(6, preset.get("font_size_pt", 9) - 2))

    fig.canvas.draw()
    finalize_geometry(mapping)
    formats = spec.get("formats") or ["svg", "png", "pdf"]
    written = []
    for fmt in formats:
        if fmt not in ("svg", "png", "pdf", "tiff"):
            mapping["warnings"].append("unsupported export format skipped: %s" % fmt)
            continue
        path = os.path.join(args.outdir, "chart." + fmt)
        options = {"dpi": preset.get("dpi", 300)}
        if fmt == "tiff":
            options["pil_kwargs"] = {"compression": "tiff_lzw"}
        fig.savefig(path, **options)
        if fmt in ("png", "tiff") and preset.get("color_space") == "RGB":
            from PIL import Image
            with Image.open(path) as image:
                rgb = image.convert("RGB")
                save_options = {"dpi": (preset.get("dpi", 300), preset.get("dpi", 300))}
                if fmt == "tiff":
                    save_options["compression"] = "tiff_lzw"
                rgb.save(path, **save_options)
        written.append("chart." + fmt)
    plt.close(fig)

    caption = [spec.get("title") or "Scientific data chart",
               "Chart type: %s; source rows: %d." % (chart_type, len(df)),
               "X: %s; Y: %s." % (spec.get("x_label") or spec.get("x") or "row index",
                                  spec.get("y_label") or spec.get("y") or ", ".join(spec.get("series_columns") or []))]
    if facet:
        caption.append("Panels: %s = %s; letters A–%s." % (facet, ", ".join(map(str, facet_values)), chr(64 + n)))
    if spec.get("aggregation") == "mean":
        caption.append("Bar/point summary: arithmetic mean of the source rows recorded in mapping.json.")
    if spec.get("error_type") or spec.get("error_column") or spec.get("error_columns"):
        caption.append("Error bars: %s; source columns and rows are recorded in mapping.json." %
                       (spec.get("error_description") or spec.get("error_type") or "precomputed, meaning requires confirmation"))
    if spec.get("show_n"):
        caption.append("n labels use the number of non-null source values for each plotted group.")
    if any(r.get("check") == "numeric_conversion" for r in report):
        caption.append("Null/nonnumeric entries are not drawn and are listed in mapping.json; no zero imputation was used.")
    caption.append("Data: %s; SHA-256: %s; snapshot: %s." % (spec["data_file"], data_sha256, snapshot))
    with open(os.path.join(args.outdir, "chart_caption.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(caption) + "\n")

    spec_out = dict(spec)
    spec_out["case_id"] = spec.get("case_id", "unknown")
    spec_out["rendered"] = written
    spec_out["caption"] = "chart_caption.txt"
    spec_out["source_snapshot"] = snapshot
    with open(os.path.join(args.outdir, "chart_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec_out, f, ensure_ascii=False, indent=2)
    mapping["exports"] = written
    mapping["figure_size_inches"] = [width_in, height_in]
    with open(os.path.join(args.outdir, "mapping.json"), "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    print("wrote %s; elements=%d exports=%s" %
          (os.path.join(args.outdir, "chart.svg"), len(mapping["elements"]), ",".join(written)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--outdir", required=True)
    args, _ = ap.parse_known_args()
    try:
        render()
    except Exception as exc:
        os.makedirs(args.outdir, exist_ok=True)
        spec_path = os.path.join(args.workdir, "chart_spec.json")
        try:
            with open(spec_path, encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError):
            spec = {}
        mapping_path = os.path.join(args.outdir, "mapping.json")
        try:
            with open(mapping_path, encoding="utf-8") as f:
                mapping = json.load(f)
        except (OSError, ValueError):
            mapping = {}
        mapping.update({"case_id": spec.get("case_id", "unknown"),
                        "data_file": spec.get("data_file"), "chart_type": spec.get("chart_type"),
                        "error": str(exc), "exception_type": type(exc).__name__, "status": "partial"})
        mapping.setdefault("elements", [])
        mapping.setdefault("report", [])
        mapping.setdefault("warnings", [])
        with open(mapping_path, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
        spec["render_error"] = str(exc)
        with open(os.path.join(args.outdir, "chart_spec.json"), "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)
        validation = {"case_id": spec.get("case_id", "unknown"),
                      "checks": [{"check": "render", "status": "fail", "reason": str(exc),
                                  "exception_type": type(exc).__name__}],
                      "n_fail": 1, "n_warn": 0}
        with open(os.path.join(args.outdir, "validation.json"), "w", encoding="utf-8") as f:
            json.dump(validation, f, ensure_ascii=False, indent=2)
        print("render failed; honest partial artifacts retained: %s" % exc)


if __name__ == "__main__":
    main()
