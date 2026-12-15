#!/usr/bin/env python3
"""Build a single-page editable graphical abstract from a reviewed spec."""
import argparse
import html
import hashlib
from abstract_audit import CONTROL, core_result, QUANTITY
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


def selected_claims(spec, role):
    panel = next((item for item in spec.get("panels", []) if item.get("role") == role), None)
    return [claim for claim in (panel or {}).get("claims", []) if claim.get("selected")][:4]


def problem_visual(x, y, w, h, claims):
    text = " ".join(claim.get("text", "") for claim in claims)
    cellular = bool(re.search(r"\b(?:cells?|cellular)\b|细胞", text, re.I))
    cx, cy = x + w / 2, y + 63
    parts = ['<g id="visual-problem" class="research-object">']
    if cellular:
        parts.append('<circle cx="%.1f" cy="%.1f" r="43" fill="#dcebf7" stroke="#2166ac" stroke-width="3"/>' % (cx, cy))
        parts.append('<circle cx="%.1f" cy="%.1f" r="14" fill="#9ec3df" stroke="#2166ac" stroke-width="2"/>' % (cx + 8, cy - 3))
        for dx, dy in ((-24, -15), (22, -20), (-20, 20), (25, 17)):
            parts.append('<circle cx="%.1f" cy="%.1f" r="4" fill="#6f9fc7"/>' % (cx + dx, cy + dy))
        label = 'Cultured cells' if re.search('cultured|培养', text, re.I) else 'Cells'
    else:
        parts.append('<rect x="%.1f" y="%.1f" width="86" height="86" rx="18" fill="#dcebf7" stroke="#2166ac" stroke-width="3"/>' %
                     (cx - 43, cy - 43))
        obj = re.search(r'\b(?:sensor|device|electrode|material|film|polymer|sample|cohort|battery|dataset)s?\b|传感器|材料|电池|器件|样本|数据集', text, re.I)
        label = obj[0] if obj else 'Research object'
    parts.append('<circle cx="%.1f" cy="%.1f" r="22" fill="#2166ac"/>' % (cx + 47, cy - 42))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="28" font-weight="bold" fill="white">?</text>' %
                 (cx + 47, cy - 32))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#334e5c">%s</text>' %
                 (cx, y + 130, esc(label)))
    parts.append('</g>')
    return "".join(parts), {"type": "research_object", "label": label, "visual_evidence": "object wording in problem claim"}


def methods_visual(x, y, w, h, claims):
    text = " ".join(claim.get("text", "") for claim in claims)
    conditions = ", ".join(dict.fromkeys(m[0].strip() for m in QUANTITY.finditer(text) if m[2]))
    from method_path import draw, steps
    record = steps(claims)
    if record:
        record['conditions'] = conditions
        return draw(x,y,w,record),record
    centers = [x + 48, x + w / 2, x + w - 48]
    treated = bool(re.search(r'\btreat(?:ed|ment)?\b|处理', text, re.I))
    labels = ['Sample', 'Treat', 'Readout'] if treated else ['Input', 'Method', 'Output']
    parts = ['<g id="visual-methods" class="experimental-process">']
    for index in range(2):
        parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#1b7837" stroke-width="3" marker-end="url(#process-arrow)"/>' %
                     (centers[index] + 34, y + 55, centers[index + 1] - 34, y + 55))
    for index, cx in enumerate(centers):
        parts.append('<circle cx="%.1f" cy="%.1f" r="31" fill="#edf7ef" stroke="#1b7837" stroke-width="2.5"/>' % (cx, y + 55))
        if not treated:
            parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="24" fill="#1b7837">%d</text>' % (cx, y+63, index+1))
        elif index == 0:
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
    from abstract_audit import comparison
    pairs = comparison(claims)
    if pairs:
        zero = x+w/2
        peak = max(abs(row['change']) for row in pairs)
        scale = (w/2-12)/(peak or 1)
        parts = ['<g id="visual-results" class="reported-changes">']
        for index,item in enumerate(pairs):
            cy = y+25+index*66
            value = item['change']
            color = '#2166ac' if value>=0 else '#96460b'
            length = abs(value)*scale
            parts.append('<g id="effect-%d" data-claim="%s">' % (index,esc(item['claim_id'])))
            parts.append('<text x="%.1f" y="%.1f" font-size="19" fill="#334e5c">%s</text>' % (x+2,cy,esc(item['label'])))
            parts.append('<text x="%.1f" y="%.1f" text-anchor="end" font-size="19" font-weight="bold" fill="%s">%+g%%</text>' % (x+w-2,cy,color,value))
            parts.append('<rect x="%.2f" y="%.1f" width="%.2f" height="15" fill="%s"/>' % (zero-length if value<0 else zero,cy+11,length,color))
            parts.append('<line x1="%.2f" x2="%.2f" y1="%.1f" y2="%.1f" stroke="#334e5c" stroke-width="2"/></g>' % (zero,zero,cy+6,cy+31))
        return ''.join(parts)+'</g>', {'type':'reported_changes','rows':pairs,'zero_x':zero,'scale_px_per_percent':scale}
    change, claim = core_result(claims)
    if claim is None:
        from abstract_audit import endpoints
        pair, origin = endpoints(claims)
        from abstract_audit import qualified
        label = ' → '.join(pair) if pair else ('Qualified evidence' if any(qualified(c['text']) for c in claims) else 'Source evidence')
        parts = ['<g id="visual-results" class="evidence-focus">',
                 '<circle cx="%.1f" cy="%.1f" r="36" fill="#fff0d2" stroke="#8a5a00" stroke-width="3"/>' % (x+w/2-7, y+68),
                 '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#8a5a00" stroke-width="6"/>' % (x+w/2+19,y+94,x+w/2+44,y+119),
                 '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#8a5a00">%s</text></g>' % (x+w/2,y+159,esc(label))]
        return ''.join(parts), {'type':'before_after' if pair else 'evidence_focus','values':pair,'claim_id':origin.get('id'),'source':origin.get('source')}
    if not CONTROL.search(claim['text']):
        return ('<g id="visual-results" class="signed-change"><text x="%.1f" y="%.1f" text-anchor="middle" font-weight="bold" font-size="38" fill="#8a5a00">%+g%%</text><text x="%.1f" y="%.1f" font-size="19" text-anchor="middle">Reported change</text></g>' %
                (x+w/2, y+70, change, x+w/2, y+111)), {'type':'signed_change','change_percent':change,'source':claim['source'],'claim_id':claim['id']}
    treated = 100.0 + change
    maximum = max(100.0, treated, 1.0)
    baseline = y + 150
    scale = 110.0 / maximum
    values = [("Reference", 100.0, "#8a9aa8"), ("Observed", treated, "#e08214")]
    parts = ['<g id="visual-results" class="relative-bars">',
             '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#8a5a00">Relative index</text>' %
             (x + w / 2, y + 8)]
    for index, (label, value, color) in enumerate(values):
        bx = x + w * (0.25 + index * 0.50) - 29
        height = value * scale
        parts.append('<rect x="%.1f" y="%.1f" width="58" height="%.1f" fill="%s"/>' %
                     (bx, baseline - height, height, color))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#334e5c">%g</text>' %
                     (bx + 29, baseline - height - 8, value))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#334e5c">%s</text>' %
                     (bx + 29, baseline + 23, esc(label)))
    parts.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#657786" stroke-width="1.5"/>' %
                 (x + 30, baseline, x + w - 30, baseline))
    parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#8a5a00">Change %+.4g%%</text>' %
                 (x + w / 2, baseline + 47, change))
    parts.append('</g>')
    return "".join(parts), {"type": "relative_bars", "control": 100.0, "treatment": treated,
                            "change_percent": change, "source": claim.get("source"), "claim_id": claim.get("id")}


def conclusion_visual(x, y, w, h, claims):
    from abstract_audit import qualified
    wording = ' '.join(c['text'] for c in claims)
    bounded = qualified(wording) or re.search(r'suggest|candidate|limited|potential|提示|候选|局限',wording,re.I)
    label = 'Interpret with care' if bounded else 'Scope of evidence'
    symbol = ('<text x="%.1f" y="%.1f" text-anchor="middle" fill="#762a83" font-size="42">?</text>' % (x+w/2,y+72)) if bounded else ''
    cx, cy = x + w / 2, y + 58
    return "".join([
        '<g id="visual-conclusion" class="evidence-scope">',
        '<circle cx="%.1f" cy="%.1f" r="43" fill="#f5edf7" stroke="#762a83" stroke-width="3"/>' % (cx, cy),
        symbol or '<path d="M %.1f %.1f L %.1f %.1f L %.1f %.1f" fill="none" stroke="#762a83" stroke-width="5"/>' %
        (cx - 20, cy, cx - 4, cy + 16, cx + 24, cy - 22),
        '<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" fill="#762a83">%s</text>' %
        (cx, y + 124, label),
        '</g>',
    ]), {'type':'evidence_scope','label':label}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    with open(os.path.join(args.workdir, "abstract_spec.json"), encoding="utf-8") as f:
        spec = json.load(f)
    canvas = spec.get("canvas") or {"width": 1280, "height": 720}
    W, H = int(canvas.get("width", 1280)), int(canvas.get("height", 720))
    zh = spec.get('language')=='zh'
    title = spec.get('title') or ('图形摘要' if zh else 'Graphical abstract')
    columns = 4 if W >= 1215 else 2 if W >= 620 else 1
    W = max(345, W)
    title_limit = max(14, int((W - 70) / 17))
    title_lines, title_overflow = wrap(title, limit=title_limit, max_lines=6)
    role_layouts = {}
    minimum_height = 440 if columns < 4 else 520
    max_panel_h = minimum_height
    for role in ("problem", "methods", "results", "conclusion"):
        claims = selected_claims(spec, role)
        visual_h = 215 if role == 'results' else 195 if role == 'methods' else 150
        prepared = [(claim, wrap(claim.get('text',''), limit=18, max_lines=12)) for claim in claims]
        content_h = sum(max(74, 30 + 24 * len(lines)) + 16 for _, (lines, _) in prepared) - (16 if prepared else 0)
        panel_h = max(minimum_height, 80 + visual_h + 12 + content_h + 18) if claims else minimum_height
        role_layouts[role] = {"visual_h": visual_h, "prepared": prepared, "panel_h": panel_h}
        max_panel_h = max(max_panel_h, panel_h)
    origin = 112 + max(0,len(title_lines)-2)*31
    gap = 25
    rows = 4 // columns
    H = max(H, origin + rows*max_panel_h + (rows-1)*gap + 100)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">' % (W, H, W, H)]
    svg.append('<title>%s</title>' % esc(title))
    svg.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    svg.append('<g id="title"><text x="%d" y="34" text-anchor="middle" font-size="28" font-weight="bold">' % (W // 2))
    for line_index, line in enumerate(title_lines):
        svg.append('<tspan x="%d" dy="%d">%s</tspan>' % (W // 2, 0 if line_index == 0 else 31, esc(line)))
    svg.append('</text></g>')
    layout = {"case_id": spec.get("case_id"), "reviewed": bool(spec.get("reviewed")),
              "canvas": {"width": W, "height": H}, "panels": [], "claims": [], "visuals": {},
              "overflow": [{"panel": "title", "claim": "title"}] if title_overflow else [],
              "empty_roles": [], "reading_order": ["problem", "methods", "results", "conclusion"]}
    panel_w = 285
    start_x = int((W - (panel_w * columns + gap * (columns-1))) / 2)
    for index, role in enumerate(("problem", "methods", "results", "conclusion")):
        claims = selected_claims(spec, role)
        if not claims:
            layout["empty_roles"].append(role)
        visual_h = role_layouts[role]["visual_h"]
        prepared_claims = role_layouts[role]["prepared"]
        panel_h = role_layouts[role]["panel_h"]
        x = start_x + (index % columns) * (panel_w + gap)
        panel_y = origin + (index // columns) * (max_panel_h + gap)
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
        if (index+1) % columns:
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
            if zh:
                terms={'Reference':'参照','Observed':'观测','Relative index':'相对指数','Reported change':'报告变化','Scope of evidence':'证据范围','Interpret with care':'谨慎解读','Source evidence':'原始证据','Qualified evidence':'限定性证据','Research object':'研究对象','Cultured cells':'培养细胞','Cells':'细胞','Input':'输入','Method':'方法','Output':'输出','Sample':'样本','Treat':'处理','Readout':'检测'}
                for en,cn in terms.items():
                    visual_svg=visual_svg.replace('>'+en+'</text>', '>'+cn+'</text>')
                visual_svg=visual_svg.replace('>Change ', '>变化 ')
                if 'label' in visual_record:visual_record['label']=terms.get(visual_record['label'],visual_record['label'])
                if visual_record.get('type')=='experimental_process':visual_record['stages']=[terms.get(k,k) for k in visual_record['stages']]
            svg.append(visual_svg)
            visual_record['claim_ids'] = [c['id'] for c in claims]
            layout['visuals'][role] = visual_record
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
    legend = 'Index: reference = 100. Other icons: schematic.' if has_relative_bars else 'Icons: schematic. Arrows: reading order.'
    if layout['visuals'].get('results',{}).get('type')=='reported_changes':
        legend = 'Change (%): left of zero = decrease; right = increase. Length uses a common scale.'
    svg.insert(1, '<defs><marker id="reading-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#657786"/></marker><marker id="process-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#1b7837"/></marker></defs>')
    if zh:
        legend='相对指数：参照值为100。其他图标为示意。' if has_relative_bars else '图标为示意，面板间箭头表示阅读顺序。'
        if layout['visuals'].get('results',{}).get('type')=='reported_changes':
            legend='变化率（%）：零线左侧为降低，右侧为提高；各条共用同一比例尺。'
    svg.append('<g id="legend">')
    for index, line in enumerate(wrap(legend,limit=max(20,int((W-48)/11)),max_lines=3)[0]):
        svg.append('<text x="24" y="%d" font-size="19" fill="#586675">%s</text>' % (H-69+index*24,esc(line)))
    svg.append('</g></svg>')
    out = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(svg))
    layout['svg_sha256'] = hashlib.sha256('\n'.join(svg).encode('utf8')).hexdigest()
    layout_path = os.path.splitext(out)[0] + "_layout.json"
    with open(layout_path, "w", encoding="utf-8") as f:
        json.dump(layout, f, ensure_ascii=False, indent=2)
    print("wrote %s; claims=%d empty=%d overflow=%d visuals=%s" %
          (out, len(layout["claims"]), len(layout["empty_roles"]), len(layout["overflow"]),
           ",".join(layout["visuals"])))


if __name__ == "__main__":
    main()
