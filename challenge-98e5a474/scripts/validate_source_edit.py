#!/usr/bin/env python3
"""Validate an evidence-bound source-preserving SVG edit and its real exports."""
import argparse
import json
import os
import re
import xml.etree.ElementTree as ET


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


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
    preservation = report.get("source_preservation", {})
    original_exists = os.path.exists(os.path.join(args.outdir, "source_original.svg"))
    preserved = original_exists and preservation.get("ids_unchanged") and \
                all(preservation.get("before", {}).get(k) == preservation.get("after", {}).get(k)
                    for k in ("text_nodes", "paths", "lines", "rects"))
    checks.append({"check": "source_preservation", "status": "pass" if preserved else "fail",
                   "original_copy_present": original_exists, "details": preservation})
    import edit_source
    original = os.path.join(args.outdir, 'source_original.svg')
    plan = load(os.path.join(args.outdir, 'source_edit_plan.json'))
    from verify_evidence import verify_sources
    checks.append(verify_sources(summary, plan=plan))
    work_plan = load(os.path.join(args.workdir, 'source_edit_plan.json'))
    source = next((m for m in summary.get('materials', []) if m['name'] == plan.get('source_file')), {})
    source_ok = bool(source and source.get('sha256') == report.get('source_sha256'))
    checks.append({'check': 'approved_plan_and_original', 'status': 'pass' if source_ok and plan == work_plan else 'fail'})
    try:
        with open(original, encoding='utf-8') as handle:
            replay = handle.read()
        for operation in plan['operations']:
            kind = operation['op']
            if kind not in ('set_attribute', 'set_text', 'replace_text', 'recolor_marker', 'reverse_line'):
                raise ValueError(kind)
            replay, _ = getattr(edit_source, kind)(replay, operation)
        with open(svg_path, encoding='utf-8') as handle:
            matches = replay == handle.read()
        matches = matches and len(plan['operations']) == len(operations) and \
            edit_source.sha256(original) == report.get('source_sha256') and \
            edit_source.sha256(svg_path) == report.get('edited_sha256')
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        matches = False
    from svg_geometry import audit_geometry
    try:
        issues = audit_geometry(original, svg_path, plan)
    except (OSError, ET.ParseError, ValueError, KeyError, ArithmeticError, TypeError) as exc:
        issues = [str(exc)]
    checks.append({'check': 'target_geometry', 'status': 'fail' if issues else 'pass', 'errors': issues})
    checks.append({'check': 'edit_plan_replay', 'status': 'pass' if matches else 'fail',
                   'note': 'Original plus planned changes must reproduce the delivered SVG exactly.'})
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
           "summary": {"pass": sum(1 for c in checks if c["status"] == "pass"),
                       "warn": sum(1 for c in checks if c["status"] == "warn"),
                       "fail": sum(1 for c in checks if c["status"] == "fail")},
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
