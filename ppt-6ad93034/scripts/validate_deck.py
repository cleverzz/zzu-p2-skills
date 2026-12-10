#!/usr/bin/env python3
"""Validate deck structure, source mapping, notes, template and real rendering."""
import argparse
import json
import os
import re
import zipfile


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
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    spec = load(os.path.join(args.workdir, "deck_spec.json"))
    build = load(os.path.join(args.outdir, "deck_build_report.json"))
    render = load(os.path.join(args.outdir, "render_report.json"))
    edit = load(os.path.join(args.outdir, "deck_edit_report.json"))
    diff = load(os.path.join(args.outdir, "deck_diff.json"))
    pptx = os.path.join(args.outdir, "presentation.pptx")
    checks, slides = [], spec.get("slides", [])
    valid_zip = os.path.isfile(pptx) and zipfile.is_zipfile(pptx)
    names = []
    if valid_zip:
        with zipfile.ZipFile(pptx) as z:
            names = z.namelist()
            bad_xml = []
            for name in names:
                if name.endswith((".xml", ".rels")):
                    try:
                        import xml.etree.ElementTree as ET
                        ET.fromstring(z.read(name))
                    except Exception:
                        bad_xml.append(name)
    else:
        bad_xml = ["presentation.pptx"]
    slide_parts = [n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    note_parts = [n for n in names if re.match(r"ppt/notesSlides/notesSlide\d+\.xml$", n)]
    checks.append({"check": "editable_pptx", "status": "pass" if valid_zip and not bad_xml else "fail", "invalid_xml": bad_xml})
    checks.append({"check": "scientific_review", "status": "pass" if spec.get("reviewed") else "fail"})
    expected = spec.get("requested_slide_count")
    count_ok = len(slides) == len(slide_parts) == len(note_parts) and (not expected or len(slides) == expected)
    checks.append({"check": "slide_and_notes_count", "status": "pass" if count_ok else "fail",
                   "spec": len(slides), "pptx": len(slide_parts), "notes": len(note_parts), "requested": expected})
    if edit:
        template_ok = edit.get("master_layout_preserved") and diff.get("template_parts_unchanged")
        checks.append({"check": "template_preservation", "status": "pass" if template_ok else "fail",
                       "master_layout_preserved": edit.get("master_layout_preserved"),
                       "template_parts_unchanged": diff.get("template_parts_unchanged")})
    else:
        checks.append({"check": "template_preservation", "status": "pass" if build.get("master_preserved") and build.get("layouts_preserved") and build.get("theme_preserved") else "fail",
                       "master": build.get("master_preserved"), "layouts": build.get("layouts_preserved"), "theme": build.get("theme_preserved")})
    evidence_errors, note_errors, density_errors, image_errors = [], [], [], []
    retained_images = []
    embedded_media = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
    for index, slide in enumerate(slides, 1):
        if slide.get("role") != "title" and not 1 <= len(slide.get("bullets", [])) <= 5:
            density_errors.append("s%d:bullets" % index)
        if len(slide.get("title", "")) > 100 or sum(len(b) for b in slide.get("bullets", [])) > 650:
            density_errors.append("s%d:text" % index)
        if not slide.get("evidence"):
            evidence_errors.append("s%d" % index)
        for evidence in slide.get("evidence", []):
            if not evidence.get("file") or not isinstance(evidence.get("span"), list):
                evidence_errors.append("s%d" % index)
        notes = re.sub(r"\s+", " ", slide.get("notes", "")).strip()
        bullets = re.sub(r"\s+", " ", " ".join(slide.get("bullets", []))).strip()
        if len(notes) < 10 or notes == bullets:
            note_errors.append("s%d" % index)
        image = slide.get("image") or {}
        if image and not os.path.isfile(os.path.join(args.materials, image.get("path", ""))):
            if edit and embedded_media:
                retained_images.append("s%d" % index)
            else:
                image_errors.append("s%d" % index)
    checks.append({"check": "page_evidence", "status": "pass" if not evidence_errors else "fail", "errors": evidence_errors})
    checks.append({"check": "speaker_notes", "status": "pass" if not note_errors else "fail", "errors": note_errors})
    checks.append({"check": "information_density", "status": "pass" if not density_errors else "fail", "errors": density_errors})
    checks.append({"check": "source_images", "status": "pass" if not image_errors else "fail",
                   "missing": image_errors, "retained_embedded_media": retained_images,
                   "embedded_media_count": len(embedded_media)})
    pngs = render.get("pngs", [])
    render_ok = render.get("status") == "ok" and render.get("pdf") and os.path.isfile(render["pdf"]) and \
                len(pngs) == len(slides) and all(os.path.isfile(p) for p in pngs)
    checks.append({"check": "real_rendering", "status": "pass" if render_ok else "fail",
                   "renderer": render.get("renderer"), "pngs": len(pngs), "errors": render.get("errors", [])})
    visual = render.get("visual_review")
    checks.append({"check": "visual_review", "status": "pass" if visual not in (None, "not_performed_by_script") else "warn",
                   "record": visual})
    if edit:
        edit_ok = os.path.isfile(os.path.join(args.outdir, "source_original.pptx")) and \
                  edit.get("inventory_unchanged") and diff.get("status") == "pass"
        checks.append({"check": "versioned_source_edit", "status": "pass" if edit_ok else "fail",
                       "operations": len(edit.get("operations", [])), "diff_status": diff.get("status"),
                       "unexpected_slides": diff.get("unexpected_slides", [])})
    checks.append({"check": "material_extraction", "status": "warn" if spec.get("extraction_warnings") else "pass",
                   "warnings": spec.get("extraction_warnings", [])})
    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks), "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
