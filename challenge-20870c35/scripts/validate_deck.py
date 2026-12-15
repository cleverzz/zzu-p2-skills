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


def title_supported(quote, excerpt):
    """Allow a concise scientific title to drop leading report wording."""
    stop = {"we", "investigated", "investigate", "whether", "the", "a", "an", "overall", "research", "question",
            "this", "that", "these", "those", "findings", "suggest", "suggests", "our"}
    tokens = [token for token in re.findall(r"[A-Za-z0-9_+\-]{2,}", quote.casefold()) if token not in stop]
    if not tokens:
        return False
    coverage = sum(1 for token in tokens if token in excerpt.casefold()) / float(len(tokens))
    return coverage >= 0.75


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
    plan = load(os.path.join(args.workdir, "presentation_plan.json"))
    qa = load(os.path.join(args.workdir, "qa_prep.json"))
    pptx = os.path.join(args.outdir, "presentation.pptx")
    from talk_design import audit_talk
    slides = spec.get('slides', [])
    checks = [audit_talk(slides,plan,qa)]

    from deck_integrity import audit_package
    edit_plan = load(os.path.join(args.workdir, 'deck_edit_plan.json'))
    checks.extend(audit_package(pptx, args.materials, spec, edit, build, edit_plan, render))
    valid_zip = os.path.isfile(pptx) and zipfile.is_zipfile(pptx)
    names, bad_xml, empty_bodies, duplicate_ids = [], [], [], []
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
                   'mode':mode, 'source_pages':None,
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
    from paper_evidence import assess
    paper_check, trace_pages = assess(spec, summary, source_cache, load(os.path.join(args.workdir,'figures.json')), args.materials, edit)
    checks.append(paper_check)
    with open(os.path.join(args.outdir,'paper_trace.json'),'w',encoding='utf-8') as f:
        json.dump({'case_id':spec.get('case_id'),'pages':trace_pages,'check':paper_check},f,ensure_ascii=False,indent=2)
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
        if slide.get("role") != "outline" or any(item.get("quote") for item in evidence):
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
                    if slide.get("role") == "title" and title_supported(normalized_quote, excerpt):
                        source_checked += 1
                    else:
                        source_anchor_errors.append(label + ":quote-not-in-span")
                else:
                    source_checked += 1
        if evidence and not quotes and slide.get("role") != "outline":
            quote_missing.append("s%d" % index)
        allowed = " ".join(quotes)
        if allowed:
            claim_texts = [str(slide.get('title') or '')] + ([] if slide.get('role') == 'title' else bullets)
            claim_texts.extend(str(v) for v in slide.get('bullets_right') or [])
            caption = (slide.get('image') or {}).get('caption')
            if caption:
                claim_texts.append(str(caption))
            spoken = re.split(r'(?:Evidence:|证据：|Transition:|下一页转到：|\[Cue\]|\[讲解提示\])', slide.get('notes') or '', maxsplit=1, flags=re.I)[0]
            unsupported = measurements(spoken) - measurements(allowed)
            if unsupported and slide.get('role') not in ('title', 'outline'):
                measurement_errors.append('s%d: unsupported note measurements %s' % (index, ','.join(sorted(unsupported))))
            for claim in claim_texts:
                missing = sorted(numbers(claim) - numbers(allowed))
                if missing and slide.get("role") != "outline":
                    numeric_errors.append("s%d:%s not in evidence" % (index, ",".join(missing)))
                missing_measurements = sorted(measurements(claim) - measurements(allowed))
                if missing_measurements and slide.get("role") != "outline":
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
            label = str(image.get("label") or image.get("name") or "").lower()
            cited_labels = {figure_key(match) for match in re.findall(r'(?:figure|fig\.?|图)\s*0*\d+[a-z]?', ' '.join(quotes), re.I)}
            if label and quotes and figure_key(label) not in cited_labels and label not in ' '.join(quotes).lower():
                image_errors.append("s%d:label-not-in-evidence" % index)
            image_key = figure_key(image.get("label") or image.get("name"))
            visible = " ".join([str(slide.get("title") or "")] + bullets + [str(image.get("caption") or "")])
            visible_refs = re.findall(r"(?:figure|fig\.?|图)\s*0*\d{1,2}[A-Za-z]?", visible, re.I)
            visible_keys = {figure_key(item) for item in visible_refs}
            if re.search(r"(?:figure|fig\.?|图)", label, re.I) and image_key not in visible_keys:
                figure_alignment_errors.append("s%d:%s has no matching on-slide claim/caption" % (index, image.get("label")))
            other_keys = sorted(visible_keys - {image_key})
            if other_keys:
                figure_alignment_errors.append("s%d:%s conflicts with on-slide references %s" %
                                               (index, image.get("label"), ",".join(other_keys)))

    target_figures = spec.get("target_figures") or ([spec.get("target_figure")] if spec.get("target_figure") else [])
    bound_figures = {figure_key((slide.get("image") or {}).get("label") or
                                (slide.get("image") or {}).get("name")) for slide in slides if slide.get("image")}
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

    timing_errors = []
    expected_seconds = spec.get("duration_minutes") * 60 if spec.get("duration_minutes") else None
    if not plan or plan.get("audience") != spec.get("audience") or len(plan.get("pages") or []) != len(slides):
        timing_errors.append("missing plan, audience mismatch or wrong page inventory")
    if expected_seconds and plan.get("total_planned_seconds") != expected_seconds:
        timing_errors.append("planned seconds do not equal requested duration")
    pages = plan.get('pages') or []
    if summary.get('duration_minutes') and summary['duration_minutes'] != spec.get('duration_minutes'):
        timing_errors.append('task duration differs from deck')
    if not meets_count:
        timing_errors.append('task slide count differs from deck')
    if summary.get('audience') and summary['audience'] != spec.get('audience'):
        timing_errors.append('task audience differs from deck')
    seconds = 0
    for index, (slide, page) in enumerate(zip(slides, pages), 1):
        time = page.get('planned_seconds')
        if expected_seconds and (type(time) is not int or time <= 0 or time != slide.get('planned_seconds')):
            timing_errors.append('s%d: invalid time or inconsistent page allocation' % index)
        if type(time) is int:
            seconds += time
        if page.get('slide') != index or page.get('role') != slide.get('role') or page.get('one_claim') != slide.get('title'):
            timing_errors.append('s%d: stale page order or title' % index)
    if expected_seconds and seconds != expected_seconds:
        timing_errors.append('sum of page allocations differs from task')
    checks.append({"check": "audience_and_timing_plan", "status": "fail" if timing_errors else "pass",
                   "errors": timing_errors, "requested_seconds": expected_seconds,
                   "planned_seconds": plan.get("total_planned_seconds")})

    from audience_copy import pacing
    over_time = [i for i,s in enumerate(slides,1) if pacing(s.get('notes'),s.get('planned_seconds'))['status']=='shorten']
    checks.append({'check':'rehearsal_overrun','status':'warn' if over_time else 'pass','pages':over_time})
    qa_errors = []
    qa_items = qa.get("items") or []
    expected_qa_slides = {index for index, slide in enumerate(slides, 1) if slide.get("role") != "title"}
    actual_qa_slides = set()
    for item in qa_items:
        number = item.get("source_slide")
        if not isinstance(number, int) or not 1 <= number <= len(slides):
            qa_errors.append("invalid source slide: %s" % number)
            continue
        actual_qa_slides.add(number)
        slide = slides[number - 1]
        allowed_answers = {str(value) for value in (slide.get("bullets") or []) + [slide.get("title") or ""]}
        allowed_answers.update(e['quote'].strip() for e in item.get('evidence',[]) if e.get('quote'))
        if any(e not in (slide.get('evidence') or []) for e in item.get('evidence') or []):
            qa_errors.append('s%d: Q&A evidence differs from slide evidence' % number)
        if not item.get("question") or not item.get("answer_points") or not item.get("evidence"):
            qa_errors.append("s%d:incomplete Q&A or evidence" % number)
        if any(str(point) not in allowed_answers for point in item.get("answer_points") or []):
            qa_errors.append("s%d:answer is not grounded in the linked slide" % number)
    if actual_qa_slides != expected_qa_slides:
        qa_errors.append("Q&A coverage mismatch: expected %s, got %s" %
                         (sorted(expected_qa_slides), sorted(actual_qa_slides)))
    checks.append({"check": "source_linked_qa", "status": "fail" if qa_errors else "pass",
                   "errors": qa_errors, "items": len(qa_items)})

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
