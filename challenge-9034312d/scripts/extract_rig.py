#!/usr/bin/env python3
"""Extract parts, steps, connections and flow directions from lab/technical materials.

Outputs workdir/rig_structure.json:
  parts:      [{id, name, kind, source}]           # 部件/单元/阶段
  steps:      [{id, n, text, source}]              # 编号步骤（按材料出现顺序）
  edges:      [{from, to, kind, direction, inferred, source}]
              kind: pipe|wire|flow|sequence|depends_on
  phases:     [{name, goal, methods, source}]      # 技术路线阶段
Direction words (lexicon) decide arrow direction; connections not explicitly
stated are NOT created (optionally marked inferred by caller).
"""
import argparse, json, os, re, subprocess, sys

from apparatus_lib import extract_apparatus, extract_part_parameters, kind_of, normalize_part_ids

LEX = os.path.join(os.path.dirname(__file__), "..", "resources", "rig_lexicon.json")

STEP_PAT = re.compile(
    r"(?:(?:步骤|step|Stage|阶段)\s*(?P<marked>\d{1,2})\s*[.:：、]?\s*|"
    r"^[ \t]*(?P<lined>\d{1,2})\s*[.:：、]\s*)(?P<text>[^\n。；;]{4,80})",
    re.I | re.M)
PHASE_PAT = re.compile(r"(?:阶段|Phase|Stage)\s*(\d{1,2})\s*[.:：、]?\s*([^\n。；;]{2,80})", re.I)
CONNECT_PAT = re.compile(
    r"([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff./-]{0,29}?)\s*"
    r"(连接|接入|通过|经|通向|流入|流入到|进入|通入|接到|连到|连接到|回流至|回流|循环至|返回|feeds? into|connects? to|flows? into|inlet to|outlet to|linked to|attached to|recycle[sd]? to|returned to)"
    r"\s*([A-Za-z0-9\u4e00-\u9fff][\w\u4e00-\u9fff./-]{0,29})")

DIR_WORDS = {
    "into": ["流入", "进入", "通入", "feeds into", "flows into", "inlet"],
    "outof": ["流出", "出口", "流出到", "outlet", "drains to"],
    "back": ["回流", "循环", "返回", "recycle", "loop back", "returned to"],
}

def direction_of(text):
    low = text.lower()
    for w in DIR_WORDS["back"]:
        if w in low or w in text:
            return "back"
    for w in DIR_WORDS["outof"]:
        if w in low or w in text:
            return "forward"  # A 流出到 B: A -> B
    for w in DIR_WORDS["into"]:
        if w in low or w in text:
            return "forward"
    return "unspecified"


def clean_endpoint(value, side):
    value = value.strip(" ，。,:：的由从")
    value = re.sub(r"^(?:同时|然后|随后|并且)", "", value)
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
    if path.lower().endswith(".pdf"):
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
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def normalized_figure_id(value):
    match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", str(value or ""), re.I)
    return str(int(match.group(1))) + match.group(2).lower() if match else None


def scoped_materials(summary):
    """Keep documentary evidence but exclude non-target figure artifacts.

    A paper PDF may describe the target figure and remains eligible. Binary images,
    editable SVG sources and Office files are not decoded as scientific prose.
    """
    target = normalized_figure_id(summary.get("target_figure"))
    included, audit = [], []
    supported = (".pdf", ".md", ".txt", ".csv", ".tsv", ".json")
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    lex = json.load(open(LEX, encoding="utf-8"))
    summary = json.load(open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8"))
    materials, material_scope = scoped_materials(summary)

    parts, steps, phases, edges, insets = [], [], [], [], []
    apparatus_ambiguities = []
    seen = {}
    def part(name, src, kind=None):
        name = name.strip()
        key = name.casefold()
        if not key or len(name) < 1 or len(name) > 48:
            return None
        if key in seen:
            existing = seen[key]
            if kind and existing.get("kind") in (None, "unit"):
                existing["kind"] = kind
            return existing
        item = {"id": f"p{len(parts)}", "name": name,
                "kind": kind or kind_of(name, lex), "source": src, "ports": [], "parameters": []}
        seen[key] = item
        parts.append(item)
        return item

    for m in materials:
        text = read_material(m["path"])
        if not text:
            continue
        # Apparatus inventories, explicit port-to-port connections and source-backed
        # inset requests are candidates only; the Agent must review them.
        apparatus = extract_apparatus(text, m["name"], lex)
        for candidate in apparatus["parts"]:
            target_part = part(candidate["name"], candidate["source"], candidate.get("kind"))
            if target_part is None:
                continue
            for candidate_port in candidate.get("ports", []):
                if not any(p.get("name", "").casefold() == candidate_port.get("name", "").casefold()
                           for p in target_part["ports"]):
                    target_part["ports"].append(dict(candidate_port))
        edges.extend(apparatus["edges"])
        insets.extend(apparatus["insets"])
        apparatus_ambiguities.extend(apparatus["ambiguities"])
        # phases (technical routes; agent adds only source-backed methods/milestones)
        for mm in PHASE_PAT.finditer(text):
            number = int(mm.group(1))
            phases.append({"id": "phase%d" % number, "name": "Phase %d" % number,
                           "goal": mm.group(2).strip(), "methods": [], "milestones": [],
                           "source": {"file": m["name"], "span": [mm.start(), mm.end()]}})
        # steps (order = appearance order)
        for mm in STEP_PAT.finditer(text):
            steps.append({"n": int(mm.group("marked") or mm.group("lined")),
                          "text": mm.group("text").strip(),
                          "source": {"file": m["name"], "span": [mm.start(), mm.end()]}})
        # connections; port-aware matches above own their full spans and must not
        # be emitted again as long, unnormalised endpoint names.
        for mm in CONNECT_PAT.finditer(text):
            if any(mm.start() < end and mm.end() > start
                   for start, end in apparatus["connection_spans"]):
                continue
            raw_fa, verb, raw_fb = mm.group(1), mm.group(2), mm.group(3)
            src = {"file": m["name"], "span": [mm.start(), mm.end()]}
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
            fa = clean_endpoint(raw_fa, "from")
            fb = clean_endpoint(raw_fb, "to")
            if not fa or not fb:
                continue
            part(fa, src); part(fb, src)
            edges.append({"from": fa, "to": fb, "kind": "pipe",
                          "direction": direction_of(mm.group(0)),
                          "verb": verb, "inferred": False, "source": src})
        for assignment in extract_part_parameters(text, m["name"], parts):
            target = seen.get(assignment["part"].casefold())
            if target is not None:
                target["parameters"].append(assignment["parameter"])
        # sequential step edges in appearance order
        for s1, s2 in zip(steps, steps[1:]):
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
        # parallel / loop keywords for structure annotation
        parallel = bool(re.search(r"同时|并行|meanwhile|in parallel", text, re.I))
        loop = bool(re.search(r"回流|循环|重复|repeat|recycle", text, re.I))
        terminal = bool(re.search(r"结束|终止|until|终止条件", text, re.I))

    # dedupe edges
    uniq, es = set(), []
    for e in edges:
        k = (e["from"], e["to"], e["kind"], e.get("from_port"), e.get("to_port"))
        if k not in uniq:
            uniq.add(k); es.append(e)

    normalize_part_ids(parts)
    out = {"case_id": summary["case_id"], "parts": parts, "steps": steps, "phases": phases,
           "edges": es, "insets": insets, "apparatus_ambiguities": apparatus_ambiguities,
           "material_scope": material_scope,
           "parallel_groups": [], "reviewed": False, "change_records": [],
           "structure_hints": {"parallel": parallel if 'parallel' in dir() else False,
                               "loop": loop if 'loop' in dir() else False,
                               "terminal": terminal if 'terminal' in dir() else False},
           "notes": "only stated connections; direction from flow words; steps numbered by appearance order"}
    p = os.path.join(a.workdir, "rig_structure.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; parts={len(parts)} steps={len(steps)} edges={len(es)}")

if __name__ == "__main__":
    main()
