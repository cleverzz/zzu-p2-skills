import re


PAIRS = {'problem_methods':(('problem','Research question','研究问题'),('methods','How it was tested','验证方法')),
         'conclusion_limitations':(('conclusion','What the evidence supports','证据支持的结论'),('limitations','Limits of the evidence','证据边界'))}
MEASURE = re.compile(r'(?<![\d.])[+−-]?\d+(?:\.\d+)?\s*(?:%|％|mg/mL|μM|µM|mM|nM|mV|mg|hours?|hr|h|min|°C|小时|分钟|倍)(?![a-zA-Z])')


def split_layout(slide, layouts, default):
    from pptx_lib import _body_keys,layout_box,fit_paragraphs,PT
    pair = PAIRS.get(slide.get('role'))
    points = slide.get('bullets') or []
    evidence = slide.get('evidence') or []
    if (not pair or any(slide.get(k) for k in ('image','pictures','tables','source_slide_part','layout','bullets_right','lock_layout'))
            or len(points)!=len(evidence) or len(points)<2):
        return slide,default
    groups=[[b for b,e in zip(points,evidence) if e.get('role')==role] for role,_,_ in pair]
    if not all(groups) or groups[0]+groups[1]!=points:
        return slide,default
    lang = 2 if re.search(r'[\u4e00-\u9fff]', ''.join(points)) else 1
    heads = [item[lang] for item in pair]
    for layout in layouts:
        slots=_body_keys(layout)
        if len(slots)!=2 or not any(k[0]=='title' for k in layout['order']):continue
        master=layout['geometry']
        rects=[layout_box(layout,master,*k) for k in slots]
        left,right=rects
        if left[0]+left[2]>right[0] or abs(left[1]-right[1])>20*PT:continue
        if any(x<0 or y<0 or x+w>master['page'][0] or y+h>master['page'][1] or w<210*PT for x,y,w,h in rects):continue
        if any(fit_paragraphs([label]+items,rect,[24,22,20])[2] for label,items,rect in zip(heads,groups,rects)):continue
        return dict(slide,bullets=groups[0],bullets_right=groups[1],column_labels=heads),layout
    return slide,default


def emphasize(paragraph):
    import xml.etree.ElementTree as ET
    from pptx_lib import A
    tag='{%s}'%A
    run=paragraph.find(tag+'r')
    if run is None:return
    value=run.findtext(tag+'t') or ''
    found=list(MEASURE.finditer(value))
    if not found or len(found)>4:return
    props=run.find(tag+'rPr')
    pos=list(paragraph).index(run)
    paragraph.remove(run)
    start=0
    for item in found+[None]:
        for text,bold in [(value[start:item.start() if item else None],False),(item[0] if item else '',True)]:
            if not text:continue
            piece=ET.Element(tag+'r')
            style=ET.SubElement(piece,tag+'rPr',dict(props.attrib))
            if bold:style.set('b','1')
            ET.SubElement(piece,tag+'t').text=text
            paragraph.insert(pos,piece);pos+=1
        if item:start=item.end()


def style_content(xml,slide,fit):
    import xml.etree.ElementTree as ET
    from pptx_lib import A,P,_para
    labels=slide.get('column_labels') or []
    if slide.get('lock_layout') or slide.get('source_slide_part') or not (labels or slide.get('role') in ('methods','results')):
        return xml
    a,p='{%s}'%A,'{%s}'%P
    page=ET.fromstring(xml)
    for i,shape in enumerate(s for s in page.iter(p+'sp') if s.find('.//'+p+'cNvPr').get('name','').startswith('Content ')):
        body=shape.find(p+'txBody')
        for paragraph in body.findall(a+'p'):
            emphasize(paragraph)
        if i<len(labels):
            heading=ET.fromstring('<root xmlns:a="%s">%s</root>'%(A,_para(labels[i],22,bold=True,bullet=False)))[0]
            body.insert(list(body).index(body.find(a+'p')),heading)
    if labels:fit['column_labels']=labels
    return ET.tostring(page, encoding='unicode')


def oral_brief(slides):
    for slide in slides:
        if slide.get('needs_review') or slide.get('source_slide_part'):continue
        role=slide.get('role')
        if role in ('title','outline'):continue
        points=slide.get('bullets') or []
        evidence=slide.get('evidence') or []
        quotes=' '.join(e.get('quote','') for e in evidence)
        facts=list(dict.fromkeys(m[0] for m in MEASURE.finditer(' '.join(points)) if m[0] in quotes))
        zh=bool(re.search(r'[\u4e00-\u9fff]',quotes))
        values=('、' if zh else ', ').join(facts[:4])
        fig=(slide.get('image') or {}).get('label')
        if zh and fig:
            fig=re.sub(r'^Figure\s+', '图 ', fig,flags=re.I)
        line=''
        if role in ('methods','problem_methods') and values:
            line=('理解这项研究，先记住实验的具体条件：%s。这些条件限定了接下来结果的适用范围。'%values if zh else
                  'The experimental conditions matter here: %s. They set the context for interpreting the measurements.'%values)
        if role=='results' and values:
            ref=re.search(r'(?:relative to|compared (?:with|to)|versus|vs\.?)\s+((?:the )?(?:untreated |vehicle |negative |positive )?(?:controls?|placebo|baseline))\b',quotes,re.I)
            comparison=(' The reference here is %s.'%ref[1] if ref and not zh else '')
            line=('请看%s，重点是这里报告的数值：%s。要区分实际观测和对原因的解释。'% (fig or '这组结果',values) if zh else
                  'Look at %s. The reported values to keep in mind are %s.%s The observation and its explanation are separate questions.'%(fig or 'this comparison',values,comparison))
        if role in ('conclusion_limitations','limitations'):
            limit=next((e.get('quote','') for e in evidence if e.get('role')=='limitations'),'')
            boundary=re.search(r'\b(?:did not|does not|could not|cannot|can not)\s+([^.;!?]{4,90})',limit,re.I)
            if boundary:
                line='There is an important limit to this interpretation. In particular, the study %s.'%boundary[0]
            elif zh and limit:
                boundary=re.search(r'(?:尚未|没有|未能|仅限于|局限于|无法)[^，。；]{2,36}',limit)
                if boundary:line='这里的结论有一个明确的边界。原文特别指出，%s。'%boundary[0]
        if not line:continue
        norm=lambda s:re.sub(r'[^\w]+','',s.casefold())
        if any(len(norm(b))>=20 and norm(b) in norm(line) for b in points):continue
        anchors='; '.join(dict.fromkeys('%s#%s'%(e.get('file'),e.get('span')) for e in evidence))
        slide['notes']=line+(' 证据：' if zh else ' Evidence: ')+anchors
