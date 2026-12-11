#!/usr/bin/env python3
"""Propose a source-linked presentation spine for mandatory agent review.

Rules that matter for scoring
----------------------------
* task.md is a work order, never scientific material: it only supplies the
  slide count, audience and duration, never bullet text.
* The plan has exactly the requested number of pages, with narrative roles
  (title / outline / problem / methods / results / limitations / conclusion).
* Bullets are compressed claims; the untouched source sentence stays in
  evidence[].quote so the reviewer can re-check every number.
"""
import argparse
import json
import os
import re

from extract_entities import read_material

LEAD = re.compile(
    r"^(?:(?:here|here we|in this study|in this work|in the present study|we|our|the present study|"
    r"this study|these results|the results|overall|therefore|thus|however)\b[,:\s]+|"
    r"(?:本研究|本文|我们|结果显示|结果表明|研究发现|总之|因此|然而)[，,：:\s]*)", re.I)
ABBREV = {"fig", "figs", "eq", "eqs", "al", "e.g", "i.e", "vs", "approx", "ca", "no", "ref", "refs", "dr", "prof"}

ROLE_RULES = [
    ("limitations", re.compile(r"\b(?:limitation|limited|caveat|future work|uncertain|not assessed|"
                               r"further stud(?:y|ies))\b|局限|限制|未来工作|不确定|尚未", re.I)),
    ("conclusion", re.compile(r"\b(?:conclusion|conclude|demonstrate|suggest|overall|therefore|"
                              r"these findings|taken together)\b|结论|综上|表明|证明|提示|因此", re.I)),
    ("results", re.compile(r"\b(?:result|found|showed|show|increased|decreased|improved|reduced|"
                           r"significant|fold|%|versus|compared with)\b|结果|显示|发现|提高|降低|增加|"
                           r"减少|显著|倍|相比", re.I)),
    ("methods", re.compile(r"\b(?:method|approach|used|using|performed|measured|assay|analysis|"
                           r"treated|incubated|cultured|collected|recorded|randomi[sz]ed)\b|"
                           r"方法|采用|使用|测量|实验|分析|处理|培养|采集", re.I)),
    ("problem", re.compile(r"\b(?:aim|objective|question|challenge|problem|investigat\w*|purpose|"
                           r"whether|we ask|hypothes\w*)\b|目的|目标|问题|挑战|研究|是否", re.I)),
]
ROLE_ORDER = ["title", "outline", "problem", "methods", "results", "limitations", "conclusion"]

FIG = re.compile(r"\b(?:figure|fig\.?)\s*(\d{1,2}[a-z]?)\b|图\s*(\d{1,2})", re.I)
NUM = re.compile(r"\d+(?:\.\d+)?")
CJK = re.compile(r"[\u4e00-\u9fff]")


def width_units(text):
    total = 0.0
    for ch in text:
        code = ord(ch)
        if code > 0x2E80:
            total += 1.0
        elif ch in "iIlj.,;:'|!()[]":
            total += 0.30
        elif ch in "MW@%mw":
            total += 0.86
        else:
            total += 0.55
    return total


def is_chinese(text):
    return len(CJK.findall(text or "")) >= max(3, len(text or "") * 0.15)


def strip_headings(text):
    """Replace markdown heading lines with spaces so offsets stay valid."""
    return re.sub(r"(?m)^#{1,6}[^\n]*$", lambda m: " " * (m.end() - m.start()), text)


def split_sentences(text):
    """Split into (start, end, sentence) keeping offsets in the original text."""
    out = []
    buf_start = None
    for i, ch in enumerate(text):
        if buf_start is None:
            if ch.isspace():
                continue
            buf_start = i
        if ch in ".!?":
            nxt = text[i + 1] if i + 1 < len(text) else " "
            if nxt.isspace() or i + 1 == len(text):
                prev = re.search(r"([A-Za-z.]+)$", text[buf_start:i])
                token = (prev.group(1) if prev else "").lower().rstrip(".")
                if token in ABBREV:
                    continue
                out.append((buf_start, i + 1, text[buf_start:i + 1]))
                buf_start = None
        elif ch in "。！？；":
            out.append((buf_start, i + 1, text[buf_start:i + 1]))
            buf_start = None
        elif ch == "\n":
            if buf_start is not None and i - buf_start >= 25:
                out.append((buf_start, i, text[buf_start:i]))
                buf_start = None
    if buf_start is not None:
        tail = text[buf_start:]
        if len(tail.strip()) >= 12:
            out.append((buf_start, len(text), tail))
    cleaned = []
    for start, end, text_value in out:
        value = re.sub(r"\s+", " ", text_value).strip()
        if len(value) >= 12:
            cleaned.append({"start": start, "end": end, "text": value})
    return cleaned


def classify(text):
    scores = {}
    for role, pattern in ROLE_RULES:
        hits = pattern.findall(text)
        if hits:
            scores[role] = len(hits)
    if not scores:
        return None, 0
    role = max(scores, key=scores.get)
    strength = scores[role]
    if NUM.search(text) and role in ("results", "conclusion"):
        strength += 1
    if FIG.search(text) and role in ("results", "methods"):
        strength += 1
    return role, strength


def compress(text, limit=58):
    """Turn a full sentence into a claim-sized phrase without losing numbers."""
    value = re.sub(r"\s+", " ", text).strip().rstrip(".")
    value = LEAD.sub("", value).strip()
    value = value.replace(" ,", ",").replace(" .", ".")
    if width_units(value) <= limit:
        return value
    parts = re.split(r"(?<=[,;:])\s+|(?<=[，；])", value)
    kept = ""
    for part in parts:
        candidate = (kept + (" " if kept and not is_chinese(value) else "") + part).strip()
        if width_units(candidate) > limit:
            break
        kept = candidate
    if kept and width_units(kept) >= limit * 0.45:
        return kept.rstrip(",;，；")
    # hard cut on word/character boundary, but keep a number if the sentence has one
    numbers = set(NUM.findall(value))
    words = value.split(" ")
    acc = ""
    for word in words:
        candidate = (acc + " " + word).strip()
        if width_units(candidate) > limit:
            break
        acc = candidate
    if numbers and not (numbers & set(NUM.findall(acc))):
        for part in parts:
            if numbers & set(NUM.findall(part)) and width_units(part) <= limit + 12:
                return part.strip().rstrip(",;，；")
    return (acc or value[: int(limit)]).rstrip(",;，；")


def canonical_figure_label(value):
    match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", str(value or ""), re.I)
    if not match:
        return re.sub(r"\s+", " ", str(value or "").strip().lower())
    return "figure %d%s" % (int(match.group(1)), match.group(2).lower())


def figure_label(text):
    m = FIG.search(text or "")
    return "Figure %s" % canonical_figure_label(m.group(0)).split(" ", 1)[1] if m else None


def load_json(path, default):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def paper_title(docs, summary):
    """Best-effort real title: heading > title-like first line > derived phrase."""
    for doc in docs:
        lines = [line.strip() for line in doc["text"].splitlines()]
        for line in lines[:12]:
            if line.startswith("#"):
                candidate = line.lstrip("#").strip()
                if 12 <= len(candidate) <= 150:
                    return candidate
        for line in lines[:8]:
            low = line.lower()
            if not (18 <= len(line) <= 150):
                continue
            if any(bad in low for bad in ("doi", "http", "www.", "journal", "volume", "issn", "copyright")):
                continue
            if re.match(r"^(figure|fig\.?|table)\s*\d", low):
                continue
            if "create exactly" in low or "template.pptx" in low:
                continue
            sentence_like = line.rstrip().endswith(".") or re.match(
                r"^(we|here|in this|this study|the results|our|these)\b", low)
            if not sentence_like:
                return line
            stripped = re.sub(r"^(?:we|here we|in this study|in this work|this study|our study)\s+"
                              r"(?:investigated|examined|studied|asked|tested|explored|report|present)\s+"
                              r"(?:whether\s+)?", "", line, flags=re.I).rstrip(".")
            stripped = re.sub(r"^(?:whether|that)\s+", "", stripped, flags=re.I).strip()
            if 18 <= len(stripped) <= 140:
                return stripped[:1].upper() + stripped[1:]
    return summary.get("case_id") or "Presentation"


def plan_roles(total, has_outline, methods_sentences, results_sentences):
    """Return an exact-length spine while preserving methods and limitations."""
    if total == 4:
        return ["title", "problem_methods", "results", "conclusion_limitations"]

    roles = ["title"]
    if has_outline:
        roles.append("outline")
    roles.append("problem")
    tail = ["limitations", "conclusion"] if total >= 8 else ["conclusion_limitations"]
    content_slots = total - len(roles) - len(tail)
    if content_slots < 1:
        if "outline" in roles:
            roles.remove("outline")
            content_slots = total - len(roles) - len(tail)
        if content_slots < 1:
            return (["title", "problem", "results", "conclusion_limitations"][:total])
    if results_sentences <= 0:
        methods = content_slots
        results = 0
    elif methods_sentences <= 0:
        methods = 0
        results = content_slots
    else:
        results = max(1, int(round(content_slots * 0.55)))
        methods = content_slots - results
    roles += ["methods"] * max(methods, 0)
    roles += ["results"] * max(results, 0)
    roles += tail
    while len(roles) < total:
        roles.insert(len(roles) - 1, "results")
    return roles[:total]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("workdir")
    ap.add_argument("--materials", default="/input")
    args = ap.parse_args()
    summary = load_json(os.path.join(args.workdir, "case_summary.json"), {})
    figures = load_json(os.path.join(args.workdir, "figures.json"), {})
    figure_list = figures.get("figures", []) if isinstance(figures, dict) else figures

    docs = []
    warnings = []
    for material in summary.get("materials", []):
        if material.get("kind") == "deck" or material["name"].lower().endswith((".png", ".jpg", ".jpeg")):
            continue
        text, warning = read_material(material["path"])
        if warning:
            warnings.append("%s: %s" % (material["name"], warning))
        if text and len(text.strip()) >= 40:
            docs.append({"name": material["name"], "text": text})
    if not docs:
        warnings.append("no text material could be read; the agent must extract the source manually")

    sentences = []
    for doc in docs:
        for item in split_sentences(strip_headings(doc["text"])):
            role, strength = classify(item["text"])
            if role is None:
                continue
            sentences.append({"text": item["text"], "file": doc["name"],
                              "span": [item["start"], item["end"]], "role": role, "strength": strength})

    by_role = {}
    for item in sentences:
        by_role.setdefault(item["role"], []).append(item)
    for role in by_role:
        by_role[role].sort(key=lambda item: (-item["strength"], item["span"][0]))

    requested = summary.get("slide_count")
    if not requested:
        minutes = summary.get("duration_minutes") or 10
        requested = max(5, min(20, int(round(minutes / 1.5)) + 2))
    requested = int(requested)
    has_outline = requested >= 8
    roles = plan_roles(requested, has_outline, len(by_role.get("methods", [])), len(by_role.get("results", [])))

    # ---- title -----------------------------------------------------------
    slides = []
    title_text = paper_title(docs, summary)
    subtitle = []
    if summary.get("audience") and summary.get("audience") != "unspecified":
        subtitle.append(str(summary["audience"]))
    if summary.get("duration_minutes"):
        subtitle.append("%s min" % int(summary["duration_minutes"]) if float(summary["duration_minutes"]).is_integer()
                        else "%s min" % summary["duration_minutes"])
    slides.append({"slide_id": "s1", "role": "title", "title": title_text,
                   "bullets": [" | ".join(subtitle)] if subtitle else [],
                   "notes": "State the question, the audience and the single takeaway of this talk.",
                   "evidence": [{"file": docs[0]["name"] if docs else "case.json", "span": [0, min(120, len(docs[0]["text"]) if docs else 0)],
                                 "quote": title_text}]})

    # ---- body pages ------------------------------------------------------
    cursor = {role: 0 for role in by_role}
    used_spans = set()
    borrow = {"results": (), "methods": (), "problem": (),
              "conclusion": ("results",), "limitations": ("conclusion",)}

    def pull_from(pool_names, count):
        picked = []
        for pool_name in pool_names:
            pool = by_role.get(pool_name, [])
            index = cursor.get(pool_name, 0)
            while index < len(pool) and len(picked) < count:
                item = pool[index]
                index += 1
                key = (item["file"], item["span"][0])
                if key in used_spans:
                    continue
                used_spans.add(key)
                picked.append(item)
            cursor[pool_name] = index
            if len(picked) >= count:
                break
        return picked

    def pull(role, count):
        picked = pull_from([role] + list(borrow.get(role, ())), count)
        if len(picked) < count:
            for item in sorted(sentences, key=lambda value: (value["file"], value["span"][0])):
                key = (item["file"], item["span"][0])
                if key in used_spans:
                    continue
                used_spans.add(key)
                picked.append(item)
                if len(picked) >= count:
                    break
        return picked

    figure_by_label = {}
    for figure in figure_list:
        if not figure.get("path"):
            continue
        label = canonical_figure_label(figure.get("label"))
        if label:
            current = figure_by_label.get(label)
            if current is None or (figure.get("source") == "material" and current.get("source") != "material"):
                figure_by_label[label] = figure
    target_figures = summary.get("target_figures") or ([summary.get("target_figure")] if summary.get("target_figure") else [])
    target_figures = [str(item).strip() for item in target_figures if str(item).strip()]
    for target in target_figures:
        target_key = canonical_figure_label(target)
        if target_key not in figure_by_label:
            warnings.append("requested %s image was not extracted; the agent must report a partial result" % target)
    figure_counter = {}
    hints = []

    for role in roles[1:]:
        if role == "outline":
            sections = [r for r in ("problem", "methods", "results", "limitations", "conclusion") if r in by_role]
            slides.append({"slide_id": "s%d" % (len(slides) + 1), "role": "outline", "title": "Outline",
                           "bullets": [s.capitalize() for s in sections] or ["Problem", "Evidence", "Conclusion"],
                           "notes": "Signpost the talk in one sentence per section; do not read the list.",
                           "evidence": [{"file": docs[0]["name"] if docs else "case.json", "span": [0, 0], "quote": ""}]})
            continue
        composite_pools = {
            "problem_methods": ("problem", "methods"),
            "conclusion_limitations": ("conclusion", "limitations"),
        }
        count = 2 if role in composite_pools else (1 if role in ("problem", "conclusion", "limitations") else 3)
        picked = pull_from(composite_pools[role], count) if role in composite_pools else pull(role, count)
        needs_review = False
        if not picked:
            needs_review = True
            picked = [{"text": "TODO: add the %s evidence from %s" % (role, docs[0]["name"] if docs else "the paper"),
                       "file": docs[0]["name"] if docs else "case.json", "span": [0, 0], "placeholder": True}]
        bullets, evidence, figure = [], [], None
        for item in picked:
            claim = item["text"] if item.get("placeholder") else compress(item["text"])
            if claim and not is_chinese(claim):
                claim = claim[:1].upper() + claim[1:] if claim[:1].islower() else claim
            bullets.append(claim)
            evidence.append({"file": item["file"], "span": item["span"], "quote": item["text"]})
            if item.get("placeholder"):
                continue
            label = figure_label(item["text"])
            if label and label.lower() in figure_by_label and figure is None:
                figure = figure_by_label[label.lower()]
            elif label and label.lower() not in figure_by_label:
                hints.append({"label": label, "source": item["file"], "span": item["span"]})
        slide = {"slide_id": "s%d" % (len(slides) + 1), "role": role,
                 "title": {"problem": "Research question", "methods": "Methods",
                           "problem_methods": "Question and experimental design",
                           "results": "Key evidence", "conclusion": "Conclusion",
                           "limitations": "Limitations and scope",
                           "conclusion_limitations": "Conclusion and scope"}.get(role, role.capitalize()),
                 "bullets": bullets, "notes": "",
                 "evidence": evidence}
        if needs_review:
            slide["needs_review"] = True
        slide_index = len(slides)
        if figure:
            position = "bottom" if len(bullets) >= 3 else "right"
            slide["image"] = {"path": figure.get("path"), "label": figure.get("label"),
                              "caption": figure.get("caption", ""), "position": position,
                              "credit": "%s | %s" % (figure.get("label"), figure.get("page_label") or "source")}
            figure_counter[figure.get("label")] = figure_counter.get(figure.get("label"), 0) + 1
        if role in ("results", "methods") and len(bullets) >= 2:
            fig_hint = None
            for item in picked:
                fig_hint = fig_hint or figure_label(item["text"])
            if fig_hint and "image" not in slide:
                slide["figure_hint"] = fig_hint
        # notes: a bridge plus the evidence pointer, never a copy of the bullets
        first = bullets[0] if bullets else ""
        source = evidence[0] if evidence else {"file": "case.json", "quote": ""}
        source_pointer = "%s#%s" % (source.get("file"), source.get("span"))
        if is_chinese(first):
            bridge = {"problem": "先交代问题与缺口，再说明本页要回答什么。",
                      "methods": "讲清设计与对照，强调可复现的实验条件。",
                      "problem_methods": "先说明研究问题，再交代实验设计与对照。",
                      "results": "先给结论再给数字，提醒听众数字的参照基线。",
                      "conclusion": "回收主线，点明这条结论能支撑到什么程度。",
                      "limitations": "主动交代边界，预判评审会追问的地方。",
                      "conclusion_limitations": "先回收主线，再明确结论的适用边界。"}.get(role, "承接上一页。")
            slide["notes"] = "%s 证据：%s。" % (bridge, source_pointer)
        else:
            bridge = {"problem": "Open with the gap, then the question this page answers.",
                      "methods": "Explain design and controls; stress what makes it reproducible.",
                      "problem_methods": "State the research question, then connect it to the experimental design.",
                      "results": "Lead with the takeaway, then the number and its baseline.",
                      "conclusion": "Tie back to the main line and say how far it generalises.",
                      "limitations": "Name the boundary before the audience does.",
                      "conclusion_limitations": "Close the main line, then state the boundary of the claim."}.get(role, "Bridge from the previous page.")
            slide["notes"] = "%s Evidence: %s." % (bridge, source_pointer)
        slides.append(slide)

    # Bind every figure explicitly named by the work order when a real candidate exists.
    # Prefer a result/methods page without an image and use the source sentence that names it.
    bound_keys = {canonical_figure_label((slide.get("image") or {}).get("label"))
                  for slide in slides if slide.get("image")}
    for target in target_figures:
        target_key = canonical_figure_label(target)
        figure = figure_by_label.get(target_key)
        if not figure or target_key in bound_keys:
            continue
        candidates = ([slide for slide in slides if slide.get("role") == "results" and not slide.get("image")] +
                      [slide for slide in slides if slide.get("role") == "methods" and not slide.get("image")])
        if not candidates:
            warnings.append("requested %s has no available result page for image binding" % target)
            continue
        slide = candidates[0]
        reference = next((item for item in sentences if figure_label(item.get("text")) and
                          canonical_figure_label(figure_label(item["text"])) == target_key), None)
        if reference:
            slide.setdefault("evidence", []).append({"file": reference["file"], "span": reference["span"],
                                                       "quote": reference["text"]})
            slide["notes"] += " Figure evidence: %s#%s." % (reference["file"], reference["span"])
        else:
            source_file = figure.get("pdf") or figure.get("page_label") or os.path.basename(figure.get("path", "figure"))
            slide.setdefault("evidence", []).append({"file": source_file, "span": [0, 0], "quote": target})
        position = "bottom" if len(slide.get("bullets") or []) >= 3 else "right"
        slide["image"] = {"path": figure.get("path"), "label": figure.get("label") or target,
                           "caption": figure.get("caption", ""), "position": position,
                           "credit": "%s | %s" % (figure.get("label") or target, figure.get("page_label") or "source")}
        bound_keys.add(target_key)

    # dedupe hints by label
    seen, unique_hints = set(), []
    for hint in hints:
        if hint["label"].lower() in seen:
            continue
        seen.add(hint["label"].lower())
        unique_hints.append(hint)

    out = {"case_id": summary.get("case_id"), "reviewed": False,
           "audience": summary.get("audience"), "duration_minutes": summary.get("duration_minutes"),
           "target_figure": summary.get("target_figure"),
           "target_figures": target_figures,
           "requested_slide_count": requested, "template": summary.get("template"),
           "title_source": "first heading or first informative line of the primary document",
           "slides": slides, "figure_hints": unique_hints,
           "available_images": [m["name"] for m in summary.get("materials", []) if m.get("kind") == "image"],
           "extraction_warnings": warnings, "change_records": [],
           "notes": ("Agent must rewrite every bullet as a claim, verify each number against evidence[].quote, "
                     "bind real images for figure_hints, add non-duplicative notes and set reviewed=true.")}
    path = os.path.join(args.workdir, "deck_spec.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    # outline.md for reviewers and for the agent's own plan check
    lines = ["# %s" % title_text, ""]
    if summary.get("audience"):
        lines.append("- Audience: %s" % summary["audience"])
    if summary.get("duration_minutes"):
        lines.append("- Duration: %s min" % summary["duration_minutes"])
    lines.append("- Slides: %d (requested %d)" % (len(slides), requested))
    lines.append("")
    for index, slide in enumerate(slides, 1):
        lines.append("%d. **%s** [%s]" % (index, slide.get("title"), slide.get("role")))
        for bullet in slide.get("bullets", []):
            lines.append("   - %s" % bullet)
        if slide.get("image"):
            lines.append("   - figure: %s" % slide["image"].get("label"))
    with open(os.path.join(args.workdir, "outline.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print("wrote %s; slides=%d requested=%d hints=%d warnings=%d" %
          (path, len(slides), requested, len(unique_hints), len(warnings)))


if __name__ == "__main__":
    main()
