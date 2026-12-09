#!/usr/bin/env python3
"""Rule/lexicon-based entity & relation extraction from text materials.

Reads every material listed in workdir/case_summary.json, extracts candidate
entities (genes/proteins/compounds/units/steps) and relations (activation,
inhibition, containment, sequence, causality), each with a literal source span.

Output: workdir/entities_relations.json
  {entities: [{id, text, kind, source:{file, span}, confidence}],
   relations: [{from, to, type, evidence, source:{file, span}, confidence}]}

Rules only surface candidates with literal evidence; nothing is invented.
Kinds/relations not matched keep the original verb phrase as evidence text.
"""
import argparse, json, os, re, sys

LEX = os.path.join(os.path.dirname(__file__), "..", "resources", "relation_lexicon.json")

ENTITY_PATTERNS = [
    ("gene_protein", re.compile(r"\b([A-Z][A-Za-z0-9]{1,9}(?:-[A-Za-z0-9]+)?)\b(?=\s+(?:gene|protein|蛋白|基因))", re.I)),
    ("unit_value", re.compile(r"(\d+(?:\.\d+)?\s?(?:mg|ug|µg|ng|mM|uM|µM|nM|mL|µL|uL|h|hr|min|°C|kDa|bp))")),
    ("step", re.compile(r"(步骤\s?[0-9一二三四五六七八九十]+|step\s?\d+)", re.I)),
]

V_INH = r"(?:抑制|阻断|敲低|敲除|inhibit(?:ed|s|ion)?|repress(?:ed)?|block(?:ed|s)?|knockdown)"
V_ACT = r"(?:激活|促进|诱导|upregulat\w*|activat\w*|enhanc\w*|induc\w*|promot\w*)"
V_BIND = r"(?:结合|bind(?:s|ing)?|associate[sd]?|interact(?:s|ion)?)"
V_CONT = r"(?:包含|包括|属于|consist(?:s|ed)? of|contain(?:s|ed)?|compris\w+|is part of|belong(?:s)? to)"
RELATION_PATTERNS = [
    # SVO: subject before the verb, object optionally after it (Chinese/English both)
    ("inhibition", [rf"([\w\u4e00-\u9fff]+)\s*{V_INH}\s*([\w\u4e00-\u9fff]+)?"]),
    ("activation", [rf"([\w\u4e00-\u9fff]+)\s*{V_ACT}\s*([\w\u4e00-\u9fff]+)?"]),
    ("binding", [rf"([\w\u4e00-\u9fff]+)\s*{V_BIND}\s*([\w\u4e00-\u9fff]+)?"]),
    ("sequence", [r"(?:然后|随后|之后|next|then|followed by)", r"(步骤\s?\d+)\s*[:：]"]),
    ("containment", [rf"([\w\u4e00-\u9fff]+)\s*{V_CONT}\s*(?:of\s+|的\s*)?([\w\u4e00-\u9fff]+)?"]),
    ("causality", [r"(?:导致|引起|因此|thus|therefore|lead(?:s)? to|result(?:s)? in)"]),
]

def load_lexicon():
    try:
        with open(LEX, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {"extra_entity_words": [], "extra_relation_words": {}}

def extract_text(path):
    if path.lower().endswith(".pdf"):
        return ""  # PDF must be parsed by the harness pdf tool first; do not guess.
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    summary = json.load(open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8"))
    lex = load_lexicon()

    entities, relations, seen = [], [], set()
    for m in summary["materials"]:
        text = extract_text(m["path"])
        if not text:
            continue
        for kind, pat in ENTITY_PATTERNS:
            for mm in pat.finditer(text):
                span = [mm.start(), mm.end()]
                key = (kind, mm.group(1).lower())
                if key in seen:
                    continue
                seen.add(key)
                entities.append({"id": f"e{len(entities)}", "text": mm.group(1), "kind": kind,
                                 "source": {"file": m["name"], "span": span}, "confidence": 0.6})
        # bare ALLCAPS tokens as gene/protein candidates (no explicit word needed)
        for mm in re.finditer(r"\b([A-Z][A-Z0-9]{1,9})\b", text):
            key = ("gene_protein", mm.group(1).lower())
            if key in seen:
                continue
            seen.add(key)
            entities.append({"id": f"e{len(entities)}", "text": mm.group(1), "kind": "gene_protein",
                             "source": {"file": m["name"], "span": [mm.start(), mm.end()]},
                             "confidence": 0.4})
        for rtype, pats in RELATION_PATTERNS:
            for p in pats:
                for mm in re.finditer(p, text, re.I):
                    groups = [g for g in mm.groups() if g] or [mm.group(0)]
                    relations.append({"from": groups[0] if len(groups) > 0 else None,
                                      "to": groups[1] if len(groups) > 1 else None,
                                      "type": rtype, "evidence": mm.group(0),
                                      "source": {"file": m["name"], "span": [mm.start(), mm.end()]},
                                      "confidence": 0.55})

    # post-pass: relation endpoints become entities if unseen (kind=agent)
    def ensure_entity(name, src, conf):
        key = ("agent", name.lower())
        if key in seen or len(name) < 2 or len(name) > 30:
            return
        seen.add(key)
        entities.append({"id": f"e{len(entities)}", "text": name, "kind": "agent",
                         "source": src, "confidence": conf})
    for r in relations:
        for side in ("from", "to"):
            if r.get(side):
                ensure_entity(r[side], r.get("source", {}), r.get("confidence", 0.5) - 0.05)

    out = {"case_id": summary["case_id"], "entities": entities, "relations": relations,
           "notes": "rule-based candidates only; unmatched relation verbs kept as evidence text; no invented entities"}
    p = os.path.join(a.workdir, "entities_relations.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; entities={len(entities)} relations={len(relations)}")

if __name__ == "__main__":
    main()
