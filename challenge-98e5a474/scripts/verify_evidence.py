import hashlib
import math
import re
from pathlib import Path
from decimal import Decimal

from extract_entities import read_material, FOLD_CHANGE
from evidence_rules import target_ranges, CROSS, cross_claim, PRONOUN


def clean(text):
    return re.sub(r'\s+', ' ', str(text)).strip()


def contains(text, label):
    label = clean(label)
    if not label:
        return False
    pattern = re.escape(label)
    if re.match('[A-Za-z0-9_]', label):
        pattern = r'(?<![A-Za-z0-9_])' + pattern
    if re.search('[A-Za-z0-9_]$', label):
        pattern += r'(?![A-Za-z0-9_])'
    return bool(re.search(pattern, clean(text)))


def number_present(text, value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        return False
    values = re.findall(r'(?<![\w.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?', text.replace('−', '-'), re.ASCII)
    return any(Decimal(v) == Decimal(str(value)) for v in values)


def verify_sources(summary, er=None, plan=None):
    documents = {'task.md': summary.get('task_text', ''), 'case.json': summary.get('case_text', '')}
    materials = {m['name']: m for m in summary.get('materials', [])}
    errors, checked = [], []
    scope = {item['file']: item['spans'] for item in (er or {}).get('scope_ranges', [])}

    def excerpt(source, key):
        source = source or {}
        name, span = source.get('file'), source.get('span')
        if name not in documents and name in materials:
            m = materials[name]
            documents[name] = ''
            try:
                actual = hashlib.sha256(Path(m['path']).read_bytes()).hexdigest()
                if m.get('sha256') and actual != m['sha256']:
                    errors.append(name + ':changed-after-parse')
                documents[name] = read_material(m['path'])[0] or ''
                if er is not None and summary.get('target_figure'):
                    real = target_ranges(documents[name], summary['target_figure'])
                    if real:
                        scope[name] = real
                    elif name not in scope:
                        errors.append(name + ':missing-target-scope')
            except OSError:
                errors.append(name + ':unreadable')
        text = documents.get(name) or ''
        if not (isinstance(span, list) and len(span) == 2 and all(type(i) is int for i in span)
                and 0 <= span[0] < span[1] <= len(text)):
            errors.append(key + ':invalid-span')
            return ''
        a, b = span
        if name in scope and not any(lo <= a and b <= hi for lo, hi in scope[name]):
            errors.append(key + ':outside-target')
        checked.append(key)
        return clean(text[a:b])

    if plan is not None:
        for i, op in enumerate(plan.get('operations', [])):
            key = 'edit:%d' % i
            text = excerpt(op.get('source'), key)
            if op.get('op') in ('set_text', 'replace_text') and not contains(text, op.get('text', op.get('new', ''))):
                errors.append(key + ':replacement-not-supported')
    else:
        nodes = {e['id']: e for e in er['entities'] if e.get('selected', e.get('kind') != 'unit_value')}
        by_name = {e['text']: e for e in nodes.values()}
        def names(node):
            return [node.get('text', '')] + list(node.get('aliases') or [])
        for eid, node in nodes.items():
            text = excerpt(node.get('source'), eid)
            if not any(contains(text, label) for label in names(node)):
                errors.append(eid + ':name-mismatch')
        for i, rel in enumerate(er.get('relations', [])):
            if not rel.get('selected', True):
                continue
            key = 'relation:%d' % i
            text = excerpt(rel.get('source'), key)
            evidence = clean(rel.get('evidence') or '')
            if evidence and rel.get('type') != 'sequence' and evidence not in text:
                errors.append(key + ':quote-mismatch')
            ends = []
            for side in ('from', 'to'):
                node = nodes.get(rel.get(side + '_id')) or by_name.get(rel.get(side), {})
                labels = names(node) if node else [rel.get(side, '')]
                label = next((s for s in labels if contains(text, s)), None)
                if not label:
                    errors.append(key + ':' + side + '-missing')
                ends.append(label)
            if all(ends) and rel.get('type') in ('activation', 'inhibition'):
                phrase = evidence or text
                linked = CROSS.search(text)
                if linked and ends[0] in (linked[3], linked[6]) and ends[1] in (linked[3], linked[6]):
                    if tuple(ends + [rel['type']]) != cross_claim(linked):
                        errors.append(key + ':cross-sentence-direction')
                    if not rel.get('coreference_reason'):
                        errors.append(key + ':confirm-antecedent')
                if any(PRONOUN.fullmatch(v) for v in ends):
                    errors.append(key + ':pronoun-as-entity')
                for left, right, reversed_order in [(ends[0], ends[1], False), (ends[1], ends[0], True)]:
                    if not phrase.startswith(left) or not phrase.rstrip('.。').endswith(right):
                        continue
                    verb = phrase.rstrip('.。')[len(left):-len(right)].strip().lower()
                    if not verb or len(verb) > 40:
                        continue
                    if re.fullmatch(r'(?:is |was )?(?:inhibits?|inhibited|抑制|阻断)(?: by)?', verb):
                        kind = 'inhibition'
                    elif re.fullmatch(r'(?:is |was )?(?:activates?|activated|激活|促进)(?: by)?', verb):
                        kind = 'activation'
                    else:
                        continue
                    if kind != rel['type'] or reversed_order != verb.endswith(' by'):
                        errors.append(key + ':predicate-or-direction')
        for data in er.get('data_values', []):
            if not data.get('selected', True):
                continue
            key = str(data.get('id', 'value'))
            text = excerpt(data.get('source'), key)
            if not number_present(text, data.get('value')) or clean(data.get('unit', '')) not in text:
                errors.append(key + ':value-or-unit')
            if data.get('entity') and not contains(text, data['entity']):
                errors.append(key + ':wrong-entity')
        encoding = er.get('data_encoding') or {}
        for eid, value in (encoding.get('values') or {}).items():
            text = excerpt((encoding.get('sources') or {}).get(eid), 'fill:' + eid)
            if not number_present(text, value):
                errors.append(eid + ':value-not-in-span')
            if encoding.get('unit') and encoding['unit'] not in text:
                errors.append(eid + ':unit-not-in-span')
            matches = [m for m in FOLD_CHANGE.finditer(text) if m.group(1) in names(nodes.get(eid, {}))]
            if matches and not any(float(m.group(2)) == value for m in matches):
                errors.append(eid + ':wrong-value-for-entity')
    return {'check': 'edit_source_anchor_integrity' if plan is not None else 'source_anchor_integrity',
            'status': 'fail' if errors else 'pass', 'checked': len(checked), 'errors': errors}
