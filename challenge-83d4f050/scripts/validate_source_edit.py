#!/usr/bin/env python3
"""Validate an evidence-bound source-preserving SVG edit and its real exports."""
import argparse
import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET

from extract_bio import read_material


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def edit_anchor_check(summary, report):
    documents = {}
    for material in summary.get("materials") or []:
        path = material.get("path") or ""
        text, warning = read_material(path)
        actual_hash = None
        try:
            with open(path, "rb") as handle:
                actual_hash = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            pass
        documents[material.get("name")] = {"text": text, "warning": warning,
                                           "expected": material.get("sha256"), "actual": actual_hash}
    documents["task.md"] = {"text": summary.get("task_text") or ""}
    documents["case.json"] = {"text": summary.get("case_text") or ""}
    errors, verified = [], 0
    for index, operation in enumerate(report.get("operations") or []):
        source = operation.get("source") or {}
        name, span = source.get("file"), source.get("span")
        document = documents.get(name)
        if document is None:
            errors.append({"operation": index, "error": "source-not-listed", "file": name})
            continue
        if document.get("expected") and document.get("actual") and document["expected"] != document["actual"]:
            errors.append({"operation": index, "error": "source-changed-after-parse", "file": name})
        if not document.get("text"):
            errors.append({"operation": index, "error": "source-not-readable", "file": name})
            continue
        if not isinstance(span, list) or len(span) != 2 or any(
                not isinstance(value, int) or isinstance(value, bool) for value in span):
            errors.append({"operation": index, "error": "invalid-span", "file": name})
            continue
        start, end = span
        if start < 0 or end < start or end > len(document["text"]):
            errors.append({"operation": index, "error": "span-out-of-range", "file": name})
            continue
        excerpt = re.sub(r"\s+", " ", document["text"][start:end]).strip()
        kind = operation.get("op")
        detail = operation.get("detail") or {}
        label = (operation.get("text") or detail.get("new")) if kind in ("set_text", "replace_text") else None
        if label and re.sub(r"\s+", " ", str(label)).strip() not in excerpt:
            errors.append({"operation": index, "error": "new-text-not-in-source-span", "file": name})
            continue
        if not excerpt:
            errors.append({"operation": index, "error": "empty-span", "file": name})
            continue
        verified += 1
    return {"check": "edit_source_anchor_integrity", "status": "fail" if errors else "pass",
            "errors": errors, "verified_operations": verified,
            "note": "edit spans must be readable and source-stable; replacement labels must occur in the cited task/material span"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    ap.add_argument("--base-name", default="diagram")
    args = ap.parse_args()
    summary = load(os.path.join(args.workdir, "case_summary.json"))
    report = load(os.path.join(args.outdir, "source_edit_report.json"))
    export = load(os.path.join(args.outdir, args.base_name + ".export_report.json"))
    svg_path = os.path.join(args.outdir, args.base_name + ".svg")
    checks = []
    try:
        ET.parse(svg_path)
        valid = True
        reason = None
    except Exception as exc:
        valid, reason = False, str(exc)
    checks.append({"check": "valid_editable_svg", "status": "pass" if valid else "fail", "reason": reason})
    operations = report.get("operations", [])
    unsourced = [i for i, op in enumerate(operations) if not op.get("source", {}).get("file") or
                 not isinstance(op.get("source", {}).get("span"), list)]
    checks.append({"check": "edit_source_evidence", "status": "pass" if operations and not unsourced else "fail",
                   "operations": len(operations), "unsourced": unsourced})
    checks.append(edit_anchor_check(summary, report))
    preservation = report.get("source_preservation", {})
    original_exists = os.path.exists(os.path.join(args.outdir, "source_original.svg"))
    preserved = original_exists and preservation.get("ids_unchanged") and \
                all(preservation.get("before", {}).get(k) == preservation.get("after", {}).get(k)
                    for k in ("text_nodes", "paths", "lines", "rects"))
    checks.append({"check": "source_preservation", "status": "pass" if preserved else "fail",
                   "original_copy_present": original_exists, "details": preservation})
    if os.path.exists(svg_path):
        text = open(svg_path, encoding="utf-8").read()
        editable = len(re.findall(r"<text\b", text)) > 0
    else:
        editable = False
    checks.append({"check": "editable_text", "status": "pass" if editable else "fail"})
    exports = {e.get("format"): e for e in export.get("exports", [])}
    missing = [fmt for fmt in ("png", "pdf")
               if exports.get(fmt, {}).get("status") != "ok" or
               not os.path.isfile(exports.get(fmt, {}).get("path", "")) or
               os.path.getsize(exports.get(fmt, {}).get("path", "")) == 0]
    checks.append({"check": "required_exports", "status": "pass" if not missing else "fail",
                   "missing_or_failed": missing})
    pdf_export = exports.get("pdf", {})
    if pdf_export.get("status") == "ok":
        width_match = pdf_export.get("preset_width_match")
        checks.append({"check": "pdf_physical_size",
                       "status": "pass" if width_match is True else ("fail" if width_match is False else "warn"),
                       "physical_width_mm": pdf_export.get("physical_width_mm"),
                       "page_size_pt": pdf_export.get("page_size_pt"),
                       "preset_width_match": width_match})
    checks.append({"check": "journal_parameters", "status": "warn" if export.get("warnings") else "pass",
                   "warnings": export.get("warnings", [])})
    out = {"case_id": summary.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
