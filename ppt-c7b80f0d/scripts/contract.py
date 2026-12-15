import re
from pathlib import Path


def fields(contract):
    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                yield item
            elif isinstance(item, dict):
                key = item.get('name') or item.get('field') or item.get('key')
                if isinstance(key, str):
                    if item.get('required') is not False:
                        yield key
                else:
                    yield from fields(item)
    elif isinstance(contract, dict):
        for key in ('required','required_fields','fields'):
            if isinstance(contract.get(key), (list,dict)):
                yield from fields(contract[key])
                return
        if isinstance(contract.get('properties'),dict):
            yield from contract['properties']
        else:
            yield from contract


def populate(result, contract, folder):
    out = Path(folder)
    artifacts = result['deliverables']
    aliases = {'slide_map':'mapping','slide_map_path':'mapping','evidence_map':'mapping',
               'speaker_notes_path':'speaker_notes','preview_images':'previews','png_previews':'previews',
               'validation_report':'validation','provenance_path':'provenance',
               'source_files':'sources','slide_count':'page_count','change_log':'change_records'}
    file_fields = {'pptx':'presentation.pptx','pptx_path':'presentation.pptx','presentation_pptx':'presentation.pptx',
                   'svg':'graphical_abstract.svg','svg_path':'graphical_abstract.svg',
                   'png':'graphical_abstract.png','png_path':'graphical_abstract.png',
                   'pdf':'presentation.pdf' if 'deck_spec' in artifacts else 'graphical_abstract.pdf'}
    file_fields['pdf_path'] = file_fields['pdf']
    values = dict(artifacts)
    values.update(result)
    for key,name in file_fields.items():
        if (out/name).is_file() and (name==artifacts.get('editable_source') or name in artifacts.get('exports',[])):
            values[key]=name
    missing=[]
    for key in dict.fromkeys(fields(contract)):
        if key in result:
            continue
        simple = re.sub(r'(?<=[a-z0-9])(?=[A-Z])','_',key).lower().replace('-','_')
        canonical = aliases.get(simple,simple)
        value=values.get(canonical)
        if canonical in artifacts and isinstance(value,str) and not (out/value).is_file():
            value=None
        result[key]=value
        if value is None or (canonical in ('previews','exports') and not value):
            missing.append(key)
    if missing:
        result['uncertainty'].append({'check':'output_contract','status':'fail','unmapped_fields':missing})
        result['status']='partial'
    return missing
