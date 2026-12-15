#!/usr/bin/env python3
"""Assemble honest, self-contained deliverables and populate output_contract."""
import argparse
import datetime
import json
import os
import time

STARTED = time.time()


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def source_label(source):
    source = source or {}
    span = source.get("span")
    version = source.get("version")
    tag = "[%s,%s)" % (span[0], span[1]) if isinstance(span, list) and len(span) == 2 else ""
    if version and version != "unspecified":
        return "%s %s %s" % (source.get("file", "?"), tag, version)
    return ("%s %s" % (source.get("file", "?"), tag)).strip() or str(source.get("file") or "unspecified")


def write_mapping(path, er):
    """Human-readable element-to-source table for independent review."""
    rows = ["# 图元—来源对照 / Element to source map", "",
            "每行给出图面元素、它在材料中的名称/数值与所引来源区间；未列出的元素不属于本次交付。", "",
            "| 元素 | 类型 | 内容 | 来源 |", "|---|---|---|---|"]
    for part in er.get("parts", []):
        rows.append("| %s | 部件 | %s（%s） | %s |" %
                    (part.get("id", part.get("name")), str(part.get("name", "")).replace("|", "/"),
                     part.get("kind", "unit"), source_label(part.get("source"))))
        for port in part.get("ports") or []:
            rows.append("| %s | 接口 | %s.%s（%s） | %s |" %
                        (port.get("id", port.get("name")), str(part.get("name", "")).replace("|", "/"),
                         str(port.get("name", "")).replace("|", "/"), port.get("side", "unspecified"),
                         source_label(port.get("source"))))
        for parameter in part.get("parameters") or []:
            rows.append("| %s | 参数 | %s = %s %s | %s |" %
                        (parameter.get("id"), str(parameter.get("name", "")).replace("|", "/"),
                         parameter.get("value"), parameter.get("unit"),
                         source_label(parameter.get("source"))))
    for step in er.get("steps", []):
        rows.append("| step%s | 步骤 | %s | %s |" %
                    (step.get("n"), str(step.get("text", "")).replace("|", "/"),
                     source_label(step.get("source"))))
    for phase in er.get("phases", []):
        rows.append("| %s | 阶段 | %s；目标：%s；方法：%s；输入：%s；输出：%s；里程碑：%s | %s |" %
                    (phase.get("id"), str(phase.get("name", "")).replace("|", "/"),
                     str(phase.get("goal") or "—").replace("|", "/"),
                     "; ".join(map(str, phase.get("methods") or [])) or "—",
                     "; ".join(map(str, phase.get("inputs") or [])) or "—",
                     "; ".join(map(str, phase.get("outputs") or [])) or "—",
                     "; ".join(map(str, phase.get("milestones") or [])) or "—",
                     source_label(phase.get("source"))))
    for edge in er.get("edges", []):
        arrow = {'reverse': '←', 'unspecified': '—'}.get(edge.get('direction', 'unspecified'), '→')
        rows.append("| %s%s%s | %s | %s（%s） | %s |" %
                    (str(edge.get("from")).replace("|", "/"), arrow, str(edge.get("to")).replace("|", "/"),
                     edge.get("kind"), ' '.join(filter(None, [edge.get('condition'), edge.get('verb')])), edge.get("direction", "unspecified"),
                     source_label(edge.get("source"))))
    for inset in er.get("insets", []):
        rows.append("| %s | 局部放大 | 目标：%s | %s |" %
                    (inset.get("id"), str(inset.get("target")).replace("|", "/"),
                     source_label(inset.get("source"))))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(rows) + "\n")


def element_coverage(er, layout, edit_mode, export, outdir):
    """Map the six contract elements to the artifact that carries each one."""
    mode = "source_edit" if edit_mode else (layout or {}).get("mode")
    svg_path = os.path.join(outdir, "rig.svg")
    try:
        with open(svg_path, encoding="utf-8") as f:
            svg_text = f.read()
    except OSError:
        svg_text = ""
    entities = len(er.get("parts") or []) + len(er.get("steps") or []) + len(er.get("phases") or [])
    parameters = sum(len(p.get("parameters") or []) for p in er.get("parts") or [])
    exports = [e for e in (export or {}).get("exports", []) if e.get("status") == "ok"]
    coverage = {}
    if edit_mode:
        coverage["scientific_entities"] = {"status": "covered",
                                           "evidence": "source_edit_report.json#operations"}
        coverage["spatial_relations"] = {"status": "preserved",
                                         "evidence": "only the planned attributes changed; geometry untouched"}
        coverage["data_encoding"] = {"status": "not_applicable",
                                     "reason": "the edited source carries no data encoding of its own"}
    else:
        coverage["scientific_entities"] = (
            {"status": "covered", "count": entities, "evidence": "rig_structure.json + mapping.md"}
            if entities else {"status": "absent", "reason": "no part, step or phase could be sourced"})
        coverage["spatial_relations"] = (
            {"status": "covered", "evidence": "rig_layout.json#positions and SVG interface anchors"}
            if svg_text else {"status": "absent", "reason": "no rendered SVG"})
        coverage["data_encoding"] = (
            {"status": "covered", "count": parameters, "evidence": "parts[].parameters with value+unit+source"}
            if parameters else
            {"status": "not_applicable", "reason": "the material states no numeric parameter for this figure"})
    coverage["legend"] = ({"status": "covered", "evidence": "rig.svg#legend"}
                          if 'id="legend"' in svg_text else
                          {"status": "absent", "reason": "no legend group in the SVG"})
    coverage["editable_source"] = ({"status": "covered", "evidence": "rig.svg with real <text> elements and one <g> per element"}
                                   if "<text" in svg_text else
                                   {"status": "absent", "reason": "no <text> elements"})
    coverage["export_formats"] = ({"status": "covered", "formats": [e["format"] for e in exports]}
                                  if exports else
                                  {"status": "absent", "reason": "no export succeeded; see rig.export_report.json"})
    coverage["mode"] = mode
    return coverage


def export_detail(export):
    """Per-file export facts, so a reviewer can re-check size, dpi and vector status."""
    detail = []
    for entry in (export or {}).get("exports", []):
        item = {"format": entry.get("format"), "path": os.path.basename(entry.get("path") or ""),
                "status": entry.get("status"), "renderer": entry.get("renderer")}
        for key in ("pixel_size", "dpi_metadata", "color_mode", "vector_verified",
                    "page_size_pt", "physical_width_mm", "preset_width_match", "compression",
                    "embedded_font_programs", "text_selectable"):
            if entry.get(key) is not None:
                item[key] = entry[key]
        path = entry.get("path") or ""
        if path and os.path.exists(path):
            item["bytes"] = os.path.getsize(path)
        detail.append(item)
    return {"files": detail,
            "scaled_min_font_pt": (export or {}).get("scaled_min_font_pt"),
            "scaled_min_line_pt": (export or {}).get("scaled_min_line_pt"),
            "fonts": (export or {}).get("fonts", {}).get("stacks", []),
            "warnings": (export or {}).get("warnings", [])}


def runtime_report(layout, export, outdir):
    """Stage timings recorded by the scripts, plus this finalize pass."""
    stages = {}
    if layout and layout.get("duration_seconds") is not None:
        stages["render"] = layout["duration_seconds"]
    if export and export.get("duration_seconds") is not None:
        stages["export"] = export["duration_seconds"]
    validation = load(os.path.join(outdir, "validation.json"), {}) or {}
    if validation.get("duration_seconds") is not None:
        stages["validate"] = validation["duration_seconds"]
    stages["finalize"] = round(time.time() - STARTED, 3)
    return {"seconds_by_stage": stages, "total_seconds": round(sum(stages.values()), 3)}


def build_caption(er, layout):
    """One-sentence description generated from the actual drawing, not from prose."""
    mode = (layout or {}).get("mode")
    parts = er.get("parts") or []
    steps = er.get("steps") or []
    phases = er.get("phases") or []
    edges = er.get("edges") or []
    insets = er.get("insets") or []
    if mode == "apparatus":
        pipes = [e for e in edges if e.get("kind") == "pipe"]
        fittings = [e for e in edges if e.get("kind") == "assembly"]
        directed = sum(1 for e in pipes if e.get("direction") in ("forward", "reverse", "back"))
        params = sum(len(p.get("parameters") or []) for p in parts)
        streams = [p for p in parts if p.get("role") == "material"]
        equipment = len(parts) - len(streams)
        return ("实验装置图：%d 个部件、%d 条材料明示的连接（%d 条材料说明流向）、%d 条装配关系、"
                "%d 项参数、%d 个局部放大、%d 条物料流；材料未说明的管路不绘制。" %
                (equipment, len(pipes), directed, len(fittings), params, len(insets), len(streams)))
    if mode == "flow":
        groups = (layout or {}).get("parallel_groups") or []
        loops = (layout or {}).get("loop_edges") or []
        terminal = any(node == "END" for node in ((layout or {}).get("positions") or {}))
        return ("工艺流程图：%d 个编号步骤（编号顺序与原文一致）、%d 组并行支路、%d 条回流、终止节点%s。" %
                (len(steps), len(groups), len(loops), "已标注" if terminal else "材料未声明"))
    if mode == "route":
        milestones = sum(len(p.get("milestones") or []) for p in phases)
        if edges:
            return ("技术路线图：%d 个阶段、%d 条阶段推进关系、%d 个来源明示的里程碑。" %
                    (len(phases), len(edges), milestones))
        return ("技术路线图：%d 个阶段按来源顺序自左向右推进、%d 个来源明示的里程碑；"
                "阶段推进关系由相邻顺序表达，未补画材料未声明的依赖。" %
                (len(phases), milestones))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    summary = load(os.path.join(args.workdir, "case_summary.json"), {})
    er = load(os.path.join(args.workdir, "rig_structure.json"), {})
    export = load(os.path.join(args.outdir, "rig.export_report.json"), {})
    layout = load(os.path.join(args.outdir, "rig_layout.json"), {})
    validation = load(os.path.join(args.outdir, "validation.json"), {})
    edit = load(os.path.join(args.outdir, "source_edit_report.json"), {})
    edit_mode = bool(edit)

    if not edit_mode and 'rendered_edges' in layout:
        er['candidate_edges'] = er.get('edges', [])
        er['edges'] = layout['rendered_edges']
    if not edit_mode or er:
        with open(os.path.join(args.outdir, "rig_structure.json"), "w", encoding="utf-8") as f:
            json.dump(er, f, ensure_ascii=False, indent=2)
    exports = [os.path.basename(e["path"]) for e in export.get("exports", []) if e.get("status") == "ok"]
    if os.path.exists(os.path.join(args.outdir, "rig.svg")) and "rig.svg" not in exports:
        exports.insert(0, "rig.svg")
    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    if not validation.get('checks') or 'n_fail' not in validation:
        warnings.append({'check': 'validation_required', 'status': 'fail', 'note': 'Run validation before finalizing.'})
    fails = validation.get('n_fail', 0) or any(c['status'] == 'fail' for c in warnings)
    status = "partial" if fails else ("complete_with_warnings" if warnings else "complete")

    source_files = []
    for material in summary.get("materials", []):
        item = {"name": material.get("name"), "sha256": material.get("sha256"),
                "bytes": material.get("bytes"), "kind": material.get("kind")}
        source_files.append(item)
    provenance = {
        "case_id": summary.get("case_id", "unknown"),
        "source_version": summary.get("source_version", "unspecified"),
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "source_files": source_files,
        "reviewed": bool(er.get("reviewed")),
        "parts": er.get("parts", []),
        "steps": er.get("steps", []),
        "phases": er.get("phases", []),
        "relations": er.get("edges", []),
        "insets": er.get("insets", []),
        "apparatus_ambiguities": er.get("apparatus_ambiguities", []),
        "part_aliases": er.get("part_aliases", []),
        "step_references": er.get("step_references", []),
        "material_scope": er.get("material_scope", {}),
        "parallel_groups": er.get("parallel_groups", []),
        "layout": None if edit_mode else "rig_layout.json",
        "source_edit": edit or None,
        "exports": export.get("exports", []),
        "reproduction": "Run the relevant generation or source-edit commands in SKILL.md against the same input files; no scientific values are embedded in the renderer.",
    }
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    deliverables = {
        "editable_source": "rig.svg" if os.path.exists(os.path.join(args.outdir, "rig.svg")) else None,
        "exports": exports,
        "rig_structure": "source_edit_plan.json" if edit_mode else "rig_structure.json",
        "mapping": "source_edit_report.json" if edit_mode else "mapping.md",
        "element_mapping": "source_edit_report.json" if edit_mode else "mapping.md",
        "provenance": "provenance.json",
        "layout": None if edit_mode else "rig_layout.json",
        "validation": "validation.json",
        "export_report": "rig.export_report.json",
    }
    if edit_mode:
        deliverables.update({"source_original": "source_original.svg",
                             "edit_plan": "source_edit_plan.json",
                             "mapping": "source_edit_report.json",
                             "source_edit_report": "source_edit_report.json"})
        if os.path.exists(os.path.join(args.outdir, "svg_inspection.json")):
            deliverables["svg_inspection"] = "svg_inspection.json"
    if not edit_mode:
        write_mapping(os.path.join(args.outdir, "mapping.md"), er)
    caption = build_caption(er, layout) if not edit_mode else None
    result = {
        "case_id": summary.get("case_id", "unknown"),
        "status": status,
        "main_result": deliverables["editable_source"],
        "caption": caption,
        "deliverables": deliverables,
        "figure_summary": {
            "mode": "source_edit" if edit_mode else layout.get("mode"),
            "parts": sum(1 for p in er.get("parts", []) if p.get("role") != "material"),
            "materials": sum(1 for p in er.get("parts", []) if p.get("role") == "material"),
            "steps": len(er.get("steps", [])),
            "phases": len(er.get("phases", [])),
            "edges": len(er.get("edges", [])),
            "insets": len(er.get("insets", [])),
            "operations": len(edit.get("operations", [])) if edit_mode else 0,
            "legend": "included" if os.path.exists(os.path.join(args.outdir, "rig.svg")) else None,
            "editable_text": "real <text> elements; one <g> per part/step/stage",
        },
        "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
        "source_version": summary.get("source_version", "unspecified"),
        "source_versions": er.get("source_versions") or {},
        "element_coverage": element_coverage(er, layout, edit_mode, export, args.outdir),
        "exports_detail": export_detail(export),
        "runtime_seconds": runtime_report(layout, export, args.outdir),
        "uncertainty": warnings,
        "change_records": (edit.get("operations", []) if edit_mode else (er.get("change_records") or []) + [
            {"step": "render", "nodes": layout.get("n_nodes", 0), "edges": layout.get("n_edges", 0),
             "parallel_groups": layout.get("parallel_groups", [])}
        ]) + [{"step": "export", "successful_formats": exports}],
        "assumptions": [],
    }
    values = dict(deliverables)
    values.update({"case_id": result["case_id"], "status": status, "main_result": result["main_result"],
                   "caption": caption, "element_mapping": deliverables.get("element_mapping"),
                   "sources": result["sources"], "uncertainty": result["uncertainty"],
                   "change_records": result["change_records"]})
    contract = summary.get("output_contract")
    fields = list(contract) if isinstance(contract, list) else list(contract.keys()) if isinstance(contract, dict) else []
    missing_contract = []
    for field in fields:
        if field in values:
            result[field] = values[field]
        elif field not in result:
            result[field] = None
            missing_contract.append(field)
    if missing_contract:
        result["uncertainty"].append({"check": "output_contract", "status": "warn",
                                      "unmapped_fields": missing_contract})
    with open(os.path.join(args.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("wrote result.json status=%s" % status)


if __name__ == "__main__":
    main()
