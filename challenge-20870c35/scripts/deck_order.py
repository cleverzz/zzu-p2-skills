import posixpath
import xml.etree.ElementTree as ET
from urllib.parse import unquote
from deck_integrity import P, A, R


def rel_file(part):
    folder, name = posixpath.split(part)
    return posixpath.join(folder, '_rels', name + '.rels')


def links(read, part, kind):
    rels = ET.fromstring(read(rel_file(part)))
    return {r.get('Id'): posixpath.normpath(posixpath.join(posixpath.dirname(part), unquote(r.get('Target')))).lstrip('/')
            for r in rels if r.get('Type', '').endswith('/'+kind) and r.get('TargetMode') != 'External'}


def slide_order(read):
    part = 'ppt/presentation.xml'
    targets = links(read, part, 'slide')
    nodes = ET.fromstring(read(part)).find(P+'sldIdLst')
    pages = [targets[n.get(R+'id')] for n in nodes.findall(P+'sldId')]
    if not pages or len(set(pages)) != len(pages):
        raise ValueError('Missing or repeated slide reference')
    return pages


def speaker_part(read, part, required=True):
    notes = list(links(read, part, 'notesSlide').values())
    if not required and not notes:
        return None
    if len(notes) != 1 or list(links(read, notes[0], 'slide').values()) != [part]:
        raise ValueError('Ambiguous or missing notes relationship: '+part)
    return notes[0]


def inspect(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        result = []
        for i,part in enumerate(slide_order(z.read),1):
            root = ET.fromstring(z.read(part))
            objects = []
            for shape in root.iter():
                if shape.tag not in (P+'sp',P+'pic',P+'graphicFrame'):
                    continue
                nv = shape.find('.//'+P+'cNvPr')
                if nv is not None:
                    objects.append({'id': nv.get('id'), 'name': nv.get('name'),
                                    'text': ' '.join(t.text or '' for t in shape.iter(A+'t'))[:160]})
            result.append({'page': i, 'part':part, 'notes':speaker_part(z.read,part,False),'objects':objects})
        return result


if __name__ == '__main__':
    import sys, json
    print(json.dumps(inspect(sys.argv[1]), ensure_ascii=False, indent=2))
