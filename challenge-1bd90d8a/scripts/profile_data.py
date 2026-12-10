#!/usr/bin/env python3
"""Profile source tables without imputing, converting or dropping values."""
import argparse
import json
import os
import re
import sys

UNIT_RE = re.compile(r"\(([^)]*)\)|（([^）]*)）|\[([^]]*)\]|【([^】]*)】")
CAT_HINT = re.compile(r"(group|type|condition|treatment|class|label|类别|分组|处理|基因|sample|id|replicate|重复)", re.I)


def unit_of(column):
    match = UNIT_RE.search(column)
    if match:
        return next((x for x in match.groups() if x), None)
    return None


def sniff_csv(path, encoding):
    """Detect comma/semicolon/tab/pipe separators from the header line."""
    with open(path, encoding=encoding, newline="") as f:
        header = f.readline()
    candidates = [",", ";", "\t", "|"]
    counts = {sep: header.count(sep) for sep in candidates}
    best = max(counts, key=lambda s: counts[s])
    return best if counts[best] > 0 else ","


def load_table(path, sheet_name=0):
    import pandas as pd
    low = path.lower()
    if low.endswith(".csv"):
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return pd.read_csv(path, encoding=encoding, sep=sniff_csv(path, encoding))
            except (UnicodeDecodeError, UnicodeError):
                continue
        return pd.read_csv(path, encoding="latin-1", sep=sniff_csv(path, "latin-1"))
    if low.endswith(".tsv"):
        return pd.read_csv(path, sep="\t", encoding="utf-8-sig")
    if low.endswith(".json"):
        return pd.read_json(path)
    if low.endswith(".xlsx"):
        return pd.read_excel(path, sheet_name=sheet_name)
    raise ValueError("unsupported table format: %s" % path)


def profile_df(name, df, sha256=None):
    import pandas as pd
    columns = []
    for column in df.columns:
        series = df[column]
        numeric = pd.api.types.is_numeric_dtype(series)
        nonnull = series.dropna()
        entry = {
            "column": str(column), "dtype": str(series.dtype),
            "nulls": int(series.isna().sum()), "unit": unit_of(str(column)),
            "role_hint": "category" if CAT_HINT.search(str(column)) else ("value" if numeric else "unknown"),
        }
        if numeric and len(nonnull):
            values = nonnull.astype(float)
            entry.update({"min": float(values.min()), "max": float(values.max()),
                          "mean": float(values.mean()), "n_unique": int(series.nunique())})
            positive = values[values > 0]
            if len(positive) and float(positive.max()) / float(positive.min()) > 1e4:
                entry["magnitude_warning"] = "positive values span >4 orders of magnitude; verify units/scale"
        else:
            converted = pd.to_numeric(nonnull, errors="coerce")
            if len(nonnull) and int(converted.notna().sum()) == len(nonnull):
                entry["numeric_coercion_candidate"] = True
            entry.update({"n_unique": int(series.nunique()),
                          "sample_values": [str(v)[:80] for v in nonnull.unique()[:8]]})
        columns.append(entry)
    return {"file": name, "sha256": sha256, "n_rows": int(len(df)), "columns": columns}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "case_summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    tables = []
    try:
        import pandas  # noqa: F401
    except ImportError:
        print("pandas unavailable; no table can be profiled", file=sys.stderr)
    else:
        for material in summary.get("materials", []):
            if material.get("kind") != "data":
                continue
            try:
                df = load_table(material["path"])
                tables.append(profile_df(material["name"], df, material.get("sha256")))
            except Exception as exc:
                tables.append({"file": material["name"], "error": str(exc)})
    out = {"case_id": summary["case_id"], "tables": tables,
           "notes": "Nulls are counted, not imputed. Numeric-looking strings are candidates, not silently converted."}
    path = os.path.join(args.workdir, "data_profile.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; tables=%d" % (path, len(tables)))


if __name__ == "__main__":
    main()
