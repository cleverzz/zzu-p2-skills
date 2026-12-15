#!/usr/bin/env python3
"""Render a reviewed chart_spec.json with row-level provenance and real exports."""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import textwrap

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
        'xtick.labelsize': max(7, preset.get('font_size_pt', 9) - 1),
        'ytick.labelsize': max(7, preset.get('font_size_pt', 9) - 1),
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
            result.append("\n".join(textwrap.wrap(text, width=limit, break_long_words=True,
                                                  break_on_hyphens=False)))
    return result


def add_bar_mapping(mapping, kind, series, rows, values, value, rect, ycol, xcol=None, xvalue=None,
                    aggregation="none", error=None, panel=None, xrows=None, significance=None):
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
    if significance is not None:
        item["significance"] = significance
    mapping["elements"].append(item)


def source_point(xcol, ycol, row, xv, yv):
    return {"x": {"column": xcol, "row": int(row), "value": plain(xv)},
            "y": {"column": ycol, "row": int(row), "value": plain(yv)}}


def precomputed(errors, rows):
    values = errors.loc[rows].dropna().unique()
    if len(values) > 1:
        raise ValueError('Conflicting precomputed errors at rows %s; review the source before pooling.' % list(rows))
    if len(values) and values[0] < 0:
        raise ValueError('Error magnitudes must be nonnegative')
    return float(values[0]) if len(values) else np.nan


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


def stacked_bars(ax, df, spec, mapping, panel, report):
    """Long-form stacked bars; each series accumulates on the previous segment."""
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    if not xcol or not ycol or not scol:
        raise ValueError("stacked bar requires x, y and series (the stack dimension)")
    aggregation = spec.get("aggregation", "none")
    xs = unique_values(df[xcol])
    series_values = unique_values(df[scol])
    numeric_y = numeric(df[ycol], ycol, report)
    if spec.get("error_column"):
        report.append({"check": "stacked_error", "column": spec.get("error_column"),
                       "warning": "error bars omitted on stacked bars; segment values are mapped instead"})
    positive_bottoms = [0.0] * len(xs)
    negative_bottoms = [0.0] * len(xs)
    for series_index, series_value in enumerate(series_values):
        heights, rows_all, vals_all = [], [], []
        for xvalue in xs:
            mask = df[xcol].eq(xvalue) & df[scol].eq(series_value)
            vals = numeric_y.loc[df.index[mask]].dropna()
            if len(vals) > 1 and aggregation == "none":
                raise ValueError("%d source rows for x=%r series=%r; set aggregation='mean' only if the task requires it" %
                                 (len(vals), xvalue, series_value))
            value = float(vals.mean()) if len(vals) and aggregation == "mean" else \
                (float(vals.iloc[0]) if len(vals) else None)
            heights.append(np.nan if value is None else value)
            rows_all.append([int(r) for r in vals.index])
            vals_all.append(vals.tolist())
        drawn = [0.0 if pd.isna(h) else h for h in heights]
        bases = [positive_bottoms[i] if h >= 0 else negative_bottoms[i] for i, h in enumerate(drawn)]
        bars = ax.bar(range(len(xs)), drawn, width=0.8, bottom=bases,
                      color=COLORS[series_index % len(COLORS)], alpha=0.9, label=str(series_value))
        for i, (rect, height, source_height, rows, src_vals, xvalue) in enumerate(
                zip(bars, drawn, heights, rows_all, vals_all, xs)):
            add_bar_mapping(mapping, "bar", series_value, rows, src_vals,
                            None if pd.isna(source_height) else source_height, rect,
                            ycol, xcol, xvalue, aggregation, None, panel, xrows=rows)
            if spec.get("show_values", True) and not pd.isna(source_height) and height != 0:
                cy = bases[i] + height / 2.0
                ax.text(rect.get_x() + rect.get_width() / 2, cy, "%.4g" % height,
                        ha="center", va="center",
                        fontsize=max(7, plt.rcParams["font.size"] - 2))
        for i, h in enumerate(drawn):
            if h >= 0:
                positive_bottoms[i] += h
            else:
                negative_bottoms[i] += h
    mixed_sign = any(v > 0 for v in positive_bottoms) and any(v < 0 for v in negative_bottoms)
    if mixed_sign:
        report.append({"check": "stacked_sign", "warning":
                       "positive and negative segments use separate baselines; verify the stacking semantics in the preview"})
    ax.set_xticks(range(len(xs)))
    labels = wrap_labels(xs)
    ax.set_xticklabels(labels, rotation=0 if max(len(x) for x in labels) < 12 else 30,
                       ha="center" if max(len(x) for x in labels) < 12 else "right")
    place_legend(ax, scol)


def pie_render(ax, df, spec, mapping, panel, report):
    """Pie chart: wedge angles are proportional to displayed source values."""
    xcol, ycol = spec.get("x"), spec.get("y")
    if not xcol or not ycol:
        raise ValueError("pie requires x (slice categories) and y (source values)")
    aggregation = spec.get("aggregation", "none")
    numeric_y = numeric(df[ycol], ycol, report)
    xs = unique_values(df[xcol])
    values, rows_list, src_values = [], [], []
    for xvalue in xs:
        mask = df[xcol].eq(xvalue)
        vals = numeric_y.loc[df.index[mask]].dropna()
        if len(vals) > 1 and aggregation == "none":
            raise ValueError("%d source rows for pie slice %r; set aggregation='mean' only if the task requires it" %
                             (len(vals), xvalue))
        value = float(vals.mean()) if len(vals) and aggregation == "mean" else \
            (float(vals.iloc[0]) if len(vals) else None)
        values.append(value)
        rows_list.append([int(r) for r in vals.index])
        src_values.append(vals.tolist())
    finite = [v for v in values if v is not None and not pd.isna(v)]
    if not finite:
        raise ValueError("pie has no plottable values; nothing was fabricated")
    if any(v < 0 for v in finite):
        raise ValueError("pie values must be nonnegative; negative source values are not valid slice angles")
    plotted = []
    for xvalue, value, rows, src_vals in zip(xs, values, rows_list, src_values):
        if value is None or pd.isna(value):
            report.append({"check": "pie_null", "category": plain(xvalue),
                           "warning": "null slice omitted rather than drawn as zero"})
            continue
        plotted.append((xvalue, value, rows, src_vals))
    total = float(sum(item[1] for item in plotted))
    if total <= 0:
        raise ValueError("pie values must sum to a positive number; got %r" % total)
    labels = [str(item[0]) for item in plotted]
    autopct = "%1.1f%%" if spec.get("show_values", True) else None
    wedge_colors = [COLORS[i % len(COLORS)] for i in range(len(plotted))]
    wedges, _texts, _pct = ax.pie(
        [item[1] for item in plotted],
        labels=wrap_labels(labels), colors=wedge_colors,
        autopct=autopct, startangle=90, counterclock=False,
        textprops={"fontsize": max(7, plt.rcParams["font.size"] - 1)})
    for label, color in zip(_pct, wedge_colors):
        red, green, blue = matplotlib.colors.to_rgb(color)
        luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
        label.set_color("white" if luminance < 0.55 else "black")
    ax.set_aspect("equal")
    for wedge, (xvalue, value, rows, src_vals) in zip(wedges, plotted):
        item = {"kind": "wedge", "series": None, "panel": panel,
                "source": {"column": ycol, "rows": rows,
                           "source_values": src_vals, "value": plain(value),
                           "aggregation": aggregation},
                "x_source": {"column": xcol, "value": plain(xvalue), "rows": rows},
                "fraction": float(value) / total,
                "skipped_null": False, "_rect": wedge}
        mapping["elements"].append(item)


def grouped_bars(ax, df, spec, mapping, panel, report):
    xcol, ycol, scol = spec.get("x"), spec.get("y"), spec.get("series")
    if not xcol or not ycol:
        raise ValueError("long-form bar requires x and y")
    if spec.get("stacked"):
        return stacked_bars(ax, df, spec, mapping, panel, report)
    aggregation = spec.get("aggregation", "none")
    xs = unique_values(df[xcol])
    series_values = unique_values(df[scol]) if scol else [None]
    numeric_y = numeric(df[ycol], ycol, report)
    error_col = spec.get("error_column")
    numeric_error = numeric(df[error_col], error_col, report) if error_col else None
    sig_col = spec.get("significance_column")
    if sig_col and sig_col not in df.columns:
        raise ValueError("significance_column=%r not in source" % sig_col)
    sig_series = df[sig_col] if sig_col else None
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
                err = precomputed(numeric_error, rows)
            elif aggregation == "mean" and spec.get("error_type") in ("SD", "SEM") and len(vals) > 1:
                err = float(vals.std(ddof=1))
                if spec["error_type"] == "SEM":
                    err /= math.sqrt(len(vals))
            errors.append(np.nan if err is None else err)
        plotted_errors = None if all(pd.isna(err) for err in errors) else errors
        bars = ax.bar(positions, heights, width=width, yerr=plotted_errors,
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
            significance = None
            if sig_series is not None:
                markers = sig_series.loc[selected].dropna()
                markers = markers[markers.astype(str).str.strip() != ""]
                if len(markers):
                    sig_rows = [int(r) for r in markers.index]
                    unique_markers = sorted(set(str(m).strip() for m in markers))
                    if len(unique_markers) == 1:
                        significance = {"column": sig_col, "rows": sig_rows, "value": unique_markers[0]}
                    else:
                        report.append({"check": "significance", "column": sig_col,
                                       "warning": "conflicting markers for x=%r series=%r; none drawn" %
                                                  (xvalue, series_value), "rows": sig_rows})
                else:
                    report.append({"check": "significance", "column": sig_col,
                                   "warning": "no marker in source for x=%r series=%r; none drawn" %
                                              (xvalue, series_value), "rows": [int(r) for r in selected]})
            add_bar_mapping(mapping, "bar", series_value, rows, vals.tolist(),
                            None if pd.isna(value) else value, rect, ycol, xcol, xvalue,
                            aggregation, error, panel, xrows=[int(r) for r in selected],
                            significance=significance)
            if not pd.isna(value):
                annotations = []
                if spec.get("show_values", True) and len(xs) * n <= 40:
                    annotations.append("%.4g" % float(value))
                if spec.get("show_n") and len(rows):
                    annotations.append("n=%d" % len(rows))
                offset = 0 if pd.isna(err) else err
                positive = rect.get_height() >= 0
                label_y = rect.get_y() + rect.get_height() + offset if positive else rect.get_y() - offset
                finite_heights = [abs(h) for h in heights if not pd.isna(h)]
                label_pad = (max(finite_heights) if finite_heights else 1.0) * 0.025
                label_y += label_pad if positive else -label_pad
                if annotations:
                    ax.text(rect.get_x() + rect.get_width() / 2, label_y, "\n".join(annotations),
                            ha="center", va="bottom" if positive else "top",
                            fontsize=max(7, plt.rcParams["font.size"] - 2))
                if significance is not None:
                    finite = [abs(h) for h in heights if not pd.isna(h)]
                    step = (max(finite) if finite else 1.0) * (0.18 + 0.08 * max(0, len(annotations) - 1))
                    sig_y = label_y + step if positive else label_y - step
                    mapping['elements'][-1]['_sig'] = ax.text(rect.get_x() + rect.get_width() / 2, sig_y, significance['value'],
                            ha="center", va="bottom" if positive else "top",
                            fontsize=max(7, plt.rcParams["font.size"] - 1))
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
    stacked_positive = [0.0] * len(ordered) if chart_type == "bar" and spec.get("stacked") else None
    stacked_negative = [0.0] * len(ordered) if chart_type == "bar" and spec.get("stacked") else None
    if stacked_positive is not None and any(spec.get("error_columns", {}).get(c) for c in ycols):
        report.append({"check": "stacked_error", "warning":
                       "error bars omitted on stacked bars; segment values are mapped instead"})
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
            if stacked_positive is not None:
                width = 0.8
                positions = np.arange(len(ordered))
                drawn = [0.0 if pd.isna(v) else float(v) for v in yvalues]
                bases = [stacked_positive[i] if v >= 0 else stacked_negative[i] for i, v in enumerate(drawn)]
                artist = ax.bar(positions, drawn, width=width, bottom=bases,
                                label=label, color=color)
                for i, v in enumerate(drawn):
                    if v >= 0:
                        stacked_positive[i] += v
                    else:
                        stacked_negative[i] += v
            else:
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
    if stacked_positive is not None and any(v > 0 for v in stacked_positive) and any(v < 0 for v in stacked_negative):
        report.append({"check": "stacked_sign", "warning":
                       "positive and negative segments use separate baselines; verify the stacking semantics in the preview"})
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
                    errors.append(precomputed(numeric_error, vals.index))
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
                    color=COLORS[series_index % len(COLORS)],
                    capsize=3 if xerr is not None or yerr is not None else 0)
        for row in group.index:
            item = {"kind": "point", "series": str(series_value) if scol else None,
                    "source": source_point(xcol, ycol, row, xvalues.loc[row], yvalues.loc[row]),
                    "panel": panel, "skipped_null": pd.isna(xvalues.loc[row]) or pd.isna(yvalues.loc[row]),
                    "_xy": (xvalues.loc[row], yvalues.loc[row]), "_ax": ax}
            if xerr is not None and not pd.isna(xerr.loc[row]):
                item["x_error"] = error_entry(spec, spec["x_error_column"], [row], xerr.loc[row])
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
    from matplotlib.patches import Rectangle
    image = matplotlib.cm.ScalarMappable(norm=matplotlib.colors.Normalize(), cmap='viridis')
    image.set_array(np.ma.masked_invalid(array))
    image.autoscale()
    ax.set_xlim(-.5, len(num_cols)-.5)
    ax.set_ylim(len(row_labels)-.5, -.5)
    for i, j in np.ndindex(array.shape):
        if np.isfinite(array[i,j]):
            patch = Rectangle((j-.5, i-.5), 1, 1, facecolor=image.to_rgba(array[i,j]), edgecolor='none')
            patch.set_gid('mark-%d' % (len(mapping['elements']) + i*len(num_cols) + j))
            ax.add_patch(patch)
    if spec.get("annotate", True) and array.size <= 100:
        finite = array[np.isfinite(array)]
        midpoint = (float(finite.min()) + float(finite.max())) / 2 if finite.size else 0
        for i in range(array.shape[0]):
            for j in range(array.shape[1]):
                if np.isfinite(array[i, j]):
                    ax.text(j, i, "%.4g" % array[i, j], ha="center", va="center",
                            color="white" if array[i, j] < midpoint else "black",
                            fontsize=max(7, plt.rcParams["font.size"] - 1))
    ax.set_xticks(range(len(num_cols)))
    ax.set_xticklabels(wrap_labels(num_cols), rotation=30, ha="right")
    ax.set_yticks(range(len(row_labels)))
    ax.set_yticklabels(wrap_labels(row_labels))
    colorbar = ax.figure.colorbar(image, ax=ax)
    if colorbar.solids is not None:
        colorbar.solids.set_rasterized(False)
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


def strict_json(value):
    if isinstance(value, dict):
        return {k: strict_json(v) for k,v in value.items()}
    if isinstance(value, (tuple, list)):
        return [strict_json(v) for v in value]
    if isinstance(value, (float, np.floating)) and not math.isfinite(value):
        return None
    return plain(value)


def finalize_geometry(mapping):
    for index, element in enumerate(mapping.get('elements', [])):
        element['id'] = 'mark-%d' % index
        annotation = element.pop('_sig', None)
        if annotation is not None:
            annotation.set_gid(element['id'] + '-sig')
        rect = element.pop("_rect", None)
        xy = element.pop("_xy", None)
        ax = element.pop("_ax", None)
        if rect is not None:
            rect.set_gid(element['id'])
            element['color'] = matplotlib.colors.to_hex(rect.get_facecolor())
            if element['kind'] == 'bar':
                element['baseline'] = float(rect.get_y())
            if element['kind'] == 'wedge':
                element['angle'] = abs(rect.theta2 - rect.theta1)
            if element.get('skipped_null'):
                rect.set_visible(False)
                continue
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
    if isinstance(spec.get("y"), list):
        legacy_columns = [item.get("column") if isinstance(item, dict) else item for item in spec["y"]]
        if not all(isinstance(column, str) for column in legacy_columns):
            raise ValueError("legacy list-valued y must contain source column names")
        series_columns = [column for column in legacy_columns if column != spec.get("x")]
        if not series_columns:
            raise ValueError("legacy list-valued y has no series distinct from x")
        spec["series_columns"] = series_columns
        spec["y"] = None
        spec.setdefault("change_records", []).append(
            {"action": "compatibility", "note": "Converted legacy list-valued y to series_columns; no values changed."})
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
    panel_overrides = spec.get("panels")
    if panel_overrides:
        if not isinstance(panel_overrides, list) or not (2 <= len(panel_overrides) <= 6):
            raise ValueError("panels must be a reviewed list of 2..6 per-panel spec overrides")
        panel_specs = []
        for item in panel_overrides:
            merged = dict(spec)
            merged.update({k: v for k, v in item.items() if k != "panels"})
            panel_specs.append(merged)
        facet_values = list(range(len(panel_specs)))
        facet = None
    else:
        panel_specs = None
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
    mapping['panels'] = []
    for index, facet_value in enumerate(facet_values):
        ax = axes_flat[index]
        start_index = len(mapping['elements'])
        ax.set_gid('panel-%d' % index)
        ax.patch.set_gid('frame-%d' % index)
        if panel_specs is not None:
            pspec = panel_specs[index]
            panel_df = df
            panel = chr(65 + index)
        else:
            pspec = spec
            panel_df = df[df[facet].eq(facet_value)] if facet else df
            panel = str(facet_value) if facet else None
        ptype = pspec.get("chart_type")
        if ptype == "bar":
            if pspec.get("series_columns"):
                wide_xy_render(ax, panel_df, pspec, mapping, panel, report, "bar")
            else:
                grouped_bars(ax, panel_df, pspec, mapping, panel, report)
        elif ptype == "line":
            if pspec.get("series_columns"):
                wide_xy_render(ax, panel_df, pspec, mapping, panel, report, "line")
            else:
                long_line_render(ax, panel_df, pspec, mapping, panel, report)
        elif ptype == "scatter":
            scatter_render(ax, panel_df, pspec, mapping, panel, report)
        elif ptype == "box":
            box_render(ax, panel_df, pspec, mapping, panel, report)
        elif ptype == "pie":
            pie_render(ax, panel_df, pspec, mapping, panel, report)
        elif ptype == "heatmap":
            if panel_specs is None and facet:
                raise ValueError("heatmap facet is not implicit; create separately reviewed heatmaps")
            heatmap_render(ax, panel_df, pspec, mapping, panel, report)
        else:
            raise ValueError("unsupported chart_type=%r" % ptype)
        xcol, ycol = pspec.get("x"), pspec.get("y")
        if ptype == "pie":
            pass  # pie wedges carry their own labels; no axes labels
        elif ptype != "heatmap":
            ax.set_xlabel(pspec.get("x_label") or (xcol or ""))
            default_y = ycol or ("Value" if pspec.get("series_columns") else "")
            ax.set_ylabel(pspec.get("y_label") or default_y)
            if pspec.get("x_integer"):
                ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
        else:
            ax.set_xlabel(pspec.get("x_label") or (pspec.get("x") or ""))
            ax.set_ylabel(pspec.get("y_label") or (pspec.get("row") or ""))
        if n > 1:
            if panel_specs is not None:
                panel_title = pspec.get("panel_title") or pspec.get("title") or ("Panel %s" % chr(65 + index))
            else:
                panel_title = "%s = %s" % (facet, facet_value)
            ax.set_title(panel_title, pad=58 if ax.get_legend() else 0)
            ax.text(-0.20, 1.14, chr(65 + index), transform=ax.transAxes,
                    fontweight="bold", va="top")
        legend = ax.get_legend()
        if legend is not None:
            legend.set_gid('series-%d' % index)
        mapping['panels'].append({'id': ax.get_gid(), 'frame_id': ax.patch.get_gid(),
            'legend_id': legend.get_gid() if legend is not None else None,
            'legend_labels': [t.get_text() for t in legend.get_texts()] if legend is not None else [],
            'axis_labels': [ax.get_xlabel(), ax.get_ylabel()], 'ylim': list(ax.get_ylim()),
            'series': pspec.get('series'), 'facet': facet, 'error_type': pspec.get('error_type')})
        for element in mapping['elements'][start_index:]:
            element['panel_index'] = index
    for ax in axes_flat[n:]:
        ax.set_visible(False)
    if spec.get("title"):
        fig.suptitle(spec["title"])
    error_specs = panel_specs if panel_specs is not None else [spec]
    error_labels = []
    for index, panel_spec in enumerate(error_specs):
        if (panel_spec.get("error_type") or panel_spec.get("error_column") or panel_spec.get("error_columns") or
                panel_spec.get("x_error_column") or panel_spec.get("y_error_column")):
            semantics = panel_spec.get("error_description") or panel_spec.get("error_type") or \
                "precomputed; meaning requires confirmation"
            error_labels.append("%s: %s" % (chr(65 + index), semantics) if panel_specs is not None
                                else str(semantics))
    error_text = "Error bars: " + "; ".join(error_labels) if error_labels else None
    if error_text:
        fig.text(0.99, 0.005, error_text,
                 ha="right", va="bottom", fontsize=max(7, preset.get("font_size_pt", 9) - 2))

    fig.canvas.draw()
    for index, ax in enumerate(axes_flat[:n]):
        ps = panel_specs[index] if panel_specs else spec
        ticks = ax.get_xticklabels()
        if ps.get('chart_type') not in ('bar', 'box') or len(ticks) < 2:
            continue
        spacing = ax.get_window_extent().width / len(ticks)
        if max(t.get_window_extent().width for t in ticks) > spacing * .94:
            for tick in ticks:
                tick.set_rotation(90)
                tick.set_ha('center')
                tick.set_va('top')
            if width_in < 3:
                fig.set_figheight(max(fig.get_figheight(), 3.3*nrows))
    height_in = fig.get_figheight()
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
    elif panel_specs is not None:
        panel_types = ", ".join("%s=%s" % (chr(65 + i), p.get("chart_type")) for i, p in enumerate(panel_specs))
        caption.append("Heterogeneous panels: %s; per-panel fields are recorded in chart_spec.json." % panel_types)
    if spec.get("aggregation") == "mean":
        caption.append("Bar/point summary: arithmetic mean of the source rows recorded in mapping.json.")
    if chart_type == "pie":
        caption.append("Pie wedges are proportional to the displayed source values; percentages are derived from those values.")
    if spec.get("stacked"):
        caption.append("Stacked bars: each segment maps to its own source rows in mapping.json; totals are segment sums.")
    if error_text:
        caption.append(error_text + "; source columns and rows are recorded in mapping.json.")
    if spec.get("show_n"):
        caption.append("n labels use the number of non-null source values for each plotted group.")
    significance_columns = sorted(set(e.get("significance", {}).get("column") for e in mapping.get("elements", [])
                                      if e.get("significance", {}).get("column")))
    if significance_columns:
        caption.append("Significance markers (e.g. ns/*/**) are rendered verbatim from source column(s) %s; "
                       "no statistical test was computed by this Skill." % ", ".join(significance_columns))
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
    from chart_audit import digest, reverse_index
    mapping['exports'] = written
    mapping['figure_size_inches'] = [width_in, height_in]
    mapping['source_index'] = reverse_index(mapping['elements'])
    mapping['element_count'] = len(mapping['elements'])
    mapping['file_hashes'] = {name: digest(os.path.join(args.outdir, name))
                              for name in written + ['chart_caption.txt', 'chart_spec.json']}
    with open(os.path.join(args.outdir, 'mapping.json'), 'w', encoding='utf-8') as f:
        json.dump(strict_json(mapping), f, ensure_ascii=False, indent=2, allow_nan=False)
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
