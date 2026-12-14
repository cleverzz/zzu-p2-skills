#!/usr/bin/env python3
"""Check graphical-abstract science coverage, layout, sources and real exports."""
import argparse
import hashlib
import json
import os
import re

from extract_entities import read_material


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def normalized(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def claim_anchor_check(spec, summary):
    documents = {}
    for material in summary.get("materials") or []:
        path = material.get("path") or ""
        text, warning = read_material(path)
        actual_hash = None
        try:
            with open(path, "rb") as handle:
                actual_hash = hashlib.sha256(handle.read()).hexdigest()
        except OSError:
            pass
        documents[material.get("name")] = {"text": text, "warning": warning,
                                           "expected": material.get("sha256"), "actual": actual_hash}
    documents["task.md"] = {"text": summary.get("task_text") or ""}
    documents["case.json"] = {"text": summary.get("case_text") or ""}
    errors, hash_errors, approximate = [], [], []
    exact, checked = 0, 0
    stop = {"the", "and", "for", "with", "from", "that", "this", "these", "those", "are", "was", "were",
            "does", "did", "is", "as", "into", "onto", "than", "then", "their", "its", "his", "her", "our", "your",
            "overall", " findings", "show", "showed", "suggest", "suggests", "candidate", "further",
            "evaluation", "research", "study", "using", "used", "use", "after", "before", "relative",
            "control", "untreated", "treatment", "treat", "treated", "measure", "measured", "outcome",
            "结果", "方法", "研究", "处理", "对照", "结论", "候选", "进一步", "评估", "相对", "测量"}
    for panel in spec.get("panels", []):
        for claim in panel.get("claims", []):
            if not claim.get("selected"):
                continue
            checked += 1
            source = claim.get("source") or {}
            name, span = source.get("file"), source.get("span")
            document = documents.get(name)
            if document is None:
                errors.append({"claim": claim.get("id"), "error": "source-not-listed"})
                continue
            if document.get("expected") and document.get("actual") and document["expected"] != document["actual"]:
                hash_errors.append(name + ":changed-after-parse")
            if not document.get("text"):
                errors.append({"claim": claim.get("id"), "error": "source-not-readable"})
                continue
            if not isinstance(span, list) or len(span) != 2 or any(
                    not isinstance(value, int) or isinstance(value, bool) for value in span):
                errors.append({"claim": claim.get("id"), "error": "invalid-span"})
                continue
            start, end = span
            if start < 0 or end < start or end > len(document["text"]):
                errors.append({"claim": claim.get("id"), "error": "span-out-of-range"})
                continue
            excerpt = normalized(document["text"][start:end])
            claim_text = normalized(claim.get("text"))
            if not excerpt or not claim_text:
                errors.append({"claim": claim.get("id"), "error": "empty-claim-or-span"})
                continue
            numbers = re.findall(r"\d+(?:\.\d+)?", claim_text)
            missing_numbers = [number for number in numbers if number not in excerpt]
            if missing_numbers:
                errors.append({"claim": claim.get("id"), "error": "numbers-not-in-span",
                               "numbers": missing_numbers})
                continue
            if claim_text in excerpt:
                exact += 1
                continue
            tokens = set(re.findall(r"[a-z][a-z0-9_+\-]{1,}", claim_text))
            tokens = {token for token in tokens if token not in stop}
            cjk = "".join(re.findall(r"[\u4e00-\u9fff]", claim_text))
            grams = {cjk[index:index + 2] for index in range(max(0, len(cjk) - 1)) if len(cjk[index:index + 2]) == 2}
            tokens.update(grams)
            if not tokens:
                exact += 1
                continue
            coverage = sum(1 for token in tokens if token in excerpt) / float(len(tokens))
            if coverage < 0.5:
                errors.append({"claim": claim.get("id"), "error": "claim-not-supported-by-span",
                               "content_coverage": round(coverage, 2)})
            else:
                exact += 1
    status = "fail" if errors or hash_errors else ("warn" if approximate else "pass")
    return {"check": "source_anchor_integrity", "status": status, "checked": checked,
            "exact_or_supported": exact, "paraphrased_review": approximate,
            "errors": errors[:30], "source_hash_errors": sorted(set(hash_errors)),
            "note": "claim numbers must occur in the actual cited span; condensed claims need content support and stable source hashes"}


def visual_encoding_check(spec, layout):
    visuals = layout.get("visuals") or {}
    errors = []
    for role in ("problem", "methods", "results", "conclusion"):
        if role not in visuals:
            errors.append({"role": role, "error": "missing editable visual group"})
    result = visuals.get("results") or {}
    claims = [claim for panel in spec.get("panels", []) for claim in panel.get("claims", []) if claim.get("selected")]
    percent_claims = [claim for claim in claims if re.search(r"(?:increased|decreased|improved|reduced|提高|增加|降低|减少)", claim.get("text", ""), re.I)
                      and re.search(r"\d+(?:\.\d+)?\s*%", claim.get("text", ""))]
    if percent_claims and result.get("type") != "relative_bars":
        errors.append({"role": "results", "error": "numeric result is only text, not a visual encoding"})
    if result.get("type") == "relative_bars":
        claim = next((item for item in claims if item.get("id") == result.get("claim_id")), None)
        if claim is None:
            errors.append({"role": "results", "error": "bar source claim missing"})
        else:
            match = re.search(r"\b(?:increased|decreased|improved|reduced)\s*(?:by\s*)?(\d+(?:\.\d+)?)\s*%",
                              claim.get("text", ""), re.I)
            if match:
                expected = float(match.group(1))
                if result.get("change_percent") != expected or result.get("treatment") != 100 + expected:
                    errors.append({"role": "results", "error": "bar values do not match source change",
                                   "expected": expected, "actual": result.get("change_percent")})
        if result.get("control") != 100:
            errors.append({"role": "results", "error": "relative control must be normalized to 100"})
    return {"check": "visual_encoding", "status": "fail" if errors else "pass", "errors": errors,
            "results": result, "note": "editable visual groups are required; relative bars must use control=100 and match the sourced percentage"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("outdir")
    args = ap.parse_args()
    spec = load(os.path.join(args.workdir, "abstract_spec.json"))
    summary = load(os.path.join(args.workdir, "case_summary.json"))
    layout = load(os.path.join(args.outdir, "graphical_abstract_layout.json"))
    export = load(os.path.join(args.outdir, "graphical_abstract.export_report.json"))
    svg_path = os.path.join(args.outdir, "graphical_abstract.svg")
    svg = open(svg_path, encoding="utf-8").read() if os.path.exists(svg_path) else ""
    claims = [c for p in spec.get("panels", []) for c in p.get("claims", []) if c.get("selected")]
    checks = []
    checks.append({"check": "editable_svg", "status": "pass" if re.search(r"<text\b", svg) and 'id="panel-' in svg else "fail",
                   "text_elements": len(re.findall(r"<text\b", svg))})
    checks.append({"check": "nonempty_result", "status": "pass" if claims and layout.get("claims") else "fail",
                   "selected_claims": len(claims), "drawn_claims": len(layout.get("claims", []))})
    checks.append({"check": "scientific_review", "status": "pass" if spec.get("reviewed") else "fail"})
    checks.append({"check": "four_part_story", "status": "pass" if not layout.get("empty_roles") else "fail",
                   "empty_roles": layout.get("empty_roles", [])})
    checks.append(visual_encoding_check(spec, layout))
    checks.append(claim_anchor_check(spec, summary))
    unsourced = [c.get("id") for c in claims if not (c.get("source") or {}).get("file") or
                 not isinstance((c.get("source") or {}).get("span"), list)]
    checks.append({"check": "source_coverage", "status": "pass" if claims and not unsourced else "fail",
                   "unsourced": unsourced})
    scope = {s.get("file"): s.get("spans", []) for s in spec.get("scope_ranges", [])}
    outside = []
    for claim in claims:
        source = claim.get("source") or {}
        if source.get("file") in scope:
            start = source.get("span", [None, None])[0]
            if not any(lo <= start < hi for lo, hi in scope[source["file"]]):
                outside.append(claim.get("id"))
    missing_scope = bool(spec.get("target_figure")) and not scope and any(
        (c.get("source") or {}).get("file") not in ("case.json", "task.md") for c in claims)
    checks.append({"check": "target_scope", "status": "pass" if not outside and not missing_scope else "fail",
                   "outside": outside, "target_ranges_not_found": missing_scope})
    checks.append({"check": "text_and_canvas", "status": "pass" if not layout.get("overflow") else "fail",
                   "overflow": layout.get("overflow", [])})
    overfilled = [p.get("role") for p in spec.get("panels", []) if len([c for c in p.get("claims", []) if c.get("selected")]) > 4]
    checks.append({"check": "information_density", "status": "pass" if not overfilled else "fail", "panels_over_four_claims": overfilled})
    exports = {e.get("format"): e for e in export.get("exports", [])}
    missing = [fmt for fmt in ("png", "pdf") if exports.get(fmt, {}).get("status") != "ok" or
               not os.path.isfile(exports.get(fmt, {}).get("path", "")) or
               os.path.getsize(exports.get(fmt, {}).get("path", "")) == 0]
    checks.append({"check": "required_exports", "status": "pass" if not missing else "fail", "missing_or_failed": missing})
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
    checks.append({"check": "material_extraction", "status": "warn" if spec.get("extraction_warnings") else "pass",
                   "warnings": spec.get("extraction_warnings", [])})
    out = {"case_id": spec.get("case_id", "unknown"), "checks": checks,
           "n_fail": sum(c["status"] == "fail" for c in checks),
           "n_warn": sum(c["status"] == "warn" for c in checks)}
    path = os.path.join(args.outdir, "validation.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("wrote %s; fails=%d warnings=%d" % (path, out["n_fail"], out["n_warn"]))


if __name__ == "__main__":
    main()
