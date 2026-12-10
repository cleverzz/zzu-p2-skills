#!/usr/bin/env python3
"""Apply evidence-bound text/notes edits without rebuilding the source deck."""
import argparse
import json
import os
import shutil
import zipfile
import xml.etree.ElementTree as ET
from pptx_lib import A, P, sha256


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--materials", default="/input")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)
    source = os.path.join(args.materials, plan["source_file"])
    with zipfile.ZipFile(source) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    before = sorted(n for n in entries if n.startswith(("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/")))
    operations = []
    for index, op in enumerate(plan.get("operations", [])):
        evidence = op.get("source") or {}
        if not evidence.get("file") or not isinstance(evidence.get("span"), list):
            raise ValueError("operation %d lacks source evidence" % index)
        number = int(op["slide"])
        if op.get("op") == "set_notes":
            part = "ppt/notesSlides/notesSlide%d.xml" % number
            root = ET.fromstring(entries[part])
            texts = root.findall(".//{%s}t" % A)
            if not texts:
                raise ValueError("notes slide %d has no text body" % number)
            old = "".join(t.text or "" for t in texts)
            texts[0].text = op["text"]
            for text in texts[1:]: text.text = ""
            detail = {"old": old, "new": op["text"]}
        else:
            part = "ppt/slides/slide%d.xml" % number
            root = ET.fromstring(entries[part])
            if op.get("op") == "set_text":
                shape = None
                for candidate in root.findall(".//{%s}sp" % P):
                    props = candidate.find("./{%s}nvSpPr/{%s}cNvPr" % (P, P))
                    if props is not None and props.get("id") == str(op["id"]):
                        shape = candidate; break
                if shape is None:
                    raise ValueError("slide %d shape id %r not found" % (number, op.get("id")))
                texts = shape.findall(".//{%s}t" % A)
                old = "".join(t.text or "" for t in texts)
                if not texts:
                    raise ValueError("target shape has no editable text")
                texts[0].text = op["text"]
                for text in texts[1:]: text.text = ""
                detail = {"old": old, "new": op["text"]}
            elif op.get("op") == "replace_text":
                old_text, new_text = op["old"], op["new"]
                count = 0
                for text in root.findall(".//{%s}t" % A):
                    if text.text and old_text in text.text:
                        text.text = text.text.replace(old_text, new_text); count += 1
                expected = int(op.get("expected", 1))
                if count != expected:
                    raise ValueError("slide %d old text matched %d nodes, expected %d" % (number, count, expected))
                detail = {"old": old_text, "new": new_text, "count": count}
            else:
                raise ValueError("unsupported deck edit: %r" % op.get("op"))
        entries[part] = ET.tostring(root, encoding="utf-8")
        operations.append({"index": index, "op": op["op"], "slide": number, "status": "applied",
                           "source": evidence, "detail": detail})
    if not operations:
        raise ValueError("edit plan has no operations")
    out = os.path.abspath(args.out)
    outdir = os.path.dirname(out)
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items(): z.writestr(name, data)
    after = sorted(n for n in entries if n.startswith(("ppt/slides/", "ppt/slideMasters/", "ppt/slideLayouts/")))
    if before != after:
        raise ValueError("source-preserving edit changed slide/master/layout inventory")
    shutil.copy2(source, os.path.join(outdir, "source_original.pptx"))
    shutil.copy2(args.plan, os.path.join(outdir, "deck_edit_plan.json"))
    report = {"source_file": plan["source_file"], "source_sha256": sha256(source), "edited_sha256": sha256(out),
              "operations": operations, "inventory_unchanged": True,
              "master_layout_preserved": True, "status": "complete"}
    with open(os.path.join(outdir, "deck_edit_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; operations=%d; slide/master/layout inventory preserved" % (out, len(operations)))


if __name__ == "__main__":
    main()
