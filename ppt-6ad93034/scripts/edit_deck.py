#!/usr/bin/env python3
"""Apply evidence-bound edits without rebuilding the source deck.

Supported operations (each needs slide + source evidence):
  set_text       replace one shape's text, keeping a single paragraph
  set_bullets    replace one body shape with a list of paragraphs (keeps size)
  replace_text   exact old -> new inside one slide, expected match count
  set_notes      replace the speaker notes of one slide
  replace_image  swap the picture of one slide for another PNG/JPEG
  insert_image   add a source image to a slide without rebuilding the deck
"""
from deck_order import slide_order, speaker_part, rel_file
import argparse
import json
import os
import re
import shutil
import zipfile
import xml.etree.ElementTree as ET

from pptx_lib import A, P, EMU, PKG, _picture, sha256

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"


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
            if ph is not None and ph.get("idx", "0") == str(ph_idx):
                return shape
    return None


def rewrite_body(shape, texts, size):
    body = shape.find("{%s}txBody" % P)
    if body is None:
        raise ValueError("target shape has no txBody")
    from copy import deepcopy
    old = body.findall('{%s}p' % A)
    for p in old:
        body.remove(p)
    for i,text in enumerate(texts):
        p = para(text,size)
        if old:
            original = old[min(i,len(old)-1)]
            style = original.find('{%s}pPr' % A)
            props = original.find('./{%s}r/{%s}rPr' % (A,A))
            if style is not None:
                p.insert(0,deepcopy(style))
            if props is not None:
                run = p.find('{%s}r' % A)
                run[0] = deepcopy(props)
        body.append(p)


def replace_image(entries, part, new_path, shape_id):
    from picture_view import contain, view
    from pathlib import Path
    import hashlib
    ext = Path(new_path).suffix.lower().lstrip('.')
    if ext == 'jpg': ext = 'jpeg'
    if ext not in ('png', 'jpeg'):
        raise ValueError('replacement must be PNG/JPEG')
    root = ET.fromstring(entries[part])
    pics = [pic for pic in root.iter('{%s}pic' % P) if shape_id is None or
            pic.find('.//{%s}cNvPr' % P).get('id') == str(shape_id)]
    if len(pics) != 1:
        raise ValueError('specify one picture shape id from deck_order.py')
    pic = pics[0]
    fill = pic.find('{%s}blipFill' % P)
    blip = fill.find('{%s}blip' % A)
    if blip.get('{%s}link' % R) or list(blip.iter('{http://schemas.microsoft.com/office/drawing/2016/SVG/main}svgBlip')):
        raise ValueError('linked or vector picture requires review')
    old_crop = fill.find('{%s}srcRect' % A)
    if old_crop is not None:
        fill.remove(old_crop)
    xf = pic.find('./{%s}spPr/{%s}xfrm' % (P,A))
    if xf is None:
        raise ValueError('picture has no explicit destination box')
    off, size = xf.find('{%s}off' % A), xf.find('{%s}ext' % A)
    region = tuple(int(obj.get(key)) for obj,key in ((off,'x'),(off,'y'),(size,'cx'),(size,'cy')))
    x,y,w,h = contain(new_path,region,view(pic))
    off.attrib.update(x=str(x), y=str(y)); size.attrib.update(cx=str(w),cy=str(h))
    rel_path = rel_file(part)
    rels = ET.fromstring(entries[rel_path])
    used = {r.get('Id') for r in rels}
    rid = next('rId%d'%i for i in range(1,len(used)+2) if 'rId%d'%i not in used)
    payload = Path(new_path).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    media = 'ppt/media/replacement-%s.%s' % (digest, ext)
    entries[media] = payload
    ET.SubElement(rels, '{%s}Relationship' % PKG, {'Id':rid,'Type':R+'/image','Target':'../media/'+os.path.basename(media)})
    blip.set('{%s}embed'%R,rid)
    entries[part] = ET.tostring(root,encoding='utf-8')
    entries[rel_path] = ET.tostring(rels,encoding='utf-8')
    ct = ET.fromstring(entries['[Content_Types].xml'])
    if not any(r.get('Extension','').lower()==ext for r in ct):
        ET.SubElement(ct,'{%s}Default'%CT,{'Extension':ext,'ContentType':'image/'+ext})
        entries['[Content_Types].xml'] = ET.tostring(ct,encoding='utf-8')
    return {'media_part':media,'sha256':digest,'relationship':rid,'shape':pic.find('.//{%s}cNvPr'%P).get('id')}


def insert_image(entries, slide_part, new_path, position="right"):
    ext = os.path.splitext(new_path)[1].lower().lstrip(".")
    if ext == "jpg":
        ext = "jpeg"
    if ext not in ("png", "jpeg"):
        raise ValueError("inserted image must be PNG/JPEG")
    rels_part = rel_file(slide_part)
    if slide_part not in entries or rels_part not in entries:
        raise ValueError("missing relationship for " + slide_part)
    with open(new_path, "rb") as f:
        payload = f.read()
    rels = ET.fromstring(entries[rels_part])
    used = []
    for rel in rels:
        match = re.match(r"rId(\d+)$", rel.get("Id", ""))
        if match:
            used.append(int(match.group(1)))
    rid = "rId%d" % (max(used or [0]) + 1)
    media_part = "ppt/media/inserted-%s.%s" % (sha256(new_path), ext)
    entries[media_part] = payload
    ET.SubElement(rels, "{%s}Relationship" % PKG,
                  {"Id": rid, "Type": R + "/image", "Target": "../media/" + os.path.basename(media_part)})
    entries[rels_part] = ET.tostring(rels, encoding="utf-8")

    content_types = ET.fromstring(entries["[Content_Types].xml"])
    if not any(item.get("Extension", "").lower() == ext for item in content_types):
        ET.SubElement(content_types, "{%s}Default" % CT,
                      {"Extension": ext, "ContentType": "image/" + ext})
        entries["[Content_Types].xml"] = ET.tostring(content_types, encoding="utf-8")

    root = ET.fromstring(entries[slide_part])
    tree = root.find("{%s}cSld/{%s}spTree" % (P, P))
    if tree is None:
        raise ValueError("missing shape tree: " + slide_part)
    ids = []
    for node in root.iter("{%s}cNvPr" % P):
        try:
            ids.append(int(node.get("id")))
        except (TypeError, ValueError):
            pass
    shape_id = max(ids or [1]) + 1
    boxes = {
        "right": (int(7.85 * EMU), int(1.45 * EMU), int(4.65 * EMU), int(4.45 * EMU)),
        "bottom": (int(1.6 * EMU), int(4.0 * EMU), int(10.1 * EMU), int(2.4 * EMU)),
        "full": (int(0.7 * EMU), int(1.4 * EMU), int(11.9 * EMU), int(4.9 * EMU)),
    }
    from pptx_lib import image_box
    size = ET.fromstring(entries['ppt/presentation.xml']).find('{%s}sldSz' % P)
    sx, sy = int(size.get('cx')) / 12192000, int(size.get('cy')) / 6858000
    box = image_box(new_path, tuple(int(v * scale) for v, scale in zip(boxes.get(position, boxes['right']), (sx, sy, sx, sy))))
    picture_fragment = _picture(rid, os.path.basename(new_path), box, shape_id=shape_id)
    wrapper = '<root xmlns:p="%s" xmlns:a="%s" xmlns:r="%s">%s</root>' % (P, A, R, picture_fragment)
    tree.append(ET.fromstring(wrapper)[0])
    entries[slide_part] = ET.tostring(root, encoding="utf-8")
    return {"media_part": media_part, "relationship": rid, "position": position, "bytes": len(payload)}


def replace_phrase(root, old, new):
    if not old:
        raise ValueError('empty search text')
    count = 0
    for para_node in root.iter('{%s}p' % A):
        groups = [[]]
        for node in para_node:
            if node.tag in ('{%s}br'%A, '{%s}fld'%A):
                groups.append([])
            elif node.tag == '{%s}r'%A:
                groups[-1].extend(t for t in node.findall('{%s}t'%A) if t.text)
        for group in groups:
            starts = []
            line = ''
            for t in group:
                starts.append(len(line))
                line += t.text
            for found in reversed(list(re.finditer(re.escape(old), line))):
                first = max(j for j,s in enumerate(starts) if s <= found.start())
                last = max(j for j,s in enumerate(starts) if s < found.end())
                prefix = group[first].text[:found.start()-starts[first]]
                suffix = group[last].text[found.end()-starts[last]:]
                group[first].text = prefix + new
                for j in range(first+1,last+1):
                    group[j].text = ''
                group[last].text += suffix
                count += 1
    return count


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
    pages = slide_order(entries.__getitem__)
    operations = []
    for index, op in enumerate(plan.get("operations", [])):
        evidence = op.get("source") or {}
        if not evidence.get("file") or not isinstance(evidence.get("span"), list):
            raise ValueError("operation %d lacks source evidence" % index)
        number = int(op["slide"])
        if not 1 <= number <= len(pages):
            raise ValueError('page outside presentation order')
        part = pages[number-1]
        if op.get('op') == 'set_notes':
            note = speaker_part(entries.__getitem__,part)
            root = ET.fromstring(entries[note])
            bodies = [s for s in root.iter('{%s}sp'%P) if any(ph.get('type')=='body' for ph in s.iter('{%s}ph'%P))]
            if len(bodies)!=1:
                raise ValueError('Expected one notes body on page %d' % number)
            old = ''.join(t.text or '' for t in bodies[0].iter('{%s}t'%A))
            rewrite_body(bodies[0], op['text'].splitlines() or [''], body_size(bodies[0]))
            entries[note] = ET.tostring(root,encoding='utf-8')
            detail = {'old':old,'new':op['text'],'part':note}
        elif op.get("op") in ("replace_image", "insert_image"):
            raw = op["image"]["path"] if isinstance(op.get("image"), dict) else op["image"]
            new_path = raw if os.path.isabs(raw) else os.path.join(args.materials, raw)
            if not os.path.isfile(new_path):
                raise ValueError("image not found: %s" % raw)
            if op.get("op") == "replace_image":
                detail = replace_image(entries, part, new_path, op.get("id"))
            else:
                position = (op.get("image") or {}).get("position", op.get("position", "right")) \
                    if isinstance(op.get("image"), dict) else op.get("position", "right")
                detail = insert_image(entries, part, new_path, position)
        else:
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
                count = replace_phrase(root,old_text,new_text)
                expected = int(op.get("expected", 1))
                if count != expected:
                    raise ValueError("slide %d matched %d phrases, expected %d" % (number, count, expected))
                detail = {"old": old_text, "new": new_text, "count": count}
            else:
                raise ValueError("unsupported deck edit: %r" % op.get("op"))
            entries[part] = ET.tostring(root, encoding="utf-8")
        operations.append({"index": index, "op": op["op"], "part": part, "slide": number, "status": "applied",
                           "source": evidence, "detail": detail})
    if not operations:
        raise ValueError("edit plan has no operations")
    out = os.path.abspath(args.out)
    if os.path.normcase(os.path.realpath(out)) == os.path.normcase(os.path.realpath(source)):
        raise ValueError("Output must differ from original deck")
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
