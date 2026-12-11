#!/usr/bin/env python3
"""Source-bound apparatus extraction and SVG layout helpers.

Only explicit inventory items, port-to-port connections and requested detail
callouts are extracted.  The Agent must review the candidates before rendering.
"""
import html
import json
import os
import re
import unicodedata


PORT_WORD = (
    r"(?:进料口|进气口|进液口|出料口|出气口|出液口|出口|入口|进口|接口|"
    r"feed\s+port|gas\s+inlet|liquid\s+inlet|outlet(?:\s+port)?|"
    r"inlet(?:\s+port)?|output|input)"
)
CONNECT_VERB = (
    r"(?:连接到|连接|接入|通向|流入到|流入|进入|通入|接到|连到|"
    r"feeds?\s+into|flows?\s+into|connects?\s+to|linked\s+to|attached\s+to)"
)
ENDPOINT = r"[^\n。；;，,]{1,60}?"
PORT_CONNECT_PAT = re.compile(
    r"(?P<left>" + ENDPOINT + r")\s*(?:的\s*)?(?P<from_port>" + PORT_WORD + r")\s*"
    r"(?P<verb>" + CONNECT_VERB + r")\s*(?P<right>" + ENDPOINT + r")"
    r"\s*(?:的\s*)?(?P<to_port>" + PORT_WORD + r")", re.I)
INVENTORY_PAT = re.compile(
    r"^[ \t]*(?:(?:装置|设备|部件|仪器)(?:清单|列表)|"
    r"parts?(?:\s+list)?|components?(?:\s+list)?|apparatus(?:\s+list)?)"
    r"\s*[:：]\s*([^\n。]+)", re.I | re.M)
INSET_PAT = re.compile(
    r"(?:局部放大(?:图|框)?|inset(?:\s+detail)?)\s*[:：]?\s*([^\n。；;]+)", re.I)


def kind_of(name, lexicon):
    low = name.lower()
    for kind, words in (lexicon.get("part_kinds") or {}).items():
        if any(str(word).lower() in low for word in words):
            return kind
    return "unit"


def clean_part_name(value):
    value = str(value or "").strip()
    if "：" in value or ":" in value:
        value = re.split(r"[:：]", value)[-1]
    value = re.sub(r"^(?:装配关系|连接关系|assembly|connections?)\s*", "", value, flags=re.I)
    value = re.sub(r"^(?:步骤\s*\d+\s*[:：、.]?|step\s*\d+\s*[:：、.]?)", "", value, flags=re.I)
    value = re.sub(r"^[\s\-*•\d.、)）]+", "", value)
    value = re.sub(r"(?:\s|的)*(?:顶部|顶端|上部|底部|底端|下部|左侧|左边|右侧|右边|top|bottom|left|right)$",
                   "", value, flags=re.I)
    return value.strip(" \t\r\n，。,.:：;；的")


def port_direction(name):
    low = re.sub(r"\s+", " ", str(name).lower()).strip()
    if low in ("进口", "入口", "进料口", "进气口", "进液口", "input", "inlet",
               "inlet port", "feed port", "gas inlet", "liquid inlet"):
        return "in"
    if low in ("出口", "出料口", "出气口", "出液口", "output", "outlet", "outlet port"):
        return "out"
    return "unspecified"


def spatial_side(value):
    low = str(value or "").lower()
    if re.search(r"顶部|顶端|上部|\btop\b", low):
        return "top"
    if re.search(r"底部|底端|下部|\bbottom\b", low):
        return "bottom"
    if re.search(r"左侧|左边|\bleft\b", low):
        return "left"
    if re.search(r"右侧|右边|\bright\b", low):
        return "right"
    return None


def canonical_port(name):
    return re.sub(r"\s+", " ", str(name)).strip(" \t\r\n，。,:：;；的")


def connection_direction(verb):
    low = str(verb).lower()
    if re.search(r"流入|进入|通入|feeds?\s+into|flows?\s+into", low):
        return "forward"
    return "unspecified"


PARAMETER_WORD = (
    r"(?:温度|压力|流量|流速|转速|功率|容积|体积|内径|外径|长度|宽度|高度|"
    r"temperature|pressure|flow(?:\s+rate)?|speed|power|volume|diameter|length|width|height)"
)
PARAMETER_UNIT = (
    r"(?:°[CFK]|℃|℉|bar|mbar|[kKM]?Pa|rpm|Hz|kW|W|kV|V|mA|A|"
    r"m?(?:L|g|kg|mol|m)(?:/(?:min|h|s))?|mL/(?:min|h|s)|"
    r"mm|cm|µm|μm|%|转/分钟|升|毫升|毫米|厘米)"
)


def extract_part_parameters(text, file_name, parts):
    """Extract only explicit ``part + parameter = number + unit`` statements."""
    assignments = []
    for part in parts:
        name = part.get("name", "")
        if not name:
            continue
        pattern = re.compile(
            re.escape(name) + r"\s*(?:的\s*)?(?P<name>" + PARAMETER_WORD + r")"
            r"\s*(?:为|是|=|:|：)\s*"
            r"(?P<value>[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*"
            r"(?P<unit>" + PARAMETER_UNIT + r")", re.I)
        for match in pattern.finditer(text):
            parameter = {"name": match.group("name"), "value": match.group("value"),
                         "unit": match.group("unit"),
                         "source": {"file": file_name, "span": [match.start(), match.end()]}}
            key = (parameter["name"].casefold(), parameter["value"], parameter["unit"])
            existing = part.get("parameters") or []
            if not any((p.get("name", "").casefold(), p.get("value"), p.get("unit")) == key
                       for p in existing):
                assignments.append({"part": name, "parameter": parameter})
    return assignments


def extract_apparatus(text, file_name, lexicon):
    """Return inventory parts, explicit port edges, inset candidates and spans."""
    parts = []
    by_name = {}

    def ensure_part(name, source):
        name = clean_part_name(name)
        if not name or len(name) > 48:
            return None
        key = name.casefold()
        if key not in by_name:
            item = {"name": name, "kind": kind_of(name, lexicon),
                    "source": source, "ports": [], "parameters": []}
            by_name[key] = item
            parts.append(item)
        return by_name[key]

    def ensure_port(part, name, source, side=None):
        name = canonical_port(name)
        key = name.casefold()
        for port in part["ports"]:
            if port["name"].casefold() == key:
                if side and port.get("side") and port["side"] != side:
                    port["side_conflict"] = True
                elif side:
                    port["side"] = side
                return port
        port = {"name": name, "direction": port_direction(name), "source": source}
        if side:
            port["side"] = side
        part["ports"].append(port)
        return port

    inventory_counts = {}
    ambiguities = []
    for match in INVENTORY_PAT.finditer(text):
        for token in re.split(r"[、，,；;]", match.group(1)):
            name = clean_part_name(token)
            if not name or len(name) > 48:
                continue
            start = match.start(1) + match.group(1).find(token)
            source = {"file": file_name, "span": [start, start + len(token)]}
            key = name.casefold()
            inventory_counts[key] = inventory_counts.get(key, 0) + 1
            if inventory_counts[key] == 2:
                ambiguities.append({"type": "duplicate_inventory_name", "name": name,
                                    "source": source,
                                    "note": "repeated identical label may be a duplicate mention or distinct parts; Agent must resolve"})
            ensure_part(name, source)

    edges = []
    connection_spans = []
    for match in PORT_CONNECT_PAT.finditer(text):
        left = clean_part_name(match.group("left"))
        right = clean_part_name(match.group("right"))
        if not left or not right or len(left) > 48 or len(right) > 48:
            continue
        source = {"file": file_name, "span": [match.start(), match.end()]}
        left_part = ensure_part(left, source)
        right_part = ensure_part(right, source)
        if not left_part or not right_part:
            continue
        from_side = spatial_side(match.group("left")[-8:] + " " + match.group("from_port"))
        to_side = spatial_side(match.group("right")[-8:] + " " + match.group("to_port"))
        from_port = ensure_port(left_part, match.group("from_port"), source, from_side)
        to_port = ensure_port(right_part, match.group("to_port"), source, to_side)
        edges.append({"from": left_part["name"], "to": right_part["name"],
                      "from_port": from_port["name"], "to_port": to_port["name"],
                      "kind": "pipe", "direction": connection_direction(match.group("verb")),
                      "verb": match.group("verb"), "inferred": False, "source": source})
        connection_spans.append([match.start(), match.end()])

    insets = []
    for match in INSET_PAT.finditer(text):
        detail = match.group(1).strip()
        candidates = [p for p in parts if p["name"].casefold() in detail.casefold()]
        target = max(candidates, key=lambda p: len(p["name"]))["name"] if candidates else None
        insets.append({"id": "inset%d" % (len(insets) + 1), "target": target,
                       "title": "局部放大 / Local detail", "details": [detail],
                       "source": {"file": file_name, "span": [match.start(), match.end()]}})
    return {"parts": parts, "edges": edges, "insets": insets,
            "ambiguities": ambiguities, "connection_spans": connection_spans}


def normalize_part_ids(parts):
    """Assign stable IDs after all sources have been merged."""
    for index, part in enumerate(parts):
        part["id"] = "p%d" % index
        unique_ports = []
        seen = set()
        for port in part.get("ports") or []:
            key = str(port.get("name", "")).casefold()
            if not key or key in seen:
                continue
            seen.add(key)
            port["id"] = "%s_port%d" % (part["id"], len(unique_ports))
            unique_ports.append(port)
        part["ports"] = unique_ports
        for parameter_index, parameter in enumerate(part.get("parameters") or []):
            parameter["id"] = "%s_param%d" % (part["id"], parameter_index)


def esc(value):
    return html.escape(str(value), quote=True)


def text_units(value):
    return sum(2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
               for char in str(value))


def wrap_units(value, limit):
    """Wrap without silently dropping text; prefers whitespace for Latin text."""
    value = str(value or "")
    lines, current, units = [], "", 0
    last_space = -1
    for char in value:
        width = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if units + width > limit and current:
            if last_space > 0 and text_units(current) > limit // 2:
                lines.append(current[:last_space].strip())
                remainder = current[last_space + 1:].strip()
                current = remainder + char
            else:
                lines.append(current.strip())
                current = char
            units = text_units(current)
            last_space = current.rfind(" ")
        else:
            current += char
            units += width
            if char.isspace():
                last_space = len(current) - 1
    if current.strip() or not lines:
        lines.append(current.strip())
    return lines


def symbol_of(part):
    name = part.get("name", "").lower()
    if re.search(r"泵|pump", name):
        return "pump"
    if re.search(r"阀|valve", name):
        return "valve"
    if re.search(r"釜|reactor", name):
        return "reactor"
    if re.search(r"罐|槽|瓶|tank|vessel|bottle|reservoir", name):
        return "container"
    if re.search(r"检测|传感|detector|sensor", name):
        return "sensor"
    return "unit"


def body_dimensions(part):
    symbol = symbol_of(part)
    return {"pump": (90, 84), "valve": (104, 64), "reactor": (164, 86),
            "container": (150, 86), "sensor": (96, 82), "unit": (180, 82)}[symbol]


def render_body(part, body):
    """Editable external symbols; no unstated internal structures are added."""
    symbol = symbol_of(part)
    x, y, width, height = body["x"], body["y"], body["width"], body["height"]
    fill = {"instrument": "#e8f1f8", "container": "#f2eef8"}.get(part.get("kind"), "#f4f6f8")
    common = 'fill="%s" stroke="#334e5c" stroke-width="1.4"' % fill
    if symbol == "pump":
        return ['<ellipse cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" %s/>' %
                (x, y, width / 2, height / 2, common),
                '<path d="M %.1f %.1f L %.1f %.1f M %.1f %.1f L %.1f %.1f" '
                'fill="none" stroke="#7a9ebf" stroke-width="4"/>' %
                (x - width / 5, y - height / 5, x + width / 5, y + height / 5,
                 x - width / 5, y + height / 5, x + width / 5, y - height / 5)]
    if symbol == "valve":
        return ['<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f Z" %s/>' %
                (x - width / 2, y - height / 2, x, y, x - width / 2, y + height / 2, common),
                '<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f Z" %s/>' %
                (x + width / 2, y - height / 2, x, y, x + width / 2, y + height / 2, common)]
    if symbol == "container":
        left, right = x - width / 2, x + width / 2
        top, bottom = y - height / 2, y + height / 2
        cap = min(12, height / 5)
        return ['<path d="M %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f L %.1f %.1f '
                'C %.1f %.1f %.1f %.1f %.1f %.1f L %.1f %.1f C %.1f %.1f %.1f %.1f %.1f %.1f Z" %s/>' %
                (left, top + cap, left, top - cap, right, top - cap, right, top + cap,
                 right, bottom - cap, right, bottom + cap, left, bottom + cap, left, bottom - cap,
                 left, top + cap, left, top + 2 * cap, right, top + 2 * cap, right, top + cap, common)]
    if symbol == "sensor":
        return ['<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f Z" %s/>' %
                (x, y - height / 2, x + width / 2, y, x, y + height / 2, x - width / 2, y, common)]
    # Reactors and unknown units deliberately remain outline vessels/boxes.
    return ['<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" %s/>' %
            (x - width / 2, y - height / 2, width, height,
             20 if symbol == "reactor" else 8, common)]


def boxes_overlap(left, right):
    return abs(left["x"] - right["x"]) * 2 < left["width"] + right["width"] and \
        abs(left["y"] - right["y"]) * 2 < left["height"] + right["height"]


def segment_hits_box(start, end, box):
    """Liang–Barsky segment/box intersection in center-based coordinates."""
    x1, y1 = start
    x2, y2 = end
    left, right = box["x"] - box["width"] / 2, box["x"] + box["width"] / 2
    bottom, top = box["y"] - box["height"] / 2, box["y"] + box["height"] / 2
    dx, dy = x2 - x1, y2 - y1
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1 - left), (dx, right - x1),
                 (-dy, y1 - bottom), (dy, top - y1)):
        if p == 0:
            if q < 0:
                return False
            continue
        ratio = q / p
        if p < 0:
            t0 = max(t0, ratio)
        else:
            t1 = min(t1, ratio)
        if t0 > t1:
            return False
    return True


def layout_ranks(names, edges):
    """Stable left-to-right assembly ranks; recycle edges never define rank."""
    name_set = set(names)
    adjacency = {name: [] for name in names}
    indegree = {name: 0 for name in names}
    for edge in edges:
        left, right = edge.get("from"), edge.get("to")
        if left == right or left not in name_set or right not in name_set:
            continue
        if right not in adjacency[left]:
            adjacency[left].append(right)
            indegree[right] += 1
    rank = {name: 0 for name in names}
    queue = [name for name in names if indegree[name] == 0]
    visited = []
    while queue:
        node = queue.pop(0)
        visited.append(node)
        for target in adjacency[node]:
            rank[target] = max(rank[target], rank[node] + 1)
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    # A cyclic assembly is legal. Keep every node visible without inventing an order.
    for name in names:
        if name not in visited:
            rank[name] = 0
    return rank


def render_apparatus(st, outdir, title=None):
    parts = list(st.get("parts") or [])
    part_map = {p["name"]: p for p in parts}
    names = [p["name"] for p in parts]
    pipes = [e for e in st.get("edges", []) if e.get("kind") == "pipe" and
             not e.get("inferred") and e.get("from") in part_map and e.get("to") in part_map]
    normal_edges = [e for e in pipes if e.get("direction") != "back"]
    loop_edges = [e for e in pipes if e.get("direction") == "back"]
    ranks = layout_ranks(names, normal_edges)
    columns = {}
    for name in names:
        columns.setdefault(ranks[name], []).append(name)
    max_rank = max(columns) if columns else 0
    # Generic interfaces inherit a visual side from their explicit connection role;
    # source-stated top/bottom/left/right cues always take precedence.
    roles = {}
    for edge in pipes:
        for side in ("from", "to"):
            part = part_map.get(edge.get(side))
            ref = edge.get(side + "_port")
            if part and ref:
                roles[(part["name"], str(ref).casefold())] = "out" if side == "from" else "in"

    labels = {p["name"]: wrap_units(p["name"], 24) for p in parts}
    parameter_lines = {}
    port_items_by_name = {}
    side_counts_by_name = {}
    box_heights = {}
    body_sizes = {}
    for part in parts:
        name = part["name"]
        parameter_lines[name] = []
        for parameter in part.get("parameters") or []:
            text = "%s: %s %s" % (parameter.get("name", ""), parameter.get("value", ""),
                                  parameter.get("unit", ""))
            parameter_lines[name].extend(wrap_units(text, 24))
        port_items = []
        for port in part.get("ports") or []:
            direction = port.get("direction", "unspecified")
            if direction == "unspecified":
                direction = roles.get((name, port["name"].casefold()), "unspecified")
            side = port.get("side") if port.get("side") in ("left", "right", "top", "bottom") else None
            if not side:
                side = "right" if direction == "out" else "left" if direction == "in" else "left"
            port_items.append({"port": port, "side": side})
        port_items_by_name[name] = port_items
        side_counts = {side: sum(1 for item in port_items if item["side"] == side)
                       for side in ("left", "right", "top", "bottom")}
        side_counts_by_name[name] = side_counts
        vertical_count = max(side_counts["left"], side_counts["right"])
        body_width, body_height = body_dimensions(part)
        body_height = max(body_height, 52 + 26 * max(0, vertical_count - 1))
        body_sizes[name] = (body_width, body_height)
        box_heights[name] = 26 * len(labels[name]) + 22 + 20 * len(parameter_lines[name]) + body_height + 44

    positions = {}
    for rank, column_names in columns.items():
        x = (rank - max_rank / 2.0) * 310
        cursor = 65
        for name in column_names:
            y = cursor + box_heights[name] / 2
            positions[name] = (x, y)
            cursor = y + box_heights[name] / 2 + 65
    # Reviewed manual positions are allowed for dense assemblies; all are audited.
    for name, value in ((st.get("layout") or {}).get("positions") or {}).items():
        if name in part_map and isinstance(value, (list, tuple)) and len(value) == 2:
            positions[name] = (float(value[0]), float(value[1]))

    boxes = {name: {"x": positions[name][0], "y": positions[name][1],
                    "width": 230, "height": box_heights[name]} for name in names}
    body_bounds = {}
    laid_out_ports = {}
    for part in parts:
        name = part["name"]
        x, y = positions[name]
        body_width, body_height = body_sizes[name]
        body_y = y + box_heights[name] / 2 - 22 - body_height / 2
        body_bounds[name] = {"x": x, "y": body_y, "width": body_width, "height": body_height}
        side_indices = {side: 0 for side in ("left", "right", "top", "bottom")}
        records = []
        for item in port_items_by_name[name]:
            port, side = item["port"], item["side"]
            index = side_indices[side]
            side_indices[side] += 1
            count = side_counts_by_name[name][side]
            if side in ("left", "right"):
                offset = (index - (count - 1) / 2.0) * 26
                py = body_y + offset
                symbol = symbol_of(part)
                if symbol == "pump":
                    ratio = min(0.999, abs(offset) / (body_height / 2.0))
                    dx = body_width / 2 * (1 - ratio * ratio) ** 0.5
                elif symbol == "sensor":
                    ratio = min(1.0, abs(offset) / (body_height / 2.0))
                    dx = body_width / 2 * (1 - ratio)
                else:
                    dx = body_width / 2
                px = x - dx if side == "left" else x + dx
            else:
                px = x + (index - (count - 1) / 2.0) * 56
                py = body_y - body_height / 2 if side == "top" else body_y + body_height / 2
            records.append({"id": port.get("id"), "name": port["name"], "side": side,
                            "x": px, "y": py, "source": port.get("source", {}),
                            "side_conflict": bool(port.get("side_conflict"))})
        laid_out_ports[name] = records

    def find_port(name, ref):
        if ref is None or ref == "":
            return None
        if isinstance(ref, dict):
            ref = ref.get("id") or ref.get("name")
        key = str(ref).casefold()
        for record in laid_out_ports.get(name, []):
            if key in (str(record.get("id")).casefold(), record["name"].casefold()):
                return record
        return None

    def boundary(name, other):
        body = body_bounds[name]
        ox, oy = body_bounds[other]["x"], body_bounds[other]["y"]
        dx, dy = ox - body["x"], oy - body["y"]
        if not dx and not dy:
            return body["x"] + body["width"] / 2, body["y"]
        sx = body["width"] / 2 / abs(dx) if dx else float("inf")
        sy = body["height"] / 2 / abs(dy) if dy else float("inf")
        scale = min(sx, sy)
        return body["x"] + dx * scale, body["y"] + dy * scale

    insets = list(st.get("insets") or [])
    main_bottom = max((box["y"] + box["height"] / 2 for box in boxes.values()), default=180)
    inset_y = main_bottom + 160
    inset_panels = []
    for index, inset in enumerate(insets):
        target = inset.get("target")
        if target not in part_map:
            continue
        x = (index - (len(insets) - 1) / 2.0) * 420
        details = inset.get("details") or []
        if isinstance(details, str):
            details = [details]
        lines = []
        overflow = []
        for detail_index, detail in enumerate(details):
            wrapped = wrap_units(detail, 38)
            if len(wrapped) > 3:
                overflow.append({"inset": inset.get("id"), "detail": detail_index})
            lines.extend(wrapped[:3])
        scale = 1.25
        target_box = boxes[target]
        clone_height = target_box["height"] * scale
        panel_height = 110 + clone_height + 22 * len(lines)
        inset_panels.append({"inset": inset, "x": x, "y": inset_y, "scale": scale,
                             "width": max(340, target_box["width"] * scale + 40),
                             "height": panel_height, "clone_height": clone_height,
                             "detail_lines": lines, "overflow": overflow})

    loop_outer = max((box["x"] + box["width"] / 2 for box in boxes.values()), default=300) + 105
    geometry_x = [box["x"] + sign * box["width"] / 2 for box in boxes.values() for sign in (-1, 1)]
    geometry_x += [panel["x"] + sign * panel["width"] / 2 for panel in inset_panels for sign in (-1, 1)]
    geometry_x += [-345, 345, loop_outer + 30]
    min_x = int(min(geometry_x) - 55) if geometry_x else -400
    max_x = int(max(geometry_x) + 55) if geometry_x else 400
    legend_y = max([inset_y + panel["height"] for panel in inset_panels] + [main_bottom + 80])
    height = int(legend_y + 140)
    width = max_x - min_x

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="%d" height="%d" viewBox="%d 0 %d %d" '
           'font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' %
           (width, height, min_x, width, height)]
    svg.append("<defs>"
               '<marker id="arr-forward" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#2166ac"/></marker>'
               '<marker id="arr-back" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#b2182b"/></marker></defs>')
    if title:
        svg.append('<text x="0" y="30" text-anchor="middle" font-size="24" font-weight="bold">%s</text>' % esc(title))

    interface_bindings = []
    unresolved_refs = []

    def draw_edge(edge, is_loop=False):
        left, right = edge["from"], edge["to"]
        from_ref, to_ref = edge.get("from_port"), edge.get("to_port")
        source_port, target_port = find_port(left, from_ref), find_port(right, to_ref)
        if from_ref and not source_port:
            unresolved_refs.append({"edge": [left, right], "side": "from", "port": from_ref})
        if to_ref and not target_port:
            unresolved_refs.append({"edge": [left, right], "side": "to", "port": to_ref})
        x1, y1 = (source_port["x"], source_port["y"]) if source_port else boundary(left, right)
        x2, y2 = (target_port["x"], target_port["y"]) if target_port else boundary(right, left)
        direction = edge.get("direction", "unspecified")
        color = "#b2182b" if direction == "back" else "#2166ac" if direction == "forward" else "#586675"
        marker = "arr-back" if direction == "back" else "arr-forward" if direction == "forward" else None
        marker_attr = ' marker-end="url(#%s)"' % marker if marker else ""
        if is_loop:
            points = [(x1, y1), (loop_outer, y1), (loop_outer, y2), (x2, y2)]
        elif source_port or target_port:
            source_side = source_port["side"] if source_port else None
            target_side = target_port["side"] if target_port else None
            vertical = source_side in ("top", "bottom") and target_side in ("top", "bottom")
            if vertical:
                middle = (y1 + y2) / 2
                points = [(x1, y1), (x1, middle), (x2, middle), (x2, y2)]
            elif source_side in ("top", "bottom") or target_side in ("top", "bottom"):
                points = [(x1, y1), (x2, y1), (x2, y2)]
            else:
                middle = (x1 + x2) / 2
                points = [(x1, y1), (middle, y1), (middle, y2), (x2, y2)]
        else:
            points = [(x1, y1), (x2, y2)]
        d = "M " + " L ".join("%.1f %.1f" % point for point in points)
        source = edge.get("source", {})
        svg.append('<!-- src: %s#%s kind:pipe direction:%s inferred:%s -->' %
                   (esc(source.get("file", "?")), esc(source.get("span", "?")),
                    esc(direction), esc(edge.get("inferred", False))))
        svg.append('<path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s%s>'
                   '<title>%s</title></path>' %
                   (d, color, ' stroke-dasharray="6,4"' if is_loop else "", marker_attr,
                    esc("%s.%s → %s.%s" % (left, from_ref or "", right, to_ref or ""))))
        interface_bindings.append({"from": left, "to": right,
                                   "from_port": from_ref, "to_port": to_ref,
                                   "from_resolved": bool(source_port), "to_resolved": bool(target_port),
                                   "from_anchor": [round(x1, 2), round(y1, 2)],
                                   "to_anchor": [round(x2, 2), round(y2, 2)],
                                   "segments": [[[round(a, 2), round(b, 2)] for a, b in points[i:i + 2]]
                                                for i in range(len(points) - 1)],
                                   "direction": direction, "source": source})

    svg.append('<g id="edges">')
    for edge in normal_edges:
        draw_edge(edge)
    for edge in loop_edges:
        draw_edge(edge, True)
    svg.append("</g>")

    svg.append('<g id="nodes">')
    for part in parts:
        name = part["name"]
        box = boxes[name]
        source = part.get("source", {})
        svg.append('<g id="node-%s" class="unit apparatus-part" data-part-name="%s" data-symbol="%s">' %
                   (esc(part.get("id", name)), esc(name), esc(symbol_of(part))))
        svg.append('<!-- src: %s#%s node:%s -->' %
                   (esc(source.get("file", "?")), esc(source.get("span", "?")), esc(name)))
        start_y = box["y"] - box["height"] / 2 + 23
        for index, line in enumerate(labels[name]):
            svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="18" font-weight="bold">%s</text>' %
                       (box["x"], start_y + index * 22, esc(line)))
        kind_y = start_y + 22 * len(labels[name]) + 2
        svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16" fill="#586675">%s</text>' %
                   (box["x"], kind_y, esc(part.get("kind", "unit"))))
        for index, line in enumerate(parameter_lines[name]):
            svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16" fill="#2f4b5c">%s</text>' %
                       (box["x"], kind_y + 20 + index * 20, esc(line)))
        svg.extend(render_body(part, body_bounds[name]))
        for port in laid_out_ports[name]:
            px, py, side = port["x"], port["y"], port["side"]
            svg.append('<g id="port-%s" class="interface-port">' % esc(port.get("id") or port["name"]))
            svg.append('<circle cx="%.1f" cy="%.1f" r="4" fill="white" stroke="#334e5c" stroke-width="1.2"/>' % (px, py))
            if side in ("left", "right"):
                if symbol_of(part) == "pump":
                    tx = px - 9 if side == "left" else px + 9
                    anchor = "end" if side == "left" else "start"
                    ty = py - 8
                else:
                    tx = px + 9 if side == "left" else px - 9
                    anchor = "start" if side == "left" else "end"
                    ty = py + 3
                svg.append('<text x="%.1f" y="%.1f" text-anchor="%s" font-size="16">%s</text>' %
                           (tx, ty, anchor, esc(port["name"])))
            else:
                ty = py + 15 if side == "top" else py - 8
                svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16">%s</text>' %
                           (px, ty, esc(port["name"])))
            svg.append("</g>")
        svg.append("</g>")
    svg.append("</g>")

    inset_audit = []
    inset_overflow = []
    svg.append('<g id="insets">')
    for panel in inset_panels:
        inset = panel["inset"]
        target = inset["target"]
        box = boxes[target]
        x, y = panel["x"], panel["y"]
        source = inset.get("source", {})
        svg.append('<!-- src: %s#%s inset-target:%s -->' %
                   (esc(source.get("file", "?")), esc(source.get("span", "?")), esc(target)))
        svg.append('<path d="M %.1f %.1f L %.1f %.1f" fill="none" stroke="#8073ac" stroke-width="1.4" stroke-dasharray="4,3"/>' %
                   (box["x"], box["y"] + box["height"] / 2, x, y))
        svg.append('<g id="inset-%s" class="source-backed-inset">' % esc(inset.get("id", target)))
        svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="8" fill="#fbf9fc" stroke="#8073ac" stroke-width="1.4"/>' %
                   (x - panel["width"] / 2, y, panel["width"], panel["height"]))
        svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="18" font-weight="bold">%s</text>' %
                   (x, y + 24, esc(inset.get("title") or "局部放大 / Local detail")))
        scale = panel["scale"]
        desired_cy = y + 50 + panel["clone_height"] / 2
        tx = x - scale * box["x"]
        ty = desired_cy - scale * box["y"]
        target_id = part_map[target].get("id", target)
        svg.append('<use xlink:href="#node-%s" transform="translate(%.2f %.2f) scale(%.3f)"/>' %
                   (esc(target_id), tx, ty, scale))
        detail_y = y + 50 + panel["clone_height"] + 30
        for index, line in enumerate(panel["detail_lines"]):
            svg.append('<text x="%.1f" y="%.1f" font-size="16">%s</text>' %
                       (x - panel["width"] / 2 + 14, detail_y + index * 22, esc(line)))
        svg.append("</g>")
        inset_audit.append({"id": inset.get("id"), "target": target, "rendered": True,
                            "source": source, "overflow": panel["overflow"],
                            "geometry_reuse": "node-%s" % target_id, "scale": scale})
        inset_overflow.extend(panel["overflow"])
    svg.append("</g>")

    svg.append('<g id="legend" transform="translate(0,%.1f)">' % legend_y)
    svg.append('<rect x="-330" y="0" width="660" height="102" fill="white" stroke="#bbb"/>')
    svg.append('<text x="-310" y="21" font-size="16" font-weight="bold">图例 / Legend</text>')
    svg.append('<line x1="-300" y1="43" x2="-255" y2="43" stroke="#586675" stroke-width="1.8"/>')
    svg.append('<text x="-240" y="47" font-size="16">assembly connection; no flow direction asserted</text>')
    svg.append('<line x1="-300" y1="66" x2="-255" y2="66" stroke="#2166ac" stroke-width="1.8" marker-end="url(#arr-forward)"/>')
    svg.append('<text x="-240" y="70" font-size="16">source-stated forward flow</text>')
    svg.append('<circle cx="-278" cy="87" r="4" fill="white" stroke="#334e5c"/>')
    svg.append('<text x="-240" y="91" font-size="16">explicit interface; full instance names distinguish similar parts</text>')
    svg.append("</g></svg>")

    with open(os.path.join(outdir, "rig.svg"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(svg))
    connected = set()
    for edge in pipes:
        connected.update((edge["from"], edge["to"]))
    geometry_issues = []
    for index, left_name in enumerate(names):
        for right_name in names[index + 1:]:
            if boxes_overlap(boxes[left_name], boxes[right_name]):
                geometry_issues.append({"type": "node_overlap", "parts": [left_name, right_name]})
    seen_crossings = set()
    for binding in interface_bindings:
        endpoints = {binding["from"], binding["to"]}
        for segment in binding.get("segments", []):
            if len(segment) != 2:
                continue
            for other in names:
                if other in endpoints:
                    continue
                if segment_hits_box(segment[0], segment[1], boxes[other]):
                    key = (binding["from"], binding["to"], other)
                    if key not in seen_crossings:
                        seen_crossings.add(key)
                        geometry_issues.append({"type": "edge_crosses_unrelated_node",
                                                "edge": [binding["from"], binding["to"]],
                                                "node": other})
    for name, ports in laid_out_ports.items():
        for side in ("top", "bottom"):
            candidates = sorted((port for port in ports if port["side"] == side),
                                key=lambda port: port["x"])
            for left, right in zip(candidates, candidates[1:]):
                needed = 4 * (text_units(left["name"]) + text_units(right["name"])) + 12
                if abs(right["x"] - left["x"]) < needed:
                    geometry_issues.append({"type": "port_label_overlap", "part": name,
                                            "ports": [left["name"], right["name"]], "side": side})
    audit = {"mode": "apparatus", "step_numbers": [s["n"] for s in st.get("steps", [])],
             "loop_edges": [[e["from"], e["to"]] for e in loop_edges],
             "parallel_groups": [], "parallel_layout": False,
             "positions": positions, "route_layout": None, "route_phases": [],
             "missing_milestones": [], "route_overflow": [],
             "n_nodes": len(parts), "n_edges": len(pipes),
             "apparatus_layout": "source_order_stable_assembly_columns",
             "apparatus_parts": [{"id": p.get("id"), "name": p["name"], "kind": p.get("kind"),
                                  "source": p.get("source", {})} for p in parts],
             "interface_bindings": interface_bindings,
             "unresolved_interface_refs": unresolved_refs,
             "apparatus_ports": laid_out_ports,
             "apparatus_parameters": [{"part": p["name"], "id": parameter.get("id"),
                                       "name": parameter.get("name"), "value": parameter.get("value"),
                                       "unit": parameter.get("unit")}
                                      for p in parts for parameter in (p.get("parameters") or [])],
             "apparatus_boxes": boxes, "apparatus_body_bounds": body_bounds,
             "apparatus_insets": inset_audit, "apparatus_inset_overflow": inset_overflow,
             "apparatus_geometry_issues": geometry_issues,
             "unconnected_parts": [name for name in names if name not in connected]}
    with open(os.path.join(outdir, "rig_layout.json"), "w", encoding="utf-8") as handle:
        json.dump(audit, handle, ensure_ascii=False, indent=2)
    print("wrote rig.svg mode=apparatus nodes=%d interfaces=%d insets=%d" %
          (len(parts), len(interface_bindings), len(inset_audit)))
