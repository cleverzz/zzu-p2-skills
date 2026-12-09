#!/usr/bin/env python3
"""Biology-aware entity & interaction extraction.

Adds to the generic pipeline:
  - bio interaction verbs (phosphorylation, ubiquitination, recruitment, transport)
  - gene/protein disambiguation (italic gene vs roman protein via context words)
  - alias normalization table (resources/bio_lexicon.json)
  - evidence strength default 'reported'; quantified evidence captured if present
Output: workdir/entities_relations.json (same schema as generic, plus fields
entity.kind_detail, aliases, edge.modification, edge.direction, edge.evidence_strength)
"""
import argparse, json, os, re, sys

LEX = os.path.join(os.path.dirname(__file__), "..", "resources", "bio_lexicon.json")

GENE_CTX = re.compile(r"(基因|gene|mRNA|转录|transcript|knockout|knockdown|敲除|敲低|过表达|overexpression)", re.I)
PROT_CTX = re.compile(r"(蛋白|protein|磷酸化|泛素化|激酶|kinase|antibody|抗体|表达|expression)", re.I)

def load_lex():
    with open(LEX, encoding="utf-8") as f:
        return json.load(f)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--materials", default="/input")
    a = ap.parse_args()
    lex = load_lex()
    summary = json.load(open(os.path.join(a.workdir, "case_summary.json"), encoding="utf-8"))

    verbs = lex["interaction_verbs"]           # {type: [verbs]}
    alias = {k.lower(): v for k, v in lex.get("aliases", {}).items()}

    # build per-type regexes: subject + verb + object
    patterns = []
    for rtype, vlist in verbs.items():
        vpat = "|".join(re.escape(v) for v in sorted(vlist, key=len, reverse=True))
        patterns.append((rtype, re.compile(rf"([A-Za-z][\w.-]{{1,19}}|[\u4e00-\u9fff]{{2,12}})\s*(?:被|is|was|by)?\s*(?:{vpat})\s*(?:of\s+|了\s+|至\s+|到\s+)?([A-Za-z][\w.-]{{1,19}}|[\u4e00-\u9fff]{{2,12}})?", re.I)))

    entities, relations, seen = [], [], set()
    def ensure(name, src, conf, detail=None):
        key = name.lower()
        if key in seen or not name or len(name) < 2:
            return
        seen.add(key)
        canon = alias.get(key, name)
        entities.append({"id": f"e{len(entities)}", "text": canon,
                         "aliases": [] if canon == name else [name],
                         "kind": "bio_entity", "kind_detail": detail or "unspecified",
                         "source": src, "confidence": conf})

    for m in summary["materials"]:
        try:
            text = open(m["path"], encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if not text or m["path"].lower().endswith(".pdf"):
            continue
        for rtype, pat in patterns:
            for mm in pat.finditer(text):
                subj, obj = mm.group(1), mm.group(2)
                span = [mm.start(), mm.end()]
                src = {"file": m["name"], "span": span}
                # gene vs protein from surrounding context
                window = text[max(0, mm.start()-30):mm.end()+30]
                detail = "protein" if PROT_CTX.search(window) else "gene" if GENE_CTX.search(window) else "unspecified"
                ensure(subj, src, 0.55, detail)
                if obj:
                    ensure(obj, src, 0.5)
                relations.append({"from": alias.get((subj or "").lower(), subj), "to": alias.get((obj or "").lower(), obj) if obj else None,
                                  "type": rtype, "evidence": mm.group(0),
                                  "direction": "forward" if obj else "unknown",
                                  "evidence_strength": "reported",
                                  "source": src, "confidence": 0.55})
        # quantified evidence: "p-AKT 上调 2.3 倍" style
        for mm in re.finditer(r"([A-Za-z][\w.-]{1,19})\s*(?:上调|增加|升高|upregulated?|increased?)\s*(\d+(?:\.\d+)?)\s*倍", text, re.I):
            ensure(mm.group(1), {"file": m["name"], "span": [mm.start(), mm.end()]}, 0.5, "protein")
            relations.append({"from": None, "to": alias.get(mm.group(1).lower(), mm.group(1)),
                              "type": "quantified_change", "evidence": mm.group(0),
                              "value": float(mm.group(2)), "direction": "up",
                              "evidence_strength": "quantified",
                              "source": {"file": m["name"], "span": [mm.start(), mm.end()]}, "confidence": 0.5})

    out = {"case_id": summary["case_id"], "entities": entities, "relations": relations,
           "notes": "verbs mapped per bio_lexicon; unmatched modifications keep original text as evidence"}
    p = os.path.join(a.workdir, "entities_relations.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; entities={len(entities)} relations={len(relations)}")

if __name__ == "__main__":
    main()
