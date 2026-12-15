"""Check the generated SVG against source steps and rendered connection anchors."""
import re
import xml.etree.ElementTree as ET


def compact(text):
    return ''.join(text.split())


def flow_checks(root, st, layout, edges, texts, errors):
    groups = layout.get('parallel_groups', [])
    if groups != (st.get('parallel_groups') or []):
        errors.append('review noncontiguous, overlapping or missing parallel members')
    boxes = layout['node_boxes']
    for step in st['steps']:
        key = 'step%d' % step['n']
        node = root.find(".//*[@id='node-%s']" % key)
        if node is None or compact(''.join(node.itertext())) != compact(str(step['n']) + step['text']):
            errors.append(key + ': incorrect visible number or text')
    pairs = {(e['from'], e['to']) for e in edges}
    branches = {k: group for group in groups for k in group}
    for e in st['edges']:
        if e['kind'] != 'sequence':
            continue
        a, b = e['from'], e['to']
        if a in branches and b in branches[a]:
            continue
        if (a, b) not in pairs:
            errors.append('missing edge %s -> %s' % (a, b))
    for group in groups:
        for a, b in pairs:
            if b in group and a in group:
                errors.append('serial link within parallel group')
    sources = {s['file'] for s in st.get('terminal_sources', [])}
    outgoing = {e['from'] for e in edges if e['to'] != 'END' and e.get('direction') != 'back'}
    expected = {'step%d' % s['n'] for s in st['steps'] if not sources or s['source']['file'] in sources} - outgoing
    actual = {a for a, b in pairs if b == 'END'}
    terminal = bool(st['structure_hints'].get('terminal'))
    if terminal != ('END' in boxes) or (terminal and not expected) or actual != (expected if terminal else set()):
        errors.append('terminal must follow the last forward steps of the stated protocol')
    visible = compact(''.join(root.find(".//*[@id='edges']").itertext()))
    for e in edges:
        if e.get('condition'):
            source = e['source']
            start, end = source['span']
            value = compact(e['condition'])
            if value not in visible or value not in compact(texts.get(source['file'], '')[start:end]):
                errors.append('condition absent from artwork or cited span')


def endpoints(mode, layout, edge):
    a, b = edge['from'], edge['to']
    if mode == 'apparatus':
        return edge['from_anchor'], edge['to_anchor']
    if mode == 'route':
        positions = layout['positions']
        x, y = positions[a]
        z = positions[b][0]
        sign = 1 if x < z else -1
        half = layout['box_width'] / 2
        order = [p['id'] for p in layout['route_phases']]
        if abs(order.index(a) - order.index(b)) == 1:
            return (x + sign * half, y + 24), (z - sign * half, y + 24)
        return (x + sign * (half - 20), y), (z - sign * (half - 20), y)
    first, last = (layout['node_boxes'][k] for k in (a, b))
    if edge.get('direction') == 'back':
        return [(box['x'] + box['width']/2, box['y'] + box['height']/2) for box in (first, last)]
    return (first['x'], first['y'] + first['height']), (last['x'], last['y'])


def inspect_edges(path, st, layout, texts):
    errors = []
    try:
        root = ET.parse(path).getroot()
        mode = layout['mode']
        edges = layout.get('rendered_edges', layout.get('interface_bindings', []))
        group = root.find(".//*[@id='edges']")
        paths = [] if group is None else group.findall('{http://www.w3.org/2000/svg}path')
        if len(paths) != len(edges):
            errors.append('connection count mismatch')
        if mode == 'apparatus':
            from apparatus_lib import text_box, segment_hits_box, boxes_overlap
            labels = []
            for item in root.findall(".//*[@id='nodes']//{http://www.w3.org/2000/svg}text"):
                value = ''.join(item.itertext())
                rect = text_box(value, float(item.get('x')), float(item.get('y')),
                                float(item.get('font-size')), item.get('text-anchor', 'start'),
                                item.get('font-weight') == 'bold')
                labels.append((value, rect))
            for port in root.findall(".//*[@class='interface-port']"):
                item = port.find('{http://www.w3.org/2000/svg}text')
                if item is None:
                    errors.append('missing port label')
                    continue
                box = text_box(item.text, float(item.get('x')), float(item.get('y')), 16, item.get('text-anchor'))
                if sum(boxes_overlap(box, rect) for _, rect in labels) > 1:
                    errors.append('overlapping interface text: ' + item.text)
            for path_node in paths:
                coords = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', path_node.get('d', ''))))
                points = list(zip(coords[::2], coords[1::2]))
                for value, rect in labels:
                    if any(segment_hits_box(a, b, rect) for a, b in zip(points, points[1:])):
                        errors.append('pipe intersects text: ' + value)
        if mode == 'flow' and st['steps']:
            flow_checks(root, st, layout, edges, texts, errors)
        if mode == 'route':
            requested = {(e['from'], e['to']) for e in st['edges'] if e['kind'] == 'depends_on'}
            if requested and requested != {(e['from'], e['to']) for e in edges}:
                errors.append('explicit stage dependencies lost or invented')
        for edge, element in zip(edges, paths):
            start, end = endpoints(mode, layout, edge)
            label = '%s -> %s' % (edge['from'], edge['to'])
            values = list(map(float, re.findall(r'-?\d+(?:\.\d+)?', element.get('d', ''))))
            if len(values) < 4 or len(values) % 2 or any(abs(x-y) > .11 for x,y in zip(values[:2]+values[-2:], list(start)+list(end))):
                errors.append(label + ': endpoint displaced')
            direction = edge.get('direction', 'forward')
            first = 'url(#arr-reverse)' if direction == 'reverse' else None
            last = {'back': 'url(#arr-back)', 'forward': 'url(#arr-forward)' if mode == 'apparatus' else 'url(#arr)'}.get(direction)
            if (element.get('marker-start'), element.get('marker-end')) != (first, last):
                errors.append(label + ': wrong arrow direction')
            for marker in (first, last):
                if marker and root.find(".//*[@id='%s']" % marker[5:-1]) is None:
                    errors.append(label + ': missing arrowhead definition')
    except (ET.ParseError, OSError, KeyError, IndexError, ValueError, TypeError, AttributeError) as exc:
        errors.append('cannot verify artwork: %s' % exc)
    return {'check': 'svg_edge_integrity', 'status': 'fail' if errors else 'pass', 'errors': errors}
