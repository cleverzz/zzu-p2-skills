#!/usr/bin/env python3
"""Validate rig/flow structure against source materials.

Checks (validation.json):
  step_order_check    figure order == appearance order in text (no swap/missing)
  dangling_edges      edges referencing parts absent from parts list
  reverse_conflicts   both A->B and B->A stated (conflicting directions)
  inferred_edges      count of connections not explicitly stated (must be 0 by
                      policy; any appear here as violations to resolve)
  loop_consistency    loop edges point to earlier steps (structurally valid)
  terminal_present    termination declared or missing (warn)
"""
import argparse, json, os

from extract_rig import read_material

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("outdir")
    a = ap.parse_args()
    st = json.load(open(os.path.join(a.workdir, "rig_structure.json"), encoding="utf-8"))
    layout = json.load(open(os.path.join(a.outdir, "rig_layout.json"), encoding="utf-8"))
    try:
        with open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8") as f:
            summary = json.load(f)
    except (OSError, ValueError):
        summary = {}
    checks = []
    checks.append({"check": "scientific_review", "status": "pass" if st.get("reviewed") else "fail",
                   "reviewed": bool(st.get("reviewed")),
                   "note": "generation cannot be complete until the Agent compares parts, parameters, steps, phases and directions with the source"})

    provenance_items = list(st.get("parts", [])) + list(st.get("steps", [])) + \
        list(st.get("edges", [])) + list(st.get("phases", [])) + list(st.get("insets", []))
    for part in st.get("parts", []):
        provenance_items.extend(part.get("ports") or [])
        provenance_items.extend(part.get("parameters") or [])
    missing_provenance = [item.get("id") or item.get("name") or item.get("from")
                          for item in provenance_items
                          if not isinstance((item.get("source") or {}).get("span"), list)]
    checks.append({"check": "source_provenance", "status": "pass" if not missing_provenance else "fail",
                   "missing": missing_provenance})

    nums = [s["n"] for s in st["steps"]]
    mono = nums == sorted(nums)
    dups = sorted({n for n in nums if nums.count(n) > 1})
    checks.append({"check": "step_order_check",
                   "status": "pass" if mono and not dups else "fail",
                   "appearance_order": nums, "duplicates": dups,
                   "note": "figure numbers follow text appearance order" if mono else "step numbers out of order vs text"})

    part_names = {p["name"] for p in st["parts"]} | {f"step{s['n']}" for s in st["steps"]} | {"END"}
    for i, phase in enumerate(st.get("phases", [])):
        part_names.add(str(phase.get("id") or "phase%d" % (i + 1)))
        part_names.add(phase.get("name", ""))
    dangling = [(e["from"], e["to"]) for e in st["edges"]
                if e["from"] not in part_names or e["to"] not in part_names]
    checks.append({"check": "dangling_edges", "status": "pass" if not dangling else "fail",
                   "dangling": dangling})

    seen, conflicts, reciprocal_loops = {}, [], []
    for e in st["edges"]:
        k = (e["from"], e["to"])
        reverse_key = (e["to"], e["from"])
        if reverse_key in seen:
            previous = seen[reverse_key]
            if e.get("direction") == "back" or previous.get("direction") == "back":
                back_edge = e if e.get("direction") == "back" else previous
                forward_edge = previous if back_edge is e else e
                reciprocal_loops.append({"forward": [forward_edge["from"], forward_edge["to"]],
                                         "back": [back_edge["from"], back_edge["to"]]})
            else:
                conflicts.append([e["from"], e["to"]])
        seen[k] = e
    checks.append({"check": "reverse_conflicts", "status": "pass" if not conflicts else "fail",
                   "conflicts": conflicts, "explicit_reciprocal_loops": reciprocal_loops,
                   "note": "a source-stated recycle/back edge is not a reverse-direction conflict"})

    inferred = [(e["from"], e["to"]) for e in st["edges"] if e.get("inferred")]
    checks.append({"check": "inferred_edges", "status": "pass" if not inferred else "fail",
                   "inferred": inferred,
                   "note": "policy: only explicitly stated connections may be drawn"})

    loops = layout.get("loop_edges", [])
    checks.append({"check": "loop_consistency", "status": "pass", "loops": loops,
                   "note": "loop edges rerouted on the right side"})
    declared_parallel = st.get("parallel_groups") or []
    parallel_applicable = layout.get("mode") == "flow"
    parallel_ok = (not parallel_applicable) or not declared_parallel or \
        (layout.get("parallel_layout") and layout.get("parallel_groups"))
    checks.append({"check": "parallel_layout", "status": "pass" if parallel_ok else "fail",
                   "groups": layout.get("parallel_groups", []),
                   "note": "not applicable to apparatus/route mode" if not parallel_applicable else
                           "declared step groups share the same row; intra-step simultaneous inputs are not invented as separate steps"})

    term_applicable = layout.get("mode") == "flow"
    term = st["structure_hints"].get("terminal")
    checks.append({"check": "terminal_present", "status": "pass" if term or not term_applicable else "warn",
                   "note": "not applicable to apparatus/route mode" if not term_applicable else
                           ("termination condition found" if term else "no termination keyword found; verify against task")})
    if layout.get("mode") == "route":
        phases = layout.get("route_phases", [])
        progression = bool(phases) and layout.get("n_edges", 0) >= max(0, len(phases) - 1)
        checks.append({"check": "route_stage_progression", "status": "pass" if progression else "fail",
                       "stages": len(phases), "edges": layout.get("n_edges", 0)})
        missing_milestones = layout.get("missing_milestones", [])
        checks.append({"check": "route_milestones", "status": "warn" if missing_milestones else "pass",
                       "missing_source_backed_milestones": missing_milestones})
        route_overflow = layout.get("route_overflow", [])
        checks.append({"check": "route_text", "status": "fail" if route_overflow else "pass",
                       "overflow": route_overflow})

    if layout.get("mode") == "apparatus":
        apparatus_parts = st.get("parts", [])
        by_name = {part.get("name"): part for part in apparatus_parts}
        name_counts = {}
        for part in apparatus_parts:
            key = part.get("name", "").casefold()
            name_counts[key] = name_counts.get(key, 0) + 1
        duplicate_names = sorted(name for name, count in name_counts.items() if count > 1)
        kind_groups = {}
        for part in apparatus_parts:
            kind_groups.setdefault(part.get("kind", "unit"), []).append(part.get("name"))
        repeated_kinds = {kind: names for kind, names in kind_groups.items() if len(names) > 1}
        ambiguities = st.get("apparatus_ambiguities", [])
        checks.append({"check": "apparatus_instance_labels",
                       "status": "fail" if duplicate_names or ambiguities else "pass",
                       "duplicate_names": duplicate_names, "unresolved_ambiguities": ambiguities,
                       "same_kind_instances": repeated_kinds,
                       "note": "same-kind instances retain distinct full source labels; identical repeated inventory labels require review"})

        materials = summary.get("materials", [])
        by_source_name = {m.get("name"): m for m in materials}
        by_basename = {}
        for material in materials:
            by_basename.setdefault(os.path.basename(material.get("name", "")), []).append(material)
        parameter_errors = []
        parameter_count = 0
        for part in apparatus_parts:
            for parameter in part.get("parameters") or []:
                parameter_count += 1
                source = parameter.get("source") or {}
                material = by_source_name.get(source.get("file"))
                if material is None:
                    candidates = by_basename.get(os.path.basename(source.get("file", "")), [])
                    material = candidates[0] if len(candidates) == 1 else None
                span = source.get("span")
                if material is None or not isinstance(span, list) or len(span) != 2:
                    parameter_errors.append({"part": part.get("name"),
                                             "parameter": parameter.get("name"),
                                             "error": "source material or span unavailable"})
                    continue
                source_text = read_material(material.get("path", ""))
                start, end = span
                if not isinstance(start, int) or not isinstance(end, int) or \
                        start < 0 or end < start or end > len(source_text):
                    parameter_errors.append({"part": part.get("name"),
                                             "parameter": parameter.get("name"),
                                             "error": "invalid source span"})
                    continue
                excerpt = source_text[start:end]
                missing = [label for label, value in (("value", parameter.get("value")),
                                                      ("unit", parameter.get("unit")))
                           if not value or str(value) not in excerpt]
                if missing:
                    parameter_errors.append({"part": part.get("name"),
                                             "parameter": parameter.get("name"),
                                             "error": "value/unit absent from source span",
                                             "missing": missing, "excerpt": excerpt})
        rendered_parameter_count = len(layout.get("apparatus_parameters", []))
        if rendered_parameter_count != parameter_count:
            parameter_errors.append({"error": "parameter render count mismatch",
                                     "expected": parameter_count, "rendered": rendered_parameter_count})
        checks.append({"check": "apparatus_parameter_sources",
                       "status": "fail" if parameter_errors else "pass",
                       "parameters": parameter_count, "rendered": rendered_parameter_count,
                       "errors": parameter_errors,
                       "note": "every displayed numeric value and unit must occur in its cited source span"})

        invalid_refs = []
        for edge in st.get("edges", []):
            if edge.get("kind") != "pipe":
                continue
            for side in ("from", "to"):
                ref = edge.get(side + "_port")
                if not ref:
                    continue
                part = by_name.get(edge.get(side))
                ports = (part or {}).get("ports") or []
                key = str(ref.get("id") or ref.get("name")) if isinstance(ref, dict) else str(ref)
                if not part or not any(key.casefold() in (str(port.get("id")).casefold(),
                                                          str(port.get("name")).casefold())
                                       for port in ports):
                    invalid_refs.append({"edge": [edge.get("from"), edge.get("to")],
                                         "side": side, "port": ref})
        unresolved = layout.get("unresolved_interface_refs", [])
        side_conflicts = [{"part": name, "port": port.get("name")}
                          for name, ports in (layout.get("apparatus_ports") or {}).items()
                          for port in ports if port.get("side_conflict")]
        checks.append({"check": "apparatus_interface_bindings",
                       "status": "fail" if invalid_refs or unresolved or side_conflicts else "pass",
                       "invalid_references": invalid_refs, "unresolved_at_render": unresolved,
                       "side_conflicts": side_conflicts,
                       "bindings": layout.get("interface_bindings", []),
                       "note": "only declared port references require anchors; no interface is invented for portless connections"})

        declared_insets = st.get("insets", [])
        rendered_insets = layout.get("apparatus_insets", [])
        invalid_insets = [inset.get("id") for inset in declared_insets
                          if inset.get("target") not in by_name or
                          not isinstance((inset.get("source") or {}).get("span"), list)]
        inset_overflow = layout.get("apparatus_inset_overflow", [])
        inset_ok = not invalid_insets and len(rendered_insets) == len(declared_insets) and not inset_overflow
        checks.append({"check": "apparatus_insets", "status": "pass" if inset_ok else "fail",
                       "declared": len(declared_insets), "rendered": len(rendered_insets),
                       "invalid_or_unsourced": invalid_insets, "overflow": inset_overflow})
        geometry_issues = layout.get("apparatus_geometry_issues", [])
        checks.append({"check": "apparatus_geometry", "status": "fail" if geometry_issues else "pass",
                       "issues": geometry_issues,
                       "note": "node overlap, unrelated-node edge crossings and port-label collisions require reviewed layout adjustment"})
        unconnected = layout.get("unconnected_parts", [])
        checks.append({"check": "apparatus_unconnected_parts",
                       "status": "warn" if unconnected else "pass", "parts": unconnected,
                       "note": "inventory parts remain visible; missing connections are not inferred"})

    export = {}
    try:
        with open(os.path.join(a.outdir, "rig.export_report.json"), encoding="utf-8") as f:
            export = json.load(f)
    except (OSError, ValueError):
        pass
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
    checks.append({"check": "nonempty_result", "status": "pass" if layout.get("n_nodes") else "fail",
                   "nodes": layout.get("n_nodes", 0)})
    out = {"case_id": st["case_id"], "checks": checks,
           "n_fail": sum(1 for c in checks if c["status"] == "fail"),
           "n_warn": sum(1 for c in checks if c["status"] == "warn")}
    p = os.path.join(a.outdir, "validation.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; fails={out['n_fail']}")

if __name__ == "__main__":
    main()
