#!/usr/bin/env python3
"""Parse /input/case.json + task.md into a normalized work order under workdir.

Outputs workdir/case_summary.json with:
  case_id, task_type guess, materials (paths + kind), output_contract, constraints
Never invents content: every field is copied from inputs or explicitly marked "unknown".
"""
import argparse, json, os, re, sys

TASK_TYPE_PATTERNS = [
    ("mechanism", ["机制", "通路", "pathway", "mechanism", "signaling", "调控"]),
    ("flow", ["流程", "步骤", "flow", "workflow", "protocol", "pipeline"]),
    ("structure", ["结构", "示意", "structure", "schematic", "composition"]),
    ("chart_edit", ["图表", "chart", "plot", "曲线", "数据图"]),
]

def read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""

def guess_task_type(text):
    t = text.lower()
    best, score = "structure", 0
    for name, keys in TASK_TYPE_PATTERNS:
        s = sum(1 for k in keys if k in t)
        if s > score:
            best, score = name, s
    return best

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case_json"); ap.add_argument("task_md")
    ap.add_argument("--workdir", required=True)
    a = ap.parse_args()
    os.makedirs(a.workdir, exist_ok=True)

    case = {}
    if os.path.exists(a.case_json):
        try:
            case = json.load(open(a.case_json, encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"warn: case.json parse error: {e}", file=sys.stderr)

    md = read_text(a.task_md)
    blob = json.dumps(case, ensure_ascii=False) + "\n" + md

    materials = []
    in_dir = os.path.dirname(os.path.abspath(a.case_json))
    for name in os.listdir(in_dir):
        p = os.path.join(in_dir, name)
        if not os.path.isfile(p) or name in ("case.json", "task.md"):
            continue
        kind = "data" if re.search(r"\.(csv|tsv|xlsx|json)$", name, re.I) else \
               "document" if re.search(r"\.(pdf|md|txt)$", name, re.I) else "other"
        materials.append({"path": p, "name": name, "kind": kind})

    summary = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "task_type": case.get("task_type") or guess_task_type(blob),
        "materials": materials,
        "output_contract": case.get("output_contract") or "unknown",
        "constraints": case.get("constraints") or case.get("input_constraints") or "unknown",
        "raw_keys": sorted(case.keys()),
        "status": "parsed",
    }
    out = os.path.join(a.workdir, "case_summary.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"wrote {out}; task_type={summary['task_type']}; materials={len(materials)}")

if __name__ == "__main__":
    main()
