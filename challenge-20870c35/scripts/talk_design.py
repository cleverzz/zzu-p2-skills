import re


PROFILES = {
    'review': ('判断结论的依据与适用范围', 'Judge the scope and support for the claim',
               '哪些证据支持这个判断，边界在哪里？', 'Which evidence supports this claim, and where does it stop?',
               {'conclusion':1.55,'conclusion_limitations':1.6,'limitations':1.45,'results':1.25}),
    'progress': ('区分已完成的工作与待确认的风险', 'Separate completed work from unresolved risks',
                 '哪些信息足以支撑下一步决策？', 'What is established well enough to guide the next decision?',
                 {'methods':1.45,'problem_methods':1.35,'limitations':1.6}),
    'broad': ('用日常语言解释核心发现及局限', 'Explain the finding and its limits in plain language',
              '怎样用易懂的话解释这项证据？', 'How would you explain this evidence without specialist terms?',
              {'problem':1.7,'problem_methods':1.5,'methods':.75,'conclusion_limitations':1.3}),
    'peer': ('核对研究设计、对照和关键结果', 'Check the design, comparator and main result',
             '哪些条件和数据决定了这项解释？', 'Which conditions and data determine this interpretation?',
             {'methods':1.15,'results':1.25}),
}


def page_strength(slide):
    role = slide.get('role')
    if role in ('title','outline','problem'):
        return 'framing'
    if slide.get('needs_review') or not any(e.get('quote') for e in slide.get('evidence', [])):
        return 'review_required'
    if role in ('limitations','conclusion_limitations'):
        return 'scope_limited'
    if role in ('methods','problem_methods'):
        return 'design'
    if role=='conclusion' or re.search(r'\b(?:may|might|suggests?|could|potential)\b|可能|提示|尚需', ' '.join(slide.get('bullets', [])),re.I):
        return 'interpretation'
    return 'reported_observation'


def design(spec, plan, items, chinese, edit):
    slides = spec['slides']
    language = 0 if chinese else 1
    profile = PROFILES[plan['audience_profile']['kind']]
    core = next((s for s in slides if s.get('role')=='results'), slides[0])
    focus = (core.get('bullets') or [core.get('title','')])[0]
    plan['goal'] = spec.get('report_goal') or profile[language] + ('：' if chinese else ': ') + str(focus)
    plan['success_criteria'] = ['identify the central claim', 'locate its evidence', 'name a limitation']
    elapsed = 0
    questions = {x['source_slide']: x for x in items}
    for i, (page,slide) in enumerate(zip(plan['pages'], slides), 1):
        seconds = page['planned_seconds'] or 0
        page['start_second'] = elapsed
        elapsed += seconds
        page['end_second'] = elapsed
        page['evidence_strength'] = page_strength(slide)
        page['key_point'] = (slide.get('bullets') or [slide.get('title')])[0] if slide.get('role') not in ('title','outline') else slide.get('title')
        page['selection_reason'] = '%s: %s' % (profile[language],page['evidence_strength'])
        if slide.get('audience_rewrite'):
            page['selection_record'] = slide['audience_rewrite']
            page['selection_reason'] += '; '+slide['audience_rewrite']['reason']
        page['visual_anchor'] = (slide.get('image') or {}).get('label') or None
        if i not in questions:
            continue
        q = questions[i]
        q['question'] = ('第%d页｜%s：%s' if chinese else 'Slide %d | %s: %s') % (i, slide.get('title',''), q['question'])
        q['follow_up'] = profile[language+2]
        if slide.get('role')=='results':
            from delivery_design import MEASURE
            values = [m[0] for m in MEASURE.finditer(' '.join(slide.get('bullets',[])))]
            figure = page['visual_anchor'] or ('本页' if chinese else 'this page')
            if values:
                q['question'] = ('%s 的 %s 是在什么条件下测得的？参照是什么？哪些情况还需要证据？' if chinese else 'What conditions and reference explain %s and its reported value of %s? Where does the evidence stop?') % (figure,values[0])
            chain=[]
            for role in ('methods','results','limitations'):
                candidates=[(abs(i-n),n,e) for n,s in enumerate(slides,1) for e in s.get('evidence',[])
                            if e.get('role')==role and e.get('quote') and (role!='results' or n==i)]
                if candidates:
                    _,n,ev=min(candidates,key=lambda x:x[0])
                    chain.append({'page':n,'role':role,'evidence':ev})
            q['defense_chain']=chain
            backup = next(((j,s) for j,s in enumerate(slides,1) if s.get('role') in ('limitations','conclusion_limitations') and s.get('evidence')), None)
            if backup:
                j,other = backup
                limit = next((e for e in other['evidence'] if e.get('role')=='limitations' and e.get('quote')),None)
                if limit:
                    q['limit_evidence'] = {'page':j,'source':limit}
                    q['follow_up'] = ('能否外推？请核对第%d页：' if chinese else 'Can we generalize? Check slide %d: ') % j + limit['quote']
        q['answer_boundary'] = ('仅使用所列材料；未测量或未报告的内容明确说明。' if chinese else 'Cite only these observations. Flag unmeasured or unreported outcomes.')
        q['backup_use'] = ('返回第%d页核对原始证据。' if chinese else 'Return to slide %d to check the cited evidence.') % i
        if not edit:
            clean = re.sub(r'\s*\[(?:Cue|讲解提示)\].*$', '', slide.get('notes',''),flags=re.S).strip()
            cue = ('[讲解提示] %d秒，累计至%d秒。%s' if chinese else '[Cue] %ds; finish by %ds. %s') % (seconds, elapsed, profile[language+2])
            slide['notes'] = clean+' '+cue if seconds else clean


def audit_talk(slides,plan,qa):
    errors=[]
    if not plan.get('goal') or not plan.get('success_criteria'):
        errors.append('missing objective or success criteria')
    cumulative=0
    for i,(slide,page) in enumerate(zip(slides,plan.get('pages',[])),1):
        if page.get('start_second')!=cumulative:
            errors.append('s%d: inconsistent start'%i)
        seconds = slide.get('planned_seconds')
        if type(seconds) is int:
            cumulative += seconds
        if page.get('end_second')!=cumulative or page.get('evidence_strength')!=page_strength(slide):
            errors.append('s%d: timing or evidence strength mismatch'%i)
        if page.get('key_point') not in [slide.get('title')]+(slide.get('bullets') or []):
            errors.append('s%d: unsupported focus'%i)
        evidence=[{k:e.get(k) for k in ('file','span','role')} for e in slide.get('evidence',[])]
        if page.get('evidence')!=evidence:
            errors.append('s%d: stale evidence links'%i)
    for q in qa.get('items',[]):
        for ref in q.get('defense_chain',[]):
            n = ref.get('page')
            e = ref.get('evidence') or {}
            if (type(n) is not int or not 1<=n<=len(slides) or e not in slides[n-1].get('evidence',[])
                    or not e.get('quote') or ref.get('role')!=e.get('role')
                    or (ref.get('role')=='results' and n!=q.get('source_slide'))):
                errors.append('stale cross-page defense reference')
        link = q.get('limit_evidence')
        if link:
            number = link.get('page')
            source = link.get('source') or {}
            if (type(number) is not int or not 1 <= number <= len(slides) or
                    source not in slides[number-1].get('evidence',[]) or source.get('role')!='limitations' or
                    not source.get('quote') or source['quote'] not in q.get('follow_up','')):
                errors.append('unverified backup answer')
        if not q.get('answer_boundary') or not q.get('follow_up'):
            errors.append('missing answer boundary or follow-up')
    return {'check':'talk_rehearsal','status':'fail' if errors else 'pass','errors':errors}
