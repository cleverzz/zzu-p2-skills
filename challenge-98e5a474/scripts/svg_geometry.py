import re
import xml.etree.ElementTree as ET
from decimal import Decimal

TOKEN = re.compile(r'[A-Za-z]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][+-]?\d+)?')


def segments(data):
    if TOKEN.sub('', data).strip(' ,\n\t\r'):
        raise ValueError('invalid path syntax')
    tokens = TOKEN.findall(data)
    if not tokens or tokens[0] not in ('M','m'):
        raise ValueError('expected initial moveto')
    i, cmd, pos, result = 0, '', (Decimal(0), Decimal(0)), []
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        op = cmd.upper()
        length = {'M':2, 'H':1, 'V':1, 'L':2, 'C':6, 'Q':4}.get(op)
        if not length or (op == 'M' and i != 1) or i + length > len(tokens):
            raise ValueError('use one open M/L/H/V/Q/C path; split or expand other commands first')
        args = tokens[i:i+length]
        if any(a.isalpha() for a in args):
            raise ValueError('incomplete path segment')
        coords = [Decimal(a) + (pos[(j + (op == 'V')) % 2] if cmd.islower() else 0) for j,a in enumerate(args)]
        i += length
        if op == 'H':
            coords.append(pos[1]); op = 'L'
        elif op == 'V':
            coords.insert(0, pos[0]); op = 'L'
        points = list(zip(coords[::2], coords[1::2]))
        if op == 'M':
            cmd = 'l' if cmd.islower() else 'L'
        else:
            result.append((op, [pos] + points))
        pos = points[-1]
    if not result:
        raise ValueError('path has no drawable segment')
    return result


def reverse_path(data):
    def xy(pt):
        return ' '.join(map(str, pt))
    items = segments(data)
    return 'M' + xy(items[-1][1][-1]) + ''.join(' ' + kind + ' '.join(map(xy, pts[-2::-1])) for kind,pts in reversed(items))


def shape_points(el):
    if el.tag.split('}')[-1] == 'path':
        return segments(el.attrib['d'])
    return [('L', [(Decimal(el.attrib['x'+n]), Decimal(el.attrib['y'+n])) for n in ('1','2')])]


def audit_geometry(original, edited, plan):
    before, after = ET.parse(original).getroot(), ET.parse(edited).getroot()
    def shapes(root):
        return [el for el in root.iter() if el.tag.split('}')[-1] in ('path','line','polyline','polygon','rect','ellipse','circle')]
    a, b = shapes(before), shapes(after)
    if len(a) != len(b):
        return ['shape inventory changed']
    reverse = set()
    for op in plan.get('operations', []):
        if op['op'] == 'reverse_line':
            target = [el for el in before.iter() if el.get('id') == op['id']]
            if len(target) != 1 or len(shapes(target[0])) != 1:
                return ['ambiguous reversal target: ' + op['id']]
            reverse.add(shapes(target[0])[0])
    errors = []
    for j,(old,new) in enumerate(zip(a,b)):
        key = old.get('id') or str(j)
        if old.tag != new.tag or old.get('id') != new.get('id'):
            errors.append(key + ':shape identity changed')
        elif old in reverse:
            expected = [(k, pts[::-1]) for k,pts in reversed(shape_points(old))]
            if shape_points(new) != expected:
                errors.append(key + ':wrong path or controls')
        elif any(old.get(k) != new.get(k) for k in ('d','x1','x2','y1','y2','x','y','width','height','points','transform','cx','cy','r','rx','ry')):
            errors.append(key + ':unplanned geometry change')
    return errors
