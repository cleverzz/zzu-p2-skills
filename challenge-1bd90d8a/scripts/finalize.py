#!/usr/bin/env python3
"""Write provenance and a result whose contract fields contain actual values."""
import argparse
import datetime
import json
import os


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)
    summary = load(os.path.join(args.workdir, "case_summary.json")) or {}
    spec = load(os.path.join(args.outdir, "chart_spec.json")) or {}
    mapping = load(os.path.join(args.outdir, "mapping.json")) or {}
    validation = load(os.path.join(args.outdir, "validation.json")) or {}
    edit = load(os.path.join(args.outdir, "source_edit_report.json")) or {}
    edit_mode = bool(edit)
    exports = [name for name in ("chart.svg", "chart.png", "chart.pdf", "chart.tiff")
               if os.path.exists(os.path.join(args.outdir, name))]
    fails = validation.get("n_fail", 0)
    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    if not validation.get('checks') or 'n_fail' not in validation:
        fails += 1
        warnings.append({'check': 'validation_required', 'status': 'fail', 'reason': 'Missing validation report'})
    if mapping.get('error') and not any(c.get('check') == 'render' for c in warnings):
        fails += 1
        warnings.append({"check": "render", "status": "fail", "reason": mapping["error"]})
    status = "partial" if fails else ("complete_with_warnings" if warnings else "complete")
    provenance = {
        "case_id": summary.get("case_id", "unknown"),
        "source_version": summary.get("source_version", "unspecified"),
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "data_file": mapping.get("data_file") or edit.get("source_file"),
        "data_sha256": mapping.get("source_sha256") or edit.get("source_sha256"),
        "source_files": [{"name": m.get("name"), "sha256": m.get("sha256"), "bytes": m.get("bytes")}
                         for m in summary.get("materials", [])],
        "spec_revision": spec.get("revision"),
        "reviewed": bool(spec.get("reviewed")),
        "elements_mapped": len(mapping.get("elements", [])),
        "renderer": "source-preserving SVG edit" if edit_mode else "matplotlib",
        "source_edit": edit or None,
        "style_preset": spec.get("style_preset"),
        "aggregation": mapping.get("aggregation"),
        "error_semantics": spec.get("error_description") or mapping.get("error_type"),
        "reproduction": "Use the same /input and the relevant generation or source-edit commands in SKILL.md; all encodings and edits are recorded.",
    }
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    deliverables = {
        "editable_source": "chart.svg" if "chart.svg" in exports else None,
        "exports": exports,
        "chart_spec": "source_edit_plan.json" if edit_mode else "chart_spec.json",
        "mapping": "source_edit_report.json" if edit_mode else "mapping.json",
        "validation": "validation.json",
        "provenance": "provenance.json",
    }
    if edit_mode:
        deliverables.update({"source_original": "source_original.svg",
                             "edit_plan": "source_edit_plan.json",
                             "source_edit_report": "source_edit_report.json",
                             "export_report": "chart.export_report.json"})
    else:
        deliverables.update({"caption": "chart_caption.txt",
                             "source_data": mapping.get("source_snapshot")})
    result = {
        "case_id": summary.get("case_id", "unknown"),
        "status": status,
        "main_result": deliverables["editable_source"],
        "deliverables": deliverables,
        "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
        "source_version": summary.get("source_version", "unspecified"),
        "uncertainty": warnings,
        "change_records": (edit.get("operations", []) if edit_mode else (spec.get("change_records") or []) + [
            {"revision": spec.get("revision"), "action": "render", "exports": exports,
             "elements": len(mapping.get("elements", []))}]),
        "assumptions": ["Chart type/encoding inferred by rules and requires agent review"] if spec.get("inferred") and not spec.get("reviewed") else [],
    }
    values = dict(deliverables)
    values.update({"case_id": result["case_id"], "status": status, "main_result": result["main_result"],
                   "sources": result["sources"], "uncertainty": result["uncertainty"],
                   "change_records": result["change_records"]})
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
