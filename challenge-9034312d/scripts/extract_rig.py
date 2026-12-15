#!/usr/bin/env python3
"""Extract parts, steps, connections and flow directions from lab/technical materials.

Outputs workdir/rig_structure.json:
  parts:        [{id, name, kind, ports, parameters, source}]
  steps:        [{id, n, text, source}]      # numbered steps, first mention only
  step_references: [{n, text, source}]       # later mentions such as "回流至步骤3"
  edges:        [{from, to, kind, direction, inferred, source}]
                kind: pipe|wire|flow|sequence|depends_on
  phases:       [{id, name, goal, methods, milestones, source}]
  part_aliases: [{endpoint, part, rule, source}]

Only explicitly stated connections are created. Direction words decide arrows;
connection endpoints are normalised and aliased onto inventory labels so one
physical part is not duplicated.  Candidates still require Agent review.
"""
import argparse, json, os, re, subprocess, sys

from apparatus_lib import (add_port, clean_part_name, extract_apparatus,
                           extract_parameter_parts, extract_part_parameters, is_placeholder_name, kind_of,
                           normalize_key, normalize_part_ids, spatial_side,
                           split_connective, split_endpoint)

LEX = os.path.join(os.path.dirname(__file__), "..", "resources", "rig_lexicon.json")

CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9, "十": 10}
NUM_TOKEN = r"(?:\d{1,2}|[一二三四五六七八九十]{1,3})"

STEP_PAT = re.compile(
    r"(?:^[ \t]*(?:[（(](?P<paren>\d{1,2})[）)]|(?P<lined>\d{1,2})[.、．)）])\s*|"
    r"^[ \t]*[（(](?P<roman>i{1,3}|iv|v|vi{1,3}|ix|x)[）)]\s*|"
    r"(?:步骤|step|stage)\s*(?P<marked>" + NUM_TOKEN + r")\s*[.:：、]?\s*|"
    r"第\s*(?P<cnstep>" + NUM_TOKEN + r")\s*步\s*[.:：、]?\s*|"
    r"(?:aim|task|work\s*package|wp)\s*(?P<aim>\d{1,2})\s*[.:：、-]?\s*)"
    r"(?P<text>[^\n。；;]{4,120})", re.I | re.M)
PHASE_HEAD = re.compile(
    r"(?P<cn>第\s*(?P<num>" + NUM_TOKEN + r")\s*(?:阶段|步|部分))|"
    r"(?P<en>(?:Phase|Stage)\s*(?P<arnum>\d{1,2}))", re.I)
PHASE_FIELD = re.compile(r"(?:方法|技术手段|手段|研究内容|methods?|approach)\s*[:：]", re.I)
GOAL_FIELD = re.compile(r"(?:阶段目标|研究目标|目标|objectives?|goals?)\s*[:：]", re.I)
INPUT_FIELD = re.compile(r"(?:输入|投入|inputs?)\s*[:：]", re.I)
OUTPUT_FIELD = re.compile(r"(?:输出|产出|outputs?)\s*[:：]", re.I)
MILESTONE_FIELD = re.compile(r"(?:里程碑|考核指标|milestones?|deliverables?)\s*[:：]", re.I)
RECYCLE_REF = re.compile(
    r"(?:回流|返回|循环|重复|返工|recycle|repeat|return)\s*(?:至|到|to)?\s*"
    r"(?:步骤|step|第)\s*(" + NUM_TOKEN + r")\s*步?", re.I)
CONNECT_PAT = re.compile(
    r"([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff/\- ]{0,59}?)\s*"
    r"(连接|接入|通过|经|通向|流入|流入到|进入|通入|接到|连到|连接到|回流至|回流|循环至|返回|泵入|泵送至|输送至|取样自|取出自|feeds? into|connects? to|flows? into|inlet to|outlet to|linked to|attached to|recycle[sd]? to|returned to|withdrawn from|sampled from|drawn from|eluted from|pumped into|delivered into|fed to|passed to|transferred to)"
    r"\s*([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff/\- ]{0,89})")
STREAM_PAT = re.compile(
    r"(?:^|[\s/])(?:[a-z]*\s)?(?:medium|culture|supernatant|eluate|effluent|permeate|retentate|"
    r"product|sample|feed|broth|lysate|filtrate|biomass|cells)$|"
    r"(?:液|培养基|上清|滤液|流出液|洗脱液|进料|料液|样品|产物|菌液|细胞悬液|废水|废液)$",
    re.I)
CONTINUATION_PAT = re.compile(
    r"(?:\s*(?:,|and|then)\s+|\s*[，,]\s*(?:再|然后|随后)?\s*|\s*(?:再|然后|随后)\s*)"
    r"(?:passed|fed|delivered|transferred|routed|pumped|进入|送至|接入|通入|流入)\s*"
    r"(?:to|into|至)?\s*([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff/\- ]{0,40})", re.I)

DIR_WORDS = {
    "into": ["流入", "进入", "通入", "feeds into", "flows into", "inlet"],
    "outof": ["流出", "出口", "流出到", "outlet", "drains to"],
    "back": ["回流", "循环", "返回", "recycle", "loop back", "returned to"],
}


def cn_number(token):
    token = str(token or "").strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in CN_DIGITS:
        return CN_DIGITS[token]
    match = re.fullmatch(r"十([一二三四五六七八九])", token)
    if match:
        return 10 + CN_DIGITS[match.group(1)]
    match = re.fullmatch(r"([一二三四五六七八九])十([一二三四五六七八九])?", token)
    if match:
        return CN_DIGITS[match.group(1)] * 10 + (CN_DIGITS.get(match.group(2) or "", 0))
    roman = re.fullmatch(r"(?i)(x|ix|v|iv|i{1,3}|vi{1,3})", token)
    if roman:
        values = {"i": 1, "v": 5, "x": 10}
        total, previous = 0, 0
        for char in reversed(roman.group(1).lower()):
            value = values[char]
            total += -value if value < previous else value
            previous = max(previous, value)
        return total or None
    return None


def direction_of(text):
    low = text.lower()
    for word in DIR_WORDS["back"]:
        if word in low or word in text:
            return "back"
    for word in DIR_WORDS["outof"]:
        if word in low or word in text:
            return "forward"
    for word in DIR_WORDS["into"]:
        if word in low or word in text:
            return "forward"
    return "unspecified"


def clean_endpoint(value, side):
    info = split_endpoint(value)
    value = info["base"].strip(" ，。,:：的由从")
    value = re.sub(r"^(?:同时|然后|随后|并且|将|把)", "", value)
    if side == "from" and "由" in value:
        value = value.rsplit("由", 1)[1]
    if side == "to":
        marker = re.search(r"(?:流入|进入|通入|回流至|流向|通向)([^，。；;]*)$", value)
        if marker:
            value = marker.group(1)
    value = re.sub(r"(?:输送|泵送|推动|携带)$", "", value)
    value = re.sub(r"(?:冷却|加热|过滤|处理)后$", "", value)
    return value.strip(" ，。,:：")


def read_material(path):
    lower = path.lower()
    if lower.endswith(".pdf"):
        try:
            proc = subprocess.run(["pdftotext", "-layout", path, "-"], check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            return proc.stdout.decode("utf-8", errors="replace")
        except Exception:
            for module in ("pypdf", "PyPDF2"):
                try:
                    mod = __import__(module)
                    return "\n".join((page.extract_text() or "") for page in mod.PdfReader(path).pages)
                except ImportError:
                    continue
                except Exception as exc:
                    print("warn: PDF extraction failed: %s" % exc, file=sys.stderr)
                    return ""
            print("warn: PDF not extracted; use pdftotext or pypdf", file=sys.stderr)
            return ""
    if lower.endswith(".docx"):
        return read_docx(path)
    if lower.endswith((".html", ".htm")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                raw = handle.read()
        except OSError:
            return ""
        raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
        raw = re.sub(r"(?s)<[^>]+>", " ", raw)
        return re.sub(r"[ \t]+", " ", raw)
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def read_docx(path):
    """Plain-text extraction from a .docx without third-party parsers."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", errors="replace")
    except Exception as exc:
        print("warn: docx extraction failed: %s" % exc, file=sys.stderr)
        return ""
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    return re.sub(r"[ \t]+", " ", xml)


def normalized_figure_id(value):
    match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", str(value or ""), re.I)
    return str(int(match.group(1))) + match.group(2).lower() if match else None


def scoped_materials(summary):
    """Keep prose/data evidence and record why every other material is excluded."""
    target = normalized_figure_id(summary.get("target_figure"))
    included, audit = [], []
    supported = (".pdf", ".md", ".txt", ".csv", ".tsv", ".json", ".docx", ".html", ".htm")
    for material in summary.get("materials", []):
        name = material.get("name", "")
        ext = os.path.splitext(name)[1].lower()
        figure_id = normalized_figure_id(os.path.splitext(os.path.basename(name))[0])
        if target and figure_id and figure_id != target:
            audit.append({"name": name, "included": False,
                          "reason": "non-target figure artifact", "figure_id": figure_id})
            continue
        if ext not in supported:
            audit.append({"name": name, "included": False,
                          "reason": "not a supported prose/data source for extraction"})
            continue
        item = dict(material)
        item["scope_role"] = "target_figure_source" if target and figure_id == target else "documentary_evidence"
        included.append(item)
        audit.append({"name": name, "included": True, "role": item["scope_role"],
                      "figure_id": figure_id})
    return included, {"target_figure": summary.get("target_figure"),
                      "normalized_target": target, "materials": audit}


def parse_phases(text, file_name):
    """Parse stage name, objective, methods, inputs, outputs and milestones separately."""
    heads = list(PHASE_HEAD.finditer(text))
    phases = []
    for index, head in enumerate(heads):
        number = cn_number(head.group("num") or head.group("arnum"))
        if number is None:
            continue
        end = heads[index + 1].start() if index + 1 < len(heads) else len(text)
        body = re.split(r"\n\s*\n", text[head.end():end])[0]
        fields = []
        for kind, pattern in (("methods", PHASE_FIELD), ("goal", GOAL_FIELD),
                              ("inputs", INPUT_FIELD), ("outputs", OUTPUT_FIELD),
                              ("milestones", MILESTONE_FIELD)):
            match = pattern.search(body)
            if match:
                fields.append((match.start(), kind, match))
        fields.sort(key=lambda item: item[0])
        first_field = fields[0][0] if fields else len(body)
        heading = body[:first_field].strip(" \t，。；;:：")
        values = {"methods": [], "goal": "", "inputs": [], "outputs": [], "milestones": []}
        for field_index, (_, kind, match) in enumerate(fields):
            stop = fields[field_index + 1][0] if field_index + 1 < len(fields) else len(body)
            content = body[match.end():stop]
            if kind == "goal":
                values[kind] = re.sub(r"\s+", " ", content).strip(" \t，。；;:：")
            else:
                values[kind] = split_items(content)
        if not heading and not any(values.values()):
            continue
        phases.append({"id": "phase%d" % number,
                       "name": heading or values["goal"] or "阶段 %d" % number,
                       "goal": values["goal"], "methods": values["methods"],
                       "inputs": values["inputs"], "outputs": values["outputs"],
                       "milestones": values["milestones"],
                       "source": {"file": file_name, "span": [head.start(), end]},
                       "stage_number": number})
    unique, seen = [], set()
    for phase in phases:
        if phase["id"] in seen:
            continue
        seen.add(phase["id"])
        unique.append(phase)
    return unique


def split_items(text):
    text = re.sub(r"\s+", " ", text).strip(" \t，。；;:：")
    if not text:
        return []
    items = [item.strip(" \t，。；;:：") for item in re.split(r"[；;、/]| and ", text)]
    return [item for item in items if item]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    lex = json.load(open(LEX, encoding="utf-8"))
    summary = json.load(open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8"))
    materials, material_scope = scoped_materials(summary)
    swap_verbs = {str(verb).casefold() for verb in lex.get("swap_verbs", [])}

    parts, steps, step_references, phases, edges, insets = [], [], [], [], [], []
    apparatus_ambiguities, part_aliases = [], []
    seen = {}

    def part(name, src, kind=None):
        name = clean_part_name(name)
        if not name or len(name) > 48 or is_placeholder_name(name):
            return None
        key = normalize_key(name)
        if key in seen:
            existing = seen[key]
            if kind and existing.get("kind") in (None, "unit"):
                existing["kind"] = kind
            return existing
        candidates = [item for existing_key, item in seen.items()
                      if existing_key and min(len(existing_key), len(key)) >= 2 and
                      (existing_key in key or key in existing_key)]
        if len(candidates) == 1:
            part_aliases.append({"endpoint": name, "part": candidates[0]["name"],
                                 "rule": "unique_inventory_containment", "source": src})
            return candidates[0]
        item = {"id": f"p{len(parts)}", "name": name,
                "kind": kind or kind_of(name, lex), "source": src, "ports": [], "parameters": []}
        seen[key] = item
        parts.append(item)
        return item

    unreadable = []
    parallel = loop = False
    terminals = []
    for m in materials:
        text = read_material(m["path"])
        if not text.strip(" \t\r\n\f"):
            lower = m.get("name", "").lower()
            reason = ("scanned or protected PDF without a text layer" if lower.endswith(".pdf")
                      else "empty or unreadable file")
            unreadable.append({"name": m["name"], "reason": reason,
                               "bytes": m.get("bytes")})
            material_scope["materials"].append({
                "name": m["name"], "included": False,
                "role": m.get("scope_role"), "reason": reason, "readable": False})
            continue
        # Apparatus inventories, explicit port-to-port connections and source-backed
        # inset requests are candidates only; the Agent must review them.
        apparatus = extract_apparatus(text, m["name"], lex)
        for candidate in apparatus["parts"]:
            target_part = part(candidate["name"], candidate["source"], candidate.get("kind"))
            if target_part is None:
                continue
            for candidate_port in candidate.get("ports", []):
                add_port(target_part, candidate_port.get("name"), candidate_port.get("source", candidate["source"]),
                         candidate_port.get("side"))
        edges.extend(apparatus["edges"])
        insets.extend(apparatus["insets"])
        apparatus_ambiguities.extend(apparatus["ambiguities"])
        part_aliases.extend(apparatus.get("aliases", []))
        phases.extend(parse_phases(text, m["name"]))

        # Steps: the first numbered mention defines the step; later mentions of the
        # same number ("回流至步骤3") are references and must not create duplicates.
        file_steps = []
        for mm in STEP_PAT.finditer(text):
            number = cn_number(mm.group("marked") or mm.group("cnstep") or mm.group("paren") or
                                mm.group("lined") or mm.group("roman") or mm.group("aim"))
            if number is None:
                continue
            sentence_start = max(text.rfind("。", 0, mm.start()), text.rfind("\n", 0, mm.start()),
                                 text.rfind("；", 0, mm.start())) + 1
            prefix = text[sentence_start:mm.start()]
            reference = bool(re.search(r"(?:回流|返回|循环|重复|返工|见|参见|同|按|至|到)", prefix)) or \
                bool(re.match(r"\s*(?:重新|再次|重复)", mm.group("text")))
            item = {"n": number, "text": mm.group("text").strip(),
                    "source": {"file": m["name"], "span": [mm.start(), mm.end()]}}
            if re.match(r"^[\d.]+(?:\s|$)", item["text"]):
                continue  # section numbering such as "3.2 Methods", not a procedure step
            if reference or any(step["n"] == number for step in file_steps):
                step_references.append(item)
                continue
            steps.append(item)
            file_steps.append(item)

        # Connections and material flow: port-aware matches above own their spans.
        for mm in CONNECT_PAT.finditer(text):
            if any(mm.start() < end and mm.end() > start
                   for start, end in apparatus["connection_spans"]):
                continue
            raw_fa, verb, raw_fb = mm.group(1), mm.group(2), mm.group(3)
            src = {"file": m["name"], "span": [mm.start(), mm.end()]}
            fa_head, fa_port = split_connective(raw_fa)
            fa_info = split_endpoint(fa_head)
            if fa_port and not fa_info["port"]:
                fa_info["port"] = fa_port
                fa_info["side"] = fa_info["side"] or spatial_side(fa_port)
            fb_head, fb_port = split_connective(raw_fb)
            fb_info = split_endpoint(fb_head)
            if fb_port and not fb_info["port"]:
                fb_info["port"] = fb_port
                fb_info["side"] = fb_info["side"] or spatial_side(fb_port)
            if verb == "经" and re.search(r"(?:流入|进入|通入)", raw_fb):
                middle_raw, target_raw = re.split(r"(?:流入|进入|通入)", raw_fb, maxsplit=1)
                middle = clean_endpoint(middle_raw, "from")
                target = clean_endpoint(target_raw, "to")
                source = clean_endpoint(raw_fa, "from")
                if source and middle:
                    part(source, src); part(middle, src)
                    edges.append({"from": source, "to": middle, "kind": "pipe",
                                  "direction": "forward", "verb": "经", "inferred": False, "source": src})
                if middle and target:
                    part(middle, src); part(target, src)
                    edges.append({"from": middle, "to": target, "kind": "pipe",
                                  "direction": "forward", "verb": "流入", "inferred": False, "source": src})
                continue
            fa = clean_endpoint(fa_head, "from")
            fb = clean_endpoint(fb_head, "to")
            if not fa or not fb or is_placeholder_name(fa) or is_placeholder_name(fb):
                continue
            # A sentence about a step ("洗脱液回流至步骤3") is a step reference, not a
            # pipe between two apparatus parts; RECYCLE_REF already created that edge.
            if re.search(r"(?:步骤|step)\s*(?:\d{1,2}|[一二三四五六七八九十])", fb, re.I) or \
                    re.search(r"(?:步骤|step)\s*(?:\d{1,2}|[一二三四五六七八九十])", fa, re.I):
                continue
            fa_part, fb_part = part(fa, src), part(fb, src)
            if fa_part is None or fb_part is None or fa_part is fb_part:
                continue
            if str(verb).casefold() in swap_verbs:
                # "product withdrawn from the column": the column is the source.
                fa_part, fb_part = fb_part, fa_part
                fa_info, fb_info = fb_info, fa_info
            edge = {"from": fa_part["name"], "to": fb_part["name"], "kind": "pipe",
                    "direction": direction_of(mm.group(0)),
                    "verb": verb, "inferred": False, "source": src}
            if fa_info["port"] or fa_info["side"]:
                edge["from_port"] = add_port(fa_part, fa_info["port"] or fa_info["side_word"],
                                             src, fa_info["side"])["name"]
            if fb_info["port"] or fb_info["side"]:
                edge["to_port"] = add_port(fb_part, fb_info["port"] or fb_info["side_word"],
                                           src, fb_info["side"])["name"]
            edges.append(edge)

            # "…and passed to the sampling valve": the continuation inside the same
            # clause is part of the chain, so it becomes an edge from that target
            # instead of being dropped.
            continuation = CONTINUATION_PAT.search(raw_fb)
            if continuation:
                next_name = clean_endpoint(split_connective(continuation.group(1))[0], "to")
                kind = kind_of(next_name, lex)
                if next_name and not is_placeholder_name(next_name) and len(next_name) <= 40 and \
                        (kind in ("instrument", "container") or DEVICE_SUFFIX.search(next_name)):
                    next_part = part(next_name, src)
                    if next_part is not None and next_part is not fb_part:
                        edges.append({"from": fb_part["name"], "to": next_part["name"], "kind": "pipe",
                                      "direction": "forward", "verb": continuation.group(0).strip(),
                                      "inferred": False,
                                      "source": {"file": m["name"],
                                                 "span": [mm.start(3) + continuation.start(),
                                                          mm.start(3) + continuation.end()]}})

        for candidate in extract_parameter_parts(text, m["name"], lex):
            part(candidate["name"], candidate["source"], candidate.get("kind"))
        for assignment in extract_part_parameters(text, m["name"], parts):
            target = seen.get(normalize_key(assignment["part"]))
            if target is not None:
                target["parameters"].append(assignment["parameter"])

        # Sequential step edges stay inside one source file; a second document may
        # be an independent protocol rather than the continuation of the first.
        for s1, s2 in zip(file_steps, file_steps[1:]):
            first_source, second_source = s1.get("source", {}), s2.get("source", {})
            if first_source.get("file") == second_source.get("file") and \
                    isinstance(first_source.get("span"), list) and isinstance(second_source.get("span"), list):
                sequence_source = {"file": second_source.get("file"),
                                   "span": [first_source["span"][0], second_source["span"][1]]}
            else:
                sequence_source = second_source or first_source
            edges.append({"from": f"step{s1['n']}", "to": f"step{s2['n']}", "kind": "sequence",
                          "direction": "forward", "verb": "然后/顺序", "inferred": False,
                          "source": sequence_source})

        # A stated recycle ("回流至步骤3", "repeat from step 2") becomes a real back edge
        # from the step that states it, not a duplicate step node.
        for recycle in RECYCLE_REF.finditer(text):
            target = cn_number(recycle.group(1))
            if target is None:
                continue
            owner = None
            for step in file_steps:
                span = (step.get("source") or {}).get("span")
                if isinstance(span, list) and span[0] <= recycle.start():
                    owner = step
            if owner is None or owner["n"] == target:
                continue
            edges.append({"from": f"step{owner['n']}", "to": f"step{target}", "kind": "sequence",
                          "direction": "back", "verb": recycle.group(0).strip(),
                          "inferred": False,
                          "source": {"file": m["name"], "span": [recycle.start(), recycle.end()]}})

            start = max(text.rfind(c, 0, recycle.start()) for c in '。；;\n') + 1
            condition = re.search(r'(?:若|如果|当|如(?=.{1,16}则)|\bif\b|\bwhen\b)[^。；;\n]*', text[start:recycle.start()], re.I)
            if condition:
                label = re.split(r'[，,](?!\d)', condition.group().strip(), maxsplit=1)[0].rstrip('：: ')
                edges[-1]['condition'] = label
                edges[-1]['source']['span'][0] = start + condition.start()

        parallel |= bool(re.search(r"同时|并行|meanwhile|in parallel", text, re.I))
        loop |= bool(re.search(r"回流|循环|重复|repeat|recycle", text, re.I))
        if file_steps:
            for match in re.finditer(r'(?<!未)(?<!不)(?:结束|终止)|\buntil\b[^.\n]{0,40}\b(?:complete|completed|finish|finished|end|done)\b|\b(?:stop|end|terminate)\b(?=\s*(?:[.!]|$|if\b|when\b))', text, re.I):
                if match.start() < file_steps[-1]['source']['span'][0]:
                    continue
                terminals.append({'file': m['name'], 'span': list(match.span())})
                break

    uniq, es = set(), []
    for e in edges:
        k = (e["from"], e["to"], e["kind"], e.get("from_port"), e.get("to_port"), e.get("direction"))
        if k not in uniq:
            uniq.add(k); es.append(e)

    normalize_part_ids(parts)
    # Material streams (feed, culture, eluate, waste water) are not equipment: mark
    # them so the renderer can draw a flow chip instead of a vessel box.
    role_candidates = []
    material_vessel = re.compile(
        r"\b(?:medium|culture|sample|product|feed|broth|waste\s*water)\s+"
        r"(?:vessel|bottle|flask|reservoir|tank|bag|container)\b", re.I)
    for part in parts:
        name = str(part.get("name", ""))
        if STREAM_PAT.search(name) and part.get("kind") != "container":
            part["role"] = "material"
            part["kind"] = "stream"
            part["role_basis"] = "name_suffix"
        elif part.get("kind") == "container" and material_vessel.search(name):
            # "medium reservoir" is a vessel holding material, not a stream: keep the
            # symbol but record the question so the Agent can override with "roles".
            role_candidates.append({"part": name, "kept_as": "container",
                                    "question": "vessel that holds a material, or the material itself?",
                                    "source": part.get("source", {})})
    versions = {}
    for material in materials:
        label = material.get("sha256") or ""
        versions[material.get("name", "")] = ("sha256:" + label[:12]) if label else "unspecified"

    def stamp(node):
        source = node.get("source") if isinstance(node, dict) else None
        if isinstance(source, dict) and "file" in source:
            source.setdefault("version", versions.get(source["file"], "unspecified"))

    for part in parts:
        stamp(part)
        for port in part.get("ports") or []:
            stamp(port)
        for parameter in part.get("parameters") or []:
            stamp(parameter)
    for collection in (steps, step_references, phases, es, insets):
        for item in collection:
            stamp(item)

    out = {"case_id": summary["case_id"], "parts": parts, "steps": steps, "phases": phases,
           "step_references": step_references, "edges": es, "insets": insets,
           "apparatus_ambiguities": apparatus_ambiguities, "part_aliases": part_aliases,
           "material_scope": material_scope, "source_versions": versions,
           "unreadable_materials": unreadable,
           "role_candidates": role_candidates, "roles": {},
           "parallel_groups": [], "reviewed": False, "change_records": [],
           "terminal_sources": [dict(t, version=versions.get(t['file'])) for t in terminals],
           "structure_hints": {"parallel": parallel, "loop": loop, "terminal": bool(terminals)},
           "notes": "only stated connections; direction from flow words; steps numbered by first mention"}
    p = os.path.join(a.workdir, "rig_structure.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; parts=%d steps=%d edges=%d phases=%d aliases=%d refs=%d" %
          (p, len(parts), len(steps), len(es), len(phases), len(part_aliases), len(step_references)))


if __name__ == "__main__":
    main()
