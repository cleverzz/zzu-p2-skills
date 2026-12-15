#!/usr/bin/env python3
"""Extract source-spanned entity/relation candidates for agent review.

The output is a reviewable candidate list, not a claim of scientific truth.
Only selected, non-annotation entities are rendered by build_diagram.py.
"""
import argparse
import html
import json
import os
import re
import subprocess
import zipfile

UNIT = re.compile(r"(\d+(?:\.\d+)?\s?(?:mg|ug|µg|ng|mM|uM|µM|nM|mL|µL|uL|h|hr|min|°C|kDa|bp))", re.I)
STEP = re.compile(r"(步骤\s?[0-9一二三四五六七八九十]+|step\s?\d+)", re.I)
GENE_CONTEXT = re.compile(r"\b([A-Z][A-Za-z0-9]{1,11}(?:-[A-Za-z0-9]+)?)\b(?=\s+(?:gene|protein|蛋白|基因))")
ALLCAPS = re.compile(r"\b([A-Z][A-Z0-9]{1,11})\b")
V_INH = r"(?:抑制|阻断|敲低|敲除|inhibit(?:ed|s|ion)?|repress(?:ed|s)?|block(?:ed|s)?|knockdown|knockout)"
V_ACT = r"(?:激活|促进|诱导|上调|upregulat\w*|activat\w*|enhanc\w*|induc\w*|promot\w*)"
V_BIND = r"(?:结合|相互作用|bind(?:s|ing)?|associate[sd]?|interact(?:s|ion)?)"
V_CONT = r"(?:包含|包括|属于|由.+组成|consist(?:s|ed)?\s+of|contain(?:s|ed)?|compris\w+|is\s+part\s+of|belong(?:s)?\s+to)"
V_CAUSE = r"(?:导致|引起|造成|lead(?:s)?\s+to|result(?:s)?\s+in|caus(?:es|ed))"
TOKEN_ZH = r"([\u4e00-\u9fffA-Za-z0-9_+\-]{1,48})"
TOKEN_EN = r"([A-Za-z][A-Za-z0-9_+\-]*(?:\s+[A-Za-z][A-Za-z0-9_+\-]*){0,3})"
TOKEN_ANY = r"((?:[A-Za-z][A-Za-z0-9_+\-]*(?:\s+[A-Za-z0-9_+\-]+){0,3}|[\u4e00-\u9fffA-Za-z0-9_+\-]{1,48}))"
ACTIVE = [
    ("inhibition", V_INH),
    ("activation", V_ACT),
    ("binding", V_BIND),
    ("containment", V_CONT),
    ("causality", V_CAUSE),
]
LEADING = re.compile(r"^(?:(?:因此|所以|然后|随后|之后|并且|同时)\s*|(?:the|a|an|this|that|these|those|thus|therefore|then|and|also)\b\s*)", re.I)
TRAILING = re.compile(r"[\s,，;；:：。\.]+$")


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


def extract_docx(path):
    """Extract paragraph text from a DOCX without requiring python-docx."""
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        return "", "DOCX extraction failed: %s" % exc
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return html.unescape(re.sub(r"\n{3,}", "\n\n", text)).strip(), None


def read_material(path):
    if path.lower().endswith(".pdf"):
        return extract_pdf(path)
    if path.lower().endswith(".docx"):
        return extract_docx(path)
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
    return value[:80].strip()


def norm(value):
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def target_ranges(text, target_figure):
    """Return original-text spans for captions and paragraphs referencing the target."""
    if not target_figure:
        return None
    number = re.search(r"(\d+)([A-Za-z]?)", str(target_figure), re.I)
    if not number:
        return None
    normalized = str(int(number.group(1))) + number.group(2)
    pattern = re.compile(r"(?:figure|fig\.?|图)\s*0*" + re.escape(normalized) + r"\b", re.I)
    paragraphs = list(re.finditer(r".*?(?:\n\s*\n|\Z)", text, re.S))
    selected = set()
    for index, paragraph in enumerate(paragraphs):
        if pattern.search(paragraph.group(0)):
            selected.add(index)
    ranges = [[paragraphs[i].start(), paragraphs[i].end()] for i in sorted(selected)
              if 0 <= i < len(paragraphs) and paragraphs[i].group(0).strip()]
    return ranges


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
    for material in summary.get("materials", []):
        text, warning = read_material(material["path"])
        if warning:
            warnings.append("%s: %s" % (material["name"], warning))
        if text:
            ranges = target_ranges(text, summary.get("target_figure")) if summary.get("target_figure") else None
            if ranges == []:
                warnings.append("%s: no %s caption/reference found; candidates from this document start unselected" %
                                (material["name"], summary.get("target_figure")))
            documents.append({"name": material["name"], "text": text, "ranges": ranges})

    candidates = {}
    relations = []
    relation_seen = set()

    def add_entity(text, kind, source, confidence, selected=False):
        text = clean_endpoint(text)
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
        candidates[key] = item

    for doc in documents:
        text = doc["text"]
        ranges = doc.get("ranges")

        def in_scope(match):
            return ranges is None or any(start <= match.start() < end for start, end in ranges)

        for match in UNIT.finditer(text):
            add_entity(match.group(1), "unit_value", {"file": doc["name"], "span": [match.start(), match.end()]}, 0.65)
        for match in STEP.finditer(text):
            add_entity(match.group(1), "step", {"file": doc["name"], "span": [match.start(), match.end()]}, 0.65, in_scope(match))
        for match in GENE_CONTEXT.finditer(text):
            add_entity(match.group(1), "gene_protein", {"file": doc["name"], "span": [match.start(1), match.end(1)]}, 0.7, in_scope(match))
        for match in ALLCAPS.finditer(text):
            if match.group(1) not in ("PDF", "SVG", "PNG", "CSV", "JSON", "RGB", "TIFF", "EPS"):
                add_entity(match.group(1), "gene_protein", {"file": doc["name"], "span": [match.start(1), match.end(1)]}, 0.45)

        for rtype, verb in ACTIVE:
            token = TOKEN_ANY
            patterns = [
                (token + r"\s*" + verb + r"\s*" + token, False),
                (token + r"\s*被\s*" + token + r"\s*" + verb, True),
                (token + r"\s*(?:is|are|was|were)\s*" + verb + r"\s+by\s+" + token, True),
            ]
            for pattern, passive in patterns:
                for match in re.finditer(pattern, text, re.I):
                    left, right = clean_endpoint(match.group(1)), clean_endpoint(match.group(2))
                    if not passive and (re.search(r"\b(?:is|are|was|were)$", left, re.I) or
                                        re.match(r"by\b", right, re.I)):
                        continue
                    source, target = (right, left) if passive else (left, right)
                    if not source or not target or norm(source) == norm(target):
                        continue
                    key = (norm(source), norm(target), rtype, match.group(0))
                    if key in relation_seen:
                        continue
                    relation_seen.add(key)
                    src = {"file": doc["name"], "span": [match.start(), match.end()]}
                    relations.append({"from": source, "to": target, "type": rtype,
                                      "evidence": match.group(0), "source": src, "confidence": 0.6,
                                      "direction": "forward", "selected": in_scope(match)})
                    add_entity(source, "agent", src, 0.55, in_scope(match))
                    add_entity(target, "agent", src, 0.55, in_scope(match))

        steps = []
        for match in STEP.finditer(text):
            if in_scope(match):
                steps.append((match.group(1), {"file": doc["name"], "span": [match.start(), match.end()]}))
        for (left, src), (right, _) in zip(steps, steps[1:]):
            key = (norm(left), norm(right), "sequence", "appearance order")
            if key not in relation_seen:
                relation_seen.add(key)
                relations.append({"from": left, "to": right, "type": "sequence",
                                  "evidence": "consecutive numbered steps in source", "source": src,
                                  "confidence": 0.55, "direction": "forward", "selected": True})

    # Unconnected acronyms from a whole paper are candidates, not automatic nodes.
    if not any(r.get("selected") for r in relations) and not summary.get("target_figure"):
        for item in candidates.values():
            if item["kind"] in ("gene_protein", "step"):
                item["selected"] = True
    entities = list(candidates.values())
    out = {
        "case_id": summary["case_id"],
        "target_figure": summary.get("target_figure"),
        "title": "",
        "entities": entities,
        "relations": relations,
        "extraction_warnings": warnings,
        "change_records": [],
        "notes": "Review before rendering: keep only target-figure entities/relations selected=true; unit_value items are annotations by default. Every drawn item must retain literal source evidence.",
    }
    path = os.path.join(args.workdir, "entities_relations.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; entities=%d relations=%d warnings=%d" % (path, len(entities), len(relations), len(warnings)))


if __name__ == "__main__":
    main()
