#!/usr/bin/env python3
"""Independently check biological semantics, provenance, geometry and exports."""
import argparse
import hashlib
import json
import os
import re

from extract_bio import read_material


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def sourced(item):
    source = item.get("source") or {}
    return bool(source.get("file")) and isinstance(source.get("span"), list) and len(source["span"]) == 2


def normalized_text(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", text)


def source_anchor_check(er, summary):
    """Read actual materials and verify every selected scientific anchor."""
    documents = {}
    for material in summary.get("materials") or []:
        name = material.get("name")
        path = material.get("path") or ""
        if not name:
            continue
        text, warning = read_material(path)
        actual_hash = None
        try:
            with open(path, "rb") as handle:
                actual_hash = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            pass
        documents[name] = {"text": text, "warning": warning, "path": path,
                           "expected_hash": material.get("sha256"), "actual_hash": actual_hash}
    for name, key in (("task.md", "task_text"), ("case.json", "case_text")):
        documents[name] = {"text": summary.get(key) or "", "warning": None,
                           "expected_hash": None, "actual_hash": None}
    lexicon = load(os.path.join(os.path.dirname(__file__), "..", "resources", "bio_lexicon.json"))
    errors, hash_errors, verified = [], [], 0

    def verify(source, labels, kind, item_id, require_all=False):
        nonlocal verified
        labels = [str(label) for label in labels if label is not None and str(label).strip()]
        source = source or {}
        name = source.get("file")
        span = source.get("span")
        document = documents.get(name)
        if document is None:
            errors.append({"kind": kind, "item": item_id, "error": "source-not-listed", "file": name})
            return
        expected_hash = document.get("expected_hash")
        actual_hash = document.get("actual_hash")
        if expected_hash and actual_hash and expected_hash != actual_hash:
            hash_errors.append(name + ":changed-after-parse")
        if not document.get("text"):
            errors.append({"kind": kind, "item": item_id, "error": "source-not-readable",
                           "file": name, "detail": document.get("warning")})
            return
        if not isinstance(span, list) or len(span) != 2 or any(
                not isinstance(value, int) or isinstance(value, bool) for value in span):
            errors.append({"kind": kind, "item": item_id, "error": "invalid-span", "file": name})
            return
        start, end = span
        if start < 0 or end < start or end > len(document["text"]):
            errors.append({"kind": kind, "item": item_id, "error": "span-out-of-range", "file": name})
            return
        excerpt = normalized_text(document["text"][start:end])
        if not excerpt:
            errors.append({"kind": kind, "item": item_id, "error": "empty-span", "file": name})
            return
        if require_all:
            missing = [label for label in labels if normalized_text(label) not in excerpt]
            if missing:
                errors.append({"kind": kind, "item": item_id, "error": "value-not-in-span",
                               "file": name, "missing": missing})
                return
        else:
            if not any(normalized_text(label) in excerpt for label in labels):
                errors.append({"kind": kind, "item": item_id, "error": "quote-not-in-span",
                               "file": name, "labels": labels[:6]})
                return
        verified += 1

    selected_entities = [entity for entity in er.get("entities", [])
                         if entity.get("selected", entity.get("kind") != "unit_value")]
    for entity in selected_entities:
        labels = [entity.get("text")] + list(entity.get("aliases") or []) + list(entity.get("case_variants") or [])
        if entity.get("compartment"):
            labels += (lexicon.get("compartments") or {}).get(entity["compartment"], [])
        verify(entity.get("source"), labels, "entity", entity.get("id"))
        if entity.get("compartment"):
            compartment = entity["compartment"]
            words = (lexicon.get("compartments") or {}).get(compartment, [compartment])
            verify(entity.get("compartment_source"), [entity.get("text")] + words,
                   "compartment", entity.get("id"))
    for relation in er.get("relations", []):
        if not relation.get("selected", True):
            continue
        if not relation.get("evidence"):
            errors.append({"kind": "relation", "item": str(relation.get("from_id")) + "→" + str(relation.get("to_id")),
                           "error": "missing-evidence"})
        else:
            verify(relation.get("source"), [relation.get("evidence")], "relation",
                   str(relation.get("from_id")) + "→" + str(relation.get("to_id")))
    for value in er.get("data_values", []):
        if not value.get("selected"):
            continue
        if value.get("evidence"):
            verify(value.get("source"), [value.get("evidence")], "data_value", value.get("id"))
        verify(value.get("source"), [value.get("value"), value.get("unit")],
               "data_value_fields", value.get("id"), require_all=True)
    encoding = er.get("data_encoding") or {}
    for entity_id, value in (encoding.get("values") or {}).items():
        source = (encoding.get("sources") or {}).get(entity_id)
        verify(source, ["%g" % value if isinstance(value, (int, float)) else value],
               "data_encoding", entity_id)
    return {"check": "source_anchor_integrity", "status": "fail" if errors or hash_errors else "pass",
            "errors": errors[:40], "source_hash_errors": sorted(set(hash_errors)),
            "verified_anchors": verified,
            "note": "selected entities, relation evidence, compartments and numeric values must occur inside the actual cited source span; source hashes must not change"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    args = ap.parse_args()
    er = load(os.path.join(args.workdir, "entities_relations.json"))
    summary = load(os.path.join(args.workdir, "case_summary.json"))
    layout = load(os.path.join(args.outdir, "pathway_layout.json"))
    export = load(os.path.join(args.outdir, "pathway.export_report.json"))
    svg_path = os.path.join(args.outdir, "pathway.svg")
    svg = ""
    if os.path.exists(svg_path):
        with open(svg_path, encoding="utf-8") as f:
            svg = f.read()
    checks = []

    selected_entities = [e for e in er.get("entities", [])
                         if e.get("selected", e.get("kind") != "unit_value") and e.get("kind") != "unit_value"]
    selected_relations = [r for r in er.get("relations", []) if r.get("selected", True)]
    text_count = len(re.findall(r"<text\b", svg))
    groups = len(re.findall(r'<g id="(?:nodes|edges|legend|compartments|node-|relation-)', svg))
    checks.append({"check": "editable_svg", "status": "pass" if text_count and groups else "fail",
                   "text_elements": text_count, "semantic_groups": groups})
    checks.append({"check": "nonempty_result", "status": "pass" if selected_entities and layout.get("nodes") else "fail",
                   "selected_entities": len(selected_entities), "drawn_nodes": len(layout.get("nodes", []))})
    checks.append({"check": "scientific_review", "status": "pass" if er.get("reviewed") else "fail",
                   "reviewed": bool(er.get("reviewed"))})

    unresolved = layout.get("unresolved_relations", [])
    checks.append({"check": "relation_coverage", "status": "pass" if selected_relations and not unresolved else "fail",
                   "selected_relations": len(selected_relations), "drawn_relations": len(layout.get("edges", [])),
                   "unresolved": unresolved})
    bad_direction = [r for r in selected_relations
                     if (r.get("type") == "binding" and r.get("direction") != "undirected") or
                     (r.get("type") != "binding" and r.get("direction") != "forward")]
    checks.append({"check": "relation_direction", "status": "pass" if not bad_direction else "fail",
                   "invalid": [{"from": r.get("from"), "to": r.get("to"), "type": r.get("type"),
                                "direction": r.get("direction")} for r in bad_direction]})

    sourced_entities = [e for e in selected_entities if sourced(e)]
    sourced_relations = [r for r in selected_relations if sourced(r)]
    total = len(selected_entities) + len(selected_relations)
    checks.append({"check": "source_coverage", "status": "pass" if total and len(sourced_entities) + len(sourced_relations) == total else "fail",
                   "sourced": len(sourced_entities) + len(sourced_relations), "total": total})
    checks.append(source_anchor_check(er, summary))
    instruction_primary_sources = [e["text"] for e in selected_entities
                                  if (e.get("source") or {}).get("file") in ("task.md", "case.json")]
    checks.append({"check": "material_primary_source", "status": "fail" if instruction_primary_sources else "pass",
                   "entities": instruction_primary_sources,
                   "note": "selected scientific entities must use material evidence as their primary source"})
    ambiguous = [e["text"] for e in selected_entities if e.get("ambiguous") and not e.get("ambiguity_resolved")]
    checks.append({"check": "entity_disambiguation", "status": "pass" if not ambiguous else "fail",
                   "unresolved_gene_protein": ambiguous})
    bad_compartments = []
    for entity in selected_entities:
        if entity.get("compartment"):
            source = entity.get("compartment_source") or {}
            if not source.get("file") or not isinstance(source.get("span"), list):
                bad_compartments.append(entity["text"])
    checks.append({"check": "compartment_evidence", "status": "pass" if not bad_compartments else "fail",
                   "missing_source": bad_compartments,
                   "unspecified": [e["text"] for e in selected_entities if not e.get("compartment")]})

    scope = {item.get("file"): item.get("spans", []) for item in er.get("scope_ranges", [])}
    out_of_scope = []
    for relation in selected_relations:
        source = relation.get("source") or {}
        if source.get("file") in scope:
            start = source.get("span", [None, None])[0]
            if not any(lo <= start < hi for lo, hi in scope[source["file"]]):
                out_of_scope.append(relation.get("evidence"))
    scope_missing = bool(er.get("target_figure")) and not scope and any(
        (r.get("source") or {}).get("file") not in ("case.json", "task.md") for r in selected_relations)
    checks.append({"check": "target_figure_scope", "status": "pass" if not out_of_scope and not scope_missing else "fail",
                   "target": er.get("target_figure"), "out_of_scope": out_of_scope,
                   "target_ranges_not_found": scope_missing})

    encoding = er.get("data_encoding") or {}
    encoding_errors = []
    if encoding:
        selected_ids = {e["id"] for e in selected_entities}
        sources = encoding.get("sources") or {}
        for eid, value in (encoding.get("values") or {}).items():
            if eid not in selected_ids or not isinstance(value, (int, float)):
                encoding_errors.append(eid)
            source = sources.get(eid) or {}
            if not source.get("file") or not isinstance(source.get("span"), list):
                encoding_errors.append(eid + ":source")
    checks.append({"check": "data_encoding", "status": "pass" if not encoding_errors else "fail",
                   "configured": bool(encoding), "errors": encoding_errors})

    overlaps = layout.get("node_overlaps", [])
    checks.append({"check": "node_overlap", "status": "pass" if not overlaps else "fail", "overlaps": overlaps})
    inconsistent_bounds = []
    for node in layout.get("nodes", []):
        bounds = node.get("bounds") or {}
        center = node.get("center") or [None, None]
        expected = [bounds.get("x", 0) + bounds.get("width", 0) / 2.0,
                    bounds.get("y", 0) + bounds.get("height", 0) / 2.0]
        if any(center[i] is None or abs(center[i] - expected[i]) > 0.1 for i in (0, 1)):
            inconsistent_bounds.append(node.get("id"))
    checks.append({"check": "node_geometry_audit", "status": "pass" if not inconsistent_bounds else "fail",
                   "inconsistent_bounds": inconsistent_bounds})
    canvas = layout.get("canvas") or {}
    legend = layout.get("legend_bounds") or {}
    legend_outside = bool(legend) and (legend.get("x", -1) < 0 or legend.get("y", -1) < 0 or
        legend.get("x", 0) + legend.get("width", 0) > canvas.get("width", 0) + 0.1 or
        legend.get("y", 0) + legend.get("height", 0) > canvas.get("height", 0) + 0.1)
    checks.append({"check": "legend_canvas_bounds", "status": "fail" if legend_outside else "pass",
                   "legend_bounds": legend or None})
    parallel_groups = {}
    for edge in layout.get("edges", []):
        key = tuple(sorted((edge.get("from"), edge.get("to"))))
        parallel_groups.setdefault(key, []).append(edge)
    unseparated = [list(key) for key, group in parallel_groups.items()
                   if len(group) > 1 and not any(e.get("feedback") for e in group) and
                   all(not e.get("parallel_offset") for e in group)]
    checks.append({"check": "parallel_edge_separation", "status": "fail" if unseparated else "pass",
                   "unseparated": unseparated})
    crossings = layout.get("straight_edge_crossings")
    checks.append({"check": "edge_crossings", "status": "pass" if crossings == 0 else "warn", "count": crossings})
    edge_nodes = layout.get("edge_node_intersections", [])
    checks.append({"check": "edge_node_intersection", "status": "pass" if not edge_nodes else "fail",
                   "intersections": edge_nodes})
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
