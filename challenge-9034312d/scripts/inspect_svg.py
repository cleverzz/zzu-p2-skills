#!/usr/bin/env python3
"""Inventory an existing SVG before a source-preserving edit.

Prints the real element ids, text strings and marker usage so that
source_edit_plan.json can target existing elements instead of guesses.
Only reports what is in the file; it never proposes scientific changes.
"""
import argparse
import json
import os
import re
import sys

TEXT_PAT = re.compile(r"<text\b([^>]*)>(.*?)</text>", re.S)
GROUP_PAT = re.compile(r"<(?:g|svg)\b([^>]*)>")
ID_PAT = re.compile(r'\bid="([^"]+)"')
CLASS_PAT = re.compile(r'\bclass="([^"]+)"')
NUM_ATTR_PAT = re.compile(r'\b(x|y)="([-\d.]+)"')
LINE_PAT = re.compile(r"<(?:line|path)\b([^>]*)>")


def clean_text(raw):
    return re.sub(r"<[^>]+>", "", raw).replace("\n", " ").strip()


def inspect(path):
    with open(path, encoding="utf-8") as handle:
        svg = handle.read()
    ids = ID_PAT.findall(svg)
    duplicate_ids = sorted({value for value in ids if ids.count(value) > 1})

    texts = []
    for match in TEXT_PAT.finditer(svg):
        attrs = match.group(1)
        position = NUM_ATTR_PAT.search(attrs)
        texts.append({"text": clean_text(match.group(2)),
                      "x": float(position.group(2)) if position and position.group(1) == "x" else None,
                      "y": float(position.group(2)) if position and position.group(1) == "y" else None,
                      "size": re.search(r'font-size="([\d.]+)"', attrs).group(1)
                      if re.search(r'font-size="([\d.]+)"', attrs) else None,
                      "anchor": re.search(r'text-anchor="([a-z]+)"', attrs).group(1)
                      if re.search(r'text-anchor="([a-z]+)"', attrs) else "start"})

    near_duplicates = []
    for index, first in enumerate(texts):
        for second in texts[index + 1:]:
            if first["text"] and first["text"] == second["text"] and \
                    first["x"] is not None and second["x"] is not None and \
                    abs(first["x"] - second["x"]) < 40 and abs((first["y"] or 0) - (second["y"] or 0)) < 24:
                near_duplicates.append({"text": first["text"], "at": [[first["x"], first["y"]],
                                                                     [second["x"], second["y"]]]})

    groups = [{"id": (ID_PAT.search(attrs).group(1) if ID_PAT.search(attrs) else None),
               "class": (CLASS_PAT.search(attrs).group(1) if CLASS_PAT.search(attrs) else None)}
              for attrs in GROUP_PAT.findall(svg)]

    markers = {}
    for match in LINE_PAT.finditer(svg):
        for marker in re.findall(r'marker-(?:end|start)="url\(#([^)]+)\)"', match.group(1)):
            markers[marker] = markers.get(marker, 0) + 1

    report = {
        "file": os.path.abspath(path),
        "bytes": os.path.getsize(path),
        "viewbox": (re.search(r'viewBox="([^"]+)"', svg).group(1)
                    if re.search(r'viewBox="([^"]+)"', svg) else None),
        "counts": {"groups": len(groups), "texts": len(texts),
                   "paths_and_lines": len(LINE_PAT.findall(svg)),
                   "raster_images": len(re.findall(r"<image\b", svg))},
        "ids": ids,
        "duplicate_ids": duplicate_ids,
        "groups": groups,
        "texts": texts,
        "near_duplicate_texts": near_duplicates,
        "markers": markers,
        "editable": {"has_text_elements": bool(texts), "has_raster_images": bool(re.search(r"<image\b", svg))},
    }
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    report = inspect(args.svg)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(args.svg)), "svg_inspection.json")
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print("wrote %s; groups=%d texts=%d duplicate_ids=%d near_duplicate_texts=%d" %
          (out, report["counts"]["groups"], report["counts"]["texts"],
           len(report["duplicate_ids"]), len(report["near_duplicate_texts"])))
    if report["duplicate_ids"]:
        print("duplicate ids: %s" % ", ".join(report["duplicate_ids"]), file=sys.stderr)
    if report["counts"]["raster_images"]:
        print("warning: embedded raster images cannot be edited as vectors", file=sys.stderr)


if __name__ == "__main__":
    main()
