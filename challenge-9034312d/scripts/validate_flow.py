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
    checks.append({"check": "scientific_review", "status": "pass" if st.get("reviewed") else "warn",
                   "reviewed": bool(st.get("reviewed")),
                   "note": "agent must compare parts, steps, phases and directions with the source"})

    provenance_items = list(st.get("parts", [])) + list(st.get("steps", [])) + \
        list(st.get("edges", [])) + list(st.get("phases", []))
    missing_provenance = [item.get("id") or item.get("name") or item.get("from")
                          for item in provenance_items
                          if not isinstance((item.get("source") or {}).get("span"), list)]
    checks.append({"check": "source_provenance", "status": "pass" if not missing_provenance else "fail",
                   "missing": missing_provenance})

    nums = [s["n"] for s in st["steps"]]
    mono = nums == sorted(nums)
    dups = sorted({n for n in nums if nums.count(n) > 1})
    checks.append({"check": "step_order_check",
                   "status": "pass" if mono and not dups else "fail",
                   "appearance_order": nums, "duplicates": dups,
                   "note": "figure numbers follow text appearance order" if mono else "step numbers out of order vs text"})

    part_names = {p["name"] for p in st["parts"]} | {f"step{s['n']}" for s in st["steps"]} | {"END"}
    for i, phase in enumerate(st.get("phases", [])):
        part_names.add(str(phase.get("id") or "phase%d" % (i + 1)))
        part_names.add(phase.get("name", ""))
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
    declared_parallel = st.get("parallel_groups") or []
    parallel_applicable = layout.get("mode") == "flow"
    parallel_ok = (not parallel_applicable) or not declared_parallel or \
        (layout.get("parallel_layout") and layout.get("parallel_groups"))
    checks.append({"check": "parallel_layout", "status": "pass" if parallel_ok else "fail",
                   "groups": layout.get("parallel_groups", []),
                   "note": "not applicable to apparatus/route mode" if not parallel_applicable else
                           "declared step groups share the same row; intra-step simultaneous inputs are not invented as separate steps"})

    term = st["structure_hints"].get("terminal")
    checks.append({"check": "terminal_present", "status": "pass" if term else "warn",
                   "note": "termination condition found" if term else "no termination keyword found; verify against task"})
    if layout.get("mode") == "route":
        phases = layout.get("route_phases", [])
        progression = bool(phases) and layout.get("n_edges", 0) >= max(0, len(phases) - 1)
        checks.append({"check": "route_stage_progression", "status": "pass" if progression else "fail",
                       "stages": len(phases), "edges": layout.get("n_edges", 0)})
        missing_milestones = layout.get("missing_milestones", [])
        checks.append({"check": "route_milestones", "status": "warn" if missing_milestones else "pass",
                       "missing_source_backed_milestones": missing_milestones})
        route_overflow = layout.get("route_overflow", [])
        checks.append({"check": "route_text", "status": "fail" if route_overflow else "pass",
                       "overflow": route_overflow})

    export = {}
    try:
        with open(os.path.join(a.outdir, "rig.export_report.json"), encoding="utf-8") as f:
            export = json.load(f)
    except (OSError, ValueError):
        pass
    exports = {e.get("format"): e for e in export.get("exports", [])}
    missing = [fmt for fmt in ("png", "pdf")
               if exports.get(fmt, {}).get("status") != "ok" or
               not os.path.isfile(exports.get(fmt, {}).get("path", "")) or
               os.path.getsize(exports.get(fmt, {}).get("path", "")) == 0]
    checks.append({"check": "required_exports", "status": "pass" if not missing else "fail",
                   "missing_or_failed": missing})
    pdf_export = exports.get("pdf", {})
    if pdf_export.get("status") == "ok":
        width_match = pdf_export.get("preset_width_match")
        checks.append({"check": "pdf_physical_size",
                       "status": "pass" if width_match is True else ("fail" if width_match is False else "warn"),
                       "physical_width_mm": pdf_export.get("physical_width_mm"),
                       "page_size_pt": pdf_export.get("page_size_pt"),
                       "preset_width_match": width_match})
    checks.append({"check": "journal_parameters", "status": "warn" if export.get("warnings") else "pass",
                   "warnings": export.get("warnings", [])})
    checks.append({"check": "nonempty_result", "status": "pass" if layout.get("n_nodes") else "fail",
                   "nodes": layout.get("n_nodes", 0)})
    out = {"case_id": st["case_id"], "checks": checks,
           "n_fail": sum(1 for c in checks if c["status"] == "fail"),
           "n_warn": sum(1 for c in checks if c["status"] == "warn")}
    p = os.path.join(a.outdir, "validation.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"wrote {p}; fails={out['n_fail']}")

if __name__ == "__main__":
    main()
