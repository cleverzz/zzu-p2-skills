import os
import re

from deck_integrity import check, sha

PRIOR = re.compile(r'\b(?:prior|previous|earlier|other|published|recent) (?:studies|study|work|research|authors?)\b|\bet al\.\s*(?:\[\d+\]\s*)?(?:reported|found|observed)|既往研究|前人研究|以往研究|已有研究|他人报道', re.I)
SCHEME = re.compile(r'\b(?:schematic|conceptual diagram|model architecture|workflow diagram|illustration)\b|示意图|流程图|结构示意', re.I)
REFER = re.compile(r'(figure|fig\.?|table|图|表)\s*0*(\d+)([A-Za-z]?)',re.I)
MEASURE = re.compile(r'(?<![\d.])([+−-]?\d+(?:\.\d+)?)\s*(%|％|BLEU|mM|nM|µM|μM|mg/mL|mg|kg|mL|°C|小时|分钟|hours?|min|h|s)(?![a-zA-Z])')


def refs(text):
    return [('table' if m[1].lower() in ('table','表') else 'figure')+' '+str(int(m[2]))+m[3].lower() for m in REFER.finditer(text or '')]


def source_location(item, records):
    text = records.get(item.get('file'),{}).get('text','')
    span = item.get('span') or []
    if len(span) != 2 or not all(type(v) is int for v in span) or not 0 <= span[0] < span[1] <= len(text):
        return None
    a,b = span
    while a < b and text[a].isspace():
        a += 1
    if item['file'].lower().endswith('.pdf'):
        return {'pdf_page': 1+text.count('\f',0,a)}
    return {'line': 1+text.count('\n',0,a)}


def assess(spec, summary, records, figures, materials, edit):
    inventory = {}
    for f in figures.get('figures',[]):
        if f.get('rendered') and f.get('path'):
            for key in refs(f.get('label')):
                inventory.setdefault(key,[]).append(f)
    issues, page_map, order = [], [], []
    for i,slide in enumerate(spec.get('slides',[]),1):
        evidence=slide.get('evidence') or []
        quotes=[e.get('quote','') for e in evidence]
        source=' '.join(q for q in quotes if q)
        visible=' '.join([slide.get('title','')] + (slide.get('bullets') or []) + (slide.get('bullets_right') or []))
        prefix='s%d:'%i
        if source and slide.get('role') not in ('title','outline'):
            if PRIOR.search(source) and not PRIOR.search(visible) and not slide.get('attribution_review'):
                issues.append(prefix+'prior research needs visible attribution or a documented review')
            for key in set(refs(visible))-set(refs(source)):
                issues.append(prefix+'uncited '+key)
            for sign, pattern in [('up',r'increased|rose|improved|上升|提高|增加'), ('down',r'decreased|fell|reduced|下降|降低|减少')]:
                if re.search(pattern,visible,re.I) and not re.search(pattern,source,re.I):
                    opposite = r'decreased|fell|reduced|下降|降低|减少' if sign=='up' else r'increased|rose|improved|上升|提高|增加'
                    if re.search(opposite,source,re.I):
                        issues.append(prefix+'direction conflicts with evidence')
            for m in MEASURE.finditer(visible):
                if m[1].startswith(('-', '−')) and m[1].replace('−','-') not in source.replace('−','-'):
                    issues.append(prefix+'unsupported negative value '+m[0])
        linked=[]
        for item in evidence:
            linked.append({'file':item.get('file'),'span':item.get('span'),'location':source_location(item,records),
                           'role':item.get('role'),'attribution':'prior-work' if PRIOR.search(item.get('quote') or '') else 'paper'})
        from claim_pairs import match
        conflicts, bindings = match(slide)
        issues.extend(prefix+reason for reason in conflicts)
        page={'slide':i,'role':slide.get('role'),'claim':slide.get('title'),'evidence':linked,'clause_bindings':bindings}
        image=slide.get('image') or {}
        keys=refs(image.get('label') or image.get('name'))
        if keys:
            key=keys[0];order.append(key)
            path=os.path.join(materials,image.get('path') or '')
            choices=inventory.get(key,[])
            actual=sha(path) if os.path.isfile(path) else None
            candidate=next((f for f in choices if actual and actual==f.get('sha256')),None)
            if not candidate and (choices or not edit):
                issues.append(prefix+'image bytes do not match the indexed '+key)
            if candidate:
                caption=candidate.get('caption') or ''
                schematic=bool(SCHEME.search(caption))
                page['figure']={'label':key,'sha256':actual,'page':candidate.get('page'),'bbox_pt':candidate.get('bbox_pt'),
                                'source':candidate.get('pdf') or os.path.basename(candidate['path']),
                                'kind':'schematic' if schematic else 'reviewed image','caption':caption}
                if schematic and slide.get('role')=='results' and not slide.get('figure_role_review'):
                    issues.append(prefix+'schematic on results page requires a separate source for observations')
        page_map.append(page)
    targets=refs(' '.join(summary.get('target_figures') or spec.get('target_figures') or []))
    targets=[key for key in targets if key.startswith('figure ')]
    first=list(dict.fromkeys(k for k in order if k in targets))
    if targets and first!=list(dict.fromkeys(targets)):
        issues.append('figure order or coverage: expected %s; found %s'%(targets,first))
    return check('paper_claim_and_figure_trace',issues), page_map
