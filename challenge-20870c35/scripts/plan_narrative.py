#!/usr/bin/env python3
"""Plan audience fit, timing and source-linked Q&A without adding new facts."""
import argparse
import json
import os
import re


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def dump(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)


def audience_profile(audience):
    text = (audience or "").lower()
    if re.search(r"评审|评委|答辩|reviewer|committee|defen[cs]e|grant", text):
        return {
            "kind": "review",
            "prior_knowledge": "domain-literate; do not spend the limited time on textbook background",
            "emphasis": ["claim strength", "method novelty", "controls", "limitations"],
            "likely_challenge": "whether the visible evidence supports the strength of each claim",
        }
    if re.search(r"组会|合作|collaborat|group meeting|progress|团队", text):
        return {
            "kind": "progress",
            "prior_knowledge": "shared project context; explain only decisions needed to follow the work",
            "emphasis": ["experimental sequence", "current evidence", "risks", "next decisions"],
            "likely_challenge": "what is established, what remains uncertain and what should happen next",
        }
    if re.search(r"公众|科普|lay|public|非专业|本科生|undergraduate", text):
        return {
            "kind": "broad",
            "prior_knowledge": "limited specialist background; define each necessary term at first use",
            "emphasis": ["research problem", "one key result", "practical meaning", "uncertainty"],
            "likely_challenge": "why the study matters and which conclusions are not yet justified",
        }
    return {
        "kind": "peer",
        "prior_knowledge": "peer researchers; retain conditions, comparators, units and limitations",
        "emphasis": ["research gap", "experimental logic", "quantitative evidence", "boundaries"],
        "likely_challenge": "whether methods and numerical results justify the conclusion",
    }


def role_question(role, chinese):
    questions = {
        "problem": ("这项研究要解决的具体缺口是什么？", "What exact gap does this study address?"),
        "problem_methods": ("为什么这个方法能检验所提出的问题？", "Why can this method test the stated question?"),
        "methods": ("关键对照、条件和实验顺序是什么？", "What are the key controls, conditions and experimental sequence?"),
        "results": ("这个结果最强的证据是什么，数字和单位是否完整？", "What is the strongest evidence for this result, including numbers and units?"),
        "conclusion": ("哪些表述是数据直接支持的，哪些仍属于解释？", "Which statements are directly supported and which remain interpretations?"),
        "conclusion_limitations": ("结论的适用边界在哪里？", "Where are the boundaries of this conclusion?"),
        "limitations": ("哪项限制最可能改变解释，后续如何检验？", "Which limitation most affects interpretation and how can it be tested?"),
    }
    pair = questions.get(role, ("这一页主张对应哪段原始证据？", "Which source passage supports this slide's claim?"))
    return pair[0] if chinese else pair[1]


from talk_design import PROFILES, design


def allocate_seconds(slides, duration, kind='peer'):
    if not duration:
        return []
    weights = []
    for slide in slides:
        role = slide.get("role")
        weights.append({"title": 0.65, "outline": 0.55, "methods": 1.15,
                        "problem_methods": 1.25, "results": 1.45,
                        "limitations": 1.05}.get(role, 1.0))
    weights = [v * PROFILES[kind][4].get(s.get('role'), 1) for v,s in zip(weights,slides)]
    total = round(float(duration)*60)
    raw = [total * weight / sum(weights) for weight in weights]
    if total < len(slides)*15:
        if total < len(slides):
            raise ValueError('Requested talk is shorter than one second per slide')
        values = [1 + int((total-len(slides))*w/sum(weights)) for w in weights]
        for i in sorted(range(len(weights)), key=lambda j: raw[j]-values[j], reverse=True)[:int(total)-sum(values)]:
            values[i] += 1
        return values
    values = [max(15, int(round(value / 5.0)) * 5) for value in raw]
    values[-1] += int(total) - sum(values)
    if values[-1] < 15:
        deficit = 15 - values[-1]
        values[-1] = 15
        for index in sorted(range(len(values) - 1), key=lambda i: values[i], reverse=True):
            movable = min(deficit, max(0, values[index] - 15))
            values[index] -= movable
            deficit -= movable
            if not deficit:
                break
    return values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workdir")
    args = parser.parse_args()
    spec_path = os.path.join(args.workdir, "deck_spec.json")
    spec = load(spec_path, {})
    if not spec.get("slides"):
        raise ValueError("run extract_story.py and review deck_spec.json before narrative planning")
    summary = load(os.path.join(args.workdir, "case_summary.json"), {})
    audience = spec.get("audience") or summary.get("audience") or "unspecified"
    duration = spec.get("duration_minutes") or summary.get("duration_minutes")
    profile = audience_profile(audience)
    chinese = bool(re.search(r"[\u4e00-\u9fff]", (summary.get("task_text") or "") + audience))

    slides = spec["slides"]
    original_positions = {id(slide): index for index, slide in enumerate(slides, 1)}
    reordered = False
    target_figures = spec.get("target_figures") or ([spec.get("target_figure")] if spec.get("target_figure") else [])
    if profile['kind'] == 'review' and len(target_figures) <= 1 and not summary.get('edit_requested') and not os.path.isfile(os.path.join(args.workdir,'deck_edit_plan.json')):
        priority = {"title": 0, "conclusion": 1, "conclusion_limitations": 1,
                    "problem": 2, "problem_methods": 3, "methods": 4,
                    "results": 5, "limitations": 6}
        ordered = sorted(enumerate(slides), key=lambda pair: (priority.get(pair[1].get("role"), 4), pair[0]))
        slides = [slide for _, slide in ordered]
        reordered = [slide.get("role") for slide in slides] != [slide.get("role") for slide in spec["slides"]]
        spec["slides"] = slides

    from audience_copy import adapt, evidence_answer, pacing
    edit = summary.get('edit_requested') or os.path.isfile(os.path.join(args.workdir,'deck_edit_plan.json'))
    for slide in slides:
        adapt(slide,profile['kind'],chinese,edit)
    timings = allocate_seconds(slides, duration, profile['kind'])
    pages, qa_items = [], []
    for index, slide in enumerate(slides, 1):
        seconds = timings[index - 1] if timings else None
        slide["planned_seconds"] = seconds
        slide["audience_emphasis"] = profile["emphasis"]
        evidence = slide.get("evidence") or []
        pages.append({
            "slide": index,
            "original_slide": original_positions[id(slide)],
            "role": slide.get("role"),
            "one_claim": slide.get("title"),
            "planned_seconds": seconds,
            "evidence": [{"file": item.get("file"), "span": item.get("span"), "role": item.get("role")}
                         for item in evidence],
            "selection_reason": "retained because it serves the %s narrative and %s audience" %
                                (profile["kind"], audience),
        })
        if slide.get("role") == "title":
            continue
        question = role_question(slide.get("role"), chinese)
        answer_points = evidence_answer(slide) or [str(item) for item in (slide.get('bullets') or [])[:2]]
        if not answer_points and slide.get("title"):
            answer_points = [slide["title"]]
        qa = {
            "id": "Q%d" % len(qa_items + [None]),
            "question": question,
            "answer_points": answer_points,
            "answer_boundary": "Use only these points; mark anything beyond the cited passages as unresolved.",
            "source_slide": index,
            "evidence": evidence,
            "backup_use": "Return to slide %d; do not improvise numbers or mechanisms." % index,
        }
        qa_items.append(qa)
        slide["qa_ids"] = [qa["id"]]

    for index, slide in enumerate(slides, 1):
        if summary.get('edit_requested') or os.path.isfile(os.path.join(args.workdir, 'deck_edit_plan.json')):
            break
        notes = re.sub(r'\s*(?:Transition: next we examine |下一页转到：).*$', '', slide.get('notes') or '').strip()
        slide['notes'] = notes
        if index == len(slides) or slide.get('role') == 'title':
            continue
        next_title = slides[index].get("title") or "the next claim"
        transition = ("下一页转到：%s。" % next_title) if chinese else ("Transition: next we examine %s." % next_title)
        if transition not in (slide.get("notes") or ""):
            slide["notes"] = ((slide.get("notes") or "").strip() + " " + transition).strip()

    spec["audience"] = audience
    spec["duration_minutes"] = duration
    spec["narrative_profile"] = profile["kind"]
    spec.setdefault("change_records", []).append({
        "operation": "audience_and_timing_plan",
        "audience": audience,
        "profile": profile["kind"],
        "claim_first_reorder": reordered,
        "scientific_text_changed": any(s.get('audience_rewrite') for s in slides),
    })
    dump(spec_path, spec)
    outline = []
    for i, slide in enumerate(slides, 1):
        outline.extend(['## %d. %s' % (i, slide.get('title','')), ''])
        outline.extend('- '+str(point) for point in slide.get('bullets') or [])
        outline.append('')
    with open(os.path.join(args.workdir, 'outline.md'), 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(outline))

    plan = {
        "case_id": spec.get("case_id"),
        "goal": "Make every on-slide claim useful to the stated audience within the allotted time.",
        "audience": audience,
        "audience_profile": profile,
        "duration_minutes": duration,
        "requested_slide_count": spec.get("requested_slide_count"),
        "narrative_order": [slide.get("role") for slide in slides],
        "claim_first_reorder": reordered,
        "total_planned_seconds": sum(timings) if timings else None,
        "pages": pages,
        "review_required": "Confirm claim-first ordering, time allocations and scientific emphasis before setting reviewed=true.",
    }
    edit = summary.get('edit_requested') or os.path.isfile(os.path.join(args.workdir,'deck_edit_plan.json'))
    design(spec, plan, qa_items, chinese, edit)
    for slide, page in zip(slides, pages):
        page['rehearsal'] = pacing(slide.get('notes'),page['planned_seconds'])
    plan['shorten_pages'] = [p['slide'] for p in pages if p['rehearsal']['status']=='shorten']
    spec['change_records'][-1]['reframed_pages'] = [p['slide'] for p in pages if p.get('selection_record')]
    dump(spec_path, spec)
    dump(os.path.join(args.workdir, 'presentation_plan.json'), plan)
    qa = {"case_id": spec.get("case_id"), "audience": audience, "items": qa_items,
          "answer_policy": "Answers are assembled only from the linked slide and its source evidence; uncertainty stays explicit."}
    dump(os.path.join(args.workdir, "qa_prep.json"), qa)
    lines = ["# Source-linked Q&A preparation", "", "Audience: %s" % audience, ""]
    for item in qa_items:
        lines += ["## %s — slide %d" % (item["id"], item["source_slide"]), "", item["question"], ""]
        lines += ["- " + point for point in item["answer_points"]]
        for link in item.get('defense_chain',[]):
            e = link['evidence']
            lines.append('- %s · p.%d — %s (`%s` %s)' % (link['role'],link['page'],e['quote'],e['file'],e['span']))
        lines += ['', item['follow_up'], item['answer_boundary'], item['backup_use'], '']
        for evidence in item["evidence"]:
            lines.append("- Source: `%s` span `%s`" % (evidence.get("file"), evidence.get("span")))
        lines.append("")
    with open(os.path.join(args.workdir, "qa_prep.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines))
    print("planned %d slides, %d Q&A items, audience=%s, seconds=%s" %
          (len(slides), len(qa_items), audience, sum(timings) if timings else "unspecified"))


if __name__ == "__main__":
    main()
