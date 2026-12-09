#!/usr/bin/env python3
"""Read the actual case, constraints and source files; never synthesize data."""
import argparse
import hashlib
import json
import os
import sys


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def prose(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(prose(v) for k, v in value.items()
                         if k not in ("output_contract", "constraints", "input_constraints"))
    if isinstance(value, list):
        return "\n".join(prose(v) for v in value)
    return ""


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
        except (OSError, ValueError) as exc:
            print("warn: case.json parse error: %s" % exc, file=sys.stderr)
    task = read_text(args.task_md)
    root = os.path.dirname(os.path.abspath(args.case_json))
    materials = []
    for current, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(current, name)
            if os.path.abspath(path) in (os.path.abspath(args.case_json), os.path.abspath(args.task_md)):
                continue
            ext = os.path.splitext(name)[1].lower()
            kind = "data" if ext in (".csv", ".tsv", ".json", ".xlsx") else \
                   "document" if ext in (".pdf", ".md", ".txt") else \
                   "image" if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff") else \
                   "vector" if ext in (".svg", ".eps") else "other"
            item = {"path": os.path.abspath(path), "name": os.path.relpath(path, root).replace(os.sep, "/"),
                    "kind": kind}
            try:
                item["bytes"] = os.path.getsize(path)
                with open(path, "rb") as f:
                    item["sha256"] = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                pass
            materials.append(item)
    summary = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "task_text": task,
        "case_text": prose(case),
        "materials": materials,
        "output_contract": case.get("output_contract") or "unknown",
        "constraints": case.get("constraints") or case.get("input_constraints") or "unknown",
        "source_version": case.get("version") or case.get("source_version") or "unspecified",
        "raw_keys": sorted(case.keys()),
        "status": "parsed",
    }
    out = os.path.join(args.workdir, "case_summary.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("wrote %s; materials=%d" % (out, len(materials)))


if __name__ == "__main__":
    main()
