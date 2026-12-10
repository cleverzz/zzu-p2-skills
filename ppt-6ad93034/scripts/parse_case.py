#!/usr/bin/env python3
"""Normalize the actual case inputs without inventing scientific content."""
import argparse
import hashlib
import json
import os
import re
import sys


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def case_text(value, key=""):
    """Keep prose fields; do not turn contract keys into biological evidence."""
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
    elif ext in (".pdf", ".md", ".txt"):
        kind = "document"
    elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        kind = "image"
    elif ext in (".svg", ".eps"):
        kind = "vector"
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
            with open(args.case_json, encoding="utf-8") as f:
                case = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            print("warn: case.json parse error: %s" % exc, file=sys.stderr)
    task = read_text(args.task_md)
    blob = json.dumps(case, ensure_ascii=False) + "\n" + task
    lowered = blob.lower()
    scores = {
        "mechanism": sum(k in lowered for k in ("机制", "通路", "pathway", "mechanism", "signaling", "调控")),
        "flow": sum(k in lowered for k in ("流程", "步骤", "flow", "workflow", "protocol", "pipeline")),
        "structure": sum(k in lowered for k in ("结构", "示意", "structure", "schematic", "composition")),
        "chart_edit": sum(k in lowered for k in ("图表", "chart", "plot", "曲线", "数据图")),
    }
    task_type = case.get("task_type") or max(scores, key=scores.get)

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

    target_match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+[A-Za-z]?)", blob, re.I)
    slide_match = re.search(r"(\d+)\s*(?:slides?|页)(?:\b|)", blob, re.I)
    duration_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|分钟)", blob, re.I)
    summary = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "task_type": task_type,
        "target_figure": case.get("figure_id") or case.get("target_figure") or (target_match.group(0) if target_match else None),
        "task_text": task,
        "case_text": case_text(case),
        "materials": materials,
        "output_contract": case.get("output_contract") or "unknown",
        "constraints": case.get("constraints") or case.get("input_constraints") or "unknown",
        "source_version": case.get("version") or case.get("source_version") or "unspecified",
        "slide_count": case.get("slide_count") or (int(slide_match.group(1)) if slide_match else None),
        "duration_minutes": case.get("duration_minutes") or (float(duration_match.group(1)) if duration_match else None),
        "audience": case.get("audience") or case.get("target_audience") or "unspecified",
        "pptx_materials": [m["name"] for m in materials if m["name"].lower().endswith(".pptx")],
        "raw_keys": sorted(case.keys()),
        "status": "parsed",
    }
    out = os.path.join(args.workdir, "case_summary.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("wrote %s; task_type=%s; materials=%d" % (out, task_type, len(materials)))


if __name__ == "__main__":
    main()
