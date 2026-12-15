import hashlib
import json
import math
import subprocess
import re
import xml.etree.ElementTree as ET
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def result(name, errors):
    return {'check': name, 'status': 'fail' if errors else 'pass', 'errors': errors[:40]}


def edit_evidence(summary, plan):
    docs = {'task.md': summary.get('task_text',''), 'case.json': summary.get('case_text','')}
    errors = []
    for op in plan.get('operations', []):
        src = op.get('source', {})
        name, span = src.get('file'), src.get('span')
        if name not in docs:
            item = next((m for m in summary.get('materials', []) if m['name'] == name), {})
            try:
                path = Path(item['path'])
                if digest(path) != item['sha256']:
                    errors.append(name + ': source changed')
                if path.suffix.lower() == '.pdf':
                    docs[name] = subprocess.check_output(['pdftotext','-layout','-enc','UTF-8',str(path),'-'],timeout=30).decode('utf8')
                else:
                    docs[name] = path.read_text(encoding='utf-8-sig')
            except (OSError, KeyError, UnicodeError, RuntimeError, subprocess.SubprocessError):
                docs[name] = ''
        text = docs[name]
        if not (isinstance(span,list) and len(span)==2 and all(type(v) is int for v in span) and 0<=span[0]<span[1]<=len(text)):
            errors.append(str(name)+': invalid span')
        elif op.get('op') in ('set_text','replace_text') and str(op.get('text',op.get('new'))) not in text[span[0]:span[1]]:
            errors.append(str(name)+': replacement absent from span')
    return result('edit_source_anchor_integrity',errors)


def rows_of(ref):
    return ref.get('rows', [ref['row']] if 'row' in ref else [])


def reverse_index(items):
    index = {}
    for item in items:
        src = item.get('source', {})
        for ref in [src.get('x'), src.get('y',src), item.get('x_source'), item.get('error'), item.get('x_error'), item.get('significance')]:
            if ref and 'column' in ref:
                by_row = index.setdefault(str(ref['column']), {})
                for row in rows_of(ref):
                    ids = by_row.setdefault(str(row), [])
                    if item['id'] not in ids:
                        ids.append(item['id'])
    return index


def audit(mapping, spec, df, profile, materials, outdir):
    out = Path(outdir)
    if mapping.get('error'):
        return [result('render', [mapping['error']])]
    versions, links, artwork = [], [], []
    filename = mapping.get('data_file')
    try:
        actual = digest(Path(materials)/filename)
        table = next((t for t in profile.get('tables',[]) if t['file']==filename),{})
        if actual != mapping.get('source_sha256') or table.get('sha256') and table['sha256'] != actual:
            versions.append('source bytes changed since profiling or rendering')
        if filename != spec.get('data_file'):
            versions.append('wrong table')
        for name, sha in mapping.get('file_hashes',{}).items():
            if Path(name).name != name or digest(out/name) != sha:
                versions.append(name + ': changed after render')
        if not {'chart.svg','chart.pdf','chart.png','chart_caption.txt','chart_spec.json'}.issubset(mapping.get('file_hashes',{})):
            versions.append('incomplete export record')
    except (OSError,TypeError,ValueError,KeyError) as exc:
        versions.append(str(exc))
    try:
        root = ET.parse(str(out/'chart.svg')).getroot()
        for el in root.iter():
            el.tag = el.tag.split('}')[-1]
        ids = {el.get('id'):el for el in root.iter() if el.get('id')}
        items = mapping['elements']
        for panel in mapping['panels']:
            total = sum(e['source']['value'] for e in items if e.get('kind') == 'wedge' and mapping['panels'][e['panel_index']] is panel)
            if total:
                for e in items:
                    if e['kind'] == 'wedge' and mapping['panels'][e['panel_index']] is panel and not math.isclose(e['source']['value']/total, e['fraction'], abs_tol=1e-8):
                        links.append(e['id'] + ': fraction differs from source total')
        if reverse_index(items) != mapping.get('source_index'):
            links.append('row index differs from plotted elements')
        if len(items) != mapping.get('element_count'):
            links.append('element count changed')
        for p in mapping['panels']:
            group = ids[p['id']]
            legend = group.find(".//g[@id='%s']" % p['legend_id']) if p.get('legend_id') else None
            labels = [''.join(t.itertext()) for t in legend.iter('text')] if legend is not None else []
            for value in p['legend_labels']:
                if value not in labels:
                    artwork.append(p['id'] + ': legend missing ' + value)
            text = [''.join(t.itertext()) for t in group.iter('text')]
            for value in p['axis_labels']:
                if value and value not in text and ''.join(value.split()) not in ''.join(''.join(text).split()):
                    artwork.append(p['id'] + ': axis label missing ' + value)
        for j, e in enumerate(items):
            key = e['id']
            if key != 'mark-%d' % j:
                links.append(key+': unstable index')
            p = mapping['panels'][e['panel_index']]
            src = e['source'].get('y',e['source'])
            rows = rows_of(src)
            if any(type(row) is not int or row<0 or row>=len(df) for row in rows):
                links.append(key+': invalid source row');continue
            if p.get('series') and e.get('series') is not None and e['kind']!='box_summary':
                if any(str(df[p['series']].iloc[row]) != str(e['series']) for row in rows):
                    links.append(key+': series mismatch')
            if p.get('facet') and any(str(df[p['facet']].iloc[row]) != str(e['panel']) for row in rows):
                links.append(key+': facet mismatch')
            if e.get('skipped_null'):
                continue
            if not rows:
                links.append(key+': plotted value has no source')
            if e['kind']=='bar' and e.get('figure_y') != src.get('value'):
                links.append(key+': mapped bar value changed')
            if e['kind']=='bar':
                path = ids[key].find('path')
                xy = list(map(float,re.findall(r'-?\d+(?:\.\d+)?',path.get('d',''))))
                if len(xy)!=8:
                    artwork.append(key+': not a rectangle');continue
                ymin,ymax = p['ylim']
                axis = ids[p['frame_id']].find('path')
                ys = list(map(float,re.findall(r'-?\d+(?:\.\d+)?',axis.get('d',''))))[1::2]
                scale = (max(ys)-min(ys))/(ymax-ymin)
                expected = float(src['value'])*scale
                if abs(xy[1]-xy[5]-expected)>.01 or abs(xy[1]-xy[3])>.01 or abs(xy[5]-xy[7])>.01 or abs(xy[1]-(max(ys)-(e['baseline']-ymin)*scale))>.01:
                    artwork.append(key+': bar geometry differs from source')
                if e['color'].lower() not in path.get('style','').lower():
                    artwork.append(key+': wrong color')
                if e.get('series') and e['series'] not in p['legend_labels']:
                    artwork.append(key+': series not labelled')
                if e.get('significance') and ''.join(ids[key+'-sig'].itertext()).strip() != str(e['significance']['value']):
                    artwork.append(key+': wrong significance text')
            elif e['kind']=='wedge':
                if key not in ids or not math.isclose(e['fraction'],e['angle']/360,abs_tol=1e-6):
                    artwork.append(key+': wedge angle')
            elif e['kind']=='cell' and key not in ids:
                artwork.append(key+': missing vector cell')
    except (OSError,ValueError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,ET.ParseError) as exc:
        artwork.append('incomplete chart or mapping: '+str(exc))
    return [result('file_versions',versions),result('bidirectional_mapping',links),result('svg_geometry_and_labels',artwork)]
