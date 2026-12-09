#!/usr/bin/env python3
"""Write provenance.json + result.json into outdir, honoring output_contract."""
import argparse, datetime, json, os

def load(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("outdir")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    summary = load(os.path.join(a.workdir, "case_summary.json")) or {}
    spec = load(os.path.join(a.outdir, "chart_spec.json")) or {}
    mapping = load(os.path.join(a.outdir, "mapping.json")) or {}
    validation = load(os.path.join(a.outdir, "validation.json")) or {}

    provenance = {
        "case_id": summary.get("case_id", "unknown"),
        "generated_at": datetime.datetime.utcnow().isoformat() + "Z",
        "data_file": mapping.get("data_file"),
        "spec_revision": spec.get("revision"),
        "elements_mapped": len(mapping.get("elements", [])),
        "renderer": "matplotlib",
        "sources": [m.get("name") for m in summary.get("materials", [])],
    }
    with open(os.path.join(a.outdir, "provenance.json"), "w", encoding="utf-8") as f:
        json.dump(provenance, f, ensure_ascii=False, indent=2)

    fails = validation.get("n_fail", 0)
    result = {
        "case_id": summary.get("case_id", "unknown"),
        "status": "complete" if fails == 0 else "complete_with_warnings",
        "deliverables": {
            "editable_source": "chart.svg" if os.path.exists(os.path.join(a.outdir, "chart.svg")) else None,
            "chart_spec": "chart_spec.json",
            "exports": [f for f in ("chart.svg", "chart.png") if os.path.exists(os.path.join(a.outdir, f))],
            "mapping": "mapping.json",
            "validation": "validation.json",
            "provenance": "provenance.json",
        },
        "sources": provenance["sources"],
        "uncertainty": [c for c in validation.get("checks", []) if c.get("status") in ("warn", "fail")],
        "change_records": [{"revision": spec.get("revision"), "note": "initial render"}],
        "assumptions": ["chart_type inferred by rule" if spec.get("inferred") else None],
    }
    result["assumptions"] = [x for x in result["assumptions"] if x]
    contract = summary.get("output_contract")
    if isinstance(contract, dict):
        for k in contract:
            result.setdefault(k, None)
    elif isinstance(contract, list):
        for k in contract:
            result.setdefault(k, None)
    with open(os.path.join(a.outdir, "result.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"wrote result.json status={result['status']}")

if __name__ == "__main__":
    main()
