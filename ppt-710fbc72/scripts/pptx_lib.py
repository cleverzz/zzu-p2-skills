#!/usr/bin/env python3
"""Open XML presentation writer that preserves and actually uses a PPTX template.

Design notes
------------
* Every text body always contains at least one <a:p>; an empty <p:txBody> makes
  PowerPoint reject the whole package (0x80070570).
* Slides are built on real layouts (title / section / title+content / two
  content / picture), and geometry is taken from the layout placeholder, with
  the slide master as fallback, so the master typography stays in charge.
* Font sizes are chosen by measuring the text against the real placeholder box
  instead of a global hard-coded size, and the estimate is reported so the
  validator can flag overflow.
"""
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
PT = 12700

DEFAULT_BOXES = {
    "ctrTitle": (int(0.9 * EMU), int(2.1 * EMU), int(11.5 * EMU), int(1.6 * EMU)),
    "title": (int(0.6 * EMU), int(0.35 * EMU), int(12.1 * EMU), int(0.9 * EMU)),
    "subTitle": (int(1.4 * EMU), int(3.9 * EMU), int(10.5 * EMU), int(1.2 * EMU)),
    "body": (int(0.75 * EMU), int(1.45 * EMU), int(11.7 * EMU), int(4.7 * EMU)),
    "pic": (int(7.6 * EMU), int(1.5 * EMU), int(5.0 * EMU), int(4.6 * EMU)),
}

BODY_SIZES = [24, 22, 20, 18, 16]
TITLE_SIZES = [40, 36, 32, 28, 26, 24, 22]


def esc(value):
    return html.escape(str(value or ""), quote=True)


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# --------------------------------------------------------------------------
# text measuring
# --------------------------------------------------------------------------

def width_units(text):
    """Approximate rendered width in em units (CJK counted as one em)."""
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 0x2E80:
            total += 1.0
        elif ch in "iIlj.,;:'|!()[]":
            total += 0.30
        elif ch in "MW@%mw":
            total += 0.86
        elif ch == " ":
            total += 0.30
        else:
            total += 0.55
    return total


def box_pt(box, margins=True):
    """Return (width_pt, height_pt) of an EMU box, minus inner margins."""
    x, y, w, h = box
    w_pt = w / float(PT)
    h_pt = h / float(PT)
    if margins:
        w_pt -= 14.4          # 0.1in left + 0.1in right
        h_pt -= 7.2           # 0.05in top + 0.05in bottom
    return max(w_pt, 40.0), max(h_pt, 20.0)


def fit_paragraphs(paragraphs, box, sizes, indent_pt=0.0, bullet=True):
    """Pick the largest font size whose estimated text block fits the box."""
    w_pt, h_pt = box_pt(box)
    usable = max(w_pt - indent_pt, 30.0)
    chosen = sizes[-1]
    lines = 0
    for size in sizes:
        total_h = 0.0
        total_lines = 0
        for para in paragraphs:
            chars = width_units(para) * size
            per_line = max(usable - (14.0 * size / 20.0 if bullet else 0.0), 40.0)
            n = max(1, int(-(-chars // per_line)))
            total_lines += n
            total_h += n * size * 1.22 + 0.35 * size
        if total_h <= h_pt:
            return size, total_lines, False
    # nothing fits: keep the floor size and report honestly
    total_lines = 0
    for para in paragraphs:
        chars = width_units(para) * chosen
        per_line = max(usable - 14.0 * chosen / 20.0, 40.0)
        total_lines += max(1, int(-(-chars // per_line)))
    return chosen, total_lines, True


def fit_single_line(text, box, sizes, bold=False):
    w_pt, _ = box_pt(box)
    for size in sizes:
        factor = 1.0 if not bold else 1.02
        if width_units(text) * size * factor <= w_pt:
            return size
    return sizes[-1]


# --------------------------------------------------------------------------
# template introspection
# --------------------------------------------------------------------------

def _ph_list(root):
    """Collect placeholders of a slide/layout/master: [(type, idx, box or None)]."""
    out = []
    for sp in root.iter("{%s}sp" % P):
        nv = sp.find("./{%s}nvSpPr/{%s}nvPr" % (P, P))
        ph = nv.find("{%s}ph" % P) if nv is not None else None
        if ph is None:
            continue
        box = _xfrm(sp)
        out.append((ph.get('type') or 'obj', ph.get('idx') or '0', box))
    return out


def _xfrm(node):
    xfrm = node.find("./{%s}spPr/{%s}xfrm" % (P, A))
    if xfrm is None:
        return None
    off = xfrm.find("{%s}off" % A)
    ext = xfrm.find("{%s}ext" % A)
    if off is None or ext is None:
        return None
    try:
        return (int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy")))
    except (TypeError, ValueError):
        return None


def _layout_name(root):
    csld = root.find("{%s}cSld" % P)
    return (csld.get("name") if csld is not None else "") or ""


def scan_template(entries):
    """Return layout catalogue and master fallback geometry."""
    size = ET.fromstring(entries['ppt/presentation.xml']).find('{%s}sldSz' % P)
    master_ph = {'page': (int(size.get('cx')), int(size.get('cy')))} if size is not None else {}
    master_parts = sorted(n for n in entries if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
    if master_parts:
        try:
            root = ET.fromstring(entries[master_parts[0]])
            for ptype, idx, box in _ph_list(root):
                if box:
                    master_ph[(ptype, idx)] = box
                    master_ph.setdefault((ptype, "0"), box)
        except ET.ParseError:
            pass
    layouts = []
    for name in sorted(entries, key=lambda s: (len(s), s)):
        if not re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", name):
            continue
        try:
            root = ET.fromstring(entries[name])
        except ET.ParseError:
            continue
        phs = {}
        order = []
        for ptype, idx, box in _ph_list(root):
            key = (ptype, idx)
            if key not in phs:
                phs[key] = box
                order.append(key)
            # a layout may reuse type with different idx: keep both
            if (ptype, "0") not in phs:
                phs[(ptype, "0")] = box
        import posixpath
        rel_name = 'ppt/slideLayouts/_rels/' + os.path.basename(name) + '.rels'
        linked = [posixpath.normpath(posixpath.join('ppt/slideLayouts', rel.get('Target'))).lstrip('/')
                  for rel in ET.fromstring(entries[rel_name]) if rel.get('Type') == R+'/slideMaster']
        if len(linked) != 1 or linked[0] not in entries:
            continue
        geometry = {'page': master_ph['page']}
        for kind, num, rect in _ph_list(ET.fromstring(entries[linked[0]])):
            if rect:
                geometry[(kind,num)] = rect
                geometry.setdefault((kind,'0'),rect)
        layouts.append({'master':linked[0], 'geometry':geometry, "part": name, "target": "../slideLayouts/" + os.path.basename(name),
                        "name": _layout_name(root), "phs": phs, "order": order})
    return layouts, master_ph


def _has(layout, ptype):
    return any(k[0] == ptype for k in layout["order"])


def _body_keys(layout):
    return [k for k in layout['order'] if k[0] in ('obj', 'body', 'subTitle')]


def _name_match(layout, words):
    name = layout["name"].lower()
    return any(w in name for w in words)


def pick_layout(layouts, role, spec_layout=None):
    """Choose a real layout for a slide role; fall back progressively."""
    role = spec_layout or role or "content"
    if role == "title":
        for layout in layouts:
            if _has(layout, "ctrTitle"):
                return layout
    if role == "section":
        for layout in layouts:
            if _name_match(layout, ("节标题", "section header", "section")):
                return layout
    if role in ("two", "two_content", "comparison"):
        for layout in layouts:
            if len(_body_keys(layout)) >= 2 and _name_match(layout, ("两栏", "two content", "comparison", "比较", "内容与标题")):
                return layout
    if role in ("picture", "image"):
        for layout in layouts:
            if _has(layout, "pic"):
                return layout
    content_roles = ("content", "outline", "problem", "problem_methods", "methods", "results", "conclusion", "conclusion_limitations", "limitations", "section", "two", "picture")
    if role in content_roles:
        for layout in layouts:
            if _has(layout, "title") and len(_body_keys(layout)) == 1 and _name_match(
                    layout, ("标题和内容", "标题与内容", "title and content", "title and body", "仅标题", "title only")):
                return layout
        for layout in layouts:
            if _has(layout, "title") and _body_keys(layout):
                return layout
    for layout in layouts:
        if _has(layout, "ctrTitle"):
            return layout
    return layouts[0]


def layout_box(layout, master_ph, ptype, idx="0"):
    for key in ((ptype, idx), (ptype, "0")):
        box = layout["phs"].get(key)
        if box:
            return box
    ptype = {'obj':'body', 'ctrTitle':'title'}.get(ptype,ptype)
    for key in ((ptype, idx), (ptype, "0")):
        box = master_ph.get(key)
        if box:
            return box
    width, height = master_ph.get('page', (12192000, 6858000))
    fallback = DEFAULT_BOXES.get(ptype, DEFAULT_BOXES['body'])
    return tuple(int(v * s) for v, s in zip(fallback, (width/12192000, height/6858000)*2))


# --------------------------------------------------------------------------
# XML fragments
# --------------------------------------------------------------------------

def _para(text, size, bold=False, align=None, bullet=True):
    """One paragraph. `size` is in points and is written as hundredths (sz)."""
    sz = max(100, int(round(float(size) * 100)))
    ppr = ""
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    if align or not bullet or has_cjk:
        attrs = []
        if align:
            attrs.append('algn="%s"' % align)
        if not bullet:
            attrs.append('marL="0" indent="0"')
        if has_cjk:
            attrs.append('hangingPunct="1"')
        ppr = "<a:pPr %s>%s</a:pPr>" % (" ".join(attrs), "<a:buNone/>" if align or not bullet else "")
    language = "zh-CN" if has_cjk else "en-US"
    run = '<a:r><a:rPr lang="%s" sz="%d" b="%d"/><a:t>%s</a:t></a:r>' % (language, sz, 1 if bold else 0, esc(text))
    return '<a:p>%s%s<a:endParaRPr lang="%s" sz="%d"/></a:p>' % (ppr, run, language, sz)


def _body(paragraphs, size, box, ph_type="body", ph_idx="0", align=None, bullet=True, bold=False,
          shape_id=2, name="Text"):
    """A text shape with a guaranteed non-empty body."""
    x, y, w, h = box
    ph = '<p:ph type="%s" idx="%s"/>' % (ph_type, ph_idx) if ph_type else ""
    nvpr = "<p:nvPr>%s</p:nvPr>" % ph if ph else "<p:nvPr/>"
    paras = paragraphs or [""]
    content = "".join(_para(p, size, bold=bold, align=align, bullet=bullet) for p in paras)
    if not content:
        content = _para("", size)
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>%s</p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            '<p:txBody><a:bodyPr wrap="square" lIns="72000" tIns="36000" rIns="72000" bIns="36000"><a:normAutofit/></a:bodyPr><a:lstStyle/>%s</p:txBody></p:sp>'
            % (shape_id, esc(name), nvpr, x, y, w, h, content))


def _picture(rel_id, name, box, ph_idx=None, shape_id=20, item=None):
    x, y, w, h = box
    item = item or {}
    crop = item.get('crop') or {}
    src = '<a:srcRect %s/>' % ' '.join('%s="%d"' % (k,int(crop.get(k,0))) for k in 'ltrb') if any(crop.values()) else ''
    xf = ''.join(' %s="%d"' % (k,int(v)) for k,v in (item.get('transform') or {}).items() if k in ('rot','flipH','flipV'))
    nvpr = '<p:nvPr><p:ph type="pic" idx="%s"/></p:nvPr>' % ph_idx if ph_idx else "<p:nvPr/>"
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>%s</p:nvPicPr>'
            '<p:blipFill><a:blip r:embed="%s"/>%s<a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm%s><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
            % (shape_id, esc(name), nvpr, rel_id, src, xf, x, y, w, h))


def _slide_number(box, number, idx):
    x, y, w, h = box
    return ('<p:sp><p:nvSpPr><p:cNvPr id="90" name="Slide Number"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="sldNum" sz="quarter" idx="{int(idx)}"/></p:nvPr></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:fld id="{6C3B1B4E-1A2B-4C3D-9E8F-0123456789AB}" type="slidenum">'
            '<a:rPr lang="en-US"/><a:t>%d</a:t></a:fld></a:p></p:txBody></p:sp>' % (x, y, w, h, number))


def notes_xml(text):
    body = _para(text or "", 14, bullet=False)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            '<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp>'
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>' % (A, R, P, body))


def slide_xml(slide, layout, master_ph, image_rel=None, image_box=None, number=1):
    """Build one slide using the layout placeholders, never an empty text body.

    Returns (xml, fit) where fit records the chosen font size per block so the
    validator can flag estimated overflow instead of guessing.
    """
    shapes = []
    fit = {"title": None, "body": None, "second_body": None, "overflow": []}
    shape_id = 2
    role = slide.get("role") or "content"
    bullets = [b for b in (slide.get("bullets") or []) if str(b).strip()]

    # ---- title -----------------------------------------------------------
    title_text = str(slide.get("title") or "").strip()
    if title_text:
        if _has(layout, "ctrTitle"):
            ptype = "ctrTitle"
        elif _has(layout, "title"):
            ptype = "title"
        else:
            ptype = None
        title_idx = next((idx for kind,idx in layout['order'] if kind == ptype), '0')
        box = layout_box(layout, master_ph, ptype or 'title', title_idx)
        size = fit_single_line(title_text, box, TITLE_SIZES, bold=True)
        lines = 1
        if width_units(title_text) * size * 1.02 > box_pt(box)[0]:
            size, lines, over = fit_paragraphs([title_text], box, TITLE_SIZES, bullet=False)
            if over:
                fit['overflow'].append('title')
        fit['title'] = {'pt': size, 'lines': lines, 'box_pt': [round(box_pt(box)[0], 1), round(box_pt(box)[1], 1)]}
        shapes.append(_body([title_text], size, box, ph_type=ptype or "", ph_idx=title_idx, align="ctr" if ptype == "ctrTitle" else None,
                            bullet=False, bold=True, shape_id=shape_id, name="Title %d" % shape_id))
        shape_id += 1

    # ---- subtitle / body -------------------------------------------------
    body_keys = _body_keys(layout)
    if role == "title":
        if bullets:
            idx = "1"
            for key in body_keys:
                if key[0] == "subTitle":
                    idx = key[1]
                    break
            box = layout_box(layout, master_ph, "subTitle", idx)
            size, lines, over = fit_paragraphs(bullets, box, [24, 22, 20, 18, 16, 14], bullet=False)
            fit["body"] = {"pt": size, "lines": lines, "box_pt": [round(box_pt(box)[0], 1), round(box_pt(box)[1], 1)]}
            if over:
                fit["overflow"].append("subtitle")
            shapes.append(_body(bullets, size, box, ph_type="subTitle", ph_idx=idx, align="ctr", bullet=False,
                                shape_id=shape_id, name="Subtitle %d" % shape_id))
            shape_id += 1
    elif bullets and body_keys:
        ptype, idx = body_keys[0]
        box = layout_box(layout, master_ph, ptype, idx)
        position = (slide.get("image") or {}).get("position", "right")
        if image_rel and position != "full":
            original_box = box
            box = _shrink_for_image(box, position)
            if position == 'bottom':
                boundary = _image_region(position,layout,master_ph)[1]
                box = (box[0],box[1],box[2],min(box[3],boundary-original_box[1]-8*PT))
        box = slide.get('_text_region') or box
        size, lines, over = fit_paragraphs(bullets, box, BODY_SIZES)
        fit["body"] = {"pt": size, "lines": lines, "box_pt": [round(box_pt(box)[0], 1), round(box_pt(box)[1], 1)]}
        if over:
            fit["overflow"].append("body")
        shapes.append(_body(bullets, size, box, ph_type=ptype, ph_idx=idx,
                            shape_id=shape_id, name="Content %d" % shape_id))
        shape_id += 1

    # ---- second column ---------------------------------------------------
    right = [b for b in (slide.get("bullets_right") or []) if str(b).strip()]
    if right and len(body_keys) >= 2:
        ptype, idx = body_keys[1]
        box = layout_box(layout, master_ph, ptype, idx)
        size, lines, over = fit_paragraphs(right, box, BODY_SIZES)
        fit["second_body"] = {"pt": size, "lines": lines}
        if over:
            fit["overflow"].append("second_body")
        shapes.append(_body(right, size, box, ph_type=ptype, ph_idx=idx,
                            shape_id=shape_id, name="Content %d" % shape_id))
        shape_id += 1

    # ---- picture ---------------------------------------------------------
    if image_rel and image_box:
        pic_idx = None
        if role in ("picture", "image"):
            for key in layout["order"]:
                if key[0] == "pic":
                    pic_idx = key[1]
                    break
        picture = (slide.get('pictures') or [slide.get('image') or {}])[0]
        shapes.append(_picture(image_rel, picture.get('label') or picture.get('name') or 'Figure', image_box, pic_idx, item=picture))

    # ---- caption / credit ------------------------------------------------
    image_data = slide.get("image") or {}
    caption = str(image_data.get("caption") or "").strip()
    if caption and image_rel and image_box and image_data.get("position", "right") == "right":
        page_w, page_h = master_ph.get('page', (12192000, 6858000))
        region = _image_region('right', layout, master_ph)
        capbox = (region[0], int(page_h*.814), region[2], int(page_h*.053))
        capsize, caplines, capover = fit_paragraphs([caption], capbox, [10, 9, 8, 7], bullet=False)
        fit["caption"] = {"pt": capsize, "lines": caplines}
        if capover:
            fit["overflow"].append("caption")
        shapes.append(_body([caption], capsize, capbox, ph_type="", bullet=False,
                            shape_id=shape_id, name="Figure caption %d" % shape_id))
        shape_id += 1
    credit = image_data.get("credit") or slide.get("credit")
    if caption and not (image_rel and image_box and image_data.get("position", "right") == "right"):
        credit = caption + ((" | " + str(credit)) if credit else "")
    if credit:
        page_w, page_h = master_ph.get('page', (12192000, 6858000))
        cbox = (int(page_w*.045), int(page_h*.87), int(page_w*.82), int(page_h*.054))
        credit_size, credit_lines, credit_over = fit_paragraphs([str(credit)], cbox, [10, 9], bullet=False)
        if credit_over:
            fit['overflow'].append('credit')
        shapes.append(_body([str(credit)], credit_size, cbox, ph_type="", bullet=False,
                            shape_id=shape_id, name="Credit %d" % shape_id))
        shape_id += 1

    # ---- slide number ----------------------------------------------------
    num_box = None
    for key in layout["order"]:
        if key[0] == "sldNum":
            num_box = layout["phs"].get(key) or master_ph.get(("sldNum", "0"))
            break
    if num_box:
        shapes.append(_slide_number(num_box, number, key[1]))

    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"><p:cSld><p:spTree>'
           '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
           '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
           '%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>' % (A, R, P, "".join(shapes)))
    return xml, fit


def _shrink_for_image(box, position):
    x, y, w, h = box
    gap = int(0.18 * EMU)
    if position == "bottom":
        return (x, y, w, int(h * 0.52))
    return (x, y, int(w * 0.50) - gap, h)


def relationships(items):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="%s">' % PKG + "".join(
        '<Relationship Id="%s" Type="%s" Target="%s"/>' % (esc(i), esc(t), esc(target)) for i, t, target in items) + "</Relationships>")


def set_content_override(root, part_name, content_type):
    """Keep exactly one manifest override for each physical package part."""
    matches = [item for item in root if item.get("PartName") == part_name]
    node = matches[0] if matches else ET.Element("{%s}Override" % CT)
    node.set("PartName", part_name)
    node.set("ContentType", content_type)
    for duplicate in matches[1:]:
        root.remove(duplicate)
    if not matches:
        root.append(node)


def image_box(path, region, item=None):
    from picture_view import contain
    return contain(path, region, item or {})


def _image_region(position, layout, master_ph):
    width, height = master_ph.get('page', (12192000, 6858000))
    keys = _body_keys(layout)
    x, y, w, h = layout_box(layout, master_ph, *(keys[0] if keys else ('body','1')))
    w = min(w, int(width*.96)-x)
    h = min(h, int(height*.81)-y)
    if position == 'full':
        return x, y, w, h
    if position == 'bottom':
        return x, y + int(h*.56), w, int(h*.44)
    return x + int(w*.52), y, int(w*.48), h


# --------------------------------------------------------------------------
# package assembly
# --------------------------------------------------------------------------

def build(template, spec, out, materials):
    with zipfile.ZipFile(template) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    layouts, master_ph = scan_template(entries)
    if not layouts:
        raise ValueError("template has no slide layouts")

    old_notes_rels = entries.get("ppt/notesSlides/_rels/notesSlide1.xml.rels", b"").decode("utf-8", "replace")
    notes_master = re.search(r'Type="[^"]+/notesMaster" Target="([^"]+)"', old_notes_rels)
    notes_target = notes_master.group(1) if notes_master else "../notesMasters/notesMaster1.xml"
    need_notes_master = not any(n.startswith("ppt/notesMasters/") for n in entries)

    entries = {n: b for n, b in entries.items()
               if not n.startswith("ppt/slides/") and not n.startswith("ppt/notesSlides/")}

    ET.register_namespace("p", P)
    ET.register_namespace("a", A)
    ET.register_namespace("r", R)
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
        notes_rid = "rId%d" % next_id
        next_id += 1
        ET.SubElement(rels, "{%s}Relationship" % PKG,
                      {"Id": notes_rid, "Type": R + "/notesMaster", "Target": "notesMasters/notesMaster1.xml"})
        notes_list = pres.find("{%s}notesMasterIdLst" % P)
        if notes_list is None:
            notes_list = ET.Element("{%s}notesMasterIdLst" % P)
            pres.insert(1, notes_list)
        ET.SubElement(notes_list, "{%s}notesMasterId" % P, {"{%s}id" % R: notes_rid})
        resource = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "resources", "notes_master.txt")
        with open(resource, "rb") as f:
            entries["ppt/notesMasters/notesMaster1.xml"] = f.read()
        entries["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = relationships(
            [("rId1", R + "/theme", "../theme/theme2.xml")]).encode("utf-8")
        entries["ppt/theme/theme2.xml"] = entries["ppt/theme/theme1.xml"]
        set_content_override(overrides, "/ppt/notesMasters/notesMaster1.xml",
                             "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml")
        set_content_override(overrides, "/ppt/theme/theme2.xml",
                             "application/vnd.openxmlformats-officedocument.theme+xml")

    report_slides = []
    for index, slide in enumerate(spec.get("slides", []), 1):
        rid = "rId%d" % next_id
        next_id += 1
        ET.SubElement(slide_list, "{%s}sldId" % P, {"id": str(255 + index), "{%s}id" % R: rid})
        ET.SubElement(rels, "{%s}Relationship" % PKG,
                      {"Id": rid, "Type": REL_SLIDE, "Target": "slides/slide%d.xml" % index})

        layout = pick_layout(layouts, slide.get("role"), slide.get("layout"))
        from delivery_design import split_layout, style_content
        slide,layout = split_layout(slide,layouts,layout)
        master_ph = layout['geometry']
        slide_rels = [("rId1", R + "/slideLayout", layout["target"])]
        image_rel = None
        box = None
        image = slide.get("image") or {}
        if image:
            raw = image.get("path", "")
            source = raw if os.path.isabs(raw) else os.path.join(materials, raw)
            if not os.path.isfile(source):
                raise ValueError("slide %d image not found: %s" % (index, image.get("path")))
            ext = os.path.splitext(source)[1].lower().lstrip(".")
            if ext == "jpg":
                ext = "jpeg"
            if ext not in ("png", "jpeg"):
                raise ValueError("slide %d image must be PNG/JPEG; render PDF/vector figures first" % index)
            media = "ppt/media/source-image-%d.%s" % (index, ext)
            with open(source, "rb") as fh:
                entries[media] = fh.read()
            if not any(item.get("Extension", "").lower() == ext for item in overrides):
                ET.SubElement(overrides, "{%s}Default" % CT, {"Extension": ext, "ContentType": "image/" + ext})
            slide_rels.append(("rId2", REL_IMAGE, "../media/" + os.path.basename(media)))
            image_rel = "rId2"
            region = _image_region(image.get("position", "right"), layout, master_ph)
            if slide.get('role') in ('picture','image'):
                pic = next((k for k in layout['order'] if k[0]=='pic'), None)
                if pic:
                    region = layout_box(layout, master_ph, *pic)
            box = image_box(source, region, (slide.get('pictures') or [image])[0])

        if slide.get('tables') or len(slide.get('pictures', [])) > 1:
            from migration import add_objects
            slide_xml_str, fit_info = add_objects(slide, layout, master_ph, index, entries, slide_rels, overrides)
        elif image_rel:
            from visual_fit import place
            slide_xml_str, fit_info = place(slide,layout,master_ph,image_rel,box,index,source)
        else:
            slide_xml_str, fit_info = slide_xml(slide, layout, master_ph, image_rel, box, index)
        if not spec.get('adaptation_mode'):
            slide_xml_str = style_content(slide_xml_str,slide,fit_info)
        slide_rels.append(("rId3", R + "/notesSlide", "../notesSlides/notesSlide%d.xml" % index))
        entries["ppt/slides/slide%d.xml" % index] = slide_xml_str.encode("utf-8")
        entries["ppt/slides/_rels/slide%d.xml.rels" % index] = relationships(slide_rels).encode("utf-8")
        entries["ppt/notesSlides/notesSlide%d.xml" % index] = notes_xml(slide.get("notes", "")).encode("utf-8")
        entries["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % index] = relationships([
            ("rId1", R + "/notesMaster", notes_target), ("rId2", REL_SLIDE, "../slides/slide%d.xml" % index)]).encode("utf-8")
        for part, content in (("ppt/slides/slide%d.xml" % index, "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"),
                              ("ppt/notesSlides/notesSlide%d.xml" % index, "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml")):
            set_content_override(overrides, "/" + part, content)
        info = {"number": index, "role": slide.get("role"), "layout": layout["name"],
                'layout_part':layout['part'], 'master_part':layout['master'],
                "bullets": len(slide.get("bullets") or [])+len(slide.get("bullets_right") or []), "image": bool(image_rel),
                "font_pt": (fit_info.get("body") or {}).get("pt"), "fit": fit_info}
        report_slides.append(info)

    entries["ppt/presentation.xml"] = ET.tostring(pres, encoding="utf-8")
    entries["ppt/_rels/presentation.xml.rels"] = ET.tostring(rels, encoding="utf-8")
    entries["[Content_Types].xml"] = ET.tostring(overrides, encoding="utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return {"slides": report_slides, "layouts": [l["name"] for l in layouts]}
