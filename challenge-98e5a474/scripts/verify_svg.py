import hashlib
import re
import xml.etree.ElementTree as ET
from build_diagram import EDGE_STYLE, marker_id, edge_dash, encoded_colors


def verify_artwork(er, layout, svg):
    errors = []
    try:
        root = ET.fromstring(svg)
        for el in root.iter():
            el.tag = el.tag.split('}')[-1]
        ids = [el.get('id') for el in root.iter() if el.get('id')]
        if len(set(ids)) != len(ids):
            errors.append('duplicate SVG ids')
        lookup = {el.get('id'): el for el in root.iter()}
        nodes = {n['id']: n for n in er['entities'] if n.get('selected', True) and n['kind'] != 'unit_value'}
        colors, scale = encoded_colors(er)
        for alias, source in layout.get('panel_instances', {}).items():
            nodes[alias] = nodes[source]
        for eid, node in nodes.items():
            group = lookup['node-' + re.sub(r'[^A-Za-z0-9_.-]', '-', eid)]
            if ''.join(''.join(group.find('text').itertext()).split()) != ''.join(node['text'].split()):
                errors.append(eid + ':wrong-label')
            if group.find('rect').get('fill') != colors.get(eid, '#f7f9fc'):
                errors.append(eid + ':fill-mismatch')
            if eid in colors and group.findtext("text[@class='value']") != '%g' % er['data_encoding']['values'][eid]:
                errors.append(eid + ':value-label')
        relations = [r for r in er.get('relations', []) if r.get('selected', True)]
        if len(relations) != len(layout['edges']) or len(relations) != len(root.findall(".//g[@id='edges']/g[@id]")):
            errors.append('edge-count')
        for i, rel in enumerate(relations):
            key = 'relation-%d' % i
            shape = lookup[key][0]
            kind = rel.get('type', 'other')
            style = EDGE_STYLE.get(kind, EDGE_STYLE['other'])
            marker = marker_id(kind)
            if (shape.get('marker-end') != 'url(#%s)' % marker or shape.get('marker-start') or
                    shape.get('stroke') != style['color'] or shape.get('stroke-dasharray') != edge_dash(style, rel)):
                errors.append(key + ':arrow-or-style')
            if style['marker'] == 'tee' and lookup[marker].find('path').get('d') != 'M8,1 L8,9':
                errors.append(key + ':inhibitory-bar')
            if shape.tag == 'line':
                ends = [(float(shape.get('x'+n)), float(shape.get('y'+n))) for n in ('1','2')]
            else:
                coords = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', shape.get('d', ''))))
                ends = [coords[:2], coords[-2:]]
            edge = layout['edges'][i]
            if edge.get('panel'):
                for j, side in enumerate(('from', 'to')):
                    eid = layout['panel_instances'][edge[side + '_instance']]
                    if (rel.get(side+'_id') and rel[side+'_id'] != eid) or (not rel.get(side+'_id') and nodes[eid]['text'].casefold() != rel[side].casefold()):
                        errors.append(key + ':panel endpoint mismatch')
            for point, expected in zip(ends, edge['endpoints']):
                if len(point) != 2 or any(abs(a-b) > .11 for a,b in zip(point, expected)):
                    errors.append(key + ':endpoints')
        if relations or scale:
            legend = lookup['legend']
            text = [t.text for t in legend.iter('text')]
            for rel in relations:
                kind = rel.get('type', 'other')
                style = EDGE_STYLE.get(kind, EDGE_STYLE['other'])
                if style['label'] not in text or not any(el.get('marker-end') == 'url(#%s)' % marker_id(kind)
                                                         and el.get('stroke') == style['color'] for el in legend.iter('line')):
                    errors.append(kind + ':legend')
            if scale:
                if scale['min'] == scale['max']:
                    expected = ['%s: single value %g (no gradient)' % (scale['label'], scale['min'])]
                else:
                    expected = [scale['label'], '%g' % scale['min'], '%g' % scale['max']]
                if not all(v in text for v in expected):
                    errors.append('scale-legend')
        if layout.get('svg_sha256') != hashlib.sha256(svg.encode('utf8')).hexdigest():
            errors.append('SVG changed after build; rebuild from reviewed JSON')
    except (ET.ParseError, AttributeError, IndexError, ValueError, TypeError, KeyError) as exc:
        errors.append('incomplete artwork: %s' % exc)
    return {'check': 'svg_semantics', 'status': 'fail' if errors else 'pass', 'errors': errors}
