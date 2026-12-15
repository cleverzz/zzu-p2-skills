#!/usr/bin/env python3
"""Assemble graphical-abstract deliverables and populate the original contract."""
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
    summary = load(os.path.join(args.workdir, "case_summary.json"), {})
    spec = load(os.path.join(args.workdir, "abstract_spec.json"), {})
    export = load(os.path.join(args.outdir, "graphical_abstract.export_report.json"), {})
    layout = load(os.path.join(args.outdir, "graphical_abstract_layout.json"), {})
    validation = load(os.path.join(args.outdir, "validation.json"), {})
    edit = load(os.path.join(args.outdir, "source_edit_report.json"), {})
    edit_mode = bool(edit)
    if not edit_mode:
        with open(os.path.join(args.outdir, "abstract_spec.json"), "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)
    exports = [os.path.basename(e["path"]) for e in export.get("exports", []) if e.get("status") == "ok"]
    if os.path.exists(os.path.join(args.outdir, "graphical_abstract.svg")):
        exports.insert(0, "graphical_abstract.svg")
    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    if not validation.get('checks') or 'n_fail' not in validation:
        warnings.append({'check':'validation_required', 'status':'fail'})
    status = 'partial' if any(item['status']=='fail' for item in warnings) else ('complete_with_warnings' if warnings else 'complete')
    provenance = {"case_id": summary.get("case_id", "unknown"),
                  "source_version": summary.get("source_version", "unspecified"),
                  "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
                  "source_files": [{k: m.get(k) for k in ("name", "sha256", "bytes", "kind")}
                                   for m in summary.get("materials", [])],
                  "reviewed": bool(spec.get("reviewed")), "panels": spec.get("panels", []),
                  "layout": None if edit_mode else "graphical_abstract_layout.json",
                  "source_edit": edit or None, "exports": export.get("exports", []),
                  "reproduction": "Run the generation or source-edit commands in SKILL.md against the same source files."}
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)
    deliverables = {"editable_source": "graphical_abstract.svg" if os.path.exists(os.path.join(args.outdir, "graphical_abstract.svg")) else None,
                    "exports": exports, "abstract_spec": "source_edit_plan.json" if edit_mode else "abstract_spec.json",
                    "mapping": "source_edit_report.json" if edit_mode else "abstract_spec.json",
                    "provenance": "provenance.json", "layout": None if edit_mode else "graphical_abstract_layout.json",
                    "validation": "validation.json", "export_report": "graphical_abstract.export_report.json"}
    if edit_mode:
        deliverables.update({"source_original": "source_original.svg", "edit_plan": "source_edit_plan.json",
                             "source_edit_report": "source_edit_report.json"})
    changes = (edit.get("operations", []) if edit_mode else spec.get("change_records", [])) + [
        {"step": "export", "successful_formats": exports}]
    result = {"case_id": summary.get("case_id", "unknown"), "status": status,
              "main_result": deliverables["editable_source"], "deliverables": deliverables,
              "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
              "source_version": summary.get("source_version", "unspecified"),
              "uncertainty": warnings, "change_records": changes, "assumptions": []}
    values = dict(deliverables)
    values.update({k: result[k] for k in ("case_id", "status", "main_result", "sources", "uncertainty", "change_records")})
    contract = summary.get("output_contract")
    fields = list(contract) if isinstance(contract, list) else list(contract.keys()) if isinstance(contract, dict) else []
    missing = []
    for field in fields:
        if field in values:
            result[field] = values[field]
        elif field not in result:
            result[field] = None
            missing.append(field)
    if missing:
        result["uncertainty"].append({"check": "output_contract", "status": "warn", "unmapped_fields": missing})
    with open(os.path.join(args.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("wrote result.json status=%s" % status)


if __name__ == "__main__":
    main()
