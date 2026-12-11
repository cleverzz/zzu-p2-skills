#!/usr/bin/env python3
"""Build an editable PPTX and page-level evidence map from a reviewed deck spec."""
import argparse
import json
import os
import zipfile
from pptx_lib import build, sha256


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--template")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "deck_spec.json"), encoding="utf-8") as f:
        spec = json.load(f)
    template = args.template or spec.get("template")
    if template and not os.path.isabs(template):
        template = os.path.join(args.materials, template)
    if not template or not os.path.isfile(template):
        raise ValueError("an actual PPTX template is required; use --template or spec.template")
    if not spec.get("slides"):
        raise ValueError("deck_spec.json has no slides")
    info = build(template, spec, args.out, args.materials)
    outdir = os.path.dirname(os.path.abspath(args.out))
    with open(os.path.join(outdir, "deck_spec.json"), "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    mapping = {"case_id": spec.get("case_id"), "reviewed": spec.get("reviewed"),
               "template": os.path.basename(template),
               "slides": [dict(slide, number=index, notes="speaker_notes.md#slide-%d" % index)
                          for index, slide in enumerate(spec.get("slides", []), 1)]}
    with open(os.path.join(outdir, "slide_map.json"), "w", encoding="utf-8") as f:
        json.dump(mapping, f, ensure_ascii=False, indent=2)
    notes = ["# Speaker notes", ""]
    for index, slide in enumerate(spec.get("slides", []), 1):
        notes += ["## Slide %d - %s" % (index, slide.get("title", "")), "", slide.get("notes", ""), ""]
    with open(os.path.join(outdir, "speaker_notes.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(notes))
    with zipfile.ZipFile(args.out) as z:
        names = z.namelist()
    slides_detail = info.get("slides", [])
    report = {"template": os.path.basename(template), "template_sha256": sha256(template),
              "output_sha256": sha256(args.out), "slides": len(spec.get("slides", [])),
              "master_preserved": any(n.startswith("ppt/slideMasters/") for n in names),
              "layouts_preserved": any(n.startswith("ppt/slideLayouts/") for n in names),
              "theme_preserved": any(n.startswith("ppt/theme/") for n in names),
              "notes_slides": sum(n.startswith("ppt/notesSlides/notesSlide") and n.endswith(".xml") for n in names),
              "layouts_used": sorted({s.get("layout") or "" for s in slides_detail}),
              "slides_detail": slides_detail,
              "overflow_estimate": [s["number"] for s in slides_detail if (s.get("fit") or {}).get("overflow")],
              "min_font_pt": min([s["font_pt"] for s in slides_detail if s.get("font_pt")] or [0])}
    with open(os.path.join(outdir, "deck_build_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; slides=%d notes=%d layouts=%s" %
          (args.out, report["slides"], report["notes_slides"], ",".join([x for x in report["layouts_used"] if x])))


if __name__ == "__main__":
    main()
