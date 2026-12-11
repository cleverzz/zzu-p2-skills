#!/usr/bin/env python3
"""Apply evidence-bound edits without rebuilding the source deck.

Supported operations (each needs slide + source evidence):
  set_text       replace one shape's text, keeping a single paragraph
  set_bullets    replace one body shape with a list of paragraphs (keeps size)
  replace_text   exact old -> new inside one slide, expected match count
  set_notes      replace the speaker notes of one slide
  replace_image  swap the picture of one slide for another PNG/JPEG
"""
import argparse
import json
import os
import shutil
import zipfile
import xml.etree.ElementTree as ET

from pptx_lib import A, P, sha256

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def para(text, size):
    paragraph = ET.Element("{%s}p" % A)
    run = ET.SubElement(paragraph, "{%s}r" % A)
    props = ET.SubElement(run, "{%s}rPr" % A)
    props.set("lang", "en-US")
    if size:
        props.set("sz", str(size))
    node = ET.SubElement(run, "{%s}t" % A)
    node.text = text
    return paragraph


def body_size(shape):
    for rpr in shape.iter("{%s}rPr" % A):
        if rpr.get("sz"):
            try:
                return int(rpr.get("sz"))
            except ValueError:
                return None
    return None


def find_shape(root, shape_id=None, ph_idx=None):
    for shape in root.findall(".//{%s}sp" % P):
        props = shape.find("./{%s}nvSpPr/{%s}cNvPr" % (P, P))
        if shape_id is not None and props is not None and props.get("id") == str(shape_id):
            return shape
        if ph_idx is not None:
            ph = shape.find("./{%s}nvSpPr/{%s}nvPr/{%s}ph" % (P, P, P))
            if ph is not None and ph.get("idx") == str(ph_idx):
                return shape
    return None


def rewrite_body(shape, texts, size):
    body = shape.find("{%s}txBody" % P)
    if body is None:
        raise ValueError("target shape has no txBody")
    for old in body.findall("{%s}p" % A):
        body.remove(old)
    for text in texts:
        body.append(para(text, size))


def replace_image(entries, number, new_path, materials):
    rels_part = "ppt/slides/_rels/slide%d.xml.rels" % number
    if rels_part not in entries:
        raise ValueError("slide %d has no relationship part" % number)
    rels = ET.fromstring(entries[rels_part])
    target = None
    for rel in rels:
        if rel.get("Type") == R + "/image":
            target = rel.get("Target")
            break
    if target is None:
        raise ValueError("slide %d has no picture to replace" % number)
    media_part = os.path.normpath(os.path.join("ppt/slides", target)).replace(os.sep, "/")
    old_ext = os.path.splitext(media_part)[1].lower().lstrip(".")
    new_ext = os.path.splitext(new_path)[1].lower().lstrip(".")
    if new_ext == "jpg":
        new_ext = "jpeg"
    if old_ext == "jpg":
        old_ext = "jpeg"
    with open(new_path, "rb") as f:
        payload = f.read()
    if new_ext == old_ext:
        entries[media_part] = payload
        new_target = target
    else:
        new_media = "ppt/media/replacement-%d.%s" % (number, new_ext)
        entries[new_media] = payload
        new_target = "../media/" + os.path.basename(new_media)
        for rel in rels:
            if rel.get("Type") == R + "/image":
                rel.set("Target", new_target)
        entries[rels_part] = ET.tostring(rels, encoding="utf-8")
        ct = ET.fromstring(entries["[Content_Types].xml"])
        if not any(item.get("Extension", "").lower() == new_ext for item in ct):
            child = ET.SubElement(ct, "{http://schemas.openxmlformats.org/package/2006/content-types}Default")
            child.set("Extension", new_ext)
            child.set("ContentType", "image/" + new_ext)
            entries["[Content_Types].xml"] = ET.tostring(ct, encoding="utf-8")
    return {"media_part": media_part, "target": new_target, "bytes": len(payload)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)
    source = plan["source_file"]
    if not os.path.isabs(source):
        source = os.path.join(args.materials, source)
    with zipfile.ZipFile(source) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    before = sorted(n for n in entries if n.startswith(("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/")))
    operations = []
    for index, op in enumerate(plan.get("operations", [])):
        evidence = op.get("source") or {}
        if not evidence.get("file") or not isinstance(evidence.get("span"), list):
            raise ValueError("operation %d lacks source evidence" % index)
        number = int(op["slide"])
        if op.get("op") == "set_notes":
            part = "ppt/notesSlides/notesSlide%d.xml" % number
            root = ET.fromstring(entries[part])
            texts = root.findall(".//{%s}t" % A)
            if not texts:
                raise ValueError("notes slide %d has no text body" % number)
            old = "".join(t.text or "" for t in texts)
            texts[0].text = op["text"]
            for text in texts[1:]:
                text.text = ""
            entries[part] = ET.tostring(root, encoding="utf-8")
            detail = {"old": old, "new": op["text"]}
        elif op.get("op") == "replace_image":
            raw = op["image"]["path"] if isinstance(op.get("image"), dict) else op["image"]
            new_path = raw if os.path.isabs(raw) else os.path.join(args.materials, raw)
            if not os.path.isfile(new_path):
                raise ValueError("replacement image not found: %s" % raw)
            detail = replace_image(entries, number, new_path, args.materials)
        else:
            part = "ppt/slides/slide%d.xml" % number
            root = ET.fromstring(entries[part])
            if op.get("op") in ("set_text", "set_bullets"):
                shape = find_shape(root, op.get("id"), op.get("ph"))
                if shape is None:
                    raise ValueError("slide %d target shape not found" % number)
                old = "".join(t.text or "" for t in shape.findall(".//{%s}t" % A))
                texts = op.get("bullets") if op.get("op") == "set_bullets" else [op["text"]]
                if not isinstance(texts, list) or not texts:
                    raise ValueError("operation %d has no replacement text" % index)
                rewrite_body(shape, [str(t) for t in texts], body_size(shape))
                detail = {"old": old, "new": texts}
            elif op.get("op") == "replace_text":
                old_text, new_text = op["old"], op["new"]
                count = 0
                for text in root.findall(".//{%s}t" % A):
                    if text.text and old_text in text.text:
                        text.text = text.text.replace(old_text, new_text)
                        count += 1
                expected = int(op.get("expected", 1))
                if count != expected:
                    raise ValueError("slide %d old text matched %d nodes, expected %d" % (number, count, expected))
                detail = {"old": old_text, "new": new_text, "count": count}
            else:
                raise ValueError("unsupported deck edit: %r" % op.get("op"))
            entries[part] = ET.tostring(root, encoding="utf-8")
        operations.append({"index": index, "op": op["op"], "slide": number, "status": "applied",
                           "source": evidence, "detail": detail})
    if not operations:
        raise ValueError("edit plan has no operations")
    out = os.path.abspath(args.out)
    outdir = os.path.dirname(out)
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    after = sorted(n for n in entries if n.startswith(("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/")))
    if before != after:
        raise ValueError("source-preserving edit changed slide/master/layout inventory")
    shutil.copy2(source, os.path.join(outdir, "source_original.pptx"))
    shutil.copy2(args.plan, os.path.join(outdir, "deck_edit_plan.json"))
    report = {"source_file": os.path.basename(source), "source_sha256": sha256(source), "edited_sha256": sha256(out),
              "operations": operations, "inventory_unchanged": True,
              "master_layout_preserved": True, "status": "complete"}
    with open(os.path.join(outdir, "deck_edit_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; operations=%d; inventory preserved" % (out, len(operations)))


if __name__ == "__main__":
    main()
