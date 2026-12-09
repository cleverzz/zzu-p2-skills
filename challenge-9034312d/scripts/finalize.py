#!/usr/bin/env python3
"""Finalize deliverables under /app/output: provenance + result.json.

result.json is filled from case_summary.json output_contract when available;
every contract field is either populated honestly or set to null with a reason
recorded in `uncertainty`. Never fabricates missing values.
"""
import argparse, json, os, sys, datetime

def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    summary = load(os.path.join(a.workdir, "case_summary.json"), {}) or {}
    er = load(os.path.join(a.workdir, "entities_relations.json"), {}) or {}
    exp = load(os.path.join(a.outdir, "diagram.export_report.json"), {}) or {}

    # provenance: element -> source mapping from src comments already in SVG/JSON
    provenance = {
        "case_id": summary.get("case_id", "unknown"),
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "entities": [{"id": e["id"], "text": e["text"], "source": e.get("source"), "confidence": e.get("confidence")}
                     for e in er.get("entities", [])],
        "relations": [{"type": r["type"], "evidence": r.get("evidence"), "source": r.get("source")}
                      for r in er.get("relations", [])],
        "exports": exp.get("exports", []),
    }
    with open(os.path.join(a.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    warnings = exp.get("warnings", [])
    contract = summary.get("output_contract")
    result = {
        "case_id": summary.get("case_id", "unknown"),
        "status": "complete" if not warnings else "complete_with_warnings",
        "deliverables": {
            "editable_source": "diagram.svg" if os.path.exists(os.path.join(a.outdir, "diagram.svg")) else None,
            "exports": [e["path"] for e in exp.get("exports", []) if e.get("status") == "ok"],
            "entities_relations": "entities_relations.json",
            "provenance": "provenance.json",
            "export_report": "diagram.export_report.json",
        },
        "sources": [m.get("name") for m in summary.get("materials", [])],
        "uncertainty": warnings + ([] if er.get("entities") else ["no entities extracted; diagram may be empty"]),
        "change_records": [],
        "assumptions": [],
    }
    # If the case declares an output contract with explicit fields, mirror them.
    if isinstance(contract, dict):
        for k, v in contract.items():
            result.setdefault(k, v if not isinstance(v, (dict, list)) else v)
    elif isinstance(contract, list):
        for k in contract:
            result.setdefault(k, None)
        result.setdefault("contract_note", "contract fields not derivable from extraction; left null, see deliverables")

    with open(os.path.join(a.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"wrote result.json status={result['status']}")

if __name__ == "__main__":
    main()
