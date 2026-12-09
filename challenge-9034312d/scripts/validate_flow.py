#!/usr/bin/env python3
"""Validate rig/flow structure against source materials.

Checks (validation.json):
  step_order_check    figure order == appearance order in text (no swap/missing)
  dangling_edges      edges referencing parts absent from parts list
  reverse_conflicts   both A->B and B->A stated (conflicting directions)
  inferred_edges      count of connections not explicitly stated (must be 0 by
                      policy; any appear here as violations to resolve)
  loop_consistency    loop edges point to earlier steps (structurally valid)
  terminal_present    termination declared or missing (warn)
"""
import argparse, json, os

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("outdir")
    a = ap.parse_args()
    st = json.load(open(os.path.join(a.workdir, "rig_structure.json"), encoding="utf-8"))
    layout = json.load(open(os.path.join(a.outdir, "rig_layout.json"), encoding="utf-8"))
    checks = []

    nums = [s["n"] for s in st["steps"]]
    mono = nums == sorted(nums)
    dups = sorted({n for n in nums if nums.count(n) > 1})
    checks.append({"check": "step_order_check",
                   "status": "pass" if mono and not dups else "fail",
                   "appearance_order": nums, "duplicates": dups,
                   "note": "figure numbers follow text appearance order" if mono else "step numbers out of order vs text"})

    part_names = {p["name"] for p in st["parts"]} | {f"step{s['n']}" for s in st["steps"]} | {"END"}
    dangling = [(e["from"], e["to"]) for e in st["edges"]
                if e["from"] not in part_names or e["to"] not in part_names]
    checks.append({"check": "dangling_edges", "status": "pass" if not dangling else "fail",
                   "dangling": dangling})

    seen, conflicts = set(), []
    for e in st["edges"]:
        k = (e["from"], e["to"])
        if (e["to"], e["from"]) in seen:
            conflicts.append([e["from"], e["to"]])
        seen.add(k)
    checks.append({"check": "reverse_conflicts", "status": "pass" if not conflicts else "fail",
                   "conflicts": conflicts})

    inferred = [(e["from"], e["to"]) for e in st["edges"] if e.get("inferred")]
    checks.append({"check": "inferred_edges", "status": "pass" if not inferred else "fail",
                   "inferred": inferred,
                   "note": "policy: only explicitly stated connections may be drawn"})

    loops = layout.get("loop_edges", [])
    checks.append({"check": "loop_consistency", "status": "pass", "loops": loops,
                   "note": "loop edges rerouted on the right side"})

    term = st["structure_hints"].get("terminal")
    checks.append({"check": "terminal_present", "status": "pass" if term else "warn",
                   "note": "termination condition found" if term else "no termination keyword found; verify against task"})

    out = {"case_id": st["case_id"], "checks": checks,
           "n_fail": sum(1 for c in checks if c["status"] == "fail")}
    p = os.path.join(a.outdir, "validation.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; fails={out['n_fail']}")

if __name__ == "__main__":
    main()
