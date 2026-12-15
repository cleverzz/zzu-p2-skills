import argparse
import json
from pathlib import Path
import subprocess
import sys
import time


SCRIPTS = Path(__file__).resolve().parent
ABSTRACT = (SCRIPTS/'build_abstract.py').is_file()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')


def main():
    parser = argparse.ArgumentParser(description='Prepare candidates, deliver reviewed work, or verify rendered outputs')
    parser.add_argument('stage', choices=['prepare','deliver','verify'])
    parser.add_argument('--materials', type=Path, default=Path('/input'))
    parser.add_argument('--workdir', type=Path, default=Path('/app/work'))
    parser.add_argument('--outdir', type=Path, default=Path('/app/output'))
    parser.add_argument('--adapt', action='store_true')
    args = parser.parse_args()
    src, work, out = [d.resolve() for d in (args.materials,args.workdir,args.outdir)]
    for folder in (work,out):
        folder.mkdir(parents=True, exist_ok=True)
    spec_path = work/('abstract_spec.json' if ABSTRACT else 'deck_spec.json')
    history = out/'run_steps.jsonl'
    summary_path = work/'case_summary.json'
    def run(step, *argv, allow_failure=False):
        start = time.monotonic()
        cmd = [sys.executable,'-B',str(SCRIPTS/(step+'.py'))]+list(map(str,argv))
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=390)
        line = p.stdout.decode('utf8','replace')[-700:]
        with history.open('a',encoding='utf8') as f:
            f.write(json.dumps(dict(stage=args.stage,step=step,elapsed_seconds=round(time.monotonic()-start,3),code=p.returncode,detail=line),ensure_ascii=False)+'\n')
        if p.returncode and not allow_failure:
            raise ValueError(step+': '+line)
        return p.returncode
    try:
        if args.stage=='prepare':
            if spec_path.exists():
                raise ValueError('Use a fresh work directory to avoid replacing a reviewed spec')
            run('parse_case',src/'case.json',src/'task.md','--workdir',work)
            summary=read(summary_path)
            if summary.get('input_issues'):
                raise ValueError(str(summary['input_issues']))
            if args.adapt:
                if not (SCRIPTS/'adapt_deck.py').is_file():
                    raise ValueError('This skill does not migrate whole decks')
                run('adapt_deck',work,'--materials',src,'--outdir',out)
            elif ABSTRACT:
                run('extract_abstract',work,'--materials',src)
            else:
                if summary.get('starting_deck') and summary.get('edit_requested'):
                    raise ValueError('Use the local edit branch for existing slides or --adapt for template migration')
                run('extract_figures',work,'--materials',src)
                run('extract_story',work,'--materials',src)
                if (SCRIPTS/'plan_narrative.py').exists():
                    run('plan_narrative',work)
            spec=read(spec_path)
            items=spec.get('panels') or spec.get('slides') or []
            print(json.dumps({'review':str(spec_path),'items':len(items),'warnings':spec.get('extraction_warnings',[]),
                              'attention':[i for i,s in enumerate(items,1) if s.get('needs_review') or ('claims' in s and not s['claims'])]},ensure_ascii=False))
            return
        spec=read(spec_path)
        if spec.get('reviewed') is not True:
            raise ValueError('Review the candidate and resolve pending scientific issues before delivery')
        if args.stage=='deliver':
            if (out/'deck_edit_report.json').is_file() or (out/'source_edit_report.json').is_file():
                raise ValueError('Use a separate output directory for source editing')
            if ABSTRACT:
                svg=out/'graphical_abstract.svg'
                run('build_abstract',work,'--out',svg)
                run('export_check',svg,'--formats','png,pdf','--params',SCRIPTS.parent/'resources/journal_presets.json','--preset',spec.get('preset') or 'double_column_300dpi',allow_failure=True)
            else:
                deck=out/'presentation.pptx'
                run('build_deck',work,'--materials',src,'--out',deck)
                run('render_deck',deck,'--slides',len(spec['slides']),allow_failure=True)
        report=out/'validation.json'
        if report.exists():
            report.unlink()
        if ABSTRACT:
            run('validate_abstract',work,out,allow_failure=True)
        else:
            run('validate_deck',work,out,'--materials',src,allow_failure=True)
        checks=read(out/'validation.json').get('checks') or []
        if not checks:
            raise ValueError('No validation report; inspect run_steps.jsonl')
        run('finalize',work,out)
        print(json.dumps({'status':read(out/'result.json').get('status'), 'review':[c['check'] for c in checks if c['status']!='pass']},ensure_ascii=False))
        if read(out/'result.json').get('status')=='partial' or any(c['status']=='fail' for c in checks):
            raise SystemExit(1)
    except (OSError,ValueError,KeyError,subprocess.SubprocessError) as exc:
        if args.stage!='prepare':
            summary=read(summary_path)
            result={'case_id':summary.get('case_id'),'status':'partial','main_result':None,'sources':[m['name'] for m in summary.get('materials',[])],
                    'uncertainty':[str(exc)],'change_records':[],'log':history.name}
            contract=summary.get('output_contract',[])
            from contract import fields
            for field in fields(contract):
                result.setdefault(field,None)
            save(out/'result.json',result)
        raise SystemExit(str(exc))


if __name__=='__main__':
    main()
