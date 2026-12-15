#!/usr/bin/env python3
"""Source-bound apparatus extraction and SVG layout helpers.

Only explicit inventory items, port-to-port connections and requested detail
callouts are extracted.  The Agent must review the candidates before rendering.
"""
import html
import json
import os
import re
import time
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
PROSE_INVENTORY_PAT = re.compile(
    r"(?:equipped\s+with|consists?\s+of|consist(?:ing|ed)\s+of|compris(?:es?|ing)\s+(?:of\s+)?|"
    r"composed\s+of|made\s+up\s+of|assembled\s+from|includes?|"
    r"配备|配有|包括|包含|由)\s*([^\n。；;]{3,140})", re.I)
# "connected in series" states that the listed parts form a chain; the order is the
# listing order, which the material does not pin down, so such edges are inferred.
SERIES_PAT = re.compile(r"in\s+series|connected\s+in\s+a\s+(?:chain|series)|"
                        r"串联|依次连接", re.I)
TRAILING_CLAUSE = re.compile(r"(?:[，,]?\s*(?:connected|arranged|linked|joined|assembled)\b.*$|"
                             r"(?:串联|并联|依次连接|相连).*$)", re.I)
# Cells that describe what a device does are not device names.
TABLE_ROLE_CELL = re.compile(r"^(?:feeds?|holds?|collects?|connects?|supplies?|delivers?|mixes?|"
                             r"heats?|cools?|pumps?|stores?|输送|连接|收集|加热|冷却|混合|进料|出料)", re.I)
DEVICE_SUFFIX = re.compile(
    r"(?:器|泵|阀|罐|瓶|柱|槽|炉|仪|机|管|袋|"
    r"electrode|probe|pump|valve|reactor|tank|bottle|chamber|column|detector|sensor|"
    r"filter|trap|flask|vessel|jacket|loop)", re.I)
VESSEL_WORD = (r"(?:bioreactor|reactor|fermenter|fermentor|chemostat|flask|"
               r"反应釜|反应器|发酵罐|培养瓶)")
VESSEL_PAT = re.compile(
    r"(?:(?P<qty>\d+(?:\.\d+)?\s*[A-Za-z\u00b5]{1,3})\s+"
    r"(?P<name>[A-Za-z\u4e00-\u9fff][\w\u4e00-\u9fff\- ]{0,18}?" + VESSEL_WORD + r")|"
    r"(?:the|a|an)\s+(?P<article_name>[A-Za-z\u4e00-\u9fff][\w\u4e00-\u9fff\- ]{0,18}?"
    + VESSEL_WORD + r"))", re.I)
CONNECTIVE_SPLIT = re.compile(
    r"\s+(?:through|via|using|at|into|onto|from|and\s+then|and|then)\s+", re.I)


SPATIAL_PATTERN = (
    r"(?:顶部|顶端|上部|底端|底部|下端|下部|左侧|左边|右侧|右边|内侧|外侧|"
    r"顶|底|side|top|bottom|left|right|upper|lower)")
PORT_TAIL = r"(?:接口|端口|口|port)"
STOPWORDS = {
    "is", "are", "was", "were", "be", "been", "the", "a", "an", "and", "then",
    "at", "in", "on", "it", "this", "that", "which", "as", "by", "for", "of",
    "依次", "同时", "然后", "随后", "并且", "其中", "该", "将", "把", "若",
    "如果", "此外", "因此", "从而", "并", "再", "后", "前",
}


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
    value = re.sub(r"^[\s\-*•]+", "", value)
    # Keep inventory quantities ("5 L bioreactor") but drop numbered-list markers.
    value = re.sub(r"^\d{1,2}[.、)）]\s*", "", value)
    value = re.sub(r"^(?:(?:the|an?)\s+)+", "", value, flags=re.I)
    value = re.sub(r"^(?:(?:and|then|next|finally|afterwards?|additionally|meanwhile)\s+)+",
                   "", value, flags=re.I)
    # "预热后的物料" / "冷却后的滤液" describe a processed stream, not a new device.
    value = re.sub(r"^(?:[\u4e00-\u9fffA-Za-z0-9]{1,6}?)(?:后|前)(?:的)?", "", value)
    value = re.sub(r"^(?:(?:at|in|on|into|from|through|via|with|for|by)\s+(?:the\s+)?)+",
                   "", value, flags=re.I)
    value = re.sub(r"(?:\s+(?:is|are|was|were|and|then|which|that))+$", "", value, flags=re.I)
    for _ in range(3):
        stripped = re.sub(r"(?:\s*的)*(?:\s*" + SPATIAL_PATTERN + r"\s*" + PORT_TAIL + r"?)$",
                          "", value, flags=re.I)
        stripped = re.sub(r"(?:\s*的)*(?:\s*" + SPATIAL_PATTERN + r")$", "", stripped, flags=re.I)
        if stripped == value:
            break
        value = stripped
    return value.strip(" \t\r\n，。,.:：;；的")


def normalize_key(value):
    """Comparison key: case/space/article/quantity-insensitive part identity."""
    key = clean_part_name(value).casefold()
    key = re.sub(r"^\d+(?:\.\d+)?\s*[a-zA-Zµμ%]{1,5}\s+", "", key)
    key = re.sub(r"\s+", " ", key)
    return key.strip(" .，,：:；;的")


def is_placeholder_name(name):
    key = normalize_key(name)
    if not key or len(key) < 2:
        return True
    if key in STOPWORDS:
        return True
    if re.fullmatch(r"[\d.,%]+", key):
        return True
    if re.fullmatch(r"[\d.]+\s*(?:ml|mg|g|kg|l|ul|µl|min|h|s|rpm|bar|pa|kpa|mpa|°c|℃|mm|cm|m)", key):
        return True
    return False


def split_endpoint(raw):
    """Separate a trailing spatial/port cue from an endpoint name."""
    text = str(raw or "")
    text = re.split(r"\.\s+(?=[A-Z])", text)[-1]
    text = text.strip(" \t\r\n，。,.:：;；的")
    port_name, side_word = None, None
    match = re.search(r"(?:的\s*)?(" + SPATIAL_PATTERN + r")\s*(" + PORT_TAIL + r")\s*$", text, re.I)
    if match:
        side_word, port = match.group(1), match.group(2)
        # CJK compounds ("顶部接口") join directly; Latin phrases keep a space ("top port").
        joiner = "" if re.search(r"[\u4e00-\u9fff]", side_word) else " "
        port_name = side_word + joiner + port
        text = text[:match.start()]
    else:
        match = re.search(r"(?:的\s*)?(" + SPATIAL_PATTERN + r")\s*$", text, re.I)
        if match:
            side_word = match.group(1)
            text = text[:match.start()]
    text = re.sub(r"的$", "", text.strip())
    return {"base": text, "port": port_name, "side_word": side_word,
            "side": spatial_side(side_word) if side_word else None}


def split_connective(raw):
    """Cut a long endpoint clause at its first connective and keep a stated port."""
    text = str(raw or "").strip()
    port = None
    match = re.search(r"\s+(?:through|via)\s+(?:the\s+)?([A-Za-z\u4e00-\u9fff][\w\u4e00-\u9fff\- ]{0,28}?"
                      + PORT_TAIL + r")", text, re.I)
    if match:
        port = match.group(1).strip()
    head = CONNECTIVE_SPLIT.split(text, 1)[0]
    return head, port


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


def add_port(part, name, source, side=None):
    """Attach one interface to a part, keeping a stated side conflict visible."""
    name = canonical_port(name)
    key = name.casefold()
    for port in part.get("ports") or []:
        if port["name"].casefold() == key:
            if side and port.get("side") and port["side"] != side:
                port["side_conflict"] = True
            elif side:
                port["side"] = side
            return port
    port = {"name": name, "direction": port_direction(name), "source": source}
    if side:
        port["side"] = side
    part.setdefault("ports", []).append(port)
    return port


def connection_direction(verb, from_port=None, to_port=None):
    low = str(verb).lower()
    if re.search(r"流入|进入|通入|feeds?\s+into|flows?\s+into", low):
        return "forward"
    from_direction = port_direction(from_port or "")
    to_direction = port_direction(to_port or "")
    if from_direction == "out" and to_direction == "in":
        return "forward"
    if from_direction == "in" and to_direction == "out":
        return "reverse"
    if from_direction == "out" and to_direction != "out":
        return "forward"
    if to_direction == "in" and from_direction != "in":
        return "forward"
    return "unspecified"


PARAMETER_WORD = (
    r"(?:温度|压力|流量|流速|转速|功率|容积|体积|内径|外径|长度|宽度|高度|"
    r"temperature|pressure|flow(?:\s+rate)?|speed|power|volume|diameter|length|width|height)"
)
PARAMETER_UNIT = (
    r"(?:°[CFK]|℃|℉|bar|mbar|[kKM]?Pa|rpm|Hz|kW|W|kV|V|mA|A|"
    r"m?(?:L|g|kg|mol|m)(?:/(?:min|h|s))?|mL/(?:min|h|s)|"
    r"mm|cm|µm|μm|%|转/分钟|升|毫升|毫米|厘米|[CFK](?![\w]))"
)


def name_variants(name):
    """Surface forms a paper may use for one part label (drops the quantity)."""
    variants = [name]
    core = re.sub(r"^\d+(?:\.\d+)?\s*[a-zA-Zµμ%]{1,5}\s+", "", name).strip()
    if core and core != name:
        variants.append(core)
    return variants


def extract_part_parameters(text, file_name, parts):
    """Extract only explicit ``part + parameter + number + unit`` statements."""
    assignments = []
    for part in parts:
        name = part.get("name", "")
        if not name:
            continue
        spans = set()
        for variant in name_variants(name):
            pattern = re.compile(
                re.escape(variant) + r"\s*(?:的\s*)?(?P<name>" + PARAMETER_WORD + r")"
                r"\s*(?:为|是|=|:|：|of|was|were|is)?\s*"
                r"(?P<value>[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*"
                r"(?P<unit>" + PARAMETER_UNIT + r")", re.I)
            for match in pattern.finditer(text):
                if (match.start(), match.end()) in spans:
                    continue
                spans.add((match.start(), match.end()))
                parameter = {"name": match.group("name"), "value": match.group("value"),
                             "unit": match.group("unit"),
                             "source": {"file": file_name, "span": [match.start(), match.end()]}}
                key = (parameter["name"].casefold(), parameter["value"], parameter["unit"])
                existing = part.get("parameters") or []
                if not any((p.get("name", "").casefold(), p.get("value"), p.get("unit")) == key
                           for p in existing):
                    assignments.append({"part": name, "parameter": parameter})
    return assignments


def extract_parameter_parts(text, file_name, lexicon):
    """Find device names that occur only in a parameter statement.

    A pump need not appear in the inventory to be a real source entity. These
    candidates are restricted to device-looking names so phrases such as
    "culture temperature" do not create a vessel.
    """
    pattern = re.compile(
        r"(?P<part>(?:[A-Za-z][\w-]*\s+){0,3}[A-Za-z][\w-]*|"
        r"[\u4e00-\u9fff][\w\u4e00-\u9fff-]{0,24}?)\s*(?:的\s*)?"
        r"(?P<name>" + PARAMETER_WORD + r")\s*(?:为|是|=|:|：|of|was|were|is)?\s*"
        r"(?P<value>[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*"
        r"(?P<unit>" + PARAMETER_UNIT + r")", re.I)
    candidates = []
    for match in pattern.finditer(text):
        name = clean_part_name(match.group("part"))
        if not name or len(name) > 48 or is_placeholder_name(name):
            continue
        kind = kind_of(name, lexicon)
        if kind not in ("instrument", "container") and not DEVICE_SUFFIX.search(name):
            continue
        candidates.append({"name": name, "kind": kind,
                           "source": {"file": file_name, "span": [match.start(), match.end()]}})
    return candidates


def table_rows(text, force=False):
    """Yield (start, end, cells, raw_line) for pipe- and tab-delimited rows.

    Offsets stay valid for the original text because nothing is rewritten here.
    ``force`` is used for .csv/.tsv files, where every line is a row.
    """
    position = 0
    for line in text.splitlines(True):
        start, end = position, position + len(line)
        position = end
        stripped = line.strip()
        if not stripped:
            continue
        if force:
            cells = re.split(r"[,\t;]", stripped)
        elif stripped.count("|") >= 2:
            cells = stripped.strip("|").split("|")
        elif stripped.count("\t") >= 1:
            cells = stripped.split("\t")
        else:
            continue
        cells = [cell.strip() for cell in cells]
        cells = [cell for cell in cells if cell and not re.fullmatch(r"[-:— ]+", cell)]
        if len(cells) >= 2:
            yield start, end, cells, line


def extract_apparatus(text, file_name, lexicon):
    """Return inventory parts, explicit port edges, inset candidates and spans.

    Connection endpoints are normalised and aliased onto inventory labels so a
    paper sentence ("the bioreactor outlet port connects to ...") resolves to the
    single inventoried ``5 L bioreactor`` instead of creating a second entity.
    """
    parts = []
    by_name = {}
    aliases = []

    def ensure_part(name, source):
        name = clean_part_name(name)
        if not name or len(name) > 48 or is_placeholder_name(name):
            return None
        key = normalize_key(name)
        if key in by_name:
            return by_name[key]
        candidates = [part for existing_key, part in by_name.items()
                      if existing_key and min(len(existing_key), len(key)) >= 2 and
                      (existing_key in key or key in existing_key)]
        if len(candidates) == 1:
            aliases.append({"endpoint": name, "part": candidates[0]["name"],
                            "rule": "unique_inventory_containment", "source": source})
            return candidates[0]
        item = {"name": name, "kind": kind_of(name, lexicon),
                "source": source, "ports": [], "parameters": []}
        by_name[key] = item
        parts.append(item)
        return item

    def ensure_port(part, name, source, side=None):
        return add_port(part, name, source, side)

    inventory_counts = {}
    ambiguities = []
    edges = []
    vessels = []
    # Named vessels first, so "5 L bioreactor" keeps its quantity label when a
    # later connection sentence only says "the bioreactor".
    for match in VESSEL_PAT.finditer(text):
        name = clean_part_name(match.group("name"))
        quantity = (match.group("qty") or "").strip()
        label = (quantity + " " + name).strip() if quantity else name
        if label:
            ensure_part(label, {"file": file_name, "span": [match.start(), match.end()]})
            vessels.append((label, match.start(), match.end()))
    for match in INVENTORY_PAT.finditer(text):
        for token in re.split(r"[、，,；;]", match.group(1)):
            name = clean_part_name(token)
            if not name or len(name) > 48 or is_placeholder_name(name):
                continue
            start = match.start(1) + match.group(1).find(token)
            source = {"file": file_name, "span": [start, start + len(token)]}
            key = normalize_key(name)
            inventory_counts[key] = inventory_counts.get(key, 0) + 1
            if inventory_counts[key] == 2:
                ambiguities.append({"type": "duplicate_inventory_name", "name": name,
                                    "source": source,
                                    "note": "repeated identical label may be a duplicate mention or distinct parts; Agent must resolve"})
            ensure_part(name, source)

    # Prose inventories: "a 5 L bioreactor equipped with a pH probe and a DO probe".
    # Only device-looking tokens are accepted, so numbers, temperatures and steps are
    # not turned into parts.
    for match in PROSE_INVENTORY_PAT.finditer(text):
        listed = []
        for token in re.split(r"[、，,；;]|\band\b|与|及", match.group(1)):
            name = clean_part_name(token)
            name = re.sub(r"(?:等)?(?:组成|构成)$", "", name).strip(" ，。；;:：")
            name = TRAILING_CLAUSE.sub("", name).strip(" ，。；;:：")
            if not name or len(name) > 48 or is_placeholder_name(name):
                continue
            kind = kind_of(name, lexicon)
            if kind not in ("instrument", "container") and not DEVICE_SUFFIX.search(name):
                continue
            ensured = ensure_part(name, {"file": file_name, "span": [match.start(), match.end()]})
            if ensured is not None:
                listed.append(ensured["name"])
            # "equipped with X" states that X belongs to the vessel named earlier in the
            # same sentence: draw an assembly line, not a flow arrow.
            marker = match.group(0)[:match.start(1) - match.start()].strip().lower()
            if re.search(r"equipped|consists|comprises|includes|assembled|配备|配有|含|包括", marker):
                sentence_start = max(text.rfind("。", 0, match.start()), text.rfind("\n", 0, match.start()),
                                     text.rfind(";", 0, match.start())) + 1
                host = [v for v in vessels if sentence_start <= v[1] and v[2] <= match.start()]
                if host:
                    edges.append({"from": host[-1][0], "to": name, "kind": "assembly",
                                  "direction": "unspecified", "verb": "equipped with",
                                  "inferred": False,
                                  "source": {"file": file_name, "span": [match.start(), match.end()]}})
        if SERIES_PAT.search(match.group(1)) and len(listed) >= 2:
            for first, second in zip(listed, listed[1:]):
                if first == second:
                    continue
                edges.append({"from": first, "to": second, "kind": "pipe",
                              "direction": "unspecified", "verb": "connected in series",
                              "inferred": True, "basis": "series_statement",
                              "source": {"file": file_name, "span": [match.start(), match.end()]}})
    # Table rows ("Device | Flow rate" or tab separated) are inventories too: a row with
    # two or more device-looking cells lists parts the same way a sentence does.
    for row_start, row_end, cells, line in table_rows(
            text, force=file_name.lower().endswith((".csv", ".tsv"))):
        devices = []
        for cell in cells:
            name = clean_part_name(cell)
            if not name or len(name) > 48 or is_placeholder_name(name):
                continue
            if TABLE_ROLE_CELL.match(name) or len(name.split()) >= 5:
                continue
            if kind_of(name, lexicon) in ("instrument", "container") or DEVICE_SUFFIX.search(name):
                offset = row_start + line.find(cell)
                devices.append((name, offset, len(cell)))
        if not devices:
            continue
        for name, offset, length in devices:
            ensure_part(name, {"file": file_name, "span": [offset, offset + length]})
    connection_spans = []
    for match in PORT_CONNECT_PAT.finditer(text):
        left_raw, right_raw = split_endpoint(match.group("left")), split_endpoint(match.group("right"))
        left, right = clean_part_name(left_raw["base"]), clean_part_name(right_raw["base"])
        if not left or not right or len(left) > 48 or len(right) > 48:
            continue
        source = {"file": file_name, "span": [match.start(), match.end()]}
        left_part = ensure_part(left, source)
        right_part = ensure_part(right, source)
        if not left_part or not right_part or left_part is right_part:
            continue
        from_side = left_raw["side"] or spatial_side(match.group("left")[-8:] + " " + match.group("from_port"))
        to_side = right_raw["side"] or spatial_side(match.group("right")[-8:] + " " + match.group("to_port"))
        from_port = ensure_port(left_part, match.group("from_port"), source, from_side)
        to_port = ensure_port(right_part, match.group("to_port"), source, to_side)
        edges.append({"from": left_part["name"], "to": right_part["name"],
                      "from_port": from_port["name"], "to_port": to_port["name"],
                      "kind": "pipe", "direction": connection_direction(
                          match.group("verb"), from_port["name"], to_port["name"]),
                      "verb": match.group("verb"), "inferred": False, "source": source})
        connection_spans.append([match.start(), match.end()])

    insets = []
    for match in INSET_PAT.finditer(text):
        detail = re.sub(r"\s{2,}", " ", match.group(1).strip()).strip(" .。,，;；")
        candidates = [p for p in parts if normalize_key(p["name"]) in normalize_key(detail)]
        target = max(candidates, key=lambda p: len(p["name"]))["name"] if candidates else None
        insets.append({"id": "inset%d" % (len(insets) + 1), "target": target,
                       "title": "局部放大 / Local detail", "details": [detail],
                       "source": {"file": file_name, "span": [match.start(), match.end()]}})
    return {"parts": parts, "edges": edges, "insets": insets, "aliases": aliases,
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
    if part.get("role") == "material" or part.get("kind") == "stream":
        return "stream"
    if re.search(r"泵|pump", name):
        return "pump"
    if re.search(r"阀|valve", name):
        return "valve"
    if re.search(r"釜|reactor", name):
        return "reactor"
    if re.search(r"罐|槽|瓶|tank|vessel|bottle|reservoir", name):
        return "container"
    if re.search(r"检测|传感|探头|电极|detector|sensor|probe|electrode", name):
        return "sensor"
    return "unit"


def body_dimensions(part):
    symbol = symbol_of(part)
    return {"pump": (90, 84), "valve": (104, 64), "reactor": (164, 86),
            "container": (150, 86), "sensor": (96, 82), "unit": (180, 82),
            "stream": (150, 58)}[symbol]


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
    if symbol == "stream":
        # Material flow, not equipment: dashed chip so it is never mistaken for a vessel.
        return ['<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="#fffaf2" '
                'stroke="#b07d3a" stroke-width="1.2" stroke-dasharray="6,4"/>' %
                (x - width / 2, y - height / 2, width, height, height / 2)]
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


def text_box(text, x, y, size, anchor='middle', bold=False):
    units = sum(1.04 if text_units(c) == 2 or c in 'WM@%' else
                .33 if c in ' ilI.,:;|' else .73 if c.isupper() or c in 'mw' else .59
                for c in text)
    width = units * size * (1.08 if bold else 1)
    center = x + {'start': .5, 'middle': 0, 'end': -.5}[anchor] * width
    return {'x': center, 'y': y - size * .36, 'width': width + 6, 'height': size * 1.2 + 3}


def place_ports(geom, bindings):
    fixed = list(geom['headings']) + list(geom['bodies'].values())
    ports = [p for group in geom['ports'].values() for p in group]
    fixed.extend(dict(x=p['x'], y=p['y'], width=12, height=12) for p in ports)
    lines = [seg for edge in bindings for seg in edge['segments']]
    issues = []
    for port in sorted(ports, key=lambda p: -text_units(p['name'])):
        px, py, side = port['x'], port['y'], port['side']
        candidates = []
        if side in ('left', 'right'):
            sign = 1 if side == 'right' else -1
            for dy in (-9, 21, -19, 31, -31, 43, -43, 55):
                candidates.append((px + sign * 9, py + dy, 'start' if sign > 0 else 'end'))
        else:
            sign = -1 if side == 'top' else 1
            for gap in (19, 32, 44):
                for offset, anchor in ((10, 'start'), (-10, 'end'), (0, 'middle')):
                    candidates.append((px + offset, py + 6 + sign * gap, anchor))
        def penalty(candidate):
            rect = text_box(port['name'], *candidate[:2], 16, candidate[2])
            return (sum(boxes_overlap(rect, item) for item in fixed) * 3 +
                    sum(segment_hits_box(a, b, rect) for a, b in lines))
        chosen = min(candidates, key=penalty)
        if penalty(chosen):
            issues.append({'type': 'port_label_obstruction', 'port': port['name'], 'id': port.get('id')})
        x, y, anchor = chosen
        port['label_position'] = [x, y, anchor]
        fixed.append(text_box(port['name'], x, y, 16, anchor))
    return issues


def render_apparatus(st, outdir, title=None):
    """Render an editable apparatus SVG with audited geometry.

    Layout is computed for increasing column/row spacing and the trial with the
    fewest real geometry problems is kept. Edges that skip ranks run in the empty
    channels between columns and in a corridor above the assembly, so a line never
    has to cross an unrelated vessel. Audit uses the drawn body and label box, not
    the generous padding around it.
    """
    started_at = time.time()
    parts = list(st.get("parts") or [])
    if not parts:
        # Nothing could be sourced: keep an honest, openable canvas instead of a
        # broken one-element figure. The caller still reports the case as partial.
        note = "材料中未找到可确证的部件" if re.search(r"[\u4e00-\u9fff]", str(title or "")) \
            else "no apparatus part could be sourced from the provided materials"
        svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="640" height="200" '
               'viewBox="0 0 640 200" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, sans-serif">',
               '<rect x="0" y="0" width="640" height="200" fill="white" stroke="#bbb"/>',
               '<text x="320" y="100" text-anchor="middle" font-size="18" fill="#586675">%s</text>' % esc(note),
               '</svg>']
        with open(os.path.join(outdir, "rig.svg"), "w", encoding="utf-8") as handle:
            handle.write("\n".join(svg))
        with open(os.path.join(outdir, "rig_layout.json"), "w", encoding="utf-8") as handle:
            json.dump({"mode": "apparatus", "n_nodes": 0, "n_edges": 0, "positions": {},
                       "apparatus_parts": [], "apparatus_geometry_issues": [],
                       "apparatus_boxes": {}, "apparatus_body_bounds": {},
                       "apparatus_ports": {}, "interface_bindings": [],
                       "layout_trials": [], "empty_reason": note,
                       "duration_seconds": round(time.time() - started_at, 3)},
                      handle, ensure_ascii=False, indent=2)
        print("wrote rig.svg mode=apparatus nodes=0 (no sourceable part)")
        return
    part_map = {p["name"]: p for p in parts}
    names = [p["name"] for p in parts]
    pipes = [e for e in st.get("edges", []) if e.get("kind") in ("pipe", "assembly") and
             (not e.get("inferred") or e.get("basis") == "series_statement") and
             e.get("from") in part_map and e.get("to") in part_map]
    normal_edges = [e for e in pipes if e.get("direction") != "back"]
    loop_edges = [e for e in pipes if e.get("direction") == "back"]
    ranks = layout_ranks(names, normal_edges)
    columns = {}
    for name in names:
        columns.setdefault(ranks[name], []).append(name)
    max_rank = max(columns) if columns else 0
    skip_count = sum(1 for edge in normal_edges
                     if abs(ranks[edge["from"]] - ranks[edge["to"]]) > 1 and
                     not edge.get("from_port") and not edge.get("to_port"))
    top_margin = 60.0 + 30.0 * skip_count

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
        side_counts_by_name[name] = {side: sum(1 for item in port_items if item["side"] == side)
                                     for side in ("left", "right", "top", "bottom")}
        vertical_count = max(side_counts_by_name[name]["left"], side_counts_by_name[name]["right"])
        body_width, body_height = body_dimensions(part)
        body_height = max(body_height, 52 + 26 * max(0, vertical_count - 1))
        body_sizes[name] = (body_width, body_height)

    def top_space(name):
        return 42 if side_counts_by_name[name]['top'] else 0

    def box_height(name):
        return 18 + 22 * len(labels[name]) + 20 * len(parameter_lines[name]) + \
            14 + body_sizes[name][1] + 18 + top_space(name)

    def order_columns():
        """Barycentre sweep: put parts next to the neighbours they connect to."""
        order = {rank: list(column_names) for rank, column_names in columns.items()}
        index = {}
        for rank, column_names in order.items():
            for position, name in enumerate(column_names):
                index[name] = position
        for _ in range(3):
            for rank in sorted(order):
                def key(name, rank=rank):
                    values = []
                    for edge in pipes:
                        if edge["from"] == name and ranks.get(edge["to"], rank) != rank:
                            values.append(index.get(edge["to"], 0))
                        elif edge["to"] == name and ranks.get(edge["from"], rank) != rank:
                            values.append(index.get(edge["from"], 0))
                    return sum(values) / float(len(values)) if values else index[name]
                order[rank] = sorted(order[rank], key=key)
                for position, name in enumerate(order[rank]):
                    index[name] = position
        return order

    column_order = order_columns()

    def compute(column_gap, row_gap):
        totals = {rank: sum(box_height(name) for name in column_names) +
                  row_gap * max(0, len(column_names) - 1)
                  for rank, column_names in column_order.items()}
        tallest = max(totals.values()) if totals else 0
        positions = {}
        for rank, column_names in column_order.items():
            x = (rank - max_rank / 2.0) * column_gap
            cursor = top_margin + (tallest - totals[rank]) / 2.0
            for name in column_names:
                height = box_height(name)
                y = cursor + height / 2
                positions[name] = (x, y)
                cursor = y + height / 2 + row_gap
        for name, value in ((st.get("layout") or {}).get("positions") or {}).items():
            if name in part_map and isinstance(value, (list, tuple)) and len(value) == 2:
                positions[name] = (float(value[0]), float(value[1]))
        boxes = {name: {"x": positions[name][0], "y": positions[name][1],
                        "width": 230, "height": box_height(name)} for name in names}
        bodies, ports, headings = {}, {}, []
        for part in parts:
            name = part["name"]
            x, y = positions[name]
            body_width, body_height = body_sizes[name]
            box = boxes[name]
            body_y = box["y"] - box["height"] / 2 + 18 + 22 * len(labels[name]) + \
                20 * len(parameter_lines[name]) + 14 + body_height / 2 + top_space(name)
            bodies[name] = {"x": x, "y": body_y, "width": body_width, "height": body_height}
            if symbol_of(part) not in ('unit', 'stream'):
                baseline = y - box['height'] / 2 + 32
                for line in labels[name]:
                    headings.append(text_box(line, x, baseline, 18, bold=True))
                    baseline += 22
                for line in parameter_lines[name]:
                    headings.append(text_box(line, x, baseline, 16))
                    baseline += 20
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
            ports[name] = records
        return {"positions": positions, "boxes": boxes, "bodies": bodies, "ports": ports, "headings": headings,
                "column_gap": column_gap, "row_gap": row_gap}

    def find_port(geom, name, ref):
        if ref is None or ref == "":
            return None
        if isinstance(ref, dict):
            ref = ref.get("id") or ref.get("name")
        key = str(ref).casefold()
        for record in geom["ports"].get(name, []):
            if key in (str(record.get("id")).casefold(), record["name"].casefold()):
                return record
        return None

    def boundary(geom, name, other):
        body = geom["bodies"][name]
        ox, oy = geom["bodies"][other]["x"], geom["bodies"][other]["y"]
        dx, dy = ox - body["x"], oy - body["y"]
        if not dx and not dy:
            return body["x"] + body["width"] / 2, body["y"]
        sx = body["width"] / 2 / abs(dx) if dx else float("inf")
        sy = body["height"] / 2 / abs(dy) if dy else float("inf")
        scale = min(sx, sy)
        return body["x"] + dx * scale, body["y"] + dy * scale

    def channel_x(rank_boundary, geom):
        return (rank_boundary + 0.5 - max_rank / 2.0) * geom["column_gap"]

    def build_bindings(geom, forced=()):
        top_of_assembly = min(box["y"] - box["height"] / 2 for box in geom["boxes"].values()) \
            if geom["boxes"] else 0
        right_of_assembly = max(body["x"] + body["width"] / 2 for body in geom["bodies"].values()) \
            if geom["bodies"] else 0
        skip_edges = [e for e in normal_edges
                      if abs(ranks[e["from"]] - ranks[e["to"]]) > 1 and
                      not e.get("from_port") and not e.get("to_port")]
        skip_edges.sort(key=lambda e: (ranks[e["from"]], ranks[e["to"]]))
        for edge in normal_edges:
            if (edge["from"], edge["to"]) in set(forced) and edge not in skip_edges:
                skip_edges.append(edge)
        bindings = []
        unresolved = []

        def record(edge, points, source_port, target_port):
            bindings.append({"from": edge["from"], "to": edge["to"],
                             "from_port": edge.get("from_port"), "to_port": edge.get("to_port"),
                             "from_resolved": bool(source_port), "to_resolved": bool(target_port),
                             "from_anchor": [round(points[0][0], 2), round(points[0][1], 2)],
                             "to_anchor": [round(points[-1][0], 2), round(points[-1][1], 2)],
                             "segments": [[[round(a, 2), round(b, 2)] for a, b in points[i:i + 2]]
                                          for i in range(len(points) - 1)],
                             "direction": edge.get("direction", "unspecified"),
                             "source": edge.get("source", {}), "verb": edge.get("verb", ""),
                             "basis": edge.get("basis"),
                             "inferred": bool(edge.get("inferred")),
                             "route": "corridor" if edge in skip_edges else
                                      "loop" if edge.get("direction") == "back" else "orthogonal"})

        for edge in normal_edges:
            left, right = edge["from"], edge["to"]
            source_port = find_port(geom, left, edge.get("from_port"))
            target_port = find_port(geom, right, edge.get("to_port"))
            if edge.get("from_port") and not source_port:
                unresolved.append({"edge": [left, right], "side": "from", "port": edge.get("from_port")})
            if edge.get("to_port") and not target_port:
                unresolved.append({"edge": [left, right], "side": "to", "port": edge.get("to_port")})
            x1, y1 = (source_port["x"], source_port["y"]) if source_port else boundary(geom, left, right)
            x2, y2 = (target_port["x"], target_port["y"]) if target_port else boundary(geom, right, left)
            if edge in skip_edges:
                index = skip_edges.index(edge)
                corridor_y = max(14.0, top_of_assembly - 30 - 14 * index)
                left_channel = channel_x(ranks[left], geom)
                right_channel = channel_x(ranks[right] - 1, geom)
                points = [(x1, y1), (left_channel, y1), (left_channel, corridor_y),
                          (right_channel, corridor_y), (right_channel, y2), (x2, y2)]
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
                middle = (x1 + x2) / 2
                points = [(x1, y1), (middle, y1), (middle, y2), (x2, y2)]
            if target_port and target_port['side'] in ('top', 'bottom'):
                ty = y2 + (-10 if target_port['side'] == 'top' else 10)
                mid = channel_x(ranks[right] - (1 if x1 < x2 else 0), geom)
                points = [(x1, y1), (mid, y1), (mid, ty), (x2, ty), (x2, y2)]
            elif target_port and ((target_port['side'] == 'right' and x1 < x2) or
                                  (target_port['side'] == 'left' and x1 > x2)):
                body = geom['bodies'][right]
                lane = max(y1, body['y'] + body['height'] / 2 + 16)
                turn = x2 + (18 if x1 < x2 else -18)
                mid = (x1 + 2 * body['x'] - x2) / 2
                points = [(x1, y1), (mid, y1), (mid, lane), (turn, lane), (turn, y2), (x2, y2)]
            if any(segment_hits_box(a, b, rect) for a, b in zip(points, points[1:]) for rect in geom['headings']):
                for offset in (12, -12, 24, -24, 36, -36):
                    trial = [points[0]] + [(x + offset if x == points[1][0] else x, y)
                                           for x, y in points[1:-1]] + [points[-1]]
                    if all((a[0] == b[0] or a[1] == b[1]) and
                           not any(segment_hits_box(a, b, rect) for rect in geom['headings'])
                           for a, b in zip(trial, trial[1:])):
                        points = trial
                        break
            record(edge, points, source_port, target_port)

        for index, edge in enumerate(loop_edges):
            left, right = edge["from"], edge["to"]
            source_port = find_port(geom, left, edge.get("from_port"))
            target_port = find_port(geom, right, edge.get("to_port"))
            x1, y1 = (source_port["x"], source_port["y"]) if source_port else boundary(geom, left, right)
            x2, y2 = (target_port["x"], target_port["y"]) if target_port else boundary(geom, right, left)
            loop_x = right_of_assembly + 56 + 26 * index
            points = [(x1, y1), (loop_x, y1), (loop_x, y2), (x2, y2)]
            record(edge, points, source_port, target_port)
        return bindings, unresolved

    def audit(geom, bindings):
        issues = []
        for index, left_name in enumerate(names):
            for right_name in names[index + 1:]:
                if boxes_overlap(geom["boxes"][left_name], geom["boxes"][right_name]):
                    issues.append({"type": "node_overlap", "parts": [left_name, right_name]})
                elif boxes_overlap(geom["bodies"][left_name], geom["bodies"][right_name]):
                    issues.append({"type": "body_overlap", "parts": [left_name, right_name]})
        seen = set()
        for binding in bindings:
            endpoints = {binding["from"], binding["to"]}
            for segment in binding["segments"]:
                for other in names:
                    if other in endpoints:
                        continue
                    if segment_hits_box(segment[0], segment[1], geom["bodies"][other]):
                        key = (binding["from"], binding["to"], other)
                        if key not in seen:
                            seen.add(key)
                            issues.append({"type": "edge_crosses_node_body",
                                           "edge": [binding["from"], binding["to"]],
                                           "node": other})
        for binding in bindings:
            if any(segment_hits_box(a, b, rect) for a, b in binding['segments'] for rect in geom['headings']):
                issues.append({'type': 'edge_crosses_text', 'edge': [binding['from'], binding['to']]})
        return issues

    best = None
    trials = []
    # Start compact: a narrower canvas means larger physical type at a fixed column
    # width, so only widen when the compact trial actually collides.
    for factor, row_gap in ((1.0, 54.0), (1.25, 62.0), (1.55, 74.0)):
        geom = compute(236.0 * factor, row_gap)
        bindings, unresolved = build_bindings(geom)
        issues = audit(geom, bindings)
        if issues:
            forced = {(item["edge"][0], item["edge"][1]) for item in issues
                      if item.get("type") == "edge_crosses_node_body"}
            if forced:
                retry_bindings, retry_unresolved = build_bindings(geom, forced)
                retry_issues = audit(geom, retry_bindings)
                if len(retry_issues) < len(issues):
                    bindings, unresolved, issues = retry_bindings, retry_unresolved, retry_issues
        issues.extend(place_ports(geom, bindings))
        trials.append({"column_gap": round(geom["column_gap"], 1),
                       "row_gap": round(geom["row_gap"], 1), "issues": len(issues)})
        if best is None or len(issues) < len(best["issues"]):
            best = {"geom": geom, "bindings": bindings, "issues": issues, "unresolved": unresolved}
        if not issues:
            break
    geom = best["geom"]
    bindings = best["bindings"]
    unresolved_refs = best["unresolved"]
    geometry_issues = best["issues"]
    positions = geom["positions"]
    boxes = geom["boxes"]
    body_bounds = geom["bodies"]
    laid_out_ports = geom["ports"]

    insets = list(st.get("insets") or [])
    main_bottom = max((box["y"] + box["height"] / 2 for box in boxes.values()), default=180)
    inset_y = main_bottom + 90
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
            if len(wrapped) > 4:
                overflow.append({"inset": inset.get("id"), "detail": detail_index})
            lines.extend(wrapped[:4])
        scale = 1.25
        target_box = boxes[target]
        clone_height = target_box["height"] * scale
        panel_height = 96 + clone_height + 22 * len(lines)
        inset_panels.append({"inset": inset, "x": x, "y": inset_y, "scale": scale,
                             "width": max(340, target_box["width"] * scale + 40),
                             "height": panel_height, "clone_height": clone_height,
                             "detail_lines": lines, "overflow": overflow})

    limits = list(body_bounds.values()) + geom['headings'] + inset_panels
    if title:
        limits.append(text_box(title, 0, 24, 22, bold=True))
    for group in laid_out_ports.values():
        for port in group:
            tx, ty, anchor = port['label_position']
            limits.append(text_box(port['name'], tx, ty, 16, anchor))
    geometry_x = [box['x'] + sign * box['width'] / 2 for box in limits for sign in (-1, 1)]
    geometry_x.extend(point[0] for edge in bindings for segment in edge['segments'] for point in segment)
    min_x = int(min(geometry_x) - 23)
    max_x = int(max(geometry_x) + 23)
    # The legend is centred on x=0 and 660 wide; a narrow assembly must not clip it.
    min_x = int(min(min_x, -340))
    max_x = int(max(max_x, 340))
    legend_y = max([inset_y + panel["height"] for panel in inset_panels] + [main_bottom + 80])
    height = int(legend_y + 140)
    width = max_x - min_x

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           'width="%d" height="%d" viewBox="%d 0 %d %d" '
           'font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' %
           (width, height, min_x, width, height)]
    svg.append("<defs>"
               '<marker id="arr-forward" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#2166ac"/></marker>'
               '<marker id="arr-reverse" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#2166ac"/></marker>'
               '<marker id="arr-back" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               '<path d="M0,0 L10,5 L0,10 z" fill="#b2182b"/></marker></defs>')
    if title:
        svg.append('<text x="0" y="24" text-anchor="middle" font-size="22" font-weight="bold">%s</text>' % esc(title))

    svg.append('<g id="edges">')
    for binding in bindings:
        direction = binding["direction"]
        color = "#b2182b" if direction == "back" else "#2166ac" if direction in ("forward", "reverse") else "#586675"
        marker = "arr-back" if direction == "back" else "arr-forward" if direction == "forward" else None
        marker_attr = ' marker-start="url(#arr-reverse)"' if direction == "reverse" else \
            (' marker-end="url(#%s)"' % marker if marker else "")
        dash = ' stroke-dasharray="6,4"' if binding["route"] == "loop" else ""
        if binding.get("basis") == "series_statement":
            dash = ' stroke-dasharray="3,3"'
        points = [binding["from_anchor"]] + [segment[1] for segment in binding["segments"]]
        d = "M " + " L ".join("%.1f %.1f" % tuple(point) for point in points)
        source = binding.get("source", {})
        svg.append('<!-- src: %s#%s kind:pipe direction:%s inferred:%s -->' %
                   (esc(source.get("file", "?")), esc(source.get("span", "?")), esc(direction),
                    "series" if binding.get("basis") == "series_statement" else "false"))
        svg.append('<path d="%s" fill="none" stroke="%s" stroke-width="1.8"%s%s>'
                   '<title>%s</title></path>' %
                   (d, color, dash, marker_attr,
                    esc("%s %s" % (binding.get("verb", ""), "→".join([binding["from"], binding["to"]])))))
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
        start_y = box["y"] - box["height"] / 2 + 18 + 14
        inline = symbol_of(part) in ("unit", "stream")
        if not inline:
            for index, line in enumerate(labels[name]):
                svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="18" font-weight="bold">%s</text>' %
                           (box["x"], start_y + index * 22, esc(line)))
            parameter_y = start_y + 22 * (len(labels[name]) - 1) + 22
            for index, line in enumerate(parameter_lines[name]):
                svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16" fill="#2f4b5c">%s</text>' %
                           (box["x"], parameter_y + index * 20, esc(line)))
        svg.extend(render_body(part, body_bounds[name]))
        if inline:
            # Generic units carry their label inside the outline, so the box is never empty.
            body = body_bounds[name]
            block = 20 * len(labels[name]) + 18 * len(parameter_lines[name])
            cursor_y = body["y"] - block / 2.0 + 14
            for line in labels[name]:
                svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16" '
                           'font-weight="bold">%s</text>' % (body["x"], cursor_y, esc(line)))
                cursor_y += 20
            for line in parameter_lines[name]:
                svg.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="16" '
                           'fill="#2f4b5c">%s</text>' % (body["x"], cursor_y, esc(line)))
                cursor_y += 18
        for port in laid_out_ports[name]:
            px, py, side = port["x"], port["y"], port["side"]
            svg.append('<g id="port-%s" class="interface-port">' % esc(port.get("id") or port["name"]))
            svg.append('<circle cx="%.1f" cy="%.1f" r="4" fill="white" stroke="#334e5c" stroke-width="1.2"/>' % (px, py))
            tx, ty, anchor = port['label_position']
            svg.append('<text x="%.1f" y="%.1f" text-anchor="%s" font-size="16">%s</text>' %
                       (tx, ty, anchor, esc(port['name'])))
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
        desired_cy = y + 44 + panel["clone_height"] / 2
        tx = x - scale * box["x"]
        ty = desired_cy - scale * box["y"]
        target_id = part_map[target].get("id", target)
        svg.append('<use xlink:href="#node-%s" transform="translate(%.2f %.2f) scale(%.3f)"/>' %
                   (esc(target_id), tx, ty, scale))
        detail_y = y + 44 + panel["clone_height"] + 26
        for index, line in enumerate(panel["detail_lines"]):
            svg.append('<text x="%.1f" y="%.1f" font-size="16">%s</text>' %
                       (x - panel["width"] / 2 + 14, detail_y + index * 22, esc(line)))
        svg.append("</g>")
        inset_audit.append({"id": inset.get("id"), "target": target, "rendered": True,
                            "source": source, "overflow": panel["overflow"],
                            "geometry_reuse": "node-%s" % target_id, "scale": scale})
        inset_overflow.extend(panel["overflow"])
    svg.append("</g>")

    has_streams = any(symbol_of(part) == "stream" for part in parts)
    has_series = any(edge.get("basis") == "series_statement" for edge in st.get("edges", []))
    has_undirected = any(binding.get("direction") == "unspecified" for binding in bindings)
    has_directed = any(binding.get("direction") in ("forward", "reverse") for binding in bindings)
    has_back = any(binding.get("direction") == "back" for binding in bindings)
    has_interfaces = any(laid_out_ports.values())
    rows = []
    if has_undirected:
        rows.append(("line", "#586675", "", "",
                     "assembly connection stated in source; no flow direction asserted"))
    if has_series:
        rows.append(("line", "#586675", "", ' stroke-dasharray="3,3"',
                     "series chain: order follows the listing, not confirmed"))
    if has_directed:
        rows.append(("line", "#2166ac", ' marker-end="url(#arr-forward)"', "",
                     "source-stated flow direction"))
    if has_back:
        rows.append(("line", "#b2182b", ' marker-end="url(#arr-back)"', ' stroke-dasharray="6,4"',
                     "source-stated recycle / back flow"))
    if has_interfaces:
        rows.append(("circle", "", "", "",
                     "explicit interface; instance labels keep same-kind parts distinct"))
    if has_streams:
        rows.append(("chip", "", "", "",
                     "material stream stated in the text, not a vessel"))
    legend_height = 28 + 21 * len(rows)
    svg.append('<g id="legend" transform="translate(0,%.1f)">' % legend_y)
    svg.append('<rect x="-330" y="0" width="660" height="%d" fill="white" stroke="#bbb"/>' % legend_height)
    svg.append('<text x="-310" y="21" font-size="16" font-weight="bold">图例 / Legend</text>')
    for index, (kind, color, marker, dash, label) in enumerate(rows):
        y = 43 + 22 * index
        if kind == "line":
            svg.append('<line x1="-300" y1="%d" x2="-255" y2="%d" stroke="%s" stroke-width="1.8"%s%s/>' %
                       (y, y, color, marker, dash))
        elif kind == "circle":
            svg.append('<circle cx="-278" cy="%d" r="4" fill="white" stroke="#334e5c"/>' % y)
        else:
            svg.append('<rect x="-302" y="%d" width="46" height="18" rx="9" fill="#fffaf2" stroke="#b07d3a" '
                       'stroke-width="1.2" stroke-dasharray="6,4"/>' % (y - 9))
        svg.append('<text x="-240" y="%d" font-size="16">%s</text>' % (y + 4, label))
    svg.append("</g></svg>")

    with open(os.path.join(outdir, "rig.svg"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(svg))
    connected = set()
    for edge in pipes:
        connected.update((edge["from"], edge["to"]))
    audit_doc = {"mode": "apparatus", "step_numbers": [s["n"] for s in st.get("steps", [])],
                 "loop_edges": [[e["from"], e["to"]] for e in loop_edges],
                 "parallel_groups": [], "parallel_layout": False,
                 "positions": positions, "route_layout": None, "route_phases": [],
                 "missing_milestones": [], "route_overflow": [],
                 "n_nodes": len(parts), "n_edges": len(pipes),
                 "apparatus_layout": "source_order_stable_assembly_columns_with_skip_corridors",
                 "layout_trials": trials,
                 "apparatus_parts": [{"id": p.get("id"), "name": p["name"], "kind": p.get("kind"),
                                      "source": p.get("source", {})} for p in parts],
                 "interface_bindings": bindings,
                 "unresolved_interface_refs": unresolved_refs,
                 "apparatus_ports": laid_out_ports,
                 "apparatus_parameters": [{"part": p["name"], "id": parameter.get("id"),
                                           "name": parameter.get("name"), "value": parameter.get("value"),
                                           "unit": parameter.get("unit")}
                                          for p in parts for parameter in (p.get("parameters") or [])],
                 "apparatus_boxes": boxes, "apparatus_body_bounds": body_bounds,
                 "apparatus_insets": inset_audit, "apparatus_inset_overflow": inset_overflow,
                 "apparatus_geometry_issues": geometry_issues,
                 "unconnected_parts": [name for name in names if name not in connected],
                 "duration_seconds": round(time.time() - started_at, 3)}
    if len(parts) >= 7 and max_rank >= 3:
        middle = max_rank // 2
        audit_doc["panel_split_suggestion"] = {
            "reason": "density: %d parts over %d columns exceeds a readable single panel at 174 mm" %
                      (len(parts), max_rank + 1),
            "groups": [[name for name in names if ranks[name] <= middle],
                       [name for name in names if ranks[name] > middle]],
            "note": "split along the stated dependency direction; keep every cross-panel link labelled"}
    with open(os.path.join(outdir, "rig_layout.json"), "w", encoding="utf-8") as handle:
        json.dump(audit_doc, handle, ensure_ascii=False, indent=2)
    print("wrote rig.svg mode=apparatus nodes=%d interfaces=%d insets=%d geometry_issues=%d" %
          (len(parts), len(bindings), len(inset_audit), len(geometry_issues)))
