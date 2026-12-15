#!/usr/bin/env python3
"""Normalize the actual case inputs without inventing scientific content."""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().lstrip("\ufeff")
    except OSError:
        return ""


def docx_text(path):
    """Plain text of a .docx, keeping paragraph breaks (stdlib only)."""
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile) as exc:
        return "", "docx not readable: %s" % exc
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    return re.sub(r"\n{3,}", "\n\n", text).strip(), None


def case_text(value, key=""):
    """Keep prose fields; do not turn contract keys into scientific evidence."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            if k in ("output_contract", "constraints", "input_constraints"):
                continue
            parts.append(case_text(v, k))
        return "\n".join(p for p in parts if p)
    if isinstance(value, list):
        return "\n".join(case_text(v, key) for v in value)
    return ""


def file_entry(root, path):
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".csv", ".tsv", ".xlsx", ".json"):
        kind = "data"
    elif ext in (".pdf", ".md", ".txt", ".docx", ".tex"):
        kind = "document"
    elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        kind = "image"
    elif ext in (".svg", ".eps"):
        kind = "vector"
    elif ext in (".pptx", ".ppt"):
        kind = "deck"
    else:
        kind = "other"
    entry = {"path": os.path.abspath(path), "name": rel, "kind": kind}
    try:
        with open(path, "rb") as f:
            entry["sha256"] = hashlib.sha256(f.read()).hexdigest()
        entry["bytes"] = os.path.getsize(path)
    except OSError:
        pass
    return entry


def first_int(*candidates):
    for value in candidates:
        if isinstance(value, int) and value > 0:
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


def parse_slide_count(case, blob):
    direct = first_int(case.get("slide_count"), case.get("requested_slide_count"),
                       case.get("num_slides"), case.get("slideCount"))
    if direct:
        return direct
    patterns = [
        r"(?:exactly|exact|precisely|共|正好)\s*(\d{1,2})\s*(?:slides?|pages?|页)",
        r"(\d{1,2})\s*[- ]?\s*(?:slide|page)s?\b",
        r"(?:不超过|最多|up to|at most|no more than)\s*(\d{1,2})\s*(?:slides?|页)",
        r"(\d{1,2})\s*页",
        r"slide count\D{0,6}(\d{1,2})",
    ]
    for pattern in patterns:
        m = re.search(pattern, blob, re.I)
        if m:
            return int(m.group(1))
    return None


def parse_duration(case, blob):
    direct = case.get("duration_minutes") or case.get("duration")
    if isinstance(direct, (int, float)):
        return float(direct)
    m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*(?:minutes?|mins?|min\b|分钟)", blob, re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d{1,3})\s*[- ]?minute", blob, re.I)
    return float(m.group(1)) if m else None


def parse_audience(case, blob):
    direct = case.get("audience") or case.get("target_audience")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()
    m = re.search(r"(?:for|面向|听众[:：]?)\s*([A-Za-z\u4e00-\u9fff][^.;\n]{2,60})", blob)
    return m.group(1).strip() if m else "unspecified"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case_json")
    ap.add_argument("task_md")
    ap.add_argument("--workdir", required=True)
    args = ap.parse_args()
    os.makedirs(args.workdir, exist_ok=True)

    case = {}
    if os.path.exists(args.case_json):
        try:
            with open(args.case_json, encoding="utf-8-sig") as f:
                case = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            print("warn: case.json parse error: %s" % exc, file=sys.stderr)
    task = read_text(args.task_md)
    blob = (json.dumps(case, ensure_ascii=False) if case else "") + "\n" + task
    target_matches = re.findall(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", blob, re.I)
    target_figures = []
    for number, suffix in target_matches:
        label = "Figure %d%s" % (int(number), suffix.lower())
        if label not in target_figures:
            target_figures.append(label)
    explicit_target = case.get("figure_id") or case.get("target_figure")
    if isinstance(explicit_target, list):
        target_figures = [str(item) for item in explicit_target]
    elif explicit_target:
        target_figures = [str(explicit_target)]
    target_figure = target_figures[0] if target_figures else None

    deck_kind = any(k in blob.lower() for k in ("slide", "ppt", "presentation", "deck", "幻灯片", "演示"))
    explicit_count = parse_slide_count(case, blob)
    slide_count = explicit_count or (12 if deck_kind else None)
    maximum = re.search(r'(?:不超过|最多|up to|at most|no more than)\s*(\d{1,2})\s*(?:slides?|页)', blob, re.I)
    count_mode = 'maximum' if maximum and int(maximum.group(1)) == explicit_count else ('exact' if explicit_count else 'unspecified')
    duration = parse_duration(case, blob)
    audience = parse_audience(case, blob)

    in_dir = os.path.dirname(os.path.abspath(args.case_json))
    materials = []
    for root, dirs, files in os.walk(in_dir):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            if os.path.abspath(path) in (os.path.abspath(args.case_json), os.path.abspath(args.task_md)):
                continue
            if os.path.isfile(path):
                materials.append(file_entry(in_dir, path))

    decks = [m for m in materials if m["kind"] == "deck"]
    edit_requested = bool(re.search(
        r"\b(?:edit|modify|adapt|adjust|replace|recolor|reverse)\b|编辑|修改|适配|调整|替换|改色|反向",
        blob, re.I)) or case.get("mode") == "edit" or case.get("task_type") == "edit"
    template = None
    starting = None
    for deck in decks:
        low = deck["name"].lower()
        if any(k in low for k in ("template", "模板", "master", "layout", "theme", "target", "目标")):
            template = template or deck
        elif any(k in low for k in ("starting", "source", "original", "existing", "draft", "current", "现有", "原稿")):
            starting = starting or deck
    if template is None and starting is None and len(decks) == 1:
        template = decks[0]
    if starting is None and len(decks) > 1:
        for deck in decks:
            if deck is not template:
                starting = deck
                break

    documents = [m["name"] for m in materials if m["kind"] == "document"]
    summary = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "task_type": "presentation" if deck_kind else (case.get("task_type") or "presentation"),
        "task_text": task,
        "case_text": case_text(case),
        "materials": materials,
        "documents": documents,
        "output_contract": case.get("output_contract") or "unknown",
        "constraints": case.get("constraints") or case.get("input_constraints") or "unknown",
        "source_version": case.get("version") or case.get("source_version") or "unspecified",
        "target_figure": target_figure,
        "target_figures": target_figures,
        "slide_count": slide_count, "count_mode": count_mode,
        "duration_minutes": duration,
        "audience": audience,
        "pptx_materials": [m["name"] for m in decks],
        "template": template["name"] if template else None,
        "starting_deck": starting["name"] if starting else None,
        "edit_requested": edit_requested,
        "mode": "edit" if (starting and edit_requested) else "generate",
        "figure_materials": [m["name"] for m in materials if m["kind"] in ("image", "vector")],
        "raw_keys": sorted(case.keys()),
        "status": "parsed",
    }
    out = os.path.join(args.workdir, "case_summary.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("wrote %s; mode=%s; slides=%s; duration=%s; materials=%d; template=%s" %
          (out, summary["mode"], slide_count, duration, len(materials), summary["template"]))


if __name__ == "__main__":
    main()
