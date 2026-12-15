import re
from html import escape


def steps(claims):
    patterns = [
        ('assay',r'\bcells?\b|细胞',r'\btreated\b|处理',r'\b(?:viability|expression|fluorescence|signal|activity|outcome [A-Z])\b|细胞活力|表达量|荧光强度|活性'),
        ('film',r'\b(?:films?|electrodes?|substrates?|coatings?)\b|薄膜|电极|基底|涂层',r'deposit\w*|coated|沉积|涂覆',r'resistance|conductivity|thickness|电阻|电导率|厚度'),
        ('imaging',r'\b(?:sky|galaxies|galaxy|tissue|samples?|images?)\b|星系|天空|组织|图像|样本',r'imaged|imaging|scanned|成像|扫描',r'classified|segmented|分类|分割'),
        ('data',r'\b(?:dataset|records|data|images)\b|数据集|样本',r'trained|training|fitted|训练|拟合',r'accuracy|precision|recall|准确率|精确率|召回率'),
        ('reaction',r'reactants?|precursors?|反应物|前驱体',r'heated|mixed|加热|混合',r'yield|purity|收率|产率|纯度')]
    for c in claims:
        text=c['text']
        from abstract_audit import qualified
        if qualified(text):continue
        for kind,obj,method,readout in patterns:
            found=[re.search(p,text,re.I) for p in (obj,method,readout)]
            if all(found) and found[1].start()<found[2].start():
                return {'type':'source_process','kind':kind,'source':c['source'],'claim_id':c['id'],
                        'stages':[m[0] for m in found], 'local_ranges':[list(m.span()) for m in found]}
    return None


def draw(x,y,w,record):
    shapes={'assay':'M-17 0 A17 13 0 1 1 17 0 A17 13 0 1 1 -17 0 M-3 0 A5 5 0 1 1 7 0 A5 5 0 1 1 -3 0',
            'film':'M-16 -5 L0 -13 L16 -5 L0 3 Z M-16 2 L0 10 L16 2 M-16 9 L0 17 L16 9',
            'imaging':'M-17 -12 H17 V12 H-17 Z M-14 9 L-3 -3 L4 5 L9 0 L15 9',
            'data':'M-15 -11 H15 M-15 0 H15 M-15 11 H15 M-5 -16 V16 M5 -16 V16',
            'reaction':'M-8 -16 H8 M-6 -16 V-5 L-16 14 H16 L6 -5 V-16 M-10 5 H10'}
    parts=['<g id="visual-methods" class="source-process">']
    for i,label in enumerate(record['stages']):
        cy=y+23+i*55
        parts.append('<g id="method-step-%d" transform="translate(%.1f %.1f)">'%(i+1,x+29,cy))
        path=[shapes[record['kind']],'M-10 -12 L8 0 L-10 12 M0 -12 L18 0 L0 12','M-16 -15 H16 V15 H-16 Z M-10 -6 H10 M-10 1 H10 M-10 8 H1'][i]
        parts.append('<path d="%s" stroke="#1b7837" stroke-width="2.5" fill="none"/><text x="34" y="7" font-size="19" fill="#174a37">%s</text></g>'%(path,escape(label)))
        if i<2:parts.append('<path d="M %.1f %.1f v16" stroke="#1b7837" stroke-width="2" marker-end="url(#process-arrow)"/>'%(x+29,cy+19))
    conditions = record.get('conditions','')
    if conditions and len(conditions)<=18:
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="19" font-weight="bold" fill="#174a37">%s</text>'%(x+w/2,y+183,escape(conditions)))
    return ''.join(parts)+'</g>'
