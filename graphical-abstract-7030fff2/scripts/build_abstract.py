#!/usr/bin/env python3
"""Build a single-page editable graphical abstract from a reviewed spec."""
import argparse
import html
import json
import os
import re

COLORS = {"problem": "#2166ac", "methods": "#1b7837", "results": "#e08214", "conclusion": "#762a83"}
LIGHT = {"problem": "#eef4fb", "methods": "#edf7ef", "results": "#fff6e8", "conclusion": "#f5edf7"}
NUMBER_UNIT = re.compile(r"\d+(?:\.\d+)?\s*(?:nM|uM|µM|mM|mg/mL|ug/mL|µg/mL|ng/mL|mg|ug|µg|ng|kg|g|mL|µL|uL|h|hr|hours?|min|s|°C|%|fold)", re.I)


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


def selected_claims(spec, role):
    panel = next((item for item in spec.get("panels", []) if item.get("role") == role), None)
    return [claim for claim in (panel or {}).get("claims", []) if claim.get("selected")][:4]


def relative_change(claims):
    for claim in claims:
        text = claim.get("text", "")
        match = re.search(r"\b(increased|decreased|improved|reduced)\s*(?:by\s*)?(\d+(?:\.\d+)?)\s*%",
                          text, re.I)
        if match:
            sign = 1 if match.group(1).lower() in ("increased", "improved") else -1
            return sign * float(match.group(2)), claim
        match = re.search(r"(提高|增加|降低|减少)\s*(?:了)?\s*(\d+(?:\.\d+)?)\s*%", text)
        if match:
            sign = 1 if match.group(1) in ("提高", "增加") else -1
            return sign * float(match.group(2)), claim
    return None, None


def problem_visual(x, y, w, h, claims):
    text = " ".join(claim.get("text", "") for claim in claims)
    cellular = bool(re.search(r"cell|细胞|cellular|培养", text, re.I))
    cx, cy = x + w / 2, y + 63
    parts = ['<g id="visual-problem" class="research-object">']
    if cellular:
        parts.append('<circle cx="%.1f" cy="%.1f" r="43" fill="#dcebf7" stroke="#2166ac" stroke-width="3"/>' % (cx, cy))
        parts.append('<circle cx="%.1f" cy="%.1f" r="14" fill="#9ec3df" stroke="#2166ac" stroke-width="2"/>' % (cx + 8, cy - 3))
        for dx, dy in ((-24, -15), (22, -20), (-20, 20), (25, 17)):
            parts.append('<circle cx="%.1f" cy="%.1f" r="4" fill="#6f9fc7"/>' % (cx + dx, cy + dy))
        label = "Cultured cells"
    else:
        parts.append('<rect x="%.1f" y="%.1f" width="86" height="86" rx="18" fill="#dcebf7" stroke="#2166ac" stroke-width="3"/>' %
                     (cx - 43, cy - 43))
        label = "Research object"
    parts.append('<circle cx="%.1f" cy="%.1f" r="22" fill="#2166ac"/>' % (cx + 47, cy - 42))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="28" font-weight="bold" fill="white">?</text>' %
                 (cx + 47, cy - 32))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#334e5c">%s</text>' %
                 (cx, y + 130, esc(label)))
    parts.append('</g>')
    return "".join(parts), {"type": "research_object", "label": label, "visual_evidence": "object wording in problem claim"}


def methods_visual(x, y, w, h, claims):
    text = " ".join(claim.get("text", "") for claim in claims)
    conditions = ", ".join(dict.fromkeys(re.findall(NUMBER_UNIT, text)))
    centers = [x + 48, x + w / 2, x + w - 48]
    labels = ["Sample", "Treat", "Readout"]
    parts = ['<g id="visual-methods" class="experimental-process">']
    for index in range(2):
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#1b7837" stroke-width="3" marker-end="url(#process-arrow)"/>' %
                     (centers[index] + 34, y + 55, centers[index + 1] - 34, y + 55))
    for index, cx in enumerate(centers):
        parts.append('<circle cx="%.1f" cy="%.1f" r="31" fill="#edf7ef" stroke="#1b7837" stroke-width="2.5"/>' % (cx, y + 55))
        if index == 0:
            parts.append('<circle cx="%.1f" cy="%.1f" r="13" fill="#8bc59c"/>' % (cx, y + 55))
            parts.append('<circle cx="%.1f" cy="%.1f" r="5" fill="#1b7837"/>' % (cx + 4, y + 53))
        elif index == 1:
            parts.append('<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f Z" fill="#8bc59c" stroke="#1b7837" stroke-width="2"/>' %
                         (cx - 12, y + 32, cx + 12, y + 32, cx + 20, y + 77, cx - 20, y + 77))
            parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#1b7837" stroke-width="3"/>' %
                         (cx - 16, y + 58, cx + 16, y + 58))
        else:
            for bar, height in ((-16, 20), (0, 32), (16, 44)):
                parts.append('<rect x="%.1f" y="%.1f" width="10" height="%d" fill="#1b7837"/>' %
                             (cx + bar - 5, y + 85 - height, height))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#334e5c">%s</text>' %
                     (cx, y + 105, esc(labels[index])))
    if conditions:
        condition_lines, condition_overflow = wrap(conditions, limit=max(12, int(w / 10)), max_lines=3)
        for line_index, line in enumerate(condition_lines):
            parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#1b7837">%s</text>' %
                         (x + w / 2, y + 133 + 22 * line_index, esc(line)))
    parts.append('</g>')
    return "".join(parts), {"type": "experimental_process", "stages": labels, "conditions": conditions}


def results_visual(x, y, w, h, claims):
    change, claim = relative_change(claims)
    if claim is None:
        parts = ['<g id="visual-results" class="evidence-focus">',
                 '<circle cx="%.1f" cy="%.1f" r="43" fill="#fff0d2" stroke="#e08214" stroke-width="3"/>' %
                 (x + w / 2, y + 55),
                 '<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f L %.1f %.1f" fill="none" stroke="#e08214" stroke-width="5"/>' %
                 (x + w / 2 - 20, y + 55, x + w / 2 - 4, y + 71, x + w / 2 + 24, y + 35),
                 '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#8a5a00">Source evidence</text>' %
                 (x + w / 2, y + 122),
                 '</g>']
        return "".join(parts), {"type": "evidence_focus"}
    treated = max(0.0, 100.0 + change)
    maximum = max(100.0, treated, 1.0)
    baseline = y + 150
    scale = 110.0 / maximum
    values = [("Control", 100.0, "#8a9aa8"), ("Treatment", treated, "#e08214")]
    parts = ['<g id="visual-results" class="relative-bars">',
             '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#8a5a00">Relative to control (%%)</text>' %
             (x + w / 2, y + 8)]
    for index, (label, value, color) in enumerate(values):
        bx = x + 55 + index * 125
        height = value * scale
        parts.append('<rect x="%.1f" y="%.1f" width="58" height="%.1f" fill="%s"/>' %
                     (bx, baseline - height, height, color))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#334e5c">%g</text>' %
                     (bx + 29, baseline - height - 8, value))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#334e5c">%s</text>' %
                     (bx + 29, baseline + 23, esc(label)))
    parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#657786" stroke-width="1.5"/>' %
                 (x + 30, baseline, x + w - 30, baseline))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#8a5a00">change %+.4g%%; control = 100</text>' %
                 (x + w / 2, baseline + 47, change))
    parts.append('</g>')
    return "".join(parts), {"type": "relative_bars", "control": 100.0, "treatment": treated,
                            "change_percent": change, "source": claim.get("source"), "claim_id": claim.get("id")}


def conclusion_visual(x, y, w, h, claims):
    cx, cy = x + w / 2, y + 58
    return "".join([
        '<g id="visual-conclusion" class="evidence-scope">',
        '<circle cx="%.1f" cy="%.1f" r="43" fill="#f5edf7" stroke="#762a83" stroke-width="3"/>' % (cx, cy),
        '<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f" fill="none" stroke="#762a83" stroke-width="5"/>' %
        (cx - 20, cy, cx - 4, cy + 16, cx + 24, cy - 22),
        '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#762a83">Evidence-bounded conclusion</text>' %
        (cx, y + 124),
        '</g>',
    ]), {"type": "evidence_scope"}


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
    role_layouts = {}
    max_panel_h = 520
    for role in ("problem", "methods", "results", "conclusion"):
        claims = selected_claims(spec, role)
        visual_h = 230 if len(claims) == 1 else (175 if len(claims) == 2 else 150)
        prepared = [(claim, wrap(claim.get("text", ""), limit=max(12, int((285 - 70) / 9.5)))) for claim in claims]
        content_h = sum(max(74, 30 + 24 * len(lines)) + 16 for _, (lines, _) in prepared) - (16 if prepared else 0)
        panel_h = max(520, 80 + visual_h + 12 + content_h + 18) if claims else 520
        role_layouts[role] = {"visual_h": visual_h, "prepared": prepared, "panel_h": panel_h}
        max_panel_h = max(max_panel_h, panel_h)
    H = max(H, 112 + max_panel_h + 92)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' % (W, H, W, H)]
    svg.append('<title>%s</title>' % esc(title))
    svg.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    svg.append('<g id="title"><text x="%d" y="34" text-anchor="middle" font-size="28" font-weight="bold">' % (W // 2))
    for line_index, line in enumerate(title_lines):
        svg.append('<tspan x="%d" dy="%d">%s</tspan>' % (W // 2, 0 if line_index == 0 else 31, esc(line)))
    svg.append('</text><text x="%d" y="91" text-anchor="middle" font-size="19" fill="#586675">Question → Method → Evidence → Conclusion</text></g>' % (W // 2))
    layout = {"case_id": spec.get("case_id"), "reviewed": bool(spec.get("reviewed")),
              "canvas": {"width": W, "height": H}, "panels": [], "claims": [], "visuals": {},
              "overflow": [{"panel": "title", "claim": "title"}] if title_overflow else [],
              "empty_roles": [], "reading_order": ["problem", "methods", "results", "conclusion"]}
    panel_w, panel_y, gap = 285, 112, 25
    start_x = int((W - (panel_w * 4 + gap * 3)) / 2)
    for index, role in enumerate(("problem", "methods", "results", "conclusion")):
        claims = selected_claims(spec, role)
        if not claims:
            layout["empty_roles"].append(role)
        visual_h = role_layouts[role]["visual_h"]
        prepared_claims = role_layouts[role]["prepared"]
        panel_h = role_layouts[role]["panel_h"]
        x = start_x + index * (panel_w + gap)
        color = COLORS[role]
        layout["panels"].append({"role": role, "bounds": {"x": x, "y": panel_y, "width": panel_w, "height": panel_h},
                                 "selected_claims": len(claims)})
        svg.append('<g id="panel-%s" class="abstract-panel">' % role)
        svg.append('<rect x="%d" y="%d" width="%d" height="%d" rx="14" fill="%s" stroke="%s" stroke-width="2"/>' %
                   (x, panel_y, panel_w, panel_h, LIGHT[role], color))
        svg.append('<rect x="%d" y="%d" width="%d" height="64" rx="14" fill="%s"/>' % (x, panel_y, panel_w, color))
        svg.append('<text x="%d" y="%d" font-size="22" font-weight="bold" fill="white">%d</text>' % (x + 20, panel_y + 41, index + 1))
        panel = next((p for p in spec.get("panels", []) if p.get("role") == role), None)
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
        visual_y = panel_y + 80
        if role == "problem":
            visual_svg, visual_record = problem_visual(x + 15, visual_y, panel_w - 30, visual_h, claims)
        elif role == "methods":
            visual_svg, visual_record = methods_visual(x + 15, visual_y, panel_w - 30, visual_h, claims)
        elif role == "results":
            visual_svg, visual_record = results_visual(x + 15, visual_y, panel_w - 30, visual_h, claims)
        else:
            visual_svg, visual_record = conclusion_visual(x + 15, visual_y, panel_w - 30, visual_h, claims)
        if claims:
            svg.append(visual_svg)
            layout["visuals"][role] = visual_record
        y = visual_y + visual_h + 12
        for claim_index, (claim, (lines, overflow)) in enumerate(prepared_claims):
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
    has_relative_bars = layout["visuals"].get("results", {}).get("type") == "relative_bars"
    legend = ("Relative bars: control = 100. Reading arrows = order only; other icons are not quantitative."
              if has_relative_bars else
              "Arrows = reading order only. Values/units follow source claims; icons have no quantitative scale.")
    svg.insert(1, '<defs><marker id="reading-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#657786"/></marker><marker id="process-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#1b7837"/></marker></defs>')
    svg.append('<g id="legend"><text x="42" y="%d" font-size="19" fill="#586675">%s</text>' % (H - 52, esc(legend)))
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
    print("wrote %s; claims=%d empty=%d overflow=%d visuals=%s" %
          (out, len(layout["claims"]), len(layout["empty_roles"]), len(layout["overflow"]),
           ",".join(layout["visuals"])))


if __name__ == "__main__":
    main()
