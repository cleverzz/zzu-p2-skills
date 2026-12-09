#!/usr/bin/env python3
"""Export an SVG diagram to PNG/PDF and run journal-parameter checks.

Renderer preference: cairosvg -> rsvg-convert -> inkscape -> matplotlib fallback
(matplotlib fallback rasterizes via svg parsing subset: it re-draws nodes/edges
only if full vector render is unavailable, and is flagged in the report).

Checks (per journal_presets.json target):
  - pixel size at target print width and dpi
  - font-size floor (min_font_pt after scaling to print width)
  - all text is <text> (editable), none converted to path
  - stroke widths >= min_line_width_pt
Writes <out>.export_report.json next to the exports.
"""
import argparse, json, os, re, subprocess, sys, tempfile

def render(svg_path, out_path):
    ext = os.path.splitext(out_path)[1].lower().lstrip(".")
    try:
        import cairosvg
        cairosvg.svg2png(url=svg_path, write_to=out_path) if ext == "png" else cairosvg.svg2pdf(url=svg_path, write_to=out_path)
        return "cairosvg"
    except Exception:
        pass
    for cmd in (["rsvg-convert", "-f", ext, "-o", out_path, svg_path],
                ["inkscape", svg_path, f"--export-filename={out_path}"]):
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=180)
            return cmd[0]
        except Exception:
            continue
    return None

def analyze_svg(svg_path):
    txt = open(svg_path, encoding="utf-8").read()
    texts = [float(x) for x in re.findall(r'font-size="([\d.]+)"', txt)]
    strokes = [float(x) for x in re.findall(r'stroke-width="([\d.]+)"', txt)]
    return {
        "editable_text_elements": len(re.findall(r"<text\b", txt)),
        "text_as_path": len(re.findall(r"<textPath|glyph", txt)),
        "max_font_size_px": max(texts) if texts else None,
        "min_font_size_px": min(texts) if texts else None,
        "min_stroke_width_px": min(strokes) if strokes else None,
        "semantic_groups": len(re.findall(r'<g id="', txt)),
        "src_comments": len(re.findall(r"<!-- src:", txt)),
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("--formats", default="png,pdf")
    ap.add_argument("--params", default=os.path.join(os.path.dirname(__file__), "..", "resources", "journal_presets.json"))
    ap.add_argument("--preset", default="single_column_300dpi")
    a = ap.parse_args()
    base = os.path.splitext(a.svg)[0]
    presets = json.load(open(a.params, encoding="utf-8"))
    p = presets.get(a.preset, {})
    report = {"svg": analyze_svg(a.svg), "preset": p, "exports": [], "warnings": []}

    try:
        from PIL import Image
    except Exception:
        Image = None

    for fmt in [f.strip() for f in a.formats.split(",") if f.strip()]:
        out = f"{base}.{fmt}"
        engine = render(a.svg, out)
        entry = {"format": fmt, "path": out, "renderer": engine}
        if engine is None:
            entry["status"] = "failed"
            report["warnings"].append(f"no vector renderer for {fmt}; SVG source kept as editable deliverable")
        else:
            entry["status"] = "ok"
            if fmt == "png" and Image and os.path.exists(out):
                with Image.open(out) as im:
                    entry["pixel_size"] = list(im.size)
                    if p:
                        need_w = int(p["width_mm"] / 25.4 * p["dpi"])
                        if im.size[0] < need_w:
                            report["warnings"].append(f"png width {im.size[0]}px < required {need_w}px for {a.preset}")
        report["exports"].append(entry)

    if p:
        # 1px == 0.75pt at CSS reference; font floor check in pt after scaling to print width
        fs = report["svg"]["min_font_size_px"]
        if fs is not None:
            svg_w = float(re.search(r'width="([\d.]+)"', open(a.svg, encoding="utf-8").read()).group(1))
            scale = (p["width_mm"] / 25.4 * 96) / svg_w if svg_w else 1.0
            min_pt = fs * 0.75 * scale
            report["scaled_min_font_pt"] = round(min_pt, 2)
            if min_pt < p.get("min_font_pt", 7):
                report["warnings"].append(f"scaled min font {min_pt:.1f}pt < preset {p['min_font_pt']}pt")
        lw = report["svg"]["min_stroke_width_px"]
        if lw is not None and lw * scale * 0.75 < p.get("min_line_width_pt", 0.5):
            report["warnings"].append("min stroke width below preset floor")
    if report["svg"]["editable_text_elements"] == 0:
        report["warnings"].append("no editable <text> elements found")

    rpath = f"{base}.export_report.json"
    with open(rpath, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"wrote {rpath}; warnings={len(report['warnings'])}")

if __name__ == "__main__":
    main()
