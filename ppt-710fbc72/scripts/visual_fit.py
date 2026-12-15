from picture_view import effective
from pathlib import Path


def place(slide, layout, master, image_rel, box, index, path):
    from pptx_lib import _image_region, _body_keys, PT, slide_xml, image_box, fit_paragraphs
    image = slide.get('image') or {}
    if (slide.get('role') in ('title','picture','image') or slide.get('lock_layout') or
            slide.get('bullets_right') or image.get('lock_position') or not _body_keys(layout)):
        return slide_xml(slide, layout, master, image_rel, box, index)
    pic=(slide.get('pictures') or [image])[0]
    raw=Path(path).read_bytes()
    px=effective(raw,pic)
    x,y,w,h=_image_region('full',layout,master)
    gap=14*PT
    possibilities=[]
    if not slide.get('bullets'):
        possibilities.append(('full',None,(x,y,w,h)))
    else:
        for proportion in (.38,.5,.60):
            width=round(w*proportion)
            possibilities.append(('right-%d'%round(proportion*100),(x,y,width,h),(x+width+gap,y,w-width-gap,h)))
        for proportion in (.30,.42,.55):
            height=round(h*proportion)
            possibilities.append(('below-%d'%round(proportion*100),(x,y,w,height),(x,y+height+gap,w,h-height-gap)))
    trials=[]
    for kind,body,region in possibilities:
        if min(region[2:])<44*PT:continue
        if body:
            if min(body[2:])<38*PT:continue
            size,lines,over=fit_paragraphs(slide['bullets'],body,[24,22,20,18,16])
            if over:continue
        else:
            size,lines=24,0
        fitted=image_box(path,region,pic)
        area=fitted[2]*fitted[3]/PT**2
        dpi=px[0]*72*PT/fitted[2]
        score=area*(size/24)**2 / (1+.025*max(lines-2,0))
        trials.append((score,kind,body,fitted,{'arrangement':kind,'font_pt':size,'lines':lines,'area_pt2':round(area,1),'effective_ppi':round(dpi,1)}))
    if not trials:
        return slide_xml(slide,layout,master,image_rel,box,index)
    _,chosen,body,fitted,_=max(trials,key=lambda v:v[0])
    proposal=dict(slide,_text_region=body,image=dict(image,position='right'))
    xml,report=slide_xml(proposal,layout,master,image_rel,fitted,index)
    report.update(layout_trials=[r[4] for r in trials],selected_position=chosen,body_box=body,image_box=fitted,
                  original_image_area_pt2=round(box[2]*box[3]/PT**2,1),final_image_area_pt2=round(fitted[2]*fitted[3]/PT**2,1))
    return xml, report
