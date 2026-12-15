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
    pending = [pic for pic in pictures if not pic.get('label')]
    if available and len(available) == len(pending):
        for pic, label in zip(pending, available):
            pic.update(label=label, basis='unique reference' if len(pictures)==1 else 'source order; verify visually')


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
