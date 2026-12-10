#!/usr/bin/env python3
"""Build a single-page editable graphical abstract from a reviewed spec."""
import argparse
import html
import json
import os
import re

COLORS = {"problem": "#2166ac", "methods": "#1b7837", "results": "#e08214", "conclusion": "#762a83"}
LIGHT = {"problem": "#eef4fb", "methods": "#edf7ef", "results": "#fff6e8", "conclusion": "#f5edf7"}


def esc(value):
    return html.escape(str(value), quote=True)


def width(text):
    return sum(2 if ord(ch) > 255 else 1 for ch in str(text))


def wrap(text, limit=24, max_lines=5):
    tokens = re.findall(r"[A-Za-z0-9_+\-.%]+\s*|.", str(text))
    lines, current = [], ""
    for token in tokens:
        if width(token) > limit:
            if current.strip():
                lines.append(current.strip())
                current = ""
            for char in token:
                if current and width(current + char) > limit:
                    lines.append(current.strip())
                    current = ""
                current += char
        else:
            if current and width(current + token) > limit:
                lines.append(current.strip())
                current = ""
            current += token
    if current.strip():
        lines.append(current.strip())
    overflow = len(lines) > max_lines
    return lines[:max_lines], overflow


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "abstract_spec.json"), encoding="utf-8") as f:
        spec = json.load(f)
    canvas = spec.get("canvas") or {"width": 1280, "height": 720}
    W, H = int(canvas.get("width", 1280)), int(canvas.get("height", 720))
    title = spec.get("title") or spec.get("case_id") or "Graphical abstract"
    title_limit = max(30, int((W - 100) / 14))
    title_lines, title_overflow = wrap(title, limit=title_limit, max_lines=2)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' % (W, H, W, H)]
    svg.append('<title>%s</title>' % esc(title))
    svg.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    svg.append('<g id="title"><text x="%d" y="34" text-anchor="middle" font-size="28" font-weight="bold">' % (W // 2))
    for line_index, line in enumerate(title_lines):
        svg.append('<tspan x="%d" dy="%d">%s</tspan>' % (W // 2, 0 if line_index == 0 else 31, esc(line)))
    svg.append('</text><text x="%d" y="91" text-anchor="middle" font-size="19" fill="#586675">Question → Method → Evidence → Conclusion</text></g>' % (W // 2))
    layout = {"case_id": spec.get("case_id"), "reviewed": bool(spec.get("reviewed")),
              "canvas": {"width": W, "height": H}, "panels": [], "claims": [],
              "overflow": [{"panel": "title", "claim": "title"}] if title_overflow else [],
              "empty_roles": [], "reading_order": ["problem", "methods", "results", "conclusion"]}
    panel_w, panel_y, panel_h, gap = 285, 112, 520, 25
    start_x = int((W - (panel_w * 4 + gap * 3)) / 2)
    for index, role in enumerate(("problem", "methods", "results", "conclusion")):
        panel = next((p for p in spec.get("panels", []) if p.get("role") == role), None)
        claims = [c for c in (panel or {}).get("claims", []) if c.get("selected")][:4]
        if not claims:
            layout["empty_roles"].append(role)
        x = start_x + index * (panel_w + gap)
        color = COLORS[role]
        layout["panels"].append({"role": role, "bounds": {"x": x, "y": panel_y, "width": panel_w, "height": panel_h},
                                 "selected_claims": len(claims)})
        svg.append('<g id="panel-%s" class="abstract-panel">' % role)
        svg.append('<rect x="%d" y="%d" width="%d" height="%d" rx="14" fill="%s" stroke="%s" stroke-width="2"/>' %
                   (x, panel_y, panel_w, panel_h, LIGHT[role], color))
        svg.append('<rect x="%d" y="%d" width="%d" height="64" rx="14" fill="%s"/>' % (x, panel_y, panel_w, color))
        svg.append('<text x="%d" y="%d" font-size="22" font-weight="bold" fill="white">%d</text>' % (x + 20, panel_y + 41, index + 1))
        panel_title = (panel or {}).get("title") or role
        panel_title_lines, panel_title_overflow = wrap(panel_title, limit=22, max_lines=2)
        if panel_title_overflow:
            layout["overflow"].append({"panel": role, "claim": "panel-title"})
        svg.append('<text x="%d" y="%d" font-size="19" font-weight="bold" fill="white">' % (x + 52, panel_y + 23))
        for line_index, line in enumerate(panel_title_lines):
            svg.append('<tspan x="%d" dy="%d">%s</tspan>' % (x + 52, 0 if line_index == 0 else 22, esc(line)))
        svg.append('</text>')
        if index < 3:
            svg.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#657786" stroke-width="3" marker-end="url(#reading-arrow)"/>' %
                       (x + panel_w + 4, panel_y + 32, x + panel_w + gap - 5, panel_y + 32))
        y = panel_y + 86
        for claim_index, claim in enumerate(claims):
            lines, overflow = wrap(claim.get("text", ""), limit=max(12, int((panel_w - 70) / 9.5)))
            card_h = max(74, 30 + 24 * len(lines))
            if y + card_h > panel_y + panel_h - 18:
                overflow = True
            if overflow:
                layout["overflow"].append({"panel": role, "claim": claim.get("id")})
            src = claim.get("source") or {}
            svg.append('<!-- src: %s#%s panel:%s claim:%s -->' %
                       (esc(src.get("file", "?")), esc(src.get("span", "?")), role, esc(claim.get("id"))))
            svg.append('<g id="claim-%s" class="abstract-claim">' % esc(claim.get("id")))
            svg.append('<rect x="%d" y="%d" width="%d" height="%d" rx="9" fill="white" stroke="#b8c2cc"/>' %
                       (x + 15, y, panel_w - 30, card_h))
            svg.append('<circle cx="%d" cy="%d" r="12" fill="%s"/>' % (x + 34, y + 24, color))
            svg.append('<text x="%d" y="%d" text-anchor="middle" font-size="19" fill="white">%d</text>' %
                       (x + 34, y + 30, claim_index + 1))
            svg.append('<text x="%d" y="%d" font-size="19" fill="#1e2a32">' % (x + 55, y + 27))
            for line_index, line in enumerate(lines):
                svg.append('<tspan x="%d" dy="%d">%s</tspan>' % (x + 55, 0 if line_index == 0 else 24, esc(line)))
            svg.append('</text></g>')
            layout["claims"].append({"id": claim.get("id"), "panel": role, "source": src,
                                     "bounds": {"x": x + 15, "y": y, "width": panel_w - 30, "height": card_h},
                                     "lines": len(lines)})
            y += card_h + 16
        svg.append('</g>')
    svg.insert(1, '<defs><marker id="reading-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#657786"/></marker></defs>')
    svg.append('<g id="legend"><text x="42" y="%d" font-size="19" fill="#586675">Arrows = reading order only. Values/units follow source claims; icons have no quantitative scale.</text>' % (H - 52))
    svg.append('<text x="42" y="%d" font-size="19" fill="#657786">Evidence: abstract_spec.json · Export: provenance.json · Reviewed: %s</text>' %
               (H - 26, "yes" if spec.get("reviewed") else "no"))
    svg.append('</g></svg>')
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(svg))
    layout_path = os.path.splitext(out)[0] + "_layout.json"
    with open(layout_path, "w", encoding="utf-8") as f:
        json.dump(layout, f, ensure_ascii=False, indent=2)
    print("wrote %s; claims=%d empty=%d overflow=%d" %
          (out, len(layout["claims"]), len(layout["empty_roles"]), len(layout["overflow"])))


if __name__ == "__main__":
    main()
