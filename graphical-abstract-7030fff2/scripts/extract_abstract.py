#!/usr/bin/env python3
"""Propose a source-spanned four-part graphical abstract for agent review."""
import argparse
import json
import os
import re
from extract_entities import read_material, target_ranges

ROLES = [
    ("conclusion", re.compile(r"\b(?:conclusion|conclude|demonstrate|suggest|overall|therefore)\b|结论|综上|表明|证明|提示", re.I)),
    ("results", re.compile(r"\b(?:result|found|showed|increased|decreased|improved|reduced|significant|fold|%)\b|结果|显示|发现|提高|降低|增加|减少|显著|倍", re.I)),
    ("methods", re.compile(r"\b(?:methods?|approach|used|using|performed|measured|deposited|imaged|classified|fabricated|trained|filtered|synthesi[sz]ed|treated|assay|analysis|recorded|monitored|compared)\b|方法|采用|使用|测量|记录|监测|合成|处理|实验|分析", re.I)),
    ("problem", re.compile(r"\b(?:aim|objective|question|challenge|problem|hypothes\w*|investigat\w*|purpose)\b|目的|目标|问题|挑战|假设|研究", re.I)),
]
TITLES = {"problem": "Research question", "methods": "Method", "results": "Core evidence", "conclusion": "Conclusion"}


def sentences(text):
    return re.finditer(r'\S.*?(?:[。！？]|[.!?](?=\s|$)|(?=\r?\n[ \t]*\r?\n|\f|\Z)|(?=\r?\n[ \t]*(?:Fig(?:ure)?\.?|图)\s*\d+))', text, re.S | re.I)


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
    warnings, scope_ranges = [], []
    for material in summary.get("materials", []):
        text, warning = read_material(material["path"])
        if warning:
            warnings.append("%s: %s" % (material["name"], warning))
        if not text:
            continue
        ranges = target_ranges(text, summary.get("target_figure")) if summary.get("target_figure") else None
        if ranges == []:
            warnings.append("%s: no %s caption/reference found; candidates start unselected" %
                            (material["name"], summary.get("target_figure")))
        elif ranges:
            scope_ranges.append({"file": material["name"], "spans": ranges})
        documents.append({"name": material["name"], "text": text, "ranges": ranges})

    panels = []
    for role in ("problem", "methods", "results", "conclusion"):
        panels.append({"id": role, "role": role, "title": TITLES[role], "claims": []})
    seen = set()
    primary = [d for d in documents if d['name'] not in ('case.json', 'task.md')]
    for doc in primary or documents:
        for match in sentences(doc['text']):
            text = re.sub(r'\s+', ' ', match.group(0)).strip()
            if len(text) < 5:
                continue
            in_scope = doc['ranges'] is None or any(start <= match.start() and match.end() <= end for start, end in doc['ranges'])
            if not in_scope:
                continue
            for role, pattern in ROLES:
                if not pattern.search(text):
                    continue
                key = (role, text.casefold())
                if key in seen:
                    break
                seen.add(key)
                panel = next(p for p in panels if p["role"] == role)
                panel["claims"].append({"id": "%s-%d" % (role, len(panel["claims"])), "text": text,
                                        "source": {"file": doc["name"], "span": [match.start(), match.end()]},
                                        "selected": bool(in_scope), "confidence": 0.55})
                break
    wording = ' '.join(c['text'] for p in panels for c in p['claims'])
    zh = len(re.findall(r'[一-龥]',wording)) > len(wording)*.15
    task = summary.get('task_text','')
    if re.search('用英文|英文图|in English',task,re.I):zh=False
    elif re.search('中文图|用中文|in Chinese',task,re.I):zh=True
    if zh:
        for p,heading in zip(panels,['研究问题','研究方法','核心结果','结论与边界']):p['title']=heading
    out = {'language':'zh' if zh else 'en',"case_id": summary["case_id"], "target_figure": summary.get("target_figure"),
           "title": "", "reviewed": False, "canvas": {"width": 1280, "height": 720},
           "panels": panels, "scope_ranges": scope_ranges, "extraction_warnings": warnings,
           "change_records": [],
           "notes": "Agent must compare every claim with the actual source, select at most four concise claims per panel, preserve all numbers/units and set reviewed=true. Missing roles remain empty and produce a partial result."}
    path = os.path.join(args.workdir, "abstract_spec.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; claims=%d warnings=%d" %
          (path, sum(len(p["claims"]) for p in panels), len(warnings)))


if __name__ == "__main__":
    main()
