import re


SPLIT = re.compile(r'[;；。！？\n]|(?<!\d)\.(?=\s|$)|\s+(?:and|but|whereas|while)\s+|[，,](?!\d)|以及|而(?=[A-Z])',re.I)
POLARITY = re.compile(r'\b(?:not|no|never|without|neither|failed to|non[-‑ ]?significan(?:t|ce|tly)|insignificant)\b|并未|未见|未能|没有|无显著|不显著|未观察|差异无统计学意义|未达显著',re.I)
MONTH = re.compile(r'\bMay\s+(?:(?:19|20)\d{2}|[12]?\d|3[01])\b|\b(?:in|during|since|through|from|until|by)\s+May\b|\b\d{1,2}\s+May\b',re.I)
TENTATIVE = re.compile(r'\b(?:may|might|suggests?|could|hypothesized|predicted|potentially)\b|可能|推测|提示|假设',re.I)
UP = re.compile(r'\b(?:increase[ds]?|rose|higher|improve[ds]?)\b|上升|提高|增加',re.I)
DOWN = re.compile(r'\b(?:decrease[ds]?|fell|lower|reduce[ds]?)\b|下降|降低|减少',re.I)
IDENTITY = re.compile(r'(?<![A-Za-z0-9])(?:[A-Z](?:[A-Z0-9_-]+)?|[A-Za-z]+\d+)(?![A-Za-z0-9])')
VALUE = re.compile(r'(?<![\d.])([+−-]?\d+(?:\.\d+)?)\s*(%|％|mM|nM|µM|μM|mg/mL|mg|kg|mL|°C|小时|分钟|hours?|min|h|s)(?![A-Za-z])')


def facts(text):
    for part in SPLIT.split(text):
        textpart = part.strip(' .。')
        if not textpart:
            continue
        pairs = [(m[1].replace('−','-'),m[2].replace('％','%').replace('μ','µ')) for m in VALUE.finditer(part)]
        signs = [k for k,pat in (('up',UP),('down',DOWN)) if pat.search(part)]
        ids = sorted(set(IDENTITY.findall(VALUE.sub('',part))))
        yield {'clause':textpart, 'quantities':pairs, 'entities':ids,'direction':signs,
               'negative':bool(POLARITY.search(part)), 'tentative':bool(TENTATIVE.search(MONTH.sub(' ',part)))}


def match(slide):
    sources = []
    for j,e in enumerate(slide.get('evidence') or []):
        for f in facts(e.get('quote') or ''):
            sources.append(dict(f, evidence_index=j))
    errors, bindings = [], []
    if not sources or slide.get('role') in ('title','outline'):
        return errors, bindings
    for line in [slide.get('title','')] + (slide.get('bullets') or []) + (slide.get('bullets_right') or []):
        for claim in facts(line):
            text = claim['clause'].casefold()
            exact = [f for f in sources if text == f['clause'].casefold()]
            values = set(claim['quantities'])
            comparisons = [f for f in sources if values & set(f['quantities'])]
            if not exact and values and comparisons:
                coherent = [f for f in comparisons if values.issubset(set(f['quantities']))]
                # A new pair of quantities is a conflict only when the source explicitly pairs those units.
                units = {u for v,u in values}
                if not coherent and len(units)>1 and any(units.issubset({u for v,u in f['quantities']}) for f in comparisons):
                    errors.append('unmatched condition and outcome: '+text[:120]);continue
                if coherent:
                    comparisons = coherent
                for entity in claim['entities']:
                    known = [f for f in sources if entity in f['entities'] and f['quantities']]
                    if known and not any(entity in f['entities'] for f in comparisons) and claim['direction']:
                        errors.append('quantity assigned to different entity: '+entity)
                if claim['direction'] and all(f['direction'] and set(f['direction']).isdisjoint(claim['direction']) for f in comparisons):
                    errors.append('effect direction differs at matched value: '+text[:120])
            if not exact:
                related = comparisons or [f for f in sources if len(text)>=9 and text in f['clause'].casefold()]
                if related and all(f['negative'] for f in related) and not claim['negative'] and (len(text)>10 or claim['direction']):
                    errors.append('negation removed: '+text[:120])
                if related and all(f['tentative'] for f in related) and not claim['tentative'] and claim['direction']:
                    errors.append('uncertainty removed: '+text[:120])
            if exact or values:
                bindings.append(dict(claim, evidence_candidates=sorted({f['evidence_index'] for f in exact or comparisons})))
    return sorted(set(errors)), bindings
