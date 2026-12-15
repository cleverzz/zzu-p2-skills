from collections import Counter
import hashlib
import math
import re
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from deck_integrity import P, A, R, relationships, paragraphs, sha, check


def add_objects(slide, layout, master, number, entries, rels, overrides):
    from pptx_lib import slide_xml, _picture, image_box, _image_region, CT, PT
    pics = slide.get('pictures') or []
    tables = slide.get('tables') or []
    count = len(pics)+len(tables)
    position = 'bottom' if count > 1 else 'right'
    if not slide.get('bullets'):
        position = 'full'
    if any(p.get('sha256') != sha(p['path']) for p in pics):
        raise ValueError('one or more extracted pictures differ from the source deck')
    gap = 12*PT
    trials = []
    vertical = any(re.search(r'position: (top|bottom|上|下)',p.get('basis',''),re.I) for p in pics)
    choices = ['right','bottom'] if slide.get('bullets') else ['full']
    for pos in choices:
        x,y,w,h = _image_region(pos,layout,master)
        cols = 1 if vertical or count==1 else 2
        rows = math.ceil(count / cols)
        cw,ch = (w-gap*(cols-1))//cols,(h-gap*(rows-1))//rows
        if min(cw,ch) <= 0:
            continue
        candidate = dict(slide,image=dict(slide.get('image') or {},position=pos))
        _,estimated = slide_xml(candidate,layout,master,'reserve',None,number)
        pt = (estimated.get('body') or {}).get('pt',24)
        sizes = [image_box(p['path'], (0,0,cw,ch),p)[2:] for p in pics]
        dense = any(ch < 22*PT*len(ET.fromstring(t).findall(A+'tr')) for t in tables)
        area = min([a*b for a,b in sizes] or [cw*ch])
        score = (not estimated['overflow'] and not dense, pt>=18, area, pt)
        trials.append((score,pos,(x,y,cw,ch,cols)))
    if not trials:
        raise ValueError('No usable target region for figures or tables')
    _,position,(x,y,cw,ch,cols) = max(trials,key=lambda v:v[0])
    slots = list(range(count))
    if len(pics)==2 and not tables and all(item.get('center') for item in pics):
        if pics[0]['center'][int(vertical)] > pics[1]['center'][int(vertical)]:
            slots.reverse()
    def cell(j):
        j=slots[j]
        return x+(cw+gap)*(j%cols),y+(ch+gap)*(j//cols),cw,ch
    image = dict(slide.get('image') or {}, position=position)
    xml, fit = slide_xml(dict(slide,image=image),layout,master,'rId2' if pics else 'reserve',None,number)
    shapes = []
    fit['objects'] = []
    fit['selected_position'] = position
    fit['layout_trials'] = [{'position':pos,'fits':score[0],'body_pt':score[3],'minimum_area_emu2':score[2]} for score,pos,_ in trials]
    for j,item in enumerate(pics):
        path = Path(item['path'])
        rid = 'rId2'
        if j:
            ext = path.suffix.lower().lstrip('.')
            if ext=='jpg':ext='jpeg'
            if ext not in ('png','jpeg'):raise ValueError('unsupported raster format')
            part='ppt/media/migrated-%d-%d.%s'%(number,j,ext)
            entries[part]=path.read_bytes()
            rid='rIdPic%d'%j
            rels.append((rid,R[1:-1]+'/image','../media/'+os.path.basename(part)))
            if not any(n.get('Extension','').lower()==ext for n in overrides):
                ET.SubElement(overrides,'{%s}Default'%CT,{'Extension':ext,'ContentType':'image/'+ext})
        box=image_box(str(path),cell(j),item)
        shapes.append(_picture(rid,item.get('label') or path.name,box,shape_id=100+j,item=item))
        fit['objects'].append({'type':'picture','box':box,'sha256':sha(path),'label':item.get('label')})
    for j,table in enumerate(tables,len(pics)):
        tx,ty,tw,th=cell(j)
        node=ET.fromstring(table)
        columns=list(node.find(A+'tblGrid')); lines=node.findall(A+'tr')
        if not lines or not columns:raise ValueError('empty table')
        weights=[max(1,int(col.get('w','1'))) for col in columns]
        for col,weight in zip(columns,weights):col.set('w',str(round(tw*weight/sum(weights))))
        row_h=min(40*PT,th//len(lines))
        if row_h<22*PT:fit['overflow'].append('dense table')
        for row in lines:row.set('h',str(row_h))
        th=row_h*len(lines)
        for run in node.iter(A+'r'):
            props=run.find(A+'rPr')
            if props is None:
                props=ET.Element(A+'rPr');run.insert(0,props)
            props.set('sz','1600')
        frame='<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="Table %d"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></p:xfrm><a:graphic><a:graphicData uri="%s/table">%s</a:graphicData></a:graphic></p:graphicFrame>'
        shapes.append(frame%(100+j,j+1,tx,ty,tw,th,A[1:-1].rsplit('/',1)[0],ET.tostring(node,encoding='unicode')))
        fit['objects'].append({'type':'table','rows':len(lines),'columns':len(columns),'box':[tx,ty,tw,th]})
    return xml.replace('</p:spTree>',''.join(shapes)+'</p:spTree>'),fit


def inventory(archive):
    manifest='ppt/presentation.xml'
    links=relationships(archive,manifest)
    pages=[]
    for entry in ET.fromstring(archive.read(manifest)).find(P+'sldIdLst'):
        part=links[entry.get(R+'id')][1]
        root=ET.fromstring(archive.read(part)); rels=relationships(archive,part)
        text=[]
        for shape in root.iter(P+'sp'):
            if any(n.get('type') in ('sldNum','dt','hdr','ftr') for n in shape.iter(P+'ph')):continue
            text.extend(t for t in paragraphs(shape) if t)
        pics=[]
        for pic in root.iter(P+'pic'):
            for blip in pic.iter(A+'blip'):
                target=rels[blip.get(R+'embed')][1]
                from picture_view import view
                pics.append((hashlib.sha256(archive.read(target)).hexdigest(), view(pic)))
        tables=[[[paragraphs(c) for c in row.findall(A+'tc')] for row in table.findall(A+'tr')] for table in root.iter(A+'tbl')]
        notes=[]
        for kind,target in rels.values():
            if kind=='notesSlide':
                for shape in ET.fromstring(archive.read(target)).iter(P+'sp'):
                    if any(ph.get('type')=='body' for ph in shape.iter(P+'ph')):notes.extend(paragraphs(shape))
        pages.append((text,pics,tables,' '.join(' '.join(notes).split())))
    return pages


def inspect_migration(folder, report):
    errors=[]
    try:
        original=Path(folder)/'source_original.pptx'
        if sha(original)!=report['source_sha256']:errors.append('source copy differs')
        with zipfile.ZipFile(original) as source, zipfile.ZipFile(Path(folder)/'presentation.pptx') as result:
            before,after=inventory(source),inventory(result)
            if len(before)!=len(after):errors.append('different slide count')
            for i,(old,new) in enumerate(zip(before,after),1):
                if Counter(old[0])-Counter(new[0]):
                    errors.append('s%d: source wording lost'%i)
                if old[1]!=new[1]:errors.append('s%d: picture bytes, order, crop or transform changed'%i)
                if old[2]!=new[2]:errors.append('s%d: table cells or structure changed'%i)
                if old[3] and old[3]!=new[3]:errors.append('s%d: original notes changed'%i)
    except (KeyError,TypeError,OSError,ET.ParseError,zipfile.BadZipFile,AttributeError,ValueError) as exc:
        errors.append(str(exc))
    return check('source_to_output_inventory',errors)
