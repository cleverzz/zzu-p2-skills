#!/usr/bin/env python3
"""Propose a chart spec from the task and data profile; agent review is required."""
import argparse
import json
import os
import re

TIME_HINT = re.compile(r"(time|day|week|month|year|小时|天|周|月|时间)", re.I)
ERROR_HINT = re.compile(r"(?:^|[_\s])(sd|sem|se|std|stderr|ci95|error|err)(?:$|[_\s])|误差|标准差|标准误", re.I)
SIG_HINT = re.compile(r"(?:^|[_\s])(sig|signif|significance|p|pval|p_value|qval|fdr)(?:$|[_\s])|显著性", re.I)
SIG_VALUES = {"ns", "n.s", "n.s.", "*", "**", "***", "****"}


def significance_semantics(column):
    """A significance column holds markers from the source (ns/*/**/***/****).
    We only render what the source provides; we never compute statistics."""
    match = SIG_HINT.search(column)
    return match is not None


def significance_column(table):
    """Detect a source column holding significance markers (ns/*/**/***/****).
    Returns the column name or None; we only render source-provided markers."""
    for c in table["columns"]:
        if "min" in c or c.get("nulls", 0) >= table.get("n_rows", 1):
            continue
        name_hit = SIG_HINT.search(c["column"])
        samples = [str(v).strip().lower() for v in c.get("sample_values", [])]
        value_hit = samples and all(v in SIG_VALUES for v in samples)
        if name_hit or value_hit:
            if value_hit or (name_hit and samples and any(v in SIG_VALUES for v in samples)):
                return c["column"]
    return None


def error_semantics(column):
    match = ERROR_HINT.search(column)
    value = match.group(1).lower() if match and match.group(1) else ""
    if value in ("sd", "std"):
        return "SD"
    if value in ("sem", "se", "stderr"):
        return "SEM"
    if value == "ci95":
        return "95% CI"
    return "precomputed error" if match else None


def wants_mean(text):
    positive = re.search(r"mean|average|均值|平均", text, re.I)
    negated = re.search(
        r"(?:do\s+not|don't|never|not)\s+(?:\w+\s+){0,3}(?:mean|average)|"
        r"aggregation\s+(?:is\s+)?not\s+specified|"
        r"(?:禁止|不得|不要|不可|不能|无需|未指定|未说明).{0,8}(?:mean|average|平均|均值|聚合)|"
        r"不(?:进行|做|允许|要求)?(?:取|计算|使用)?(?:平均|均值)", text, re.I)
    return bool(positive and not negated)


def requested_type(text):
    patterns = [
        ("box", r"箱线图|箱式图|box\s*plot|boxplot"),
        ("heatmap", r"热图|heatmap|heat\s*map"),
        ("pie", r"饼图|pie\s*chart|\bpie\b|扇区"),
        ("scatter", r"散点图|scatter"),
        ("line", r"折线图|曲线图|line\s*chart|line\s*plot"),
        ("bar", r"柱状图|条形图|柱图|bar\s*chart|bar\s*plot"),
    ]
    for name, pattern in patterns:
        if re.search(pattern, text, re.I):
            return name
    return None


JOURNAL_HINTS = [
    ("nature", r"nature|自然"),
    ("cell", r"\bcell(?:\s+(?:press|journal|style|format|single|double)|\s*期刊)|细胞出版社"),
    ("science", r"science|科学杂志"),
]
WIDTH_HINTS = [
    ("double", r"双栏|double\s*column|full\s*width|整栏"),
    ("single", r"单栏|single\s*column"),
]


def requested_journal(text):
    journal = next((name for name, pattern in JOURNAL_HINTS if re.search(pattern, text, re.I)), None)
    if not journal:
        return None
    width = next((w for w, pattern in WIDTH_HINTS if re.search(pattern, text, re.I)), "single")
    key = "%s_%s" % (journal, width)
    aliases = {"nature_single": "nature_single_89mm_300dpi",
               "nature_double": "nature_double_183mm_300dpi",
               "cell_single": "cell_single_85mm_300dpi",
               "cell_double": "double_column_300dpi",
               "science_single": "science_single_58mm_300dpi",
               "science_double": "double_column_300dpi"}
    return aliases.get(key)


def mark_integer_axis(spec, table):
    xcol = spec.get("x")
    column = next((c for c in table["columns"] if c["column"] == xcol), None)
    if column and column.get("dtype", "").startswith("int") and TIME_HINT.search(xcol or ""):
        spec["x_integer"] = True
    return spec


def pick(table, task_text):
    columns = table["columns"]
    nums_all = [c for c in columns if "min" in c]
    nums = [c for c in nums_all if not ERROR_HINT.search(c["column"])]
    errors = [c for c in nums_all if ERROR_HINT.search(c["column"])]
    cats = [c for c in columns if "min" not in c and c["nulls"] < table["n_rows"]]
    sig_detected = significance_column(table)
    if sig_detected:
        cats = [c for c in cats if c["column"] != sig_detected]
    if not nums:
        return None
    explicit = requested_type(task_text)
    mean_text = task_text
    for column in columns:
        mean_text = re.sub(r"(?<!\w)" + re.escape(column["column"]) + r"(?!\w)", " ",
                           mean_text, flags=re.I)
    mean_text = re.sub(r"\b[\w-]*(?:sd|sem|std|stderr|ci95)\b|\b(?:error|err)\b", " ",
                       mean_text, flags=re.I)  # 误差列名（如 mean_sd）不代表聚合请求
    spec = {"data_file": table["file"], "chart_type": explicit or "bar",
            "x": None, "y": None, "series": None, "facet": None,
            "aggregation": "mean" if wants_mean(mean_text) else "none",
            "formats": ["svg", "png", "pdf"], "change_records": []}

    if explicit == "heatmap":
        spec["chart_type"] = "heatmap"
        if len(cats) >= 2:
            row_match = re.search(r"([A-Za-z_][\w]*)\s+as\s+rows|([A-Za-z_][\w]*)\s*(?:作为|为)\s*行", task_text, re.I)
            col_match = re.search(r"([A-Za-z_][\w]*)\s+as\s+columns|([A-Za-z_][\w]*)\s*(?:作为|为)\s*列", task_text, re.I)
            row_name = next((g for g in row_match.groups() if g), None) if row_match else None
            col_name = next((g for g in col_match.groups() if g), None) if col_match else None
            row_cat = next((c for c in cats if c["column"] == row_name), cats[0])
            x_cat = next((c for c in cats if c["column"] == col_name), cats[1] if row_cat is cats[0] else cats[0])
            spec.update({"x": x_cat["column"], "row": row_cat["column"],
                         "heat_value": nums[0]["column"]})
        else:
            spec["x"] = cats[0]["column"] if cats else None
            spec["series_columns"] = [c["column"] for c in nums]
        return mark_integer_axis(spec, table)

    if explicit == "scatter" and len(nums) >= 2:
        spec.update({"x": nums[0]["column"], "y": nums[1]["column"]})
        if cats:
            spec["series"] = cats[0]["column"]
        return mark_integer_axis(spec, table)

    if explicit == "pie":
        if cats:
            spec.update({"x": cats[0]["column"], "y": nums[0]["column"]})
        return mark_integer_axis(spec, table)

    if explicit == "box":
        if cats:
            spec.update({"x": cats[0]["column"], "y": nums[0]["column"]})
            if len(cats) > 1 and cats[1].get("n_unique", 99) <= 12:
                spec["series"] = cats[1]["column"]
            if len(cats) > 2 and cats[2].get("n_unique", 99) <= 6:
                spec["facet"] = cats[2]["column"]
        else:
            spec["series_columns"] = [c["column"] for c in nums]
        return mark_integer_axis(spec, table)

    time_numeric = next((c for c in nums if TIME_HINT.search(c["column"])), None)
    wide = not cats and len(nums) >= 2
    if wide:
        xcol = time_numeric["column"] if time_numeric else nums[0]["column"]
        spec["x"] = xcol
        spec["series_columns"] = [c["column"] for c in nums if c["column"] != xcol]
        spec["y"] = None
        if not explicit and time_numeric:
            spec["chart_type"] = "line"
    else:
        spec["y"] = nums[0]["column"]
        if cats:
            time_cat = next((c for c in cats if TIME_HINT.search(c["column"])), None)
            spec["x"] = (time_cat or cats[0])["column"]
            other_cats = [c for c in cats if c["column"] != spec["x"]]
            if other_cats and other_cats[0].get("n_unique", 99) <= 12:
                spec["series"] = other_cats[0]["column"]
            if len(other_cats) > 1 and other_cats[1].get("n_unique", 99) <= 6:
                spec["facet"] = other_cats[1]["column"]
            if not explicit and (time_cat or time_numeric):
                spec["chart_type"] = "line"
        elif len(nums) >= 2:
            spec["x"] = nums[1]["column"] if nums[0] is time_numeric else nums[0]["column"]
            if spec["x"] == spec["y"] and len(nums) > 1:
                spec["y"] = nums[1]["column"]
        elif len(nums) >= 4:
            spec["chart_type"] = "heatmap"
            spec["series_columns"] = [c["column"] for c in nums]
            spec["y"] = None

    if spec.get("y"):
        yname = spec["y"]
        match = next((c["column"] for c in errors if
                      re.sub(ERROR_HINT, "", c["column"]).strip("_ ") ==
                      re.sub(ERROR_HINT, "", yname).strip("_ ")), None)
        if match is None and len(errors) == 1:
            match = errors[0]["column"]
        if match:
            spec["error_column"] = match
            spec["error_type"] = error_semantics(match)
    if spec.get("series_columns"):
        mapping = {}
        for ycol in spec["series_columns"]:
            base = re.sub(r"[_\s]+$", "", ycol)
            for error in errors:
                ecol = error["column"]
                if ecol.lower().startswith(base.lower() + "_") or ecol.lower().endswith("_" + base.lower()):
                    mapping[ycol] = ecol
                    if error_semantics(ecol):
                        spec["error_type"] = error_semantics(ecol)
        if mapping:
            spec["error_columns"] = mapping
    sig_col = significance_column(table)
    if sig_col and spec.get("chart_type") == "bar":
        spec["significance_column"] = sig_col
        spec.setdefault("change_records", []).append(
            {"revision": spec.get("revision", 1), "action": "inference",
             "note": "significance_column=%s renders source-provided markers only; "
                     "no statistical test is computed or implied" % sig_col})
    if spec.get("chart_type") == "bar" and re.search(r"堆积|堆叠|stacked", task_text, re.I):
        spec["stacked"] = True
        spec.setdefault("change_records", []).append(
            {"revision": spec.get("revision", 1), "action": "inference",
             "note": "stacked bars requested by task text; verify stacking semantics against the source data"})
        if spec.get("y") and not spec.get("series") and not spec.get("series_columns") and len(nums) >= 2:
            spec["series_columns"] = [c["column"] for c in nums]
            spec["y"] = None
    return mark_integer_axis(spec, table)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--styles", default=None)
    args = ap.parse_args()
    spec_path = os.path.join(args.workdir, "chart_spec.json")
    if os.path.exists(spec_path):
        with open(spec_path, encoding="utf-8") as f:
            spec = json.load(f)
        print("kept agent/human-reviewed spec; revision=%s" % spec.get("revision", 1))
        return
    with open(os.path.join(args.workdir, "case_summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    with open(os.path.join(args.workdir, "data_profile.json"), encoding="utf-8") as f:
        profile = json.load(f)
    task_text = (summary.get("task_text") or "") + "\n" + (summary.get("case_text") or "")
    candidates = sorted((t for t in profile["tables"] if not t.get("error") and t.get("n_rows")),
                        key=lambda t: (t["file"] in task_text or os.path.splitext(os.path.basename(t["file"]))[0] in task_text,
                                       sum("min" in c for c in t["columns"]), t["n_rows"]), reverse=True)
    spec = None
    for table in candidates:
        spec = pick(table, task_text)
        if spec:
            break
    if spec is None:
        spec = {"data_file": None, "chart_type": None, "x": None, "y": None,
                "error": "no plottable table found; agent must author chart_spec.json"}
    spec["case_id"] = summary["case_id"]
    spec.setdefault("revision", 1)
    spec["inferred"] = True
    spec["reviewed"] = False
    spec["change_records"] = spec.get("change_records", []) + [
        {"revision": spec["revision"], "action": "inference",
         "note": "Proposal only; agent must verify chart type, fields, units, aggregation and error semantics against the task."}]
    if args.styles and os.path.exists(args.styles):
        with open(args.styles, encoding="utf-8") as f:
            styles = json.load(f)
        journal = requested_journal(task_text)
        if journal and journal in styles:
            spec["style_preset"] = journal
        else:
            spec["style_preset"] = "single_column_300dpi" if "single_column_300dpi" in styles else list(styles)[0]
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    print("wrote %s; type=%s data=%s" % (spec_path, spec.get("chart_type"), spec.get("data_file")))


if __name__ == "__main__":
    main()
