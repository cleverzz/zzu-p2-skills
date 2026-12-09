#!/usr/bin/env python3
"""Infer or merge chart_spec.json from data_profile.json + case task text.

Prefers an existing workdir/chart_spec.json (agent/human-authored; keep it,
only bump revision). Otherwise builds a conservative default:
  chart_type: bar (long-form) | line (time-ish) | heatmap (matrix-like)
  x: first category column; y: first numeric column; series: second category
Writes workdir/chart_spec.json. Inference is a *proposal*; the task statement
overrides it, and the final choice must be recorded in change_records.
"""
import argparse, json, os, re, sys

TIME_HINT = re.compile(r"(time|day|week|month|year|小时|天|周|月|时间)", re.I)

def pick(table):
    cats = [c for c in table["columns"] if "min" not in c and c["nulls"] < table["n_rows"]]
    nums = [c for c in table["columns"] if "min" in c]
    if not nums:
        return None
    wide = not cats and len(nums) >= 2  # wide format: x column + series-per-column
    spec = {"data_file": table["file"], "chart_type": "bar",
            "x": None, "y": None, "series": None, "facet": None}
    if wide:
        xcol = next((c["column"] for c in nums if TIME_HINT.search(c["column"])), nums[0]["column"])
        spec["x"] = xcol
        spec["y"] = nums  # placeholder; series_columns carries the series
        spec["series_columns"] = [c["column"] for c in nums if c["column"] != xcol]
        if TIME_HINT.search(xcol):
            spec["chart_type"] = "line"
    else:
        spec["y"] = nums[0]["column"]
        if cats:
            spec["x"] = cats[0]["column"]
            if len(cats) >= 2 and cats[1]["n_unique"] and cats[1]["n_unique"] <= 12:
                spec["series"] = cats[1]["column"]
        for c in cats:
            if c["column"] and TIME_HINT.search(c["column"]):
                spec["chart_type"] = "line"
                spec["x"] = c["column"]
                break
    # matrix-like: one category + many numerics
    if not wide and len(nums) >= 4:
        spec["chart_type"] = "heatmap"
        spec["y"] = None
    return spec

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--styles", default=None)
    a = ap.parse_args()
    w = a.workdir
    spec_path = os.path.join(w, "chart_spec.json")
    if os.path.exists(spec_path):
        spec = json.load(open(spec_path, encoding="utf-8"))
        spec["revision"] = int(spec.get("revision", 1)) + 1
        json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"kept existing spec, revision={spec['revision']}")
        return
    prof = json.load(open(os.path.join(w, "data_profile.json"), encoding="utf-8"))
    spec = None
    for t in prof["tables"]:
        if t.get("error") or not t.get("n_rows"):
            continue
        spec = pick(t)
        if spec:
            break
    if spec is None:
        spec = {"data_file": None, "chart_type": None, "x": None, "y": None,
                "error": "no plottable table found; agent must author spec manually"}
    spec.setdefault("revision", 1)
    spec["inferred"] = True
    spec["note"] = "inferred default; override per task statement and record in change_records"
    if a.styles and os.path.exists(a.styles):
        styles = json.load(open(a.styles, encoding="utf-8"))
        spec["style_preset"] = "single_column_300dpi" if "single_column_300dpi" in styles else list(styles)[0]
    json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"wrote {spec_path}; type={spec.get('chart_type')}")

if __name__ == "__main__":
    main()
