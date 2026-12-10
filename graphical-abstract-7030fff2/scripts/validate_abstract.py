#!/usr/bin/env python3
"""Check graphical-abstract science coverage, layout, sources and real exports."""
import argparse
import json
import os
import re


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
    args = ap.parse_args()
    spec = load(os.path.join(args.workdir, "abstract_spec.json"))
    layout = load(os.path.join(args.outdir, "graphical_abstract_layout.json"))
    export = load(os.path.join(args.outdir, "graphical_abstract.export_report.json"))
    svg_path = os.path.join(args.outdir, "graphical_abstract.svg")
    svg = open(svg_path, encoding="utf-8").read() if os.path.exists(svg_path) else ""
    claims = [c for p in spec.get("panels", []) for c in p.get("claims", []) if c.get("selected")]
    checks = []
    checks.append({"check": "editable_svg", "status": "pass" if re.search(r"<text\b", svg) and 'id="panel-' in svg else "fail",
                   "text_elements": len(re.findall(r"<text\b", svg))})
    checks.append({"check": "nonempty_result", "status": "pass" if claims and layout.get("claims") else "fail",
                   "selected_claims": len(claims), "drawn_claims": len(layout.get("claims", []))})
    checks.append({"check": "scientific_review", "status": "pass" if spec.get("reviewed") else "fail"})
    checks.append({"check": "four_part_story", "status": "pass" if not layout.get("empty_roles") else "fail",
                   "empty_roles": layout.get("empty_roles", [])})
    unsourced = [c.get("id") for c in claims if not (c.get("source") or {}).get("file") or
                 not isinstance((c.get("source") or {}).get("span"), list)]
    checks.append({"check": "source_coverage", "status": "pass" if claims and not unsourced else "fail",
                   "unsourced": unsourced})
    scope = {s.get("file"): s.get("spans", []) for s in spec.get("scope_ranges", [])}
    outside = []
    for claim in claims:
        source = claim.get("source") or {}
        if source.get("file") in scope:
            start = source.get("span", [None, None])[0]
            if not any(lo <= start < hi for lo, hi in scope[source["file"]]):
                outside.append(claim.get("id"))
    missing_scope = bool(spec.get("target_figure")) and not scope and any(
        (c.get("source") or {}).get("file") not in ("case.json", "task.md") for c in claims)
    checks.append({"check": "target_scope", "status": "pass" if not outside and not missing_scope else "fail",
                   "outside": outside, "target_ranges_not_found": missing_scope})
    checks.append({"check": "text_and_canvas", "status": "pass" if not layout.get("overflow") else "fail",
                   "overflow": layout.get("overflow", [])})
    overfilled = [p.get("role") for p in spec.get("panels", []) if len([c for c in p.get("claims", []) if c.get("selected")]) > 4]
    checks.append({"check": "information_density", "status": "pass" if not overfilled else "fail", "panels_over_four_claims": overfilled})
    exports = {e.get("format"): e for e in export.get("exports", [])}
    missing = [fmt for fmt in ("png", "pdf") if exports.get(fmt, {}).get("status") != "ok" or
               not os.path.isfile(exports.get(fmt, {}).get("path", "")) or
               os.path.getsize(exports.get(fmt, {}).get("path", "")) == 0]
    checks.append({"check": "required_exports", "status": "pass" if not missing else "fail", "missing_or_failed": missing})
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
    checks.append({"check": "material_extraction", "status": "warn" if spec.get("extraction_warnings") else "pass",
                   "warnings": spec.get("extraction_warnings", [])})
    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
