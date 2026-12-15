#!/usr/bin/env python3
"""Apply evidence-bound, atomic edits to an existing SVG without redrawing it."""
import argparse
import hashlib
import html
import json
import os
import re
import shutil


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def one_tag(text, element_id):
    pattern = re.compile(r'<[A-Za-z][^>]*\bid="' + re.escape(element_id) + r'"[^>]*>')
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise ValueError("id %r matched %d elements; expected exactly 1" % (element_id, len(matches)))
    return matches[0]


def set_attribute(text, operation):
    match = one_tag(text, operation["id"])
    tag = match.group(0)
    attribute, value = operation["attribute"], str(operation["value"])
    if not re.match(r"^[A-Za-z_:][-A-Za-z0-9_:.]*$", attribute):
        raise ValueError("invalid attribute name: %r" % attribute)
    if attribute.lower() in ("d", "x", "x1", "x2", "y", "y1", "y2", "cx", "cy", "r", "width", "height"):
        raise ValueError("geometry attribute %r is not a style edit; use a reviewed data/layout workflow" % attribute)
    attr_pattern = re.compile(r'\b' + re.escape(attribute) + r'="[^"]*"')
    replacement = '%s="%s"' % (attribute, html.escape(value, quote=True))
    if attr_pattern.search(tag):
        new_tag = attr_pattern.sub(replacement, tag, count=1)
    else:
        new_tag = tag[:-1] + " " + replacement + ">"
    return text[:match.start()] + new_tag + text[match.end():], {"old": tag, "new": new_tag}


def set_text(text, operation):
    element_id = operation["id"]
    pattern = re.compile(r'(<text\b[^>]*\bid="' + re.escape(element_id) + r'"[^>]*>)(.*?)(</text>)', re.S)
    matches = list(pattern.finditer(text))
    if not matches:
        # also accept an id on the wrapping <g>, as produced by the diagram builders
        pattern = re.compile(r'(<g\b[^>]*\bid="' + re.escape(element_id) + r'"[^>]*>(?:(?!</?g\b|<text\b).)*<text\b[^>]*>)(.*?)(</text>)', re.S)
        matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise ValueError("text id %r matched %d elements" % (element_id, len(matches)))
    match = matches[0]
    content = match.group(2)
    tspan = re.search(r"<tspan[^>]*>", content)
    if tspan:
        # keep the first tspan shell so positioning attributes survive the edit
        replacement = (match.group(1) + tspan.group(0) + html.escape(str(operation["text"])) +
                       "</tspan>" + match.group(3))
    else:
        replacement = match.group(1) + html.escape(str(operation["text"])) + match.group(3)
    return text[:match.start()] + replacement + text[match.end():], {"old": content, "new": operation["text"]}


def replace_text(text, operation):
    old = str(operation["old"])
    new = str(operation["new"])
    expected = int(operation.get("expected", 1))
    pattern = re.compile(r"(>\s*)" + re.escape(old) + r"(\s*<)")
    matches = list(pattern.finditer(text))
    if len(matches) != expected:
        raise ValueError("text %r matched %d text nodes; expected %d" % (old, len(matches), expected))
    return pattern.sub(lambda m: m.group(1) + html.escape(new) + m.group(2), text), {"old": old, "new": new, "count": expected}


def reverse_line(text, operation):
    element_id = operation["id"]
    match = one_tag(text, element_id)
    if re.match(r'<g\b', match[0]):
        close = text.find('</g>', match.end())
        group = text[match.end():close]
        targets = list(re.finditer(r'<(?:path|line)\b[^>]*>', group))
        if close < 0 or '<g' in group or len(targets) != 1 or re.search(r'<(?:rect|circle|ellipse|polygon|polyline)\b', group):
            raise ValueError('ambiguous group; target the exact edge id')
        absolute_start = match.end() + targets[0].start()
        target = targets[0][0]
    else:
        absolute_start, target = match.start(), match[0]
    if re.match(r'<path\b', target):
        from svg_geometry import reverse_path
        attr = re.search(r'\sd="([^"]+)"', target)
        if not attr:
            raise ValueError('path must have a literal d attribute')
        new = reverse_path(attr[1])
        return (text[:absolute_start+attr.start(1)] + new + text[absolute_start+attr.end(1):],
                {'old': attr[1], 'new': new, 'id': element_id})
    if not re.match(r'<line\b', target):
        raise ValueError('select a line or an open path')
    line_match = re.match(r"<line\b[^>]*>", text[absolute_start:])
    tag = line_match.group(0)
    values = {}
    for name in ("x1", "x2", "y1", "y2"):
        found = re.search(r'\b%s="([^"]+)"' % name, tag)
        if not found:
            raise ValueError("line %r lacks %s" % (element_id, name))
        values[name] = found.group(1)
    new_tag = tag
    for name, value in (("x1", values["x2"]), ("x2", values["x1"]),
                        ("y1", values["y2"]), ("y2", values["y1"])):
        new_tag = re.sub(r'\b%s="[^"]*"' % name, '%s="%s"' % (name, value), new_tag, count=1)
    if not line_match or line_match.group(0) != tag:
        raise ValueError("failed to locate the complete line element")
    return text[:absolute_start] + new_tag + text[absolute_start + len(tag):], {"old": tag, "new": new_tag}


def recolor_marker(text, operation):
    marker = one_tag(text, operation["id"])
    if not marker.group(0).startswith("<marker"):
        raise ValueError("recolor_marker id must belong to a marker")
    end = text.find("</marker>", marker.end())
    if end < 0:
        raise ValueError("marker has no closing tag")
    region = text[marker.end():end]
    value = html.escape(str(operation["value"]), quote=True)
    updated, count = re.subn(r'\b(?:fill|stroke)="(?!none")[^"]*"', lambda m: m.group(0).split("=", 1)[0] + '="' + value + '"', region)
    if not count:
        raise ValueError("marker has no explicit fill/stroke to recolor")
    return text[:marker.end()] + updated + text[end:], {"marker": operation["id"], "color": value, "attributes": count}


def inventory(text):
    return {"ids": re.findall(r'\bid="([^"]+)"', text),
            "text_nodes": len(re.findall(r"<text\b", text)),
            "paths": len(re.findall(r"<path\b", text)),
            "lines": len(re.findall(r"<line\b", text)),
            "rects": len(re.findall(r"<rect\b", text))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)
    source_name = plan.get("source_file")
    if not source_name:
        raise ValueError("edit plan requires source_file")
    source = os.path.join(args.materials, source_name)
    text = open(source, encoding="utf-8").read()
    before = inventory(text)
    operations = []
    for index, operation in enumerate(plan.get("operations", [])):
        source_evidence = operation.get("source", {})
        if not source_evidence.get("file") or not isinstance(source_evidence.get("span"), list):
            raise ValueError("operation %d lacks literal source file/span" % index)
        kind = operation.get("op")
        if kind == "set_attribute":
            text, detail = set_attribute(text, operation)
        elif kind == "set_text":
            text, detail = set_text(text, operation)
        elif kind == "replace_text":
            text, detail = replace_text(text, operation)
        elif kind == "recolor_marker":
            text, detail = recolor_marker(text, operation)
        elif kind == "reverse_line":
            text, detail = reverse_line(text, operation)
        else:
            raise ValueError("unsupported edit operation: %r" % kind)
        operations.append({"index": index, "op": kind, "status": "applied",
                           "source": source_evidence, "detail": detail})
    if not operations:
        raise ValueError("edit plan has no operations; copy-only is not an edit")
    after = inventory(text)
    if before["ids"] != after["ids"]:
        raise ValueError("edit changed the element id inventory unexpectedly")
    for key in ("text_nodes", "paths", "lines", "rects"):
        if before[key] != after[key]:
            raise ValueError("edit changed %s count; source-preserving plan must not add/remove shapes" % key)

    out = os.path.abspath(args.out)
    outdir = os.path.dirname(out)
    os.makedirs(outdir, exist_ok=True)
    original = os.path.join(outdir, "source_original.svg")
    shutil.copy2(source, original)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    shutil.copy2(args.plan, os.path.join(outdir, "source_edit_plan.json"))
    report = {"source_file": source_name, "edited_file": os.path.basename(out),
              "original_copy": "source_original.svg", "source_sha256": sha256(source),
              "edited_sha256": sha256(out), "operations": operations,
              "source_preservation": {"ids_unchanged": True, "before": before, "after": after},
              "status": "complete"}
    report_path = os.path.join(outdir, "source_edit_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; operations=%d; source ids/text/shapes preserved" % (out, len(operations)))


if __name__ == "__main__":
    main()
