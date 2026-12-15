#!/usr/bin/env python3
"""Reload source data and independently audit values, labels and real exports."""
import argparse
import hashlib
import html
import json
import math
import os
import re

import numpy as np
import pandas as pd

from profile_data import load_table, unit_of


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def pdf_page_size(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    match = re.search(rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]", data)
    if not match:
        return None
    x1, y1, x2, y2 = [float(match.group(i)) for i in range(1, 5)]
    return [abs(x2 - x1), abs(y2 - y1)]


def numeric(value):
    try:
        if pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def same(actual, expected):
    if expected is None:
        return actual is None or bool(pd.isna(actual))
    a, e = numeric(actual), numeric(expected)
    if a is not None and e is not None:
        return math.isclose(a, e, rel_tol=1e-9, abs_tol=1e-12)
    return str(actual) == str(expected)


def audit_reference(reference, df, element, mapping, location):
    problems = []
    if not isinstance(reference, dict):
        return [location + ': invalid source reference']
    if "x" in reference or "y" in reference:
        for axis in ("x", "y"):
            if axis in reference:
                problems.extend(audit_reference(reference[axis], df, element, mapping, location + "." + axis))
        return problems
    column = reference.get("column")
    if not column or column not in df.columns:
        return [location + ": missing source column %r" % column]
    rows = reference.get("rows")
    if rows is None and reference.get("row") is not None:
        rows = [reference["row"]]
    rows = rows or []
    expected = reference.get("value")
    if not rows:
        if not element.get('skipped_null'):
            problems.append(location + ": derived value has no source rows")
        return problems
    if any(type(r) is not int or r < 0 or r >= len(df) for r in rows):
        return [location + ': out-of-bounds row']
    try:
        actual = [df.iloc[int(row)][column] for row in rows]
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        return [location + ": %s" % exc]
    aggregation = reference.get("aggregation", "none")
    if aggregation == "mean":
        values = [numeric(v) for v in actual]
        values = [v for v in values if v is not None]
        calculated = float(np.mean(values)) if values else None
        if not same(calculated, expected):
            problems.append(location + ": mean mismatch source=%r mapped=%r" % (calculated, expected))
    elif len(rows) == 1 and element.get('kind') != 'box_summary':
        if not same(actual[0], expected):
            problems.append(location + ": source=%r mapped=%r" % (actual[0], expected))
    elif element.get("kind") == "box_summary":
        values = [numeric(v) for v in actual]
        values = [v for v in values if v is not None]
        for label, quantile in (("q1", 25), ("median", 50), ("q3", 75)):
            calculated = float(np.percentile(values, quantile)) if values else None
            if not same(calculated, element.get(label)):
                problems.append(location + ": %s mismatch" % label)
        if element.get("n") != len(values):
            problems.append(location + ": sample size mismatch")
    else:
        if expected is not None and not all(same(v, expected) for v in actual):
            problems.append(location + ": multi-row value is not explicitly derived")
    return problems


def audit_error(element, df, mapping, key="error"):
    error = element.get(key)
    if not error:
        return []
    column = error.get("column")
    rows = error.get("rows") or []
    if not column or column not in df.columns or not rows:
        return [key + ": missing column or rows"]
    try:
        values = [numeric(df.iloc[int(row)][column]) for row in rows]
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        return [key + ": %s" % exc]
    values = [v for v in values if v is not None]
    expected = numeric(error.get("value"))
    if any(type(row) is not int or row < 0 or row >= len(df) for row in rows):
        return [key + ': out-of-bounds row']
    if column == element.get("source", {}).get("column") and mapping.get("error_type") in ("SD", "SEM") and len(values) > 1:
        calculated = float(np.std(values, ddof=1))
        if mapping["error_type"] == "SEM":
            calculated /= math.sqrt(len(values))
    else:
        if any(not same(v, expected) for v in values):
            return [key + ': inconsistent precomputed errors']
        calculated = values[0] if values else None
    if not same(calculated, expected):
        return ["%s: source=%r mapped=%r" % (key, calculated, expected)]
    return []


def audit_significance(element, df, location):
    significance = element.get("significance")
    if not significance:
        return []
    column = significance.get("column")
    rows = significance.get("rows") or []
    if not column or column not in df.columns or not rows or any(type(row) is not int or row < 0 or row >= len(df) for row in rows):
        return [location + ': significance source missing']
    try:
        actual = [str(df.iloc[int(row)][column]).strip() for row in rows]
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        return [location + ": significance %s" % exc]
    expected = str(significance.get("value")).strip()
    if not actual or any(v != expected for v in actual):
        return [location + ": significance source=%r mapped=%r" %
                (actual[0] if actual else None, expected)]
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--styles", default=os.path.join(os.path.dirname(__file__), "..", "resources", "chart_styles.json"))
    args = ap.parse_args()
    spec = load(os.path.join(args.outdir, "chart_spec.json"))
    mapping = load(os.path.join(args.outdir, "mapping.json"))
    profile = load(os.path.join(args.workdir, "data_profile.json"))
    styles = load(args.styles)
    preset = styles.get(spec.get("style_preset", "single_column_300dpi"), {})
    if mapping.get('error'):
        failure = {'check': 'render', 'status': 'fail', 'reason': mapping['error']}
        with open(os.path.join(args.outdir, 'validation.json'), 'w', encoding='utf8') as handle:
            json.dump({'case_id': mapping.get('case_id'), 'checks': [failure], 'n_fail': 1, 'n_warn': 0}, handle, ensure_ascii=False, indent=2)
        return
    checks = []
    svg_path = os.path.join(args.outdir, "chart.svg")
    svg = ""
    if os.path.exists(svg_path):
        with open(svg_path, encoding="utf-8") as f:
            svg = f.read()
    text_count = len(re.findall(r"<text\b", svg))
    as_path = bool(re.search(r"<glyph|<textPath", svg))
    checks.append({"check": "svg_editable", "status": "pass" if text_count and not as_path else "fail",
                   "text_elements": text_count, "text_as_path": as_path})
    checks.append({"check": "scientific_review", "status": "pass" if spec.get("reviewed") else "fail",
                   "reviewed": bool(spec.get("reviewed"))})

    data_file = mapping.get("data_file")
    df = None
    if data_file:
        try:
            df = load_table(os.path.join(args.materials, data_file), spec.get("sheet_name", 0)).reset_index(drop=True)
        except Exception as exc:
            checks.append({"check": "source_reload", "status": "fail", "reason": str(exc)})
    else:
        checks.append({"check": "source_reload", "status": "fail", "reason": "no source data file"})

    from chart_audit import audit
    checks.extend(audit(mapping, spec, df, profile, args.materials, args.outdir))
    problems = []
    if df is not None:
        for index, element in enumerate(mapping.get("elements", [])):
            location = "element[%d]" % index
            if element.get("source"):
                problems.extend(audit_reference(element["source"], df, element, mapping, location))
            if element.get("x_source"):
                problems.extend(audit_reference(element["x_source"], df, element, mapping, location + ".x"))
            panels = mapping.get('panels', [])
            idx = element.get('panel_index', 0)
            panel = panels[idx] if isinstance(idx, int) and 0 <= idx < len(panels) else mapping
            problems.extend(audit_error(element, df, panel))
            problems.extend(audit_error(element, df, panel, 'x_error'))
            problems.extend(audit_significance(element, df, location))
    checks.append({"check": "source_value_audit", "status": "fail" if problems else ("pass" if df is not None else "fail"),
                   "elements_checked": len(mapping.get("elements", [])), "mismatches": problems[:50],
                   "mismatch_count": len(problems)})
    visible = [e for e in mapping.get("elements", []) if not e.get("skipped_null") and e.get("kind") != "box_summary"]
    checks.append({"check": "nonempty_result", "status": "pass" if visible else "fail",
                   "visible_elements": len(visible),
                   "note": "All-null or empty inputs must not produce a nominally complete blank chart."})

    panel_targets = []
    for panel_override in spec.get("panels") or []:
        merged = dict(spec)
        merged.update({k: v for k, v in panel_override.items() if k != "panels"})
        panel_targets.append(merged)
    if not panel_targets:
        panel_targets = [spec]
    expected_series = []
    series_targets = panel_targets
    for p in series_targets:
        if p.get("series_columns"):
            expected_series.extend(str(v) for v in p["series_columns"])
        elif p.get("series") and df is not None and p["series"] in df.columns:
            expected_series.extend(str(v) for v in df[p["series"]].dropna().unique())
    actual_series = sorted(set(str(e["series"]) for e in mapping.get("elements", [])
                               if e.get("series") is not None and e.get("kind") != "box_summary"))
    missing_series = sorted(set(expected_series) - set(actual_series))
    svg_missing = [label for label in expected_series if html.escape(label) not in svg and label not in svg]
    series_ok = not missing_series and not svg_missing
    checks.append({"check": "legend_vs_series", "status": "pass" if series_ok else "fail",
                   "series_in_data": expected_series, "series_in_mapping": actual_series,
                   "missing_in_mapping": missing_series, "missing_in_svg": svg_missing})

    label_targets = [("panel %s" % chr(65 + i), p) for i, p in enumerate(panel_targets)] \
        if spec.get("panels") else [("chart", spec)]
    label_notes, unit_fail, unit_unknown = [], False, False
    for target_name, p in label_targets:
        if p.get("chart_type") == "pie":
            if not p.get("x") or not p.get("y"):
                unit_fail = True
                label_notes.append("%s pie category/value fields missing" % target_name)
            else:
                label_notes.append("%s pie categories=%s values=%s; axes not applicable" %
                                   (target_name, p.get("x"), p.get("y")))
            continue
        is_wide_heatmap = p.get("chart_type") == "heatmap" and not p.get("row")
        labels = {"x": p.get("x_label") or p.get("x"),
                  "y": p.get("y_label") or p.get("y") or
                  (p.get("x") if is_wide_heatmap else
                   ("Value" if p.get("series_columns") else p.get("row")))}
        for axis, label in labels.items():
            prefix = "%s %s" % (target_name, axis)
            if not label:
                unit_fail = True
                label_notes.append("%s label missing" % prefix)
                continue
            source_column = p.get(axis)
            if is_wide_heatmap and axis == "y":
                source_column = p.get("x")
            source_unit = unit_of(str(source_column)) if isinstance(source_column, str) else None
            label_unit = unit_of(str(label))
            if source_unit and (label_unit != source_unit if label_unit else
                                not re.search(r'(?<![\wµμ])' + re.escape(source_unit) + r'(?![\wµμ])', str(label))):
                unit_fail = True
                label_notes.append("%s unit %r absent from label %r" % (prefix, source_unit, label))
            elif source_unit or label_unit:
                label_notes.append("%s unit=%s" % (prefix, source_unit or label_unit))
            elif (df is not None and isinstance(source_column, str) and source_column in df.columns and
                  not pd.api.types.is_numeric_dtype(df[source_column])):
                label_notes.append("%s categorical axis; unit not applicable" % prefix)
            else:
                unit_unknown = True
                label_notes.append("%s unit not declared in source or reviewed label; confirm from task" % prefix)
    checks.append({"check": "axis_labels_units", "status": "fail" if unit_fail else ("warn" if unit_unknown else "pass"),
                   "details": label_notes})

    error_elements = [e for e in mapping.get("elements", []) if e.get("error") or e.get("x_error")]
    error_specs = panel_targets
    semantics_values = []
    semantics_known = True
    for panel_spec in error_specs:
        if (panel_spec.get("error_type") or panel_spec.get("error_column") or panel_spec.get("error_columns") or
                panel_spec.get("x_error_column") or panel_spec.get("y_error_column")):
            value = panel_spec.get("error_description") or panel_spec.get("error_type") or \
                (mapping.get("error_type") if not spec.get("panels") else None) or \
                "precomputed; meaning requires confirmation"
            semantics_values.append(str(value))
            semantics_known = semantics_known and (value in ("SD", "SEM", "95% CI") or
                                                  bool(panel_spec.get("error_description")))
    if error_elements and not semantics_values:
        semantics_values = [str(mapping.get("error_type") or "precomputed; meaning requires confirmation")]
        semantics_known = False
    semantics = "; ".join(semantics_values) if semantics_values else None
    checks.append({"check": "error_semantics",
                   "status": "pass" if (not error_elements or semantics_known) else "warn",
                   "error_elements": len(error_elements), "semantics": semantics,
                   "note": "Unknown precomputed errors must be defined from the task/source, not guessed."})

    required = ["chart.svg", "chart.png", "chart.pdf"]
    missing_exports = [name for name in required if not os.path.exists(os.path.join(args.outdir, name)) or
                       os.path.getsize(os.path.join(args.outdir, name)) == 0]
    pdf_path = os.path.join(args.outdir, "chart.pdf")
    pdf_valid = False
    if os.path.exists(pdf_path):
        with open(pdf_path, "rb") as f:
            pdf_valid = f.read(5) == b"%PDF-"
    if not pdf_valid and "chart.pdf" not in missing_exports:
        missing_exports.append("chart.pdf(invalid header)")
    checks.append({"check": "required_exports", "status": "pass" if not missing_exports else "fail",
                   "missing_or_invalid": missing_exports})
    if pdf_valid:
        page_size = pdf_page_size(pdf_path)
        physical_width = page_size[0] * 25.4 / 72.0 if page_size else None
        width_match = abs(physical_width - preset.get("width_mm", physical_width)) <= 0.75 \
            if physical_width is not None else None
        checks.append({"check": "pdf_physical_size",
                       "status": "pass" if width_match is True else ("fail" if width_match is False else "warn"),
                       "physical_width_mm": round(physical_width, 3) if physical_width is not None else None,
                       "page_size_pt": page_size, "preset_width_match": width_match})
    png_path = os.path.join(args.outdir, "chart.png")
    if os.path.exists(png_path):
        try:
            from PIL import Image
            with Image.open(png_path) as image:
                width, height = image.size
                dpi = image.info.get("dpi")
                mode = image.mode
            required_width = int(round(preset.get("width_mm", 85) / 25.4 * preset.get("dpi", 300)))
            dpi_value = float(dpi[0]) if dpi else None
            export_ok = width >= required_width - 2 and dpi_value is not None and \
                        abs(dpi_value - preset.get("dpi", 300)) < 1 and \
                        (preset.get("color_space") != "RGB" or mode == "RGB")
            checks.append({"check": "png_export_parameters", "status": "pass" if export_ok else "fail",
                           "pixel_size": [width, height], "required_width": required_width,
                           "dpi_metadata": dpi, "color_mode": mode})
        except Exception as exc:
            checks.append({"check": "png_export_parameters", "status": "warn", "reason": str(exc)})

    snapshot = mapping.get("source_snapshot")
    snapshot_path = os.path.join(args.outdir, snapshot) if snapshot else None
    snapshot_ok = bool(snapshot_path and os.path.exists(snapshot_path))
    if snapshot_ok:
        with open(snapshot_path, "rb") as f:
            snapshot_ok = hashlib.sha256(f.read()).hexdigest() == mapping.get("source_sha256")
    caption_path = os.path.join(args.outdir, "chart_caption.txt")
    caption = ""
    if os.path.exists(caption_path):
        with open(caption_path, encoding="utf-8") as f:
            caption = f.read()
    caption_ok = bool(caption) and (not error_elements or all(value in caption for value in semantics_values))
    checks.append({"check": "reproducibility_package", "status": "pass" if snapshot_ok and caption_ok else "fail",
                   "source_snapshot": snapshot, "snapshot_hash_verified": snapshot_ok,
                   "caption_present": bool(caption), "caption_error_semantics_match": caption_ok})

    font_reports = [r for r in mapping.get("report", []) if r.get("check") == "font"]
    font_warning = any(r.get("warning") for r in font_reports)
    if pdf_valid:
        with open(pdf_path, 'rb') as handle:
            fonts = len(re.findall(rb'/FontFile(?:2|3)?\b',handle.read()))
        checks.append({'check':'pdf_font_embedding','status':'pass' if fonts else 'warn','embedded_font_programs':fonts})
    annotation_warnings = [r for r in mapping.get('report',[]) if r.get('warning') and r.get('check') in ('significance','stacked_error')]
    if annotation_warnings:
        checks.append({'check':'annotation_review','status':'warn','details':annotation_warnings})
    checks.append({"check": "font_fallback", "status": "warn" if font_warning else "pass",
                   "details": font_reports})
    numeric_conversion = [r for r in mapping.get("report", []) if r.get("check") == "numeric_conversion"]
    checks.append({"check": "missing_and_invalid_values", "status": "warn" if numeric_conversion else "pass",
                   "details": numeric_conversion,
                   "note": "Null/nonnumeric glyphs are skipped, never replaced by zero."})
    magnitude = ["%s:%s" % (t["file"], c["column"]) for t in profile.get("tables", [])
                 for c in t.get("columns", []) if c.get("magnitude_warning")]
    checks.append({"check": "magnitude", "status": "warn" if magnitude else "pass", "suspect_columns": magnitude})

    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
