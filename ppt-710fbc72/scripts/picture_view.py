import math
import re
import struct
from pathlib import Path

from deck_integrity import P, A


def labels(text):
    refs = re.findall(r'(?:figure|fig\.?|图)\s*0*(\d+)([A-Za-z]?)', text, re.I)
    return list(dict.fromkeys('Figure %d%s' % (int(n), suffix.lower()) for n, suffix in refs))


def view(pic):
    src = pic.find(P+'blipFill/'+A+'srcRect')
    xf = pic.find(P+'spPr/'+A+'xfrm')
    crop = {}
    for side in 'ltrb':
        v = src.get(side, '0') if src is not None else '0'
        crop[side] = round(float(v[:-1])*1000) if v.endswith('%') else int(v)
    transform = {}
    if xf is not None:
        for k in ('flipH', 'flipV'):
            if xf.get(k) in ('true', '1'): transform[k] = '1'
        if int(xf.get('rot', '0')): transform['rot'] = str(int(xf.get('rot')))
    return {'crop': crop, 'transform': transform}


def bind(pictures, text):
    refs = labels(text)
    available = list(refs)
    for pic in pictures:
        candidates = [v for v in labels(pic['description']) if v in available]
        if len(candidates) == 1:
            pic.update(label=candidates[0], basis='source picture metadata')
            available.remove(candidates[0])
    if len(pictures) == 2 and all(p.get('center') for p in pictures):
        directions = {'left':(0,0),'左':(0,0),'right':(0,1),'右':(0,1),
                      'top':(1,0),'上':(1,0),'bottom':(1,1),'下':(1,1)}
        for m in re.finditer(r'((?:figure|fig\.?|图)\s*0*\d+[a-z]?)\s*[(（]\s*(left|right|top|bottom|左|右|上|下)(?:图|侧| panel)?\s*[)）]', text,re.I):
            ref = labels(m[1])[0]
            axis,which = directions[m[2].lower()]
            ordered = sorted(pictures, key=lambda p:p['center'][axis])
            candidate = ordered[which]
            if abs(ordered[0]['center'][axis]-ordered[1]['center'][axis]) < 91440:
                continue
            if candidate.get('label') not in (None,ref) or (ref not in available and candidate.get('label') != ref):
                candidate['conflict'] = 'metadata and spatial reference disagree'
            else:
                candidate.update(label=ref, basis='source position: '+m[2])
                if ref in available:
                    available.remove(ref)
    pending = [p for p in pictures if not p.get('label')]
    if len(pending)==len(available)==1 and len(refs)==len(pictures):
        pending[0].update(label=available[0], basis='unique reference')
    elif available:
        for pic in pending:
            pic['candidates'] = available[:]


def dimensions(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return struct.unpack('>II', data[16:24])
    if data.startswith(b'\xff\xd8'):
        i = 2
        while i+4 <= len(data) and data[i] == 255:
            if data[i+1] == 255:
                i += 1
                continue
            if data[i+1] in (192,193,194,195,197,198,199,201,202,203,205,206,207):
                return struct.unpack('>HH',data[i+5:i+9])[::-1]
            i += 2 + int.from_bytes(data[i+2:i+4], 'big')
    raise ValueError('unsupported or damaged PNG/JPEG')


def effective(data, item):
    w, h = dimensions(data)
    crop = item.get('crop', {})
    w *= 1-(crop.get('l',0)+crop.get('r',0))/100000.0
    h *= 1-(crop.get('t',0)+crop.get('b',0))/100000.0
    if w <= 0 or h <= 0: raise ValueError('empty picture crop')
    return w, h


def rotated(w, h, item):
    angle = math.radians(int(item.get('transform',{}).get('rot',0))/60000)
    c, s = abs(math.cos(angle)), abs(math.sin(angle))
    return w*c+h*s, w*s+h*c


def contain(path, region, item):
    x,y,w,h = region
    iw,ih = effective(Path(path).read_bytes(), item)
    rw,rh = rotated(iw,ih,item)
    scale = min(w/rw,h/rh)
    nw,nh = int(iw*scale),int(ih*scale)
    if min(nw,nh) < 1: raise ValueError('picture has no usable area')
    return x+(w-nw)//2,y+(h-nh)//2,nw,nh
