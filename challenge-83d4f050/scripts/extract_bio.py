#!/usr/bin/env python3
"""Extract source-spanned biological mechanism candidates for agent review."""
import argparse
import json
import os
import re
import subprocess

UNIT = re.compile(r"(\d+(?:\.\d+)?\s?(?:mg|ug|µg|ng|mM|uM|µM|nM|mL|µL|uL|h|hr|min|°C|kDa|bp))", re.I)
GENE_CONTEXT = re.compile(r"\b([A-Z][A-Za-z0-9]{1,15}(?:-[A-Za-z0-9]+)?)\b(?=\s+(?:gene|protein|蛋白|基因))")
ALLCAPS = re.compile(r"\b([A-Z][A-Z0-9]{1,15})\b")
TOKEN = r"((?:[A-Za-z][A-Za-z0-9_+\-]*(?:\s+[A-Za-z][A-Za-z0-9_+\-]*){0,3}|[\u4e00-\u9fffA-Za-z0-9_+\-]{1,48}(?:\s+[A-Za-z][A-Za-z0-9_+\-]*)?))"
LEADING = re.compile(r"^(?:(?:因此|所以|然后|随后|之后|并且|同时|入核后|出核后|被激活后|活化后)\s*|(?:the|a|an|this|that|these|those|thus|therefore|then|and|also)\b\s*)", re.I)
TRAILING = re.compile(r"[\s,，;；:：。\.]+$")
IGNORED_ACRONYMS = {"PDF", "SVG", "PNG", "CSV", "JSON", "RGB", "TIFF", "EPS", "SEM", "SD", "CI"}
HEDGE = re.compile(r"\b(?:may|might|could|possibly|likely|predicted|putative|potential(?:ly)?|suggests?|appears?)\b|可能|提示|预测|潜在|似乎", re.I)
NEGATION = re.compile(r"\b(?:not|never|neither)\b|不|未|无", re.I)


def extract_pdf(path):
    try:
        proc = subprocess.run(["pdftotext", "-layout", path, "-"], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        return proc.stdout.decode("utf-8", errors="replace"), None
    except Exception as cli_error:
        for module in ("pypdf", "PyPDF2"):
            try:
                mod = __import__(module)
                reader = mod.PdfReader(path)
                return "\n".join((page.extract_text() or "") for page in reader.pages), None
            except ImportError:
                continue
            except Exception as exc:
                return "", "PDF extraction failed: %s" % exc
        return "", "PDF not extracted: install/use pdftotext or pypdf; CLI error: %s" % cli_error


def read_material(path):
    if path.lower().endswith(".pdf"):
        return extract_pdf(path)
    if not path.lower().endswith((".txt", ".md", ".csv", ".tsv", ".json", ".svg")):
        return "", "automatic text extraction unsupported; use OCR/render inspection for this material"
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(), None
    except OSError as exc:
        return "", str(exc)


def clean_endpoint(value):
    value = LEADING.sub("", (value or "").strip())
    value = TRAILING.sub("", value).strip()
    value = re.sub(r"^(?:by|to|into|through|via)\s+", "", value, flags=re.I)
    value = re.sub(r"\s+(?:may|might|could|possibly|likely|reportedly|putatively)$", "", value, flags=re.I)
    value = re.sub(r"\s*(?:可能|或许|似乎)$", "", value)
    value = re.sub(r"^(?:受体|蛋白|基因|激酶|复合物)\s+", "", value)
    value = re.sub(r"\s+(?:受体|蛋白|基因|激酶|复合物)$", "", value)
    value = re.sub(r"\s+(?:in|on|at|during|after|before)\s+(?:this|that|the|a|an)\b.*$", "", value, flags=re.I)
    acronym = re.match(r"^[\u4e00-\u9fff]{2,12}\s+([A-Za-z][A-Za-z0-9_+\-]*)$", value)
    if acronym:
        value = acronym.group(1)
    return value[:80].strip()


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def target_ranges(text, target_figure):
    if not target_figure:
        return None
    number = re.search(r"(\d+)([A-Za-z]?)", str(target_figure), re.I)
    if not number:
        return None
    normalized = str(int(number.group(1))) + number.group(2).upper()
    pattern = re.compile(r"(?:figure|fig\.?|图)\s*0*" + re.escape(normalized) + r"\b", re.I)
    paragraphs = list(re.finditer(r".*?(?:\n\s*\n|\Z)", text, re.S))
    ranges = [[p.start(), p.end()] for p in paragraphs
              if p.group(0).strip() and pattern.search(p.group(0))]
    return ranges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "case_summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    lex_path = os.path.join(os.path.dirname(__file__), "..", "resources", "bio_lexicon.json")
    with open(lex_path, encoding="utf-8") as f:
        lex = json.load(f)
    aliases = {norm(k): v for k, v in lex.get("aliases", {}).items()}

    documents = []
    for name, key in (("case.json", "case_text"), ("task.md", "task_text")):
        if summary.get(key):
            documents.append({"name": name, "text": summary[key], "ranges": None})
    warnings = []
    scope_ranges = []
    for material in summary.get("materials", []):
        text, warning = read_material(material["path"])
        if warning:
            warnings.append("%s: %s" % (material["name"], warning))
        if text:
            ranges = target_ranges(text, summary.get("target_figure")) if summary.get("target_figure") else None
            if ranges == []:
                warnings.append("%s: no %s caption/reference found; candidates from this document start unselected" %
                                (material["name"], summary.get("target_figure")))
            elif ranges:
                scope_ranges.append({"file": material["name"], "spans": ranges})
            documents.append({"name": material["name"], "text": text, "ranges": ranges})
        if material.get("kind") == "image":
            warnings.append("%s: inspect with OCR/render tool; no biological claim was inferred from pixels" % material["name"])

    candidates = {}
    relations = []
    relation_map = {}
    data_values = []

    def classify(name, window, fallback="unspecified"):
        lower = norm(name)
        for compartment, words in lex.get("compartments", {}).items():
            if lower in [norm(w) for w in words]:
                return "compartment"
        for kind, pattern in lex.get("entity_context", {}).items():
            if kind in ("complex", "biological_process", "cell_type"):
                if re.search(pattern, name, re.I):
                    return kind
            elif re.search(pattern, window or "", re.I) or re.search(pattern, name, re.I):
                return kind
        return fallback

    def add_entity(value, kind, source, confidence, selected=False, window=""):
        original = clean_endpoint(value)
        if not original or len(original) < 2:
            return None
        canonical = aliases.get(norm(original), original)
        key = norm(canonical)
        detail = classify(original, window, kind if kind != "bio_entity" else "unspecified")
        old = candidates.get(key)
        if old:
            old["selected"] = bool(old.get("selected") or selected)
            old["confidence"] = max(old.get("confidence", 0), confidence)
            if old.get("source") != source:
                previous_source = old.get("source")
                sources = old.get("other_sources") or [previous_source]
                if source not in sources:
                    sources.append(source)
                old["other_sources"] = sources
                if (previous_source or {}).get("file") in ("task.md", "case.json") and \
                        source.get("file") not in ("task.md", "case.json"):
                    old["source"] = source
            if detail != "unspecified" and old.get("kind_detail") == "unspecified":
                old["kind_detail"] = detail
            elif detail != "unspecified" and old.get("kind_detail") != detail:
                if {detail, old.get("kind_detail")} == {"gene", "protein"}:
                    old["ambiguous"] = True
            if canonical != original and original not in old.get("aliases", []):
                old.setdefault("aliases", []).append(original)
            if old.get("text") != original:
                old["ambiguous"] = True
                old["case_variants"] = sorted(set(old.get("case_variants", []) + [old["text"], original]))
            return old
        item = {"id": "e%d" % len(candidates), "text": canonical,
                "aliases": [original] if canonical != original else [],
                "kind": "bio_entity", "kind_detail": detail,
                "compartment": None, "compartment_source": None,
                "source": source, "confidence": confidence, "selected": bool(selected)}
        if detail == "compartment":
            for name, words in lex.get("compartments", {}).items():
                if norm(original) in [norm(w) for w in words]:
                    item["compartment"] = name
                    item["compartment_source"] = source
                    break
        candidates[key] = item
        return item

    def add_relation(source_value, target_value, rtype, match, doc, selected):
        source_value, target_value = clean_endpoint(source_value), clean_endpoint(target_value)
        if len(source_value) < 2 or len(target_value) < 2 or norm(source_value) == norm(target_value):
            return
        src = {"file": doc["name"], "span": [match.start(), match.end()]}
        window = doc["text"][max(0, match.start() - 40):match.end() + 40]
        source_entity = add_entity(source_value, "bio_entity", src, 0.6, selected, window)
        target_entity = add_entity(target_value, "bio_entity", src, 0.55, selected, window)
        if not source_entity or not target_entity or source_entity["id"] == target_entity["id"]:
            return
        key = (source_entity["id"], target_entity["id"], rtype)
        old = relation_map.get(key)
        if old:
            old["selected"] = bool(old.get("selected") or selected)
            if old.get("source") != src:
                old.setdefault("other_sources", []).append(src)
                old.setdefault("other_evidence", []).append(match.group(0))
            return
        prefix = doc["text"][max(0, match.start() - 40):match.start()]
        prefix = re.split(r"[\n.!?。]", prefix)[-1]
        strength = "inferred" if HEDGE.search(prefix + match.group(0)) else "reported"
        relation = {"from": source_entity["text"], "from_id": source_entity["id"],
                    "to": target_entity["text"], "to_id": target_entity["id"],
                    "type": rtype, "evidence": match.group(0), "source": src,
                    "confidence": 0.6, "direction": "undirected" if rtype == "binding" else "forward",
                    "evidence_strength": strength, "selected": bool(selected)}
        if target_entity.get("kind_detail") == "compartment" and rtype == "transport":
            relation["destination_compartment"] = target_entity["text"]
        relations.append(relation)
        relation_map[key] = relation

    for doc in documents:
        text = doc["text"]
        ranges = doc.get("ranges")

        def in_scope(match):
            return ranges is None or any(start <= match.start() < end for start, end in ranges)

        for match in UNIT.finditer(text):
            add_entity(match.group(1), "unit_value", {"file": doc["name"], "span": [match.start(), match.end()]}, 0.65)
        for match in GENE_CONTEXT.finditer(text):
            window = text[max(0, match.start() - 20):match.end() + 30]
            add_entity(match.group(1), "bio_entity", {"file": doc["name"], "span": [match.start(1), match.end(1)]},
                       0.7, in_scope(match) and len(text) < 6000, window)
        for match in ALLCAPS.finditer(text):
            if match.group(1) not in IGNORED_ACRONYMS:
                add_entity(match.group(1), "bio_entity", {"file": doc["name"], "span": [match.start(1), match.end(1)]},
                           0.45, in_scope(match) and len(text) < 6000)

        fold_spans = [m.span() for m in
                      re.finditer(r"([A-Za-z][\w.-]{1,30})(?:\s+(?:expression|protein|mRNA|levels?|表达|蛋白))?\s*"
                                  r"(?:上调|增加|升高|下调|降低|upregulated?|increased?|downregulated?|decreased?)\s*"
                                  r"(?:by\s*)?(\d+(?:\.\d+)?)\s*(倍|fold|%)", text, re.I)]

        def in_fold_change(match):
            return any(match.start() < end and match.end() > start
                       for start, end in fold_spans)

        for rtype, verbs in lex["interaction_verbs"].items():
            verb = "(?:" + "|".join("(?:%s)" % v for v in verbs) + ")"
            patterns = [
                (TOKEN + r"\s*" + verb + r"\s*" + TOKEN, False),
                (TOKEN + r"\s*被\s*" + TOKEN + r"\s*" + verb, True),
                (TOKEN + r"\s*(?:is|are|was|were)\s*" + verb + r"\s+by\s+" + TOKEN, True),
            ]
            for pattern, passive in patterns:
                for match in re.finditer(pattern, text, re.I):
                    if in_fold_change(match) or NEGATION.search(match.group(0)):
                        continue  # numeric changes and negated statements are not positive relations
                    left, right = clean_endpoint(match.group(1)), clean_endpoint(match.group(2))
                    if not passive and (re.search(r"\b(?:is|are|was|were)$", left, re.I) or
                                        re.match(r"by\b", right, re.I)):
                        continue
                    source, target = (right, left) if passive else (left, right)
                    if not source or not target or norm(source) == norm(target):
                        continue
                    add_relation(source, target, rtype, match, doc, in_scope(match))

        transport = lex.get("transport_without_object", [])
        destination_words = [("核|nucle", "nucleus"), ("线粒体|mitochondri", "mitochondria"),
                             ("高尔基|golgi", "golgi"), ("内质网|ER\\b|endoplasmic", "er"),
                             ("溶酶体|lysosom", "lysosome"), ("胞质|cytoplas|cytosol", "cytoplasm")]
        transport_spans = []
        for pattern in transport:
            expression = TOKEN + r"\s*(?:(?:被激活后|活化后)\s*)?(?:" + pattern + r")"
            for match in re.finditer(expression, text, re.I):
                if NEGATION.search(match.group(0)):
                    continue
                if any(match.start() < end and match.end() > start for start, end in transport_spans):
                    continue
                transport_spans.append(match.span())
                compartment = "cytoplasm"
                for words, name in destination_words:
                    if re.search(words, match.group(0), re.I):
                        compartment = name
                        break
                add_relation(match.group(1), compartment, "transport", match, doc, in_scope(match))

        for match in re.finditer(
                r"([A-Za-z][\w.-]{1,30})(?:\s+(?:expression|protein|mRNA|levels?|表达|蛋白))?\s*"
                r"(?:上调|增加|升高|下调|降低|upregulated?|increased?|downregulated?|decreased?)\s*"
                r"(?:by\s*)?(\d+(?:\.\d+)?)\s*(倍|fold|%)", text, re.I):
            selected = in_scope(match)
            src = {"file": doc["name"], "span": [match.start(), match.end()]}
            entity = add_entity(match.group(1), "bio_entity", src, 0.55, selected)
            if entity:
                direction = "down" if re.search(r"下调|降低|down|decreas", match.group(0), re.I) else "up"
                data_values.append({"id": "d%d" % len(data_values), "entity_id": entity["id"],
                                    "entity": entity["text"], "value": float(match.group(2)),
                                    "unit": match.group(3), "direction": direction,
                                    "evidence": match.group(0), "source": src, "selected": selected})

    connected = {r[key] for r in relations if r.get("selected") for key in ("from_id", "to_id")}
    connected.update(d["entity_id"] for d in data_values if d.get("selected"))
    for entity in candidates.values():
        if entity["selected"] and entity["id"] not in connected and entity.get("kind") != "unit_value":
            entity["selected"] = False
    entities = list(candidates.values())
    out = {
        "case_id": summary["case_id"], "target_figure": summary.get("target_figure"),
        "title": "", "reviewed": False, "entities": entities, "relations": relations,
        "data_values": data_values, "data_encoding": None, "scope_ranges": scope_ranges,
        "extraction_warnings": warnings, "change_records": [],
        "notes": "Candidates only. Agent must compare with the actual task/source, select only target-scope items, resolve gene/protein ambiguity and compartments, then set reviewed=true. Unknown compartments remain null.",
    }
    path = os.path.join(args.workdir, "entities_relations.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; entities=%d relations=%d values=%d warnings=%d" %
          (path, len(entities), len(relations), len(data_values), len(warnings)))


if __name__ == "__main__":
    main()
