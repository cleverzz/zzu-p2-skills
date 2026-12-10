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


def render(svg_path, out_path, fmt, preset):
    width, height = svg_size(svg_path)
    target_width = int(round(preset.get("width_mm", 85) / 25.4 * preset.get("dpi", 300)))
    target_height = int(round(target_width * height / width))
    try:
        import cairosvg
        if fmt == "png":
            cairosvg.svg2png(url=svg_path, write_to=out_path,
                             output_width=target_width, output_height=target_height)
        elif fmt == "pdf":
            cairosvg.svg2pdf(url=svg_path, write_to=out_path)
        else:
            return None
        return "cairosvg"
    except Exception:
        pass

    commands = []
    if fmt in ("png", "pdf"):
        commands.append(["rsvg-convert", "-f", fmt, "-o", out_path, svg_path])
        commands.append(["inkscape", svg_path, "--export-filename=" + out_path])
    if fmt == "png" and shutil.which("magick"):
        commands.append(["magick", "-background", "white", svg_path,
                         "-resize", "%dx" % target_width, out_path])
    if fmt == "pdf" and shutil.which("magick"):
        commands.append(["magick", "-background", "white", svg_path, out_path])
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
                entry["vector_verified"] = engine in ("cairosvg", "rsvg-convert", "inkscape")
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
