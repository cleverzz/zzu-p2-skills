#!/usr/bin/env python3
"""Render SVG exports and report, rather than hide, journal compliance issues."""
import argparse
import json
import os
import re
import shutil
import subprocess


def svg_size(svg_path):
    text = open(svg_path, encoding="utf-8").read()
    width = re.search(r'<svg[^>]*\bwidth="([\d.]+)', text)
    height = re.search(r'<svg[^>]*\bheight="([\d.]+)', text)
    return (float(width.group(1)) if width else 720.0,
            float(height.group(1)) if height else 480.0)


def scaled_pdf_svg(svg_path, preset):
    if not preset.get("width_mm"):
        return svg_path, None
    width, height = svg_size(svg_path)
    width_mm = float(preset["width_mm"])
    height_mm = width_mm * height / width if width else height
    with open(svg_path, encoding="utf-8") as f:
        text = f.read()
    root = re.search(r"<svg\b[^>]*>", text)
    if not root:
        return svg_path, None
    tag = root.group(0)
    for name, value in (("width", width_mm), ("height", height_mm)):
        dimension = '%s="%.6gmm"' % (name, value)
        if re.search(r'\b%s="[^"]*"' % name, tag):
            tag = re.sub(r'\b%s="[^"]*"' % name, dimension, tag, count=1)
        else:
            tag = tag[:-1] + " " + dimension + ">"
    if not re.search(r"\bviewBox=", tag):
        tag = tag[:-1] + ' viewBox="0 0 %.6g %.6g">' % (width, height)
    scaled = os.path.splitext(svg_path)[0] + ".export_tmp.svg"
    with open(scaled, "w", encoding="utf-8") as f:
        f.write(text[:root.start()] + tag + text[root.end():])
    return scaled, scaled


def render(svg_path, out_path, fmt, preset):
    width, height = svg_size(svg_path)
    target_width = int(round(preset.get("width_mm", 85) / 25.4 * preset.get("dpi", 300)))
    target_height = int(round(target_width * height / width))
    render_svg, temporary_svg = scaled_pdf_svg(svg_path, preset) if fmt == "pdf" else (svg_path, None)
    try:
        try:
            import cairosvg
            if fmt == "png":
                cairosvg.svg2png(url=svg_path, write_to=out_path,
                                 output_width=target_width, output_height=target_height)
            elif fmt == "pdf":
                cairosvg.svg2pdf(url=render_svg, write_to=out_path)
            else:
                return None
            return "cairosvg"
        except Exception:
            pass

        commands = []
        if fmt == "png":
            commands.append(["rsvg-convert", "-f", "png", "-o", out_path,
                             "-w", str(target_width), "-h", str(target_height), render_svg])
            commands.append(["inkscape", render_svg, "--export-filename=" + out_path,
                             "--export-width=" + str(target_width)])
        elif fmt == "pdf":
            commands.append(["rsvg-convert", "-f", "pdf", "-o", out_path, render_svg])
            commands.append(["inkscape", render_svg, "--export-filename=" + out_path])
        if fmt == "png" and shutil.which("magick"):
            commands.append(["magick", "-background", "white", render_svg,
                             "-resize", "%dx" % target_width, out_path])
        if fmt == "pdf" and shutil.which("magick"):
            commands.append(["magick", "-background", "white", render_svg, out_path])
        for command in commands:
            if not shutil.which(command[0]):
                continue
            try:
                subprocess.run(command, check=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=180)
                if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                    return command[0]
            except Exception:
                continue
        return None
    finally:
        if temporary_svg and os.path.exists(temporary_svg):
            os.remove(temporary_svg)


def analyze_svg(svg_path):
    text = open(svg_path, encoding="utf-8").read()
    fonts = [float(x) for x in re.findall(r'font-size="([\d.]+)"', text)]
    strokes = [float(x) for x in re.findall(r'stroke-width="([\d.]+)"', text)]
    return {
        "editable_text_elements": len(re.findall(r"<text\b", text)),
        "text_as_path": bool(re.search(r"<textPath|<glyph", text)),
        "max_font_size_px": max(fonts) if fonts else None,
        "min_font_size_px": min(fonts) if fonts else None,
        "min_stroke_width_px": min(strokes) if strokes else None,
        "semantic_groups": len(re.findall(r'<g id="', text)),
        "src_comments": len(re.findall(r"<!-- src:", text)),
    }


def pdf_page_size(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    match = re.search(rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]", data)
    if not match:
        return None
    x1, y1, x2, y2 = [float(match.group(i)) for i in range(1, 5)]
    return [abs(x2 - x1), abs(y2 - y1)]


def scaled_parameters(svg_path, preset):
    if not preset:
        return None, None
    analysis = analyze_svg(svg_path)
    width, _ = svg_size(svg_path)
    scale = (preset["width_mm"] / 25.4 * 96) / width if width else 1.0
    font = analysis["min_font_size_px"] * 0.75 * scale if analysis["min_font_size_px"] is not None else None
    line = analysis["min_stroke_width_px"] * 0.75 * scale if analysis["min_stroke_width_px"] is not None else None
    return font, line


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("--formats", default="png,pdf")
    ap.add_argument("--params", default=os.path.join(os.path.dirname(__file__), "..", "resources", "journal_presets.json"))
    ap.add_argument("--preset", default="single_column_300dpi")
    args = ap.parse_args()
    with open(args.params, encoding="utf-8") as f:
        presets = json.load(f)
    requested_preset = args.preset
    if args.preset == "auto":
        args.preset = "double_column_300dpi"
        for name in ("single_column_300dpi", "double_column_300dpi"):
            candidate = presets.get(name, {})
            font, line = scaled_parameters(args.svg, candidate)
            font_ok = font is None or font >= candidate.get("min_font_pt", 7)
            line_ok = line is None or line >= candidate.get("min_line_width_pt", 0.5)
            if font_ok and line_ok:
                args.preset = name
                break
    preset = presets.get(args.preset, {})
    report = {"svg": analyze_svg(args.svg), "preset_name": args.preset,
              "requested_preset_name": requested_preset, "preset": preset,
              "exports": [], "warnings": []}
    try:
        from PIL import Image
    except ImportError:
        Image = None

    for fmt in [x.strip().lower() for x in args.formats.split(",") if x.strip()]:
        base = os.path.splitext(args.svg)[0]
        out = base + "." + fmt
        actual_fmt = "png" if fmt in ("tif", "tiff") else fmt
        rendered = base + ".export_tmp.png" if actual_fmt != fmt else out
        engine = render(args.svg, rendered, actual_fmt, preset)
        entry = {"format": fmt, "path": out, "renderer": engine}
        if engine is None:
            entry["status"] = "failed"
            report["warnings"].append("export failed for %s; editable SVG retained" % fmt)
        else:
            if actual_fmt != fmt:
                if Image is None:
                    entry["status"] = "failed"
                    report["warnings"].append("Pillow unavailable for TIFF conversion")
                else:
                    with Image.open(rendered) as image:
                        image.convert("RGB").save(out, compression="tiff_lzw",
                                                  dpi=(preset.get("dpi", 300), preset.get("dpi", 300)))
                    entry["status"] = "ok"
                    entry["compression"] = "LZW"
                if os.path.exists(rendered):
                    os.remove(rendered)
            else:
                entry["status"] = "ok"
            if fmt == "pdf":
                with open(out, "rb") as f:
                    entry["pdf_header_valid"] = f.read(5) == b"%PDF-"
                if not entry["pdf_header_valid"]:
                    entry["status"] = "failed"
                    report["warnings"].append("PDF header is invalid")
                entry["vector_verified"] = engine in ("cairosvg", "rsvg-convert", "inkscape")
                page_size = pdf_page_size(out)
                if page_size:
                    physical_width = page_size[0] * 25.4 / 72.0
                    entry["page_size_pt"] = page_size
                    entry["physical_width_mm"] = round(physical_width, 3)
                    entry["preset_width_match"] = abs(physical_width - preset.get("width_mm", physical_width)) <= 0.75
                    if not entry["preset_width_match"]:
                        report["warnings"].append("PDF page width %.2fmm does not match preset %.2fmm" %
                                                  (physical_width, preset.get("width_mm", 0)))
                else:
                    entry["page_size_pt"] = None
                    report["warnings"].append("PDF MediaBox unavailable; physical page size not verified")
                if not entry["vector_verified"]:
                    report["warnings"].append("PDF used a raster fallback; editable vector SVG is retained")
            if fmt == "png" and Image and os.path.exists(out):
                with Image.open(out) as image:
                    if preset.get("color_space") == "RGB" and image.mode != "RGB":
                        image = image.convert("RGB")
                    image.save(out, dpi=(preset.get("dpi", 300), preset.get("dpi", 300)))
                with Image.open(out) as image:
                    entry["pixel_size"] = list(image.size)
                    entry["dpi_metadata"] = image.info.get("dpi")
                    entry["color_mode"] = image.mode
                    required = int(preset.get("width_mm", 85) / 25.4 * preset.get("dpi", 300))
                    if image.size[0] < required:
                        report["warnings"].append("png width %dpx < required %dpx" % (image.size[0], required))
        report["exports"].append(entry)

    if preset:
        analysis = report["svg"]
        width, _ = svg_size(args.svg)
        scale = (preset["width_mm"] / 25.4 * 96) / width if width else 1.0
        if analysis["min_font_size_px"] is not None:
            minimum = analysis["min_font_size_px"] * 0.75 * scale
            report["scaled_min_font_pt"] = round(minimum, 2)
            if minimum < preset.get("min_font_pt", 7):
                report["warnings"].append("scaled min font %.1fpt < preset %.1fpt" %
                                          (minimum, preset.get("min_font_pt", 7)))
        if analysis["min_stroke_width_px"] is not None:
            line = analysis["min_stroke_width_px"] * 0.75 * scale
            report["scaled_min_line_pt"] = round(line, 2)
            if line < preset.get("min_line_width_pt", 0.5):
                report["warnings"].append("min stroke width below preset floor")
    if report["svg"]["editable_text_elements"] == 0:
        report["warnings"].append("no editable <text> elements found")
    report["warnings"] = list(dict.fromkeys(report["warnings"]))
    path = os.path.splitext(args.svg)[0] + ".export_report.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("wrote %s; exports=%d warnings=%d" % (path, len(report["exports"]), len(report["warnings"])))


if __name__ == "__main__":
    main()
