#!/usr/bin/env python3
"""Build a layered, editable SVG diagram from workdir/entities_relations.json.

Layout: upstream->downstream vertical flow; entities with no incoming relations
at top, entities with no outgoing relations at bottom; same-rank entities side
by side on a grid. Output SVG keeps real <text>, semantic <g id> groups, and
<!-- src: file#span --> comments per element so every node traces to source.

Usage: build_diagram.py workdir --out /app/output/diagram.svg [--title TITLE]
"""
import argparse, html, json, math, os, sys

EDGE_STYLE = {
    "activation":  {"color": "#2166ac", "dash": None, "marker": "arrow"},
    "inhibition":  {"color": "#b2182b", "dash": "5,4", "marker": "tee"},
    "binding":     {"color": "#762a83", "dash": None, "marker": "arrow"},
    "sequence":    {"color": "#555555", "dash": None, "marker": "arrow"},
    "containment": {"color": "#1b7837", "dash": "2,3", "marker": "diamond"},
    "causality":   {"color": "#555555", "dash": "4,3", "marker": "arrow"},
}

def layout(er):
    ents = {e["id"]: e for e in er["entities"]}
    if not ents:
        return {}, []
    incoming = {eid: 0 for eid in ents}
    outgoing = {eid: 0 for eid in ents}
    by_name = {}
    for eid, e in ents.items():
        by_name.setdefault(e["text"].lower(), eid)
    edges = []
    for r in er["relations"]:
        f = by_name.get((r.get("from") or "").lower())
        t = by_name.get((r.get("to") or "").lower())
        if f and t and f != t:
            edges.append((f, t, r))
            outgoing[f] += 1; incoming[t] += 1
    # rank = longest path from a source
    rank = {eid: 0 for eid in ents}
    for _ in range(len(ents)):
        changed = False
        for f, t, _ in edges:
            if rank[t] < rank[f] + 1:
                rank[t] = rank[f] + 1; changed = True
        if not changed:
            break
    levels = {}
    for eid, rk in rank.items():
        levels.setdefault(rk, []).append(eid)
    pos = {}
    W, H, GX, GY = 190, 84, 60, 110
    for rk in sorted(levels):
        ids = sorted(levels[rk], key=lambda i: ents[i]["text"])
        row_w = (len(ids) - 1) * W
        for i, eid in enumerate(ids):
            pos[eid] = (i * W - row_w / 2, rk * GY)
    return pos, edges

def esc(s):
    return html.escape(str(s), quote=True)

def build_svg(er, pos, edges, title):
    parts = []
    maxx = max((x for x, y in pos.values()), default=0) + 200
    maxy = max((y for x, y in pos.values()), default=0) + 200
    parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(maxx)+100}" height="{int(maxy)+120}" viewBox="{-int(maxx/2)-50} -60 {int(maxx)+100} {int(maxy)+120}" font-family="Arial, Helvetica, sans-serif">')
    parts.append('<defs>')
    parts.append('<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker>')
    parts.append('<marker id="tee" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M8,1 L8,9" stroke="context-stroke" stroke-width="2"/></marker>')
    parts.append('<marker id="diamond" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M5,1 L9,5 L5,9 L1,5 z" fill="context-stroke"/></marker>')
    parts.append('</defs>')
    if title:
        parts.append(f'<text x="0" y="-30" text-anchor="middle" font-size="16" font-weight="bold">{esc(title)}</text>')
    # edges
    parts.append('<g id="edges">')
    for f, t, r in edges:
        st = EDGE_STYLE.get(r["type"], EDGE_STYLE["causality"])
        x1, y1 = pos[f]; x2, y2 = pos[t]
        src = r.get("source", {})
        parts.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} relation:{esc(r["type"])} -->')
        dash = f' stroke-dasharray="{st["dash"]}"' if st["dash"] else ""
        parts.append(f'<line x1="{x1:.0f}" y1="{y1+22:.0f}" x2="{x2:.0f}" y2="{y2-22:.0f}" stroke="{st["color"]}" stroke-width="1.8"{dash} marker-end="url(#{st["marker"]})"><title>{esc(r.get("evidence",""))}</title></line>')
    parts.append('</g>')
    # nodes (grouped, editable text)
    parts.append('<g id="nodes">')
    ents = {e["id"]: e for e in er["entities"]}
    for eid, (x, y) in pos.items():
        e = ents[eid]
        src = e.get("source", {})
        w = max(90, len(e["text"]) * 8 + 24)
        parts.append(f'<g id="node-{eid}" class="entity kind-{esc(e["kind"])}">')
        parts.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} entity:{esc(e["text"])} confidence:{e.get("confidence")} -->')
        parts.append(f'<rect x="{x-w/2:.0f}" y="{y-20:.0f}" width="{w:.0f}" height="42" rx="7" fill="#f7f7f7" stroke="#333" stroke-width="1.2"/>')
        parts.append(f'<text x="{x:.0f}" y="{y+5:.0f}" text-anchor="middle" font-size="13">{esc(e["text"])}</text>')
        parts.append('</g>')
    parts.append('</g>')
    # legend
    used = sorted({r["type"] for *_, r in edges})
    if used:
        parts.append('<g id="legend" transform="translate(0,%d)">' % int(maxy + 20))
        parts.append('<rect x="-150" y="-18" width="300" height="%d" fill="white" stroke="#bbb"/>' % (len(used) * 22 + 12))
        parts.append('<text x="0" y="0" text-anchor="middle" font-size="12" font-weight="bold">Legend</text>')
        for i, t in enumerate(used):
            st = EDGE_STYLE[t]
            yy = 24 + i * 22
            dash = f' stroke-dasharray="{st["dash"]}"' if st["dash"] else ""
            parts.append(f'<line x1="-120" y1="{yy-4}" x2="-70" y2="{yy-4}" stroke="{st["color"]}" stroke-width="2"{dash} marker-end="url(#{st["marker"]})"/>')
            parts.append(f'<text x="-55" y="{yy}" font-size="12">{esc(t)}</text>')
        parts.append('</g>')
    parts.append('</svg>')
    return "\n".join(parts)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    er = json.load(open(os.path.join(a.workdir, "entities_relations.json"), encoding="utf-8"))
    pos, edges = layout(er)
    svg = build_svg(er, pos, edges, a.title or er.get("case_id", "diagram"))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"wrote {a.out}; nodes={len(pos)} edges={len(edges)}")

if __name__ == "__main__":
    main()
