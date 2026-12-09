#!/usr/bin/env python3
"""Profile data files under --materials into workdir/data_profile.json.

For each CSV/TSV/JSON/XLSX: columns, dtypes, null counts, numeric ranges,
categorical cardinality, unit hints from column names, and a suggested
encoding (x/y/series/facet) per column. Nothing is fabricated: missing
values are counted, not filled.
"""
import argparse, json, os, re, sys

UNIT_RE = re.compile(r"\(([^)]*)\)|（([^）]*)）|_(unit)$", re.I)
NUM_HINT = re.compile(r"(mean|avg|value|count|rate|ratio|conc|表达量|含量|强度|score|height|weight|时间|浓度)", re.I)
CAT_HINT = re.compile(r"(group|type|condition|treatment|class|label|类别|分组|处理|基因|sample|id)", re.I)

def unit_of(col):
    m = UNIT_RE.search(col)
    if m:
        return m.group(1) or m.group(2) or m.group(3)
    return None

def profile_df(name, df):
    cols = []
    for c in df.columns:
        s = df[c]
        numeric = bool(s.dropna().map(lambda v: isinstance(v, (int, float))).all()) and s.dtype != object or \
                  (hasattr(s, "dtype") and str(s.dtype).startswith(("int", "float")))
        n_num = int(s.dropna().shape[0])
        entry = {
            "column": str(c),
            "dtype": str(s.dtype),
            "nulls": int(s.isna().sum()),
            "unit": unit_of(str(c)),
            "role_hint": "series" if NUM_HINT.search(str(c)) else "category" if CAT_HINT.search(str(c)) else "unknown",
        }
        if numeric and n_num:
            vals = s.dropna().astype(float)
            entry.update({"min": float(vals.min()), "max": float(vals.max()),
                          "mean": float(vals.mean()), "n_unique": int(s.nunique())})
            if vals.max() > 0 and vals.min() >= 0 and (vals.max() / max(vals.min(), 1e-12) > 1e4):
                entry["magnitude_warning"] = "value span > 4 orders of magnitude; check units"
        else:
            entry.update({"n_unique": int(s.nunique()),
                          "sample_values": [str(v)[:40] for v in s.dropna().unique()[:8]]})
        cols.append(entry)
    return {"file": name, "n_rows": int(len(df)), "columns": cols}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    summary = json.load(open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8"))
    tables = []
    try:
        import pandas as pd
    except ImportError:
        print("pandas unavailable; write empty profile", file=sys.stderr)
        pd = None
    for m in summary["materials"]:
        if m["kind"] != "data" or pd is None:
            continue
        p = m["path"]; low = p.lower()
        try:
            if low.endswith(".csv"):
                df = pd.read_csv(p)
            elif low.endswith(".tsv"):
                df = pd.read_csv(p, sep="\t")
            elif low.endswith(".json"):
                df = pd.read_json(p)
            elif low.endswith(".xlsx"):
                df = pd.read_excel(p)
            else:
                continue
            tables.append(profile_df(m["name"], df))
        except Exception as e:
            tables.append({"file": m["name"], "error": str(e)})
    out = {"case_id": summary["case_id"], "tables": tables,
           "notes": "values counted, never imputed; magnitude warnings are prompts to verify units"}
    p = os.path.join(a.workdir, "data_profile.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; tables={len(tables)}")

if __name__ == "__main__":
    main()
