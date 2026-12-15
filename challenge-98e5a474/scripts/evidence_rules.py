import re


FIG = re.compile(r'(?:figure|fig\.?|图)[ \t]*0*(\d+)([a-z]?)(?![a-z0-9])', re.I)
CAPTION = re.compile(r'(?im)^[ \t]*(?:figure|fig\.?|图)[ \t]*0*\d+[a-z]?(?=[ \t:：.。|–—-])')


def target_ranges(text, target):
    match = re.search(r'(\d+)([a-z]?)', str(target or ''), re.I)
    if not match:
        return None
    number, panel = int(match[1]), match[2].lower()
    def wanted(m):
        return int(m[1]) == number and (not panel or panel == m[2].lower())
    cuts = {0, len(text)}
    cuts.update(m.start() for m in CAPTION.finditer(text))
    cuts.update(m.end() for m in re.finditer(r'\f|\r?\n[ \t]*\r?\n', text))
    cuts = sorted(cuts)
    spans = []
    for a,b in zip(cuts, cuts[1:]):
        segment = text[a:b]
        refs = list(FIG.finditer(segment))
        if not refs:
            continue
        if CAPTION.match(segment) or re.match(r'^.{0,25}(?:figure|fig\.?|图)\s*\d+\s*[:：]',segment,re.I):
            if wanted(refs[0]):
                spans.append([a,b])
        elif all(wanted(m) for m in refs):
            spans.append([a,b])
        else:
            for sentence in re.finditer(r'.+?(?:[。！？]|(?<=[a-zA-Z0-9])[.!?](?=\s)|\Z)', segment, re.S):
                found = list(FIG.finditer(sentence[0]))
                if found and all(wanted(m) for m in found):
                    spans.append([a+sentence.start(),a+sentence.end()])
    return spans


CROSS = re.compile(r'\b([A-Za-z][\w-]*)\s+(activates|inhibits)\s+([A-Za-z][\w-]*)\.\s+((?:It|The latter)\s+(?:then\s+)?(inhibits|activates)\s+([A-Za-z][\w-]*))\b',re.I)
PRONOUN = re.compile(r'^(?:it|this|that|they|the latter|the former|latter|former)(?:\s+then)?$',re.I)


def cross_claim(m):
    return m[3], m[6], 'activation' if m[5].lower() == 'activates' else 'inhibition'
