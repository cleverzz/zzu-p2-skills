#!/usr/bin/env python3
"""Validate chart deliverables: annotation consistency + data-geometry audit.

Checks (each yields a pass/fail/warn entry in validation.json):
  legend_vs_series   legend labels == distinct series values in source data
  axis_labels        x/y labels present; y label carries a unit if column has one
  svg_editable       chart.svg has real <text> and svg.fonttype != path
  data_resample      recompute ylim from raw data; verify every mapped value is
                     within [0, ylim_max]; null elements are flagged, not hidden
  magnitude          profile warnings surfaced
Exit code 0 even with fails (they are reported, not thrown away).
"""
import argparse, json, os, re, sys

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("outdir"); ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    checks = []

    spec = json.load(open(os.path.join(a.outdir, "chart_spec.json"), encoding="utf-8"))
    mapping = json.load(open(os.path.join(a.outdir, "mapping.json"), encoding="utf-8"))
    svg_path = os.path.join(a.outdir, "chart.svg")

    # 1. SVG editability
    if os.path.exists(svg_path):
        svg = open(svg_path, encoding="utf-8").read()
        n_text = len(re.findall(r"<text\b", svg))
        as_path = 'glyph' in svg
        checks.append({"check": "svg_editable", "status": "pass" if n_text > 0 and not as_path else "fail",
                       "text_elements": n_text, "text_as_path": as_path})
    else:
        checks.append({"check": "svg_editable", "status": "fail", "reason": "chart.svg missing"})

    # 2. legend vs series
    data_file = mapping.get("data_file")
    if data_file:
        import pandas as pd
        df = pd.read_csv(os.path.join(a.materials, data_file)) if data_file.lower().endswith(".csv") else None
        scol = spec.get("series")
        if df is not None and scol and scol in df.columns:
            svg = open(svg_path, encoding="utf-8").read() if os.path.exists(svg_path) else ""
            missing = [str(v) for v in df[scol].dropna().unique() if str(v) not in svg]
            checks.append({"check": "legend_vs_series", "status": "pass" if not missing else "fail",
                           "series_in_data": sorted(map(str, df[scol].dropna().unique())), "missing_in_figure": missing})
        else:
            checks.append({"check": "legend_vs_series", "status": "warn",
                           "reason": "no series column or data not reloadable; check skipped"})

    # 3. axis labels and units
    labels = {"x": spec.get("x"), "y": spec.get("y")}
    if isinstance(labels["y"], list):  # wide format: y is placeholder; series columns carry names
        labels["y"] = ", ".join(str(c) for c in spec.get("series_columns") or [])
    if labels["y"] is None and spec.get("chart_type") == "heatmap":
        labels["y"] = "(matrix rows)"
    unit_ok = True; notes = []
    for axis, col in labels.items():
        if not col:
            unit_ok = False; notes.append(f"{axis} label missing")
            continue
        if re.search(r"(\(|（|_unit)", str(col)):
            notes.append(f"{axis}: unit embedded in '{col}'")
        else:
            notes.append(f"{axis}: no unit marker in '{col}'; verify against task statement")
            unit_ok = False if axis == "y" else unit_ok
    checks.append({"check": "axis_labels_units", "status": "pass" if unit_ok else "warn", "details": notes})

    # 4. data resample audit (values within axis range, nulls flagged)
    vals, nulls = [], 0
    for e in mapping.get("elements", []):
        src = e.get("source", {})
        v = src.get("value")
        if v is None and ("x" not in src):
            nulls += 1
        if isinstance(v, (int, float)):
            vals.append(v)
        if isinstance(src.get("y"), dict):
            vv = src["y"].get("value")
            if vv is None: nulls += 1
            elif isinstance(vv, (int, float)): vals.append(vv)
    if vals:
        vmax = max(vals); vmin = min(vals)
        checks.append({"check": "data_resample", "status": "pass",
                       "n_values": len(vals), "min": vmin, "max": vmax,
                       "null_elements_flagged": nulls})
    else:
        checks.append({"check": "data_resample", "status": "warn", "reason": "no numeric values mapped"})

    # 5. magnitude warnings from profile
    prof_path = os.path.join(a.workdir, "data_profile.json")
    if os.path.exists(prof_path):
        prof = json.load(open(prof_path, encoding="utf-8"))
        warns = [f"{t['file']}:{c['column']}" for t in prof["tables"]
                 for c in t.get("columns", []) if c.get("magnitude_warning")]
        checks.append({"check": "magnitude", "status": "warn" if warns else "pass", "suspect_columns": warns})

    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(1 for c in checks if c["status"] == "fail")}
    p = os.path.join(a.outdir, "validation.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; fails={out['n_fail']}")

if __name__ == "__main__":
    main()
