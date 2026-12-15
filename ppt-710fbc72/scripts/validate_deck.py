#!/usr/bin/env python3
"""Validate deck structure, source mapping, template use, numbers and rendering."""
import argparse
import hashlib
import json
import os
import posixpath
import re
import zipfile
from urllib.parse import unquote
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


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_source_cache(workdir, spec):
    """Load only the bounded cache written by extract_story.py."""
    records = {}
    filename = os.path.basename(str(spec.get("source_text_cache") or "source_texts.jsonl"))
    path = os.path.join(workdir, filename)
    if not os.path.isfile(path):
        return records
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                record = json.loads(line)
                if record.get("file") and isinstance(record.get("text"), str):
                    records[record["file"]] = record
    except (OSError, ValueError):
        return {}
    return records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    spec = load(os.path.join(args.workdir, "deck_spec.json"))
    summary = load(os.path.join(args.workdir, "case_summary.json"))
    build = load(os.path.join(args.outdir, "deck_build_report.json"))
    render = load(os.path.join(args.outdir, "render_report.json"))
    edit = load(os.path.join(args.outdir, "deck_edit_report.json"))
    diff = load(os.path.join(args.outdir, "deck_diff.json"))
    adaptation = load(os.path.join(args.workdir, "template_adaptation.json"))
    pptx = os.path.join(args.outdir, "presentation.pptx")
    from deck_integrity import audit_package
    from migration import inspect_migration
    slides = spec.get('slides', [])
    checks = audit_package(pptx, args.materials, spec, edit, build, load(os.path.join(args.workdir, 'deck_edit_plan.json')), render)
    if adaptation:
        checks.append(inspect_migration(args.outdir, adaptation))

    valid_zip = os.path.isfile(pptx) and zipfile.is_zipfile(pptx)
    names, bad_xml, empty_bodies, duplicate_ids = [], [], [], []
    slide_roots = {}
    duplicate_overrides, duplicate_relationship_ids, missing_relationship_targets = [], [], []
    duplicate_package_parts = []
    if valid_zip:
        with zipfile.ZipFile(pptx) as z:
            names = z.namelist()
            name_set = set(names)
            duplicate_package_parts = sorted({name for name in names if names.count(name) > 1})
            for name in names:
                if not name.endswith((".xml", ".rels")):
                    continue
                try:
                    root = ET.fromstring(z.read(name))
                except Exception:
                    bad_xml.append(name)
                    continue
                if name == "[Content_Types].xml":
                    part_names = [item.get("PartName") for item in root if item.get("PartName")]
                    duplicate_overrides.extend(sorted({part for part in part_names if part_names.count(part) > 1}))
                if name.endswith(".rels"):
                    source_match = re.match(r"^(.*?)/_rels/([^/]+)\.rels$", name)
                    source_dir = source_match.group(1) if source_match else ""
                    rel_ids = []
                    for relation in root:
                        rel_id = relation.get("Id") or ""
                        if rel_id:
                            rel_ids.append(rel_id)
                        missing_key = "%s#%s" % (name, rel_id)
                        if relation.get("TargetMode") == "External":
                            continue
                        target = unquote(relation.get("Target") or "").split("#", 1)[0]
                        if target.startswith("/"):
                            resolved = target.lstrip("/")
                        else:
                            resolved = posixpath.normpath(posixpath.join(source_dir, target))
                        if not target or resolved.startswith("../") or resolved not in name_set:
                            missing_relationship_targets.append("%s=%s" % (missing_key, resolved))
                    duplicate_relationship_ids.extend(name + "#" + rel_id for rel_id in set(rel_ids) if rel_ids.count(rel_id) > 1)
                if not name.startswith("ppt/slides/slide"):
                    continue
                if re.match(r"ppt/slides/slide\d+\.xml$", name):
                    slide_roots[name] = root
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

    schema_ok = (valid_zip and not bad_xml and not empty_bodies and not duplicate_ids and
                 not duplicate_overrides and not duplicate_relationship_ids and not missing_relationship_targets and
                 not duplicate_package_parts)
    checks.append({"check": "editable_pptx", "status": "pass" if schema_ok else "fail",
                   "invalid_xml": bad_xml, "empty_text_bodies": empty_bodies,
                   "duplicate_shape_ids": duplicate_ids,
                   "duplicate_content_type_overrides": sorted(set(duplicate_overrides)),
                   "duplicate_relationship_ids": sorted(set(duplicate_relationship_ids)),
                   "missing_relationship_targets": missing_relationship_targets,
                   "duplicate_package_parts": duplicate_package_parts,
                   "note": "invalid XML, duplicate ids/manifest overrides or unresolved relationships can make PowerPoint reject the package"})
    checks.append({"check": "scientific_review", "status": "pass" if spec.get("reviewed") else "fail"})

    mode = summary.get('count_mode')
    expected = summary.get('slide_count') if mode in ('exact','maximum') else spec.get('requested_slide_count')
    meets_count = not expected or (len(slides) <= expected if mode == 'maximum' else len(slides) == expected)
    count_ok = len(slides) == len(slide_parts) == len(note_parts) and meets_count
    checks.append({"check": "slide_and_notes_count", "status": "pass" if count_ok else "fail",
                   'mode':mode, 'source_pages':adaptation.get('source_slides'),
                   "spec": len(slides), "pptx": len(slide_parts), "notes": len(note_parts), "requested": expected})

    from deck_order import slide_order, speaker_part
    notes_rel_errors = []
    if valid_zip:
        try:
            with zipfile.ZipFile(pptx) as archive:
                for part in slide_order(archive.read):
                    speaker_part(archive.read, part)
        except (ValueError, KeyError, ET.ParseError, AttributeError, TypeError) as exc:
            notes_rel_errors.append(str(exc))
    checks.append({'check':'notes_relationships','status':'fail' if notes_rel_errors else 'pass','errors':notes_rel_errors})
    if summary.get('input_issues'):
        checks.append({'check':'input_resolution','status':'fail','errors':summary['input_issues']})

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
    note_signatures = {}
    numeric_errors, measurement_errors, leak_errors, quote_missing, placeholders = [], [], [], [], []
    figure_binding_errors, figure_alignment_errors, narrative_errors = [], [], []
    retained_images = []
    embedded_media = [n for n in names if n.startswith("ppt/media/") and not n.endswith("/")]
    source_anchor_errors, source_hash_errors = [], []
    source_text = {}
    source_cache = load_source_cache(args.workdir, spec)
    material_paths = {}
    for material in summary.get("materials", []):
        name = material.get("name")
        path = material.get("path") if material.get("path") else os.path.join(args.materials, str(name or ""))
        if not name or not os.path.isfile(path):
            continue
        material_paths[name] = path
        try:
            actual_hash = file_sha256(path)
        except OSError:
            continue
        expected_hash = material.get("sha256")
        if expected_hash and actual_hash != expected_hash:
            source_hash_errors.append(name + ":changed-after-parse")
        cached = source_cache.get(name)
        if cached and cached.get("sha256") == actual_hash:
            source_text[name] = cached["text"]

    def source_for(name):
        if name in source_text:
            return source_text[name]
        path = material_paths.get(name)
        if not path:
            root = os.path.abspath(args.materials)
            candidate = os.path.abspath(os.path.join(root, str(name or "")))
            try:
                if os.path.commonpath([root, candidate]) != root:
                    return None
            except ValueError:
                return None
            path = candidate
        if not os.path.isfile(path):
            return None
        from extract_entities import read_material
        text, warning = read_material(path)
        if warning or not text:
            return None
        source_text[name] = text
        return text

    template_errors = []
    target_name = adaptation.get("target_template") or build.get("template")
    target_path = material_paths.get(target_name)
    if valid_zip and target_path and os.path.isfile(target_path):
        try:
            with zipfile.ZipFile(target_path) as target_zip, zipfile.ZipFile(pptx) as output_zip:
                target_entries = {name: target_zip.read(name) for name in target_zip.namelist()}
                output_entries = {name: output_zip.read(name) for name in output_zip.namelist()}
            critical_names = [name for name in target_entries if name.startswith(
                ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/")) and name.endswith((".xml", ".rels"))]
            for name in critical_names:
                if name not in output_entries or output_entries[name] != target_entries[name]:
                    template_errors.append(name + ":changed-or-missing")
            target_pres = ET.fromstring(target_entries["ppt/presentation.xml"])
            output_pres = ET.fromstring(output_entries["ppt/presentation.xml"])
            target_size = target_pres.find("{%s}sldSz" % P)
            output_size = output_pres.find("{%s}sldSz" % P)
            if target_size is None or output_size is None or target_size.attrib != output_size.attrib:
                template_errors.append("slide-size-differs-from-target")
        except Exception as exc:
            template_errors.append("template comparison failed: %s" % exc)
    elif build:
        template_errors.append("target template not readable for fidelity comparison")
    checks.append({"check": "target_template_fidelity", "status": "fail" if template_errors else "pass",
                   "errors": template_errors, "target": target_name,
                   "note": "master, layout, theme and slide-size parts must be inherited from the actual target template"})

    if adaptation:
        preservation_errors = []
        mapping_errors = []
        for index, slide in enumerate(slides, 1):
            part = "ppt/slides/slide%d.xml" % index
            root = slide_roots.get(part)
            if root is None:
                preservation_errors.append("s%d:missing slide part" % index)
                continue
            actual = {re.sub(r"\s+", " ", "".join(item.text or "" for item in para.iter("{%s}t" % A))).strip()
                      for para in root.iter("{%s}p" % A)}
            actual.discard("")
            image = slide.get("image") or {}
            required = ([str(slide.get("title") or "")] + [str(value) for value in slide.get("bullets") or []] +
                        [str(slide.get("credit") or ""), str(image.get("caption") or ""), str(image.get("credit") or "")])
            for text in required:
                normalized = re.sub(r"\s+", " ", text).strip()
                if normalized and normalized not in actual and not any(normalized in v for v in actual):
                    preservation_errors.append("s%d:missing text %s" % (index, normalized[:80]))
            expected_pictures = len(slide.get('pictures') or []) or int(bool(slide.get('image')))
            actual_pictures = len(list(root.iter("{%s}pic" % P)))
            if actual_pictures != expected_pictures:
                preservation_errors.append("s%d:pictures=%d expected=%d" % (index, actual_pictures, expected_pictures))
            if root.find("{%s}clrMapOvr/{%s}masterClrMapping" % (P, A)) is None:
                mapping_errors.append("s%d:missing master color mapping" % index)
        checks.append({"check": "source_content_preservation", "status": "fail" if preservation_errors else "pass",
                       "errors": preservation_errors, "source": adaptation.get("source_file")})
        checks.append({"check": "batch_master_mapping", "status": "fail" if mapping_errors else "pass",
                       "errors": mapping_errors, "slides": len(slides)})

    source_checked = 0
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
        if slide.get("needs_review"):
            placeholders.append("s%d:%s" % (index, ";".join(slide.get("needs_review_reasons") or ["needs_review"])))

        evidence = slide.get("evidence") or []
        if not evidence:
            evidence_errors.append("s%d:no-evidence" % index)
        for item in evidence:
            if not item.get("file") or not isinstance(item.get("span"), list):
                evidence_errors.append("s%d:bad-evidence" % index)
        quotes = [item.get("quote", "") for item in evidence if item.get("quote")]
        if slide.get('role') != 'outline':
            for item in evidence:
                quote = str(item.get("quote") or "").strip()
                if not quote:
                    continue
                label = "s%d:%s" % (index, item.get("file"))
                text = source_for(item.get("file"))
                if text is None:
                    source_anchor_errors.append(label + ":source-not-readable")
                    continue
                span = item.get("span") or []
                if len(span) != 2 or any(not isinstance(value, int) or isinstance(value, bool) for value in span):
                    source_anchor_errors.append(label + ":invalid-span")
                    continue
                start, end = span
                if start < 0 or end < start or end > len(text):
                    source_anchor_errors.append(label + ":span-out-of-range")
                    continue
                excerpt = re.sub(r"\s+", " ", text[start:end]).strip()
                normalized_quote = re.sub(r"\s+", " ", quote).strip()
                excerpt = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", excerpt)
                normalized_quote = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", normalized_quote)
                if not excerpt or normalized_quote not in excerpt:
                    source_anchor_errors.append(label + ":quote-not-in-span")
                else:
                    source_checked += 1
        if evidence and not quotes and slide.get("role") != "outline":
            quote_missing.append("s%d" % index)
        allowed = ' '.join(quotes)
        cover = slide.get('role') == 'title'
        title = str(slide.get('title') or '')
        if cover and (not edit or quotes):
            content = re.sub(r'^Research question:\s*', '', title, flags=re.I)
            normalize = lambda s: re.sub(r'\s+', ' ', s).strip().casefold()
            if not content or not any(normalize(content) in normalize(q) for q in quotes):
                source_anchor_errors.append('s%d:title-not-supported-by-quote' % index)
        if allowed:
            metadata = [str(summary.get('audience') or '')]
            if summary.get('duration_minutes'):
                metadata.append('%g min' % summary['duration_minutes'])
            subtitle = ' | '.join(v for v in metadata if v and v != 'unspecified')
            claim_texts = [title] + [b for b in bullets if not (cover and b in (subtitle, re.sub(r'(?<=\d) min$', ' 分钟',subtitle)))]
            for claim in claim_texts:
                missing = sorted(numbers(claim) - numbers(allowed))
                if missing:
                    numeric_errors.append("s%d:%s not in evidence" % (index, ",".join(missing)))
                missing_measurements = sorted(measurements(claim) - measurements(allowed))
                if missing_measurements:
                    measurement_errors.append("s%d:%s not in evidence" % (index, ",".join(missing_measurements)))

        evidence_roles = {item.get("role") for item in evidence if item.get("role")}
        required_roles = {"problem_methods": {"problem", "methods"},
                          "conclusion_limitations": {"conclusion", "limitations"},
                          "limitations": {"limitations"}}.get(slide.get("role"), set())
        if required_roles and evidence_roles:
            missing_roles = sorted(required_roles - evidence_roles)
            if missing_roles:
                narrative_errors.append("s%d:missing source roles %s" % (index, ",".join(missing_roles)))

        note_text = re.sub(r"\s+", " ", slide.get("notes", "")).strip()
        bullet_text = re.sub(r"\s+", " ", " ".join(bullets)).strip()
        if len(note_text) < 10 or note_text == bullet_text:
            note_errors.append("s%d" % index)
        comparable_notes = re.sub(r"[^\w\u4e00-\u9fff]+", "", note_text.casefold())
        for bullet in bullets:
            comparable_bullet = re.sub(r"[^\w\u4e00-\u9fff]+", "", bullet.casefold())
            if len(comparable_bullet) >= 20 and comparable_bullet in comparable_notes:
                note_errors.append("s%d:copies-bullet" % index)
        signature = re.sub(r"\s+(?:evidence|证据)\s*[:：].*$", "", note_text, flags=re.I).strip().casefold()
        signature = re.sub(r"\s+", " ", signature)
        if signature:
            if signature in note_signatures:
                note_errors.append("s%d:duplicates-s%d" % (index, note_signatures[signature]))
            else:
                note_signatures[signature] = index

        image = slide.get("image") or {}
        if image:
            raw = image.get("path", "")
            resolved = raw if os.path.isabs(raw) else os.path.join(args.materials, raw)
            if not os.path.isfile(resolved):
                if edit and embedded_media:
                    retained_images.append("s%d" % index)
                else:
                    image_errors.append("s%d" % index)
            label = str(image.get('label') or ('' if adaptation else image.get('name')) or '').lower()
            cited = {figure_key(v) for v in re.findall(r'(?:figure|fig\.?|图)\s*0*\d+[a-z]?', ' '.join(quotes), re.I)}
            if label and quotes and figure_key(label) not in cited and label not in ' '.join(quotes).lower():
                image_errors.append("s%d:label-not-in-evidence" % index)
            image_key = figure_key(image.get("label") or image.get("name"))
            visible = ' '.join([str(slide.get('title') or '')] + bullets + [str(image.get('caption') or ''), str(image.get('credit') or '')])
            visible_refs = re.findall(r"(?:figure|fig\.?|图)\s*0*\d{1,2}[A-Za-z]?", visible, re.I)
            visible_keys = {figure_key(item) for item in visible_refs}
            if re.search(r"(?:figure|fig\.?|图)", label, re.I) and image_key not in visible_keys:
                figure_alignment_errors.append("s%d:%s has no matching on-slide claim/caption" % (index, image.get("label")))
            other_keys = sorted(visible_keys - {image_key})
            if other_keys and not (adaptation and len(slide.get('pictures') or []) > 1):
                figure_alignment_errors.append("s%d:%s conflicts with on-slide references %s" %
                                               (index, image.get("label"), ",".join(other_keys)))

            if adaptation:
                from picture_view import labels
                references = {figure_key(v) for v in labels(visible + ' ' + str(image.get('credit') or ''))}
                keys = [figure_key(p['label']) for p in slide.get('pictures', []) if p.get('label')]
                if len(keys) != len(set(keys)) or set(keys) - (references & cited):
                    figure_alignment_errors.append('s%d: duplicate or unsupported picture labels' % index)
                if keys and label and figure_key(label) != keys[0]:
                    figure_alignment_errors.append('s%d: first figure differs from picture binding' % index)
    target_figures = summary.get('target_figures') or spec.get('target_figures') or ([spec.get('target_figure')] if spec.get('target_figure') else [])
    bound_figures = {figure_key(item.get('label') or item.get('name')) for slide in slides
                     for item in (slide.get('pictures') or [slide.get('image') or {}]) if item}
    for target in target_figures:
        target_key = figure_key(target)
        if target_key not in bound_figures:
            figure_binding_errors.append("requested %s is not bound to a slide image" % target)

    checks.append({"check": "page_evidence", "status": "pass" if not evidence_errors else "fail", "errors": evidence_errors})
    all_anchor_errors = source_anchor_errors + source_hash_errors
    checks.append({"check": "source_anchor_integrity", "status": "pass" if not all_anchor_errors else "fail",
                   "errors": all_anchor_errors, "verified_quotes": source_checked,
                   "note": "each scientific quote must occur inside its recorded file/span in the actual extracted material"})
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
                   "note": "a reviewed deck must not ship TODO placeholders or unresolved needs_review flags"})
    checks.append({"check": "speaker_notes", "status": "pass" if not note_errors else "fail",
                   "errors": note_errors,
                   "note": "notes must not repeat a full bullet or another page's didactic script after evidence pointers are removed"})
    checks.append({"check": "information_density", "status": "warn" if density_warnings else "pass",
                   "warnings": density_warnings})
    checks.append({"check": "source_images", "status": "pass" if not image_errors else "fail",
                   "missing": image_errors, "retained_embedded_media": retained_images,
                   "embedded_media_count": len(embedded_media)})
    checks.append({"check": "requested_figure_binding", "status": "pass" if not figure_binding_errors else "fail",
                   "errors": figure_binding_errors, "target_figure": spec.get("target_figure")})
    checks.append({"check": "figure_claim_alignment", "status": "pass" if not figure_alignment_errors else "fail",
                   "errors": figure_alignment_errors,
                   "note": "an image must match the figure cited by the visible slide title, bullets or caption"})
    checks.append({"check": "narrative_role_coverage", "status": "pass" if not narrative_errors else "fail",
                   "errors": narrative_errors,
                   "note": "composite and limitations pages must retain their required source-backed roles"})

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
    min_font = build.get("min_font_pt") or 0
    fit_errors = bool(overflow) or (bool(build) and slides and min_font < 16)
    checks.append({"check": "text_fit", "status": "fail" if fit_errors else "pass",
                   "estimated_overflow_slides": overflow,
                   "min_font_pt": build.get("min_font_pt"),
                   "note": "template adaptation must reflow content; body text below 16 pt or estimated overflow requires revision"})

    pngs = render.get("pngs", [])
    render_ok = render.get("status") == "ok" and render.get("pdf") and os.path.isfile(render["pdf"]) and \
        len(pngs) == len(slides) and all(os.path.isfile(p) for p in pngs)
    checks.append({"check": "real_rendering", "status": "pass" if render_ok else "fail",
                   "renderer": render.get("renderer"), "pngs": len(pngs), "errors": render.get("errors", [])})
    if render_ok and not edit:
        import shutil, subprocess, unicodedata
        def compact(value):
            return ''.join(unicodedata.normalize('NFKC',value).split()).replace('\u00ad','')
        deviations = []
        try:
            reader = shutil.which('pdftotext')
            if not reader:
                raise OSError('pdftotext unavailable')
            text = subprocess.check_output([reader,'-enc','UTF-8',render['pdf'],'-'],timeout=30).decode('utf8','replace')
            pages = text.rstrip().split('\f')
            if len(pages)!=len(slides):
                deviations.append('PDF text page count differs')
            raw_pages = None
            for i,(page,slide) in enumerate(zip(pages,slides),1):
                visible = compact(page)
                for phrase in [slide.get('title','')]+(slide.get('bullets') or [])+(slide.get('bullets_right') or []):
                    if compact(phrase) in visible:
                        continue
                    if raw_pages is None:
                        raw = subprocess.check_output([reader,'-raw','-enc','UTF-8',render['pdf'],'-'],timeout=30)
                        raw_pages = raw.decode('utf8','replace').rstrip().split('\f')
                    if i>len(raw_pages) or compact(phrase) not in compact(raw_pages[i-1]):
                        deviations.append('s%d: check extracted PDF text: %s'%(i,phrase[:70]))
        except (OSError,subprocess.SubprocessError) as exc:
            deviations.append(str(exc))
        checks.append({'check':'pdf_page_readback','status':'warn' if deviations else 'pass','review':deviations})
    visual = render.get("visual_review")
    visual_status = 'warn' if visual in (None, 'not_performed_by_script') else 'fail'
    if isinstance(visual, dict) and visual.get('status') == 'pass':
        pages = visual.get('pages')
        if (isinstance(pages, list) and len(pages) == len(slides) and pages
                and all(isinstance(p, dict) and p.get('page') == i and p.get('status') == 'pass'
                        and not p.get('issues') for i,p in enumerate(pages,1))
                and not visual.get('issues') and not visual.get('failed_pages')):
            visual_status = 'pass'
    checks.append({'check':'visual_review', 'status':visual_status, 'record':visual})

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
