#!/usr/bin/env python3
"""Propose a source-linked presentation spine for mandatory agent review."""
import argparse
import json
import os
import re
from extract_entities import read_material

RULES = [
    ("limitations", re.compile(r"\b(?:limitation|limited|caveat|future work|uncertain)\b|局限|限制|未来工作|不确定", re.I)),
    ("results", re.compile(r"\b(?:result|found|showed|increased|decreased|improved|reduced|significant|fold|%)\b|结果|显示|发现|提高|降低|增加|减少|显著|倍", re.I)),
    ("methods", re.compile(r"\b(?:method|approach|used|using|performed|measured|assay|analysis)\b|方法|采用|使用|测量|实验|分析", re.I)),
    ("problem", re.compile(r"\b(?:aim|objective|question|challenge|problem|investigat\w*|purpose)\b|目的|目标|问题|挑战|研究", re.I)),
    ("conclusion", re.compile(r"\b(?:conclusion|conclude|demonstrate|suggest|overall|therefore)\b|结论|综上|表明|证明|提示", re.I)),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "case_summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    docs = []
    for name, key in (("case.json", "case_text"), ("task.md", "task_text")):
        if summary.get(key):
            docs.append({"name": name, "text": summary[key]})
    warnings = []
    for material in summary.get("materials", []):
        if material["name"].lower().endswith((".pptx", ".png", ".jpg", ".jpeg")):
            continue
        text, warning = read_material(material["path"])
        if warning:
            warnings.append("%s: %s" % (material["name"], warning))
        if text:
            docs.append({"name": material["name"], "text": text})
    groups = {role: [] for _, role in [("problem", "problem"), ("methods", "methods"), ("results", "results"), ("conclusion", "conclusion"), ("limitations", "limitations")]}
    for doc in docs:
        for match in re.finditer(r".*?(?:[.!?。！？](?:\s|$)|\n+|$)", doc["text"], re.S):
            text = re.sub(r"\s+", " ", match.group(0)).strip()
            if len(text) < 12:
                continue
            for role, pattern in RULES:
                if pattern.search(text):
                    groups[role].append({"text": text, "source": {"file": doc["name"], "span": [match.start(), match.end()]}})
                    break
    slides = [{"slide_id": "s1", "role": "title", "title": summary["case_id"], "bullets": [],
               "notes": "", "evidence": [{"file": "case.json", "span": [0, 0]}], "evidence_label": "case.json"}]
    for role in ("problem", "methods", "results", "conclusion", "limitations"):
        items = groups[role][:4]
        if not items:
            continue
        slides.append({"slide_id": "s%d" % (len(slides) + 1), "role": role, "title": role.replace("_", " ").title(),
                       "bullets": [i["text"] for i in items], "notes": "", "evidence": [i["source"] for i in items],
                       "evidence_label": "; ".join("%s#%s" % (i["source"]["file"], i["source"]["span"]) for i in items)})
    out = {"case_id": summary["case_id"], "reviewed": False, "audience": summary.get("audience"),
           "duration_minutes": summary.get("duration_minutes"), "requested_slide_count": summary.get("slide_count"),
           "template": (summary.get("pptx_materials") or [None])[0], "slides": slides,
           "available_images": [m["name"] for m in summary.get("materials", []) if m.get("kind") == "image"],
           "extraction_warnings": warnings, "change_records": [],
           "notes": "Agent must rewrite one claim per slide, verify every number/figure, satisfy exact slide count, add non-duplicative notes and set reviewed=true. Missing evidence remains unresolved."}
    path = os.path.join(args.workdir, "deck_spec.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; slides=%d warnings=%d" % (path, len(slides), len(warnings)))


if __name__ == "__main__":
    main()
