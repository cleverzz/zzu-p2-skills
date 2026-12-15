#!/usr/bin/env python3
"""Extract an existing deck into a reviewed spec for migration to a target template."""
import argparse
import hashlib
import json
import os
import posixpath
import re
import shutil
import zipfile
import xml.etree.ElementTree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def dump(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def paragraphs(node):
    result = []
    for para in node.iter("{%s}p" % A):
        text = "".join(item.text or "" for item in para.iter("{%s}t" % A)).strip()
        if text:
            result.append(text)
    return result


def placeholder(shape):
    nv = shape.find("./{%s}nvSpPr/{%s}nvPr" % (P, P))
    ph = nv.find("{%s}ph" % P) if nv is not None else None
    return (ph.get("type") or "body") if ph is not None else None


def shape_name(shape):
    node = shape.find("./{%s}nvSpPr/{%s}cNvPr" % (P, P))
    return (node.get("name") or "") if node is not None else ""


def resolve_relationships(entries, part):
    folder, basename = posixpath.split(part)
    rel_part = posixpath.join(folder, "_rels", basename + ".rels")
    result = {}
    if rel_part not in entries:
        return result
    root = ET.fromstring(entries[rel_part])
    for rel in root:
        target = rel.get("Target") or ""
        if rel.get("TargetMode") == "External":
            continue
        result[rel.get("Id")] = {
            "type": rel.get("Type"),
            "target": posixpath.normpath(posixpath.join(folder, target)).lstrip('/'),
        }
    return result


def source_notes(entries, slide_part, rels):
    targets = [rel["target"] for rel in rels.values()
               if (rel.get("type") or "").endswith("/notesSlide")]
    number = re.search(r"slide(\d+)\.xml$", slide_part)
    if number:
        fallback = "ppt/notesSlides/notesSlide%s.xml" % number.group(1)
        if fallback not in targets:
            targets.append(fallback)
    for target in targets:
        if target not in entries:
            continue
        root = ET.fromstring(entries[target])
        for shape in root.iter("{%s}sp" % P):
            if placeholder(shape) == "body":
                text = "\n".join(paragraphs(shape)).strip()
                if text:
                    return text
    return ""


def infer_role(index, title, bullets):
    if index == 1:
        return "title"
    text = (title + " " + " ".join(bullets)).lower()
    problem = bool(re.search(r"problem|question|gap|aim|问题|目的|缺口", text))
    methods = bool(re.search(r"method|experiment|assay|protocol|方法|实验|步骤", text))
    conclusion = bool(re.search(r"conclusion|overall|结论|总结", text))
    limitations = bool(re.search(r"limitation|limited|caveat|future|限制|局限|不足", text))
    if conclusion and limitations:
        return "conclusion_limitations"
    if problem and methods:
        return "problem_methods"
    if limitations:
        return "limitations"
    if conclusion:
        return "conclusion"
    if re.search(r"result|figure|fig\.|outcome|结果|图\s*\d", text):
        return "results"
    if methods:
        return "methods"
    return "problem" if problem else "content"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir")
    parser.add_argument("--materials", default="/input")
    parser.add_argument("--outdir", required=True)
    args = parser.parse_args()
    summary = load(os.path.join(args.workdir, "case_summary.json"), {})
    source_name = summary.get("starting_deck")
    template_name = summary.get("template")
    if not source_name or not template_name or source_name == template_name:
        raise ValueError("template adaptation requires distinct starting and target PPTX files")
    source = os.path.join(args.materials, source_name)
    template = os.path.join(args.materials, template_name)
    if not os.path.isfile(source) or not zipfile.is_zipfile(source):
        raise ValueError("starting deck is not a readable PPTX: %s" % source_name)
    if not os.path.isfile(template) or not zipfile.is_zipfile(template):
        raise ValueError("target template is not a readable PPTX: %s" % template_name)
    os.makedirs(args.outdir, exist_ok=True)
    shutil.copyfile(source, os.path.join(args.outdir, "source_original.pptx"))

    with zipfile.ZipFile(source) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    manifest = ET.fromstring(entries['ppt/presentation.xml'])
    order = resolve_relationships(entries, 'ppt/presentation.xml')
    slide_parts = [order[node.get('{%s}id' % R)]['target'].lstrip('/')
                   for node in manifest.find('{%s}sldIdLst' % P)]
    if not slide_parts:
        raise ValueError("starting deck has no slides")
    media_dir = os.path.join(args.workdir, "adapted_media")
    os.makedirs(media_dir, exist_ok=True)
    slides, source_chunks, full_text, warnings = [], [], "", []
    image_inventory = []
    for index, part in enumerate(slide_parts, 1):
        root = ET.fromstring(entries[part])
        title, title_shape = "", None
        bodies, captions, credits = [], [], []
        for shape in root.iter("{%s}sp" % P):
            ph_type = placeholder(shape)
            if ph_type in ("sldNum", "dt", "ftr", "hdr"):
                continue
            values = paragraphs(shape)
            if not values:
                continue
            if ph_type in ("title", "ctrTitle") and title_shape is None:
                title_shape = shape
                title = values[0]
                if len(values) > 1:
                    bodies.extend(values[1:])
            else:
                name = shape_name(shape).lower()
                if name.startswith("figure caption"):
                    captions.extend(values)
                elif name.startswith("credit"):
                    credits.extend(values)
                else:
                    bodies.extend(values)
        if not title and bodies:
            title, bodies = bodies[0], bodies[1:]
        tables, table_text = [], []
        for table in root.iter('{%s}tbl' % A):
            tables.append(ET.tostring(table, encoding='unicode'))
            table_text.extend(paragraphs(table))
            if any(k.startswith('{%s}' % R) for node in table.iter() for k in node.attrib):
                warnings.append('slide %d: linked objects inside a table need manual migration' % index)
        for frame in root.iter("{%s}graphicFrame" % P):
            if frame.find(".//{%s}tbl" % A) is None:
                warnings.append("slide %d: non-table graphicFrame requires manual migration" % index)

        rels = resolve_relationships(entries, part)
        pictures = []
        for pic in root.iter("{%s}pic" % P):
            blip = pic.find("./{%s}blipFill/{%s}blip" % (P, A))
            rel_id = blip.get("{%s}embed" % R) if blip is not None else None
            rel = rels.get(rel_id)
            if not rel or rel["target"] not in entries:
                warnings.append("slide %d: picture relationship is unresolved" % index)
                continue
            target = rel["target"]
            ext = posixpath.splitext(target)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg"):
                warnings.append("slide %d: %s needs rasterization before migration" % (index, ext or "image"))
                continue
            name = "slide%d-image%d%s" % (index, len(pictures) + 1, ext)
            path = os.path.join(media_dir, name)
            with open(path, "wb") as handle:
                handle.write(entries[target])
            from picture_view import view
            nv = pic.find('.//{%s}cNvPr' % P)
            desc = ' '.join(nv.get(k, '') for k in ('name', 'title', 'descr')).strip() if nv is not None else ''
            xf = pic.find('{%s}spPr/{%s}xfrm' % (P,A))
            center = None
            if xf is not None:
                off, size = xf.find('{%s}off'%A), xf.find('{%s}ext'%A)
                if off is not None and size is not None:
                    center = [int(off.get(k))+int(size.get('c'+k))//2 for k in ('x','y')]
            pictures.append(dict(view(pic), center=center, path=os.path.abspath(path), source_part=target,
                                 description=desc, source_id=nv.get('id') if nv is not None else None,
                                 sha256=hashlib.sha256(entries[target]).hexdigest()))
        if len(pictures) + len(tables) > 4:
            warnings.append('slide %d: more than four visuals require layout review' % index)
        image = None
        if pictures:
            chosen = pictures[0]
            from picture_view import bind
            bind(pictures, ' '.join([title] + bodies + captions + credits))
            if any(pic.get('conflict') or pic.get('candidates') for pic in pictures):
                warnings.append('slide %d: verify picture labels against captions, coordinates and source objects' % index)
            image = {"path": chosen["path"], "name": posixpath.basename(chosen["source_part"]),
                     "caption": "\n".join(captions), "position": "right"}
            if credits:
                image["credit"] = "\n".join(credits)
            if chosen.get('label'):
                image['label'] = chosen['label']
        for item in pictures:
            image_inventory.append(dict(item, slide=index, selected=True))

        notes = source_notes(entries, part, rels)
        if not notes:
            notes = "Present migrated slide %d, %s; retain its source conditions and answer only from the linked deck text." % (
                index, title or "untitled")
        chunk = '\n'.join([title] + bodies + captions + credits + table_text).strip()
        start = len(full_text)
        full_text += chunk
        end = len(full_text)
        full_text += "\n\n"
        source_chunks.append({"slide": index, "span": [start, end], "text": chunk})
        role = infer_role(index, title, bodies)
        evidence_roles = {"problem_methods": ["problem", "methods"],
                          "conclusion_limitations": ["conclusion", "limitations"]}.get(role, [role])
        evidence = [{"file": source_name, "span": [start, end], "quote": chunk, "role": item}
                    for item in evidence_roles]
        slide = {
            "slide_id": "s%d" % index,
            "role": role,
            "title": title or "Migrated slide %d" % index,
            "bullets": bodies,
            "notes": notes,
            "evidence": evidence,
            "source_slide_part": part,
        }
        if image:
            slide["image"] = image
        slide['pictures'] = pictures
        slide['tables'] = tables
        if pictures and len(pictures) + len(tables) > 1:
            image['position'] = 'bottom'
        if any(('slide %d:' % index) in warning for warning in warnings):
            slide["needs_review"] = True
            slide["needs_review_reasons"] = [warning for warning in warnings if warning.startswith("slide %d:" % index)]
        slides.append(slide)

    cache_path = os.path.join(args.workdir, "source_texts.jsonl")
    with open(cache_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"file": source_name, "sha256": sha256(source), "text": full_text},
                                ensure_ascii=False) + "\n")
    spec = {
        "case_id": summary.get("case_id"),
        "reviewed": False,
        "audience": summary.get("audience"),
        "duration_minutes": summary.get("duration_minutes"),
        "target_figure": summary.get("target_figure"),
        "target_figures": summary.get("target_figures") or [],
        "requested_slide_count": summary.get('slide_count') if summary.get('count_mode') in ('exact','maximum') else len(slides),
        "count_mode": summary.get('count_mode'), "source_slide_count": len(slides),
        "template": template_name,
        "source_text_cache": "source_texts.jsonl",
        "slides": slides,
        "extraction_warnings": warnings,
        "adaptation_mode": "whole_deck_to_target_template",
        "change_records": [{"operation": "extract_source_deck", "source": source_name,
                            "slides": len(slides), "images": len(image_inventory),
                            "scientific_text_rewritten": False}],
        "assumptions": ["Slide count and source wording are preserved during candidate migration; layout roles are candidates."],
    }
    dump(os.path.join(args.workdir, "deck_spec.json"), spec)
    report = {
        "case_id": summary.get("case_id"), "status": "candidate_requires_review",
        "source_file": source_name, "source_sha256": sha256(source),
        "target_template": template_name, "target_sha256": sha256(template),
        "source_slides": len(slides), "source_original": "source_original.pptx",
        "source_text_chunks": source_chunks, "image_inventory": image_inventory,
        "warnings": warnings,
        "policy": "Preserve every source text paragraph and slide; use the target master/layout/theme and fit raster images without distortion.",
    }
    dump(os.path.join(args.workdir, "template_adaptation.json"), report)
    print("extracted %d slides and %d images; template=%s; warnings=%d; review required" %
          (len(slides), len(image_inventory), template_name, len(warnings)))


if __name__ == "__main__":
    main()
