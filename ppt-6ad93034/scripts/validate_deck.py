#!/usr/bin/env python3
"""Validate deck structure, source mapping, template use, numbers and rendering."""
import argparse
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"

TASK_LEAK = re.compile(r"(create exactly|exactly \d+ (?:slides?|pages?)|using template\.pptx|"
                       r"template\.pptx|output_contract|case\.json|task\.md|"
                       r"生成\s*\d+\s*页|使用\s*template)", re.I)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def numbers(text):
    return set(token.replace(",", "") for token in re.findall(r"\d+(?:\.\d+)?", text or ""))


def figure_key(value):
    match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", str(value or ""), re.I)
    return "figure %d%s" % (int(match.group(1)), match.group(2).lower()) if match else str(value or "").strip().lower()


def measurements(text):
    pattern = r"\d+(?:\.\d+)?\s*(?:mg/mL|µg/mL|ug/mL|mg|µg|ug|ng|kg|g|mM|uM|µM|nM|pM|mL|µL|uL|h|hr|hours?|min|minutes?|s|sec|seconds?|°C|%|fold|x)"
    return set(re.sub(r"\s+", "", token).casefold() for token in re.findall(pattern, text or "", re.I))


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
    names, bad_xml, empty_bodies, duplicate_ids = [], [], [], []
    if valid_zip:
        with zipfile.ZipFile(pptx) as z:
            names = z.namelist()
            for name in names:
                if not name.endswith((".xml", ".rels")):
                    continue
                try:
                    root = ET.fromstring(z.read(name))
                except Exception:
                    bad_xml.append(name)
                    continue
                if not name.startswith("ppt/slides/slide"):
                    continue
                for index, body in enumerate(root.iter("{%s}txBody" % P)):
                    if body.find("{%s}p" % A) is None:
                        empty_bodies.append("%s#%d" % (name, index))
                ids = [node.get("id") for node in root.iter("{%s}cNvPr" % P)]
                if len(ids) != len(set(ids)):
                    duplicate_ids.append(name)
    else:
        bad_xml = ["presentation.pptx"]
    slide_parts = [n for n in names if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    note_parts = [n for n in names if re.match(r"ppt/notesSlides/notesSlide\d+\.xml$", n)]

    schema_ok = valid_zip and not bad_xml and not empty_bodies and not duplicate_ids
    checks.append({"check": "editable_pptx", "status": "pass" if schema_ok else "fail",
                   "invalid_xml": bad_xml, "empty_text_bodies": empty_bodies,
                   "duplicate_shape_ids": duplicate_ids,
                   "note": "an empty p:txBody or duplicate cNvPr id makes PowerPoint reject the whole package"})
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
        template_ok = build.get("master_preserved") and build.get("layouts_preserved") and build.get("theme_preserved")
        checks.append({"check": "template_preservation", "status": "pass" if template_ok else "fail",
                       "master": build.get("master_preserved"), "layouts": build.get("layouts_preserved"),
                       "theme": build.get("theme_preserved")})

    evidence_errors, note_errors, density_warnings, image_errors = [], [], [], []
    numeric_errors, measurement_errors, leak_errors, quote_missing, placeholders = [], [], [], [], []
    figure_binding_errors = []
    retained_images = []
    embedded_media = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]

    for index, slide in enumerate(slides, 1):
        bullets = [str(b) for b in slide.get("bullets") or []]
        if slide.get("role") != "title" and not 1 <= len(bullets) <= 5:
            density_warnings.append("s%d:bullets=%d" % (index, len(bullets)))
        for bullet in bullets:
            if len(bullet) > 150:
                density_warnings.append("s%d:bullet-long=%d" % (index, len(bullet)))
            if TASK_LEAK.search(bullet):
                leak_errors.append("s%d:%s" % (index, bullet[:60]))
            if bullet.strip().upper().startswith("TODO:"):
                placeholders.append("s%d" % index)
        if len(slide.get("title", "")) > 100 or sum(len(b) for b in bullets) > 650:
            density_warnings.append("s%d:text" % index)

        evidence = slide.get("evidence") or []
        if not evidence:
            evidence_errors.append("s%d:no-evidence" % index)
        for item in evidence:
            if not item.get("file") or not isinstance(item.get("span"), list):
                evidence_errors.append("s%d:bad-evidence" % index)
        quotes = [item.get("quote", "") for item in evidence if item.get("quote")]
        if evidence and not quotes:
            quote_missing.append("s%d" % index)
        allowed = " ".join(quotes)
        if allowed:
            claim_texts = [str(slide.get("title") or "")] + bullets
            for claim in claim_texts:
                missing = sorted(numbers(claim) - numbers(allowed))
                if missing and slide.get("role") != "title":
                    numeric_errors.append("s%d:%s not in evidence" % (index, ",".join(missing)))
                missing_measurements = sorted(measurements(claim) - measurements(allowed))
                if missing_measurements and slide.get("role") != "title":
                    measurement_errors.append("s%d:%s not in evidence" % (index, ",".join(missing_measurements)))

        note_text = re.sub(r"\s+", " ", slide.get("notes", "")).strip()
        bullet_text = re.sub(r"\s+", " ", " ".join(bullets)).strip()
        if len(note_text) < 10 or note_text == bullet_text:
            note_errors.append("s%d" % index)

        image = slide.get("image") or {}
        if image:
            raw = image.get("path", "")
            resolved = raw if os.path.isabs(raw) else os.path.join(args.materials, raw)
            if not os.path.isfile(resolved):
                if edit and embedded_media:
                    retained_images.append("s%d" % index)
                else:
                    image_errors.append("s%d" % index)
            label = str(image.get("label") or "").lower()
            if label and quotes and label.replace("fig.", "figure") not in " ".join(quotes).lower():
                image_errors.append("s%d:label-not-in-evidence" % index)

    target_figures = spec.get("target_figures") or ([spec.get("target_figure")] if spec.get("target_figure") else [])
    bound_figures = {figure_key((slide.get("image") or {}).get("label")) for slide in slides if slide.get("image")}
    for target in target_figures:
        target_key = figure_key(target)
        if target_key not in bound_figures:
            figure_binding_errors.append("requested %s is not bound to a slide image" % target)

    checks.append({"check": "page_evidence", "status": "pass" if not evidence_errors else "fail", "errors": evidence_errors})
    checks.append({"check": "numeric_consistency", "status": "pass" if not numeric_errors else "fail",
                   "errors": numeric_errors,
                   "note": "every number on a slide must appear in that slide's evidence quote"})
    checks.append({"check": "measurement_consistency", "status": "pass" if not measurement_errors else "fail",
                   "errors": measurement_errors,
                   "note": "every number+unit measurement on a slide must appear in its evidence quote"})
    checks.append({"check": "task_instruction_leakage", "status": "pass" if not leak_errors else "fail",
                   "errors": leak_errors})
    checks.append({"check": "placeholders_resolved", "status": "pass" if not placeholders else "fail",
                   "slides": placeholders,
                   "note": "a reviewed deck must not ship TODO placeholders"})
    checks.append({"check": "speaker_notes", "status": "pass" if not note_errors else "fail", "errors": note_errors})
    checks.append({"check": "information_density", "status": "warn" if density_warnings else "pass",
                   "warnings": density_warnings})
    checks.append({"check": "source_images", "status": "pass" if not image_errors else "fail",
                   "missing": image_errors, "retained_embedded_media": retained_images,
                   "embedded_media_count": len(embedded_media)})
    checks.append({"check": "requested_figure_binding", "status": "pass" if not figure_binding_errors else "fail",
                   "errors": figure_binding_errors, "target_figure": spec.get("target_figure")})

    layouts_used = [name for name in build.get("layouts_used", []) if name]
    layout_status = "pass"
    if edit:
        layouts_used = ["source-preserved layouts"]
    elif len(slides) > 3 and len(layouts_used) <= 1:
        layout_status = "warn"
    checks.append({"check": "layout_usage", "status": layout_status,
                   "layouts_used": layouts_used,
                   "note": "source-edit mode preserves the original slide/layout inventory" if edit else
                           "one layout for every page usually means the master is ignored"})
    overflow = build.get("overflow_estimate") or []
    checks.append({"check": "text_fit", "status": "warn" if overflow else "pass",
                   "estimated_overflow_slides": overflow,
                   "min_font_pt": build.get("min_font_pt")})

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

    warnings = spec.get("extraction_warnings") or []
    status = "warn" if (warnings or quote_missing) else "pass"
    checks.append({"check": "material_extraction", "status": status, "warnings": warnings,
                   "evidence_without_quote": quote_missing})

    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(1 for c in checks if c["status"] == "fail"),
           "n_warn": sum(1 for c in checks if c["status"] == "warn")}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
