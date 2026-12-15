import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote

A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
P = '{http://schemas.openxmlformats.org/presentationml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check(name, errors):
    return {'check': name, 'status': 'fail' if errors else 'pass', 'errors': errors[:40]}


def relationships(deck, name):
    directory, file = posixpath.split(name)
    rels = posixpath.join(directory, '_rels', file + '.rels')
    return {r.get('Id'): (r.get('Type').split('/')[-1],
            posixpath.normpath(posixpath.join(directory, unquote(r.get('Target')))).lstrip('/'))
            for r in ET.fromstring(deck.read(rels)) if r.get('TargetMode') != 'External'}


def normalize(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def paragraphs(root):
    return [normalize(''.join(t.text or '' for t in p.iter(A+'t'))) for p in root.iter(A+'p')]


def audit_inheritance(deck, part, rel, page, expected):
    def linked(links, kind):
        hits = [target for role,target in links.values() if role == kind]
        if len(hits) != 1:
            raise ValueError('%s: expected one %s' % (part, kind))
        return hits[0]
    layout = linked(rel, 'slideLayout')
    master = linked(relationships(deck,layout), 'slideMaster')
    theme = linked(relationships(deck,master), 'theme')
    def key(ph):
        return (ph.get('type','obj'), ph.get('idx','0'))
    slots = {key(ph) for ph in ET.fromstring(deck.read(layout)).iter(P+'ph')}
    used = [key(ph) for ph in page.iter(P+'ph')]
    errors = []
    if expected.get('layout_part') != layout or expected.get('master_part') != master:
        errors.append(part+': layout/master link differs from plan')
    if len(used) != len(set(used)) or set(used)-slots:
        errors.append('%s: duplicate or unbound placeholders %s' % (part, sorted(set(used)-slots)))
    for kind in ('title','ctrTitle','sldNum'):
        if any(k[0]==kind for k in slots) and not any(k[0]==kind for k in used):
            errors.append(part+': missing '+kind)
    return {'slide':part, 'layout':layout, 'master':master, 'theme':theme, 'placeholders':used}, errors


def audit_package(pptx, materials, spec, edit, build, plan, render):
    root = Path(pptx).parent
    errors, images, template, outputs = [], [], [], []
    inheritance = []
    plans = {s['number']:s for s in build.get('slides_detail',[])}
    try:
        checksum = sha(pptx)
        if checksum != (edit.get('edited_sha256') if edit else build.get('output_sha256')):
            errors.append('deck changed after build or edit')
        if checksum != render.get('deck_sha256'):
            outputs.append('deck and rendered files are from different revisions')
        previews = [Path(p) for p in render.get('pngs', [])]
        if len(set(previews)) != len(spec['slides']):
            outputs.append('missing or repeated page preview')
        for f in [root/'presentation.pdf'] + previews:
            if f.resolve().parent not in (root.resolve(), (root/'preview').resolve()) or not f.is_file() or sha(f) != render.get('file_hashes',{}).get(f.name):
                outputs.append('missing or stale export: '+f.name)
        source = root/'source_original.pptx' if edit else Path(materials)/(spec.get('template') or build['template'])
        if sha(source) != (edit.get('source_sha256') if edit else build.get('template_sha256')):
            template.append('source file changed')
        with zipfile.ZipFile(pptx) as deck, zipfile.ZipFile(source) as original:
            for part in original.namelist():
                if part.startswith(('ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/')) and not part.endswith('/'):
                    if part not in deck.namelist() or deck.read(part)!=original.read(part):
                        template.append(part)
            pres = 'ppt/presentation.xml'
            links = relationships(deck,pres)
            manifest = ET.fromstring(deck.read(pres))
            order = [links[n.get(R+'id')][1] for n in manifest.find(P+'sldIdLst')]
            if edit:
                from deck_order import slide_order
                if slide_order(original.read)!=order:
                    errors.append('presentation order changed during local edit')
            if len(order)!=len(spec['slides']) or len(set(order))!=len(order):
                errors.append('invalid slide order or count')
            if manifest.find(P+'sldSz').attrib != ET.fromstring(original.read(pres)).find(P+'sldSz').attrib:
                template.append('slide size')
            for i,(part,slide) in enumerate(zip(order,spec['slides']),1):
                label='s%d:' % i
                page=ET.fromstring(deck.read(part))
                rel=relationships(deck,part)
                text=paragraphs(page)
                ops=[op for op in plan.get('operations',[]) if op.get('slide')==i] if edit else []
                if not edit:
                    chain, problems = audit_inheritance(deck,part,rel,page,plans.get(i,{}))
                    inheritance.append(chain)
                    template.extend(problems)
                    expected=[slide.get('title')] + list(slide.get('bullets') or []) + list(slide.get('bullets_right') or [])
                    for phrase in expected:
                        if phrase and normalize(phrase) not in text:
                            errors.append(label+'missing or altered content: '+str(phrase)[:80])
                    if part!='ppt/slides/slide%d.xml'%i:
                        errors.append(label+'order differs from generated page map')
                elif not ops and (part not in original.namelist() or original.read(part)!=deck.read(part)):
                    errors.append(label+'unplanned page change')
                notes=[target for kind,target in rel.values() if kind=='notesSlide']
                if len(notes)!=1 or ('slide',part) not in relationships(deck,notes[0]).values():
                    errors.append(label+'unlinked notes')
                else:
                    note_root = ET.fromstring(deck.read(notes[0]))
                    bodies = [s for s in note_root.iter(P+'sp') if any(ph.get('type')=='body' for ph in s.iter(P+'ph'))]
                    actual = normalize(' '.join(p for body in bodies or [note_root] for p in paragraphs(body)))
                    wanted = next((op['text'] for op in reversed(ops) if op['op']=='set_notes'),slide.get('notes'))
                    if (not edit or any(op['op']=='set_notes' for op in ops)) and (not wanted or normalize(wanted) != actual):
                        errors.append(label+'speaker notes differ from plan')
                    if edit and not any(op['op']=='set_notes' for op in ops) and original.read(notes[0])!=deck.read(notes[0]):
                        errors.append(label+'unplanned notes change')
                for op in ops:
                    if op['op'] in ('replace_image','insert_image'):
                        ref = op['image']
                        file = Path(materials)/(ref['path'] if isinstance(ref,dict) else ref)
                        blobs = []
                        for pic in page.iter(P+'pic'):
                            if op['op']=='replace_image' and op.get('id') is not None and pic.find('.//'+P+'cNvPr').get('id')!=str(op['id']):
                                continue
                            rid = pic.find(P+'blipFill/'+A+'blip').get(R+'embed')
                            if rid in rel:
                                blobs.append(hashlib.sha256(deck.read(rel[rid][1])).hexdigest())
                        if not file.is_file() or sha(file) not in blobs:
                            images.append(label+'edit target image mismatch')
                    if op['op'] in ('set_text','set_bullets'):
                        targets=[s for s in page.iter(P+'sp') if (any(v.get('id')==str(op['id']) for v in s.iter(P+'cNvPr')) if op.get('id') is not None else any(ph.get('idx','0')==str(op.get('ph')) for ph in s.iter(P+'ph')))]
                        values=op.get('bullets') or [op.get('text')]
                        if len(targets)!=1 or any(normalize(v) not in paragraphs(targets[0]) for v in values):
                            errors.append(label+'edited shape mismatch')
                image=slide.get('image') or {}
                if not edit:
                    from picture_view import effective, view
                    pictures = list(page.iter(P+'pic'))
                    for j,pic in enumerate(pictures):
                        blip = pic.find(P+'blipFill/'+A+'blip')
                        file_part = rel[blip.get(R+'embed')][1]
                        iw,ih = effective(deck.read(file_part), view(pic))
                        ext = pic.find(P+'spPr/'+A+'xfrm/'+A+'ext')
                        if ext is None or abs(int(ext.get('cx'))*ih - int(ext.get('cy'))*iw) > max(iw,ih)*2:
                            images.append(label+'picture %d has wrong displayed aspect ratio' % (j+1))
                        if slide.get('pictures'):
                            expected_picture = slide['pictures'][j]
                            if expected_picture.get('label') and pic.find('.//'+P+'cNvPr').get('name') != expected_picture['label']:
                                images.append(label+'embedded figure label mismatch')
                if image and not any(op['op']=='replace_image' for op in ops):
                    paths=[rel[b.get(R+'embed')][1] for b in page.iter(A+'blip') if b.get(R+'embed') in rel]
                    file=Path(materials)/(image.get('path') or '')
                    if not paths or (file.is_file() and sha(file) not in [hashlib.sha256(deck.read(path)).hexdigest() for path in paths]):
                        images.append(label+'embedded figure differs from referenced image')
                    for key in ('caption','credit'):
                        if not edit and image.get(key) and normalize(image[key]) not in ' '.join(text):
                            images.append(label+'missing '+key)
    except (OSError,KeyError,ValueError,ET.ParseError,zipfile.BadZipFile,TypeError,AttributeError,IndexError) as exc:
        errors.append('could not verify package: '+str(exc))
    return [check('delivered_slide_content',errors),check('embedded_figure_identity',images),
            dict(check('master_layout_theme_bytes',template), pages=inheritance),check('render_version',outputs)]
