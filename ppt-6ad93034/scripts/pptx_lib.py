#!/usr/bin/env python3
"""Small Open XML presentation writer that preserves an actual PPTX template."""
import hashlib
import html
import os
import re
import zipfile
import xml.etree.ElementTree as ET

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_SLIDE = R + "/slide"
REL_IMAGE = R + "/image"
EMU = 914400


def esc(value):
    return html.escape(str(value or ""), quote=True)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def shape(shape_id, name, text, x, y, w, h, size=2000, placeholder=None, bold=False, bullet=True, align="l"):
    paragraphs = text if isinstance(text, list) else [text]
    body = []
    for value in paragraphs:
        ppr = '<a:pPr marL="285750" indent="-228600"><a:buChar char="•"/></a:pPr>' if bullet else '<a:pPr algn="%s"/>' % align
        body.append('<a:p>%s<a:r><a:rPr lang="en-US" sz="%d" b="%d"/><a:t>%s</a:t></a:r><a:endParaRPr lang="en-US" sz="%d"/></a:p>' %
                    (ppr, size, 1 if bold else 0, esc(value), size))
    ph = '' if placeholder is False else '<p:ph%s/>' % ((' type="%s"' % placeholder) if placeholder else ' idx="1"')
    return '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>%s</p:nvPr></p:nvSpPr>' % (shape_id, esc(name), ph) + \
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>' % (x, y, w, h) + \
        '<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>%s</p:txBody></p:sp>' % "".join(body)


def title_shape(shape_id, text):
    value = '<a:p><a:r><a:rPr lang="en-US" sz="3000" b="1"/><a:t>%s</a:t></a:r><a:endParaRPr lang="en-US" sz="3000"/></a:p>' % esc(text)
    return '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="Title 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>' % shape_id + \
        '<p:spPr><a:xfrm><a:off x="548640" y="320040"/><a:ext cx="11094720" cy="731520"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>' + \
        '<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>%s</p:txBody></p:sp>' % value


def picture(rel_id, name, x, y, w, h):
    return '<p:pic><p:nvPicPr><p:cNvPr id="20" name="%s"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>' % esc(name) + \
        '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>' % rel_id + \
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>' % (x, y, w, h)


def slide_xml(slide, image_rel=None, image_box=None):
    has_image = bool(image_rel)
    body_w = int(6.8 * EMU) if has_image else int(11.7 * EMU)
    shapes = [title_shape(2, slide.get("title")), shape(3, "Content 1", slide.get("bullets", []), int(.75 * EMU), int(1.35 * EMU), body_w, int(4.75 * EMU), 2000),
              shape(4, "Evidence 1", slide.get("evidence_label", "See slide_map.json"), int(.75 * EMU), int(6.72 * EMU), int(11.7 * EMU), int(.35 * EMU), 1100, placeholder=False, bullet=False),
              shape(5, "Slide Number 1", str(slide.get("number", "")), int(12.15 * EMU), int(6.75 * EMU), int(.5 * EMU), int(.3 * EMU), 1100, placeholder=False, bullet=False, align="r")]
    if has_image:
        shapes.append(picture(image_rel, slide.get("image", {}).get("name", "Source figure"), *image_box))
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree>' % (A, R, P) + \
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>' + \
        "".join(shapes) + '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'


def notes_xml(text):
    value = '<a:p><a:r><a:rPr lang="en-US" sz="1400"/><a:t>%s</a:t></a:r><a:endParaRPr lang="en-US" sz="1400"/></a:p>' % esc(text)
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree>' % (A, R, P) + \
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>' + \
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp>' % value + \
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>'


def relationships(items):
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="%s">' % PKG + "".join(
        '<Relationship Id="%s" Type="%s" Target="%s"/>' % (esc(i), esc(t), esc(target)) for i, t, target in items) + '</Relationships>'


def image_box(path):
    x, y, w, h = int(7.85 * EMU), int(1.45 * EMU), int(4.65 * EMU), int(4.45 * EMU)
    try:
        from PIL import Image
        with Image.open(path) as im:
            iw, ih = im.size
        scale = min(w / float(iw), h / float(ih))
        nw, nh = int(iw * scale), int(ih * scale)
        return x + (w - nw) // 2, y + (h - nh) // 2, nw, nh
    except Exception:
        return x, y, w, h


def build(template, spec, out, materials):
    with zipfile.ZipFile(template) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    old_slide_rels = entries.get("ppt/slides/_rels/slide1.xml.rels", b"").decode("utf-8", errors="replace")
    layout = re.search(r'Target="(\.\./slideLayouts/[^"]+)"', old_slide_rels)
    layout_target = layout.group(1) if layout else "../slideLayouts/slideLayout1.xml"
    old_notes_rels = entries.get("ppt/notesSlides/_rels/notesSlide1.xml.rels", b"").decode("utf-8", errors="replace")
    notes_master = re.search(r'Type="[^"]+/notesMaster" Target="([^"]+)"', old_notes_rels)
    notes_target = notes_master.group(1) if notes_master else "../notesMasters/notesMaster1.xml"
    need_notes_master = not any(n.startswith("ppt/notesMasters/") for n in entries)
    entries = {n: b for n, b in entries.items() if not n.startswith("ppt/slides/") and not n.startswith("ppt/notesSlides/")}

    ET.register_namespace("p", P); ET.register_namespace("a", A); ET.register_namespace("r", R)
    pres = ET.fromstring(entries["ppt/presentation.xml"])
    slide_list = pres.find("{%s}sldIdLst" % P)
    if slide_list is None:
        slide_list = ET.Element("{%s}sldIdLst" % P)
        pres.insert(1, slide_list)
    for child in list(slide_list):
        slide_list.remove(child)
    rels = ET.fromstring(entries["ppt/_rels/presentation.xml.rels"])
    for rel in list(rels):
        if rel.get("Type") == REL_SLIDE:
            rels.remove(rel)
    used = [int(m.group(1)) for rel in rels for m in [re.match(r"rId(\d+)$", rel.get("Id", ""))] if m]
    next_id = max(used or [0]) + 1
    overrides = ET.fromstring(entries["[Content_Types].xml"])
    for item in list(overrides):
        if item.get("PartName", "").startswith(("/ppt/slides/", "/ppt/notesSlides/")):
            overrides.remove(item)
    if need_notes_master:
        notes_rid = "rId%d" % next_id; next_id += 1
        ET.SubElement(rels, "{%s}Relationship" % PKG,
                      {"Id": notes_rid, "Type": R + "/notesMaster", "Target": "notesMasters/notesMaster1.xml"})
        notes_list = pres.find("{%s}notesMasterIdLst" % P)
        if notes_list is None:
            notes_list = ET.Element("{%s}notesMasterIdLst" % P)
            pres.insert(1, notes_list)
        ET.SubElement(notes_list, "{%s}notesMasterId" % P, {"{%s}id" % R: notes_rid})
        resource = os.path.join(os.path.dirname(__file__), "..", "resources", "notes_master.txt")
        entries["ppt/notesMasters/notesMaster1.xml"] = open(resource, "rb").read()
        entries["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = relationships([
            ("rId1", R + "/theme", "../theme/theme2.xml")]).encode("utf-8")
        entries["ppt/theme/theme2.xml"] = entries["ppt/theme/theme1.xml"]
        ET.SubElement(overrides, "{%s}Override" % CT,
                      {"PartName": "/ppt/notesMasters/notesMaster1.xml",
                       "ContentType": "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"})
        ET.SubElement(overrides, "{%s}Override" % CT,
                      {"PartName": "/ppt/theme/theme2.xml",
                       "ContentType": "application/vnd.openxmlformats-officedocument.theme+xml"})

    for index, slide in enumerate(spec.get("slides", []), 1):
        rid = "rId%d" % next_id; next_id += 1
        ET.SubElement(slide_list, "{%s}sldId" % P, {"id": str(255 + index), "{%s}id" % R: rid})
        ET.SubElement(rels, "{%s}Relationship" % PKG, {"Id": rid, "Type": REL_SLIDE, "Target": "slides/slide%d.xml" % index})
        slide_rels = [("rId1", R + "/slideLayout", layout_target)]
        image_rel = None; box = None
        image = slide.get("image") or {}
        if image:
            source = os.path.join(materials, image.get("path", ""))
            if not os.path.isfile(source):
                raise ValueError("slide %d image not found: %s" % (index, image.get("path")))
            ext = os.path.splitext(source)[1].lower().lstrip(".")
            if ext == "jpg": ext = "jpeg"
            if ext not in ("png", "jpeg"):
                raise ValueError("slide %d image must be PNG/JPEG; render PDF/vector figures first" % index)
            media = "ppt/media/source-image-%d.%s" % (index, ext)
            entries[media] = open(source, "rb").read()
            if not any(item.get("Extension", "").lower() == ext for item in overrides):
                ET.SubElement(overrides, "{%s}Default" % CT, {"Extension": ext, "ContentType": "image/" + ext})
            slide_rels.append(("rId2", REL_IMAGE, "../media/" + os.path.basename(media)))
            image_rel, box = "rId2", image_box(source)
        slide = dict(slide, number=index)
        entries["ppt/slides/slide%d.xml" % index] = slide_xml(slide, image_rel, box).encode("utf-8")
        entries["ppt/slides/_rels/slide%d.xml.rels" % index] = relationships(slide_rels).encode("utf-8")
        entries["ppt/notesSlides/notesSlide%d.xml" % index] = notes_xml(slide.get("notes", "")).encode("utf-8")
        entries["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % index] = relationships([
            ("rId1", R + "/notesMaster", notes_target), ("rId2", REL_SLIDE, "../slides/slide%d.xml" % index)]).encode("utf-8")
        for part, content in (("ppt/slides/slide%d.xml" % index, "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"),
                              ("ppt/notesSlides/notesSlide%d.xml" % index, "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml")):
            ET.SubElement(overrides, "{%s}Override" % CT, {"PartName": "/" + part, "ContentType": content})
    entries["ppt/presentation.xml"] = ET.tostring(pres, encoding="utf-8")
    entries["ppt/_rels/presentation.xml.rels"] = ET.tostring(rels, encoding="utf-8")
    entries["[Content_Types].xml"] = ET.tostring(overrides, encoding="utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
