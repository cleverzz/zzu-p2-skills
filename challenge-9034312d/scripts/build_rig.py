#!/usr/bin/env python3
"""Build rig/flow/route SVG from rig_structure.json.

Modes:
  flow:     numbered steps as boxes in appearance order; sequence edges; loop
            edges (back direction or to earlier step) routed on the right;
            terminal node when hints.terminal
  apparatus: parts as boxes; connection edges with direction arrows; no
            inferred edges drawn (they are listed in validation instead)
  route:    phases/steps as horizontal swimlane with milestone diamonds
Every element carries a <!-- src --> comment; real <text>; grouped <g>.
Also writes rig_layout.json (structure audit: order, loops, dangling).
"""
import argparse, html, json, os, sys, textwrap

def esc(s): return html.escape(str(s), quote=True)

def build_flow(st, pos_of_name):
    pass  # replaced by main flow below

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir"); ap.add_argument("--outdir", required=True)
    ap.add_argument("--mode", choices=["flow", "apparatus", "route"], default=None)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    st = json.load(open(os.path.join(a.workdir, "rig_structure.json"), encoding="utf-8"))
    mode = a.mode
    if mode is None:
        mode = "flow" if st["steps"] else "apparatus"

    W, H, GX, GY = 230, 76, 90, 105
    parts = {p["name"]: p for p in st["parts"]}
    route_phases = []
    if mode == "route":
        raw_phases = st.get("phases") or [
            {"id": "phase%d" % (i + 1), "name": "Phase %s" % s["n"], "goal": s["text"],
             "source": s.get("source", {})} for i, s in enumerate(st["steps"])]
        for i, phase in enumerate(raw_phases):
            item = dict(phase)
            item["id"] = str(item.get("id") or "phase%d" % (i + 1))
            item["name"] = item.get("name") or "Phase %d" % (i + 1)
            item["goal"] = item.get("goal") or item.get("text") or ""
            item["methods"] = item.get("methods") or []
            if isinstance(item["methods"], str):
                item["methods"] = [item["methods"]]
            milestones = item.get("milestones") or ([item["milestone"]] if item.get("milestone") else [])
            item["milestones"] = [milestones] if isinstance(milestones, str) else milestones
            route_phases.append(item)
    node_names, pos = [], {}

    seq_edges = [e for e in st["edges"] if e["kind"] == "sequence"]
    conn_edges = [e for e in st["edges"] if e["kind"] == "pipe"]

    parallel_groups = []
    if mode == "flow":
        order = sorted({s["n"] for s in st["steps"]}) or list(range(1, len(st["steps"]) + 1))
        name_of = {}
        for s in st["steps"]:
            name_of.setdefault(s["n"], f"step{s['n']}")
        for i, n in enumerate(order):
            node_names.append((name_of[n], f"步骤 {n}", [s for s in st["steps"] if s["n"] == n][0].get("source", {})))
        if st["structure_hints"].get("terminal"):
            node_names.append(("END", "结束/终止", {}))
        parallel_groups = st.get("parallel_groups") or []
        group_of = {}
        for group in parallel_groups:
            for nm in group:
                group_of[nm] = group
        current_y, index = 70, 0
        while index < len(node_names):
            nm = node_names[index][0]
            group = group_of.get(nm)
            if group:
                present = [name for name in group if any(name == item[0] for item in node_names)]
                for gi, name in enumerate(present):
                    pos[name] = ((gi - (len(present) - 1) / 2.0) * W * 0.9, current_y)
                index += len(present)
            else:
                pos[nm] = (0, current_y)
                index += 1
            current_y += GY
        y_of = {nm: y for nm, (x, y) in pos.items()}
        parallel_sets = [set(group) for group in parallel_groups if len(group) > 1]
        parallel_lookup = {name: group for group in parallel_sets for name in group}
        flow_seq_edges = []
        for edge in seq_edges:
            same_group = edge["from"] in parallel_lookup and edge["to"] in parallel_lookup and \
                parallel_lookup[edge["from"]] is parallel_lookup[edge["to"]]
            if not same_group:
                flow_seq_edges.append(edge)
        ordered_steps = [name for name, _label, _source in node_names if name != "END"]
        for group in parallel_sets:
            members = [name for name in ordered_steps if name in group]
            if not members:
                continue
            first = ordered_steps.index(members[0])
            last = ordered_steps.index(members[-1])
            previous = ordered_steps[first - 1] if first > 0 else None
            following = ordered_steps[last + 1] if last + 1 < len(ordered_steps) else None
            source = next((item[2] for item in node_names if item[0] == members[0]), {})
            if previous:
                for member in members:
                    flow_seq_edges.append({"from": previous, "to": member, "kind": "sequence",
                                           "direction": "forward", "verb": "parallel branch",
                                           "inferred": False, "source": source})
            if following:
                for member in members:
                    flow_seq_edges.append({"from": member, "to": following, "kind": "sequence",
                                           "direction": "forward", "verb": "parallel merge",
                                           "inferred": False, "source": source})
        unique_flow_seq, seen_flow_seq = [], set()
        for edge in flow_seq_edges:
            key = (edge.get("from"), edge.get("to"), edge.get("kind"))
            if key not in seen_flow_seq:
                seen_flow_seq.add(key)
                unique_flow_seq.append(edge)
        flow_seq_edges = unique_flow_seq
        # map pipe connections onto steps via part mentions, then classify loops
        def steps_mentioning(name):
            return [nm for nm, label, _ in node_names
                    if nm != "END" and any(name in s["text"] or name == s["text"]
                                            for s in st["steps"] if f"step{s['n']}" == nm)]
        flow_pipe = []
        for e in conn_edges:
            fa = steps_mentioning(e["from"]); fb = steps_mentioning(e["to"])
            if fa and fb and fa[0] != fb[0]:
                flow_pipe.append({"from": fa[0], "to": fb[0], "kind": "flow",
                                  "direction": e.get("direction", "unspecified"),
                                  "verb": e.get("verb"), "inferred": e.get("inferred", False),
                                  "source": e.get("source", {}), "via": [e["from"], e["to"]]})
        loop_edges, normal_edges = [], []
        for e in flow_seq_edges + flow_pipe:
            if e["from"] in y_of and e["to"] in y_of and y_of[e["to"]] < y_of[e["from"]]:
                loop_edges.append(e)
            elif e.get("direction") == "back" and e["from"] in y_of and e["to"] in y_of:
                loop_edges.append(e)
            else:
                normal_edges.append(e)
    elif mode == "apparatus":
        names = list(parts.keys())
        for i, nm in enumerate(names):
            pos[nm] = ((i % 3) * W - W, (i // 3) * GY + 70)
        normal_edges = [e for e in conn_edges if e["from"] in parts and e["to"] in parts]
        loop_edges = [e for e in normal_edges if e.get("direction") == "back"]
        normal_edges = [e for e in normal_edges if e.get("direction") != "back"]
    else:
        count = len(route_phases)
        for i, phase in enumerate(route_phases):
            pos[phase["id"]] = ((i - (count - 1) / 2.0) * W, 120)
        phase_ids = set(pos)
        normal_edges = [e for e in st["edges"] if e.get("kind") == "depends_on" and
                        e.get("from") in phase_ids and e.get("to") in phase_ids]
        if not normal_edges:
            for left, right in zip(route_phases, route_phases[1:]):
                normal_edges.append({"from": left["id"], "to": right["id"], "kind": "depends_on",
                                     "direction": "forward", "verb": "stage order", "inferred": False,
                                     "source": right.get("source", {})})
        loop_edges = []

    maxy = max(y for x, y in pos.values()) + 320 if pos else 400
    maxx = max(abs(x) for x, y in pos.values()) + 320 if pos else 300
    w, h = int(2 * maxx), int(maxy + 240)

    s = []
    s.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{-int(maxx)} 0 {w} {h}" font-family="Microsoft YaHei, Noto Sans CJK SC, Arial, Helvetica, sans-serif">')
    s.append('<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker>'
             '<marker id="tee2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M8,1 L8,9" stroke="context-stroke" stroke-width="2"/></marker></defs>')
    if a.title:
        s.append(f'<text x="0" y="26" text-anchor="middle" font-size="16" font-weight="bold">{esc(a.title)}</text>')

    # edges
    s.append('<g id="edges">')
    def edge_line(x1, y1, x2, y2, e, color="#555", dash=None, marker="arr"):
        src = e.get("source", {})
        dm = f' stroke-dasharray="{dash}"' if dash else ""
        verb = esc(e.get("verb", ""))
        d = esc(e.get("direction", ""))
        s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} kind:{esc(e["kind"])} direction:{d} inferred:{e.get("inferred")} -->')
        s.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" stroke="{color}" stroke-width="1.8"{dm} marker-end="url(#{marker})"><title>{verb}</title></line>')
    for e in normal_edges:
        if e["from"] in pos and e["to"] in pos:
            (x1, y1), (x2, y2) = pos[e["from"]], pos[e["to"]]
            color = "#2166ac" if e.get("direction") == "forward" else "#b2182b" if e.get("direction") == "back" else "#555"
            if mode == "route":
                edge_line(x1 + 102, y1 - 20, x2 - 102, y2 - 20, e, color)
            else:
                edge_line(x1, y1 + 24 if y2 > y1 else y1 - 24, x2, y2 - 24 if y2 > y1 else y2 + 24, e, color)
    for e in loop_edges:  # right-side bezier
        if e["from"] in pos and e["to"] in pos:
            (x1, y1), (x2, y2) = pos[e["from"]], pos[e["to"]]
            xmid = max(abs(x1), abs(x2)) + 110
            src = e.get("source", {})
            s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} loop-back -->')
            s.append(f'<path d="M {x1:.0f} {y1+24:.0f} C {xmid:.0f} {y1+24:.0f}, {xmid:.0f} {y2-24:.0f}, {x2:.0f} {y2-24:.0f}" fill="none" stroke="#b2182b" stroke-width="1.6" stroke-dasharray="6,4" marker-end="url(#arr)"><title>{esc(e.get("verb","回流"))} (loop)</title></path>')
    s.append('</g>')

    # nodes
    s.append('<g id="nodes">')
    if mode == "flow":
        text_of = {nm: label for nm, label, _ in node_names}
        src_of = {nm: src for nm, _, src in node_names}
    elif mode == "apparatus":
        text_of = {nm: p["name"] for nm, p in parts.items()}
        src_of = {nm: p.get("source", {}) for nm, p in parts.items()}
    else:
        text_of = {p["id"]: p["name"] for p in route_phases}
        src_of = {p["id"]: p.get("source", {}) for p in route_phases}
    route_by_id = {p["id"]: p for p in route_phases}
    route_overflow = []
    for nm, (x, y) in pos.items():
        src = src_of.get(nm, {})
        label = text_of.get(nm, nm)
        bw = max(110, len(label) * 9 + 30)
        s.append(f'<g id="node-{esc(nm)}" class="unit">')
        s.append(f'<!-- src: {esc(src.get("file","?"))}#{src.get("span","?")} node:{esc(label)} -->')
        if nm == "END":
            s.append(f'<rect x="{x-bw/2:.0f}" y="{y-20:.0f}" width="{bw:.0f}" height="40" rx="20" fill="#fee" stroke="#b2182b" stroke-width="1.4"/>')
        elif mode == "route":
            phase = route_by_id[nm]
            all_name_lines = textwrap.wrap(label, width=20) or [label]
            name_lines = all_name_lines[:3]
            if len(all_name_lines) > 3:
                route_overflow.append({"phase": nm, "field": "name"})
            all_goal_lines = textwrap.wrap("Goal: " + str(phase.get("goal", "")), width=24)
            goal_lines = all_goal_lines[:3]
            if len(all_goal_lines) > 3:
                route_overflow.append({"phase": nm, "field": "goal"})
            method_lines = []
            if phase.get("methods"):
                all_method_lines = textwrap.wrap("Methods: " + "; ".join(map(str, phase["methods"])), width=25)
                method_lines = all_method_lines[:2]
                if len(all_method_lines) > 2:
                    route_overflow.append({"phase": nm, "field": "methods"})
            milestones = [str(item) for item in (phase.get("milestones") or [])]
            extra = 16 * max(0, len(name_lines) - 2) + 15 * max(0, len(goal_lines) - 2) + \
                (14 if method_lines else 0) + 24 * max(0, len(milestones) - 1)
            s.append(f'<rect x="{x-105:.0f}" y="{y-52:.0f}" width="210" height="{172+extra}" rx="8" fill="#f4f6f8" stroke="#2166ac" stroke-width="1.4"/>')
            for j, line in enumerate(name_lines):
                s.append(f'<text x="{x:.0f}" y="{y-30+16*j:.0f}" text-anchor="middle" font-size="13" font-weight="bold">{esc(line)}</text>')
            goal_y = y + 5 + 16 * max(0, len(name_lines) - 2)
            for j, line in enumerate(goal_lines):
                s.append(f'<text x="{x-94:.0f}" y="{goal_y+15*j:.0f}" font-size="11">{esc(line)}</text>')
            method_y = y + 53 + 16 * max(0, len(name_lines) - 2) + 15 * max(0, len(goal_lines) - 2)
            for j, line in enumerate(method_lines):
                s.append(f'<text x="{x-94:.0f}" y="{method_y+14*j:.0f}" font-size="10" fill="#586675">{esc(line)}</text>')
            if milestones:
                milestone_y = y + 86 + extra - 24 * max(0, len(milestones) - 1)
                for milestone_index, milestone_text in enumerate(milestones):
                    current_y = milestone_y + milestone_index * 24
                    s.append(f'<path d="M {x:.0f} {current_y-8:.0f} L {x+8:.0f} {current_y:.0f} L {x:.0f} {current_y+8:.0f} L {x-8:.0f} {current_y:.0f} z" fill="#e08214"/>')
                    milestone_lines = textwrap.wrap(milestone_text, width=22)
                    if len(milestone_lines) > 1:
                        route_overflow.append({"phase": nm, "field": "milestone", "index": milestone_index})
                    s.append(f'<text x="{x+16:.0f}" y="{current_y+4:.0f}" font-size="10">{esc(milestone_lines[0] if milestone_lines else milestone_text)}</text>')
        else:
            s.append(f'<rect x="{x-bw/2:.0f}" y="{y-22:.0f}" width="{bw:.0f}" height="44" rx="6" fill="#f4f6f8" stroke="#333" stroke-width="1.2"/>')
        if mode != "route":
            s.append(f'<text x="{x:.0f}" y="{y+5:.0f}" text-anchor="middle" font-size="13">{esc(label)}</text>')
        s.append('</g>')
    s.append('</g>')

    # legend
    s.append(f'<g id="legend" transform="translate(0,{int(maxy)+40})"><rect x="-220" y="-18" width="440" height="96" fill="white" stroke="#bbb"/>')
    s.append('<text x="0" y="0" text-anchor="middle" font-size="12" font-weight="bold">Legend</text>')
    if mode == "route":
        s.append('<line x1="-190" y1="20" x2="-150" y2="20" stroke="#2166ac" stroke-width="2" marker-end="url(#arr)"/><text x="-135" y="24" font-size="11">stage dependency / appearance order</text>')
        s.append('<path d="M -170 36 L -160 46 L -170 56 L -180 46 z" fill="#e08214"/><text x="-135" y="50" font-size="11">source-backed milestone (only when stated)</text>')
        s.append('<text x="-190" y="70" font-size="11">Stage goals and methods retain their source spans in rig_structure.json.</text>')
    else:
        s.append('<line x1="-190" y1="18" x2="-150" y2="18" stroke="#2166ac" stroke-width="2" marker-end="url(#arr)"/><text x="-135" y="22" font-size="11">forward flow / sequence</text>')
        s.append('<line x1="-190" y1="40" x2="-150" y2="40" stroke="#b2182b" stroke-width="2" stroke-dasharray="6,4" marker-end="url(#arr)"/><text x="-135" y="44" font-size="11">recycle / loop back</text>')
        s.append('<line x1="-190" y1="62" x2="-150" y2="62" stroke="#555" stroke-width="2" marker-end="url(#arr)"/><text x="-135" y="66" font-size="11">connection (direction unspecified)</text>')
    s.append('</g></svg>')

    with open(os.path.join(a.outdir, "rig.svg"), "w", encoding="utf-8") as f:
        f.write("\n".join(s))
    audit = {"mode": mode,
             "step_numbers": [s2["n"] for s2 in st["steps"]],
             "loop_edges": [(e["from"], e["to"]) for e in loop_edges],
             "parallel_groups": parallel_groups,
             "parallel_layout": bool(parallel_groups),
             "positions": pos,
             "route_layout": "stage_columns_with_source_backed_milestones" if mode == "route" else None,
             "route_phases": [{"id": p["id"], "name": p["name"], "goal": p["goal"],
                               "methods": p["methods"], "milestones": p["milestones"],
                               "source": p.get("source", {})} for p in route_phases],
             "missing_milestones": [p["id"] for p in route_phases if not p.get("milestones")],
             "route_overflow": route_overflow,
             "n_nodes": len(pos), "n_edges": len(normal_edges) + len(loop_edges)}
    with open(os.path.join(a.outdir, "rig_layout.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)
    print(f"wrote rig.svg mode={mode} nodes={len(pos)} loops={len(loop_edges)}")

if __name__ == "__main__":
    main()
