import re
import math


HEADINGS = {
    'problem': ('为什么要研究这个问题？','Why does this matter?'),
    'problem_methods': ('想弄清什么，怎样检验？','What did the researchers test?'),
    'methods': ('研究是怎样做的？','How was it tested?'),
    'results': ('观察到了什么？','What changed?'),
    'conclusion': ('这些发现意味着什么？','What do the findings mean?'),
    'limitations': ('还有哪些问题没有答案？','What remains unknown?'),
    'conclusion_limitations': ('能得出什么结论，边界在哪里？','What can we conclude, and where are the limits?')
}


def plain(text):
    pairs = [(r'\brelative to\b','compared with'), (r'\bprior to\b','before'),
             (r'\bin cultured cells\b','in cells grown in the lab'),
             (r'^([Ww]e )?[Ii]nvestigated whether\b','The researchers asked whether'),
             (r'与对照组相比','和对照组比较'),
             ('培养细胞中','实验室培养的细胞中'),('相较于','相比于')]
    for pat, replacement in pairs:
        text = re.sub(pat,replacement,text)
    return text


def adapt(slide, kind, zh, edit):
    role = slide.get('role')
    points = slide.get('bullets') or []
    if edit or role not in HEADINGS or not points or slide.get('audience_rewrite') or slide.get('lock_text'):
        return
    before = list(points)
    title = slide.get('title','')
    if kind == 'broad':
        heading = HEADINGS[role][0 if zh else 1]
        if not re.search(r'\d|\b(?:fig|table)|图|表',title,re.I) and title.lower() in ('question and experimental design','conclusion and scope','methods','limitations','results','conclusion','research question','研究问题与实验设计','结论与适用范围','研究方法','主要结果','研究问题'):
            slide['title'] = heading
        points = [plain(p) for p in points]
        reason = 'plain language; preserve units, scope and qualifiers'
    else:
        return
    if points!=before or slide['title']!=title:
        slide['audience_rewrite'] = {'original_title':title,'original_points':before,'reason':reason}
        slide['bullets'] = points


def evidence_answer(slide):
    candidates = [item for item in slide.get('evidence',[]) if str(item.get('quote') or '').strip()]
    if not candidates:
        return []
    selected = []
    seen = set()
    for e in sorted(candidates, key=lambda e: not re.search(r'\d|limit|uncertain|not |未|限制|局限',e['quote'],re.I)):
        role = e.get('role') or slide['role']
        if role in seen or len(e['quote'])>420:
            continue
        seen.add(role)
        selected.append(e['quote'].strip())
        if len(selected)==2: break
    return selected


def pacing(notes, seconds):
    script = re.split(r'(?:Evidence:|证据：|\[Cue\]|\[讲解提示\])',notes or '',maxsplit=1,flags=re.I)[0]
    chars = len(re.findall(r'[\u4e00-\u9fff]',script))
    words = len(re.findall(r'[a-zA-Z0-9]+(?:[.\-][a-zA-Z0-9]+)*',script))
    estimate = math.ceil(60*(chars/240+words/130)+0.3*len(re.findall(r'[。？！.!?]',script)))
    return {'note_seconds_estimate':estimate,'rate':'240 CJK chars or 130 words/min; 0.3 s per sentence stop',
            'status':'unbudgeted' if not seconds else 'shorten' if estimate>seconds else 'cue_only' if estimate<seconds*.45 else 'within_budget'}
