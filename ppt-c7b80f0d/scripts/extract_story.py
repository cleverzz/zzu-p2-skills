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
                               r"further stud(?:y|ies)|still missing|cannot be excluded|could not be excluded|"
                               r"did not assess|does not assess|orthogonal validation|off-target effects|"
                               r"single assay|short relative)\b|局限|限制|未来工作|不确定|尚未|未评估|无法排除|仅限于|不能排除|缺少|未开展|未能|尚不", re.I)),
    ("conclusion", re.compile(r"\b(?:conclusion|conclude|demonstrate|suggest|overall|therefore|"
                              r"these findings|taken together)\b|结论|综上|表明|证明|提示|因此", re.I)),
    ("results", re.compile(r"\b(?:results?|found|shows?|showed|increas\w*|decreas\w*|improv\w*|reduc\w*|"
                           r"significant|%|versus|compared with|reach\w*|appear\w*|plateau\w*|"
                           r"rose|rises|reproducib\w*|consistent|did not differ|coefficient|observ\w*|same direction)\b|结果|显示|发现|提高|降低|增加|"
                           r"减少|显著|倍|相比", re.I)),
    ("methods", re.compile(r"\b(?:methods?|approach|used|using|performed|measured|assay|analysis|"
                           r"treated|incubated|cultured|collected|recorded|randomi[sz]ed|replicates?|"
                           r"controls?|normalized|fitted|logistic|estimated)\b|"
                           r"方法|采用|使用|测量|实验|分析|处理|培养|采集", re.I)),
    ("problem", re.compile(r"\b(?:aim|objective|question|challenge|problem|investigat\w*|purpose|"
                           r"whether|we ask|hypothes\w*)\b|目的|目标|问题|挑战|研究|是否", re.I)),
]
ROLE_ORDER = ["title", "outline", "problem", "methods", "results", "limitations", "conclusion"]

FIG = re.compile(r"\b(?:figure|fig\.?)\s*(\d{1,2}[a-z]?)\b|图\s*(\d{1,2}[a-z]?)", re.I)
NUM = re.compile(r"\d+(?:\.\d+)?")
CJK = re.compile(r"[\u4e00-\u9fff]")
TIME_HOURS = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?\s*(?:h|小时)(?![A-Za-z])", re.I)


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
    """Blank markdown and plain section headings while preserving source offsets."""
    def blank(match):
        return "".join(ch if ch in "\r\n" else " " for ch in match.group(0))
    text = re.sub(r'(?m)^#{1,6}[^\n]*$', blank, text)
    text = re.sub(r'(?m)^[ \t]*\d+(?:\.\d+)+[ \t]+[A-Z][^\r\n.!?]{2,65}\r?$', blank, text)
    return SECTION_HEADING.sub(blank, text)


SECTION_HEADING = re.compile(
    r"(?im)^\s*(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.)]?\s+)?"
    r"(abstract|introduction|background|methods?|materials and methods|model architecture|training|experimental setup|methodology|results?|discussion|"
    r"limitations?|conclusions?|references|bibliography|摘要|引言|前言|背景|研究背景|研究目的|研究问题|研究方法|实验方法|实验设计|"
    r"材料与方法|研究结果|实验结果|主要结果|结果与分析|结果|讨论|局限性|研究局限|局限|结论与展望|研究结论|结论|参考文献)\s*[:：]?\s*$")
SECTION_ROLES = {'研究背景':'problem','研究目的':'problem','研究问题':'problem','实验设计':'methods',
                 '研究结果':'results','实验结果':'results','主要结果':'results','研究局限':'limitations','研究结论':'conclusion',
                 "introduction": "problem", "background": "problem",
                 "method": "methods", "methods": "methods", "materials and methods": "methods",
                 'model architecture': 'methods', 'training': 'methods', 'experimental setup': 'methods', 'methodology': 'methods',
                 "result": "results", "results": "results", "discussion": "conclusion",
                 "limitation": "limitations", "limitations": "limitations",
                 "conclusion": "conclusion", "conclusions": "conclusion",
                 "引言": "problem", "前言": "problem", "背景": "problem", "研究方法": "methods",
                 "实验方法": "methods", "材料与方法": "methods", "结果与分析": "results", "结果": "results",
                 "讨论": "conclusion", "局限性": "limitations", "局限": "limitations", "结论": "conclusion",
                 "结论与展望": "conclusion"}


def scientific_body(text):
    """Blank references without changing offsets used by evidence spans."""
    match = re.search(r"(?im)^\s*(?:#{1,6}\s+)?(?:\d+(?:\.\d+)*[.)]?\s+)?"
                      r"(?:references|bibliography|参考文献)\s*[:：]?\s*$", text)
    if not match:
        return text
    return text[:match.start()] + " " * (len(text) - match.start())


def section_role(markers, offset):
    role = None
    for position, candidate in markers:
        if position > offset:
            break
        role = candidate
    return role


def quote_spans(text, quote):
    """Locate extracted captions despite PDF whitespace and indentation changes."""
    tokens = [re.escape(token) for token in re.split(r"\s+", (quote or "").strip()) if token]
    if not tokens:
        return []
    pattern = re.compile(r"\s+".join(tokens), re.I)
    return [(match.start(), match.end()) for match in pattern.finditer(text)]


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
        elif ch == "\f":
            if buf_start is not None:
                out.append((buf_start, i, text[buf_start:i]))
                buf_start = None
        elif ch == "\n":
            paragraph_break = re.match(r"\n[ \t]*\r?\n", text[i:]) or re.match(r"\r?\n[ \t]*\r?\n", text[i - 1:])
            if buf_start is not None and paragraph_break and i - buf_start >= 25:
                out.append((buf_start, i, text[buf_start:i]))
                buf_start = None
    if buf_start is not None:
        tail = text[buf_start:]
        if len(tail.strip()) >= 12:
            out.append((buf_start, len(text), tail))
    cleaned = []
    for start, end, text_value in out:
        value = re.sub(r"\s+", " ", text_value).strip()
        value = re.sub(r"(?<=[A-Za-z])-\s+(?=[a-z])", "-", value)
        if len(value) >= (6 if is_chinese(value) else 12):
            cleaned.append({"start": start, "end": end, "text": value,
                            "terminal": value.endswith((".", "!", "?", "。", "！", "？"))})
    return cleaned


def is_caption(text):
    match = re.match(r'^\s*(?:figure|fig\.?|图)\s*\d+[a-z]?(?![a-z0-9])', text, re.I)
    if not match:
        return False
    tail = text[match.end():].lstrip()
    return not re.match(r'^(?:中|所|清楚地|直观地|进一步|分别|则)*(?:显示|表明|可见|说明|给出|展示|报告|比较|揭示|反映|证实)|^(?:shows?|showed|illustrates?|demonstrates?|reveals?|indicates?|reports?|compares?|presents?)\b', tail, re.I)


def classify(text):
    scores = {}
    for role, pattern in ROLE_RULES:
        hits = pattern.findall(text)
        if hits:
            scores[role] = len(hits)
    if not scores:
        return None, 0
    if re.search(r"[%％]", text) and "limitations" not in scores:
        scores["results"] = max(scores.values()) + 2
    if re.search(r"\b(?:aim|objective|purpose|whether|we ask|hypothes\w*)\b|旨在|研究目的|是否", text, re.I):
        scores["problem"] = max(scores.values()) + 2
    if re.search(r"\bdid not differ\b|无显著差异", text, re.I):
        scores["results"] = max(scores.values()) + 1
    role = max(scores, key=scores.get)
    strength = scores[role]
    if NUM.search(text) and role in ("results", "conclusion"):
        strength += 1
    if FIG.search(text) and role in ("results", "methods"):
        strength += 1
    return role, strength


def compress(text, limit=58):
    """Leave scientific clauses intact; the reviewer owns any substantive shortening."""
    value = re.sub(r"\s+", " ", text).strip().rstrip(".。")
    value = LEAD.sub("", value).strip()
    return value.replace(" ,", ",").replace(" .", ".")


def canonical_figure_label(value):
    match = re.search(r"(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)", str(value or ""), re.I)
    if not match:
        return re.sub(r"\s+", " ", str(value or "").strip().lower())
    return "figure %d%s" % (int(match.group(1)), match.group(2).lower())


def figure_label(text):
    m = FIG.search(text or "")
    return "Figure %s" % canonical_figure_label(m.group(0)).split(" ", 1)[1] if m else None


def evidence_headline(role, picked, figure=None):
    """Use short source-derived topics in the language of the actual evidence."""
    defaults = {"problem": "Research question", "methods": "Methods",
                "problem_methods": "Question and experimental design",
                "results": "Key evidence", "conclusion": "Conclusion",
                "limitations": "Limitations and scope",
                "conclusion_limitations": "Conclusion and scope"}
    defaults_zh = {"problem": "研究问题", "methods": "研究方法",
                   "problem_methods": "研究问题与实验设计", "results": "关键证据",
                   "conclusion": "研究结论", "limitations": "局限性与适用范围",
                   "conclusion_limitations": "结论与局限"}
    actual = [item for item in picked if not item.get("placeholder")]
    chinese = is_chinese(" ".join(item.get("text", "") for item in actual))
    if role not in ("methods", "results") or not actual:
        return (defaults_zh if chinese else defaults).get(role, role.capitalize())
    combined = " ".join(item.get("text", "") for item in actual).lower()
    primary = actual[0]["text"]
    label = figure_label(primary) if figure else None
    if label:
        if role == 'results' and chinese:
            claim = re.sub(r'^图\s*\d+[a-z]?(?:中|所)?(?:显示|表明|可见|说明|给出|展示|报告|揭示|反映)[，,:：]?\s*','',primary,flags=re.I).strip('。 ')
            if 6<=len(claim)<=32 and not figure_label(claim) and re.search(r'\d',claim):
                return label.replace('Figure ','图 ')+' | '+claim
        if role == 'results':
            finding = re.sub(r'\s*(?:in|see|as shown in)?\s*\(?(?:figure|fig\.?|图)\s*0*\d+[a-z]?\)?[.。]?$', '', primary, flags=re.I).strip(' .,，。')
            if (10 <= len(finding) <= (25 if chinese else 60) and re.search(r'\d+(?:\.\d+)?\s*%|\b(?:increased|decreased|reduced|improved)\b|增加|降低|减少|提高', finding, re.I)
                    and not figure_label(finding)):
                brief = re.split(r'\s+(?:relative to|compared (?:to|with)|versus|vs\.)\s+', finding, maxsplit=1, flags=re.I)[0]
                return '%s | %s' % (label, brief)
        if chinese:
            label = re.sub(r"^figure\s+", "图 ", label, flags=re.I)
            if TIME_HOURS.search(combined) or re.search(r"time[ -]?course|plateau|时间|时程|平台期", combined):
                topic = "时程证据"
            elif re.search(r"dose|concentration|\b[nmuµ]m\b|剂量|浓度|量效", combined):
                topic = "剂量反应证据"
            else:
                topic = "实验证据"
        else:
            if TIME_HOURS.search(combined) or re.search(r"time[ -]?course|plateau", combined):
                topic = "Time-course evidence"
            elif re.search(r"dose|concentration|\b[nmuµ]m\b", combined):
                topic = "Dose-response evidence"
            else:
                topic = "Experimental evidence"
        return "%s | %s" % (label, topic)
    if role == "methods":
        if chinese:
            if re.search(r'剂量反应|半最大|剂量.{0,20}(模型|拟合)', combined):
                return '剂量反应模型拟合'
            if re.search(r'模型|拟合|架构', combined):
                return '模型与方法'
            if re.search(r"cultur|\btreated\b|incubat|培养|处理|孵育", combined):
                return "培养、处理与测量" if re.search(r"assay|measured|测量|检测", combined) else "培养与处理条件"
            if re.search(r"control|normaliz|对照|归一化|标准化", combined):
                return "对照与信号归一化" if "归一化" in combined and "对照" in combined else "实验条件与方法"
            if re.search(r"assay|measured|replicat|测量|检测|重复", combined):
                return "测量与生物学重复" if "生物学重复" in combined else "测量条件与方法"
            return "方法学证据"
        if re.search(r'dose.response|half-maximal|dose.{0,40}(?:fit|model)', combined):
            return 'Dose-response model fitting'
        if re.search(r'training|optimizer|learning rate', combined):
            return 'Training procedure'
        if re.search(r'model|architecture', combined):
            return 'Model design'
        if re.search(r"cultur|\btreated\b|incubat", combined):
            return "Culture, treatment and measurement" if re.search(r"assay|measured", combined) else "Culture and treatment conditions"
        if re.search(r"control|normaliz", combined):
            return "Controls and signal normalization" if "control" in combined and "normaliz" in combined else "Experimental design"
        if re.search(r'assay|measured|replicat', combined):
            return 'Measurement and replication' if 'replicat' in combined else 'Measurement conditions'
        return "Methods evidence"
    if chinese:
        if (TIME_HOURS.search(primary) or re.search(r"time[ -]?course|plateau|时间|时程|平台期", primary, re.I)) and \
                re.search(r"increas|dose|concentration|提高|降低|增加|减少|增长|升高|剂量|浓度", primary, re.I):
            return "反应幅度与时程"
        if re.search(r"control|replicat|reproducib|coefficient|对照|重复|可重复|变异系数", combined):
            return "对照与重复性"
        return "结果证据"
    if (TIME_HOURS.search(primary) or re.search(r"time[ -]?course|plateau", primary, re.I)) and \
            re.search(r"increas|dose|concentration", primary, re.I):
        return "Response magnitude and timing"
    if re.search(r"control|replicat|reproducib|coefficient", combined):
        return "Controls and reproducibility"
    return "Results evidence"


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
            if any(bad in low for bad in ('doi', 'http', 'www.', 'journal', 'volume', 'issn', 'copyright',
                                           'grants permission', 'proper attribution', 'reproduce the',
                                           'all rights reserved', 'creative commons', 'arxiv:')):
                continue
            if re.match(r"^(figure|fig\.?|table)\s*\d", low):
                continue
            if "create exactly" in low or "template.pptx" in low:
                continue
            sentence_like = line.rstrip().endswith((".", "。", "！", "？")) or re.match(
                r"^(we|here|in this|this study|the results|our|these)\b|^(本研究|本文|我们|结果|这些|该研究)", low)
            if not sentence_like:
                return line
            if is_chinese(line):
                continue
            stripped = re.sub(r"^(?:we|here we|in this study|in this work|this study|our study)\s+"
                              r"(?:investigated|examined|studied|asked|tested|explored|report|present)\s+"
                              r"(?:whether\s+)?", "", line, flags=re.I).rstrip(".")
            stripped = re.sub(r"^(?:whether|that)\s+", "", stripped, flags=re.I).strip()
            if 18 <= len(stripped) <= 140:
                if re.search(r'\bwhether\b', line, re.I):
                    return 'Research question: whether ' + stripped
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
    if methods_sentences and results_sentences and content_slots>=2:
        results = min(results, results_sentences)
        methods = min(methods_sentences, content_slots-results)
        results = content_slots-methods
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
            docs.append({"name": material["name"], "text": text,
                         "sha256": material.get("sha256")})
    if not docs:
        warnings.append("no text material could be read; the agent must extract the source manually")

    from paper_evidence import PRIOR
    prior_work = []
    sentences = []
    caption_sentences = []
    for doc in docs:
        body = scientific_body(doc['text'])
        body = re.sub(r'(?ims)^[ \t]*[∗*†‡]*[ \t]*(?:equal contribution\b|author contributions?\s*[:：]|作者贡献\s*[:：]).*?(?=\f|\r?\n[ \t]*\r?\n|\Z)',
                      lambda m: re.sub(r'[^\r\n]', ' ', m[0]), body)
        section_headings = list(SECTION_HEADING.finditer(body))
        markers = [(match.start(), SECTION_ROLES[match.group(1).lower()])
                   for match in section_headings if match.group(1).lower() in SECTION_ROLES]
        body_start = section_headings[0].start() if section_headings else 0
        heading_free = strip_headings(body)
        scientific_text = "".join(ch if ch in "\r\n" else " " for ch in heading_free[:body_start]) + heading_free[body_start:]
        doc_caption_spans = []
        for figure in figure_list:
            if os.path.basename(str(figure.get("pdf") or "")).lower() != os.path.basename(doc["name"]).lower():
                continue
            caption = re.sub(r"\s+", " ", figure.get("caption") or "").strip()
            for start, end in quote_spans(doc["text"], caption):
                doc_caption_spans.append((start, end))
                caption_sentences.append({"text": caption, "file": doc["name"], "span": [start, end],
                                          "role": classify(caption)[0] or "results", "strength": 1,
                                          "caption": True})
        for item in split_sentences(scientific_text):
            if any(item["start"] < end and item["end"] > start for start, end in doc_caption_spans):
                continue
            if re.search(r'(?i)\b(?:work (?:performed|done) while|author contributions?|equal contribution|corresponding author|acknowledg(?:e)?ments?)\b', item['text']):
                continue
            if not item.get("terminal") and not figure_label(item["text"]):
                continue
            role, strength = classify(item["text"])
            if figure_label(item["text"]) and role in ("results", "methods"):
                strength += 2
            section = section_role(markers, item["start"])
            if role is None and item.get("terminal"):
                role = section
            elif section and role != section:
                role = section
                strength = max(1, min(strength, 2))
            if role is None:
                continue
            record = {"text": item["text"], "file": doc["name"],
                      "span": [item["start"], item["end"]], "role": role, "strength": strength}
            if is_caption(item["text"]):
                record["caption"] = True
                caption_sentences.append(record)
                continue
            if PRIOR.search(record['text']):
                prior_work.append(record)
                continue
            sentences.append(record)

    by_role = {}
    for item in sentences:
        by_role.setdefault(item["role"], []).append(item)
    for role in by_role:
        by_role[role].sort(key=lambda item: (bool(is_caption(item["text"])),
                                            -item["strength"], item["span"][0]))
    # Experimental procedures and caveats follow the document's logic, not keyword density.
    for role in ("methods", "limitations"):
        if role in by_role:
            by_role[role].sort(key=lambda item: (item["file"], item["span"][0]))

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
    source_is_chinese = any(is_chinese(doc["text"]) for doc in docs)
    subtitle = []
    if summary.get("audience") and summary.get("audience") != "unspecified":
        subtitle.append(str(summary["audience"]))
    if summary.get("duration_minutes"):
        subtitle.append("%s min" % int(summary["duration_minutes"]) if float(summary["duration_minutes"]).is_integer()
                        else "%s min" % summary["duration_minutes"])
    heading_evidence = []
    needle = re.sub(r'^Research question:\s*', '', title_text, flags=re.I).strip()
    for doc in docs:
        if not needle:break
        match = re.search(r'\s+'.join(map(re.escape,needle.split())),doc['text'],re.I)
        if match:
            heading_evidence=[{'file':doc['name'],'span':list(match.span()),'quote':match.group()}]
            break
    slides.append({"slide_id": "s1", "role": "title", "title": title_text,
                   "bullets": [" | ".join(subtitle)] if subtitle else [],
                   "notes": ("围绕研究问题和受众，说明本次汇报的核心结论。" if source_is_chinese
                              else "State the question, the audience and the single takeaway of this talk."),
                   'evidence':heading_evidence})

    # ---- body pages ------------------------------------------------------
    cursor = {role: 0 for role in by_role}
    used_spans = set()
    # Interpretations may support a results/conclusion page. A conclusion is never
    # silently relabelled as a limitation, nor is arbitrary prose used as filler.
    borrow = {"results": (), "methods": (), "problem": (),
              "conclusion": ("results",), "limitations": ()}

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
        return pull_from([role] + list(borrow.get(role, ())), count)

    used_target_labels = set()

    def pull_coherent(role, count):
        """Keep one figure/topic per methods/results page; never mix other figures."""
        if role not in ("methods", "results"):
            return pull(role, count)
        picked, primary = [], None
        for ordered_target in target_figures:
            ordered_key = canonical_figure_label(ordered_target)
            if ordered_key in used_target_labels:
                continue
            for pool_name in [role] + list(borrow.get(role, ())):
                for item in by_role.get(pool_name, []):
                    key = (item["file"], item["span"][0])
                    label = figure_label(item["text"])
                    target_key = canonical_figure_label(label) if label else None
                    if key not in used_spans and target_key == ordered_key:
                        primary = item
                        used_target_labels.add(target_key)
                        break
                if primary:
                    break
            if primary:
                break
        if primary is None:
            primaries = pull(role, 1)
            primary = primaries[0] if primaries else None
        if primary is None:
            return []
        used_spans.add((primary["file"], primary["span"][0]))
        picked.append(primary)
        primary_label = figure_label(primary["text"])
        primary_key = canonical_figure_label(primary_label) if primary_label else None
        same, neutral = [], []
        for pool_name in [role] + list(borrow.get(role, ())):
            for item in by_role.get(pool_name, []):
                key = (item["file"], item["span"][0])
                if key in used_spans:
                    continue
                label = figure_label(item["text"])
                item_key = canonical_figure_label(label) if label else None
                if primary_key and item_key == primary_key:
                    same.append(item)
                elif not item_key:
                    neutral.append(item)
        same.sort(key=lambda item: (item["file"], item["span"][0]))
        neutral.sort(key=lambda item: (item["file"] != primary["file"],
                                      abs(item["span"][0] - primary["span"][0]),
                                      -item["strength"], item["span"][0]))
        for item in same + neutral:
            if len(picked) >= count:
                break
            used_spans.add((item["file"], item["span"][0]))
            picked.append(item)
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
    target_keys = {canonical_figure_label(target) for target in target_figures}
    for target in target_figures:
        target_key = canonical_figure_label(target)
        if target_key not in figure_by_label:
            warnings.append("requested %s image was not extracted; the agent must report a partial result" % target)
    figure_counter = {}
    hints = []
    role_slots = {role: roles.count(role) for role in set(roles)}
    role_positions = {}

    for role in roles[1:]:
        if role == "outline":
            sections = [r for r in ("problem", "methods", "results", "limitations", "conclusion") if r in by_role]
            section_names_zh = {"problem": "研究问题", "methods": "研究方法", "results": "研究结果",
                                "limitations": "局限性", "conclusion": "研究结论"}
            outline_bullets = ([section_names_zh[s] for s in sections] if source_is_chinese
                               else [s.capitalize() for s in sections])
            slides.append({"slide_id": "s%d" % (len(slides) + 1), "role": "outline",
                           "title": "汇报纲要" if source_is_chinese else "Outline",
                           "bullets": outline_bullets or (["研究问题", "研究证据", "研究结论"] if source_is_chinese
                                                        else ["Problem", "Evidence", "Conclusion"]),
                           "notes": ("每节用一句话交代汇报结构，不逐字朗读列表。" if source_is_chinese
                                     else "Signpost the talk in one sentence per section; do not read the list."),
                           "evidence": [{"file": docs[0]["name"] if docs else "case.json", "span": [0, 0], "quote": ""}]})
            continue
        composite_pools = {
            "problem_methods": ("problem", "methods"),
            "conclusion_limitations": ("conclusion", "limitations"),
        }
        review_reasons = []
        if role in composite_pools:
            picked = []
            for required_role in composite_pools[role]:
                selected = pull_from([required_role], 1)
                if selected:
                    picked.extend(selected)
                else:
                    review_reasons.append("missing %s evidence" % required_role)
            expected_count = 2
        else:
            if role in ("methods", "results"):
                expected_count = 4 if role == "methods" and role_slots[role] == 1 else (3 if role_slots[role] <= 2 else 2)
                position = role_positions.get(role, 0)
                role_positions[role] = position + 1
                available = len(by_role.get(role, []))
                if available:
                    even_count = available // role_slots[role] + (1 if position < available % role_slots[role] else 0)
                    expected_count = max(1, min(expected_count, even_count))
            elif role == "limitations":
                expected_count = max(1, min(2, len(by_role.get(role, []))))
            else:
                expected_count = 1
            picked = pull_coherent(role, expected_count)
        source_name = docs[0]["name"] if docs else "the paper"
        while len(picked) < expected_count:
            picked.append({"text": "TODO: add the %s evidence from %s" % (role, source_name),
                           "file": source_name, "span": [0, 0], "role": role, "placeholder": True})
            review_reasons.append("insufficient distinct source evidence")
        needs_review = bool(review_reasons)
        bullets, evidence, figure = [], [], None
        for item in picked:
            claim = item["text"] if item.get("placeholder") else compress(item["text"])
            if claim and not is_chinese(claim):
                claim = claim[:1].upper() + claim[1:] if claim[:1].islower() else claim
            bullets.append(claim)
            evidence.append({"file": item["file"], "span": item["span"], "quote": item["text"],
                             "role": item.get("role")})
            if item.get("placeholder"):
                continue
            label = figure_label(item["text"])
            if label and label.lower() in figure_by_label and figure is None:
                figure = figure_by_label[label.lower()]
            elif label and label.lower() not in figure_by_label:
                hints.append({"label": label, "source": item["file"], "span": item["span"]})
        slide = {"slide_id": "s%d" % (len(slides) + 1), "role": role,
                 "title": evidence_headline(role, picked, figure),
                 "bullets": bullets, "notes": "",
                 "evidence": evidence}
        if needs_review:
            slide["needs_review"] = True
            slide["needs_review_reasons"] = review_reasons
            warnings.append("s%d: %s" % (len(slides), "; ".join(sorted(set(review_reasons)))))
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
            topic = slide["title"]
            bridge = {"problem": "先交代问题与缺口，再说明本页要回答什么。",
                      "methods": "围绕“%s”说明条件与对照如何支撑后续比较，并区分实验步骤和观察结果。" % topic,
                      "problem_methods": "先说明研究问题，再交代实验设计与对照。",
                      "results": "结合“%s”从参照条件讲到比较结果，在解释机制前先说明比较的范围。" % topic,
                      "conclusion": "回收主线，点明这条结论能支撑到什么程度。",
                      "limitations": "主动交代“%s”中的边界，明确哪些更广泛主张仍缺乏支持。" % topic,
                      "conclusion_limitations": "先回收主线，再明确结论的适用边界。"}.get(role, "承接上一页。")
            slide["notes"] = "%s 证据：%s。" % (bridge, source_pointer)
        else:
            topic = slide["title"]
            bridge = {"problem": "Open with the gap, then the question this page answers.",
                      "methods": "Explain how '%s' defines the conditions and comparisons used later; separate protocol from outcomes." % topic,
                      "problem_methods": "State the research question, then connect it to the experimental design.",
                      "results": "Walk through '%s' from the reference condition to the comparison; define the comparison before proposing a mechanism." % topic,
                      "conclusion": "Tie back to the main line and say how far it generalises.",
                      "limitations": "Use the caveats under '%s' to identify which broader claims remain unsupported." % topic,
                      "conclusion_limitations": "Close the main line, then state the boundary of the claim."}.get(role, "Bridge from the previous page.")
            slide["notes"] = "%s Evidence: %s." % (bridge, source_pointer)
        facts = ' '.join(bullets)
        quantities = list(dict.fromkeys(re.findall(r'(?<![\w.])[-+]?\d+(?:\.\d+)?\s*(?:%|mg/mL|nM|µM|μM|mM|hours?|min|h|小时|分钟|°C|倍)(?![A-Za-z])', facts)))
        if quantities and role in ('problem_methods', 'methods', 'results'):
            values = '、'.join(quantities) if is_chinese(first) else ', '.join(quantities)
            if role == 'results':
                cue = ('指出图中与 %s 对应的比较，交代参照组和不确定性。' % values if is_chinese(first)
                       else 'Point out the comparison behind %s and name its reference before interpreting it.' % values)
            else:
                cue = ('请听众记住条件 %s，说明这些条件限定了哪项比较。' % values if is_chinese(first)
                       else 'Call attention to %s and explain which comparison these conditions define.' % values)
            slide['notes'] = cue + ' ' + slide['notes']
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
        reference = next((item for item in sentences + caption_sentences if figure_label(item.get("text")) and
                          canonical_figure_label(figure_label(item["text"])) == target_key), None)
        if not reference:
            warnings.append("requested %s has an image but no source sentence reference; resolve binding manually" % target)
            continue
        candidates = ([slide for slide in slides if slide.get("role") == "results" and not slide.get("image")] +
                      [slide for slide in slides if slide.get("role") == "methods" and not slide.get("image")])
        if not candidates:
            warnings.append("requested %s has no available result/methods page for image binding" % target)
            continue
        reference_terms = set(re.findall(r"[A-Za-z]{4,}|\d+(?:\.\d+)?", reference["text"].lower()))
        def relevance(candidate):
            text = " ".join(candidate.get("bullets") or []).lower()
            return len(reference_terms & set(re.findall(r"[A-Za-z]{4,}|\d+(?:\.\d+)?", text)))
        candidates.sort(key=relevance, reverse=True)
        slide = candidates[0]
        if not any(item.get("file") == reference["file"] and item.get("span") == reference["span"]
                   for item in slide.get("evidence", [])):
            slide.setdefault("evidence", []).insert(0, {"file": reference["file"], "span": reference["span"],
                                                        "quote": reference["text"], "role": reference["role"]})
            slide.setdefault("bullets", []).insert(0, compress(reference["text"]))
        slide["title"] = evidence_headline(slide.get("role"), [reference], figure)
        slide["notes"] += (" 图像证据：%s#%s。" if source_is_chinese else " Figure evidence: %s#%s.") % (reference["file"], reference["span"])
        position = "bottom" if len(slide.get("bullets") or []) >= 3 else "right"
        slide["image"] = {"path": figure.get("path"), "label": figure.get("label") or target,
                           "caption": figure.get("caption", ""), "position": position,
                           "credit": "%s | %s" % (figure.get("label") or target, figure.get("page_label") or "source")}
        bound_keys.add(target_key)

    if source_is_chinese:
        for page in slides:
            image = page.get('image')
            if image and image.get('credit'):
                image['credit'] = re.sub(r'(?i)^figure\s+', '图 ', image['credit']).replace('provided image','原始图件')
            if page.get('role')=='title':
                page['bullets'] = [re.sub(r'(?<=\d) min$', ' 分钟', b) for b in page['bullets']]
    from delivery_design import oral_brief
    oral_brief(slides)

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
           "source_text_cache": "source_texts.jsonl",
           "title_source": "first heading or first informative line of the primary document",
           "slides": slides, "figure_hints": unique_hints, 'prior_work': prior_work,
           "available_images": [m["name"] for m in summary.get("materials", []) if m.get("kind") == "image"],
           "extraction_warnings": warnings, "change_records": [],
           "notes": ("Agent must rewrite every bullet as a claim, verify each number against evidence[].quote, "
                     "bind real images for figure_hints, add non-duplicative notes and set reviewed=true.")}
    source_cache_path = os.path.join(args.workdir, "source_texts.jsonl")
    with open(source_cache_path, "w", encoding="utf-8") as cache_file:
        for doc in docs:
            cache_file.write(json.dumps({"file": doc["name"], "sha256": doc.get("sha256"),
                                         "text": doc["text"]}, ensure_ascii=False) + "\n")
    path = os.path.join(args.workdir, "deck_spec.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    # outline.md for reviewers and for the agent's own plan check
    lines = ["# %s" % title_text, ""]
    if summary.get("audience"):
        lines.append(("- 汇报对象：%s" if source_is_chinese else "- Audience: %s") % summary["audience"])
    if summary.get("duration_minutes"):
        lines.append(("- 时长：%s 分钟" if source_is_chinese else "- Duration: %s min") % summary["duration_minutes"])
    lines.append(("- 页数：%d（任务要求 %d）" if source_is_chinese else "- Slides: %d (requested %d)") % (len(slides), requested))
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
