#!/usr/bin/env python3
"""Build rig/flow/route SVG from rig_structure.json.

Modes:
  flow:     numbered steps with their source text inside the boxes, main
            sequence, parallel branches, source-stated recycles and a terminal node
  apparatus: delegated to apparatus_lib (distinct instances, explicit port anchors,
            source-backed insets, audited geometry)
  route:    phases/steps as horizontal stage columns with methods and milestone
            diamonds; text is wrapped to the real column width
Every element carries a <!-- src --> comment; real <text>; grouped <g>.
Also writes rig_layout.json (structure and geometry audit).
"""
import argparse, html, json, os, re, textwrap, time

from apparatus_lib import render_apparatus, text_units, wrap_units

STARTED = time.time()


def esc(value):
    return html.escape(str(value), quote=True)


def has_cjk(value):
    return bool(re.search(r"[\u4e00-\u9fff]", str(value or "")))


def px_width(units, font):
    """Approximate rendered width: one east-asian unit is half a CJK glyph."""
    return units * font * 0.5


def main():
    started = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--outdir", required=True)
    ap.add_argument("--mode", choices=["flow", "apparatus", "route"], default=None)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    st = json.load(open(os.path.join(a.workdir, "rig_structure.json"), encoding="utf-8"))
    # An explicit roles map overrides the suffix heuristic after review.
    for name, role in (st.get("roles") or {}).items():
        for part in st.get("parts") or []:
            if part.get("name") != name:
                continue
            if role == "material":
                part["role"], part["kind"] = "material", "stream"
            elif role == "equipment":
                part.pop("role", None)
                if part.get("kind") == "stream":
                    part["kind"] = "unit"
    mode = a.mode
    if mode is None:
        mode = "flow" if st["steps"] else "apparatus"
    if mode == "apparatus":
        render_apparatus(st, a.outdir, a.title)
        return
    if mode == "route":
        build_route(st, a)
        return
    build_flow(st, a)


def build_flow(st, a):
    """Numbered steps with their text; parallel rows, recycles, terminal node."""
    FONT, LINE = 13.0, 18.0
    steps = sorted(st["steps"], key=lambda s: s["n"])
    # Long protocols are condensed vertically so the page stays inside a printed
    # text block (A4 text height is about 240 mm) instead of running off the page.
    compact = len(steps) >= 8
    gap = 30.0 if compact else 66.0
    min_box = 50.0 if compact else 62.0
    keys = ['step%d' % s['n'] for s in steps]
    parallel_groups = []
    used = set()
    for group in st.get('parallel_groups') or []:
        indices = [i for i, key in enumerate(keys) if key in group]
        if (len(indices) == len(group) > 1 and not used.intersection(group) and
                indices[-1] - indices[0] == len(indices) - 1 and
                len({steps[i]['source'].get('file') for i in indices}) == 1):
            parallel_groups.append(group)
            used.update(group)
    group_of = {name: tuple(group) for group in parallel_groups for name in group}
    terminal = bool(st["structure_hints"].get("terminal"))
    cjk = has_cjk(" ".join(s["text"] for s in steps))
    legend_lang = cjk

    nodes = []          # (name, label, source, lines, width, height)
    for step in steps:
        lines = wrap_units(step["text"], 30)
        width = max(210, 46 + max(px_width(text_units(line), FONT) for line in lines) + 12)
        if width > 340:
            lines = wrap_units(step["text"], 46)
            width = max(210, 46 + max(px_width(text_units(line), FONT) for line in lines) + 12)
        height = max(min_box, 16 + LINE * len(lines) + 14)
        nodes.append({"name": "step%d" % step["n"], "label": "步骤 %d" % step["n"],
                      "text": step["text"], "lines": lines, "source": step.get("source", {}),
                      "width": width, "height": height, "number": step["n"]})
    if terminal:
        nodes.append({"name": "END", "label": "结束 / End", "text": "结束 / End", "lines": ["结束 / End"],
                      "source": (st.get('terminal_sources') or [{}])[0], "width": 150, "height": 52, "number": None})
    by_name = {node["name"]: node for node in nodes}

    # Vertical placement: parallel members share a row.
    positions = {}
    cursor = 70.0
    index = 0
    while index < len(nodes):
        node = nodes[index]
        group = group_of.get(node["name"])
        block = nodes[index:index + len(group)] if group else []
        contiguous = bool(block) and all(item["name"] in group for item in block)
        if contiguous and len(block) > 1:
            members = block
            total = sum(item["width"] for item in members) + 28 * (len(members) - 1)
            left = -total / 2.0
            for item in members:
                positions[item["name"]] = [left + item["width"] / 2.0, cursor]
                left += item["width"] + 28
            cursor += max(item["height"] for item in members) + gap
            index += len(members)
        else:
            # A group whose members are not adjacent is kept as separate rows so no
            # step silently disappears from the figure.
            positions[node["name"]] = [0.0, cursor]
            cursor += node["height"] + gap
            index += 1

    top_of = {name: pos[1] for name, pos in positions.items()}
    bottom_of = {name: pos[1] + by_name[name]["height"] for name, pos in positions.items()}

    seq_edges = [e for e in st["edges"] if e["kind"] == "sequence" and
                 e["from"] in by_name and e["to"] in by_name]
    forward, loops = [], []
    for edge in seq_edges:
        if edge.get("direction") == "back" or top_of[edge["to"]] < top_of[edge["from"]]:
            loops.append(edge)
        else:
            same_group = group_of.get(edge["from"]) and group_of.get(edge["from"]) == group_of.get(edge["to"])
            if same_group:
                continue
            forward.append(edge)
    for edge in list(forward):
        if edge.get('verb') != '然后/顺序':
            continue
        for start in group_of.get(edge['from'], [edge['from']]):
            for end in group_of.get(edge['to'], [edge['to']]):
                if (start, end) == (edge['from'], edge['to']):
                    continue
                src, dest = by_name[start]['source'], by_name[end]['source']
                if src.get('file') == dest.get('file') and src.get('span') and dest.get('span'):
                    evidence = dict(src, span=[src['span'][0], dest['span'][1]])
                    forward.append(dict(edge, **{'from': start, 'to': end, 'source': evidence,
                                                  'verb': 'parallel branch' if end in group_of else 'parallel merge'}))
    if terminal:
        outgoing = {edge['from'] for edge in forward}
        sources = {s['file']: s for s in st.get('terminal_sources', [])}
        for leaf in keys:
            src = by_name[leaf]['source']
            if leaf in outgoing or (sources and src.get('file') not in sources):
                continue
            forward.append({'from': leaf, 'to': 'END', 'kind': 'sequence',
                            'direction': 'forward', 'verb': 'termination',
                            'source': sources.get(src.get('file'), src)})

    unique, seen = [], set()
    for edge in forward:
        key = (edge["from"], edge["to"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(edge)
    forward = unique

    max_right = max(pos[0] + by_name[name]["width"] / 2 for name, pos in positions.items())
    min_left = min(pos[0] - by_name[name]["width"] / 2 for name, pos in positions.items())
    loop_channel = max_right + 40
    width = max(530, int(max_right - min_left + 124 + 122 * len(loops)))
    height = int(cursor + 150)
    margin = int(-min_left + 60)

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="%d 0 %d %d" '
           'font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' %
           (width, height, -margin, width, height)]
    svg.append('<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
               'markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#2166ac"/></marker>'
               '<marker id="arr-back" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
               'markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#b2182b"/></marker></defs>')
    if a.title:
        svg.append('<text x="0" y="26" text-anchor="middle" font-size="17" font-weight="bold">%s</text>' % esc(a.title))

    svg.append('<g id="edges">')
    for edge in forward:
        source, target = by_name[edge["from"]], by_name[edge["to"]]
        x1, y1 = positions[edge["from"]][0], bottom_of[edge["from"]]
        x2, y2 = positions[edge["to"]][0], top_of[edge["to"]]
        if abs(x1 - x2) < 1:
            points = [(x1, y1), (x2, y2)]
        else:
            mid = (y1 + y2) / 2
            points = [(x1, y1), (x1, mid), (x2, mid), (x2, y2)]
        d = "M " + " L ".join("%.1f %.1f" % point for point in points)
        src = edge.get("source", {})
        svg.append('<!-- src: %s#%s kind:sequence %s -->' % (esc(src.get("file", "?")),
                                                            esc(src.get("span", "?")), esc(edge.get("verb", ""))))
        svg.append('<path d="%s" fill="none" stroke="#2166ac" stroke-width="1.8" marker-end="url(#arr)">'
                   '<title>%s → %s</title></path>' % (d, esc(source["label"]), esc(target["label"])))
    for index, edge in enumerate(loops):
        source, target = by_name[edge["from"]], by_name[edge["to"]]
        channel = loop_channel + 122 * index
        x1, y1 = positions[edge["from"]][0] + source["width"] / 2, positions[edge["from"]][1] + source["height"] / 2
        x2, y2 = positions[edge["to"]][0] + target["width"] / 2, positions[edge["to"]][1] + target["height"] / 2
        d = "M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" % (x1, y1, channel, y1, channel, y2, x2, y2)
        src = edge.get("source", {})
        svg.append('<!-- src: %s#%s loop-back -->' % (esc(src.get("file", "?")), esc(src.get("span", "?"))))
        svg.append('<path d="%s" fill="none" stroke="#b2182b" stroke-width="1.6" stroke-dasharray="6,4" '
                   'marker-end="url(#arr-back)"><title>%s</title></path>' %
                   (d, esc(edge.get("verb") or "recycle")))
        label = '回流' if legend_lang else 'Recycle'
        labels = [label] + (wrap_units(edge['condition'], 17) if edge.get('condition') else [])
        for row, value in enumerate(labels):
            svg.append('<text x="%.1f" y="%.1f" font-size="12" fill="#b2182b">%s</text>' %
                       (channel + 6, (y1 + y2) / 2 + (row - (len(labels)-1)/2) * 16, esc(value)))
    svg.append('</g>')

    svg.append('<g id="nodes">')
    for node in nodes:
        x, y = positions[node["name"]]
        left, top = x - node["width"] / 2, y
        src = node["source"]
        svg.append('<g id="node-%s" class="flow-step">' % esc(node["name"]))
        svg.append('<!-- src: %s#%s node:%s -->' % (esc(src.get("file", "?")), esc(src.get("span", "?")),
                                                    esc(node["text"])))
        if node["name"] == "END":
            svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="#fee" '
                       'stroke="#b2182b" stroke-width="1.4"/>' % (left, top, node["width"], node["height"],
                                                                  node["height"] / 2))
            svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="13">%s</text>' %
                       (x, top + node["height"] / 2 + 5, esc(node["text"])))
        else:
            svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="8" fill="#f4f6f8" '
                       'stroke="#334e5c" stroke-width="1.3"/>' % (left, top, node["width"], node["height"]))
            svg.append('<circle cx="%.1f" cy="%.1f" r="12" fill="#2166ac"/>' % (left + 20, top + 22))
            svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="13" fill="white" '
                       'font-weight="bold">%d</text>' % (left + 20, top + 27, node["number"]))
            for index, line in enumerate(node["lines"]):
                svg.append('<text x="%.1f" y="%.1f" font-size="%.0f">%s</text>' %
                           (left + 40, top + 26 + index * LINE, FONT, esc(line)))
        svg.append('</g>')
    svg.append('</g>')

    legend_y = cursor + 10
    entries = [("sequence", "主序列 / main sequence (numbering follows the source)")]
    if parallel_groups:
        entries.append(("parallel", "并行支路 / parallel branch (stated in source)"))
    if loops:
        entries.append(("loop", "回流 / recycle to an earlier step"))
    if terminal:
        entries.append(("terminal", "终止 / termination when the source states it"))
    svg.append('<g id="legend" transform="translate(%d,%.1f)">' % (-margin + 30, legend_y))
    svg.append('<rect x="0" y="-18" width="470" height="%d" fill="white" stroke="#bbb"/>' %
               (24 + 22 * len(entries)))
    svg.append('<text x="14" y="0" font-size="12" font-weight="bold">图例 / Legend</text>')
    for index, (kind, text) in enumerate(entries):
        row = 20 + index * 22
        if kind in ("sequence", "parallel"):
            svg.append('<line x1="14" y1="%d" x2="54" y2="%d" stroke="#2166ac" stroke-width="2" '
                       'marker-end="url(#arr)"/>' % (row, row))
            svg.append('<text x="64" y="%d" font-size="11">%s</text>' % (row + 4, esc(text)))
        elif kind == "loop":
            svg.append('<line x1="14" y1="%d" x2="54" y2="%d" stroke="#b2182b" stroke-width="2" '
                       'stroke-dasharray="6,4" marker-end="url(#arr-back)"/>' % (row, row))
            svg.append('<text x="64" y="%d" font-size="11">%s</text>' % (row + 4, esc(text)))
        else:
            svg.append('<rect x="20" y="%d" width="28" height="16" rx="8" fill="#fee" stroke="#b2182b"/>' %
                       (row - 6))
            svg.append('<text x="64" y="%d" font-size="11">%s</text>' % (row + 4, esc(text)))
    svg.append('</g></svg>')

    with open(os.path.join(a.outdir, "rig.svg"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(svg))
    audit = {"mode": "flow", "rendered_edges": forward + loops,
             "step_numbers": [s["n"] for s in steps],
             "step_text_rendered": all(node["lines"] for node in nodes if node["name"] != "END"),
             "steps_rendered": sum(1 for name in positions if name.startswith("step")),
             "loop_edges": [[e["from"], e["to"]] for e in loops],
             "parallel_groups": [list(group) for group in parallel_groups],
             "parallel_layout": bool(parallel_groups),
             "positions": {name: [round(value, 1) for value in pos] for name, pos in positions.items()},
             "node_boxes": {name: {"x": positions[name][0], "y": positions[name][1],
                                   "width": by_name[name]["width"], "height": by_name[name]["height"]}
                            for name in positions},
             "route_layout": None, "route_phases": [], "missing_milestones": [], "route_overflow": [],
             "n_nodes": len(positions), "n_edges": len(forward) + len(loops),
             "duration_seconds": round(time.time() - STARTED, 3)}
    with open(os.path.join(a.outdir, "rig_layout.json"), "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2)
    print("wrote rig.svg mode=flow nodes=%d forward=%d loops=%d" % (len(positions), len(forward), len(loops)))


def build_route(st, a):
    """Stage columns with the stage objective, methods and milestone diamonds."""
    cjk = has_cjk(" ".join(str(p.get("name", "")) + " ".join(p.get("methods") or []) +
                          " ".join(p.get("milestones") or []) for p in st.get("phases", [])))
    method_prefix = "方法：" if cjk else "Methods: "
    goal_prefix = "目标：" if cjk else "Goal: "
    input_prefix = "输入：" if cjk else "Inputs: "
    output_prefix = "输出：" if cjk else "Outputs: "
    phases = []
    raw = st.get("phases") or [
        {"id": "phase%d" % (i + 1), "name": "阶段 %s" % s["n"], "goal": s["text"],
         "methods": [], "milestones": [], "source": s.get("source", {})}
        for i, s in enumerate(st["steps"])]
    for index, phase in enumerate(raw):
        item = dict(phase)
        item["id"] = str(item.get("id") or "phase%d" % (index + 1))
        item["name"] = str(item.get("name") or item.get("goal") or "阶段 %d" % (index + 1))
        item["goal"] = str(item.get("goal") or "")
        methods = item.get("methods") or []
        item["methods"] = [methods] if isinstance(methods, str) else list(methods)
        milestones = item.get("milestones") or ([item["milestone"]] if item.get("milestone") else [])
        item["milestones"] = [milestones] if isinstance(milestones, str) else list(milestones)
        for field in ("inputs", "outputs"):
            values = item.get(field) or []
            item[field] = [values] if isinstance(values, str) else list(values)
        phases.append(item)

    BOX_W, GAP = 168, 32
    name_lines = {p["id"]: wrap_units(p["name"], 23) for p in phases}
    goal_lines = {p["id"]: wrap_units(goal_prefix + p["goal"], 24) if p["goal"] else [] for p in phases}
    input_lines = {}
    output_lines = {}
    for phase in phases:
        input_lines[phase["id"]] = []
        output_lines[phase["id"]] = []
        for value in phase["inputs"]:
            input_lines[phase["id"]].extend(wrap_units(input_prefix + str(value), 24))
        for value in phase["outputs"]:
            output_lines[phase["id"]].extend(wrap_units(output_prefix + str(value), 24))
    method_lines = {}
    for phase in phases:
        lines = []
        for method in phase["methods"]:
            lines.extend(wrap_units(method_prefix + str(method), 24))
        method_lines[phase["id"]] = lines
    milestone_lines = {p["id"]: [wrap_units(str(m), 24) for m in p["milestones"]] for p in phases}

    overflow = []
    heights = {}
    for phase in phases:
        name_h = 21 * len(name_lines[phase["id"]])
        goal_h = 17 * len(goal_lines[phase["id"]]) + (6 if goal_lines[phase["id"]] else 0)
        io_h = 17 * (len(input_lines[phase["id"]]) + len(output_lines[phase["id"]]))
        method_h = 17 * len(method_lines[phase["id"]]) + (10 if method_lines[phase["id"]] else 0)
        milestone_h = sum(18 * len(lines) for lines in milestone_lines[phase["id"]])
        height = 22 + name_h + goal_h + io_h + 10 + method_h + (12 + milestone_h if milestone_h else 0) + 18
        heights[phase["id"]] = height
        if len(name_lines[phase["id"]]) > 3 or len(goal_lines[phase["id"]]) > 5 or \
                len(method_lines[phase["id"]]) > 10 or len(milestone_lines[phase["id"]]) > 6 or \
                len(input_lines[phase["id"]]) + len(output_lines[phase["id"]]) > 10:
            overflow.append({"phase": phase["id"], "columns": len(name_lines[phase["id"]])})
    total_w = len(phases) * BOX_W + max(0, len(phases) - 1) * GAP
    left = -total_w / 2.0
    positions = {}
    for index, phase in enumerate(phases):
        positions[phase["id"]] = [left + BOX_W / 2.0, 120.0]
        left += BOX_W + GAP

    top = 120.0
    max_bottom = max([top + heights[p["id"]] for p in phases] + [top + 200])
    edges = [e for e in st["edges"] if e.get("kind") == "depends_on" and
             e.get("from") in positions and e.get("to") in positions]
    if not edges:
        for left_phase, right_phase in zip(phases, phases[1:]):
            edges.append({"from": left_phase["id"], "to": right_phase["id"], "kind": "depends_on",
                          "direction": "forward", "verb": "stage listing order", "inferred": False,
                          "basis": "stage_listing_order", "source": right_phase.get("source", {})})
    lane = 0
    extra = max(0, len(edges) - 2) * 16 if any(abs(positions[e['from']][0] - positions[e['to']][0]) > BOX_W + GAP + 1 for e in edges) else 0
    top += extra
    max_bottom += extra
    for pos in positions.values():
        pos[1] = top
    width = int(max(total_w + 140, 660))
    height = int(max_bottom + 200)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="%d 0 %d %d" '
           'font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' %
           (width, height, int(-total_w / 2 - 70), width, height)]
    svg.append('<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
               'markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#2166ac"/></marker></defs>')
    if a.title:
        svg.append('<text x="0" y="40" text-anchor="middle" font-size="18" font-weight="bold">%s</text>' % esc(a.title))

    order = {phase["id"]: index for index, phase in enumerate(phases)}
    svg.append('<g id="edges">')
    for index, edge in enumerate(edges):
        source, target = positions[edge["from"]], positions[edge["to"]]
        step = abs(order[edge["from"]] - order[edge["to"]])
        ylink = top + 24
        sign = 1 if target[0] > source[0] else -1
        if step == 1:
            x1 = source[0] + sign * BOX_W / 2
            x2 = target[0] - sign * BOX_W / 2
            points = [(x1, ylink), (x2, ylink)]
        else:
            corridor = top - 34 - 16 * lane
            lane += 1
            x1 = source[0] + sign * (BOX_W / 2 - 20)
            x2 = target[0] - sign * (BOX_W / 2 - 20)
            points = [(x1, top), (x1, corridor), (x2, corridor), (x2, top)]
        d = "M " + " L ".join("%.1f %.1f" % point for point in points)
        src = edge.get("source", {})
        svg.append('<!-- src: %s#%s depends_on -->' % (esc(src.get("file", "?")), esc(src.get("span", "?"))))
        svg.append('<path d="%s" fill="none" stroke="#2166ac" stroke-width="1.8" marker-end="url(#arr)">'
                   '<title>%s</title></path>' % (d, esc(edge.get("verb", "stage order"))))
    svg.append('</g>')

    svg.append('<g id="nodes">')
    for phase in phases:
        x, y = positions[phase["id"]]
        box_left, box_top = x - BOX_W / 2, y
        text_y = box_top + 22
        src = phase.get("source", {})
        svg.append('<g id="node-%s" class="route-stage">' % esc(phase["id"]))
        svg.append('<!-- src: %s#%s stage:%s -->' % (esc(src.get("file", "?")), esc(src.get("span", "?")),
                                                     esc(phase["name"])))
        svg.append('<rect x="%.1f" y="%.1f" width="%d" height="%.1f" rx="10" fill="#f4f7fa" '
                   'stroke="#2166ac" stroke-width="1.5"/>' % (box_left, box_top, BOX_W, heights[phase["id"]]))
        for line in name_lines[phase["id"]]:
            svg.append('<text x="%.1f" y="%.1f" font-size="14" font-weight="bold">%s</text>' %
                       (box_left + 12, text_y, esc(line)))
            text_y += 20
        text_y += 4
        for line in goal_lines[phase["id"]]:
            svg.append('<text x="%.1f" y="%.1f" font-size="13" fill="#33474f">%s</text>' %
                       (box_left + 12, text_y, esc(line)))
            text_y += 17
        for line in input_lines[phase["id"]] + output_lines[phase["id"]]:
            svg.append('<text x="%.1f" y="%.1f" font-size="13" fill="#33474f">%s</text>' %
                       (box_left + 12, text_y, esc(line)))
            text_y += 17
        for line in method_lines[phase["id"]]:
            svg.append('<text x="%.1f" y="%.1f" font-size="13" fill="#33474f">%s</text>' %
                       (box_left + 12, text_y, esc(line)))
            text_y += 17
        if milestone_lines[phase["id"]]:
            text_y += 14
            svg.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#d8c4a8" stroke-width="1"/>' %
                       (box_left + 10, text_y - 12, box_left + BOX_W - 10, text_y - 12))
            for lines in milestone_lines[phase["id"]]:
                svg.append('<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f z" fill="#e08214"/>' %
                           (box_left + 16, text_y - 5, box_left + 22, text_y, box_left + 16, text_y + 5,
                            box_left + 10, text_y))
                for offset, line in enumerate(lines):
                    svg.append('<text x="%.1f" y="%.1f" font-size="13">%s</text>' %
                               (box_left + 28, text_y + offset * 16, esc(line)))
                text_y += 18 * len(lines)
        svg.append('</g>')
    svg.append('</g>')

    legend_y = max_bottom + 40
    svg.append('<g id="legend" transform="translate(%d,%.1f)">' % (int(-total_w / 2), legend_y))
    svg.append('<rect x="0" y="0" width="520" height="86" fill="white" stroke="#bbb"/>')
    svg.append('<text x="14" y="20" font-size="13" font-weight="bold">图例 / Legend</text>')
    svg.append('<line x1="14" y1="40" x2="54" y2="40" stroke="#2166ac" stroke-width="2" marker-end="url(#arr)"/>')
    listing_order = any(edge.get("basis") == "stage_listing_order" for edge in edges)
    progression_label = ("阶段顺序按材料列举 / stage order follows the source listing" if listing_order
                         else "阶段推进 / source-stated stage progression")
    svg.append('<text x="64" y="44" font-size="13">%s</text>' % esc(progression_label))
    svg.append('<path d="M 20 58 L 26 64 L 20 70 L 14 64 z" fill="#e08214"/>')
    svg.append('<text x="64" y="68" font-size="13">里程碑 / milestone (only when stated in the source)</text>')
    svg.append('</g></svg>')

    with open(os.path.join(a.outdir, "rig.svg"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(svg))
    audit = {"mode": "route", "rendered_edges": edges, "box_width": BOX_W,
             "step_numbers": [s["n"] for s in st.get("steps", [])],
             "loop_edges": [], "parallel_groups": [], "parallel_layout": False,
             "positions": {pid: [round(value, 1) for value in pos] for pid, pos in positions.items()},
             "route_layout": "stage_columns_width_aware_text",
             "route_phases": [{"id": p["id"], "name": p["name"], "goal": p["goal"],
                               "methods": p["methods"], "inputs": p["inputs"], "outputs": p["outputs"],
                               "milestones": p["milestones"],
                               "source": p.get("source", {})} for p in phases],
             "edge_bases": [{"from": e.get("from"), "to": e.get("to"), "basis": e.get("basis")} for e in edges],
             "missing_milestones": [p["id"] for p in phases if not p["milestones"]],
             "route_overflow": overflow,
             "n_nodes": len(positions), "n_edges": len(edges),
             "duration_seconds": round(time.time() - STARTED, 3)}
    with open(os.path.join(a.outdir, "rig_layout.json"), "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2)
    print("wrote rig.svg mode=route stages=%d edges=%d overflow=%d" %
          (len(positions), len(edges), len(overflow)))


if __name__ == "__main__":
    main()
