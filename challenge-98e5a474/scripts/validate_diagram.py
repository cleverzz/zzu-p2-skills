#!/usr/bin/env python3
"""Independently check diagram structure, provenance, geometry and exports."""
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
    er = load(os.path.join(args.workdir, "entities_relations.json"))
    layout = load(os.path.join(args.outdir, "diagram_layout.json"))
    export = load(os.path.join(args.outdir, "diagram.export_report.json"))
    svg_path = os.path.join(args.outdir, "diagram.svg")
    svg = ""
    if os.path.exists(svg_path):
        with open(svg_path, encoding="utf-8") as f:
            svg = f.read()
    checks = []

    text_count = len(re.findall(r"<text\b", svg))
    groups = len(re.findall(r'<g id="(?:nodes|edges|legend|node-|relation-)', svg))
    checks.append({"check": "editable_svg", "status": "pass" if text_count and groups else "fail",
                   "text_elements": text_count, "semantic_groups": groups})

    selected_entities = [e for e in er.get("entities", [])
                         if e.get("selected", e.get("kind") != "unit_value") and e.get("kind") != "unit_value"]
    selected_relations = [r for r in er.get("relations", []) if r.get("selected", True)]
    unresolved = layout.get("unresolved_relations", [])
    checks.append({"check": "relation_coverage", "status": "pass" if not unresolved else "fail",
                   "selected_relations": len(selected_relations),
                   "drawn_relations": len(layout.get("edges", [])),
                   "unresolved": unresolved})

    sourced_entities = [e for e in selected_entities if e.get("source", {}).get("file") and
                        isinstance(e.get("source", {}).get("span"), list)]
    sourced_relations = [r for r in selected_relations if r.get("source", {}).get("file") and
                         isinstance(r.get("source", {}).get("span"), list)]
    total = len(selected_entities) + len(selected_relations)
    sourced = len(sourced_entities) + len(sourced_relations)
    checks.append({"check": "source_coverage", "status": "pass" if total and sourced == total else "fail",
                   "sourced": sourced, "total": total})

    overlaps = layout.get("node_overlaps", [])
    checks.append({"check": "node_overlap", "status": "pass" if not overlaps else "fail",
                   "overlaps": overlaps})
    crossings = layout.get("straight_edge_crossings")
    checks.append({"check": "edge_crossings", "status": "pass" if crossings == 0 else "warn",
                   "count": crossings})

    exports = {e.get("format"): e for e in export.get("exports", [])}
    missing = [fmt for fmt in ("png", "pdf") if exports.get(fmt, {}).get("status") != "ok"]
    checks.append({"check": "required_exports", "status": "pass" if not missing else "fail",
                   "missing_or_failed": missing})
    if exports.get("png", {}).get("status") == "ok":
        checks.append({"check": "png_geometry", "status": "pass",
                       "pixel_size": exports["png"].get("pixel_size"),
                       "dpi_metadata": exports["png"].get("dpi_metadata"),
                       "color_mode": exports["png"].get("color_mode")})
    checks.append({"check": "journal_parameters", "status": "warn" if export.get("warnings") else "pass",
                   "warnings": export.get("warnings", [])})
    extraction_warnings = er.get("extraction_warnings", [])
    checks.append({"check": "material_extraction", "status": "warn" if extraction_warnings else "pass",
                   "warnings": extraction_warnings})

    out = {"case_id": er.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
