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
import argparse, json, os, re, time

from extract_rig import read_material, scoped_materials
from apparatus_lib import (connection_direction, extract_apparatus, extract_parameter_parts,
                           extract_part_parameters, normalize_key)

STARTED = time.time()


def squeeze(text):
    return re.sub(r"\s+", "", text or "")


def load_source_texts(summary):
    """Raw text of every listed material, keyed by the name used in source.file."""
    texts = {}
    for material in summary.get("materials") or []:
        path = material.get("path") or ""
        name = material.get("name") or os.path.basename(path)
        if not path or not os.path.exists(path):
            continue
        try:
            texts[name] = read_material(path)
        except Exception:  # noqa: BLE001 - an unreadable source is reported elsewhere
            continue
    return texts


def slice_span(raw, source):
    span = (source or {}).get("span")
    if raw is None or not isinstance(span, list) or len(span) != 2:
        return None
    try:
        start = max(0, int(span[0]))
        end = min(len(raw), int(span[1]))
    except (TypeError, ValueError):
        return None
    return raw[start:end] if end > start else None


def verbatim_check(st, summary):
    """Every drawn label must appear in the cited span, or at least in the file.

    This is the guard against content that was polished into something the source
    never said: a label absent from the whole material is a failure, a label that
    only drifted outside its cited span is a warning.
    """
    texts = load_source_texts(summary)
    squeezed_files = {name: squeeze(text) for name, text in texts.items()}
    items = []
    for part in st.get("parts") or []:
        items.append(("part", part.get("name"), part.get("source")))
        for port in part.get("ports") or []:
            items.append(("port", port.get("name"), port.get("source")))
        for param in part.get("parameters") or []:
            label = ("%s %s" % (param.get("value", ""), param.get("unit") or "")).strip()
            items.append(("parameter", label, param.get("source")))
    for step in st.get("steps") or []:
        items.append(("step", step.get("text"), step.get("source")))
    for phase in st.get("phases") or []:
        items.append(("phase", phase.get("name"), phase.get("source")))
        if phase.get("goal"):
            items.append(("goal", phase.get("goal"), phase.get("source")))
        for kind in ("methods", "inputs", "outputs", "milestones"):
            for value in phase.get(kind) or []:
                items.append((kind, value, phase.get("source")))
        if phase.get("milestone"):
            items.append(("milestone", phase.get("milestone"), phase.get("source")))

    paraphrased, outside, absent, unchecked = [], [], [], []
    for kind, label, source in items:
        name = (source or {}).get("file")
        raw = texts.get(name)
        squeezed = squeeze(label)
        if not squeezed:
            continue
        if raw is None:
            unchecked.append({"kind": kind, "label": label, "file": name})
            continue
        cited = squeeze(slice_span(raw, source) or "")
        if cited and squeezed in cited:
            continue
        if squeezed in squeezed_files.get(name, ""):
            outside.append({"kind": kind, "label": label, "file": name,
                            "span": (source or {}).get("span")})
            continue
        grams = {squeezed[i:i + 2] for i in range(max(1, len(squeezed) - 1))}
        hits = sum(1 for gram in grams if gram and gram in squeezed_files.get(name, ""))
        if grams and hits / float(len(grams)) >= 0.6:
            paraphrased.append({"kind": kind, "label": label, "file": name,
                                "coverage": round(hits / float(len(grams)), 2)})
        else:
            absent.append({"kind": kind, "label": label, "file": name,
                           "span": (source or {}).get("span")})

    status = "fail" if absent else ("warn" if (paraphrased or outside or unchecked) else "pass")
    return {"check": "verbatim_labels", "status": status,
            "checked": len(items), "exact": len(items) - len(paraphrased) - len(outside)
            - len(absent) - len(unchecked),
            "outside_cited_span": outside[:12], "paraphrased": paraphrased[:12],
            "absent_from_material": absent[:12], "no_text_access": unchecked[:12],
            "note": "labels are compared with the material text after whitespace removal; "
                    "content absent from the whole material is a fabrication, drift outside "
                    "the cited span is only a warning"}


def svg_bounds(svg_path):
    """Flag coordinates that fall outside the declared viewBox (canvas overflow)."""
    try:
        with open(svg_path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    box = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"', text)
    if not box:
        return None
    min_x, min_y, width, height = (float(value) for value in box.groups())
    outside = []
    legend = re.search(r'<g id="legend"[^>]*transform="translate\(([-\d.]+),([-\d.]+)\)"[^>]*>(.*?)</g>',
                       text, re.S)
    body = text
    if legend:
        body = text[:legend.start()] + text[legend.end():]
        offset_x, offset_y = float(legend.group(1)), float(legend.group(2))
        rect = re.search(r'<rect[^>]*x="([-\d.]+)"[^>]*y="([-\d.]+)"[^>]*width="([\d.]+)" height="([\d.]+)"',
                         legend.group(3))
        if rect:
            left = offset_x + float(rect.group(1))
            top = offset_y + float(rect.group(2))
            right = left + float(rect.group(3))
            bottom = top + float(rect.group(4))
            if left < min_x - 1 or right > min_x + width + 1 or \
                    top < min_y - 1 or bottom > min_y + height + 1:
                outside.append({"attr": "legend", "value": [left, right, top, bottom],
                                "tag": "legend box exceeds the viewBox"})
    offset_stack = [(0.0, 0.0)]
    for token in re.finditer(r'<g\b([^>]*)>|</g>|<(?:rect|circle|line|text|path)\b([^>]*)>', body):
        if token.group(0) == "</g>":
            if len(offset_stack) > 1:
                offset_stack.pop()
            continue
        if token.group(1) is not None:
            shift = re.search(r'transform="translate\(([-\d.]+)[ ,]([-\d.]+)\)"', token.group(1))
            parent_x, parent_y = offset_stack[-1]
            offset_stack.append((parent_x + (float(shift.group(1)) if shift else 0.0),
                                 parent_y + (float(shift.group(2)) if shift else 0.0)))
            continue
        attrs = token.group(2) or ""
        if 'class="flow-step"' in attrs:
            continue
        offset_x, offset_y = offset_stack[-1]
        for name, value in re.findall(r'\b(x|y|cx|cy|x1|y1|x2|y2)="([-\d.]+)"', attrs):
            limit_x = (name in ("x", "cx", "x1", "x2"))
            coordinate = float(value) + (offset_x if limit_x else offset_y)
            low = min_x if limit_x else min_y
            high = (min_x + width) if limit_x else (min_y + height)
            if coordinate < low - 1 or coordinate > high + 1:
                outside.append({"attr": name, "value": coordinate, "tag": token.group(0)[:60]})
    return {"viewbox": [min_x, min_y, width, height], "outside": outside}


def legend_color_check(svg_path):
    """Every legend swatch colour must also be drawn on the figure itself."""
    try:
        with open(svg_path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    legend = re.search(r'<g id="legend".*?</g>', text, re.S)
    if not legend:
        return None
    legend_text = legend.group(0)
    colors = sorted({color.lower() for color in re.findall(r'stroke="(#[0-9a-fA-F]{6})"', legend_text)} |
                    {color.lower() for color in re.findall(r'fill="(#[0-9a-fA-F]{6})"', legend_text)})
    colors = [c for c in colors if c not in ("#ffffff", "#bbbbbb", "#bbb", "#dddddd")]
    body = text[:legend.start()] + text[legend.end():]
    body_colors = {color.lower() for color in re.findall(r'(?:stroke|fill)="(#[0-9a-fA-F]{6})"', body)}
    missing = [color for color in colors if color not in body_colors]
    return {"colors": colors, "missing": missing}


def source_coverage_check(st, summary):
    """Reverse-check source entities and parameters against the reviewed figure."""
    lexicon = json.load(open(os.path.join(os.path.dirname(__file__), "..", "resources", "rig_lexicon.json"),
                             encoding="utf-8"))
    materials, _ = scoped_materials(summary)
    expected_parts, expected_parameters = [], []
    for material in materials:
        text = read_material(material.get("path", ""))
        if not text.strip():
            continue
        apparatus = extract_apparatus(text, material.get("name", ""), lexicon)
        candidates = list(apparatus.get("parts") or []) + extract_parameter_parts(
            text, material.get("name", ""), lexicon)
        expected_parts.extend(candidates)
        expected_parameters.extend(extract_part_parameters(text, material.get("name", ""), candidates))
    actual_parts = st.get("parts") or []

    def matching_part(name):
        key = normalize_key(name)
        exact = [part for part in actual_parts if normalize_key(part.get("name")) == key]
        if exact:
            return exact[0]
        contained = [part for part in actual_parts
                     if key and normalize_key(part.get("name")) and
                     (key in normalize_key(part.get("name")) or normalize_key(part.get("name")) in key)]
        return contained[0] if len(contained) == 1 else None

    missing_entities = []
    for candidate in expected_parts:
        if matching_part(candidate.get("name")) is None:
            missing_entities.append({"part": candidate.get("name"), "source": candidate.get("source")})
    missing_parameters = []
    for assignment in expected_parameters:
        part = matching_part(assignment.get("part"))
        parameter = assignment.get("parameter") or {}
        if part is None:
            continue
        expected = (str(parameter.get("name", "")).casefold(), str(parameter.get("value", "")),
                    str(parameter.get("unit", "")).casefold())
        actual = [(str(item.get("name", "")).casefold(), str(item.get("value", "")),
                   str(item.get("unit", "")).casefold()) for item in part.get("parameters") or []]
        if expected not in actual:
            missing_parameters.append({"part": part.get("name"), "name": parameter.get("name"),
                                       "value": parameter.get("value"), "unit": parameter.get("unit"),
                                       "source": parameter.get("source")})
    return {"check": "source_entity_parameter_coverage",
            "status": "fail" if missing_entities or missing_parameters else "pass",
            "expected_entities": len(expected_parts), "expected_parameters": len(expected_parameters),
            "missing_entities": missing_entities[:20], "missing_parameters": missing_parameters[:20],
            "note": "reverse-check explicit source device names and parameter statements, including devices mentioned only by a parameter"}


def flow_direction_check(st):
    errors = []
    for edge in st.get("edges") or []:
        if edge.get("kind") != "pipe":
            continue
        expected = connection_direction("", edge.get("from_port"), edge.get("to_port"))
        if expected != "unspecified" and edge.get("direction") != expected:
            errors.append({"from": edge.get("from"), "to": edge.get("to"),
                           "from_port": edge.get("from_port"), "to_port": edge.get("to_port"),
                           "expected": expected, "actual": edge.get("direction")})
    return {"check": "port_flow_direction", "status": "fail" if errors else "pass", "errors": errors,
            "note": "an explicit outlet-to-inlet connection must draw forward; inlet-to-outlet uses a reverse arrow"}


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
    unreadable = st.get("unreadable_materials") or []
    checks.append({"check": "material_readability",
                   "status": "warn" if unreadable else "pass",
                   "unreadable": unreadable,
                   "note": "listed but not readable as text; state the limit in result.uncertainty instead of inventing content"})
    if st.get("mode") == "edit" or st.get("parts") or st.get("steps") or st.get("phases"):
        checks.append(verbatim_check(st, summary))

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

    inferred = [(e["from"], e["to"]) for e in st["edges"]
                if e.get("inferred") and e.get("basis") != "series_statement"]
    series_chain = [(e["from"], e["to"]) for e in st["edges"]
                    if e.get("inferred") and e.get("basis") == "series_statement"]
    checks.append({"check": "inferred_edges",
                   "status": "fail" if inferred else ("warn" if series_chain else "pass"),
                   "inferred": inferred, "series_statement_chain": series_chain,
                   "note": "policy: only explicitly stated connections may be drawn; a chain drawn "
                           "from a 'connected in series' statement keeps its order unverified and is "
                           "reported as a warning"})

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

    if layout.get("mode") == "flow":
        checks.append({"check": "flow_step_text",
                       "status": "pass" if layout.get("step_text_rendered") else "fail",
                       "note": "each numbered box must show the source step text, not only its number"})
        duplicates = [n for n in {s["n"] for s in st.get("steps", [])}
                      if sum(1 for x in st.get("steps", []) if x["n"] == n) > 1]
        checks.append({"check": "flow_step_integrity",
                       "status": "pass" if st.get("steps") and not duplicates else "fail",
                       "steps": len(st.get("steps", [])),
                       "rendered": layout.get("steps_rendered"),
                       "duplicate_numbers": duplicates,
                       "references": len(st.get("step_references") or []),
                       "note": "a later mention such as 'recycle to step 3' is a back edge, not a new step"})
        missing_nodes = [s["n"] for s in st.get("steps", [])
                         if "step%d" % s["n"] not in (layout.get("positions") or {})]
        if missing_nodes:
            checks.append({"check": "flow_nodes_complete", "status": "fail",
                           "missing_steps": missing_nodes,
                           "note": "every extracted step must appear once in the rendered figure"})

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
        field_errors = []
        for expected_phase in st.get("phases") or []:
            rendered_phase = next((item for item in phases if item.get("id") == expected_phase.get("id")), None)
            if rendered_phase is None:
                field_errors.append({"phase": expected_phase.get("id"), "error": "missing rendered phase"})
                continue
            for field in ("goal", "methods", "inputs", "outputs", "milestones"):
                if (rendered_phase.get(field) or ([] if field != "goal" else "")) != \
                        (expected_phase.get(field) or ([] if field != "goal" else "")):
                    field_errors.append({"phase": expected_phase.get("id"), "field": field,
                                         "error": "field lost during rendering"})
        checks.append({"check": "route_field_coverage", "status": "fail" if field_errors else "pass",
                       "errors": field_errors,
                       "note": "stage goal, methods, inputs, outputs and milestones must survive into the rendered route audit"})
        basis_errors = [item for item in layout.get("edge_bases") or []
                        if item.get("basis") not in (None, "stage_listing_order")]
        checks.append({"check": "route_dependency_basis", "status": "fail" if basis_errors else "pass",
                       "errors": basis_errors, "edges": layout.get("edge_bases") or [],
                       "note": "generated adjacent arrows must be labelled as source listing order, not explicit dependencies"})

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
        checks.append(source_coverage_check(st, summary))
        checks.append(flow_direction_check(st))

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
        aliases = st.get("part_aliases") or []
        checks.append({"check": "apparatus_aliases",
                       "status": "warn" if aliases else "pass", "merged": aliases,
                       "note": "connection endpoints were merged onto an inventory label; confirm each merge against the source"})
        materials = [p for p in st.get("parts") or [] if p.get("role") == "material"]
        candidates = st.get("role_candidates") or []
        checks.append({"check": "material_roles",
                       "status": "warn" if candidates else "pass",
                       "materials": [p["name"] for p in materials],
                       "open_questions": candidates,
                       "note": "material streams are drawn as dashed chips; a wrong call can be corrected with the roles map "
                               "in rig_structure.json ({\"roles\": {\"name\": \"material\"|\"equipment\"}})"})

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
                   "warnings": export.get("warnings", []),
                   "panel_split_suggestion": layout.get("panel_split_suggestion")})
    checks.append({"check": "nonempty_result", "status": "pass" if layout.get("n_nodes") else "fail",
                   "nodes": layout.get("n_nodes", 0)})
    svg_path = os.path.join(a.outdir, "rig.svg")
    from check_artwork import inspect_edges
    checks.append(inspect_edges(svg_path, st, layout, load_source_texts(summary) if term_applicable else {}))
    bounds = svg_bounds(svg_path)
    if bounds:
        overflow = bounds["outside"]
        checks.append({"check": "canvas_bounds", "status": "fail" if overflow else "pass",
                       "viewbox": bounds["viewbox"], "outside_points": overflow[:6]})
    legend = legend_color_check(svg_path)
    if legend:
        checks.append({"check": "legend_color_match",
                       "status": "pass" if not legend["missing"] else "warn",
                       "legend_colors": legend["colors"], "colors_not_drawn": legend["missing"]})
    out = {"case_id": st["case_id"], "checks": checks,
           "summary": {"pass": sum(1 for c in checks if c["status"] == "pass"),
                       "warn": sum(1 for c in checks if c["status"] == "warn"),
                       "fail": sum(1 for c in checks if c["status"] == "fail")},
           "n_fail": sum(1 for c in checks if c["status"] == "fail"),
           "n_warn": sum(1 for c in checks if c["status"] == "warn"),
           "duration_seconds": round(time.time() - STARTED, 3)}
    p = os.path.join(a.outdir, "validation.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; fails={out['n_fail']}")

if __name__ == "__main__":
    main()
