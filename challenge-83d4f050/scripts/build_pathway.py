#!/usr/bin/env python3
"""Build compartment-aware pathway SVG from entities_relations.json.

Features:
  - vertical flow top->bottom; compartments as background bands when keywords found
  - gene entities in italic, proteins roman (per bio_lexicon style)
  - modification labels (P / Ub) as small circles on edges
  - feedback edges (target is an ancestor) rerouted as right-side bezier, counted
  - legend lists every interaction type actually used + feedback note
Output: outdir/pathway.svg (+ pathway_layout.json geometry for audit)
"""
import argparse, html, json, math, os, sys

def esc(s): return html.escape(str(s), quote=True)

def assign_compartments(er, lex):
    comp = {}
    for name, kws in lex["compartments"].items():
        comp[name] = kws
    def comp_of(entity, relations):
        text = entity["text"].lower()
        joined = " ".join(r.get("evidence", "") for r in relations
                          if r.get("from") == entity["text"] or r.get("to") == entity["text"]).lower()
        blob = text + " " + joined
        for name, kws in comp.items():
            if any(k.lower() in blob for k in kws):
                # avoid '核'/'膜' substring false hits on long english names only
                return name
        return "cytoplasm"
    return {e["id"]: comp_of(e, er["relations"]) for e in er["entities"]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--outdir", required=True)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    lex = json.load(open(os.path.join(os.path.dirname(__file__), "..", "resources", "bio_lexicon.json"), encoding="utf-8"))
    er = json.load(open(os.path.join(a.workdir, "entities_relations.json"), encoding="utf-8"))
    ents = {e["id"]: e for e in er["entities"]}
    styles = lex["edge_render"]; colors = lex["style"]["colors"]

    comp_of = assign_compartments(er, lex)
    comp_rank = {"extracellular": 0, "membrane": 1, "cytoplasm": 2, "nucleus": 3}
    comp_present = sorted(set(comp_of.values()), key=lambda c: comp_rank.get(c, 2))

    # ranks within compartment via topological order on forward edges
    by_name = {e["text"].lower(): eid for eid, e in ents.items()}
    edges = []
    for r in er["relations"]:
        f = by_name.get((r.get("from") or "").lower())
        t = by_name.get((r.get("to") or "").lower())
        if f and t and f != t:
            edges.append({"f": f, "t": t, "r": r})
    rank = {eid: 0 for eid in ents}
    for _ in range(len(ents)):
        changed = False
        for ed in edges:
            if rank[ed["t"]] < rank[ed["f"]] + 1 and r_direction(ed["r"]) == "forward":
                rank[ed["t"]] = rank[ed["f"]] + 1; changed = True
        if not changed: break
    # ancestors for feedback detection (excluding the edge under test)
    def ancestors(eid, skip):
        anc, stack = set(), [eid]
        while stack:
            x = stack.pop()
            for ed in edges:
                if ed is skip:
                    continue
                if ed["t"] == x and ed["f"] not in anc:
                    anc.add(ed["f"]); stack.append(ed["f"])
        return anc
    for ed in edges:
        # feedback iff the target can already reach the source via other edges
        if r_direction(ed["r"]) == "forward" and ed["t"] in ancestors(ed["f"], ed):
            ed["feedback"] = True

    # layout: y from compartment + inner rank; x spread per level
    BW, BH, GX, GY = 200, 90, 70, 120
    ybase = {c: i * 260 for i, c in enumerate(comp_present)}
    levels = {}
    for eid, e in ents.items():
        c = comp_of[eid]
        levels.setdefault((c, rank[eid]), []).append(eid)
    pos = {}
    for (c, rk), ids in levels.items():
        ids = sorted(ids, key=lambda i: ents[i]["text"])
        row_w = (len(ids) - 1) * BW
        for i, eid in enumerate(ids):
            pos[eid] = (i * BW - row_w / 2, ybase[c] + rk * GY)
    maxy = max(ybase.values(), default=0) + 400
    maxx = max(abs(x) for x, y in pos.values()) + 300 if pos else 300

    s = []
    s.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(2*maxx)}" height="{int(maxy+200)}" viewBox="{-int(maxx)} 0 {int(2*maxx)} {int(maxy+200)}" font-family="Arial, Helvetica, sans-serif">')
    s.append('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker>'
             '<marker id="tee" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M8,1 L8,9" stroke="context-stroke" stroke-width="2"/></marker>'
             '<marker id="both" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>')
    if a.title:
        s.append(f'<text x="0" y="24" text-anchor="middle" font-size="16" font-weight="bold">{esc(a.title)}</text>')
    # compartment bands
    s.append('<g id="compartments">')
    for ci, c in enumerate(comp_present):
        y0 = ybase[c] - 60
        band = "#f4f6f8" if ci % 2 == 0 else "#fdfdfd"
        s.append(f'<rect x="{-int(maxx-20)}" y="{y0}" width="{int(2*maxx-40)}" height="230" fill="{band}" stroke="#ccc" stroke-dasharray="6,4"/>')
        s.append(f'<text x="{-int(maxx-30)}" y="{y0+20}" font-size="12" fill="#666">{esc(c)}</text>')
    s.append('</g>')
    # edges
    s.append('<g id="edges">')
    crossings = 0
    for ed in edges:
        st = styles.get(ed["r"]["type"], styles["other"])
        col = colors.get(ed["r"]["type"], "#999")
        x1, y1 = pos[ed["f"]]; x2, y2 = pos[ed["t"]]
        src = ed["r"].get("source", {})
        lab = st.get("label")
        dash = f' stroke-dasharray="{st["dash"]}"' if st["dash"] else ""
        marker = st["marker"] if st["marker"] != "both" else "arrow"
        if ed.get("feedback"):
            xmid = max(abs(x1), abs(x2)) + 90
            path = f'M {x1:.0f} {y1+24:.0f} C {xmid:.0f} {y1+24:.0f}, {xmid:.0f} {y2-24:.0f}, {x2:.0f} {y2-24:.0f}'
            s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} feedback -->')
            s.append(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="1.6"{dash} marker-end="url(#{marker})"><title>{esc(ed["r"].get("evidence",""))} (feedback)</title></path>')
        else:
            s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} type:{esc(ed["r"]["type"])} strength:{esc(ed["r"].get("evidence_strength","reported"))} -->')
            s.append(f'<line x1="{x1:.0f}" y1="{y1+24:.0f}" x2="{x2:.0f}" y2="{y2-24:.0f}" stroke="{col}" stroke-width="1.8"{dash} marker-end="url(#{marker})"><title>{esc(ed["r"].get("evidence",""))}</title></line>')
        if lab:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            s.append(f'<circle cx="{mx:.0f}" cy="{my:.0f}" r="8" fill="white" stroke="{col}"/><text x="{mx:.0f}" y="{my+3:.0f}" text-anchor="middle" font-size="9">{lab}</text>')
    s.append('</g>')
    # nodes
    s.append('<g id="nodes">')
    for eid, (x, y) in pos.items():
        e = ents[eid]
        src = e.get("source", {})
        italic = ' font-style="italic"' if e.get("kind_detail") == "gene" and lex["style"]["gene_font_style"] == "italic" else ""
        w = max(96, len(e["text"]) * 8 + 26)
        shape = "ellipse" if e.get("kind_detail") == "protein" else "rect"
        s.append(f'<g id="node-{eid}" class="entity {esc(e.get("kind_detail","unspecified"))}">')
        s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} entity:{esc(e["text"])} aliases:{esc(",".join(e.get("aliases",[])))} -->')
        if shape == "ellipse":
            s.append(f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="{w/2:.0f}" ry="24" fill="#fff7e6" stroke="#333" stroke-width="1.2"/>')
        else:
            s.append(f'<rect x="{x-w/2:.0f}" y="{y-22:.0f}" width="{w:.0f}" height="44" rx="8" fill="#eef4fb" stroke="#333" stroke-width="1.2"/>')
        s.append(f'<text x="{x:.0f}" y="{y+4:.0f}" text-anchor="middle" font-size="13"{italic}>{esc(e["text"])}</text>')
        if e.get("aliases"):
            s.append(f'<text x="{x:.0f}" y="{y+20:.0f}" text-anchor="middle" font-size="8" fill="#888">aka {esc(", ".join(e["aliases"]))}</text>')
        s.append('</g>')
    s.append('</g>')
    # legend
    used = sorted({ed["r"]["type"] for ed in edges})
    n_fb = sum(1 for ed in edges if ed.get("feedback"))
    lh = (len(used) + (1 if n_fb else 0)) * 22 + 30
    s.append(f'<g id="legend" transform="translate(0,{int(maxy)+20})"><rect x="-160" y="-18" width="320" height="{lh}" fill="white" stroke="#bbb"/>')
    s.append('<text x="0" y="0" text-anchor="middle" font-size="12" font-weight="bold">Legend</text>')
    for i, t in enumerate(used):
        st = styles.get(t, styles["other"]); col = colors.get(t, "#999")
        yy = 24 + i * 22
        dash = f' stroke-dasharray="{st["dash"]}"' if st["dash"] else ""
        s.append(f'<line x1="-130" y1="{yy-4}" x2="-80" y2="{yy-4}" stroke="{col}" stroke-width="2"{dash} marker-end="url(#{st["marker"] if st["marker"]!="both" else "arrow"})"/>')
        s.append(f'<text x="-65" y="{yy}" font-size="12">{esc(t)}{" ("+st["label"]+")" if st.get("label") else ""}</text>')
    if n_fb:
        yy = 24 + len(used) * 22
        s.append(f'<text x="-130" y="{yy}" font-size="11" fill="#666">feedback loop edges rerouted on the right: {n_fb}</text>')
    s.append('</g></svg>')

    svg = "\n".join(s)
    with open(os.path.join(a.outdir, "pathway.svg"), "w", encoding="utf-8") as f:
        f.write(svg)
    layout = {"positions": pos, "compartments": comp_of, "feedback_edges": n_fb,
              "edges": [{"from": ents[ed["f"]]["text"], "to": ents[ed["t"]]["text"],
                         "type": ed["r"]["type"], "feedback": bool(ed.get("feedback"))} for ed in edges]}
    with open(os.path.join(a.outdir, "pathway_layout.json"), "w", encoding="utf-8") as f:
        json.dump(layout, f, ensure_ascii=False, indent=2)
    print(f'wrote pathway.svg; nodes={len(pos)} edges={len(edges)} feedback={n_fb} compartments={comp_present}')

def r_direction(r):
    return r.get("direction") or "forward"

if __name__ == "__main__":
    main()
