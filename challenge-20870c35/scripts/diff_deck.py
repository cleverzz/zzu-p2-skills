#!/usr/bin/env python3
"""Create a slide/shape/notes diff between two PPTX versions."""
import argparse
import hashlib
import json
import os
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pptx_lib import A, P, R


def slide_content(z, number):
    root = ET.fromstring(z.read("ppt/slides/slide%d.xml" % number))
    shapes = {}
    for shape in root.findall(".//{%s}sp" % P):
        props = shape.find("./{%s}nvSpPr/{%s}cNvPr" % (P, P))
        if props is not None:
            shapes[props.get("id")] = {"name": props.get("name"),
                                       "text": "\n".join(t.text or "" for t in shape.findall(".//{%s}t" % A))}
    images = []
    rel_part = "ppt/slides/_rels/slide%d.xml.rels" % number
    if rel_part in z.namelist():
        rels = ET.fromstring(z.read(rel_part))
        rel_map = {rel.get("Id"): rel for rel in rels if rel.get("Type", "").endswith("/image")}
        for blip in root.iter("{%s}blip" % A):
            rid = blip.get("{%s}embed" % R)
            rel = rel_map.get(rid)
            if rel is None:
                continue
            target = rel.get("Target") or ""
            part = posixpath.normpath(posixpath.join("ppt/slides", target))
            try:
                digest = hashlib.sha256(z.read(part)).hexdigest()
            except KeyError:
                digest = None
            images.append({"target": target, "sha256": digest})
    notes = ""
    note_part = "ppt/notesSlides/notesSlide%d.xml" % number
    if note_part in z.namelist():
        root = ET.fromstring(z.read(note_part))
        notes = "\n".join(t.text or "" for t in root.findall(".//{%s}t" % A))
    return shapes, notes, images


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("baseline")
    ap.add_argument("edited")
    ap.add_argument("--plan")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with zipfile.ZipFile(args.baseline) as before, zipfile.ZipFile(args.edited) as after:
        numbers = sorted({int(re.match(r"ppt/slides/slide(\d+)\.xml$", n).group(1)) for n in before.namelist()
                          if re.match(r"ppt/slides/slide(\d+)\.xml$", n)} |
                         {int(re.match(r"ppt/slides/slide(\d+)\.xml$", n).group(1)) for n in after.namelist()
                          if re.match(r"ppt/slides/slide(\d+)\.xml$", n)})
        changes = []
        for number in numbers:
            old_shapes, old_notes, old_images = slide_content(before, number)
            new_shapes, new_notes, new_images = slide_content(after, number)
            shape_changes = []
            for shape_id in sorted(set(old_shapes) | set(new_shapes)):
                old, new = old_shapes.get(shape_id), new_shapes.get(shape_id)
                if old != new:
                    shape_changes.append({"id": shape_id, "old": old, "new": new})
            if shape_changes or old_notes != new_notes or old_images != new_images:
                changes.append({"slide": number, "shapes": shape_changes,
                                "images": {"old": old_images, "new": new_images} if old_images != new_images else None,
                                "notes": {"old": old_notes, "new": new_notes} if old_notes != new_notes else None})
        template_parts = [n for n in before.namelist() if n.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/"))]
        unchanged = all(n in after.namelist() and before.read(n) == after.read(n) for n in template_parts)
    expected = None
    if args.plan:
        with open(args.plan, encoding="utf-8") as f:
            plan = json.load(f)
        expected = sorted({int(op["slide"]) for op in plan.get("operations", [])})
    actual = sorted({c["slide"] for c in changes})
    unexpected = sorted(set(actual) - set(expected)) if expected is not None else []
    missing = sorted(set(expected) - set(actual)) if expected is not None else []
    report = {"baseline": os.path.basename(args.baseline), "edited": os.path.basename(args.edited),
              "changed_slides": actual, "expected_slides": expected, "unexpected_slides": unexpected,
              "expected_but_unchanged": missing, "template_parts_unchanged": unchanged,
              "changes": changes, "status": "pass" if changes and not unexpected and not missing and unchanged else "fail"}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; changed=%s unexpected=%s status=%s" % (args.out, actual, unexpected, report["status"]))
    if report["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
