#!/usr/bin/env python3
"""Finalize presentation artifacts with honest status and original output fields."""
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
    spec = load(os.path.join(args.workdir, "deck_spec.json"), {})
    build = load(os.path.join(args.outdir, "deck_build_report.json"), {})
    render = load(os.path.join(args.outdir, "render_report.json"), {})
    validation = load(os.path.join(args.outdir, "validation.json"), {})
    edit = load(os.path.join(args.outdir, "deck_edit_report.json"), {})
    diff = load(os.path.join(args.outdir, "deck_diff.json"), {})
    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    status = "partial" if validation.get("n_fail", 0) else ("complete_with_warnings" if warnings else "complete")
    exports = [os.path.basename(render["pdf"])] if render.get("pdf") and os.path.isfile(render["pdf"]) else []
    previews = [os.path.join("preview", os.path.basename(p)) for p in render.get("pngs", []) if os.path.isfile(p)]
    provenance = {"case_id": summary.get("case_id"), "source_version": summary.get("source_version"),
                  "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
                  "source_files": [{k: m.get(k) for k in ("name", "sha256", "bytes", "kind")} for m in summary.get("materials", [])],
                  "template": build, "source_edit": edit or None, "deck_diff": diff or None,
                  "render": render, "slide_map": "slide_map.json",
                  "reproduction": "Review deck_spec.json, then run build_deck.py and render_deck.py with the same template and materials."}
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)
    deliverables = {"editable_source": "presentation.pptx" if os.path.isfile(os.path.join(args.outdir, "presentation.pptx")) else None,
                    "exports": exports, "previews": previews, "mapping": "slide_map.json", "speaker_notes": "speaker_notes.md",
                    "deck_spec": "deck_spec.json", "provenance": "provenance.json", "validation": "validation.json",
                    "render_report": "render_report.json"}
    if edit:
        deliverables.update({"source_original": "source_original.pptx", "edit_plan": "deck_edit_plan.json",
                             "source_edit_report": "deck_edit_report.json", "deck_diff": "deck_diff.json"})
    if os.path.isfile(os.path.join(args.outdir, "version_history.json")):
        deliverables["version_history"] = "version_history.json"
    result = {"case_id": summary.get("case_id", "unknown"), "status": status, "main_result": deliverables["editable_source"],
              "deliverables": deliverables, "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
              "uncertainty": warnings, "change_records": edit.get("operations", []) if edit else spec.get("change_records", []), "assumptions": []}
    values = dict(deliverables)
    values.update({k: result[k] for k in ("case_id", "status", "main_result", "sources", "uncertainty", "change_records")})
    contract = summary.get("output_contract")
    fields = list(contract) if isinstance(contract, list) else list(contract.keys()) if isinstance(contract, dict) else []
    missing = []
    for field in fields:
        if field in values:
            result[field] = values[field]
        elif field not in result:
            result[field] = None; missing.append(field)
    if missing:
        result["uncertainty"].append({"check": "output_contract", "status": "warn", "unmapped_fields": missing})
    with open(os.path.join(args.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("wrote result.json status=%s" % status)


if __name__ == "__main__":
    main()
