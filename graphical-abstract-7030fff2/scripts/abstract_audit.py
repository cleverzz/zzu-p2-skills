import hashlib
import re
import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path
from extract_entities import read_material

UNITS = r'%|％|倍|小时|分钟|天|秒|毫秒|毫克|千克|摄氏度|°C|℃|(?:[numµμkM]?g|[mµμu]?mol)/(?:mL|L)|(?:nM|μM|µM|uM|mM|M|mg|kg|g|μg|µg|ug|ng|mL|µL|μL|uL|L|mV|V|mA|A|MPa|kPa|Pa|MHz|kHz|Hz|nm|mm|cm|km|m|ms|s|min|hours?|hr|h|days?|fold)(?![a-zA-Z])'
QUANTITY = re.compile(r'(?<![A-Za-z0-9.])([+−-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(' + UNITS + ')?')
CHANGE = re.compile(r'(increased|decreased|improved|reduced|rose|fell|提高|增加|降低|减少|下降|上升)\s*(?:by\s*|了)?(\d+(?:\.\d+)?)\s*[%％]', re.I)
CONTROL = re.compile(r'\b(?:controls?|baseline|untreated|placebo|reference)\b|对照|基线|参照',re.I)
NEG = re.compile(r'\b(?:not|no|never|unchanged|without)\b|未见|没有|并未|无显著|未显著|不显著|未增加|未降低',re.I)


def measures(text):
    replacements = {'％':'%', '℃':'°C','hours':'h','hour':'h','hr':'h','小时':'h','分钟':'min','秒':'s','天':'days','day':'days'}
    return [(Decimal(m[1].replace('−','-')),replacements.get(m[2],m[2] or '').replace('μ','µ')) for m in QUANTITY.finditer(text)]


def changes(text):
    return [float(m[2]) * (-1 if m[1].lower() in ('decreased','reduced','fell','降低','减少','下降') else 1) for m in CHANGE.finditer(text)]


def core_result(claims):
    for c in sorted(claims,key=lambda c:not c.get('primary')):
        text = c['text']
        if NEG.search(text):
            continue
        values = changes(text)
        if len(values)==1 and values[0] >= -100:
            return values[0], c
    return None, None


def endpoints(claims):
    for c in claims:
        text = c['text']
        pair = list(QUANTITY.finditer(text))
        if len(pair) != 2 or NEG.search(text):
            continue
        a, b = pair
        if a[2] and a[2] == b[2] and re.fullmatch(r'(?:to|到|至)',text[a.end():b.start()].strip(),re.I):
            if len(a[0]+b[0]) <= 18:
                return [a[0],b[0]], c
    return [], {}


def audit_claim(claim, excerpt):
    text = claim['text']
    source = measures(excerpt)
    for number,unit in measures(text):
        if (number,unit) not in source:
            return 'quantity-or-unit-not-in-span'
    pair, _ = endpoints([claim])
    if pair and measures(text) != measures(excerpt) and len(measures(excerpt)) == 2:
        return 'endpoint-order-mismatch'
    if any(v not in changes(excerpt) for v in changes(text)):
        return 'direction-or-magnitude-mismatch'
    if changes(text) and CONTROL.search(text) and not CONTROL.search(excerpt):
        return 'unsupported-reference'
    if bool(NEG.search(text)) != bool(NEG.search(excerpt)) and (changes(text) or re.search(r'显著|significant',text,re.I)):
        return 'negation-mismatch'
    if re.search(r'\b(?:proves?|proven|cures?|guarantees?)\b|证实|治愈|证明',text,re.I) and not re.search(r'\b(?:proves?|proven|cures?|guarantees?)\b|证实|治愈|证明',excerpt,re.I):
        return 'conclusion-stronger-than-source'
    return None


def edit_check(summary,plan):
    docs={'task.md':summary.get('task_text',''),'case.json':summary.get('case_text','')}
    errors=[]
    for op in plan.get('operations',[]):
        src=op.get('source',{}); name=src.get('file'); span=src.get('span')
        if name not in docs:
            item=next((m for m in summary['materials'] if m['name']==name),None)
            if item:
                path=Path(item['path'])
                if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==item['sha256']:
                    docs[name]=read_material(str(path))[0]
        raw=docs.get(name,'')
        if not (isinstance(span,list) and len(span)==2 and all(type(v) is int for v in span) and 0<=span[0]<span[1]<=len(raw)):
            errors.append('invalid source interval')
        elif op.get('op') in ('set_text','replace_text') and str(op.get('text',op.get('new'))) not in raw[span[0]:span[1]]:
            errors.append('replacement outside cited span')
    return {'check':'edit_source_anchor_integrity','status':'fail' if errors else 'pass','errors':errors}


def artwork(spec,layout,svg):
    errors=[]
    try:
        root=ET.fromstring(svg)
        for el in root.iter():
            el.tag=el.tag.split('}')[-1]
        ids={el.get('id'):el for el in root.iter() if el.get('id')}
        claims=[]
        for panel in spec['panels']:
            role=panel['role']
            if 'visual-'+role not in ids:
                errors.append(role+': missing visual')
            for c in panel['claims']:
                if not c.get('selected'):continue
                visible=''.join(ids['claim-'+c['id']].findall('text')[-1].itertext())
                if ''.join(visible.split())!=''.join(c['text'].split()):
                    errors.append(c['id']+': shown text differs from claim')
                if role=='results':claims.append(c)
        result=layout['visuals']['results'];value,c=core_result(claims)
        group=ids['visual-results']
        if c:
            bars=group.findall('rect');numbers=[el.text for el in group.findall('text')]
            if result.get('claim_id')!=c['id'] or result.get('source')!=c['source'] or result.get('change_percent')!=value:
                errors.append('result source or signed value mismatch')
            if CONTROL.search(c['text']):
                if result.get('type')!='relative_bars' or result.get('control')!=100 or result.get('treatment')!=100+value or len(bars)!=2:
                    errors.append('relative scale mismatch')
                else:
                    base=float(group.find('line').get('y1'))
                    for bar,amount,color in zip(bars,(100,100+value),('#8a9aa8','#e08214')):
                        height=float(bar.get('height'))
                        if (abs(height-110*amount/max(100,100+value))>.11 or abs(float(bar.get('y'))+height-base)>.15 or
                            bar.get('fill')!=color or '%g'%amount not in numbers):
                            errors.append('bar height, zero baseline, color or label mismatch')
            elif result.get('type')!='signed_change' or '%+g%%'%value not in numbers:
                errors.append('signed result mismatch')
        else:
            pair, origin = endpoints(claims)
            if pair:
                if (result.get('values') != pair or result.get('source') != origin.get('source') or
                        group.findtext('text') != ' → '.join(pair)):
                    errors.append('before/after labels or source mismatch')
            elif result.get('type') != 'evidence_focus':
                errors.append('unsupported numerical encoding')
        if hashlib.sha256(svg.encode('utf8')).hexdigest()!=layout.get('svg_sha256'):
            errors.append('SVG changed after build')
    except (ET.ParseError,KeyError,ValueError,TypeError,IndexError,AttributeError) as exc:
        errors.append('Incomplete artwork: '+str(exc))
    return {'check':'visual_encoding','status':'fail' if errors else 'pass','errors':errors}
