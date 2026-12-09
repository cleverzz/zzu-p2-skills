#!/usr/bin/env python3
"""Build an editable, source-spanned SVG and a machine-checkable layout audit."""
import argparse
import html
import json
import math
import os
import re

EDGE_STYLE = {
    "activation": {"color": "#2166ac", "dash": None, "marker": "arrow", "label": "activation"},
    "inhibition": {"color": "#b2182b", "dash": None, "marker": "tee", "label": "inhibition"},
    "phosphorylation": {"color": "#e08214", "dash": None, "marker": "arrow", "label": "phosphorylation (P)", "badge": "P"},
    "ubiquitination": {"color": "#762a83", "dash": "4,3", "marker": "arrow", "label": "ubiquitination (Ub)", "badge": "Ub"},
    "binding": {"color": "#762a83", "dash": None, "marker": "diamond", "label": "binding / interaction (undirected)"},
    "recruitment": {"color": "#1b7837", "dash": "5,3", "marker": "arrow", "label": "recruitment"},
    "transport": {"color": "#00868b", "dash": "7,4", "marker": "arrow", "label": "transport / translocation"},
    "containment": {"color": "#1b7837", "dash": "5,3", "marker": "diamond", "label": "containment"},
    "causality": {"color": "#555555", "dash": "5,3", "marker": "arrow", "label": "causality"},
    "other": {"color": "#666666", "dash": "3,3", "marker": "arrow", "label": "other (read source evidence)"},
}
COMPARTMENT_ORDER = {"extracellular": 0, "membrane": 1, "cytoplasm": 2, "nucleus": 3}
KIND_FILL = {"gene": "#eef4fb", "protein": "#fff7e6", "complex": "#f3e8f5",
             "cell_type": "#e8f5e9", "biological_process": "#f0f4f8", "compartment": "#ffffff"}


def esc(value):
    return html.escape(str(value), quote=True)


def norm(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def marker_id(relation_type):
    return "marker-" + re.sub(r"[^A-Za-z0-9_.-]", "-", str(relation_type or "other"))


def display_width(text):
    return sum(2 if ord(ch) > 255 else 1 for ch in str(text))


def wrap_label(text, max_width=24, max_lines=3):
    text = str(text)
    if display_width(text) <= max_width:
        return [text]
    lines, current, width = [], "", 0
    tokens = re.findall(r"[A-Za-z0-9_+\-]+\s*|.", text)
    for token in tokens:
        tw = display_width(token)
        if current and width + tw > max_width:
            lines.append(current.strip())
            current, width = "", 0
        current += token
        width += tw
    if current.strip():
        lines.append(current.strip())
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


def encoded_colors(er):
    encoding = er.get("data_encoding") or {}
    values = encoding.get("values") or {}
    if encoding.get("property") != "fill" or not values:
        return {}, None
    numeric = {k: float(v) for k, v in values.items() if isinstance(v, (int, float))}
    if not numeric:
        return {}, None
    low, high = min(numeric.values()), max(numeric.values())

    def mix(a, b, t):
        return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))

    blue, white, red = (33, 102, 172), (247, 247, 247), (178, 24, 43)
    colors = {}
    for eid, value in numeric.items():
        if high == low:
            colors[eid] = "#f7f7f7"
        elif value <= (low + high) / 2:
            colors[eid] = mix(blue, white, (value - low) / (high - low) * 2)
        else:
            colors[eid] = mix(white, red, (value - (low + high) / 2) / (high - low) * 2)
    return colors, {"label": encoding.get("label") or "source value", "min": low, "max": high}


def reachable(start, target, edges, skip=None):
    stack, seen = [start], set()
    while stack:
        node = stack.pop()
        if node == target:
            return True
        if node in seen:
            continue
        seen.add(node)
        for edge in edges:
            if edge is skip:
                continue
            if edge["from"] == node:
                stack.append(edge["to"])
    return False


def boundary(center_from, center_to, box_from, box_to):
    x1, y1 = center_from
    x2, y2 = center_to
    dx, dy = x2 - x1, y2 - y1
    if not dx and not dy:
        return center_from, center_to

    def point(center, box, vx, vy):
        hw, hh = box["width"] / 2.0 + 3, box["height"] / 2.0 + 3
        candidates = []
        if vx:
            candidates.append(hw / abs(vx))
        if vy:
            candidates.append(hh / abs(vy))
        scale = min(candidates) if candidates else 0
        return center[0] + vx * scale, center[1] + vy * scale

    return point(center_from, box_from, dx, dy), point(center_to, box_to, -dx, -dy)


def segment_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def segment_hits_rect(a, b, box):
    left, right = box["x"], box["x"] + box["width"]
    top, bottom = box["y"], box["y"] + box["height"]
    corners = [(left, top), (right, top), (right, bottom), (left, bottom)]
    if any(left <= p[0] <= right and top <= p[1] <= bottom for p in (a, b)):
        return True
    return any(segment_cross(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default=None)
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "entities_relations.json"), encoding="utf-8") as f:
        er = json.load(f)

    all_entities = {e["id"]: e for e in er.get("entities", [])}
    entities = {eid: e for eid, e in all_entities.items()
                if e.get("selected", e.get("kind") != "unit_value") and e.get("kind") != "unit_value"}
    by_name = {}
    for eid, entity in entities.items():
        by_name.setdefault(norm(entity["text"]), eid)
    edges, unresolved = [], []
    for relation in er.get("relations", []):
        if not relation.get("selected", True):
            continue
        source = relation.get("from_id") or by_name.get(norm(relation.get("from")))
        target = relation.get("to_id") or by_name.get(norm(relation.get("to")))
        if source in entities and target in entities and source != target:
            edges.append({"from": source, "to": target, "relation": relation, "feedback": False})
        else:
            unresolved.append({"from": relation.get("from"), "to": relation.get("to"),
                               "type": relation.get("type"), "evidence": relation.get("evidence")})

    # Keep an acyclic forward set; only the edge closing an existing path is
    # treated as feedback, so a two-node cycle never makes both edges recede.
    forward = []
    for edge in edges:
        if reachable(edge["to"], edge["from"], forward):
            edge["feedback"] = True
        else:
            forward.append(edge)
    indegree = {eid: 0 for eid in entities}
    outgoing = {eid: [] for eid in entities}
    for edge in forward:
        indegree[edge["to"]] += 1
        outgoing[edge["from"]].append(edge["to"])
    queue = sorted([eid for eid, degree in indegree.items() if degree == 0],
                   key=lambda eid: entities[eid]["text"])
    rank = {eid: 0 for eid in entities}
    visited = []
    while queue:
        node = queue.pop(0)
        visited.append(node)
        for target in outgoing[node]:
            rank[target] = max(rank[target], rank[node] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
                queue.sort(key=lambda eid: entities[eid]["text"])
    for eid in entities:
        if eid not in visited:
            rank[eid] = max(rank.values()) + 1 if rank else 0

    boxes = {}
    for eid, entity in entities.items():
        lines = wrap_label(entity["text"])
        width = min(240, max(112, max(display_width(line) for line in lines) * 8.5 + 28))
        height = 28 + 22 * len(lines)
        boxes[eid] = {"width": width, "height": height, "lines": lines}

    levels = {}
    for eid in entities:
        levels.setdefault(rank[eid], []).append(eid)
    for ids in levels.values():
        ids.sort(key=lambda eid: entities[eid]["text"])
    # Barycentric passes reduce crossings while preserving the scientific ranks.
    ordered_levels = sorted(levels)
    for _ in range(4):
        for level_index in range(1, len(ordered_levels)):
            level = ordered_levels[level_index]
            order = {eid: i for i, eid in enumerate(levels[ordered_levels[level_index - 1]])}
            levels[level].sort(key=lambda eid: sum(order.get(edge["from"], 0) for edge in forward
                                                   if edge["to"] == eid) /
                               max(1, sum(1 for edge in forward if edge["to"] == eid)))
        for level_index in range(len(ordered_levels) - 2, -1, -1):
            level = ordered_levels[level_index]
            order = {eid: i for i, eid in enumerate(levels[ordered_levels[level_index + 1]])}
            levels[level].sort(key=lambda eid: sum(order.get(edge["to"], 0) for edge in forward
                                                   if edge["from"] == eid) /
                               max(1, sum(1 for edge in forward if edge["from"] == eid)))

    encoded, encoding_legend = encoded_colors(er)
    explicit_compartments = {e.get("compartment") for e in entities.values() if e.get("compartment")}
    compartment_columns = []
    if explicit_compartments:
        present = set(explicit_compartments)
        if any(not e.get("compartment") for e in entities.values()):
            present.add("unspecified")
        ordered = sorted(present, key=lambda c: (COMPARTMENT_ORDER.get(c, 90), c))
        rank_width = 0
        for ids in levels.values():
            for compartment in ordered:
                group = [eid for eid in ids if (entities[eid].get("compartment") or "unspecified") == compartment]
                rank_width = max(rank_width, sum(boxes[eid]["width"] for eid in group) + 24 * max(0, len(group) - 1))
        column_width = max(230, rank_width + 54)
        canvas_width = int(80 + column_width * len(ordered))
        positions = {}
        for column, compartment in enumerate(ordered):
            ids = [eid for eid, e in entities.items() if (e.get("compartment") or "unspecified") == compartment]
            x0 = 40 + column * column_width
            compartment_columns.append({"name": compartment, "x": x0, "width": column_width, "nodes": ids})
            y = 112
            for level in sorted(levels):
                group = [eid for eid in levels[level] if eid in ids]
                if not group:
                    continue
                row_width = sum(boxes[eid]["width"] for eid in group) + 24 * (len(group) - 1)
                x = x0 + (column_width - row_width) / 2.0
                for eid in group:
                    positions[eid] = (x + boxes[eid]["width"] / 2.0, y + boxes[eid]["height"] / 2.0)
                    x += boxes[eid]["width"] + 24
                y += max(boxes[eid]["height"] for eid in group) + 62
    else:
        margin, horizontal_gap, vertical_gap = 70, 56, 76
        row_widths = {}
        for level, ids in levels.items():
            row_widths[level] = sum(boxes[eid]["width"] for eid in ids) + horizontal_gap * max(0, len(ids) - 1)
        canvas_width = int(max(560, max(row_widths.values(), default=0) + 2 * margin, 460))
        positions = {}
        y = 92
        for level in sorted(levels):
            ids = levels[level]
            x = (canvas_width - row_widths[level]) / 2.0
            for eid in ids:
                box = boxes[eid]
                positions[eid] = (x + box["width"] / 2.0, y + box["height"] / 2.0)
                x += box["width"] + horizontal_gap
            y += max(boxes[eid]["height"] for eid in ids) + vertical_gap

    node_bounds = {}
    overlaps = []
    ids = list(entities)
    for eid in ids:
        x, ypos = positions[eid]
        box = boxes[eid]
        node_bounds[eid] = {"x": x - box["width"] / 2, "y": ypos - box["height"] / 2,
                            "width": box["width"], "height": box["height"]}
    for i, left in enumerate(ids):
        a = node_bounds[left]
        for right in ids[i + 1:]:
            b = node_bounds[right]
            if (a["x"] < b["x"] + b["width"] and a["x"] + a["width"] > b["x"] and
                    a["y"] < b["y"] + b["height"] and a["y"] + a["height"] > b["y"]):
                overlaps.append([left, right])

    used = sorted(set(edge["relation"].get("type", "other") for edge in edges))
    legend_height = 38 + 24 * len(used) + (22 if any(e["feedback"] for e in edges) else 0)
    if encoding_legend:
        legend_height += 48
    measurements = [d for d in er.get("data_values", []) if d.get("selected")]
    annotations = [e for e in er.get("entities", []) if e.get("kind") == "unit_value" and e.get("selected")]
    annotation_count = len(measurements) + len(annotations)
    annotation_height = 36 + 20 * min(annotation_count, 12) if annotation_count else 0
    last_bottom = max((b["y"] + b["height"] for b in node_bounds.values()), default=80)
    compartment_bands = [{"x": c["x"] + 4, "y": 72, "width": c["width"] - 8,
                          "height": last_bottom - 42, "name": c["name"]}
                         for c in compartment_columns]
    legend_y = last_bottom + 60
    canvas_height = int(legend_y + legend_height + annotation_height + 45)

    title = args.title if args.title is not None else (er.get("title") or er.get("case_id") or "diagram")
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' %
           (canvas_width, canvas_height, canvas_width, canvas_height)]
    svg.append('<title>%s</title>' % esc(title))
    svg.append('<defs>')
    for relation_type in used:
        style = EDGE_STYLE.get(relation_type, EDGE_STYLE["other"])
        marker = marker_id(relation_type)
        if style["marker"] == "tee":
            shape = '<path d="M8,1 L8,9" stroke="%s" stroke-width="2"/>' % style["color"]
        elif style["marker"] == "diamond":
            shape = '<path d="M5,1 L9,5 L5,9 L1,5 z" fill="%s"/>' % style["color"]
        else:
            shape = '<path d="M0,0 L10,5 L0,10 z" fill="%s"/>' % style["color"]
        svg.append('<marker id="%s" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">%s</marker>' %
                   (marker, shape))
    svg.append('</defs>')
    if title:
        svg.append('<g id="title"><text x="%.1f" y="38" text-anchor="middle" font-size="22" font-weight="bold">%s</text></g>' %
                   (canvas_width / 2.0, esc(title)))

    if compartment_bands:
        svg.append('<g id="compartments">')
        for index, band in enumerate(compartment_bands):
            svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" stroke="#aab4bf" stroke-dasharray="6,4"/>' %
                       (band["x"], band["y"], band["width"], band["height"], "#f5f8fa" if index % 2 == 0 else "#ffffff"))
            svg.append('<text x="%.1f" y="94" text-anchor="middle" font-size="16" font-weight="bold" fill="#556575">%s</text>' %
                       (band["x"] + band["width"] / 2, esc(band["name"])))
        svg.append('</g>')

    geometry = []
    svg.append('<g id="edges">')
    for index, edge in enumerate(edges):
        relation = edge["relation"]
        style = EDGE_STYLE.get(relation.get("type"), EDGE_STYLE["other"])
        x1, y1 = positions[edge["from"]]
        x2, y2 = positions[edge["to"]]
        src = relation.get("source", {})
        dash = ' stroke-dasharray="%s"' % style["dash"] if style["dash"] else ""
        comment = '<!-- src: %s#%s relation:%s from:%s to:%s -->' % (
            esc(src.get("file", "?")), esc(src.get("span", "?")), esc(relation.get("type", "other")),
            esc(relation.get("from", "")), esc(relation.get("to", "")))
        svg.append(comment)
        if edge["feedback"]:
            start, end = boundary((x1, y1), (x2, y2), boxes[edge["from"]], boxes[edge["to"]])
            route_x = canvas_width - 24
            path = "M %.1f %.1f C %.1f %.1f, %.1f %.1f, %.1f %.1f" % (
                start[0], start[1], route_x, start[1], route_x, end[1], end[0], end[1])
            svg.append('<g id="relation-%d" class="relation feedback"><path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s marker-end="url(#%s)"><title>%s</title></path></g>' %
                       (index, path, style["color"], dash, marker_id(relation.get("type", "other")), esc(relation.get("evidence", ""))))
            geometry.append({"index": index, "feedback": True, "path": path})
        elif rank[edge["from"]] == rank[edge["to"]]:
            start, end = boundary((x1, y1), (x2, y2), boxes[edge["from"]], boxes[edge["to"]])
            top = min(node_bounds[edge["from"]]["y"], node_bounds[edge["to"]]["y"]) - 30
            path = "M %.1f %.1f C %.1f %.1f, %.1f %.1f, %.1f %.1f" % (
                start[0], start[1], start[0], top, end[0], top, end[0], end[1])
            svg.append('<g id="relation-%d" class="relation same-rank"><path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s marker-end="url(#%s)"><title>%s</title></path></g>' %
                       (index, path, style["color"], dash, marker_id(relation.get("type", "other")), esc(relation.get("evidence", ""))))
            geometry.append({"index": index, "same_rank": True, "path": path})
        elif abs(rank[edge["to"]] - rank[edge["from"]]) > 1:
            start, end = boundary((x1, y1), (x2, y2), boxes[edge["from"]], boxes[edge["to"]])
            route_x = 24
            path = "M %.1f %.1f C %.1f %.1f, %.1f %.1f, %.1f %.1f" % (
                start[0], start[1], route_x, start[1], route_x, end[1], end[0], end[1])
            svg.append('<g id="relation-%d" class="relation long-range"><path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s marker-end="url(#%s)"><title>%s</title></path></g>' %
                       (index, path, style["color"], dash, marker_id(relation.get("type", "other")), esc(relation.get("evidence", ""))))
            geometry.append({"index": index, "long_range": True, "path": path})
        else:
            start, end = boundary((x1, y1), (x2, y2), boxes[edge["from"]], boxes[edge["to"]])
            svg.append('<g id="relation-%d" class="relation"><line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1.8"%s marker-end="url(#%s)"><title>%s</title></line></g>' %
                       (index, start[0], start[1], end[0], end[1], style["color"], dash,
                        marker_id(relation.get("type", "other")), esc(relation.get("evidence", ""))))
            geometry.append({"index": index, "feedback": False, "start": start, "end": end})
        if style.get("badge"):
            mx, my = (start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0
            svg.append('<g class="modification"><circle cx="%.1f" cy="%.1f" r="11" fill="white" stroke="%s"/><text x="%.1f" y="%.1f" text-anchor="middle" font-size="12" fill="%s">%s</text></g>' %
                       (mx, my, style["color"], mx, my + 4, style["color"], esc(style["badge"])))
    svg.append('</g>')

    straight = [g for g in geometry if "start" in g]
    crossings = 0
    for i, left in enumerate(straight):
        for right in straight[i + 1:]:
            if segment_cross(left["start"], left["end"], right["start"], right["end"]):
                crossings += 1

    edge_node_intersections = []
    for item in straight:
        edge = edges[item["index"]]
        for eid, bounds in node_bounds.items():
            if eid in (edge["from"], edge["to"]):
                continue
            if segment_hits_rect(item["start"], item["end"], bounds):
                edge_node_intersections.append({"edge": item["index"], "node": eid})

    svg.append('<g id="nodes">')
    for eid, (x, ypos) in positions.items():
        entity = entities[eid]
        box = boxes[eid]
        src = entity.get("source", {})
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "-", eid)
        kind = entity.get("kind_detail", "unspecified")
        fill = encoded.get(eid, KIND_FILL.get(kind, "#f7f9fc"))
        italic = ' font-style="italic"' if kind == "gene" else ""
        svg.append('<g id="node-%s" class="entity kind-%s" data-compartment="%s">' %
                   (esc(safe_id), esc(kind), esc(entity.get("compartment") or "unspecified")))
        svg.append('<!-- src: %s#%s entity:%s kind:%s compartment:%s confidence:%s -->' % (
            esc(src.get("file", "?")), esc(src.get("span", "?")), esc(entity["text"]), esc(kind),
            esc(entity.get("compartment") or "unspecified"), esc(entity.get("confidence"))))
        if kind == "protein":
            svg.append('<ellipse cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" stroke="#333333" stroke-width="1.2"/>' %
                       (x, ypos, box["width"] / 2, box["height"] / 2, fill))
        else:
            dash = ' stroke-dasharray="5,3"' if kind == "compartment" else ""
            svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="7" fill="%s" stroke="#333333" stroke-width="1.2"%s/>' %
                       (x - box["width"] / 2, ypos - box["height"] / 2, box["width"], box["height"], fill, dash))
        first_y = ypos - (len(box["lines"]) - 1) * 11 + 6
        svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="17"%s>' % (x, first_y, italic))
        for line_index, line in enumerate(box["lines"]):
            svg.append('<tspan x="%.1f" dy="%s">%s</tspan>' % (x, "0" if line_index == 0 else "22", esc(line)))
        svg.append('</text></g>')
    svg.append('</g>')

    if used:
        legend_x = max(20, (canvas_width - 360) / 2)
        svg.append('<g id="legend" transform="translate(%.1f,%.1f)">' % (legend_x, legend_y))
        svg.append('<rect x="0" y="-22" width="360" height="%d" fill="white" stroke="#bbbbbb"/>' % legend_height)
        svg.append('<text x="180" y="0" text-anchor="middle" font-size="17" font-weight="bold">Legend</text>')
        for index, relation_type in enumerate(used):
            style = EDGE_STYLE.get(relation_type, EDGE_STYLE["other"])
            yy = 24 + index * 24
            dash = ' stroke-dasharray="%s"' % style["dash"] if style["dash"] else ""
            svg.append('<line x1="24" y1="%d" x2="82" y2="%d" stroke="%s" stroke-width="2"%s marker-end="url(#%s)"/>' %
                       (yy - 4, yy - 4, style["color"], dash, marker_id(relation_type)))
            svg.append('<text x="96" y="%d" font-size="17">%s</text>' % (yy, esc(style["label"])))
        if any(edge["feedback"] for edge in edges):
            svg.append('<text x="24" y="%d" font-size="17" fill="#666666">Feedback edges routed outside</text>' %
                       (24 + len(used) * 24))
        if encoding_legend:
            yy = 24 + len(used) * 24 + (22 if any(e["feedback"] for e in edges) else 0)
            svg.append('<text x="24" y="%d" font-size="16">%s</text>' % (yy, esc(encoding_legend["label"])))
            for index, color in enumerate(("#2166ac", "#f7f7f7", "#b2182b")):
                svg.append('<rect x="%d" y="%d" width="70" height="12" fill="%s" stroke="#888888"/>' %
                           (24 + index * 70, yy + 10, color))
            svg.append('<text x="24" y="%d" font-size="13">%g</text><text x="220" y="%d" font-size="13">%g</text>' %
                       (yy + 38, encoding_legend["min"], yy + 38, encoding_legend["max"]))
        svg.append('</g>')

    if annotation_count:
        annotation_lines = ["%s: %s %g %s" % (d.get("entity"), d.get("direction", ""), d.get("value", 0), d.get("unit", ""))
                            for d in measurements]
        annotation_lines += [e["text"] for e in annotations]
        annotation_y = legend_y + legend_height + 20
        svg.append('<g id="source-values" transform="translate(70,%d)">' % annotation_y)
        svg.append('<text x="0" y="0" font-size="17" font-weight="bold">Source values</text>')
        for index, label in enumerate(annotation_lines[:12]):
            svg.append('<text x="0" y="%d" font-size="17">%s</text>' % (22 + index * 20, esc(label)))
        svg.append('</g>')
    svg.append('</svg>')

    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(svg))
    layout = {
        "case_id": er.get("case_id", "unknown"),
        "reviewed": bool(er.get("reviewed")),
        "canvas": {"width": canvas_width, "height": canvas_height},
        "compartments": compartment_bands,
        "nodes": [{"id": eid, "text": entities[eid]["text"], "kind_detail": entities[eid].get("kind_detail"),
                   "compartment": entities[eid].get("compartment"), "center": positions[eid],
                   "bounds": node_bounds[eid]} for eid in entities],
        "edges": [{"from": entities[e["from"]]["text"], "to": entities[e["to"]]["text"],
                   "type": e["relation"].get("type"), "feedback": e["feedback"],
                   "source": e["relation"].get("source")} for e in edges],
        "node_overlaps": overlaps,
        "straight_edge_crossings": crossings,
        "edge_node_intersections": edge_node_intersections,
        "unresolved_relations": unresolved,
        "annotation_overflow": max(0, annotation_count - 12),
        "data_encoding": encoding_legend,
    }
    layout_path = os.path.splitext(out)[0] + "_layout.json"
    with open(layout_path, "w", encoding="utf-8") as f:
        json.dump(layout, f, ensure_ascii=False, indent=2)
    print("wrote %s; nodes=%d edges=%d overlaps=%d crossings=%d unresolved=%d" %
          (out, len(entities), len(edges), len(overlaps), crossings, len(unresolved)))


if __name__ == "__main__":
    main()
