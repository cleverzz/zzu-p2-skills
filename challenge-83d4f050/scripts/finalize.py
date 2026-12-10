#!/usr/bin/env python3
"""Assemble honest, self-contained deliverables and populate output_contract."""
import argparse
import datetime
import json
import os


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    summary = load(os.path.join(args.workdir, "case_summary.json"), {})
    er = load(os.path.join(args.workdir, "entities_relations.json"), {})
    export = load(os.path.join(args.outdir, "pathway.export_report.json"), {})
    layout = load(os.path.join(args.outdir, "pathway_layout.json"), {})
    validation = load(os.path.join(args.outdir, "validation.json"), {})
    edit = load(os.path.join(args.outdir, "source_edit_report.json"), {})
    edit_mode = bool(edit)

    if not edit_mode or er:
        with open(os.path.join(args.outdir, "entities_relations.json"), "w", encoding="utf-8") as f:
            json.dump(er, f, ensure_ascii=False, indent=2)
    exports = [os.path.basename(e["path"]) for e in export.get("exports", []) if e.get("status") == "ok"]
    if os.path.exists(os.path.join(args.outdir, "pathway.svg")) and "pathway.svg" not in exports:
        exports.insert(0, "pathway.svg")
    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    fails = validation.get("n_fail", 0)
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
        "entities": [{"id": e.get("id"), "text": e.get("text"), "selected": e.get("selected"),
                      "kind_detail": e.get("kind_detail"), "compartment": e.get("compartment"),
                      "compartment_source": e.get("compartment_source"),
                      "source": e.get("source"), "confidence": e.get("confidence")}
                     for e in er.get("entities", [])],
        "relations": [{"from": r.get("from"), "to": r.get("to"), "type": r.get("type"),
                       "direction": r.get("direction"), "evidence": r.get("evidence"),
                       "evidence_strength": r.get("evidence_strength") or "reported",
                       "source": r.get("source"), "selected": r.get("selected")}
                      for r in er.get("relations", [])],
        "data_values": er.get("data_values", []),
        "data_encoding": er.get("data_encoding"),
        "layout": None if edit_mode else "pathway_layout.json",
        "source_edit": edit or None,
        "exports": export.get("exports", []),
        "reproduction": "Run the relevant generation or source-edit commands in SKILL.md against the same input files; no scientific values are embedded in the renderer.",
    }
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    deliverables = {
        "editable_source": "pathway.svg" if os.path.exists(os.path.join(args.outdir, "pathway.svg")) else None,
        "exports": exports,
        "entities_relations": "source_edit_plan.json" if edit_mode else "entities_relations.json",
        "mapping": "source_edit_report.json" if edit_mode else "entities_relations.json",
        "provenance": "provenance.json",
        "layout": None if edit_mode else "pathway_layout.json",
        "validation": "validation.json",
        "export_report": "pathway.export_report.json",
    }
    if edit_mode:
        deliverables.update({"source_original": "source_original.svg",
                             "edit_plan": "source_edit_plan.json",
                             "mapping": "source_edit_report.json",
                             "source_edit_report": "source_edit_report.json"})
    result = {
        "case_id": summary.get("case_id", "unknown"),
        "status": status,
        "main_result": deliverables["editable_source"],
        "deliverables": deliverables,
        "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
        "source_version": summary.get("source_version", "unspecified"),
        "uncertainty": warnings,
        "change_records": (edit.get("operations", []) if edit_mode else (er.get("change_records") or []) + [
            {"step": "render", "nodes": len(layout.get("nodes", [])), "edges": len(layout.get("edges", []))}
        ]) + [{"step": "export", "successful_formats": exports}],
        "assumptions": [] if edit_mode or er.get("reviewed") else
            ["entities/relations are extraction candidates; agent scientific review (reviewed=true) is required before treating the figure as evidence"],
    }
    values = dict(deliverables)
    values.update({"case_id": result["case_id"], "status": status, "main_result": result["main_result"],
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
