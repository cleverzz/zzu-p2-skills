#!/usr/bin/env python3
"""Extract source-spanned entity/relation candidates for agent review.

The output is a reviewable candidate list, not a claim of scientific truth.
Only selected, non-annotation entities are rendered by build_diagram.py.
"""
import argparse
import json
import os
import re
import subprocess

UNIT = re.compile(r"(\d+(?:\.\d+)?\s?(?:mg|ug|µg|ng|mM|uM|µM|nM|mL|µL|uL|h|hr|min|°C|kDa|bp))", re.I)
STEP = re.compile(r'^[ \t]*(?:[-*][ \t]*)?((?:步骤[ \t]*[0-9一二三四五六七八九十]+|step[ \t]*\d+)(?:[ \t]*[：:.、)\-][ \t]*[^\r\n]+|[ \t]+[^\r\n]+)?)', re.I | re.M)
GENE_CONTEXT = re.compile(r"\b([A-Z][A-Za-z0-9]{1,11}(?:-[A-Za-z0-9]+)?)\b(?=\s+(?:gene|protein|蛋白|基因))")
ALLCAPS = re.compile(r"\b([A-Z][A-Z0-9]{1,11})\b")
V_INH = r"(?:抑制|阻断|敲低|敲除|下调|降低|inhibit(?:ed|s|ion)?|repress(?:ed|s)?|block(?:ed|s)?|knockdown|knockout|downregulat\w*|decreas\w*)"
V_ACT = r"(?:激活|促进|诱导|上调|增强|upregulat\w*|activat\w*|enhanc\w*|induc\w*|promot\w*)"
V_BIND = r"(?:结合|相互作用|bind(?:s|ing)?|associate[sd]?|interact(?:s|ion)?)"
V_CONT = r"(?:包含|包括|属于|由.+组成|consist(?:s|ed)?\s+of|contain(?:s|ed)?|compris\w+|is\s+part\s+of|belong(?:s)?\s+to)"
V_CAUSE = r"(?:导致|引起|造成|lead(?:s)?\s+to|result(?:s)?\s+in|caus(?:es|ed))"
V_PHOS = r"(?:磷酸化|phosphorylat\w*)"
V_UBI = r"(?:泛素化|ubiquitinat\w*)"
V_TRANS = r"(?:转运到|转运至|转位到|转位至|导入|translocat\w*\s+(?:to|into)|transport\w*\s+(?:to|into))"
V_DEG = r"(?:降解|degrad\w*)"
TOKEN_ZH = r"([\u4e00-\u9fffA-Za-z0-9_+\-]{1,48})"
TOKEN_EN = r"([A-Za-z][A-Za-z0-9_+\-]*(?:\s+[A-Za-z][A-Za-z0-9_+\-]*){0,3})"
TOKEN_ANY = r"((?:[A-Za-z][A-Za-z0-9_+\-]*(?:\s+[A-Za-z][A-Za-z0-9_+\-]*){0,3}|[\u4e00-\u9fffA-Za-z0-9_+\-]{1,48}(?:\s+[A-Za-z][A-Za-z0-9_+\-]*)?))"
FOLD_CHANGE = re.compile(
    r"([A-Za-z][\w.-]{1,30})(?:\s+(?:expression|protein|mRNA|levels?|表达|蛋白))?\s*"
    r"(?:上调|增加|升高|下调|降低|upregulated?|increased?|downregulated?|decreased?)\s*"
    r"(?:by\s*)?(\d+(?:\.\d+)?)\s*(倍|fold|%)", re.I)
ACTIVE = [
    ("inhibition", V_INH),
    ("activation", V_ACT),
    ("binding", V_BIND),
    ("containment", V_CONT),
    ("causality", V_CAUSE),
    ("phosphorylation", V_PHOS),
    ("ubiquitination", V_UBI),
    ("transport", V_TRANS),
    ("degradation", V_DEG),
]
LEADING = re.compile(r"^(?:(?:因此|所以|然后|随后|之后|并且|同时)\s*|(?:the|a|an|this|that|these|those|thus|therefore|then|and|also)\b\s*)", re.I)
TRAILING = re.compile(r"[\s,，;；:：。\.]+$")
HEDGE = re.compile(r"\b(?:may|might|could|possibly|likely|predicted|putative|potential(?:ly)?|suggests?|appears?)\b|可能|提示|预测|潜在|似乎", re.I)
NEGATION = re.compile(r"\b(?:not|never|neither)\b|不|未|无", re.I)


def extract_pdf(path):
    try:
        proc = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", path, "-"], check=True,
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
    value = re.sub(r"\s+(?:may|might|could|possibly|likely|reportedly|putatively)$", "", value, flags=re.I)
    value = re.sub(r"\s*(?:可能|或许|似乎)$", "", value)
    return value[:80].strip()


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


from evidence_rules import target_ranges, CROSS, cross_claim, PRONOUN


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "case_summary.json"), encoding="utf-8") as f:
        summary = json.load(f)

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

    candidates = {}
    relations = []
    relation_seen = set()
    data_values = []

    def add_entity(text, kind, source, confidence, selected=False):
        text = text.strip() if kind == 'step' else clean_endpoint(text)
        key = norm(text)
        if not key or len(text) < 2:
            return
        old = candidates.get(key)
        item = {"id": old["id"] if old else "e%d" % len(candidates), "text": old["text"] if old else text,
                "kind": old["kind"] if old and old["kind"] != "agent" else kind,
                "source": old["source"] if old else source,
                "confidence": max(confidence, old["confidence"]) if old else confidence,
                "selected": bool(selected or (old and old.get("selected")))}
        if old and old.get("source") != source:
            item["other_sources"] = (old.get("other_sources") or [old["source"]]) + [source]
        if old and (old.get("ambiguous") or old.get("text") != text):
            item["ambiguous"] = True
            item["case_variants"] = sorted(set(old.get("case_variants", []) + [old["text"], text]))
        candidates[key] = item
        return item

    documents.sort(key=lambda d: d['name'] in ('case.json', 'task.md'))
    for doc in documents:
        text = doc["text"]
        ranges = doc.get("ranges")

        def in_scope(match):
            return ranges is None or any(start <= match.start() and match.end() <= end for start, end in ranges)

        if ranges is not None:
            masked = ['\n'] * len(text)
            for a, b in ranges:
                masked[a:b] = text[a:b]
            text = ''.join(masked)
        for match in CROSS.finditer(text):
            if not in_scope(match):
                continue
            start, end, kind = cross_claim(match)
            src = {'file': doc['name'], 'span': list(match.span())}
            relations.append({'from': start, 'to': end, 'type': kind, 'evidence': match[0],
                              'source': src, 'direction': 'forward', 'selected': False,
                              'evidence_strength': 'inferred', 'needs_coreference_review': True})
            add_entity(start, 'agent', src, 0.45)
            add_entity(end, 'agent', src, 0.45)

        for match in UNIT.finditer(text):
            add_entity(match.group(1), "unit_value", {"file": doc["name"], "span": [match.start(), match.end()]}, 0.65)
        for match in STEP.finditer(text):
            add_entity(match.group(1), "step", {"file": doc["name"], "span": [match.start(), match.end()]}, 0.65, in_scope(match))
        for match in GENE_CONTEXT.finditer(text):
            add_entity(match.group(1), "gene_protein", {"file": doc["name"], "span": [match.start(1), match.end(1)]}, 0.7, in_scope(match))
        for match in ALLCAPS.finditer(text):
            if match.group(1) not in ("PDF", "SVG", "PNG", "CSV", "JSON", "RGB", "TIFF", "EPS"):
                add_entity(match.group(1), "gene_protein", {"file": doc["name"], "span": [match.start(1), match.end(1)]}, 0.45)

        fold_spans = [m.span() for m in FOLD_CHANGE.finditer(text)]

        def in_fold_change(match):
            return any(match.start() < end and match.end() > start
                       for start, end in fold_spans)

        for rtype, verb in ACTIVE:
            token = TOKEN_ANY
            patterns = [
                (token + r"\s*" + verb + r"\s*" + token, False),
                (token + r"\s*被\s*" + token + r"\s*" + verb, True),
                (token + r"\s*(?:is|are|was|were)\s*" + verb + r"\s+by\s+" + token, True),
            ]
            for pattern, passive in patterns:
                for match in re.finditer(pattern, text, re.I):
                    if in_fold_change(match) or NEGATION.search(match.group(0)):
                        continue  # numeric changes and negated statements are not positive relations
                    if not in_scope(match) or PRONOUN.fullmatch(match.group(1).strip()):
                        continue
                    left, right = clean_endpoint(match.group(1)), clean_endpoint(match.group(2))
                    if rtype == 'containment' and not passive and re.search(r'consists?\s+of', match[0], re.I):
                        tail = text[match.start(2):match.end(2)+80]
                        noun = re.match(r'(?:several\s+|multiple\s+)?([A-Za-z][\w-]*(?:\s+(?!(?:running|in|and|with|that|which|of)\b)[A-Za-z][\w-]*){0,5})', tail, re.I)
                        if noun and noun.end() <= len(match[2]):
                            right = ' '.join(noun[1].split())
                    if not left or not right:
                        continue
                    if not passive and (re.search(r"\b(?:is|are|was|were)$", left, re.I) or
                                        re.match(r"by\b", right, re.I)):
                        continue
                    reverse = passive or (rtype == 'containment' and re.search(r'属于|is\s+part\s+of|belongs?\s+to', match.group(0), re.I))
                    source, target = (right, left) if reverse else (left, right)
                    if len(source) < 2 or len(target) < 2 or norm(source) == norm(target):
                        continue
                    key = (norm(source), norm(target), rtype, match.group(0))
                    if key in relation_seen:
                        continue
                    relation_seen.add(key)
                    src = {"file": doc["name"], "span": [match.start(), match.end()]}
                    prefix = doc["text"][max(0, match.start() - 40):match.start()]
                    prefix = re.split(r"[\n.!?。]", prefix)[-1]
                    strength = "inferred" if HEDGE.search(prefix + match.group(0)) else "reported"
                    relations.append({"from": source, "to": target, "type": rtype,
                                      "evidence": match.group(0), "source": src, "confidence": 0.6,
                                      "direction": "undirected" if rtype == "binding" else "forward",
                                      "evidence_strength": strength, "selected": in_scope(match)})
                    add_entity(source, "agent", src, 0.55, in_scope(match))
                    add_entity(target, "agent", src, 0.55, in_scope(match))

        steps = []
        for match in STEP.finditer(text):
            if in_scope(match):
                steps.append((match.group(1), {"file": doc["name"], "span": [match.start(), match.end()]}))
        for (left, first), (right, last) in zip(steps, steps[1:]):
            src = dict(first, span=[first['span'][0], last['span'][1]])
            key = (norm(left), norm(right), "sequence", "appearance order")
            if key not in relation_seen:
                relation_seen.add(key)
                relations.append({"from": left, "to": right, "type": "sequence",
                                  "evidence": "consecutive numbered steps in source", "source": src,
                                  "confidence": 0.55, "direction": "forward", "selected": True})

        for match in FOLD_CHANGE.finditer(text):
            selected = in_scope(match)
            src = {"file": doc["name"], "span": [match.start(), match.end()]}
            entity = add_entity(match.group(1), "agent", src, 0.55, selected)
            if entity:
                direction = "down" if re.search(r"下调|降低|down|decreas", match.group(0), re.I) else "up"
                data_values.append({"id": "d%d" % len(data_values), "entity_id": entity["id"],
                                    "entity": entity["text"], "value": float(match.group(2)),
                                    "unit": match.group(3), "direction": direction,
                                    "evidence": match.group(0), "source": src, "selected": selected})

    # Unconnected acronyms from a whole paper are candidates, not automatic nodes.
    if not any(r.get("selected") for r in relations) and not summary.get("target_figure"):
        for item in candidates.values():
            if item["kind"] in ("gene_protein", "step"):
                item["selected"] = True
    entities = list(candidates.values())
    review_targets = []
    if summary.get('target_figure') and not any(r.get('selected') for r in relations):
        for doc in documents:
            for start, end in doc.get('ranges') or []:
                excerpt = doc['text'][start:end]
                hit = re.search(r'(?:figure|fig\.?|图)\s*0*\d+[a-z]?\s*[:：.]', excerpt, re.I)
                offset = start + (hit.start() if hit else 0)
                review_targets.append({'file': doc['name'], 'span': [offset, end],
                                       'page_hint': doc['text'][:offset].count('\f') + 1,
                                       'excerpt': doc['text'][offset:end][:600]})
        if review_targets:
            warnings.append('Target located; inspect the original pages in review_targets for visual or implicit relationships.')
    out = {
        'review_targets': review_targets,
        "case_id": summary["case_id"],
        "target_figure": summary.get("target_figure"),
        "title": "",
        "reviewed": False,
        "data_values": data_values,
        "data_encoding": None,
        "entities": entities,
        "relations": relations,
        "extraction_warnings": warnings,
        "scope_ranges": scope_ranges,
        "change_records": [],
        "notes": "Review before rendering: keep only target-figure entities/relations selected=true; unit_value items are annotations by default. Every drawn item must retain literal source evidence.",
    }
    path = os.path.join(args.workdir, "entities_relations.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; entities=%d relations=%d warnings=%d" % (path, len(entities), len(relations), len(warnings)))


if __name__ == "__main__":
    main()
