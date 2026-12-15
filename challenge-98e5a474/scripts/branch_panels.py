from collections import Counter


def arrange(entities, edges, rank, boxes, columns, wrap):
    order = sorted(entities, key=lambda k: rank[k])
    groups = []
    for source in order:
        outgoing = [i for i, e in enumerate(edges) if e['from'] == source]
        for index in range(0, len(outgoing), 5):
            groups.append((source, outgoing[index:index+5]))
    columns = min(columns, len(groups))
    width = 368 * columns
    bottom = [78] * columns
    panels, positions, aliases = [], {}, {}
    counts = Counter()
    def instance(key):
        counts[key] += 1
        if counts[key] == 1:
            alias = key
        else:
            alias = key + '-repeat-%d' % counts[key]
            while alias in entities:
                alias += '-r'
            entities[alias] = entities[key]
        aliases[alias] = key
        lines = wrap(entities[key]['text'], max_width=10)
        boxes[alias] = {'width': 132, 'height': 10 + 22 * len(lines), 'lines': lines}
        return alias
    for number, (source, indices) in enumerate(groups, 1):
        col = min(range(columns), key=bottom.__getitem__)
        x, top = 368 * col, bottom[col]
        parent = instance(source)
        children = [instance(edges[i]['to']) for i in indices]
        extent = sum(boxes[k]['height']+8 for k in children)-8
        height = max(extent, boxes[parent]['height']) + 12
        positions[parent] = (x+96, top+height/2)
        boxes[parent]['height'] = height - 12
        y = top + (height-extent)/2
        for i,child in zip(indices, children):
            positions[child] = (x+286, y+boxes[child]['height']/2)
            edges[i].update({'from':parent,'to':child,'panel':number})
            y += boxes[child]['height'] + 8
        panels.append({'panel':number,'source':source,'indices':indices,'x':x+4,'y':top,'height':height})
        bottom[col] += height + 6
    return width, positions, panels, aliases
