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


def page_gold(spec, build, validation):
    """Page-level gold standard: claim, evidence and checks per page."""
    detail = {item.get("number"): item for item in (build.get("slides_detail") or [])}
    pages, fails = [], []
    failed = [c for c in validation.get("checks", []) if c.get("status") == "fail"]
    for index, slide in enumerate(spec.get("slides", []), 1):
        pages.append({
            "page": index,
            "role": slide.get("role"),
            "claim": slide.get("title"),
            "points": slide.get("bullets", []),
            "evidence": [{"file": e.get("file"), "span": e.get("span"), "quote": e.get("quote")}
                         for e in (slide.get("evidence") or [])],
            "speaker_notes": bool((slide.get("notes") or "").strip()),
            "figure": (slide.get("image") or {}).get("label") or None,
            "layout": (detail.get(index) or {}).get("layout"),
            "font_pt": (detail.get(index) or {}).get("font_pt"),
        })
    fails = [c.get("check") for c in failed]
    return {"case_id": spec.get("case_id"), "audience": spec.get("audience"),
            "duration_minutes": spec.get("duration_minutes"),
            "requested_slide_count": spec.get("requested_slide_count"),
            "pages": pages, "failed_checks": fails}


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
    figures = load(os.path.join(args.workdir, "figures.json"), {})
    plan = load(os.path.join(args.workdir, "presentation_plan.json"), {})
    qa = load(os.path.join(args.workdir, "qa_prep.json"), {})

    for name in ("presentation_plan.json", "qa_prep.json", "qa_prep.md"):
        source = os.path.join(args.workdir, name)
        if os.path.isfile(source):
            with open(source, "rb") as src, open(os.path.join(args.outdir, name), "wb") as dst:
                dst.write(src.read())

    warnings = [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")]
    if not validation.get('checks') or 'n_fail' not in validation:
        warnings.append({'check': 'validation_required', 'status': 'fail'})
    status = 'partial' if any(c['status']=='fail' for c in warnings) else ('complete_with_warnings' if warnings else 'complete')

    gold = page_gold(spec, build, validation)
    with open(os.path.join(args.outdir, "page_gold.json"), "w", encoding="utf-8") as f:
        json.dump(gold, f, ensure_ascii=False, indent=2)

    result_outline = None
    outline_src = os.path.join(args.workdir, "outline.md")
    if os.path.isfile(outline_src):
        with open(outline_src, encoding="utf-8") as f:
            outline_text = f.read()
        with open(os.path.join(args.outdir, "outline.md"), "w", encoding="utf-8") as f:
            f.write(outline_text)
        result_outline = "outline.md"

    version_path = os.path.join(args.outdir, "version_history.json")
    versions = load(version_path, [])
    if not isinstance(versions, list):
        versions = []
    versions.append({
        "version": len(versions) + 1,
        "created_at": datetime.datetime.utcnow().isoformat() + "Z",
        "mode": "source_edit" if edit else "generate",
        "source": (edit or {}).get("source_file") or build.get("template"),
        "operations": len((edit or {}).get("operations", [])),
        "output_sha256": build.get("output_sha256") or (edit or {}).get("edited_sha256"),
        "slides": build.get("slides") or len(spec.get("slides", [])),
        "render_status": render.get("status"),
        "validation_fails": validation.get("n_fail"),
    })
    with open(version_path, "w", encoding="utf-8") as f:
        json.dump(versions, f, ensure_ascii=False, indent=2)

    exports = [os.path.basename(render["pdf"])] if render.get("pdf") and os.path.isfile(render["pdf"]) else []
    previews = [os.path.join("preview", os.path.basename(p)) for p in render.get("pngs", []) if os.path.isfile(p)]
    deliverables = {"editable_source": "presentation.pptx" if os.path.isfile(os.path.join(args.outdir, "presentation.pptx")) else None,
                    "exports": exports, "previews": previews, "mapping": "slide_map.json",
                    "speaker_notes": "speaker_notes.md", "deck_spec": "deck_spec.json",
                    "outline": result_outline,
                    "page_gold": "page_gold.json", "provenance": "provenance.json",
                    "paper_trace": "paper_trace.json" if os.path.isfile(os.path.join(args.outdir,'paper_trace.json')) else None,
                    "presentation_plan": "presentation_plan.json" if plan else None,
                    "qa_prep": "qa_prep.json" if qa else None,
                    "qa_notes": "qa_prep.md" if qa else None,
                    "validation": "validation.json", "render_report": "render_report.json",
                    "version_history": "version_history.json"}
    if edit:
        deliverables.update({"source_original": "source_original.pptx", "edit_plan": "deck_edit_plan.json",
                             "source_edit_report": "deck_edit_report.json", "deck_diff": "deck_diff.json"})
    provenance = {"case_id": summary.get("case_id"), "source_version": summary.get("source_version"),
                  "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
                  "source_files": [{k: m.get(k) for k in ("name", "sha256", "bytes", "kind")}
                                   for m in summary.get("materials", [])],
                  "template": build, "source_edit": edit or None, "deck_diff": diff or None,
                  "figure_candidates": (figures or {}).get("figures", []) if isinstance(figures, dict) else [],
                  "render": render, "slide_map": "slide_map.json", "page_gold": "page_gold.json",
                  "presentation_plan": plan or None, "qa_prep": qa or None,
                  "reproduction": "Review deck_spec.json and page_gold.json, then run build_deck.py and "
                                  "render_deck.py with the same template and materials."}
    with open(os.path.join(args.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    result = {"case_id": summary.get("case_id", "unknown"), "status": status,
              "main_result": deliverables["editable_source"], "deliverables": deliverables,
              "sources": ["case.json", "task.md"] + [m.get("name") for m in summary.get("materials", [])],
              "uncertainty": warnings,
              "change_records": edit.get("operations", []) if edit else spec.get("change_records", []),
              "page_count": len(spec.get("slides", [])),
              "requested_page_count": spec.get("requested_slide_count"),
              "assumptions": spec.get("assumptions", [])}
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
    print("wrote result.json status=%s pages=%d" % (status, len(spec.get("slides", []))))


if __name__ == "__main__":
    main()
